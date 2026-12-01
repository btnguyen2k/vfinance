import asyncio
import json
import logging
import random
from datetime import datetime, timedelta, tzinfo
from unittest.mock import AsyncMock, Mock, call
from urllib.error import URLError

import pytest

from vfinance import _dnse
from vfinance._utils import HttpResponse
from vfinance.models import StockQuote, SymbolInfo


@pytest.fixture
def record() -> dict[str, object]:
    return {
        "symbol": "fpt",
        "floor": "hoSe",
        "type": "stock",
        "companyName": "CTCP FPT",
        "companyNameEng": "FPT Corporation",
        "shortName": " FPT ",
        "indexCode": "vn30",
        "industry": "Non-GICS industry",
        "sector": "Non-GICS sector",
        "gicsIndustry": "Ph\u1ea7n m\u1ec1m",
        "gicsSubIndustry": "Ph\u1ea7n m\u1ec1m h\u1ec7 th\u1ed1ng",
        "gicsSector": "C\u00f4ng ngh\u1ec7 th\u00f4ng tin",
        "gicsIndustryGroup": "Ph\u1ea7n m\u1ec1m ",
        "gicsIndustryGroupSlug": "phan-mem-va-dich-vu",
    }


@pytest.fixture
def transport(monkeypatch: pytest.MonkeyPatch, record: dict[str, object]) -> AsyncMock:
    fetch = AsyncMock(
        return_value=HttpResponse(
            status=200,
            content=json.dumps({"data": [{"symbol": "OTHER"}, record]}),
        )
    )
    monkeypatch.setattr(_dnse._utils, "fetch_url_async", fetch)
    return fetch


