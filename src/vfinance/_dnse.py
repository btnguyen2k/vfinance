"""Private module to fetch VN stock market data from DNSE/Entrade API

Disclaimer:
    Data is fetched from publicly accessible APIs or links provided by DNSE/Entrade.
    vfinance is not affiliated with or otherwise associated with DNSE/Entrade
    and assumes no responsibility for data availability, timeliness, or accuracy.
"""

import asyncio
import json
import logging
import math
import random
import re
from datetime import datetime, timedelta, timezone
from time import perf_counter

from . import _dnse_mqtt, _utils, models, utils

__all__ = [
    "get_info",
    "get_info_multi",
    "get_quote",
    "get_index_quote",
    "get_history",
    "get_index_history",
    "get_corp_actions_history",
    "get_index_members",
    "get_sector_members",
    "get_all_sector_snapshots",
    "get_upcoming_corp_actions",
]

_logger = logging.getLogger(__name__)

# Map industry-group names to their DNSE sector slugs.
DNSE_GICS_SECTORS: dict[str, str] = {}

_BASE_URL = "https://api.dnse.com.vn/"
_CORP_ACTIONS_URL = "https://api-bo.dnse.com.vn/senses-api/corporate-actions"
_MARKET_TIMEZONE = timezone(timedelta(hours=7), "Asia/Ho_Chi_Minh")
_SECONDS_PER_DAY = 24 * 60 * 60
_INDEX_EXCHANGES = {
    "VN30": "HOSE",
    "VN100": "HOSE",
    "VNINDEX": "HOSE",
    "HNX": "HNX",
    "HNX30": "HNX",
    "UPCOM": "UPCOM",
}
_SECTOR_RETURN_FIELDS = {
    "1d": "volatility",
    "7d": "volatility_7d",
    "1m": "volatility_1m",
    "3m": "volatility_3m",
    "6m": "volatility_6m",
    "1y": "volatility_1y",
    "3y": "volatility_3y",
    "5y": "volatility_5y",
}
_CORP_ACTION_TYPES: dict[str, utils.CorpActionType] = {
    "trả cổ tức bằng tiền mặt": utils.DIVIDEND,
    "thưởng cổ phiếu": utils.BONUS_SHARES,
    "trả cổ tức bằng cổ phiếu": utils.STOCK_DIVIDEND,
    "họp đhcđ bất thường": utils.EGM,
    "họp đhcđ thường niên": utils.AGM,
    "phát hành thêm": utils.ISSUE_SHARES,
}
_CORP_ACTION_NUMBER = r"\d+(?:[.,]\d+)?"


async def get_info(ticker: str) -> models.SymbolInfo | None:
    """Retrieve a VN stock symbol profile from DNSE/Entrade API.

    Args:
        ticker (str): CODE, EXCHANGE:CODE, or CODE.VN, such as fpt,
            HOSE:FPT, or FPT.VN. Case and surrounding whitespace are ignored.
            CODE may contain single dots between nonempty ASCII alphanumeric
            parts, such as ABC.Z, but must not end with .VN. Exchange prefixes
            contain only ASCII letters and cannot be combined with .VN.

    Returns:
        vfinance.models.SymbolInfo | None: An immutable profile containing the
            symbol, reported exchange, company names, instrument type, index
            membership, and available GICS classifications. Returns None for
            HTTP 404 or no matching symbol.

    Raises:
        TypeError: ticker is not a string.
        RuntimeError: The lookup returns an HTTP error other than 404.
        json.JSONDecodeError: The response is not valid JSON.
        ValueError: ticker is empty or malformed, the response structure or
            required symbol, exchange, or company name is invalid, a supplied
            profile field is not text, or the HTTP content encoding is unsupported.
        urllib.error.URLError: A connection or redirect failure occurs.
        OSError: A socket timeout, response-reading failure, or invalid gzip
            response occurs.
        http.client.HTTPException: An HTTP response is invalid or incomplete.
        EOFError: A compressed response is truncated.
        zlib.error: A compressed response cannot be decoded.
        asyncio.CancelledError: The task awaiting this lookup is canceled.
    """
    symbol = utils.normalize_ticker(ticker)

    response = await _utils.fetch_url_async(f"{_BASE_URL.rstrip('/')}/market-api/tickers?symbol={symbol}")
    if response.status == 404:
        return None
    if not response.is_successful():
        raise RuntimeError(f"DNSE ticker lookup returned HTTP {response.status}")

    payload = json.loads(response.content)
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
        raise ValueError("DNSE ticker response must contain a data list")

    for entry in payload["data"]:
        if not isinstance(entry, dict):
            raise ValueError("DNSE ticker entries must be objects")
        entry_symbol = _get_text(entry, "symbol")
        if not entry_symbol:
            raise ValueError("DNSE ticker entry is missing its symbol")
        if entry_symbol.upper() != symbol:
            continue

        return _parse_symbol_info(entry, symbol)
    return None


