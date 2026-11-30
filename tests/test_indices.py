import asyncio
import json
import logging
from unittest.mock import AsyncMock, Mock

import pytest

from vfinance import _cache, indices
from vfinance._utils import HttpResponse


@pytest.fixture(autouse=True)
def reset_cache_domains(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_cache, "_domains", {})


@pytest.fixture
def lookup(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    lookup = AsyncMock()
    monkeypatch.setattr(indices._dnse, "get_index_members", lookup)
    return lookup


@pytest.mark.parametrize(
    "index_code", ["VN30", "VN100", "HNX30", "VNIndex", "HOSE", "HNX", "UPCOM"]
)
def test_get_index_members_shares_cache_for_normalized_codes(
    index_code: str, lookup: AsyncMock
) -> None:
    members = ["CTG", "BID"]
    lookup.return_value = members
    first_code = f" {index_code.lower()} "

    for code in [first_code, index_code.upper(), index_code]:
        result = asyncio.run(indices.get_index_members(code))
        assert result == members
        assert result is not members

    lookup.assert_awaited_once_with(first_code)


@pytest.mark.parametrize(
    ("index_code", "ttl"),
    [
        ("VN30", 604800),
        ("VN100", 604800),
        ("HNX30", 604800),
        ("VNIndex", 86400),
        ("HOSE", 86400),
        ("HNX", 86400),
        ("UPCOM", 86400),
    ],
)
def test_get_index_members_refreshes_after_its_cache_lifetime(
    index_code: str,
    ttl: int,
    monkeypatch: pytest.MonkeyPatch,
    lookup: AsyncMock,
) -> None:
    clock = Mock(return_value=100.0)
    monkeypatch.setattr(_cache, "monotonic", clock)
    lookup.side_effect = [["BID"], ["BID", "CTG"]]

    assert asyncio.run(indices.get_index_members(index_code)) == ["BID"]
    clock.return_value = 100.0 + ttl - 1
    assert asyncio.run(indices.get_index_members(index_code.lower())) == ["BID"]
    clock.return_value = 100.0 + ttl
    assert asyncio.run(indices.get_index_members(f" {index_code} ")) == ["BID", "CTG"]

    assert lookup.await_count == 2


def test_get_index_members_keeps_each_index_separate(lookup: AsyncMock) -> None:
    lookup.side_effect = [["BID"], ["SHB"]]

    for code, expected in [
        ("VN30", ["BID"]),
        ("HNX30", ["SHB"]),
        ("vn30", ["BID"]),
        ("hnx30", ["SHB"]),
    ]:
        assert asyncio.run(indices.get_index_members(code)) == expected

    assert lookup.await_count == 2


def test_get_index_members_returns_lists_independent_of_the_cache(
    lookup: AsyncMock,
) -> None:
    lookup.return_value = ["BID"]

    first = asyncio.run(indices.get_index_members("VN30"))
    first.clear()
    second = asyncio.run(indices.get_index_members("vn30"))
    second.append("CTG")

    assert asyncio.run(indices.get_index_members(" VN30 ")) == ["BID"]
    lookup.assert_awaited_once_with("VN30")


@pytest.mark.parametrize(
    "kwargs", [{}, {"raise_on_error": False}, {"raise_on_error": True}]
)
def test_get_index_members_retries_empty_results_without_logging(
    kwargs: dict[str, object],
    lookup: AsyncMock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    lookup.side_effect = [[], ["BID"]]

    assert asyncio.run(indices.get_index_members("VN30", **kwargs)) == []
    assert asyncio.run(indices.get_index_members("vn30", **kwargs)) == ["BID"]
    assert asyncio.run(indices.get_index_members(" VN30 ", **kwargs)) == ["BID"]

    assert lookup.await_count == 2
    assert not [
        record for record in caplog.records if record.name == "vfinance.indices"
    ]


def test_get_index_members_logs_failures_and_retries_without_caching(
    lookup: AsyncMock, caplog: pytest.LogCaptureFixture
) -> None:
    error = RuntimeError("Lookup failed")
    lookup.side_effect = [error, ["BID"]]

    assert asyncio.run(indices.get_index_members(" vn30 ")) == []
    assert asyncio.run(indices.get_index_members("VN30")) == ["BID"]
    assert lookup.await_count == 2

    (record,) = [
        record for record in caplog.records if record.name == "vfinance.indices"
    ]
    assert record.levelno == logging.ERROR
    assert record.exc_info is not None and record.exc_info[1] is error
    assert " vn30 " in record.getMessage()
    assert "RuntimeError: Lookup failed" in record.getMessage()


@pytest.mark.parametrize("raise_on_error", [False, None, True])
def test_get_index_members_raises_the_logged_original_error_when_keyword_is_supplied(
    raise_on_error: object, lookup: AsyncMock, caplog: pytest.LogCaptureFixture
) -> None:
    error = RuntimeError("Lookup failed")
    lookup.side_effect = error

    with pytest.raises(RuntimeError) as raised:
        asyncio.run(indices.get_index_members("VN30", raise_on_error=raise_on_error))

    assert raised.value is error
    lookup.assert_awaited_once_with("VN30")
    (record,) = [
        record for record in caplog.records if record.name == "vfinance.indices"
    ]
    assert record.exc_info is not None and record.exc_info[1] is error


def test_get_index_members_ignores_unrecognized_keywords(lookup: AsyncMock) -> None:
    lookup.return_value = ["BID"]

    assert asyncio.run(indices.get_index_members("VN30", unrelated=True)) == ["BID"]
    lookup.assert_awaited_once_with("VN30")


@pytest.mark.parametrize("index_code", [None, 123])
def test_get_index_members_returns_empty_for_non_string_input(
    index_code: object, lookup: AsyncMock
) -> None:
    assert asyncio.run(indices.get_index_members(index_code)) == []  # type: ignore[arg-type]
    lookup.assert_not_awaited()


def test_get_index_members_raises_input_errors_when_keyword_is_supplied(
    lookup: AsyncMock,
) -> None:
    with pytest.raises(TypeError, match="index_code must be a string"):
        asyncio.run(indices.get_index_members(None, raise_on_error=False))  # type: ignore[arg-type]

    lookup.assert_not_awaited()


@pytest.mark.parametrize("kwargs", [{}, {"raise_on_error": False}])
def test_get_index_members_propagates_cancellation(
    kwargs: dict[str, object],
    lookup: AsyncMock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    lookup.side_effect = asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(indices.get_index_members("VN30", **kwargs))

    assert not [
        record for record in caplog.records if record.name == "vfinance.indices"
    ]


def test_get_index_members_delegates_to_the_http_backed_adapter(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    members = ["CTG", "BID"]
    transport = AsyncMock(
        return_value=HttpResponse(
            status=200,
            content=json.dumps({"symbols": members, "total": len(members)}),
        )
    )
    monkeypatch.setattr(indices._dnse._utils, "fetch_url_async", transport)

    assert asyncio.run(indices.get_index_members(" vn30 ")) == members
    assert asyncio.run(indices.get_index_members("VN30")) == members
    transport.assert_awaited_once_with(
        "https://api.dnse.com.vn/chart-api/symbols?type=VN30"
    )


@pytest.mark.parametrize("index_code", ["UNKNOWN", "", "HOSE:VN30", "VN30.VN"])
def test_get_index_members_returns_empty_for_unsupported_codes_without_fetching(
    index_code: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    transport = AsyncMock()
    monkeypatch.setattr(indices._dnse._utils, "fetch_url_async", transport)

    assert asyncio.run(indices.get_index_members(index_code, raise_on_error=True)) == []
    transport.assert_not_awaited()


@pytest.mark.parametrize(
    "failure",
    [HttpResponse(status=503, content="Unavailable"), TimeoutError("Timed out")],
)
def test_get_index_members_retries_adapter_failures_as_empty_results(
    failure: HttpResponse | Exception, monkeypatch: pytest.MonkeyPatch
) -> None:
    transport = AsyncMock(
        side_effect=[
            failure,
            HttpResponse(status=200, content=json.dumps({"symbols": ["BID"]})),
        ]
    )
    monkeypatch.setattr(indices._dnse._utils, "fetch_url_async", transport)

    assert asyncio.run(indices.get_index_members("VN30", raise_on_error=True)) == []
    assert asyncio.run(indices.get_index_members("vn30")) == ["BID"]
    assert transport.await_count == 2
