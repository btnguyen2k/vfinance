import asyncio
import json
import logging
from datetime import UTC, datetime, timedelta, timezone, tzinfo
from unittest.mock import AsyncMock, Mock, call

import pytest

from vfinance import _cache, stocks, utils
from vfinance._utils import HttpResponse
from vfinance.models import CorpAction, StockQuote, SymbolInfo


@pytest.fixture(autouse=True)
def reset_cache_domains(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_cache, "_domains", {})


@pytest.fixture
def lookup(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    lookup = AsyncMock()
    monkeypatch.setattr(stocks._dnse, "get_info", lookup)
    return lookup


@pytest.fixture
def profile() -> SymbolInfo:
    return SymbolInfo(
        exchange="HOSE",
        symbol="FPT",
        name="CTCP FPT",
        overview="",
        symbol_type="STOCK",
        index_code="VN30",
    )


@pytest.mark.parametrize("ticker", ["FPT", "hose:fpt", "FPT.VN"])
def test_get_info_returns_the_adapter_profile(ticker: str, lookup: AsyncMock, profile: SymbolInfo) -> None:
    lookup.return_value = profile

    assert asyncio.run(stocks.get_info(ticker)) is profile
    lookup.assert_awaited_once_with(ticker)


@pytest.mark.parametrize("code", ["FPT", "ABC.Z"])
def test_get_info_shares_cached_profiles_for_normalized_tickers(
    code: str, lookup: AsyncMock, profile: SymbolInfo
) -> None:
    profile = profile.model_copy(update={"symbol": code})
    lookup.return_value = profile
    first_ticker = f" hose:{code.lower()} "

    for ticker in [first_ticker, f"{code}.VN", code]:
        assert asyncio.run(stocks.get_info(ticker)) is profile

    lookup.assert_awaited_once_with(first_ticker)
    assert _cache.get("SYMBOL-INFO", code) is profile


def test_get_info_refreshes_after_24_hours(
    monkeypatch: pytest.MonkeyPatch, lookup: AsyncMock, profile: SymbolInfo
) -> None:
    clock = Mock(return_value=100.0)
    monkeypatch.setattr(_cache, "monotonic", clock)
    updated = profile.model_copy(update={"name": "Updated company name"})
    lookup.side_effect = [profile, updated]

    assert asyncio.run(stocks.get_info("FPT")) is profile
    clock.return_value = 100.0 + 86400 - 1
    assert asyncio.run(stocks.get_info("hose:fpt")) is profile
    clock.return_value = 100.0 + 86400
    assert asyncio.run(stocks.get_info("FPT.VN")) is updated

    assert lookup.await_count == 2


@pytest.mark.parametrize("kwargs", [{}, {"raise_on_error": False}, {"raise_on_error": True}])
def test_get_info_returns_none_for_missing_symbols(
    kwargs: dict[str, object], lookup: AsyncMock, caplog: pytest.LogCaptureFixture
) -> None:
    lookup.return_value = None

    assert asyncio.run(stocks.get_info("UNKNOWN", **kwargs)) is None
    lookup.assert_awaited_once_with("UNKNOWN")
    assert not [record for record in caplog.records if record.name == "vfinance.stocks"]


def test_get_info_retries_missing_profiles(lookup: AsyncMock, profile: SymbolInfo) -> None:
    lookup.side_effect = [None, profile]

    assert asyncio.run(stocks.get_info("FPT")) is None
    assert asyncio.run(stocks.get_info("FPT.VN")) is profile
    assert asyncio.run(stocks.get_info("hose:fpt")) is profile

    assert lookup.await_count == 2


@pytest.mark.parametrize(
    "error",
    [
        RuntimeError("HTTP 503"),
        ValueError("Invalid profile"),
        TypeError("ticker must be a string"),
        TimeoutError("Request timed out"),
    ],
)
def test_get_info_returns_none_for_lookup_failures(
    error: Exception,
    lookup: AsyncMock,
    profile: SymbolInfo,
    caplog: pytest.LogCaptureFixture,
) -> None:
    lookup.side_effect = [error, profile]

    assert asyncio.run(stocks.get_info("FPT")) is None
    lookup.assert_awaited_once_with("FPT")
    assert asyncio.run(stocks.get_info("FPT.VN")) is profile
    assert lookup.await_count == 2

    (record,) = [record for record in caplog.records if record.name == "vfinance.stocks"]
    assert record.levelno == logging.ERROR
    assert record.exc_info is not None and record.exc_info[1] is error
    assert "FPT" in record.getMessage()
    assert f"{type(error).__name__}: {error}" in record.getMessage()


@pytest.mark.parametrize("raise_on_error", [False, None, 0, "", True, object()])
def test_get_info_raises_the_logged_original_error_when_keyword_is_supplied(
    raise_on_error: object, lookup: AsyncMock, caplog: pytest.LogCaptureFixture
) -> None:
    error = RuntimeError("Lookup failed")
    lookup.side_effect = error

    with pytest.raises(RuntimeError) as raised:
        asyncio.run(stocks.get_info("FPT", raise_on_error=raise_on_error))

    assert raised.value is error
    lookup.assert_awaited_once_with("FPT")
    (record,) = [record for record in caplog.records if record.name == "vfinance.stocks"]
    assert record.exc_info is not None and record.exc_info[1] is error
    assert "FPT" in record.getMessage()
    assert "RuntimeError: Lookup failed" in record.getMessage()


def test_get_info_ignores_unrecognized_keywords(lookup: AsyncMock) -> None:
    lookup.side_effect = RuntimeError("Lookup failed")

    assert asyncio.run(stocks.get_info("FPT", unrelated=True)) is None
    lookup.assert_awaited_once_with("FPT")


@pytest.mark.parametrize("ticker", ["", "HOSE:FPT.VN", None, 123])
def test_get_info_rejects_invalid_tickers_before_using_the_cache(
    ticker: object, lookup: AsyncMock, profile: SymbolInfo
) -> None:
    _cache.set("SYMBOL-INFO", "FPT", profile)

    assert asyncio.run(stocks.get_info(ticker)) is None  # type: ignore[arg-type]
    lookup.assert_not_awaited()


@pytest.mark.parametrize(
    ("ticker", "error_type"),
    [
        ("", ValueError),
        ("HOSE:FPT.VN", ValueError),
        (None, TypeError),
        (123, TypeError),
    ],
)
def test_get_info_raises_input_errors_when_keyword_is_supplied(
    ticker: object, error_type: type[Exception], lookup: AsyncMock
) -> None:
    with pytest.raises(error_type):
        asyncio.run(stocks.get_info(ticker, raise_on_error=False))  # type: ignore[arg-type]

    lookup.assert_not_awaited()


@pytest.mark.parametrize("kwargs", [{}, {"raise_on_error": False}])
def test_get_info_propagates_cancellation(
    kwargs: dict[str, object], lookup: AsyncMock, caplog: pytest.LogCaptureFixture
) -> None:
    lookup.side_effect = asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(stocks.get_info("FPT", **kwargs))
    assert not [record for record in caplog.records if record.name == "vfinance.stocks"]


@pytest.fixture
def multi_lookup(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    lookup = AsyncMock()
    monkeypatch.setattr(stocks._dnse, "get_info_multi", lookup)
    return lookup


def test_get_info_multi_fetches_only_uncached_normalized_tickers(
    lookup: AsyncMock, multi_lookup: AsyncMock, profile: SymbolInfo
) -> None:
    lookup.return_value = profile
    bid = profile.model_copy(update={"symbol": "BID", "name": "BID"})
    dotted = profile.model_copy(update={"symbol": "ABC.Z", "exchange": "UPCOM"})
    multi_lookup.return_value = {"ABC.Z": dotted, "BID": bid}
    assert asyncio.run(stocks.get_info("fpt.vn")) is profile

    tickers = [" bid.VN ", "HOSE:fpt", "upcom:abc.z", "FPT", "BID", "abc.z.vn", None, "", "HOSE:FPT.VN"]
    result = asyncio.run(stocks.get_info_multi(tickers))  # type: ignore[arg-type]
    assert result == {"BID": bid, "FPT": profile, "ABC.Z": dotted}
    multi_lookup.assert_awaited_once_with(["BID", "ABC.Z"])
    result.clear()

    assert asyncio.run(stocks.get_info_multi(["FPT.VN", "BID", "HOSE:ABC.Z"])) == {
        "FPT": profile,
        "BID": bid,
        "ABC.Z": dotted,
    }
    assert asyncio.run(stocks.get_info("HOSE:BID")) is bid
    assert asyncio.run(stocks.get_info("ABC.Z.VN")) is dotted
    assert asyncio.run(stocks.get_info_multi(["BID", "FPT", "ABC.Z"], include_exchange_prefix=False)) == {
        "HOSE:BID": bid,
        "HOSE:FPT": profile,
        "UPCOM:ABC.Z": dotted,
    }
    multi_lookup.assert_awaited_once_with(["BID", "ABC.Z"])
    lookup.assert_awaited_once_with("fpt.vn")


@pytest.mark.parametrize("include_exchange_prefix", [False, None, True])
def test_get_info_multi_includes_exchange_prefix_when_keyword_is_supplied(
    include_exchange_prefix: object, lookup: AsyncMock, multi_lookup: AsyncMock, profile: SymbolInfo
) -> None:
    lookup.return_value = profile
    hnx = profile.model_copy(update={"symbol": "SHS", "exchange": "HNX"})
    upcom = profile.model_copy(update={"symbol": "ABC.Z", "exchange": "UPCOM"})
    multi_lookup.return_value = {"SHS": hnx, "ABC.Z": upcom}
    assert asyncio.run(stocks.get_info("FPT")) is profile
    expected = {"HOSE:FPT": profile, "HNX:SHS": hnx, "UPCOM:ABC.Z": upcom}

    result = asyncio.run(
        stocks.get_info_multi(
            ["upcom:fpt", "hose:shs", "hose:abc.z", "SHS.VN"],
            include_exchange_prefix=include_exchange_prefix,
        )
    )
    assert result == expected
    result.clear()

    assert asyncio.run(stocks.get_info_multi(["FPT.VN", "SHS", "ABC.Z"])) == {
        "FPT": profile,
        "SHS": hnx,
        "ABC.Z": upcom,
    }
    assert (
        asyncio.run(stocks.get_info_multi(["FPT", "SHS", "ABC.Z"], include_exchange_prefix=include_exchange_prefix))
        == expected
    )
    assert asyncio.run(stocks.get_info("HNX:SHS")) is hnx
    multi_lookup.assert_awaited_once_with(["SHS", "ABC.Z"])
    lookup.assert_awaited_once_with("FPT")


@pytest.mark.parametrize("tickers", [[], ["", None, 123, "HOSE:FPT.VN"]])
def test_get_info_multi_returns_empty_for_empty_or_invalid_entries(
    tickers: list[object], multi_lookup: AsyncMock, caplog: pytest.LogCaptureFixture
) -> None:
    assert (
        asyncio.run(stocks.get_info_multi(tickers, include_exchange_prefix=False, raise_on_error=False)) == {}  # type: ignore[arg-type]
    )

    multi_lookup.assert_not_awaited()
    assert not [record for record in caplog.records if record.name == "vfinance.stocks"]


@pytest.mark.parametrize("tickers", [None, "FPT", ("FPT",)])
def test_get_info_multi_rejects_non_list_input(tickers: object, multi_lookup: AsyncMock) -> None:
    assert asyncio.run(stocks.get_info_multi(tickers)) == {}  # type: ignore[arg-type]
    assert (
        asyncio.run(stocks.get_info_multi(tickers, include_exchange_prefix=False, raise_on_error=False)) == {}  # type: ignore[arg-type]
    )

    multi_lookup.assert_not_awaited()


def test_get_info_multi_retries_missing_profiles_without_caching_misses(
    multi_lookup: AsyncMock, profile: SymbolInfo, caplog: pytest.LogCaptureFixture
) -> None:
    bid = profile.model_copy(update={"symbol": "BID", "name": "BID"})
    multi_lookup.side_effect = [{"FPT": profile}, {"BID": bid}]

    assert asyncio.run(stocks.get_info_multi(["FPT", "BID"], include_exchange_prefix=False, raise_on_error=False)) == {
        "HOSE:FPT": profile
    }
    assert asyncio.run(stocks.get_info_multi(["BID.VN", "HOSE:FPT"])) == {"FPT": profile, "BID": bid}
    assert asyncio.run(stocks.get_info_multi(["BID", "FPT"], include_exchange_prefix=None)) == {
        "HOSE:FPT": profile,
        "HOSE:BID": bid,
    }

    assert multi_lookup.await_args_list == [call(["FPT", "BID"]), call(["BID"])]
    assert not [record for record in caplog.records if record.name == "vfinance.stocks"]


def test_get_info_multi_refreshes_only_expired_profiles_without_renewing_hits(
    monkeypatch: pytest.MonkeyPatch, lookup: AsyncMock, multi_lookup: AsyncMock, profile: SymbolInfo
) -> None:
    clock = Mock(return_value=100.0)
    monkeypatch.setattr(_cache, "monotonic", clock)
    lookup.return_value = profile
    bid = profile.model_copy(update={"symbol": "BID", "name": "BID"})
    updated = profile.model_copy(update={"name": "Updated FPT"})
    updated_bid = bid.model_copy(update={"name": "Updated BID"})
    multi_lookup.side_effect = [{"BID": bid}, {"FPT": updated}, {"BID": updated_bid}]

    assert asyncio.run(stocks.get_info("FPT")) is profile
    clock.return_value = 200.0
    assert asyncio.run(stocks.get_info_multi(["FPT", "BID"])) == {"FPT": profile, "BID": bid}

    clock.return_value = 100.0 + 86400 - 1
    assert asyncio.run(stocks.get_info_multi(["FPT", "BID"], include_exchange_prefix=False)) == {
        "HOSE:FPT": profile,
        "HOSE:BID": bid,
    }
    clock.return_value = 100.0 + 86400
    assert asyncio.run(stocks.get_info_multi(["FPT", "BID"])) == {"FPT": updated, "BID": bid}
    clock.return_value = 200.0 + 86400
    assert asyncio.run(stocks.get_info_multi(["FPT", "BID"])) == {"FPT": updated, "BID": updated_bid}

    assert multi_lookup.await_args_list == [call(["BID"]), call(["FPT"]), call(["BID"])]


@pytest.mark.parametrize(
    "error", [RuntimeError("Lookup failed"), ValueError("Invalid profile"), TimeoutError("Timed out")]
)
def test_get_info_multi_returns_empty_on_fetch_errors_even_with_cached_profiles(
    error: Exception,
    lookup: AsyncMock,
    multi_lookup: AsyncMock,
    profile: SymbolInfo,
    caplog: pytest.LogCaptureFixture,
) -> None:
    lookup.return_value = profile
    bid = profile.model_copy(update={"symbol": "BID", "name": "BID"})
    multi_lookup.side_effect = [error, {"BID": bid}]
    assert asyncio.run(stocks.get_info("FPT")) is profile

    assert asyncio.run(stocks.get_info_multi(["FPT", "BID"], include_exchange_prefix=False)) == {}
    assert asyncio.run(stocks.get_info("FPT.VN")) is profile
    assert asyncio.run(stocks.get_info_multi(["HOSE:FPT", "BID.VN"])) == {"FPT": profile, "BID": bid}
    assert multi_lookup.await_args_list == [call(["BID"]), call(["BID"])]
    lookup.assert_awaited_once_with("FPT")

    (record,) = [record for record in caplog.records if record.name == "vfinance.stocks"]
    assert record.levelno == logging.ERROR
    assert record.exc_info is not None and record.exc_info[1] is error
    assert "FPT" in record.getMessage() and "BID" in record.getMessage()
    assert f"{type(error).__name__}: {error}" in record.getMessage()


@pytest.mark.parametrize("raise_on_error", [False, None, True])
def test_get_info_multi_raises_the_logged_original_error_when_keyword_is_supplied(
    raise_on_error: object, multi_lookup: AsyncMock, caplog: pytest.LogCaptureFixture
) -> None:
    error = RuntimeError("Lookup failed")
    multi_lookup.side_effect = error

    with pytest.raises(RuntimeError) as raised:
        asyncio.run(stocks.get_info_multi(["FPT"], include_exchange_prefix=False, raise_on_error=raise_on_error))

    assert raised.value is error
    multi_lookup.assert_awaited_once_with(["FPT"])
    (record,) = [record for record in caplog.records if record.name == "vfinance.stocks"]
    assert record.exc_info is not None and record.exc_info[1] is error


def test_get_info_multi_ignores_unrecognized_keywords(multi_lookup: AsyncMock, profile: SymbolInfo) -> None:
    multi_lookup.return_value = {"FPT": profile}

    assert asyncio.run(stocks.get_info_multi(["FPT"], unrelated=True)) == {"FPT": profile}
    multi_lookup.assert_awaited_once_with(["FPT"])


@pytest.mark.parametrize("kwargs", [{}, {"raise_on_error": False}, {"include_exchange_prefix": False}])
def test_get_info_multi_propagates_cancellation_without_logging(
    kwargs: dict[str, object], multi_lookup: AsyncMock, caplog: pytest.LogCaptureFixture
) -> None:
    multi_lookup.side_effect = asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(stocks.get_info_multi(["FPT"], **kwargs))

    assert not [record for record in caplog.records if record.name == "vfinance.stocks"]


def test_get_info_multi_delegates_to_the_http_backed_adapter(
    monkeypatch: pytest.MonkeyPatch, profile: SymbolInfo
) -> None:
    transport = AsyncMock(
        return_value=HttpResponse(
            status=200,
            content=json.dumps(
                {
                    "data": [
                        {
                            "symbol": "FPT",
                            "floor": "hose",
                            "companyName": "CTCP FPT",
                            "type": "stock",
                            "indexCode": "vn30",
                        },
                        {"symbol": "BID", "floor": "hose", "companyName": "BID", "type": "stock", "indexCode": "vn30"},
                    ]
                }
            ),
        )
    )
    monkeypatch.setattr(stocks._dnse._utils, "fetch_url_async", transport)

    result = asyncio.run(stocks.get_info_multi(["FPT.VN", "BID", "HOSE:FPT"]))

    assert result["FPT"] == profile
    assert result["BID"].symbol == "BID"
    assert result["BID"].exchange == "HOSE"
    assert asyncio.run(stocks.get_info("HOSE:BID")) is result["BID"]
    assert asyncio.run(stocks.get_info_multi(["BID", "FPT"])) == result
    transport.assert_awaited_once_with("https://api.dnse.com.vn/market-api/tickers?symbol=FPT,BID")


@pytest.fixture
def quote_lookup(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    lookup = AsyncMock()
    monkeypatch.setattr(stocks._dnse, "get_quote", lookup)
    return lookup


@pytest.fixture
def quote() -> StockQuote:
    return StockQuote(
        timestamp=datetime(2026, 11, 27, 15, 0, tzinfo=timezone(timedelta(hours=7))),
        exchange="HOSE",
        symbol="FPT",
        market_price=120_000.0,
        open=119_000.0,
        high=122_000.0,
        low=118_000.0,
        volume=123_456,
    )


@pytest.mark.parametrize("code", ["FPT", "ABC.Z"])
def test_get_quote_returns_and_caches_normalized_quotes(code: str, quote_lookup: AsyncMock, quote: StockQuote) -> None:
    quote = quote.model_copy(update={"symbol": code})
    quote_lookup.return_value = quote
    first_ticker = f" hose:{code.lower()} "

    for ticker in [first_ticker, f"{code}.VN", code]:
        assert asyncio.run(stocks.get_quote(ticker)) is quote

    quote_lookup.assert_awaited_once_with(first_ticker)
    assert _cache.get("STOCK-QUOTE", code) is quote
    assert _cache.get("SYMBOL-INFO", code) is None


def test_get_quote_refreshes_after_five_minutes(
    monkeypatch: pytest.MonkeyPatch, quote_lookup: AsyncMock, quote: StockQuote
) -> None:
    clock = Mock(return_value=100.0)
    monkeypatch.setattr(_cache, "monotonic", clock)
    updated = quote.model_copy(update={"timestamp": quote.timestamp + timedelta(minutes=5)})
    quote_lookup.side_effect = [quote, updated]

    assert asyncio.run(stocks.get_quote("FPT")) is quote
    clock.return_value = 100.0 + 300 - 1
    assert asyncio.run(stocks.get_quote("HOSE:FPT")) is quote
    clock.return_value = 100.0 + 300
    assert asyncio.run(stocks.get_quote("FPT.VN")) is updated
    assert quote_lookup.await_count == 2


@pytest.mark.parametrize("kwargs", [{}, {"raise_on_error": False}])
def test_get_quote_retries_unavailable_quotes_without_logging(
    kwargs: dict[str, object],
    quote_lookup: AsyncMock,
    quote: StockQuote,
    caplog: pytest.LogCaptureFixture,
) -> None:
    quote_lookup.side_effect = [None, quote]

    assert asyncio.run(stocks.get_quote("FPT", **kwargs)) is None
    assert _cache.get("STOCK-QUOTE", "FPT") is None
    assert asyncio.run(stocks.get_quote("FPT.VN", **kwargs)) is quote
    assert quote_lookup.await_count == 2
    assert not [record for record in caplog.records if record.name == "vfinance.stocks"]


@pytest.mark.parametrize("error", [RuntimeError("HTTP 503"), ValueError("Invalid quote")])
def test_get_quote_logs_and_retries_lookup_failures(
    error: Exception,
    quote_lookup: AsyncMock,
    quote: StockQuote,
    caplog: pytest.LogCaptureFixture,
) -> None:
    quote_lookup.side_effect = [error, quote]

    assert asyncio.run(stocks.get_quote("FPT", unrelated=True)) is None
    assert _cache.get("STOCK-QUOTE", "FPT") is None
    assert asyncio.run(stocks.get_quote("FPT.VN")) is quote

    (record,) = [record for record in caplog.records if record.name == "vfinance.stocks"]
    assert record.levelno == logging.ERROR
    assert record.exc_info is not None and record.exc_info[1] is error
    assert "FPT" in record.getMessage()
    assert f"{type(error).__name__}: {error}" in record.getMessage()


@pytest.mark.parametrize("raise_on_error", [False, None, 0, "", True, object()])
def test_get_quote_raises_the_original_error_when_keyword_is_supplied(
    raise_on_error: object,
    quote_lookup: AsyncMock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    error = RuntimeError("Quote lookup failed")
    quote_lookup.side_effect = error

    with pytest.raises(RuntimeError) as raised:
        asyncio.run(stocks.get_quote("FPT", raise_on_error=raise_on_error))

    assert raised.value is error
    quote_lookup.assert_awaited_once_with("FPT")
    (record,) = [record for record in caplog.records if record.name == "vfinance.stocks"]
    assert record.exc_info is not None and record.exc_info[1] is error
    assert "FPT" in record.getMessage()
    assert "RuntimeError: Quote lookup failed" in record.getMessage()


@pytest.mark.parametrize(
    ("ticker", "error_type"),
    [
        ("", ValueError),
        ("HOSE:FPT.VN", ValueError),
        (None, TypeError),
        (123, TypeError),
    ],
)
def test_get_quote_rejects_invalid_input_before_using_the_cache(
    ticker: object,
    error_type: type[Exception],
    quote_lookup: AsyncMock,
    quote: StockQuote,
) -> None:
    _cache.set("STOCK-QUOTE", "FPT", quote)

    assert asyncio.run(stocks.get_quote(ticker)) is None  # type: ignore[arg-type]
    with pytest.raises(error_type):
        asyncio.run(stocks.get_quote(ticker, raise_on_error=False))  # type: ignore[arg-type]
    quote_lookup.assert_not_awaited()


@pytest.mark.parametrize("kwargs", [{}, {"raise_on_error": False}])
def test_get_quote_propagates_cancellation(
    kwargs: dict[str, object],
    quote_lookup: AsyncMock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    quote_lookup.side_effect = asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(stocks.get_quote("FPT", **kwargs))
    assert not [record for record in caplog.records if record.name == "vfinance.stocks"]


@pytest.fixture
def history_now(monkeypatch: pytest.MonkeyPatch) -> datetime:
    now = datetime(2026, 11, 30, 10, 30, tzinfo=timezone(timedelta(hours=7)))

    class FixedDateTime(datetime):
        @classmethod
        def now(cls, tz: tzinfo | None = None) -> datetime:
            return now.astimezone(tz) if tz is not None else now.replace(tzinfo=None)

    monkeypatch.setattr(stocks, "datetime", FixedDateTime)
    return now


@pytest.fixture
def corp_actions_lookup(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    lookup = AsyncMock(return_value=[])
    monkeypatch.setattr(stocks._dnse, "get_corp_actions_history", lookup)
    return lookup


@pytest.fixture
def history_lookup(monkeypatch: pytest.MonkeyPatch, corp_actions_lookup: AsyncMock) -> AsyncMock:
    lookup = AsyncMock()
    monkeypatch.setattr(stocks._dnse, "get_history", lookup)
    return lookup


@pytest.fixture
def history(history_now: datetime, quote: StockQuote) -> list[StockQuote]:
    end = history_now.replace(hour=0, minute=0, second=0, microsecond=0)
    return [quote.model_copy(update={"timestamp": end - timedelta(days=days)}) for days in (35, 30, 5, 3, 0)]


@pytest.fixture
def adjustment_history(history: list[StockQuote]) -> list[StockQuote]:
    current = history[2].model_copy(update={"timestamp": history[2].timestamp + timedelta(hours=15), "close": 11_000.0})
    previous = current.model_copy(update={"timestamp": current.timestamp - timedelta(days=1), "close": 12_000.0})
    return [previous, current]


@pytest.fixture
def history_corp_action(history_now: datetime) -> CorpAction:
    ex_date = history_now.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=5)
    return CorpAction(
        exchange="HOSE",
        symbol="FPT",
        action_type=utils.DIVIDEND,
        ex_rights_date=ex_date,
        record_date=ex_date + timedelta(days=1),
        action_date=None,
        url="",
        title="Cash dividend",
        amount=1000.0,
        ratio=None,
    )


@pytest.mark.parametrize("code", ["FPT", "ABC.Z"])
def test_get_history_shares_five_year_data_and_filters_calendar_days(
    code: str,
    history_lookup: AsyncMock,
    history: list[StockQuote],
) -> None:
    history = [quote.model_copy(update={"symbol": code}) for quote in history]
    history_lookup.return_value = list(reversed(history))
    first_ticker = f" hose:{code.lower()} "

    assert asyncio.run(stocks.get_history(first_ticker, 1)) == []
    assert asyncio.run(stocks.get_history(f"{code}.VN", 5)) == history[2:4]
    assert asyncio.run(stocks.get_history(code, 60)) == history[:4]
    history_lookup.assert_awaited_once_with(first_ticker, 1826)
    assert _cache.get("STOCK-HISTORY", code) == history
    assert _cache.get("STOCK-QUOTE", code) is None
    assert _cache.get("SYMBOL-INFO", code) is None


@pytest.mark.parametrize("num_days", [0, -7])
def test_get_history_defaults_non_positive_windows_to_thirty_days(
    num_days: int,
    history_lookup: AsyncMock,
    history: list[StockQuote],
) -> None:
    history_lookup.return_value = history

    assert asyncio.run(stocks.get_history("FPT", num_days)) == history[1:4]
    assert asyncio.run(stocks.get_history("FPT.VN", 30)) == history[1:4]
    history_lookup.assert_awaited_once_with("FPT", 1826)


def test_get_history_does_not_expose_the_cached_list(history_lookup: AsyncMock, history: list[StockQuote]) -> None:
    history_lookup.return_value = history
    result = asyncio.run(stocks.get_history("FPT", 60))

    assert result == history[:4]
    result.clear()
    assert asyncio.run(stocks.get_history("FPT.VN", 60)) == history[:4]
    assert _cache.get("STOCK-HISTORY", "FPT") == history
    history_lookup.assert_awaited_once()


def test_get_history_refreshes_after_seven_days_without_renewing_expiry(
    monkeypatch: pytest.MonkeyPatch,
    history_lookup: AsyncMock,
    history: list[StockQuote],
) -> None:
    clock = Mock(return_value=100.0)
    monkeypatch.setattr(_cache, "monotonic", clock)
    updated = [quote.model_copy(update={"market_price": 121_000.0}) for quote in history]
    history_lookup.side_effect = [history, updated]

    assert asyncio.run(stocks.get_history("FPT")) == history[1:4]
    clock.return_value = 100.0 + 604800 - 1
    assert asyncio.run(stocks.get_history("FPT.VN")) == history[1:4]
    clock.return_value = 100.0 + 604800
    assert asyncio.run(stocks.get_history("HOSE:FPT")) == updated[1:4]
    assert history_lookup.await_count == 2


def test_get_history_rechecks_calendar_bounds_without_daily_cache_invalidation(
    monkeypatch: pytest.MonkeyPatch,
    history_now: datetime,
    history_lookup: AsyncMock,
    history: list[StockQuote],
) -> None:
    history_lookup.return_value = history[:-1]
    assert asyncio.run(stocks.get_history("FPT")) == history[1:4]
    clock = Mock(wraps=datetime)
    clock.now.return_value = history_now + timedelta(days=1)
    monkeypatch.setattr(stocks, "datetime", clock)

    assert asyncio.run(stocks.get_history("FPT.VN")) == history[2:4]
    history_lookup.assert_awaited_once()


def test_get_history_handles_leap_day_five_year_lookbacks(
    monkeypatch: pytest.MonkeyPatch, history_lookup: AsyncMock
) -> None:
    clock = Mock(wraps=datetime)
    clock.now.return_value = datetime(2024, 2, 29, 10, 30, tzinfo=timezone(timedelta(hours=7)))
    monkeypatch.setattr(stocks, "datetime", clock)
    history_lookup.return_value = []

    assert asyncio.run(stocks.get_history("FPT")) == []
    history_lookup.assert_awaited_once_with("FPT", 1827)


def test_get_history_limits_large_windows_to_five_years(
    history_now: datetime,
    history_lookup: AsyncMock,
    quote: StockQuote,
) -> None:
    earliest = history_now.replace(year=2021, hour=0, minute=0, second=0, microsecond=0)
    before = quote.model_copy(update={"timestamp": earliest - timedelta(seconds=1)})
    first = quote.model_copy(update={"timestamp": earliest})
    history_lookup.return_value = [before, first, quote]

    assert asyncio.run(stocks.get_history("FPT", 10**20)) == [first, quote]
    history_lookup.assert_awaited_once_with("FPT", 1826)


def test_get_history_caches_empty_datasets(
    history_now: datetime,
    history_lookup: AsyncMock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    history_lookup.return_value = []

    assert asyncio.run(stocks.get_history("FPT")) == []
    assert asyncio.run(stocks.get_history("FPT.VN", 60)) == []
    history_lookup.assert_awaited_once_with("FPT", 1826)
    assert _cache.get("STOCK-HISTORY", "FPT") == []
    assert not [record for record in caplog.records if record.name == "vfinance.stocks"]


@pytest.mark.parametrize("kwargs", [{}, {"raise_on_error": False}])
def test_get_history_retries_unavailable_symbols_without_logging(
    kwargs: dict[str, object],
    history_lookup: AsyncMock,
    history: list[StockQuote],
    caplog: pytest.LogCaptureFixture,
) -> None:
    history_lookup.side_effect = [None, history]

    assert asyncio.run(stocks.get_history("FPT", **kwargs)) is None
    assert _cache.get("STOCK-HISTORY", "FPT") is None
    assert asyncio.run(stocks.get_history("FPT.VN", **kwargs)) == history[1:4]
    assert history_lookup.await_count == 2
    assert not [record for record in caplog.records if record.name == "vfinance.stocks"]


def test_get_history_logs_and_retries_original_errors(
    history_lookup: AsyncMock,
    history: list[StockQuote],
    caplog: pytest.LogCaptureFixture,
) -> None:
    error = RuntimeError("History lookup failed")
    history_lookup.side_effect = [error, history]

    assert asyncio.run(stocks.get_history("FPT", 14, unrelated=True)) is None
    assert _cache.get("STOCK-HISTORY", "FPT") is None
    assert asyncio.run(stocks.get_history("FPT.VN", 14)) == history[2:4]
    (record,) = [record for record in caplog.records if record.name == "vfinance.stocks"]
    assert record.levelno == logging.ERROR
    assert record.exc_info is not None and record.exc_info[1] is error
    assert "FPT" in record.getMessage()
    assert "num_days=14" in record.getMessage()
    assert "RuntimeError: History lookup failed" in record.getMessage()


@pytest.mark.parametrize("raise_on_error", [False, None])
def test_get_history_raises_the_logged_error_when_keyword_is_supplied(
    raise_on_error: object,
    history_now: datetime,
    history_lookup: AsyncMock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    error = RuntimeError("History lookup failed")
    history_lookup.side_effect = error

    with pytest.raises(RuntimeError) as raised:
        asyncio.run(stocks.get_history("FPT", 14, raise_on_error=raise_on_error))
    assert raised.value is error
    history_lookup.assert_awaited_once_with("FPT", 1826)
    (record,) = [record for record in caplog.records if record.name == "vfinance.stocks"]
    assert record.exc_info is not None and record.exc_info[1] is error


@pytest.mark.parametrize(
    ("ticker", "num_days", "error_type"),
    [
        ("", 30, ValueError),
        ("HOSE:FPT.VN", 30, ValueError),
        (None, 30, TypeError),
        ("FPT", True, TypeError),
        ("FPT", "30", TypeError),
        ("FPT", 30.0, TypeError),
    ],
)
def test_get_history_rejects_invalid_inputs_before_using_the_cache(
    ticker: object,
    num_days: object,
    error_type: type[Exception],
    history_lookup: AsyncMock,
    history: list[StockQuote],
) -> None:
    _cache.set("STOCK-HISTORY", "FPT", history)

    assert asyncio.run(stocks.get_history(ticker, num_days)) is None  # type: ignore[arg-type]
    with pytest.raises(error_type):
        asyncio.run(stocks.get_history(ticker, num_days, raise_on_error=False))  # type: ignore[arg-type]
    history_lookup.assert_not_awaited()


@pytest.mark.parametrize("kwargs", [{}, {"raise_on_error": False}])
def test_get_history_propagates_cancellation_without_logging(
    kwargs: dict[str, object],
    history_now: datetime,
    history_lookup: AsyncMock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    history_lookup.side_effect = asyncio.CancelledError()

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(stocks.get_history("FPT", **kwargs))
    assert _cache.get("STOCK-HISTORY", "FPT") is None
    assert not [record for record in caplog.records if record.name == "vfinance.stocks"]


def test_get_history_integrates_daily_quotes_and_listing_exchange(
    monkeypatch: pytest.MonkeyPatch, history_now: datetime
) -> None:
    monkeypatch.setattr(stocks._dnse, "datetime", stocks.datetime)
    monkeypatch.setattr(stocks._dnse.asyncio, "sleep", AsyncMock())
    end = int(history_now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
    fetch = AsyncMock(
        side_effect=[
            HttpResponse(
                status=200,
                content=json.dumps(
                    {
                        "t": [end - 35 * 86400, end - 3 * 86400],
                        "o": [44.0, 45.0],
                        "h": [44.9, 46.0],
                        "l": [43.9, 44.9],
                        "c": [44.7, 45.6],
                        "v": [123, 456.0],
                    }
                ),
            ),
            HttpResponse(
                status=200,
                content=json.dumps({"data": [{"symbol": "FPT", "floor": "HOSE", "companyName": "FPT"}]}),
            ),
            HttpResponse(
                status=200,
                content=json.dumps(
                    {
                        "corporateActions": [
                            {
                                "eventId": 1,
                                "symbol": "FPT",
                                "name": "Tr\u1ea3 c\u1ed5 t\u1ee9c b\u1eb1ng ti\u1ec1n m\u1eb7t",
                                "title": "Tr\u1ea3 c\u1ed5 t\u1ee9c 1000 \u0111\u1ed3ng/CP",
                                "url": "",
                                "exRightsDate": (history_now - timedelta(days=3))
                                .replace(hour=0, minute=0, second=0, microsecond=0)
                                .isoformat(),
                                "recordDate": (history_now - timedelta(days=2)).isoformat(),
                                "actionDate": None,
                            }
                        ]
                    }
                ),
            ),
            HttpResponse(status=200, content='{"corporateActions":[]}'),
            HttpResponse(
                status=200,
                content=json.dumps({"data": [{"symbol": "FPT", "floor": "HOSE", "companyName": "FPT"}]}),
            ),
        ]
    )
    monkeypatch.setattr(stocks._dnse._utils, "fetch_url_async", fetch)

    result = asyncio.run(stocks.get_history(" HNX:Fpt ", 30))

    assert result is not None and len(result) == 1
    assert result[0].exchange == "HOSE"
    assert result[0].close == 45_600.0
    assert result[0].market_price == 45_600.0
    assert result[0].volume == 456
    assert result[0].price_adjustment == 43_700.0
    assert len(result[0].corp_actions) == 1
    assert result[0].corp_actions[0].amount == 1000.0
    assert len(asyncio.run(stocks.get_history("FPT.VN", 60))) == 2
    assert fetch.await_args_list == [
        call(
            f"https://api.dnse.com.vn/chart-api/v2/ohlcs/stock"
            f"?symbol=FPT&resolution=1D&from={end - 1826 * 86400}&to={end}"
        ),
        call("https://api.dnse.com.vn/market-api/tickers?symbol=FPT"),
        call("https://api-bo.dnse.com.vn/senses-api/corporate-actions/history?symbol=FPT&page=1&page_size=100"),
        call("https://api-bo.dnse.com.vn/senses-api/corporate-actions/history?symbol=FPT&page=2&page_size=100"),
        call("https://api.dnse.com.vn/market-api/tickers?symbol=FPT"),
    ]


@pytest.mark.parametrize(
    ("action_type", "amount", "ratio", "expected"),
    [
        (utils.DIVIDEND, 1000.0, None, 11_000.0),
        (utils.BONUS_SHARES, None, 0.2, 10_000.0),
        (utils.STOCK_DIVIDEND, None, 0.5, 8000.0),
        (utils.ISSUE_SHARES, 10_000.0, 0.25, 11_600.0),
        (utils.ISSUE_SHARES, 20_000.0, 0.25, 13_600.0),
    ],
)
def test_get_history_adjusts_each_action_using_a_close_before_the_window(
    action_type: utils.CorpActionType,
    amount: float | None,
    ratio: float | None,
    expected: float,
    adjustment_history: list[StockQuote],
    history_corp_action: CorpAction,
    history_lookup: AsyncMock,
    corp_actions_lookup: AsyncMock,
) -> None:
    action = history_corp_action.model_copy(update={"action_type": action_type, "amount": amount, "ratio": ratio})
    history_lookup.return_value = list(reversed(adjustment_history))
    corp_actions_lookup.return_value = [action]

    (quote,) = asyncio.run(stocks.get_history("FPT", 5))

    assert quote.corp_actions == (action,)
    assert quote.price_adjustment == pytest.approx(expected)
    assert quote.close == adjustment_history[-1].close
    assert quote.market_price == adjustment_history[-1].market_price
    assert _cache.get("STOCK-HISTORY", "FPT") == adjustment_history
    assert adjustment_history[-1].corp_actions == ()
    assert adjustment_history[-1].price_adjustment is None


@pytest.mark.parametrize(
    ("action_type", "amount", "ratio", "expected"),
    [
        (utils.DIVIDEND, 1000.0, None, 11_000.0),
        (utils.BONUS_SHARES, None, 0.2, 10_000.0),
        (utils.STOCK_DIVIDEND, None, 0.5, 8000.0),
        (utils.ISSUE_SHARES, 10_000.0, 0.25, 11_600.0),
    ],
)
def test_get_history_deduplicates_same_day_actions_without_changing_cached_history(
    action_type: utils.CorpActionType,
    amount: float | None,
    ratio: float | None,
    expected: float,
    adjustment_history: list[StockQuote],
    history_corp_action: CorpAction,
    history_lookup: AsyncMock,
    corp_actions_lookup: AsyncMock,
) -> None:
    action = history_corp_action.model_copy(update={"action_type": action_type, "amount": amount, "ratio": ratio})
    duplicate = action.model_copy(
        update={
            "title": "Another announcement for the same entitlement",
            "url": "https://example.test/events/duplicate",
            "ex_rights_date": action.ex_rights_date.astimezone(UTC),
            "record_date": action.record_date + timedelta(days=1),
            "action_date": action.record_date + timedelta(days=14),
        }
    )
    raw_actions = [action, duplicate]
    history_lookup.return_value = adjustment_history
    corp_actions_lookup.return_value = raw_actions

    for ticker in ("FPT", "HOSE:FPT"):
        (quote,) = asyncio.run(stocks.get_history(ticker, 5))

        assert quote.corp_actions == (action,)
        assert quote.price_adjustment == pytest.approx(expected)

    assert _cache.get("CORP-ACTIONS-HISTORY", "FPT") == raw_actions
    assert _cache.get("STOCK-HISTORY", "FPT") == adjustment_history
    corp_actions_lookup.assert_awaited_once_with("FPT")


@pytest.mark.parametrize(
    ("base_updates", "distinct_updates", "expected"),
    [
        (
            {"action_type": utils.BONUS_SHARES, "amount": None, "ratio": 0.2},
            {"action_type": utils.STOCK_DIVIDEND},
            8000.0,
        ),
        ({}, {"amount": 2000.0}, 9000.0),
        (
            {"action_type": utils.BONUS_SHARES, "amount": None, "ratio": 0.2},
            {"ratio": 0.5},
            6000.0,
        ),
    ],
    ids=["different-type", "different-amount", "different-ratio"],
)
def test_get_history_keeps_same_day_actions_when_any_financial_field_differs(
    base_updates: dict[str, object],
    distinct_updates: dict[str, object],
    expected: float,
    adjustment_history: list[StockQuote],
    history_corp_action: CorpAction,
    history_lookup: AsyncMock,
    corp_actions_lookup: AsyncMock,
) -> None:
    first = history_corp_action.model_copy(update=base_updates)
    second = first.model_copy(update=distinct_updates)
    history_lookup.return_value = adjustment_history
    corp_actions_lookup.return_value = [first, second]

    (quote,) = asyncio.run(stocks.get_history("FPT", 5))

    assert quote.corp_actions == (first, second)
    assert quote.price_adjustment == pytest.approx(expected)


def test_get_history_deduplicates_actions_independently_for_each_market_date(
    adjustment_history: list[StockQuote],
    history_corp_action: CorpAction,
    history_lookup: AsyncMock,
    corp_actions_lookup: AsyncMock,
) -> None:
    earlier = history_corp_action.model_copy(
        update={"ex_rights_date": history_corp_action.ex_rights_date - timedelta(days=1)}
    )
    history_lookup.return_value = adjustment_history
    corp_actions_lookup.return_value = [
        earlier,
        history_corp_action,
        earlier.model_copy(update={"title": "Repeated announcement"}),
    ]

    previous, current = asyncio.run(stocks.get_history("FPT", 30))

    assert previous.corp_actions == (earlier,)
    assert previous.price_adjustment is None
    assert current.corp_actions == (history_corp_action,)
    assert current.price_adjustment == 11_000.0


def test_get_history_matches_naive_ex_rights_dates_in_market_timezone(
    adjustment_history: list[StockQuote],
    history_corp_action: CorpAction,
    history_lookup: AsyncMock,
    corp_actions_lookup: AsyncMock,
) -> None:
    action = history_corp_action.model_copy(
        update={"ex_rights_date": history_corp_action.ex_rights_date.replace(tzinfo=None)}
    )
    history_lookup.return_value = adjustment_history
    corp_actions_lookup.return_value = [action]

    (quote,) = asyncio.run(stocks.get_history("FPT", 5))

    assert quote.corp_actions == (action,)
    assert quote.price_adjustment == 11_000.0
    assert action.ex_rights_date.tzinfo is None


def test_get_history_sums_independent_same_day_action_deltas(
    adjustment_history: list[StockQuote],
    history_corp_action: CorpAction,
    history_lookup: AsyncMock,
    corp_actions_lookup: AsyncMock,
) -> None:
    actions = [
        history_corp_action,
        history_corp_action.model_copy(update={"action_type": utils.BONUS_SHARES, "amount": None, "ratio": 0.2}),
        history_corp_action.model_copy(update={"action_type": utils.STOCK_DIVIDEND, "amount": None, "ratio": 0.5}),
        history_corp_action.model_copy(update={"action_type": utils.ISSUE_SHARES, "amount": 10_000.0, "ratio": 0.25}),
    ]
    history_lookup.return_value = adjustment_history
    corp_actions_lookup.return_value = actions

    (quote,) = asyncio.run(stocks.get_history("FPT", 5))

    assert quote.corp_actions == tuple(actions)
    assert quote.price_adjustment == pytest.approx(4600.0)
    assert _cache.get("CORP-ACTIONS-HISTORY", "FPT") == actions


@pytest.mark.parametrize("missing", ["previous_quote", "previous_close"])
def test_get_history_attaches_actions_without_inventing_a_missing_previous_close(
    missing: str,
    adjustment_history: list[StockQuote],
    history_corp_action: CorpAction,
    history_lookup: AsyncMock,
    corp_actions_lookup: AsyncMock,
) -> None:
    if missing == "previous_quote":
        adjustment_history = adjustment_history[1:]
    else:
        adjustment_history = [adjustment_history[0].model_copy(update={"close": None}), adjustment_history[1]]
    history_lookup.return_value = adjustment_history
    corp_actions_lookup.return_value = [history_corp_action]

    (quote,) = asyncio.run(stocks.get_history("FPT", 5))

    assert quote.corp_actions == (history_corp_action,)
    assert quote.price_adjustment is None


def test_get_history_filters_cached_actions_by_ticker_type_and_calendar_window(
    monkeypatch: pytest.MonkeyPatch,
    history_now: datetime,
    history: list[StockQuote],
    history_corp_action: CorpAction,
    history_lookup: AsyncMock,
    corp_actions_lookup: AsyncMock,
) -> None:
    history = [quote.model_copy(update={"close": 12_000.0}) for quote in history]
    old = history_corp_action.model_copy(update={"ex_rights_date": history[0].timestamp})
    current = history_corp_action.model_copy(update={"ex_rights_date": history[2].timestamp.astimezone(UTC)})
    today = history_corp_action.model_copy(update={"ex_rights_date": history[-1].timestamp})
    meeting = current.model_copy(update={"action_type": utils.AGM, "amount": None})
    foreign = current.model_copy(update={"symbol": "QNS"})
    no_quote = current.model_copy(update={"ex_rights_date": history[2].timestamp + timedelta(days=1)})
    actions = [old, current, today, meeting, foreign, no_quote]
    history_lookup.return_value = history
    corp_actions_lookup.return_value = actions

    narrow = asyncio.run(stocks.get_history(" hose:fpt ", 5))
    wide = asyncio.run(stocks.get_history("FPT.VN", 60))

    assert len(narrow) == 2
    assert narrow[0].corp_actions == (current,)
    assert narrow[0].price_adjustment == 11_000.0
    assert narrow[1].corp_actions == ()
    assert wide[0].corp_actions == (old,)
    assert wide[0].price_adjustment is None
    assert wide[2].corp_actions == (current,)
    assert _cache.get("CORP-ACTIONS-HISTORY", "FPT") == actions
    corp_actions_lookup.assert_awaited_once_with("FPT")

    clock = Mock(wraps=datetime)
    clock.now.return_value = history_now + timedelta(days=1)
    monkeypatch.setattr(stocks, "datetime", clock)

    rolled = asyncio.run(stocks.get_history("FPT", 5))

    assert len(rolled) == 2
    assert rolled[0].corp_actions == ()
    assert rolled[-1].corp_actions == (today,)
    assert rolled[-1].price_adjustment == 11_000.0
    corp_actions_lookup.assert_awaited_once()
    history_lookup.assert_awaited_once()


def test_get_history_refreshes_action_data_after_seven_days_without_renewing_expiry(
    monkeypatch: pytest.MonkeyPatch,
    adjustment_history: list[StockQuote],
    history_corp_action: CorpAction,
    history_lookup: AsyncMock,
    corp_actions_lookup: AsyncMock,
) -> None:
    clock = Mock(return_value=100.0)
    monkeypatch.setattr(_cache, "monotonic", clock)
    updated = history_corp_action.model_copy(update={"amount": 2000.0})
    history_lookup.return_value = adjustment_history
    corp_actions_lookup.side_effect = [[history_corp_action], [updated]]

    assert asyncio.run(stocks.get_history("FPT", 5))[0].price_adjustment == 11_000.0
    clock.return_value = 100.0 + 604800 - 1
    assert asyncio.run(stocks.get_history("FPT.VN", 5))[0].price_adjustment == 11_000.0
    corp_actions_lookup.assert_awaited_once()
    clock.return_value = 100.0 + 604800
    assert asyncio.run(stocks.get_history("HOSE:FPT", 5))[0].price_adjustment == 10_000.0
    assert corp_actions_lookup.await_count == 2
    assert history_lookup.await_count == 2


def test_get_history_caches_empty_action_histories(
    history_lookup: AsyncMock,
    history: list[StockQuote],
    corp_actions_lookup: AsyncMock,
) -> None:
    history_lookup.return_value = history

    assert asyncio.run(stocks.get_history("FPT", 5)) == history[2:4]
    assert asyncio.run(stocks.get_history("FPT.VN", 60)) == history[:4]

    corp_actions_lookup.assert_awaited_once_with("FPT")
    assert _cache.get("CORP-ACTIONS-HISTORY", "FPT") == []


def test_get_history_logs_and_retries_action_lookup_errors_without_refetching_quotes(
    adjustment_history: list[StockQuote],
    history_lookup: AsyncMock,
    corp_actions_lookup: AsyncMock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    error = RuntimeError("Corporate-action lookup failed")
    history_lookup.return_value = adjustment_history
    corp_actions_lookup.side_effect = [error, []]

    assert asyncio.run(stocks.get_history("FPT", 5)) is None
    assert _cache.get("CORP-ACTIONS-HISTORY", "FPT") is None
    assert asyncio.run(stocks.get_history("FPT.VN", 5)) == adjustment_history[1:]

    history_lookup.assert_awaited_once()
    assert corp_actions_lookup.await_count == 2
    (record,) = [record for record in caplog.records if record.name == "vfinance.stocks"]
    assert record.exc_info is not None and record.exc_info[1] is error
    assert "FPT" in record.getMessage()
    assert "RuntimeError: Corporate-action lookup failed" in record.getMessage()


@pytest.mark.parametrize(
    ("updates", "message"),
    [
        ({"amount": None}, "missing an amount"),
        ({"action_type": utils.BONUS_SHARES, "amount": None}, "missing a share ratio"),
        ({"action_type": utils.ISSUE_SHARES, "amount": None, "ratio": 0.25}, "missing an issuance price"),
        ({"action_type": utils.STOCK_DIVIDEND, "amount": None, "ratio": -1.0}, "invalid share ratio"),
        ({"action_type": utils.ISSUE_SHARES, "amount": 1e308, "ratio": 1e308}, "finite"),
    ],
)
def test_get_history_rejects_unusable_action_adjustments_without_caching_them(
    updates: dict[str, object],
    message: str,
    adjustment_history: list[StockQuote],
    history_corp_action: CorpAction,
    history_lookup: AsyncMock,
    corp_actions_lookup: AsyncMock,
) -> None:
    history_lookup.return_value = adjustment_history
    corp_actions_lookup.return_value = [history_corp_action.model_copy(update=updates)]

    with pytest.raises(ValueError, match=message):
        asyncio.run(stocks.get_history("FPT", 5, raise_on_error=False))

    assert _cache.get("CORP-ACTIONS-HISTORY", "FPT") is None
    assert _cache.get("STOCK-HISTORY", "FPT") == adjustment_history


def test_get_history_propagates_action_cancellation_without_logging(
    adjustment_history: list[StockQuote],
    history_lookup: AsyncMock,
    corp_actions_lookup: AsyncMock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    error = asyncio.CancelledError()
    history_lookup.return_value = adjustment_history
    corp_actions_lookup.side_effect = error

    with pytest.raises(asyncio.CancelledError) as raised:
        asyncio.run(stocks.get_history("FPT", 5))

    assert raised.value is error
    assert _cache.get("CORP-ACTIONS-HISTORY", "FPT") is None
    assert not [record for record in caplog.records if record.name == "vfinance.stocks"]