async def get_info_multi(tickers: list[str], **kwargs: object) -> dict[str, models.SymbolInfo]:
    """Retrieve multiple VN stock symbol profiles from DNSE/Entrade API.

    Args:
        tickers (list[str]): Tickers in the CODE, EXCHANGE:CODE, or CODE.VN
            formats accepted by get_info, such as BID, HOSE:BID, or BID.VN.
            Case and surrounding whitespace are ignored. Invalid entries,
            including non-strings, are skipped; duplicate normalized symbols
            are requested only once.
        **kwargs (object): Optional lookup preferences. Other keywords are
            ignored. Supported options:
            batch_size (int): Maximum symbols per batch. Missing, boolean,
                non-integer, or non-positive values use the default of 20.
            delay_seconds_between_batch (int | float): Pause endpoint in
                seconds, default 0.5. Missing, boolean, nonnumeric, non-finite,
                or non-positive values use 0.5. Before another batch, pause for
                a uniformly random duration between half this value and the
                full value.

    Returns:
        dict[str, vfinance.models.SymbolInfo]: Matching immutable profiles keyed
            by uppercase bare ticker codes, omitting missing symbols. Empty or
            entirely invalid input returns an empty dict without a request.
            Requests use batches of at most batch_size symbols. An HTTP error
            stops the lookup and returns profiles collected from earlier
            batches, or an empty dict if none succeeded.

    Raises:
        TypeError: tickers is not a list.
        json.JSONDecodeError: A successful HTTP response is not valid JSON.
        ValueError: A response structure or required profile field is invalid,
            a supplied profile field is not text, or the HTTP content encoding
            is unsupported.
        urllib.error.URLError: A connection or redirect failure occurs.
        OSError: A socket timeout, response-reading failure, or invalid gzip
            response occurs.
        http.client.HTTPException: An HTTP response is invalid or incomplete.
        EOFError: A compressed response is truncated.
        zlib.error: A compressed response cannot be decoded.
        asyncio.CancelledError: The task awaiting this lookup is canceled.
    """
    if not isinstance(tickers, list):
        raise TypeError("tickers must be a list")
    delay = _get_batch_delay(kwargs.get("delay_seconds_between_batch"))
    batch_size = kwargs.get("batch_size")
    if isinstance(batch_size, bool) or not isinstance(batch_size, int) or batch_size <= 0:
        batch_size = 20
    symbols = []
    for ticker in tickers:
        try:
            symbols.append(utils.normalize_ticker(ticker))
        except (TypeError, ValueError):
            continue
    symbols = list(dict.fromkeys(symbols))

    profiles = {}
    for start in range(0, len(symbols), batch_size):
        batch = symbols[start : start + batch_size]
        started = perf_counter()
        successful = False
        fetched = 0
        try:
            response = await _utils.fetch_url_async(
                f"{_BASE_URL.rstrip('/')}/market-api/tickers?symbol={','.join(batch)}", retries=2
            )
            if not response.is_successful():
                return profiles

            payload = json.loads(response.content)
            if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
                raise ValueError("DNSE ticker response must contain a data list")
            for entry in payload["data"]:
                if not isinstance(entry, dict):
                    raise ValueError("DNSE ticker entries must be objects")
                entry_symbol = _get_text(entry, "symbol")
                if not entry_symbol:
                    raise ValueError("DNSE ticker entry is missing its symbol")
                symbol = entry_symbol.upper()
                if symbol not in batch:
                    continue
                profiles[symbol] = _parse_symbol_info(entry, symbol)
                fetched += 1
            successful = True
        finally:
            elapsed = perf_counter() - started
            if successful:
                _logger.info(
                    "DNSE ticker batch %d: time_taken=%.3fs, status=successful, fetched=%d, total_fetched=%d/%d",
                    start // batch_size + 1,
                    elapsed,
                    fetched,
                    len(profiles),
                    len(symbols),
                )
            else:
                _logger.info(
                    "DNSE ticker batch %d: time_taken=%.3fs, status=error",
                    start // batch_size + 1,
                    elapsed,
                )
        if start + batch_size < len(symbols):
            delay_time = random.uniform(delay / 2, delay)
            _logger.info("Pausing %.3fs before next batch", delay_time)
            await asyncio.sleep(delay_time)
    return profiles


def _get_batch_delay(value: object) -> int | float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 < value < math.inf:
        return 0.5
    return value


def _parse_symbol_info(entry: dict[str, object], symbol: str) -> models.SymbolInfo:
    exchange = _get_text(entry, "floor")
    name = _get_text(entry, "companyName")
    if not exchange or not exchange.strip() or not name or not name.strip():
        raise ValueError("DNSE ticker entry is missing its exchange or name")
    symbol_type = _get_text(entry, "type")
    index_code = _get_text(entry, "indexCode")
    return models.SymbolInfo(
        exchange=exchange.upper(),
        symbol=symbol,
        name=name,
        overview="",
        english_name=_get_text(entry, "companyNameEng"),
        short_name=_get_text(entry, "shortName"),
        symbol_type=symbol_type.upper() if symbol_type is not None else None,
        index_code=index_code.upper() if index_code is not None else None,
        industry=_get_text(entry, "gicsIndustry"),
        sub_industry=_get_text(entry, "gicsSubIndustry"),
        sector=_get_text(entry, "gicsSector"),
        industry_group=_get_text(entry, "gicsIndustryGroup"),
        industry_group_slug=_get_text(entry, "gicsIndustryGroupSlug"),
    )


def _get_text(entry: dict[str, object], field: str) -> str | None:
    value = entry.get(field)
    if value is None or isinstance(value, str):
        return value
    raise ValueError(f"DNSE ticker field {field!r} must be text or null")


