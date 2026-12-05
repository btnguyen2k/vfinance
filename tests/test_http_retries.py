import asyncio
from email.message import Message
from io import BytesIO
from unittest.mock import AsyncMock, Mock, call
from urllib import request as urllib_request
from urllib.error import HTTPError, URLError
from urllib.response import addinfourl

import pytest

from vfinance import _dnse, _utils

_URL = "https://example.test/quote"


@pytest.fixture
def opener(monkeypatch: pytest.MonkeyPatch) -> Mock:
    opener = Mock(spec=urllib_request.OpenerDirector)
    monkeypatch.setattr(urllib_request, "build_opener", Mock(return_value=opener))
    return opener


@pytest.fixture
def backoff(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    sleep = AsyncMock()
    monkeypatch.setattr(asyncio, "sleep", sleep)
    return sleep


def _response(status: int = 200, content: str = "ok") -> addinfourl:
    body = BytesIO(content.encode())
    headers = Message()
    if status >= 400:
        return HTTPError(_URL, status, "Rejected", headers, body)
    return addinfourl(body, headers, _URL, code=status)


@pytest.mark.parametrize("kwargs", [{}, *[{"retries": value} for value in (0, None, True, False, -1, 2.0, "2")]])
def test_stdlib_fetch_defaults_to_no_retries(kwargs: dict[str, object], opener: Mock, backoff: AsyncMock) -> None:
    error = URLError("Connection failed")
    opener.open.side_effect = error

    with pytest.raises(URLError) as raised:
        asyncio.run(_utils.fetch_url_async(_URL, **kwargs))

    assert raised.value is error
    assert opener.open.call_count == 1
    backoff.assert_not_awaited()


@pytest.mark.parametrize("error_type", [URLError, ConnectionError, TimeoutError])
def test_stdlib_fetch_retries_connection_failures_with_exponential_backoff(
    error_type: type[OSError], opener: Mock, backoff: AsyncMock
) -> None:
    response = _response()
    opener.open.side_effect = [*[error_type("Connection failed") for _ in range(3)], response]

    result = asyncio.run(_utils.fetch_url_async(_URL, retries=3))

    assert result == _utils.HttpResponse(status=200, content="ok")
    assert opener.open.call_count == 4
    assert backoff.await_args_list == [call(1), call(2), call(4)]
    assert response.closed


def test_stdlib_fetch_raises_the_last_connection_error_after_two_retries(opener: Mock, backoff: AsyncMock) -> None:
    errors = [URLError(f"Connection failure {index}") for index in range(3)]
    opener.open.side_effect = errors

    with pytest.raises(URLError) as raised:
        asyncio.run(_utils.fetch_url_async(_URL, retries=2))

    assert raised.value is errors[-1]
    assert opener.open.call_count == 3
    assert backoff.await_args_list == [call(1), call(2)]


@pytest.mark.parametrize("status", [403, 408])
def test_stdlib_fetch_retries_rejected_requests_and_closes_responses(
    status: int, opener: Mock, backoff: AsyncMock
) -> None:
    responses = [_response(status), _response(status), _response()]
    opener.open.side_effect = responses

    result = asyncio.run(_utils.fetch_url_async(_URL, retries=2))

    assert result == _utils.HttpResponse(status=200, content="ok")
    assert opener.open.call_count == 3
    assert backoff.await_args_list == [call(1), call(2)]
    assert all(response.closed for response in responses)


@pytest.mark.parametrize("status", [403, 408])
def test_stdlib_fetch_returns_the_last_rejection_after_two_retries(
    status: int, opener: Mock, backoff: AsyncMock
) -> None:
    responses = [_response(status, f"Rejected {index}") for index in range(3)]
    opener.open.side_effect = responses

    result = asyncio.run(_utils.fetch_url_async(_URL, retries=2))

    assert result == _utils.HttpResponse(status=status, content="Rejected 2")
    assert opener.open.call_count == 3
    assert backoff.await_args_list == [call(1), call(2)]
    assert all(response.closed for response in responses)


@pytest.mark.parametrize("status", [404, 429, 500])
def test_stdlib_fetch_does_not_retry_other_http_errors(status: int, opener: Mock, backoff: AsyncMock) -> None:
    response = _response(status)
    opener.open.side_effect = [response]

    result = asyncio.run(_utils.fetch_url_async(_URL, retries=2))

    assert result.status == status
    assert opener.open.call_count == 1
    backoff.assert_not_awaited()
    assert response.closed


def test_stdlib_fetch_does_not_retry_decoding_failures(opener: Mock, backoff: AsyncMock) -> None:
    response = _response()
    response.headers["Content-Encoding"] = "br"
    opener.open.return_value = response

    with pytest.raises(ValueError):
        asyncio.run(_utils.fetch_url_async(_URL, retries=2))

    assert opener.open.call_count == 1
    backoff.assert_not_awaited()
    assert response.closed


def test_stdlib_fetch_cancellation_during_backoff_stops_retries(opener: Mock, backoff: AsyncMock) -> None:
    opener.open.side_effect = URLError("Connection failed")
    backoff.side_effect = asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(_utils.fetch_url_async(_URL, retries=2))

    assert opener.open.call_count == 1
    backoff.assert_awaited_once_with(1)


@pytest.mark.parametrize("failures", [2, 3])
def test_get_info_multi_allows_exactly_two_retries(failures: int, opener: Mock, backoff: AsyncMock) -> None:
    responses = [_response(403) for _ in range(failures)]
    if failures == 2:
        responses.append(_response(content='{"data":[{"symbol":"FPT","floor":"HOSE","companyName":"FPT"}]}'))
    opener.open.side_effect = responses

    result = asyncio.run(_dnse.get_info_multi(["FPT"]))

    assert set(result) == ({"FPT"} if failures == 2 else set())
    assert opener.open.call_count == 3
    assert backoff.await_args_list == [call(1), call(2)]
    assert all(response.closed for response in responses)
