import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone, tzinfo
from unittest.mock import AsyncMock, Mock, call

import pytest

from vfinance import _cache, stocks
from vfinance._utils import HttpResponse
from vfinance.models import StockQuote, SymbolInfo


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
def test_get_info_returns_the_adapter_profile(
    ticker: str, lookup: AsyncMock, profile: SymbolInfo
) -> None:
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


@pytest.mark.parametrize(
    "kwargs", [{}, {"raise_on_error": False}, {"raise_on_error": True}]
)
def test_get_info_returns_none_for_missing_symbols(
    kwargs: dict[str, object], lookup: AsyncMock, caplog: pytest.LogCaptureFixture
) -> None:
    lookup.return_value = None

    assert asyncio.run(stocks.get_info("UNKNOWN", **kwargs)) is None
    lookup.assert_awaited_once_with("UNKNOWN")
    assert not [record for record in caplog.records if record.name == "vfinance.stocks"]


def test_get_info_retries_missing_profiles(
    lookup: AsyncMock, profile: SymbolInfo
) -> None:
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

    (record,) = [
        record for record in caplog.records if record.name == "vfinance.stocks"
    ]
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
    (record,) = [
        record for record in caplog.records if record.name == "vfinance.stocks"
    ]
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
def test_get_quote_returns_and_caches_normalized_quotes(
    code: str, quote_lookup: AsyncMock, quote: StockQuote
) -> None:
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
    updated = quote.model_copy(
        update={"timestamp": quote.timestamp + timedelta(minutes=5)}
    )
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


@pytest.mark.parametrize(
    "error", [RuntimeError("HTTP 503"), ValueError("Invalid quote")]
)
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

    (record,) = [
        record for record in caplog.records if record.name == "vfinance.stocks"
    ]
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
    (record,) = [
        record for record in caplog.records if record.name == "vfinance.stocks"
    ]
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
def history_lookup(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    lookup = AsyncMock()
    monkeypatch.setattr(stocks._dnse, "get_history", lookup)
    return lookup


@pytest.fixture
def history(history_now: datetime, quote: StockQuote) -> list[StockQuote]:
    end = history_now.replace(hour=0, minute=0, second=0, microsecond=0)
    return [
        quote.model_copy(update={"timestamp": end - timedelta(days=days)})
        for days in (35, 30, 5, 3, 0)
    ]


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


def test_get_history_does_not_expose_the_cached_list(
    history_lookup: AsyncMock, history: list[StockQuote]
) -> None:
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
    updated = [
        quote.model_copy(update={"market_price": 121_000.0}) for quote in history
    ]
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
    clock.now.return_value = datetime(
        2024, 2, 29, 10, 30, tzinfo=timezone(timedelta(hours=7))
    )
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
    (record,) = [
        record for record in caplog.records if record.name == "vfinance.stocks"
    ]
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
    (record,) = [
        record for record in caplog.records if record.name == "vfinance.stocks"
    ]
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
    end = int(
        history_now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    )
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
                content=json.dumps(
                    {"data": [{"symbol": "FPT", "floor": "HOSE", "companyName": "FPT"}]}
                ),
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
    assert len(asyncio.run(stocks.get_history("FPT.VN", 60))) == 2
    assert fetch.await_args_list == [
        call(
            f"https://api.dnse.com.vn/chart-api/v2/ohlcs/stock"
            f"?symbol=FPT&resolution=1D&from={end - 1826 * 86400}&to={end}"
        ),
        call("https://api.dnse.com.vn/market-api/tickers?symbol=FPT"),
    ]