async def get_quote(ticker: str) -> models.StockQuote | None:
    """Retrieve a VN stock symbol quote from DNSE/Entrade API.

    Args:
        ticker (str): CODE, EXCHANGE:CODE, or CODE.VN, such as fpt,
            HOSE:FPT, or FPT.VN. Case and surrounding whitespace are ignored.
            CODE may contain single dots between nonempty ASCII alphanumeric
            parts, such as ABC.Z, but must not end with .VN. Exchange prefixes
            contain only ASCII letters and cannot be combined with .VN.

    Returns:
        vfinance.models.StockQuote | None: A quote summarizing the returned
            one-minute bars, with the latest Asia/Ho_Chi_Minh timestamp, prices
            in VND, and total traded-unit volume. The reported listing exchange
            is uppercase. A null closing price remains None, with market_price
            using the last bar's opening price instead. Returns None for an invalid or
            missing symbol, an error response without the required quote fields,
            an unavailable listing profile, or no quote within today and the
            previous 14 days.

    Raises:
        TypeError: ticker is not a string.
        RuntimeError: The HTTP lookup fails, other than HTTP 404 or an error
            response without the required quote fields.
        json.JSONDecodeError: A successful HTTP response is not valid JSON.
        ValueError: ticker is empty or malformed, the volume array is missing,
            quote arrays are inconsistent, a timestamp, price, volume, or
            listing field is invalid, pagination cannot move backward, or
            the HTTP content encoding is unsupported.
        urllib.error.URLError: A connection or redirect failure occurs.
        OSError: A socket timeout, response-reading failure, or invalid gzip
            response occurs.
        http.client.HTTPException: An HTTP response is invalid or incomplete.
        EOFError: A compressed response is truncated.
        zlib.error: A compressed response cannot be decoded.
        asyncio.CancelledError: The task awaiting this lookup is canceled.
    """
    return await _get_quote_from_candles(utils.normalize_ticker(ticker))


async def get_index_quote(index: str) -> models.StockQuote | None:
    """Retrieve a VN market index quote from DNSE/Entrade API.

    Args:
        index (str): VN30, VN100, VNINDEX, HNX, HNX30, or UPCOM. Matching is
            case-insensitive and ignores surrounding whitespace. Other values,
            including non-string input, return None without fetching data.

    Returns:
        vfinance.models.StockQuote | None: A quote summarizing the returned
            one-minute bars, with the normalized index symbol, its HOSE, HNX,
            or UPCOM exchange, and the latest Asia/Ho_Chi_Minh timestamp.
            Price fields use index points, not VND; volume is the sum of the
            reported whole-unit bar volumes. The first open, maximum high,
            minimum low, and last close describe the returned period. A null
            last close remains None, with market_price using the last open.
            Corporate actions and price_adjustment retain their empty/None
            defaults. Returns None for invalid input, HTTP 404, an error
            response without required quote fields, or unavailable history
            within today and the previous 14 calendar days.

    Raises:
        RuntimeError: The HTTP lookup fails, other than HTTP 404 or an error
            response without the required quote fields.
        json.JSONDecodeError: A successful HTTP response is not valid JSON.
        ValueError: A volume array is missing, quote arrays are inconsistent,
            a timestamp, price, or volume is invalid, pagination cannot move
            backward, or the HTTP content encoding is unsupported.
        urllib.error.URLError: A connection or redirect failure occurs.
        OSError: A socket timeout, response-reading failure, or invalid gzip
            response occurs.
        http.client.HTTPException: An HTTP response is invalid or incomplete.
        EOFError: A compressed response is truncated.
        zlib.error: A compressed response cannot be decoded.
        asyncio.CancelledError: The task awaiting this lookup is canceled.
    """
    if not isinstance(index, str):
        return None
    symbol = index.strip().upper()
    exchange = _INDEX_EXCHANGES.get(symbol)
    if exchange is None:
        return None
    return await _get_quote_from_candles(symbol, index_exchange=exchange)


