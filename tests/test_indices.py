import asyncio
import json
import logging
from datetime import datetime
from unittest.mock import AsyncMock, Mock

import pytest

from vfinance import _cache, indices
from vfinance._utils import HttpResponse
from vfinance.models import StockQuote


@pytest.fixture(autouse=True)
def reset_cache_domains(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_cache, "_domains", {})


@pytest.fixture
def lookup(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    lookup = AsyncMock()
    monkeypatch.setattr(indices._dnse, "get_index_members", lookup)
    return lookup


@pytest.mark.parametrize("index_code", ["VN30", "VN100", "HNX30", "VNIndex", "HOSE", "HNX", "UPCOM"])
def test_get_index_members_shares_cache_for_normalized_codes(index_code: str, lookup: AsyncMock) -> None:
    members = ["hose:ctg", " BID.VN ", "upcom:abc.z"]
    lookup.return_value = members
    first_code = f" {index_code.lower()} "

    for code in [first_code, index_code.upper(), index_code]:
        result = asyncio.run(indices.get_index_members(code))
        assert result == ["CTG", "BID", "ABC.Z"]
        assert result is not members

    lookup.assert_awaited_once_with(first_code)


@pytest.mark.parametrize(
    ("index_code", "exchange"),
    [
        ("VN30", "HOSE"),
        ("VN100", "HOSE"),
        ("HNX30", "HNX"),
        ("VNIndex", "HOSE"),
        ("HOSE", "HOSE"),
        ("HNX", "HNX"),
        ("UPCOM", "UPCOM"),
    ],
)
@pytest.mark.parametrize("include_exchange_prefix", [False, None, True])
def test_get_index_members_includes_exchange_prefix_when_keyword_is_supplied(
    index_code: str, exchange: str, include_exchange_prefix: object, lookup: AsyncMock
) -> None:
    lookup.return_value = ["hose:ctg", " BID.VN ", "upcom:abc.z", "ctg"]
    first_code = f" {index_code.lower()} "
    bare_members = ["CTG", "BID", "ABC.Z", "CTG"]
    expected = [f"{exchange}:{symbol}" for symbol in bare_members]

    result = asyncio.run(indices.get_index_members(first_code, include_exchange_prefix=include_exchange_prefix))
    assert result == expected
    result.clear()

    assert asyncio.run(indices.get_index_members(index_code.upper())) == bare_members
    assert (
        asyncio.run(indices.get_index_members(index_code, include_exchange_prefix=include_exchange_prefix)) == expected
    )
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

    prefixed = asyncio.run(indices.get_index_members("VN30", include_exchange_prefix=True))
    assert prefixed == ["HOSE:BID"]
    prefixed.clear()

    assert asyncio.run(indices.get_index_members(" VN30 ")) == ["BID"]
    lookup.assert_awaited_once_with("VN30")


@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [
        ({}, ["BID"]),
        ({"raise_on_error": False}, ["BID"]),
        ({"raise_on_error": True}, ["BID"]),
        ({"include_exchange_prefix": False}, ["HOSE:BID"]),
    ],
)
def test_get_index_members_retries_empty_results_without_logging(
    kwargs: dict[str, object],
    expected: list[str],
    lookup: AsyncMock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    lookup.side_effect = [[], ["BID"]]

    assert asyncio.run(indices.get_index_members("VN30", **kwargs)) == []
    assert asyncio.run(indices.get_index_members("vn30", **kwargs)) == expected
    assert asyncio.run(indices.get_index_members(" VN30 ", **kwargs)) == expected

    assert lookup.await_count == 2
    assert not [record for record in caplog.records if record.name == "vfinance.indices"]


def test_get_index_members_logs_failures_and_retries_without_caching(
    lookup: AsyncMock, caplog: pytest.LogCaptureFixture
) -> None:
    error = RuntimeError("Lookup failed")
    lookup.side_effect = [error, ["BID"]]

    assert asyncio.run(indices.get_index_members(" vn30 ")) == []
    assert asyncio.run(indices.get_index_members("VN30")) == ["BID"]
    assert lookup.await_count == 2

    (record,) = [record for record in caplog.records if record.name == "vfinance.indices"]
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
    (record,) = [record for record in caplog.records if record.name == "vfinance.indices"]
    assert record.exc_info is not None and record.exc_info[1] is error


def test_get_index_members_ignores_unrecognized_keywords(lookup: AsyncMock) -> None:
    lookup.return_value = ["BID"]

    assert asyncio.run(indices.get_index_members("VN30", unrelated=True, include_exchange=True)) == ["BID"]
    lookup.assert_awaited_once_with("VN30")


@pytest.mark.parametrize("index_code", [None, 123])
def test_get_index_members_returns_empty_for_non_string_input(index_code: object, lookup: AsyncMock) -> None:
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

    assert not [record for record in caplog.records if record.name == "vfinance.indices"]


def test_get_index_members_delegates_to_the_http_backed_adapter(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    members = ["CTG", "BID"]
    transport = AsyncMock(
        return_value=HttpResponse(
            status=200,
            content=json.dumps({"symbols": ["hose:ctg", "bid.VN"], "total": len(members)}),
        )
    )
    monkeypatch.setattr(indices._dnse._utils, "fetch_url_async", transport)

    assert asyncio.run(indices.get_index_members(" vn30 ")) == members
    assert asyncio.run(indices.get_index_members("VN30")) == members
    transport.assert_awaited_once_with("https://api.dnse.com.vn/chart-api/symbols?type=VN30")


@pytest.mark.parametrize("index_code", ["UNKNOWN", "", "HOSE:VN30", "VN30.VN"])
def test_get_index_members_returns_empty_for_unsupported_codes_without_fetching(
    index_code: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    transport = AsyncMock()
    monkeypatch.setattr(indices._dnse._utils, "fetch_url_async", transport)

    assert asyncio.run(indices.get_index_members(index_code, raise_on_error=True)) == []
    assert asyncio.run(indices.get_index_members(index_code, include_exchange_prefix=False, raise_on_error=True)) == []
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


@pytest.fixture
def index_quote() -> StockQuote:
    return StockQuote(
        timestamp=datetime.fromisoformat("2026-12-03T10:15:00+07:00"),
        exchange="HOSE",
        symbol="VN30",
        market_price=1753.25,
        open=1750.0,
        high=1755.75,
        low=1748.5,
        close=1753.25,
        volume=123456,
    )


@pytest.fixture
def quote_lookup(monkeypatch: pytest.MonkeyPatch, index_quote: StockQuote) -> AsyncMock:
    lookup = AsyncMock(return_value=index_quote)
    monkeypatch.setattr(indices._dnse, "get_index_quote", lookup)
    return lookup


@pytest.mark.parametrize("index", ["VN30", "VN100", "VNINDEX", "HNX", "HNX30", "UPCOM"])
def test_get_index_quote_shares_cache_for_normalized_codes(index: str, quote_lookup: AsyncMock) -> None:
    first_code = f" {index.lower()} "

    for code in [first_code, index, index.lower()]:
        assert asyncio.run(indices.get_index_quote(code)) is quote_lookup.return_value

    quote_lookup.assert_awaited_once_with(first_code)


def test_get_index_quote_refreshes_after_five_minutes(
    monkeypatch: pytest.MonkeyPatch, quote_lookup: AsyncMock, index_quote: StockQuote
) -> None:
    clock = Mock(return_value=100.0)
    monkeypatch.setattr(_cache, "monotonic", clock)
    refreshed = index_quote.model_copy(update={"market_price": 1754.0, "close": 1754.0})
    quote_lookup.side_effect = [index_quote, refreshed]

    assert asyncio.run(indices.get_index_quote("VN30")) is index_quote
    clock.return_value = 399.0
    assert asyncio.run(indices.get_index_quote("vn30")) is index_quote
    clock.return_value = 400.0
    assert asyncio.run(indices.get_index_quote(" VN30 ")) is refreshed
    assert quote_lookup.await_count == 2


def test_get_index_quote_keeps_indices_and_membership_separate(
    quote_lookup: AsyncMock, lookup: AsyncMock, index_quote: StockQuote
) -> None:
    other_quote = index_quote.model_copy(update={"symbol": "HNX30", "exchange": "HNX"})
    quote_lookup.side_effect = [index_quote, other_quote]
    lookup.return_value = ["BID"]

    assert asyncio.run(indices.get_index_members("VN30")) == ["BID"]
    assert asyncio.run(indices.get_index_quote("VN30")) is index_quote
    assert asyncio.run(indices.get_index_quote("HNX30")) is other_quote
    assert asyncio.run(indices.get_index_quote("vn30")) is index_quote
    assert asyncio.run(indices.get_index_members("vn30")) == ["BID"]
    assert quote_lookup.await_count == 2
    lookup.assert_awaited_once()


def test_get_index_quote_retries_unavailable_quotes_without_logging(
    quote_lookup: AsyncMock, index_quote: StockQuote, caplog: pytest.LogCaptureFixture
) -> None:
    quote_lookup.side_effect = [None, index_quote]

    assert asyncio.run(indices.get_index_quote("VN30", raise_on_error=False)) is None
    assert asyncio.run(indices.get_index_quote("vn30")) is index_quote
    assert asyncio.run(indices.get_index_quote(" VN30 ")) is index_quote
    assert quote_lookup.await_count == 2
    assert not [record for record in caplog.records if record.name == "vfinance.indices"]


def test_get_index_quote_logs_and_retries_failures_without_caching(
    quote_lookup: AsyncMock, index_quote: StockQuote, caplog: pytest.LogCaptureFixture
) -> None:
    error = RuntimeError("Lookup failed")
    quote_lookup.side_effect = [error, index_quote]

    assert asyncio.run(indices.get_index_quote(" vn30 ")) is None
    assert asyncio.run(indices.get_index_quote("VN30")) is index_quote
    assert asyncio.run(indices.get_index_quote("vn30")) is index_quote
    assert quote_lookup.await_count == 2
    (record,) = [record for record in caplog.records if record.name == "vfinance.indices"]
    assert record.levelno == logging.ERROR
    assert record.exc_info is not None and record.exc_info[1] is error
    assert " vn30 " in record.getMessage()
    assert "RuntimeError: Lookup failed" in record.getMessage()


@pytest.mark.parametrize("raise_on_error", [False, None, True])
def test_get_index_quote_raises_the_logged_original_error_when_keyword_is_supplied(
    raise_on_error: object, quote_lookup: AsyncMock, caplog: pytest.LogCaptureFixture
) -> None:
    error = RuntimeError("Lookup failed")
    quote_lookup.side_effect = error

    with pytest.raises(RuntimeError) as raised:
        asyncio.run(indices.get_index_quote("VN30", raise_on_error=raise_on_error))

    assert raised.value is error
    (record,) = [record for record in caplog.records if record.name == "vfinance.indices"]
    assert record.exc_info is not None and record.exc_info[1] is error


@pytest.mark.parametrize("index", [None, 123])
def test_get_index_quote_handles_non_string_input_before_fetching(index: object, quote_lookup: AsyncMock) -> None:
    assert asyncio.run(indices.get_index_quote(index)) is None  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="index must be a string"):
        asyncio.run(indices.get_index_quote(index, raise_on_error=False))  # type: ignore[arg-type]
    quote_lookup.assert_not_awaited()


@pytest.mark.parametrize("index", ["", "HOSE", "UNKNOWN", "HOSE:VN30", "VN30.VN"])
def test_get_index_quote_returns_none_for_unsupported_codes_without_http(
    index: str, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    transport = AsyncMock()
    monkeypatch.setattr(indices._dnse._utils, "fetch_url_async", transport)

    assert asyncio.run(indices.get_index_quote(index, raise_on_error=True)) is None
    transport.assert_not_awaited()
    assert not [record for record in caplog.records if record.name == "vfinance.indices"]


@pytest.mark.parametrize("kwargs", [{}, {"raise_on_error": False}])
def test_get_index_quote_propagates_cancellation_without_logging(
    kwargs: dict[str, object], quote_lookup: AsyncMock, index_quote: StockQuote, caplog: pytest.LogCaptureFixture
) -> None:
    error = asyncio.CancelledError()
    quote_lookup.side_effect = [error, index_quote]

    with pytest.raises(asyncio.CancelledError) as raised:
        asyncio.run(indices.get_index_quote("VN30", **kwargs))
    assert raised.value is error
    assert asyncio.run(indices.get_index_quote("VN30")) is index_quote
    assert quote_lookup.await_count == 2
    assert not [record for record in caplog.records if record.name == "vfinance.indices"]


def test_get_index_quote_ignores_unrecognized_keywords(quote_lookup: AsyncMock, index_quote: StockQuote) -> None:
    assert asyncio.run(indices.get_index_quote("VN30", unrelated=True, include_exchange_prefix=True)) is index_quote
    quote_lookup.assert_awaited_once_with("VN30")


def test_get_index_quote_delegates_to_the_http_backed_adapter(
    monkeypatch: pytest.MonkeyPatch, index_quote: StockQuote
) -> None:
    transport = AsyncMock(
        return_value=HttpResponse(
            status=200,
            content=json.dumps(
                {
                    "t": [int(index_quote.timestamp.timestamp())],
                    "o": [index_quote.open],
                    "h": [index_quote.high],
                    "l": [index_quote.low],
                    "c": [index_quote.close],
                    "v": [index_quote.volume],
                }
            ),
        )
    )
    monkeypatch.setattr(indices._dnse._utils, "fetch_url_async", transport)

    assert asyncio.run(indices.get_index_quote(" vn30 ", raise_on_error=True)) == index_quote
    assert asyncio.run(indices.get_index_quote("VN30")) == index_quote
    transport.assert_awaited_once()
    assert (
        transport.await_args_list[0]
        .args[0]
        .startswith("https://api.dnse.com.vn/chart-api/v2/ohlcs/index?symbol=VN30&resolution=1&")
    )


@pytest.fixture
def sector_lookup(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    monkeypatch.setattr(
        indices._dnse,
        "DNSE_GICS_SECTORS",
        {
            "NG\u00c2N H\u00c0NG": "ngan-hang",
            "B\u1ea4T \u0110\u1ed8NG S\u1ea2N": "quan-ly-va-phat-trien-bat-dong-san",
        },
    )
    lookup = AsyncMock(return_value=["BID", "ACB"])
    monkeypatch.setattr(indices._dnse, "get_sector_members", lookup)
    return lookup


@pytest.mark.parametrize(
    ("sector", "slug"),
    [
        ("ng\u00e2n h\u00e0ng", "ngan-hang"),
        (" NG\u00c2N,  H\u00c0NG! ", "ngan-hang"),
        ("Ng\u00e2n\u2014H\u00e0ng", "ngan-hang"),
        (" NGAN-HANG ", "ngan-hang"),
        ("\tNgan__+ / Hang.\n", "ngan-hang"),
        (
            "b\u1ea5t \u0111\u1ed9ng s\u1ea3n",
            "quan-ly-va-phat-trien-bat-dong-san",
        ),
        (
            " QUAN.LY_VA / PHAT TRIEN--BAT DONG SAN ",
            "quan-ly-va-phat-trien-bat-dong-san",
        ),
    ],
)
def test_get_sector_members_shares_cache_for_normalized_names_and_slugs(
    sector: str, slug: str, sector_lookup: AsyncMock
) -> None:
    sector_lookup.return_value = [" HOSE:bid ", "acb.vn", "upcom:abc.z"]

    for value in [sector, slug]:
        result = asyncio.run(indices.get_sector_members(value, unrelated=True))
        assert result == ["BID", "ACB", "ABC.Z"]
        assert result is not sector_lookup.return_value

    sector_lookup.assert_awaited_once_with(slug)


@pytest.mark.parametrize(
    ("sectors", "expected"),
    [
        (
            {
                "NG\u00c2N H\u00c0NG": "ngan-hang",
                "B\u1ea4T \u0110\u1ed8NG S\u1ea2N": "quan-ly-va-phat-trien-bat-dong-san",
            },
            {
                "ngan-hang": "NG\u00c2N H\u00c0NG",
                "quan-ly-va-phat-trien-bat-dong-san": "B\u1ea4T \u0110\u1ed8NG S\u1ea2N",
            },
        ),
        ({}, {}),
    ],
)
def test_get_sector_list_returns_independent_slug_to_name_mappings(
    sectors: dict[str, str], expected: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(indices._dnse, "DNSE_GICS_SECTORS", sectors)

    result = asyncio.run(indices.get_sector_list())

    assert result == expected
    result.clear()
    result["custom-slug"] = "Custom sector"
    assert asyncio.run(indices.get_sector_list()) == expected


def test_get_sector_members_prefers_a_matching_name_over_a_slug(
    monkeypatch: pytest.MonkeyPatch, sector_lookup: AsyncMock
) -> None:
    monkeypatch.setattr(
        indices._dnse,
        "DNSE_GICS_SECTORS",
        {"BANKING": "ngan-hang", "OTHER": "banking"},
    )

    assert asyncio.run(indices.get_sector_members("banking")) == ["BID", "ACB"]
    sector_lookup.assert_awaited_once_with("ngan-hang")


def test_get_sector_members_refreshes_after_seven_days(
    monkeypatch: pytest.MonkeyPatch, sector_lookup: AsyncMock
) -> None:
    clock = Mock(return_value=100.0)
    monkeypatch.setattr(_cache, "monotonic", clock)
    sector_lookup.side_effect = [["BID"], ["BID", "CTG"]]

    assert asyncio.run(indices.get_sector_members("ng\u00e2n h\u00e0ng")) == ["BID"]
    clock.return_value = 100.0 + 604799
    assert asyncio.run(indices.get_sector_members("NGAN HANG")) == ["BID"]
    clock.return_value = 100.0 + 604800
    assert asyncio.run(indices.get_sector_members("ngan-hang")) == ["BID", "CTG"]

    assert sector_lookup.await_count == 2


def test_get_sector_members_keeps_each_sector_separate(
    sector_lookup: AsyncMock,
) -> None:
    sector_lookup.side_effect = [["BID"], ["VIC"]]

    for sector, expected in [
        ("ngan-hang", ["BID"]),
        ("b\u1ea5t \u0111\u1ed9ng s\u1ea3n", ["VIC"]),
        ("NG\u00c2N H\u00c0NG", ["BID"]),
        ("quan-ly-va-phat-trien-bat-dong-san", ["VIC"]),
    ]:
        assert asyncio.run(indices.get_sector_members(sector)) == expected

    assert sector_lookup.await_count == 2


def test_get_sector_members_returns_lists_independent_of_the_cache(
    sector_lookup: AsyncMock,
) -> None:
    first = asyncio.run(indices.get_sector_members("ngan-hang"))
    first.clear()
    second = asyncio.run(indices.get_sector_members("NGAN HANG"))
    second.append("CTG")

    assert asyncio.run(indices.get_sector_members("ng\u00e2n h\u00e0ng")) == [
        "BID",
        "ACB",
    ]
    sector_lookup.assert_awaited_once_with("ngan-hang")


def test_get_sector_members_retries_empty_results_without_logging(
    sector_lookup: AsyncMock, caplog: pytest.LogCaptureFixture
) -> None:
    sector_lookup.side_effect = [[], ["BID"]]

    assert asyncio.run(indices.get_sector_members("ngan-hang", raise_on_error=True)) == []
    assert asyncio.run(indices.get_sector_members("NGAN HANG")) == ["BID"]
    assert asyncio.run(indices.get_sector_members("ngan-hang")) == ["BID"]

    assert sector_lookup.await_count == 2
    assert not [record for record in caplog.records if record.name == "vfinance.indices"]


def test_get_sector_members_logs_failures_and_retries_without_caching(
    sector_lookup: AsyncMock, caplog: pytest.LogCaptureFixture
) -> None:
    error = RuntimeError("Lookup failed")
    sector_lookup.side_effect = [error, ["BID"]]

    assert asyncio.run(indices.get_sector_members(" ngan-hang ")) == []
    assert asyncio.run(indices.get_sector_members("ngan-hang")) == ["BID"]
    assert sector_lookup.await_count == 2

    (record,) = [record for record in caplog.records if record.name == "vfinance.indices"]
    assert record.levelno == logging.ERROR
    assert record.exc_info is not None and record.exc_info[1] is error
    assert " ngan-hang " in record.getMessage()
    assert "RuntimeError: Lookup failed" in record.getMessage()


@pytest.mark.parametrize("raise_on_error", [False, None, True])
def test_get_sector_members_raises_the_logged_original_error_when_keyword_is_supplied(
    raise_on_error: object, sector_lookup: AsyncMock, caplog: pytest.LogCaptureFixture
) -> None:
    error = RuntimeError("Lookup failed")
    sector_lookup.side_effect = error

    with pytest.raises(RuntimeError) as raised:
        asyncio.run(indices.get_sector_members("ngan-hang", raise_on_error=raise_on_error))

    assert raised.value is error
    (record,) = [record for record in caplog.records if record.name == "vfinance.indices"]
    assert record.exc_info is not None and record.exc_info[1] is error


@pytest.mark.parametrize("sector", [None, 123])
def test_get_sector_members_returns_empty_for_non_string_input(sector: object, sector_lookup: AsyncMock) -> None:
    assert asyncio.run(indices.get_sector_members(sector)) == []  # type: ignore[arg-type]
    sector_lookup.assert_not_awaited()


def test_get_sector_members_raises_input_errors_when_keyword_is_supplied(
    sector_lookup: AsyncMock,
) -> None:
    with pytest.raises(TypeError, match="sector must be a string"):
        asyncio.run(indices.get_sector_members(None, raise_on_error=False))  # type: ignore[arg-type]

    sector_lookup.assert_not_awaited()


@pytest.mark.parametrize("sector", ["UNKNOWN", "", " : ;\t", "information technology"])
def test_get_sector_members_returns_empty_for_unsupported_sectors_without_lookup(
    sector: str, sector_lookup: AsyncMock
) -> None:
    assert asyncio.run(indices.get_sector_members(sector, raise_on_error=True)) == []
    sector_lookup.assert_not_awaited()


def test_get_sector_members_returns_empty_when_mapping_is_unavailable(
    monkeypatch: pytest.MonkeyPatch, sector_lookup: AsyncMock
) -> None:
    monkeypatch.setattr(indices._dnse, "DNSE_GICS_SECTORS", {})

    assert asyncio.run(indices.get_sector_members("ngan-hang")) == []
    sector_lookup.assert_not_awaited()


@pytest.mark.parametrize("kwargs", [{}, {"raise_on_error": False}])
def test_get_sector_members_propagates_cancellation(
    kwargs: dict[str, object],
    sector_lookup: AsyncMock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    sector_lookup.side_effect = asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(indices.get_sector_members("ngan-hang", **kwargs))

    assert not [record for record in caplog.records if record.name == "vfinance.indices"]


@pytest.mark.parametrize(
    "failure",
    [HttpResponse(status=503, content="Unavailable"), TimeoutError("Timed out")],
)
def test_get_sector_members_delegates_to_the_adapter_and_retries_failures(
    failure: HttpResponse | Exception, monkeypatch: pytest.MonkeyPatch
) -> None:
    members = ["BID", "ACB"]
    transport = AsyncMock(
        side_effect=[
            failure,
            HttpResponse(status=200, content=json.dumps({"symbols": ["hose:bid", "acb.vn"]})),
        ]
    )
    monkeypatch.setattr(indices._dnse._utils, "fetch_url_async", transport)

    assert asyncio.run(indices.get_sector_members("ng\u00e2n h\u00e0ng")) == []
    assert asyncio.run(indices.get_sector_members("NGAN HANG")) == members
    assert asyncio.run(indices.get_sector_members("ngan-hang")) == members
    assert transport.await_count == 2
    transport.assert_awaited_with("https://api.dnse.com.vn/market-api/gics/sectors/ngan-hang")


@pytest.mark.parametrize(
    ("method_name", "identifier"),
    [("get_index_members", "VN30"), ("get_sector_members", "ngan-hang")],
)
def test_get_members_rejects_malformed_tickers_without_caching(
    method_name: str, identifier: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    lookup = AsyncMock(side_effect=[["HOSE:BID", "INVALID,TICKER"], ["BID.VN"]])
    monkeypatch.setattr(indices._dnse, method_name, lookup)
    monkeypatch.setattr(indices._dnse, "DNSE_GICS_SECTORS", {"BANKING": "ngan-hang"})
    get_members = getattr(indices, method_name)

    assert asyncio.run(get_members(identifier)) == []
    assert asyncio.run(get_members(identifier)) == ["BID"]
    assert lookup.await_count == 2


@pytest.mark.parametrize(
    ("method_name", "identifier"),
    [("get_index_members", "VN30"), ("get_sector_members", "ngan-hang")],
)
def test_get_members_raises_for_malformed_tickers_when_keyword_is_supplied(
    method_name: str, identifier: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    lookup = AsyncMock(side_effect=[["HOSE:BID", "INVALID,TICKER"], ["BID.VN"]])
    monkeypatch.setattr(indices._dnse, method_name, lookup)
    monkeypatch.setattr(indices._dnse, "DNSE_GICS_SECTORS", {"BANKING": "ngan-hang"})
    get_members = getattr(indices, method_name)

    with pytest.raises(ValueError):
        asyncio.run(get_members(identifier, raise_on_error=False))

    assert asyncio.run(get_members(identifier)) == ["BID"]
    assert lookup.await_count == 2