@pytest.fixture
def batch_sleep(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    sleep = AsyncMock()
    monkeypatch.setattr(asyncio, "sleep", sleep)
    return sleep


@pytest.mark.parametrize("ticker", ["fpt", " HOSE:Fpt ", "FPT.vn"])
def test_get_info_reads_matching_profile(ticker: str, transport: AsyncMock) -> None:
    result = asyncio.run(_dnse.get_info(ticker))

    assert result == SymbolInfo(
        exchange="HOSE",
        symbol="FPT",
        name="CTCP FPT",
        overview="",
        english_name="FPT Corporation",
        short_name=" FPT ",
        symbol_type="STOCK",
        index_code="VN30",
        industry="Ph\u1ea7n m\u1ec1m",
        sub_industry="Ph\u1ea7n m\u1ec1m h\u1ec7 th\u1ed1ng",
        sector="C\u00f4ng ngh\u1ec7 th\u00f4ng tin",
        industry_group="Ph\u1ea7n m\u1ec1m ",
        industry_group_slug="phan-mem-va-dich-vu",
    )
    transport.assert_awaited_once_with(
        "https://api.dnse.com.vn/market-api/tickers?symbol=FPT"
    )


@pytest.mark.parametrize("ticker", ["ABC.Z.VN", "HOSE:ABC.Z"])
def test_get_info_preserves_dotted_codes(
    ticker: str, record: dict[str, object], transport: AsyncMock
) -> None:
    record["symbol"] = "ABC.Z"
    record["floor"] = "UPCoM"
    transport.return_value = HttpResponse(
        status=200, content=json.dumps({"data": [record]})
    )

    result = asyncio.run(_dnse.get_info(ticker))

    assert result is not None
    assert result.symbol == "ABC.Z"
    assert result.exchange == "UPCOM"
    transport.assert_awaited_once_with(
        "https://api.dnse.com.vn/market-api/tickers?symbol=ABC.Z"
    )


def test_get_info_preserves_empty_index_and_optional_text(transport: AsyncMock) -> None:
    transport.return_value = HttpResponse(
        status=200,
        content=json.dumps(
            {
                "data": [
                    {
                        "symbol": "E1VFVN30",
                        "floor": "hose",
                        "type": "etf",
                        "companyName": "Example ETF",
                        "shortName": "",
                        "indexCode": "",
                        "gicsIndustry": "",
                        "gicsIndustryGroupSlug": None,
                    }
                ]
            }
        ),
    )

    assert asyncio.run(_dnse.get_info("E1VFVN30.VN")) == SymbolInfo(
        exchange="HOSE",
        symbol="E1VFVN30",
        name="Example ETF",
        overview="",
        short_name="",
        symbol_type="ETF",
        index_code="",
        industry="",
    )


def test_get_info_handles_absent_optional_fields(transport: AsyncMock) -> None:
    transport.return_value = HttpResponse(
        status=200,
        content=json.dumps(
            {"data": [{"symbol": "FPT", "floor": "HOSE", "companyName": "CTCP FPT"}]}
        ),
    )

    assert asyncio.run(_dnse.get_info("FPT")) == SymbolInfo(
        exchange="HOSE", symbol="FPT", name="CTCP FPT", overview=""
    )


@pytest.mark.parametrize("ticker", ["HOSE:FPT.VN", "ABC.VN.VN", "ABC..Z"])
def test_get_info_propagates_invalid_ticker_errors(
    ticker: str, transport: AsyncMock
) -> None:
    with pytest.raises(ValueError, match="Invalid ticker format"):
        asyncio.run(_dnse.get_info(ticker))
    transport.assert_not_awaited()


def test_get_info_rejects_non_string_input(transport: AsyncMock) -> None:
    with pytest.raises(TypeError, match="ticker must be a string"):
        asyncio.run(_dnse.get_info(None))  # type: ignore[arg-type]
    transport.assert_not_awaited()


@pytest.mark.parametrize("data", [[], [{"symbol": "OTHER"}]])
def test_get_info_returns_none_without_a_matching_symbol(
    data: list[dict[str, object]], transport: AsyncMock
) -> None:
    transport.return_value = HttpResponse(
        status=200, content=json.dumps({"data": data})
    )

    assert asyncio.run(_dnse.get_info("UNKNOWN")) is None


def test_get_info_returns_none_for_http_not_found(transport: AsyncMock) -> None:
    transport.return_value = HttpResponse(status=404, content="Not found")

    assert asyncio.run(_dnse.get_info("UNKNOWN")) is None


@pytest.mark.parametrize("status", [403, 429, 503])
def test_get_info_does_not_hide_http_failures(
    status: int, transport: AsyncMock
) -> None:
    transport.return_value = HttpResponse(status=status, content="Upstream error")

    with pytest.raises(RuntimeError, match=f"HTTP {status}"):
        asyncio.run(_dnse.get_info("FPT"))


def test_get_info_propagates_invalid_json(transport: AsyncMock) -> None:
    transport.return_value = HttpResponse(status=200, content="{invalid")

    with pytest.raises(json.JSONDecodeError):
        asyncio.run(_dnse.get_info("FPT"))


@pytest.mark.parametrize(
    "payload",
    [[], {}, {"data": {}}, {"data": [None]}, {"data": [{"symbol": None}]}],
)
def test_get_info_rejects_invalid_response_structures(
    payload: object, transport: AsyncMock
) -> None:
    transport.return_value = HttpResponse(status=200, content=json.dumps(payload))

    with pytest.raises(ValueError, match="DNSE"):
        asyncio.run(_dnse.get_info("FPT"))


@pytest.mark.parametrize(
    "updates",
    [
        {"floor": " "},
        {"companyName": None},
        {"type": 123},
        {"gicsSector": ["Unexpected list"]},
    ],
)
def test_get_info_rejects_invalid_profile_fields(
    updates: dict[str, object], record: dict[str, object], transport: AsyncMock
) -> None:
    record.update(updates)
    transport.return_value = HttpResponse(
        status=200, content=json.dumps({"data": [record]})
    )

    with pytest.raises(ValueError, match="DNSE"):
        asyncio.run(_dnse.get_info("FPT"))


@pytest.mark.parametrize(
    "error", [URLError("Connection failed"), TimeoutError("Request timed out")]
)
def test_get_info_propagates_transport_errors(
    error: Exception, transport: AsyncMock
) -> None:
    transport.side_effect = error

    with pytest.raises(type(error)) as raised:
        asyncio.run(_dnse.get_info("FPT"))
    assert raised.value is error


def test_get_info_propagates_cancellation(transport: AsyncMock) -> None:
    transport.side_effect = asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(_dnse.get_info("FPT"))


def test_get_info_multi_uses_the_same_profile_mapping_as_single_lookup(
    transport: AsyncMock,
) -> None:
    profile = asyncio.run(_dnse.get_info("FPT"))
    assert profile is not None
    transport.reset_mock()

    assert asyncio.run(_dnse.get_info_multi(["FPT", "UNKNOWN"])) == {"FPT": profile}
    transport.assert_awaited_once_with(
        "https://api.dnse.com.vn/market-api/tickers?symbol=FPT,UNKNOWN"
    )


def test_get_info_multi_normalizes_filters_and_deduplicates_tickers(
    transport: AsyncMock,
) -> None:
    transport.return_value = HttpResponse(
        status=200,
        content=json.dumps(
            {
                "data": [
                    {"symbol": "OTHER"},
                    {"symbol": "bid", "floor": "hose", "companyName": "BID"},
                    {"symbol": "abc.z", "floor": "upcom", "companyName": "Example"},
                ]
            }
        ),
    )
    tickers = [
        " hnx:bid ",
        "BID.VN",
        "BID",
        "ABC.Z.VN",
        "UNKNOWN",
        "",
        "HOSE:BID.VN",
        "BID,OTHER",
        None,
        123,
    ]

    result = asyncio.run(_dnse.get_info_multi(tickers))  # type: ignore[arg-type]

    assert result == {
        "BID": SymbolInfo(exchange="HOSE", symbol="BID", name="BID", overview=""),
        "ABC.Z": SymbolInfo(
            exchange="UPCOM", symbol="ABC.Z", name="Example", overview=""
        ),
    }
    transport.assert_awaited_once_with(
        "https://api.dnse.com.vn/market-api/tickers?symbol=BID,ABC.Z,UNKNOWN"
    )


@pytest.mark.parametrize("return_full_ticker", [False, None, True])
def test_get_info_multi_uses_reported_exchange_when_full_ticker_keyword_is_present(
    return_full_ticker: object, transport: AsyncMock
) -> None:
    result = asyncio.run(
        _dnse.get_info_multi(
            ["HNX:FPT"],
            return_full_ticker=return_full_ticker,
            unrelated=True,
        )
    )

    assert set(result) == {"HOSE:FPT"}
    assert result["HOSE:FPT"].symbol == "FPT"
    assert result["HOSE:FPT"].exchange == "HOSE"
    transport.assert_awaited_once_with(
        "https://api.dnse.com.vn/market-api/tickers?symbol=FPT"
    )


@pytest.mark.parametrize("tickers", [[], ["", "HOSE:FPT.VN"], [None, 123]])
def test_get_info_multi_returns_empty_without_fetching_for_no_valid_tickers(
    tickers: list[object], transport: AsyncMock, batch_sleep: AsyncMock
) -> None:
    assert asyncio.run(_dnse.get_info_multi(tickers)) == {}  # type: ignore[arg-type]
    transport.assert_not_awaited()
    batch_sleep.assert_not_awaited()


@pytest.mark.parametrize("tickers", [None, "FPT", 123])
def test_get_info_multi_rejects_non_list_input(
    tickers: object, transport: AsyncMock
) -> None:
    with pytest.raises(TypeError, match="tickers must be a list"):
        asyncio.run(_dnse.get_info_multi(tickers))  # type: ignore[arg-type]

    transport.assert_not_awaited()


@pytest.mark.parametrize("count", [20, 21, 41])
def test_get_info_multi_batches_unique_symbols_in_groups_of_at_most_twenty(
    count: int, transport: AsyncMock, batch_sleep: AsyncMock
) -> None:
    symbols = [f"S{i}" for i in range(count)]
    batches = [symbols[start : start + 20] for start in range(0, count, 20)]
    transport.side_effect = [
        HttpResponse(
            status=200,
            content=json.dumps(
                {
                    "data": [
                        {"symbol": code, "floor": "HOSE", "companyName": code}
                        for code in batch
                    ]
                }
            ),
        )
        for batch in batches
    ]
    tickers = [
        ticker for code in symbols for ticker in (f"hose:{code}", f"{code}.VN")
    ] + [""]

    result = asyncio.run(_dnse.get_info_multi(tickers))

    assert set(result) == set(symbols)
    assert all(profile.symbol == code for code, profile in result.items())
    assert transport.await_args_list == [
        call(f"https://api.dnse.com.vn/market-api/tickers?symbol={','.join(batch)}")
        for batch in batches
    ]
    assert batch_sleep.await_count == len(batches) - 1


def test_get_info_multi_logs_each_batch_duration_counts_and_overall_progress(
    transport: AsyncMock,
    batch_sleep: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    transport.side_effect = [
        HttpResponse(
            status=200,
            content=json.dumps(
                {
                    "data": [
                        {"symbol": code, "floor": "HOSE", "companyName": code}
                        for code in batch
                    ]
                }
            ),
        )
        for batch in [["S0", "S1"], ["S20"]]
    ]
    monkeypatch.setattr(
        _dnse, "perf_counter", Mock(side_effect=[10.0, 10.2, 20.0, 20.3])
    )
    caplog.set_level(logging.INFO, logger="vfinance._dnse")

    tickers = [f"S{i}" for i in range(21)] + ["S0.VN", " hose:s1 ", ""]
    asyncio.run(_dnse.get_info_multi(tickers))

    records = [record for record in caplog.records if record.name == "vfinance._dnse"]
    assert len(records) == 2
    for record, batch, duration, count, cumulative in zip(
        records, [1, 2], ["0.200s", "0.300s"], [2, 1], [2, 3], strict=True
    ):
        assert record.levelno == logging.INFO
        message = record.getMessage()
        assert f"batch {batch}" in message
        assert f"time_taken={duration}" in message
        assert "status=successful" in message
        assert f", fetched={count}, " in message
        assert f"total_fetched={cumulative}/21" in message


@pytest.mark.parametrize(
    ("outcome", "error_type"),
    [
        (HttpResponse(status=503, content="Unavailable"), None),
        (URLError("Connection failed"), URLError),
        (HttpResponse(status=200, content="{invalid"), json.JSONDecodeError),
    ],
)
def test_get_info_multi_logs_failed_batches_without_a_fetched_count(
    outcome: HttpResponse | Exception,
    error_type: type[Exception] | None,
    transport: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    transport.side_effect = [outcome]
    monkeypatch.setattr(_dnse, "perf_counter", Mock(side_effect=[10.0, 10.25]))
    caplog.set_level(logging.INFO, logger="vfinance._dnse")

    if error_type is None:
        assert asyncio.run(_dnse.get_info_multi(["BID"])) == {}
    else:
        with pytest.raises(error_type):
            asyncio.run(_dnse.get_info_multi(["BID"]))

    (record,) = [record for record in caplog.records if record.name == "vfinance._dnse"]
    assert record.levelno == logging.INFO
    message = record.getMessage()
    assert "time_taken=0.250s" in message
    assert "status=error" in message
    assert "fetched=" not in message


@pytest.mark.parametrize("delay", [2, 0.75, 0.25, 0.1])
def test_get_info_multi_uses_valid_batch_delay(
    delay: int | float,
    transport: AsyncMock,
    batch_sleep: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    transport.return_value = HttpResponse(status=200, content='{"data": []}')
    jitter = (0.25 + delay) / 2
    uniform = Mock(return_value=jitter)
    monkeypatch.setattr(random, "uniform", uniform)

    asyncio.run(
        _dnse.get_info_multi(
            [f"S{i}" for i in range(21)], delay_seconds_between_batch=delay
        )
    )

    uniform.assert_called_once_with(0.25, delay)
    batch_sleep.assert_awaited_once_with(jitter)


@pytest.mark.parametrize(
    "delay", [None, "1", False, True, 0, -1, float("nan"), float("inf")]
)
def test_get_info_multi_falls_back_to_default_for_invalid_batch_delay(
    delay: object,
    transport: AsyncMock,
    batch_sleep: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    transport.return_value = HttpResponse(status=200, content='{"data": []}')
    uniform = Mock(return_value=0.4)
    monkeypatch.setattr(random, "uniform", uniform)

    asyncio.run(
        _dnse.get_info_multi(
            [f"S{i}" for i in range(21)], delay_seconds_between_batch=delay
        )
    )

    uniform.assert_called_once_with(0.25, 0.5)
    batch_sleep.assert_awaited_once_with(0.4)


def test_get_info_multi_randomizes_pauses_only_between_batches(
    transport: AsyncMock,
    batch_sleep: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    transport.return_value = HttpResponse(status=200, content='{"data": []}')
    uniform = Mock(side_effect=[0.3, 0.4])
    monkeypatch.setattr(random, "uniform", uniform)
    events = Mock()
    events.attach_mock(transport, "fetch")
    events.attach_mock(uniform, "uniform")
    events.attach_mock(batch_sleep, "sleep")
    symbols = [f"S{i}" for i in range(41)]
    batches = [symbols[start : start + 20] for start in range(0, len(symbols), 20)]

    asyncio.run(_dnse.get_info_multi(symbols))

    assert events.mock_calls == [
        call.fetch(
            f"https://api.dnse.com.vn/market-api/tickers?symbol={','.join(batches[0])}"
        ),
        call.uniform(0.25, 0.5),
        call.sleep(0.3),
        call.fetch(
            f"https://api.dnse.com.vn/market-api/tickers?symbol={','.join(batches[1])}"
        ),
        call.uniform(0.25, 0.5),
        call.sleep(0.4),
        call.fetch(
            f"https://api.dnse.com.vn/market-api/tickers?symbol={','.join(batches[2])}"
        ),
    ]


def test_get_info_multi_propagates_cancellation_during_batch_delay(
    transport: AsyncMock, batch_sleep: AsyncMock
) -> None:
    transport.return_value = HttpResponse(status=200, content='{"data": []}')
    batch_sleep.side_effect = asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(_dnse.get_info_multi([f"S{i}" for i in range(21)]))

    transport.assert_awaited_once()
    batch_sleep.assert_awaited_once()


@pytest.mark.parametrize("status", [404, 503])
@pytest.mark.parametrize("earlier_success", [False, True])
def test_get_info_multi_stops_on_http_error_and_returns_collected_profiles(
    status: int,
    earlier_success: bool,
    transport: AsyncMock,
    batch_sleep: AsyncMock,
) -> None:
    symbols = [f"S{i}" for i in range(41)]
    records = [
        {"symbol": code, "floor": "HOSE", "companyName": code} for code in symbols[:20]
    ]
    transport.side_effect = (
        [HttpResponse(status=200, content=json.dumps({"data": records}))]
        if earlier_success
        else []
    ) + [HttpResponse(status=status, content="Upstream error")]

    result = asyncio.run(_dnse.get_info_multi(symbols))

    assert result == (
        {
            code: SymbolInfo(exchange="HOSE", symbol=code, name=code, overview="")
            for code in symbols[:20]
        }
        if earlier_success
        else {}
    )
    assert transport.await_count == (2 if earlier_success else 1)
    assert batch_sleep.await_count == (1 if earlier_success else 0)


@pytest.mark.parametrize(
    "error", [URLError("Connection failed"), TimeoutError("Request timed out")]
)
@pytest.mark.parametrize("earlier_success", [False, True])
def test_get_info_multi_propagates_original_network_errors(
    error: Exception,
    earlier_success: bool,
    transport: AsyncMock,
    batch_sleep: AsyncMock,
) -> None:
    transport.side_effect = (
        [
            HttpResponse(
                status=200,
                content=json.dumps(
                    {"data": [{"symbol": "S0", "floor": "HOSE", "companyName": "S0"}]}
                ),
            )
        ]
        if earlier_success
        else []
    ) + [error]

    with pytest.raises(type(error)) as raised:
        asyncio.run(_dnse.get_info_multi([f"S{i}" for i in range(21)]))

    assert raised.value is error
    assert transport.await_count == (2 if earlier_success else 1)
    assert batch_sleep.await_count == (1 if earlier_success else 0)


@pytest.mark.parametrize(
    ("content", "error_type"),
    [
        ("{invalid", json.JSONDecodeError),
        (json.dumps({"data": {}}), ValueError),
        (json.dumps({"data": [None]}), ValueError),
        (json.dumps({"data": [{"symbol": None}]}), ValueError),
        (
            json.dumps(
                {"data": [{"symbol": "FPT", "floor": "HOSE", "companyName": None}]}
            ),
            ValueError,
        ),
    ],
)
def test_get_info_multi_propagates_response_and_profile_errors(
    content: str, error_type: type[Exception], transport: AsyncMock
) -> None:
    transport.return_value = HttpResponse(status=200, content=content)

    with pytest.raises(error_type):
        asyncio.run(_dnse.get_info_multi(["FPT"]))


def test_get_info_multi_returns_empty_when_no_symbols_match(
    transport: AsyncMock,
) -> None:
    assert asyncio.run(_dnse.get_info_multi(["UNKNOWN"])) == {}


def test_get_info_multi_propagates_cancellation(transport: AsyncMock) -> None:
    transport.side_effect = asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(_dnse.get_info_multi(["FPT"]))


@pytest.fixture
def quote_now(monkeypatch: pytest.MonkeyPatch) -> datetime:
    now = datetime(2026, 11, 30, 10, 30, 0, 654321, tzinfo=_dnse._MARKET_TIMEZONE)

    class FixedDateTime(datetime):
        @classmethod
        def now(cls, tz: tzinfo | None = None) -> datetime:
            return now.astimezone(tz) if tz is not None else now.replace(tzinfo=None)

    monkeypatch.setattr(_dnse, "datetime", FixedDateTime)
    return now


@pytest.fixture
def quote_payload(quote_now: datetime) -> dict[str, object]:
    end = int(quote_now.timestamp())
    return {
        "t": [end - 120, end - 60],
        "o": [44.0, 44.6],
        "h": [44.4, 44.9],
        "l": [43.9, 44.5],
        "c": [44.3, 44.7],
        "v": [123, 456.0],
        "nextTime": 0,
    }


@pytest.fixture
def quote_transport(
    monkeypatch: pytest.MonkeyPatch, quote_payload: dict[str, object]
) -> AsyncMock:
    fetch = AsyncMock(
        return_value=HttpResponse(status=200, content=json.dumps(quote_payload))
    )
    monkeypatch.setattr(_dnse._utils, "fetch_url_async", fetch)
    return fetch


@pytest.fixture
def quote_profile(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    lookup = AsyncMock(
        return_value=SymbolInfo(
            exchange="HOSE", symbol="FPT", name="CTCP FPT", overview=""
        )
    )
    monkeypatch.setattr(_dnse, "get_info", lookup)
    return lookup


@pytest.mark.parametrize(
    ("ticker", "symbol"),
    [("fpt", "FPT"), (" HNX:Fpt ", "FPT"), ("FPT.vn", "FPT"), ("ABC.Z.VN", "ABC.Z")],
)
def test_get_quote_aggregates_bars_in_vnd_and_market_time(
    ticker: str,
    symbol: str,
    quote_now: datetime,
    quote_transport: AsyncMock,
    quote_profile: AsyncMock,
) -> None:
    result = asyncio.run(_dnse.get_quote(ticker))
    end = int(quote_now.timestamp())
    start = int(
        quote_now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    )

    assert result == StockQuote(
        timestamp=datetime.fromtimestamp(end - 60, tz=_dnse._MARKET_TIMEZONE),
        exchange="HOSE",
        symbol=symbol,
        market_price=44_700.0,
        open=44_000.0,
        high=44_900.0,
        low=43_900.0,
        volume=579,
        close=44_700.0,
    )
    quote_transport.assert_awaited_once_with(
        f"https://api.dnse.com.vn/chart-api/v2/ohlcs/stock"
        f"?symbol={symbol}&resolution=1&from={start}&to={end}"
    )
    quote_profile.assert_awaited_once_with(symbol)
    assert result.timestamp.utcoffset() == timedelta(hours=7)
    assert result.timestamp_str == "2026-11-30T10:29:00+07:00"


def test_get_quote_includes_intermediate_extremes_and_all_volume(
    quote_now: datetime,
    quote_payload: dict[str, object],
    quote_transport: AsyncMock,
    quote_profile: AsyncMock,
) -> None:
    end = int(quote_now.timestamp())
    quote_payload.update(
        {
            "t": [end - 180, end - 120, end - 60],
            "o": [44.0, 44.6, 44.7],
            "h": [44.4, 45.2, 44.9],
            "l": [43.9, 43.2, 44.5],
            "c": [44.3, 44.7, 44.8],
            "v": [123, 456.0, 789],
        }
    )
    quote_transport.return_value = HttpResponse(
        status=200, content=json.dumps(quote_payload)
    )

    result = asyncio.run(_dnse.get_quote("FPT"))

    assert result == StockQuote(
        timestamp=datetime.fromtimestamp(end - 60, tz=_dnse._MARKET_TIMEZONE),
        exchange="HOSE",
        symbol="FPT",
        market_price=44_800.0,
        open=44_000.0,
        high=45_200.0,
        low=43_200.0,
        volume=1368,
        close=44_800.0,
    )


@pytest.mark.parametrize("has_history", [False, True])
def test_get_quote_searches_back_over_non_trading_days_without_reversed_ranges(
    has_history: bool,
    quote_now: datetime,
    quote_payload: dict[str, object],
    quote_transport: AsyncMock,
    quote_profile: AsyncMock,
) -> None:
    history_end = datetime(2026, 11, 27, 15, tzinfo=_dnse._MARKET_TIMEZONE)
    empty = {field: [] for field in ("t", "o", "h", "l", "c", "v")}
    if has_history:
        history = {
            **quote_payload,
            "t": [
                int(history_end.timestamp()) - 960,
                int(history_end.timestamp()) - 900,
            ],
        }
    else:
        history = {**empty, "nextTime": 0}
    quote_transport.side_effect = [
        HttpResponse(
            status=200,
            content=json.dumps({**empty, "nextTime": int(history_end.timestamp())}),
        ),
        HttpResponse(status=200, content=json.dumps(history)),
    ]

    result = asyncio.run(_dnse.get_quote("FPT"))

    start = int(
        quote_now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    )
    history_start = int(history_end.replace(hour=0).timestamp())
    prefix = "https://api.dnse.com.vn/chart-api/v2/ohlcs/stock?symbol=FPT&resolution=1"
    assert quote_transport.await_args_list == [
        call(f"{prefix}&from={start}&to={int(quote_now.timestamp())}"),
        call(f"{prefix}&from={history_start}&to={int(history_end.timestamp())}"),
    ]
    if has_history:
        assert result is not None
        assert result.timestamp == history_end - timedelta(minutes=15)
        assert result.close == 44_700.0
        quote_profile.assert_awaited_once_with("FPT")
    else:
        assert result is None
        quote_profile.assert_not_awaited()


@pytest.mark.parametrize(
    ("status", "payload"),
    [
        (404, "Not found"),
        (400, {"status": 400, "code": "BAD_REQUEST", "message": "invalid symbol"}),
        (200, {"status": 400, "code": "BAD_REQUEST", "message": "invalid symbol"}),
        (400, {"status": 400, "code": "BAD_REQUEST", "message": "invalid resolution"}),
        (200, {"status": 503, "message": "Upstream error"}),
        (503, {"message": "Service unavailable"}),
        (200, []),
        (200, {}),
        (200, {field: None for field in ("t", "o", "h", "l", "c", "v")}),
        (
            200,
            {**{field: [] for field in ("t", "o", "h", "l", "c", "v")}, "nextTime": 0},
        ),
    ],
)
def test_get_quote_returns_none_when_the_symbol_or_history_is_unavailable(
    status: int,
    payload: object,
    quote_transport: AsyncMock,
    quote_profile: AsyncMock,
) -> None:
    quote_transport.return_value = HttpResponse(
        status=status,
        content=payload if isinstance(payload, str) else json.dumps(payload),
    )

    assert asyncio.run(_dnse.get_quote("UNKNOWN")) is None
    quote_transport.assert_awaited_once()
    quote_profile.assert_not_awaited()


@pytest.mark.parametrize("field", ["t", "o", "h", "l", "c"])
def test_get_quote_returns_none_for_any_missing_required_response_field(
    field: str,
    quote_payload: dict[str, object],
    quote_transport: AsyncMock,
    quote_profile: AsyncMock,
) -> None:
    quote_payload.pop(field)
    quote_transport.return_value = HttpResponse(
        status=200, content=json.dumps(quote_payload)
    )

    assert asyncio.run(_dnse.get_quote("FPT")) is None
    quote_transport.assert_awaited_once()
    quote_profile.assert_not_awaited()


@pytest.mark.parametrize("days_back", [14, 15])
def test_get_quote_limits_cursor_jumps_to_fourteen_previous_days(
    days_back: int,
    quote_now: datetime,
    quote_payload: dict[str, object],
    quote_transport: AsyncMock,
    quote_profile: AsyncMock,
) -> None:
    today = quote_now.replace(hour=0, minute=0, second=0, microsecond=0)
    history_start = today - timedelta(days=days_back)
    history_end = history_start + timedelta(hours=15)
    empty = {field: [] for field in ("t", "o", "h", "l", "c", "v")}
    responses = [
        HttpResponse(
            status=200,
            content=json.dumps({**empty, "nextTime": int(history_end.timestamp())}),
        )
    ]
    if days_back == 14:
        responses.append(
            HttpResponse(
                status=200,
                content=json.dumps(
                    {
                        **quote_payload,
                        "t": [
                            int(history_end.timestamp()) - 960,
                            int(history_end.timestamp()) - 900,
                        ],
                    }
                ),
            )
        )
    quote_transport.side_effect = responses

    result = asyncio.run(_dnse.get_quote("FPT"))

    if days_back == 14:
        assert result is not None
        assert result.timestamp == history_end - timedelta(minutes=15)
        prefix = (
            "https://api.dnse.com.vn/chart-api/v2/ohlcs/stock?symbol=FPT&resolution=1"
        )
        assert quote_transport.await_args_list[-1] == call(
            f"{prefix}&from={int(history_start.timestamp())}&to={int(history_end.timestamp())}"
        )
        assert quote_transport.await_count == 2
        quote_profile.assert_awaited_once_with("FPT")
    else:
        assert result is None
        quote_transport.assert_awaited_once()
        quote_profile.assert_not_awaited()


def test_get_quote_stops_after_fourteen_days_of_empty_history(
    quote_now: datetime,
    quote_transport: AsyncMock,
    quote_profile: AsyncMock,
) -> None:
    today = quote_now.replace(hour=0, minute=0, second=0, microsecond=0)
    empty = {field: [] for field in ("t", "o", "h", "l", "c", "v")}
    quote_transport.side_effect = [
        HttpResponse(
            status=200,
            content=json.dumps(
                {
                    **empty,
                    "nextTime": int(
                        (today - timedelta(days=day) + timedelta(hours=15)).timestamp()
                    ),
                }
            ),
        )
        for day in range(1, 16)
    ]

    assert asyncio.run(_dnse.get_quote("FPT")) is None
    assert quote_transport.await_count == 15
    last_start = int((today - timedelta(days=14)).timestamp())
    assert f"&from={last_start}&" in quote_transport.await_args_list[-1].args[0]
    quote_profile.assert_not_awaited()


@pytest.mark.parametrize("close", [None, 0.0])
def test_get_quote_preserves_null_and_zero_close_with_a_market_price(
    close: float | None,
    quote_payload: dict[str, object],
    quote_transport: AsyncMock,
    quote_profile: AsyncMock,
) -> None:
    quote_payload["c"] = [44.3, close]
    quote_transport.return_value = HttpResponse(
        status=200, content=json.dumps(quote_payload)
    )

    result = asyncio.run(_dnse.get_quote("FPT"))

    assert result is not None
    assert result.close == close
    assert result.market_price == (44_600.0 if close is None else 0.0)
    assert result.open == 44_000.0


def test_get_quote_rejects_an_invalid_fallback_market_price(
    quote_payload: dict[str, object],
    quote_transport: AsyncMock,
    quote_profile: AsyncMock,
) -> None:
    quote_payload["c"] = [44.3, None]
    quote_payload["o"] = [44.0, None]
    quote_transport.return_value = HttpResponse(
        status=200, content=json.dumps(quote_payload)
    )

    with pytest.raises(ValueError):
        asyncio.run(_dnse.get_quote("FPT"))
    quote_profile.assert_not_awaited()


@pytest.mark.parametrize(
    ("ticker", "error_type"), [("HOSE:FPT.VN", ValueError), (None, TypeError)]
)
def test_get_quote_rejects_invalid_input_before_fetching(
    ticker: object,
    error_type: type[Exception],
    quote_transport: AsyncMock,
    quote_profile: AsyncMock,
) -> None:
    with pytest.raises(error_type):
        asyncio.run(_dnse.get_quote(ticker))  # type: ignore[arg-type]

    quote_transport.assert_not_awaited()
    quote_profile.assert_not_awaited()


@pytest.mark.parametrize(
    ("status", "payload"),
    [
        (400, "Bad request"),
        (503, "Upstream error"),
    ],
)
def test_get_quote_propagates_server_failures(
    status: int,
    payload: object,
    quote_transport: AsyncMock,
    quote_profile: AsyncMock,
) -> None:
    quote_transport.return_value = HttpResponse(
        status=status,
        content=payload if isinstance(payload, str) else json.dumps(payload),
    )

    with pytest.raises(RuntimeError, match="DNSE quote"):
        asyncio.run(_dnse.get_quote("FPT"))
    quote_profile.assert_not_awaited()


def test_get_quote_propagates_invalid_json(
    quote_transport: AsyncMock, quote_profile: AsyncMock
) -> None:
    quote_transport.return_value = HttpResponse(status=200, content="{invalid")

    with pytest.raises(json.JSONDecodeError):
        asyncio.run(_dnse.get_quote("FPT"))
    quote_profile.assert_not_awaited()


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("c", None),
        ("v", [123]),
        ("o", ["44.0", 44.6]),
        ("h", [44.4, float("nan")]),
        ("h", [float("nan"), 44.9]),
        ("l", [-1.0, 44.5]),
        ("v", [123, 1.5]),
        ("v", [1.5, 456]),
        ("v", [0.5, 0.5]),
        ("v", [True, 456]),
        ("t", [0, True]),
        ("t", [0, 1e300]),
        ("o", [1e308, 44.6]),
    ],
)
def test_get_quote_rejects_malformed_arrays_and_quote_values(
    field: str,
    value: object,
    quote_payload: dict[str, object],
    quote_transport: AsyncMock,
    quote_profile: AsyncMock,
) -> None:
    quote_payload[field] = value
    quote_transport.return_value = HttpResponse(
        status=200, content=json.dumps(quote_payload)
    )

    with pytest.raises(ValueError):
        asyncio.run(_dnse.get_quote("FPT"))
    quote_profile.assert_not_awaited()


@pytest.mark.parametrize("next_time", [None, 1.5, "now"])
def test_get_quote_rejects_invalid_or_non_progressing_pagination(
    next_time: object,
    quote_now: datetime,
    quote_transport: AsyncMock,
    quote_profile: AsyncMock,
) -> None:
    if next_time == "now":
        next_time = int(quote_now.timestamp())
    quote_transport.return_value = HttpResponse(
        status=200,
        content=json.dumps(
            {
                **{field: [] for field in ("t", "o", "h", "l", "c", "v")},
                "nextTime": next_time,
            }
        ),
    )

    with pytest.raises(ValueError, match="DNSE quote"):
        asyncio.run(_dnse.get_quote("FPT"))
    quote_transport.assert_awaited_once()
    quote_profile.assert_not_awaited()


@pytest.mark.parametrize(
    "error",
    [
        URLError("Connection failed"),
        TimeoutError("Request timed out"),
        asyncio.CancelledError(),
    ],
)
def test_get_quote_propagates_transport_failures_and_cancellation(
    error: BaseException, quote_transport: AsyncMock, quote_profile: AsyncMock
) -> None:
    quote_transport.side_effect = error

    with pytest.raises(type(error)) as raised:
        asyncio.run(_dnse.get_quote("FPT"))
    assert raised.value is error
    quote_profile.assert_not_awaited()


def test_get_quote_returns_none_without_a_listing_profile(
    quote_transport: AsyncMock, quote_profile: AsyncMock
) -> None:
    quote_profile.return_value = None

    assert asyncio.run(_dnse.get_quote("FPT")) is None
    quote_transport.assert_awaited_once()
    quote_profile.assert_awaited_once_with("FPT")


def test_get_quote_propagates_listing_lookup_failures(
    quote_transport: AsyncMock, quote_profile: AsyncMock
) -> None:
    error = TimeoutError("Listing lookup timed out")
    quote_profile.side_effect = error

    with pytest.raises(TimeoutError) as raised:
        asyncio.run(_dnse.get_quote("FPT"))
    assert raised.value is error
    quote_transport.assert_awaited_once()


@pytest.fixture
def history_payload(quote_now: datetime) -> dict[str, object]:
    end = int(quote_now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
    return {
        "t": [end - 2 * 86400, end - 86400],
        "o": [44.0, 45.0],
        "h": [44.9, 46.0],
        "l": [43.9, 44.9],
        "c": [44.7, 45.6],
        "v": [123, 456.0],
    }


@pytest.fixture
def history_transport(
    monkeypatch: pytest.MonkeyPatch, history_payload: dict[str, object]
) -> AsyncMock:
    fetch = AsyncMock(
        return_value=HttpResponse(status=200, content=json.dumps(history_payload))
    )
    monkeypatch.setattr(_dnse._utils, "fetch_url_async", fetch)
    return fetch


@pytest.mark.parametrize(
    ("ticker", "symbol"),
    [("fpt", "FPT"), (" HNX:Fpt ", "FPT"), ("ABC.Z.VN", "ABC.Z")],
)
def test_get_history_maps_each_daily_bar_to_a_quote(
    ticker: str,
    symbol: str,
    quote_now: datetime,
    history_transport: AsyncMock,
    quote_profile: AsyncMock,
) -> None:
    end = int(quote_now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp())

    result = asyncio.run(_dnse.get_history(ticker))

    assert result == [
        StockQuote(
            timestamp=datetime.fromtimestamp(
                end - 2 * 86400, tz=_dnse._MARKET_TIMEZONE
            ),
            exchange="HOSE",
            symbol=symbol,
            market_price=44_700.0,
            open=44_000.0,
            high=44_900.0,
            low=43_900.0,
            volume=123,
            close=44_700.0,
        ),
        StockQuote(
            timestamp=datetime.fromtimestamp(end - 86400, tz=_dnse._MARKET_TIMEZONE),
            exchange="HOSE",
            symbol=symbol,
            market_price=45_600.0,
            open=45_000.0,
            high=46_000.0,
            low=44_900.0,
            volume=456,
            close=45_600.0,
        ),
    ]
    history_transport.assert_awaited_once_with(
        f"https://api.dnse.com.vn/chart-api/v2/ohlcs/stock"
        f"?symbol={symbol}&resolution=1D&from={end - 30 * 86400}&to={end}"
    )
    quote_profile.assert_awaited_once_with(symbol)


@pytest.mark.parametrize(
    ("num_days", "expected_days"), [(0, 30), (-7, 30), (1, 1), (7, 7)]
)
def test_get_history_uses_the_requested_midnight_bounded_window(
    num_days: int,
    expected_days: int,
    quote_now: datetime,
    history_transport: AsyncMock,
    quote_profile: AsyncMock,
) -> None:
    history_transport.return_value = HttpResponse(
        status=200,
        content=json.dumps({field: [] for field in ("t", "o", "h", "l", "c", "v")}),
    )
    end = int(quote_now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp())

    assert asyncio.run(_dnse.get_history("FPT", num_days)) == []
    history_transport.assert_awaited_once_with(
        f"https://api.dnse.com.vn/chart-api/v2/ohlcs/stock"
        f"?symbol=FPT&resolution=1D&from={end - expected_days * 86400}&to={end}"
    )
    quote_profile.assert_not_awaited()


@pytest.mark.parametrize("field", ["t", "o", "h", "l", "c", "v"])
def test_get_history_returns_none_when_a_required_response_field_is_missing(
    field: str,
    history_payload: dict[str, object],
    history_transport: AsyncMock,
    quote_profile: AsyncMock,
) -> None:
    history_payload.pop(field)
    history_transport.return_value = HttpResponse(
        status=200, content=json.dumps(history_payload)
    )

    assert asyncio.run(_dnse.get_history("UNKNOWN")) is None
    history_transport.assert_awaited_once()
    quote_profile.assert_not_awaited()


@pytest.mark.parametrize(
    ("status", "payload"),
    [
        (404, "Not found"),
        (200, []),
        (503, {"message": "Service unavailable"}),
        (200, {field: None for field in ("t", "o", "h", "l", "c", "v")}),
    ],
)
def test_get_history_returns_none_for_unavailable_symbols(
    status: int,
    payload: object,
    history_transport: AsyncMock,
    quote_profile: AsyncMock,
) -> None:
    history_transport.return_value = HttpResponse(
        status=status,
        content=payload if isinstance(payload, str) else json.dumps(payload),
    )

    assert asyncio.run(_dnse.get_history("UNKNOWN")) is None
    history_transport.assert_awaited_once()
    quote_profile.assert_not_awaited()


def test_get_history_preserves_each_null_or_zero_close(
    history_payload: dict[str, object],
    history_transport: AsyncMock,
    quote_profile: AsyncMock,
) -> None:
    history_payload["c"] = [None, 0.0]
    history_transport.return_value = HttpResponse(
        status=200, content=json.dumps(history_payload)
    )

    result = asyncio.run(_dnse.get_history("FPT"))

    assert result is not None
    assert [quote.close for quote in result] == [None, 0.0]
    assert [quote.market_price for quote in result] == [44_000.0, 0.0]
    assert [quote.open for quote in result] == [44_000.0, 45_000.0]
    quote_profile.assert_awaited_once_with("FPT")


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("v", [123]),
        ("h", None),
        ("t", [True, 1]),
        ("t", [1e300, 1]),
        ("o", [44.0, 1e308]),
        ("l", [43.9, float("nan")]),
        ("v", [1.5, 456]),
    ],
)
def test_get_history_rejects_malformed_daily_bars_before_profile_lookup(
    field: str,
    value: object,
    history_payload: dict[str, object],
    history_transport: AsyncMock,
    quote_profile: AsyncMock,
) -> None:
    history_payload[field] = value
    history_transport.return_value = HttpResponse(
        status=200, content=json.dumps(history_payload)
    )

    with pytest.raises(ValueError):
        asyncio.run(_dnse.get_history("FPT"))
    quote_profile.assert_not_awaited()


@pytest.mark.parametrize(
    ("ticker", "num_days", "error_type"),
    [
        (None, 30, TypeError),
        ("HOSE:FPT.VN", 30, ValueError),
        ("FPT", True, TypeError),
        ("FPT", 1.5, TypeError),
    ],
)
def test_get_history_rejects_invalid_inputs_before_fetching(
    ticker: object,
    num_days: object,
    error_type: type[Exception],
    history_transport: AsyncMock,
    quote_profile: AsyncMock,
) -> None:
    with pytest.raises(error_type):
        asyncio.run(_dnse.get_history(ticker, num_days))  # type: ignore[arg-type]
    history_transport.assert_not_awaited()
    quote_profile.assert_not_awaited()


@pytest.mark.parametrize(
    ("status", "content", "error_type"),
    [(503, "Failure", RuntimeError), (200, "{invalid", json.JSONDecodeError)],
)
def test_get_history_propagates_http_and_json_errors(
    status: int,
    content: str,
    error_type: type[Exception],
    history_transport: AsyncMock,
    quote_profile: AsyncMock,
) -> None:
    history_transport.return_value = HttpResponse(status=status, content=content)

    with pytest.raises(error_type):
        asyncio.run(_dnse.get_history("FPT"))
    quote_profile.assert_not_awaited()


def test_get_history_rejects_http_errors_with_quote_fields(
    history_payload: dict[str, object],
    history_transport: AsyncMock,
    quote_profile: AsyncMock,
) -> None:
    history_transport.return_value = HttpResponse(
        status=503, content=json.dumps(history_payload)
    )

    with pytest.raises(RuntimeError, match="DNSE history"):
        asyncio.run(_dnse.get_history("FPT"))
    quote_profile.assert_not_awaited()


@pytest.mark.parametrize(
    "error",
    [
        URLError("Connection failed"),
        TimeoutError("Timed out"),
        asyncio.CancelledError(),
    ],
)
def test_get_history_propagates_transport_failures_and_cancellation(
    error: BaseException,
    history_transport: AsyncMock,
    quote_profile: AsyncMock,
) -> None:
    history_transport.side_effect = error

    with pytest.raises(type(error)) as raised:
        asyncio.run(_dnse.get_history("FPT"))
    assert raised.value is error
    quote_profile.assert_not_awaited()


def test_get_history_returns_none_without_a_listing_profile(
    history_transport: AsyncMock, quote_profile: AsyncMock
) -> None:
    quote_profile.return_value = None

    assert asyncio.run(_dnse.get_history("FPT")) is None
    history_transport.assert_awaited_once()
    quote_profile.assert_awaited_once_with("FPT")


def test_get_history_propagates_listing_lookup_failures(
    history_transport: AsyncMock, quote_profile: AsyncMock
) -> None:
    error = TimeoutError("Listing lookup timed out")
    quote_profile.side_effect = error

    with pytest.raises(TimeoutError) as raised:
        asyncio.run(_dnse.get_history("FPT"))
    assert raised.value is error
    history_transport.assert_awaited_once()


@pytest.mark.parametrize(
    ("index_code", "query_code"),
    [
        (" vn30 ", "VN30"),
        ("vn100", "VN100"),
        ("hNx30", "HNX30"),
        ("hose", "HOSE"),
        ("hnx", "HNX"),
        ("upcom", "UPCOM"),
        ("VNIndex", "VNINDEX"),
    ],
)
def test_get_index_members_reads_symbols_in_response_order(
    index_code: str, query_code: str, transport: AsyncMock
) -> None:
    transport.return_value = HttpResponse(
        status=200, content=json.dumps({"symbols": ["BID", "ACB"], "total": 2})
    )

    assert asyncio.run(_dnse.get_index_members(index_code)) == ["BID", "ACB"]
    transport.assert_awaited_once_with(
        f"https://api.dnse.com.vn/chart-api/symbols?type={query_code}"
    )


@pytest.mark.parametrize("index_code", ["VN50", "VN30.VN", "", None, 30])
def test_get_index_members_rejects_unsupported_input_before_fetching(
    index_code: object, transport: AsyncMock
) -> None:
    assert asyncio.run(_dnse.get_index_members(index_code)) == []  # type: ignore[arg-type]
    transport.assert_not_awaited()


@pytest.mark.parametrize(
    ("status", "content"),
    [
        (404, "Not found"),
        (503, '{"symbols":["BID"]}'),
        (200, "{invalid"),
        (200, "[]"),
        (200, "{}"),
        (200, '{"symbols":null}'),
        (200, '{"symbols":"BID"}'),
        (200, '{"symbols":["BID",null]}'),
        (200, '{"symbols":["BID"," "]}'),
        (200, '{"symbols":[]}'),
    ],
)
def test_get_index_members_returns_empty_for_unavailable_or_invalid_responses(
    status: int, content: str, transport: AsyncMock
) -> None:
    transport.return_value = HttpResponse(status=status, content=content)

    assert asyncio.run(_dnse.get_index_members("VN30")) == []
    transport.assert_awaited_once()


@pytest.mark.parametrize(
    "error",
    [
        URLError("Connection failed"),
        TimeoutError("Request timed out"),
        ValueError("Unsupported content encoding"),
    ],
)
def test_get_index_members_returns_empty_for_fetch_errors(
    error: Exception, transport: AsyncMock
) -> None:
    transport.side_effect = error

    assert asyncio.run(_dnse.get_index_members("VN30")) == []
    transport.assert_awaited_once()


def test_get_index_members_propagates_cancellation(transport: AsyncMock) -> None:
    error = asyncio.CancelledError()
    transport.side_effect = error

    with pytest.raises(asyncio.CancelledError) as raised:
        asyncio.run(_dnse.get_index_members("VN30"))
    assert raised.value is error


@pytest.fixture
def sector_transport(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    monkeypatch.setattr(
        _dnse,
        "DNSE_GICS_SECTORS",
        {"BANKING": "ngan-hang", "CUSTOM": "custom-slug"},
    )
    fetch = AsyncMock(
        return_value=HttpResponse(
            status=200, content=json.dumps({"symbols": ["BID", "ACB"]})
        )
    )
    monkeypatch.setattr(_dnse._utils, "fetch_url_async", fetch)
    return fetch


@pytest.mark.parametrize(
    ("sector_slug", "query_slug"),
    [
        ("ngan-hang", "ngan-hang"),
        (" NGAN-HANG ", "ngan-hang"),
        (" CuStOm-SlUg ", "custom-slug"),
    ],
)
def test_get_sector_members_reads_supported_symbols_in_response_order(
    sector_slug: str, query_slug: str, sector_transport: AsyncMock
) -> None:
    assert asyncio.run(_dnse.get_sector_members(sector_slug)) == ["BID", "ACB"]
    sector_transport.assert_awaited_once_with(
        f"https://api.dnse.com.vn/market-api/gics/sectors/{query_slug}"
    )


@pytest.mark.parametrize("sector_slug", ["BANKING", "unknown", "", None, 123])
def test_get_sector_members_rejects_unsupported_input_before_fetching(
    sector_slug: object, sector_transport: AsyncMock
) -> None:
    assert asyncio.run(_dnse.get_sector_members(sector_slug)) == []  # type: ignore[arg-type]
    sector_transport.assert_not_awaited()


def test_get_sector_members_returns_empty_when_mapping_is_unavailable(
    monkeypatch: pytest.MonkeyPatch, sector_transport: AsyncMock
) -> None:
    monkeypatch.setattr(_dnse, "DNSE_GICS_SECTORS", {})

    assert asyncio.run(_dnse.get_sector_members("ngan-hang")) == []
    sector_transport.assert_not_awaited()


@pytest.mark.parametrize(
    ("status", "content"),
    [
        (404, "Not found"),
        (503, '{"symbols":["BID"]}'),
        (200, "{invalid"),
        (200, "[]"),
        (200, "{}"),
        (200, '{"symbols":null}'),
        (200, '{"symbols":"BID"}'),
        (200, '{"symbols":["BID",null]}'),
        (200, '{"symbols":["BID"," "]}'),
        (200, '{"symbols":[]}'),
    ],
)
def test_get_sector_members_returns_empty_for_unavailable_or_invalid_responses(
    status: int, content: str, sector_transport: AsyncMock
) -> None:
    sector_transport.return_value = HttpResponse(status=status, content=content)

    assert asyncio.run(_dnse.get_sector_members("ngan-hang")) == []
    sector_transport.assert_awaited_once()


@pytest.mark.parametrize(
    "error",
    [
        URLError("Connection failed"),
        TimeoutError("Request timed out"),
        ValueError("Unsupported content encoding"),
    ],
)
def test_get_sector_members_returns_empty_for_fetch_errors(
    error: Exception, sector_transport: AsyncMock
) -> None:
    sector_transport.side_effect = error

    assert asyncio.run(_dnse.get_sector_members("ngan-hang")) == []
    sector_transport.assert_awaited_once()


def test_get_sector_members_propagates_cancellation(
    sector_transport: AsyncMock,
) -> None:
    error = asyncio.CancelledError()
    sector_transport.side_effect = error

    with pytest.raises(asyncio.CancelledError) as raised:
        asyncio.run(_dnse.get_sector_members("ngan-hang"))
    assert raised.value is error