async def _get_quote_from_candles(symbol: str, *, index_exchange: str | None = None) -> models.StockQuote | None:
    instrument_type = "index" if index_exchange is not None else "stock"
    multiplier = 1 if index_exchange is not None else 1000
    now = datetime.now(_MARKET_TIMEZONE)
    start = int(now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
    end = int(now.timestamp())
    earliest_start = start - 14 * _SECONDS_PER_DAY
    fields = ("t", "o", "h", "l", "c", "v")

    while True:
        if start < earliest_start:
            return None
        response = await _utils.fetch_url_async(
            f"{_BASE_URL.rstrip('/')}/chart-api/v2/ohlcs/{instrument_type}"
            f"?symbol={symbol}&resolution=1&from={start}&to={end}"
        )
        if response.status == 404:
            return None
        try:
            payload = json.loads(response.content)
        except json.JSONDecodeError:
            if not response.is_successful():
                raise RuntimeError(f"DNSE quote lookup returned HTTP {response.status}") from None
            raise
        if not isinstance(payload, dict) or any(field not in payload for field in ("t", "o", "h", "l", "c")):
            return None
        if not response.is_successful():
            raise RuntimeError(f"DNSE quote lookup returned HTTP {response.status}")
        if "v" not in payload:
            raise ValueError("DNSE quote response must contain a volume array")

        columns = [payload[field] for field in fields]
        if all(column is None for column in columns):
            return None
        if any(not isinstance(column, list) for column in columns):
            raise ValueError("DNSE quote fields must be arrays")
        if any(len(column) != len(columns[0]) for column in columns):
            raise ValueError("DNSE quote arrays must have matching lengths")
        if columns[0]:
            break

        next_time = _get_quote_number(payload.get("nextTime"), "nextTime")
        if next_time != int(next_time):
            raise ValueError("DNSE quote nextTime must use whole seconds")
        next_time = int(next_time)
        if next_time == 0 or next_time < earliest_start:
            return None
        if next_time >= end:
            raise ValueError("DNSE quote pagination must move backward")
        end = next_time
        start -= _SECONDS_PER_DAY
        # Reversed ranges produce the same null arrays as invalid symbols.
        while start > end:
            start -= _SECONDS_PER_DAY

    timestamp = _get_quote_number(columns[0][-1], "t")
    try:
        quote_time = datetime.fromtimestamp(timestamp, tz=_MARKET_TIMEZONE)
    except (OverflowError, OSError) as error:
        raise ValueError("DNSE quote timestamp is out of range") from error
    open_price = _get_quote_price(columns[1][0], "o", multiplier=multiplier)
    high_price = max(_get_quote_price(value, "h", multiplier=multiplier) for value in columns[2])
    low_price = min(_get_quote_price(value, "l", multiplier=multiplier) for value in columns[3])
    close = _get_quote_price(columns[4][-1], "c", multiplier=multiplier) if columns[4][-1] is not None else None
    market_price = close if close is not None else _get_quote_price(columns[1][-1], "o", multiplier=multiplier)
    volume = 0
    for value in columns[5]:
        bar_volume = _get_quote_number(value, "v")
        if bar_volume != int(bar_volume):
            raise ValueError("DNSE quote volume must use whole traded units")
        volume += int(bar_volume)

    exchange = index_exchange
    if exchange is None:
        info = await get_info(symbol)
        if info is None:
            return None
        exchange = info.exchange
    return models.StockQuote(
        timestamp=quote_time,
        exchange=exchange,
        symbol=symbol,
        market_price=market_price,
        open=open_price,
        high=high_price,
        low=low_price,
        volume=volume,
        close=close,
    )


def _get_quote_number(value: object, field: str) -> int | float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
        raise ValueError(f"DNSE quote field {field!r} must be a non-negative number")
    try:
        finite = math.isfinite(value)
    except OverflowError:
        finite = False
    if not finite:
        raise ValueError(f"DNSE quote field {field!r} must be finite")
    return value


def _get_quote_price(value: object, field: str, *, multiplier: int = 1000) -> float:
    price = float(_get_quote_number(value, field)) * multiplier
    if not math.isfinite(price):
        raise ValueError(f"DNSE quote price {field!r} is out of range")
    return price


async def get_history(ticker: str, num_days: int = 30) -> list[models.StockQuote] | None:
    """Retrieve daily VN stock quotes from DNSE/Entrade API for a recent period.

    Args:
        ticker (str): CODE, EXCHANGE:CODE, or CODE.VN, such as fpt,
            HOSE:FPT, or FPT.VN. Case and surrounding whitespace are ignored.
            CODE may contain single dots between nonempty ASCII alphanumeric
            parts, such as ABC.Z, but must not end with .VN. Exchange prefixes
            contain only ASCII letters and cannot be combined with .VN.
        num_days (int): Number of calendar days to request before today's
            midnight in Asia/Ho_Chi_Minh. Defaults to 30; non-positive integers
            also use 30.

    Returns:
        list[vfinance.models.StockQuote] | None: One quote per returned daily
            bar, in response order, with an Asia/Ho_Chi_Minh timestamp, the
            reported uppercase listing exchange, VND prices, and whole-unit
            volume. Each close supplies market_price; a null close remains
            None and uses that day's opening price for market_price.
            Returns an empty list for empty history. Returns None for HTTP 404,
            an error response without all six quote fields, all-null arrays,
            or an unavailable listing profile.

    Raises:
        TypeError: ticker is not a string or num_days is not an integer.
        RuntimeError: The HTTP lookup fails, other than HTTP 404 or an error
            response without the required quote fields.
        json.JSONDecodeError: A successful HTTP response is not valid JSON.
        ValueError: ticker is empty or malformed, history arrays are inconsistent,
            a timestamp, price, volume, or listing field is invalid, or the
            HTTP content encoding is unsupported.
        urllib.error.URLError: A connection or redirect failure occurs.
        OSError: A socket timeout, response-reading failure, or invalid gzip
            response occurs.
        http.client.HTTPException: An HTTP response is invalid or incomplete.
        EOFError: A compressed response is truncated.
        zlib.error: A compressed response cannot be decoded.
        asyncio.CancelledError: The task awaiting this lookup is canceled.
    """
    return await _get_history_from_candles(ticker, num_days)


async def get_index_history(index: str, num_days: int = 30) -> list[models.StockQuote] | None:
    """Retrieve daily VN market index quotes from DNSE/Entrade API.

    Args:
        index (str): VN30, VN100, VNINDEX, HNX, HNX30, or UPCOM. Matching is
            case-insensitive and ignores surrounding whitespace. Unsupported
            or non-string values return None before validating num_days.
        num_days (int): Number of calendar days to request before today's
            midnight in Asia/Ho_Chi_Minh. Defaults to 30; non-positive integers
            also use 30. Booleans and non-integers are rejected.

    Returns:
        list[vfinance.models.StockQuote] | None: One immutable quote per daily
            bar, in response order, with the normalized index code, its HOSE,
            HNX, or UPCOM exchange, Asia/Ho_Chi_Minh timestamps, index-point
            values, and whole-unit volume. Each close supplies market_price;
            a null close remains None and uses the same day's opening value
            for market_price. Corporate actions and price_adjustment retain
            their empty/None defaults. Empty arrays return []. Unsupported
            indices, HTTP 404, missing required quote fields, and all-null
            arrays return None. No company-profile lookup is performed.

    Raises:
        TypeError: num_days is a boolean or non-integer for a supported index.
        RuntimeError: The HTTP lookup fails, other than HTTP 404 or an error
            response without the required quote fields.
        json.JSONDecodeError: A successful HTTP response is not valid JSON.
        ValueError: History arrays are inconsistent, a timestamp, price, or
            volume is invalid, or the HTTP content encoding is unsupported.
        urllib.error.URLError: A connection or redirect failure occurs.
        OSError: A socket timeout, response-reading failure, or invalid gzip
            response occurs.
        http.client.HTTPException: An HTTP response is invalid or incomplete.
        EOFError: A compressed response is truncated.
        zlib.error: A compressed response cannot be decoded.
        asyncio.CancelledError: The task awaiting this lookup is canceled.
    """
    if not isinstance(index, str):
        return None
    symbol = index.strip().upper()
    exchange = _INDEX_EXCHANGES.get(symbol)
    if exchange is None:
        return None
    return await _get_history_from_candles(symbol, num_days, index_exchange=exchange)


async def _get_history_from_candles(
    symbol: str, num_days: int, *, index_exchange: str | None = None
) -> list[models.StockQuote] | None:
    if isinstance(num_days, bool) or not isinstance(num_days, int):
        raise TypeError("num_days must be an integer")
    if num_days <= 0:
        num_days = 30
    if index_exchange is None:
        symbol = utils.normalize_ticker(symbol)
    instrument_type = "index" if index_exchange is not None else "stock"
    multiplier = 1 if index_exchange is not None else 1000
    today = datetime.now(_MARKET_TIMEZONE).replace(hour=0, minute=0, second=0, microsecond=0)
    end = int(today.timestamp())
    start = end - num_days * _SECONDS_PER_DAY
    response = await _utils.fetch_url_async(
        f"{_BASE_URL.rstrip('/')}/chart-api/v2/ohlcs/{instrument_type}"
        f"?symbol={symbol}&resolution=1D&from={start}&to={end}"
    )
    if response.status == 404:
        return None
    try:
        payload = json.loads(response.content)
    except json.JSONDecodeError:
        if not response.is_successful():
            raise RuntimeError(f"DNSE history lookup returned HTTP {response.status}") from None
        raise
    fields = ("t", "o", "h", "l", "c", "v")
    if not isinstance(payload, dict) or any(field not in payload for field in fields):
        return None
    if not response.is_successful():
        raise RuntimeError(f"DNSE history lookup returned HTTP {response.status}")

    columns = [payload[field] for field in fields]
    if all(column is None for column in columns):
        return None
    if any(not isinstance(column, list) for column in columns):
        raise ValueError("DNSE history fields must be arrays")
    if any(len(column) != len(columns[0]) for column in columns):
        raise ValueError("DNSE history arrays must have matching lengths")
    if not columns[0]:
        return []

    history_data = []
    for timestamp, opening, high, low, closing, volume in zip(*columns, strict=True):
        timestamp = _get_quote_number(timestamp, "t")
        try:
            quote_time = datetime.fromtimestamp(timestamp, tz=_MARKET_TIMEZONE)
        except (OverflowError, OSError) as error:
            raise ValueError("DNSE history timestamp is out of range") from error
        open_price = _get_quote_price(opening, "o", multiplier=multiplier)
        close = _get_quote_price(closing, "c", multiplier=multiplier) if closing is not None else None
        volume = _get_quote_number(volume, "v")
        if volume != int(volume):
            raise ValueError("DNSE history volume must use whole traded units")
        history_data.append(
            {
                "timestamp": quote_time,
                "market_price": close if close is not None else open_price,
                "open": open_price,
                "high": _get_quote_price(high, "h", multiplier=multiplier),
                "low": _get_quote_price(low, "l", multiplier=multiplier),
                "volume": int(volume),
                "close": close,
            }
        )

    exchange = index_exchange
    if exchange is None:
        info = await get_info(symbol)
        if info is None:
            return None
        exchange = info.exchange
    return [models.StockQuote(exchange=exchange, symbol=symbol, **data) for data in history_data]


async def get_corp_actions_history(ticker: str, **kwargs: object) -> list[models.CorpAction]:
    """Retrieve corporate-action history for a VN stock symbol.

    Args:
        ticker (str): CODE, EXCHANGE:CODE, or CODE.VN, such as fpt,
            HOSE:FPT, or FPT.VN. Case and surrounding whitespace are ignored.
            CODE may contain single dots between nonempty ASCII alphanumeric
            parts, but must not end with .VN. An exchange prefix contains only
            ASCII letters and cannot be combined with .VN.
        **kwargs (object): Optional lookup preferences. Other keywords are
            ignored. Supported options:
            filter_action_types (list[str]): Action types to retain: DIVIDEND,
                BONUS_SHARES, STOCK_DIVIDEND, ISSUE_SHARES, AGM, EGM, or OTHER.
                Matching ignores case and surrounding whitespace. Omitted,
                empty, non-list values, or lists containing any non-string
                value include all action types. Unsupported codes match no
                actions.
            delay_seconds_between_batch (int | float): Pause endpoint in
                seconds, default 0.5. Missing, boolean, nonnumeric, non-finite,
                or non-positive values use 0.5. Before another history page,
                pause for a uniformly random duration between 0.25 seconds
                and this value. Positive values below 0.25 are used unchanged.

    Returns:
        list[vfinance.models.CorpAction]: Matching immutable actions ordered
            oldest to newest by ex_rights_date, with an uppercase bare symbol
            and authoritative listing exchange. All action types are included
            unless filtered. Cash dividends and issuance prices are VND per
            share; ratios are new or offered shares per existing share.
            Missing scheduled action dates are None, and unavailable URLs are
            empty strings.
            Distinct event IDs are retained even when dates coincide.
            Returns an empty list for empty history or no matching actions.
            Scheduled action dates do not establish that an action has
            completed; available history is not guaranteed complete.

    Raises:
        TypeError: ticker is not a string.
        RuntimeError: An HTTP request fails, pagination makes no progress, or
            the listing profile needed to resolve an exchange is unavailable.
        json.JSONDecodeError: A successful HTTP response is not valid JSON.
        ValueError: ticker is malformed, a response, required field, date,
            dividend amount, issuance price, or share ratio is invalid, or
            the HTTP content encoding is unsupported.
        pydantic.ValidationError: A returned model's fields are invalid.
        urllib.error.URLError: A connection or redirect failure occurs.
        OSError: A socket timeout, response-reading failure, or invalid gzip
            response occurs.
        http.client.HTTPException: An HTTP response is invalid or incomplete.
        EOFError: A compressed response is truncated.
        zlib.error: A compressed response cannot be decoded.
        asyncio.CancelledError: The task awaiting the lookup is canceled.
    """
    symbol = utils.normalize_ticker(ticker)
    delay = _get_batch_delay(kwargs.get("delay_seconds_between_batch"))
    requested_types = kwargs.get("filter_action_types")
    action_types = (
        {value.strip().upper() for value in requested_types}
        if isinstance(requested_types, list)
        and requested_types
        and all(isinstance(value, str) for value in requested_types)
        else None
    )
    entries: list[dict[str, object]] = []
    for entry_symbol, entry in await _fetch_corp_actions(f"{_CORP_ACTIONS_URL}/history", delay, symbol):
        if entry_symbol != symbol:
            continue
        action_type = _get_corp_action_type(entry)
        if action_types is None or action_type in action_types:
            entries.append(entry)
    if not entries:
        return []

    profile = await get_info(symbol)
    if profile is None:
        raise RuntimeError(f"DNSE corporate-action listing profile unavailable for {symbol}")
    return sorted(
        (_parse_corp_action(entry, profile) for entry in entries),
        key=lambda action: action.ex_rights_date,
    )


async def get_index_members(index_code: str) -> list[str]:
    """Retrieve member symbols for a supported VN index or exchange from DNSE/Entrade API.

    Args:
        index_code (str): VN30, VN100, HNX30, HOSE, HNX, UPCOM, or VNIndex.
            Case and surrounding whitespace are ignored.

    Returns:
        list[str]: Member symbols in response order. Returns an empty list for
            unsupported codes, non-string input, empty membership, HTTP errors,
            request or decoding failures, or an invalid symbols list.

    Raises:
        asyncio.CancelledError: The task awaiting this lookup is canceled.
    """
    if not isinstance(index_code, str):
        return []
    index_code = index_code.strip().upper()
    if index_code not in {"VN30", "VN100", "HNX30", "HOSE", "HNX", "UPCOM", "VNINDEX"}:
        return []

    try:
        response = await _utils.fetch_url_async(f"{_BASE_URL.rstrip('/')}/chart-api/symbols?type={index_code}")
        if not response.is_successful():
            return []
        payload = json.loads(response.content)
    except Exception:
        return []

    if not isinstance(payload, dict):
        return []
    symbols = payload.get("symbols")
    if not isinstance(symbols, list) or any(not isinstance(symbol, str) or not symbol.strip() for symbol in symbols):
        return []
    return symbols


async def get_sector_members(sector_slug: str) -> list[str]:
    """Retrieve member symbols for a supported VN GICS sector from DNSE/Entrade API.

    Args:
        sector_slug (str): A supported GICS sector slug, such as "ngan-hang" or
            "phan-mem-va-dich-vu". Case and surrounding whitespace are ignored.

    Returns:
        list[str]: Member symbols in response order. Returns an empty list for
            unsupported slugs, non-string input, empty membership, HTTP errors,
            request or decoding failures, or an invalid symbols list.

    Raises:
        asyncio.CancelledError: The task awaiting this lookup is canceled.
    """
    if not isinstance(sector_slug, str):
        return []
    sector_slug = sector_slug.strip().lower()
    if sector_slug not in DNSE_GICS_SECTORS.values():
        return []

    try:
        response = await _utils.fetch_url_async(f"{_BASE_URL.rstrip('/')}/market-api/gics/sectors/{sector_slug}")
        if not response.is_successful():
            return []
        payload = json.loads(response.content)
    except Exception:
        return []

    if not isinstance(payload, dict):
        return []
    symbols = payload.get("symbols")
    if not isinstance(symbols, list) or any(not isinstance(symbol, str) or not symbol.strip() for symbol in symbols):
        return []
    return symbols


async def get_upcoming_corp_actions(**kwargs: object) -> list[models.CorpAction]:
    """Retrieve current and upcoming VN corporate actions from DNSE/Entrade API.

    Args:
        **kwargs (object): Optional lookup preferences. Other keywords are
            ignored. Supported option:
            delay_seconds_between_batch (int | float): Pause endpoint in
                seconds, default 0.5. Missing, boolean, nonnumeric, non-finite,
                or non-positive values use 0.5. Before another action page,
                pause for a uniformly random duration between 0.25 seconds
                and this value. Between listing-profile batches, the range is
                half this value to the full value.

    Returns:
        list[vfinance.models.CorpAction]: Actions in first-seen response order,
            deduplicated by event ID, with normalized symbols and listing
            exchanges. Cash dividends and issuance prices are VND per share;
            ratios are new or offered shares per existing share.
            Missing action dates are None.
            An empty feed returns an empty list.

    Raises:
        RuntimeError: An HTTP request fails, pagination makes no progress, or
            a listing profile needed to resolve an exchange is unavailable.
        json.JSONDecodeError: A response is not valid JSON.
        ValueError: A response, required field, date, dividend amount, issuance
            price, or share ratio is invalid, or the HTTP content encoding is
            unsupported.
        pydantic.ValidationError: A returned model's fields are invalid.
        urllib.error.URLError: A connection or redirect failure occurs.
        OSError: A socket timeout, response-reading failure, or invalid gzip
            response occurs.
        http.client.HTTPException: An HTTP response is invalid or incomplete.
        EOFError: A compressed response is truncated.
        zlib.error: A compressed response cannot be decoded.
        asyncio.CancelledError: The task awaiting the lookup is canceled.
    """
    delay = _get_batch_delay(kwargs.get("delay_seconds_between_batch"))
    entries = await _fetch_corp_actions(_CORP_ACTIONS_URL, delay)
    if not entries:
        return []
    symbols = list(dict.fromkeys(symbol for symbol, _ in entries))
    profiles = await get_info_multi(symbols, delay_seconds_between_batch=delay)
    missing = [symbol for symbol in symbols if symbol not in profiles]
    if missing:
        raise RuntimeError(f"DNSE corporate-action listing profiles unavailable for {', '.join(missing)}")
    return [_parse_corp_action(entry, profiles[symbol]) for symbol, entry in entries]


async def _fetch_corp_actions(
    url: str, delay: int | float, symbol: str | None = None
) -> list[tuple[str, dict[str, object]]]:
    entries: list[tuple[str, dict[str, object]]] = []
    seen_ids: set[int] = set()
    page = 1
    symbol_query = f"symbol={symbol}&" if symbol is not None else ""
    while True:
        response = await _utils.fetch_url_async(f"{url}?{symbol_query}page={page}&page_size=100")
        if not response.is_successful():
            raise RuntimeError(f"DNSE corporate-action lookup returned HTTP {response.status}")
        payload = json.loads(response.content)
        if not isinstance(payload, dict) or not isinstance(payload.get("corporateActions"), list):
            raise ValueError("DNSE corporate-action response must contain a corporateActions list")
        if not payload["corporateActions"]:
            break
        previous_count = len(seen_ids)
        for entry in payload["corporateActions"]:
            if not isinstance(entry, dict):
                raise ValueError("DNSE corporate-action entries must be objects")
            event_id = entry.get("eventId")
            if isinstance(event_id, bool) or not isinstance(event_id, int):
                raise ValueError("DNSE corporate-action eventId must be an integer")
            if event_id in seen_ids:
                continue
            entry_symbol = entry.get("symbol")
            if not isinstance(entry_symbol, str):
                raise ValueError("DNSE corporate-action symbol must be text")
            entries.append((utils.normalize_ticker(entry_symbol), entry))
            seen_ids.add(event_id)
        if len(seen_ids) == previous_count:
            raise RuntimeError("DNSE corporate-action pagination returned no new event IDs")
        page += 1
        await asyncio.sleep(random.uniform(0.25, delay))
    return entries


def _get_corp_action_type(entry: dict[str, object]) -> utils.CorpActionType:
    name = entry.get("name")
    if not isinstance(name, str) or not name.strip():
        raise ValueError("DNSE corporate-action name must be nonempty text")
    return _CORP_ACTION_TYPES.get(name.strip().casefold(), utils.OTHER)


def _parse_corp_action(entry: dict[str, object], profile: models.SymbolInfo) -> models.CorpAction:
    action_type = _get_corp_action_type(entry)
    text: dict[str, str] = {}
    for field in ("title", "url", "exRightsDate", "recordDate"):
        value = entry.get(field)
        if not isinstance(value, str):
            raise ValueError(f"DNSE corporate-action {field} must be text")
        if field != "url" and not value.strip():
            raise ValueError(f"DNSE corporate-action {field} must not be empty")
        text[field] = value
    raw_action_date = entry.get("actionDate")
    if raw_action_date is not None and not isinstance(raw_action_date, str):
        raise ValueError("DNSE corporate-action actionDate must be text or null")
    action_date = datetime.fromisoformat(raw_action_date) if raw_action_date else None
    descriptions: list[str] = []
    for field in ("titleEvent", "note"):
        value = entry.get(field)
        if value is not None and not isinstance(value, str):
            raise ValueError(f"DNSE corporate-action {field} must be text or null")
        if value:
            descriptions.append(value)
    descriptions.append(text["title"])
    amount = None
    ratio = None
    if action_type == utils.DIVIDEND:
        match = _find_corp_action_detail(
            rf"(?<![\d.,+-])({_CORP_ACTION_NUMBER})\s*đồng\s*/\s*CP\b",
            descriptions,
        )
        if match is None:
            raise ValueError(f"DNSE corporate-action details for {profile.symbol} are missing a dividend amount")
        amount = _parse_corp_action_number(match[1])
    elif action_type in {utils.BONUS_SHARES, utils.STOCK_DIVIDEND, utils.ISSUE_SHARES}:
        match = _find_corp_action_detail(
            rf"t[ỷỉ]\s*lệ\s*({_CORP_ACTION_NUMBER})"
            rf"(?:\s*:\s*({_CORP_ACTION_NUMBER})(?!\d|[.,]\d)|\s*%)",
            descriptions,
        )
        if match is None:
            if _find_corp_action_detail(r"t[ỷỉ]\s*lệ\b", descriptions) is not None:
                raise ValueError(f"DNSE corporate-action details for {profile.symbol} are missing a share ratio")
            ratio = 0.01
        else:
            first = _parse_corp_action_number(match[1])
            if match[2] is None:
                ratio = first / 100
            else:
                if first == 0:
                    raise ValueError("DNSE corporate-action share ratio denominator must be positive")
                ratio = _parse_corp_action_number(match[2]) / first
    if action_type == utils.ISSUE_SHARES:
        match = _find_corp_action_detail(
            rf"giá\s*({_CORP_ACTION_NUMBER})\s*đồng\s*/\s*CP\b",
            descriptions,
        )
        if match is None:
            raise ValueError(f"DNSE corporate-action details for {profile.symbol} are missing an issuance price")
        amount = _parse_corp_action_number(match[1])
    return models.CorpAction(
        exchange=profile.exchange,
        symbol=profile.symbol,
        action_type=action_type,
        ex_rights_date=datetime.fromisoformat(text["exRightsDate"]),
        record_date=datetime.fromisoformat(text["recordDate"]),
        action_date=action_date,
        url=text["url"],
        title=text["title"],
        amount=amount,
        ratio=ratio,
    )


def _find_corp_action_detail(pattern: str, descriptions: list[str]) -> re.Match[str] | None:
    for description in descriptions:
        match = re.search(pattern, description, re.IGNORECASE)
        if match is not None:
            return match
    return None


def _parse_corp_action_number(value: str) -> float:
    number = float(value.replace(",", "."))
    if not math.isfinite(number):
        raise ValueError("DNSE corporate-action amounts and ratios must be finite")
    return number


async def get_all_sector_snapshots(**kwargs: object) -> dict[str, models.SectorVolatility]:
    """Retrieve one normalized snapshot of all reported VN stock-market sectors from DNSE/Entrade API.

    Args:
        **kwargs (object): Reserved lookup preferences. All keywords are ignored.

    Returns:
        dict[str, vfinance.models.SectorVolatility]: Immutable snapshots keyed
            by the reported sector slug, with Asia/Ho_Chi_Minh timestamps.
            Price returns remain percentage points, volume is multiplied by
            10 into shares, market capitalization is unchanged in VND, and
            gross traded value is multiplied by 1,000,000,000 into VND.
            Returns an empty dict for a valid empty sector list.

    Raises:
        ConnectionError: The MQTT connection fails or closes before a snapshot.
        RuntimeError: The broker rejects the connection or subscription.
        TimeoutError: No snapshot arrives within the 20-second receive deadline.
        OSError: A socket connection, TLS negotiation, or data transfer fails.
        paho.mqtt.client.WebsocketConnectionError: The WebSocket upgrade fails.
        google.protobuf.message.DecodeError: The message is not valid Protobuf.
        ValueError: A message type, payload, sector name/slug, timestamp, or
            return-period mapping is invalid, or sector slugs are duplicated.
        pydantic.ValidationError: A snapshot field is invalid or non-finite.
        asyncio.CancelledError: The awaiting task is canceled. The worker
            closes its owned connection after any in-flight blocking operation
            finishes.
    """
    snapshot = await _dnse_mqtt.fetch_sector_snapshot()
    result: dict[str, models.SectorVolatility] = {}
    for sector in snapshot.data:
        slug = sector.slug
        if not slug.strip() or not sector.name.strip():
            raise ValueError("DNSE sector snapshot is missing its name or slug")
        if slug in result:
            raise ValueError(f"DNSE sector snapshot contains duplicate slug {slug!r}")
        if sector.time is None:
            raise ValueError(f"DNSE sector {slug!r} is missing its timestamp")
        keys = sector.priceVolatilityKey
        values = sector.priceVolatilityValue
        if len(keys) != len(values) or len(set(keys)) != len(keys):
            raise ValueError(f"DNSE sector {slug!r} has an invalid return-period mapping")
        returns = dict(zip(keys, values, strict=True))
        missing = _SECTOR_RETURN_FIELDS.keys() - returns.keys()
        if missing:
            raise ValueError(f"DNSE sector {slug!r} is missing return periods: {', '.join(sorted(missing))}")
        result[slug] = models.SectorVolatility(
            timestamp=sector.time.astimezone(_MARKET_TIMEZONE),
            sector=sector.name,
            slug=slug,
            total_stocks=sector.totalStocks,
            market_cap=sector.marketCap,
            volume=sector.volume * 10,
            gross_trade_value=sector.grossTradeValue * 1_000_000_000,
            **{field: returns[period] for period, field in _SECTOR_RETURN_FIELDS.items()},
        )
    return result
