"""Private module to fetch VN stock market data from DNSE/Entrade API"""

import asyncio
import json
import logging
import math
import random
from datetime import datetime, timedelta, timezone
from time import perf_counter

from . import _utils, models, utils

__all__ = [
    "get_info",
    "get_info_multi",
    "get_quote",
    "get_history",
    "get_index_members",
    "get_sector_members",
]

# Map industry-group names to their DNSE sector slugs.
DNSE_GICS_SECTORS: dict[str, str] = {}
_logger = logging.getLogger(__name__)
_BASE_URL = "https://api.dnse.com.vn/"
_MARKET_TIMEZONE = timezone(timedelta(hours=7), "Asia/Ho_Chi_Minh")
_SECONDS_PER_DAY = 24 * 60 * 60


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

    response = await _utils.fetch_url_async(
        f"{_BASE_URL.rstrip('/')}/market-api/tickers?symbol={symbol}"
    )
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


async def get_info_multi(
    tickers: list[str], **kwargs: object
) -> dict[str, models.SymbolInfo]:
    """Retrieve multiple VN stock symbol profiles from DNSE/Entrade API.

    Args:
        tickers (list[str]): Tickers in the CODE, EXCHANGE:CODE, or CODE.VN
            formats accepted by get_info, such as BID, HOSE:BID, or BID.VN.
            Case and surrounding whitespace are ignored. Invalid entries,
            including non-strings, are skipped; duplicate normalized symbols
            are requested only once.
        **kwargs (object): Optional lookup preferences. Other keywords are
            ignored. Supported options:
            return_full_ticker (object): Supplying this keyword uses uppercase
                EXCHANGE:CODE keys, regardless of its value. The exchange is
                the reported listing venue, not the input prefix. Without this
                keyword, keys are uppercase bare codes.
            delay_seconds_between_batch (int | float): Pause endpoint in
                seconds, default 0.5. Missing, boolean, nonnumeric, non-finite,
                or non-positive values use 0.5. Before another batch, pause for
                a uniformly random duration between 0.25 seconds and this value.
                Positive values below 0.25 are used unchanged.

    Returns:
        dict[str, vfinance.models.SymbolInfo]: Matching immutable profiles,
            omitting missing symbols. Empty or entirely invalid input returns
            an empty dict without a request. Requests use batches of at most
            20 symbols. An HTTP error stops the lookup and returns profiles
            collected from earlier batches, or an empty dict if none succeeded.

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
    delay = kwargs.get("delay_seconds_between_batch", 0.5)
    if (
        isinstance(delay, bool)
        or not isinstance(delay, (int, float))
        or not 0 < delay < math.inf
    ):
        delay = 0.5
    symbols = []
    for ticker in tickers:
        try:
            symbols.append(utils.normalize_ticker(ticker))
        except (TypeError, ValueError):
            continue
    symbols = list(dict.fromkeys(symbols))

    profiles = {}
    for start in range(0, len(symbols), 20):
        batch = symbols[start : start + 20]
        started = perf_counter()
        successful = False
        fetched = 0
        try:
            response = await _utils.fetch_url_async(
                f"{_BASE_URL.rstrip('/')}/market-api/tickers?symbol={','.join(batch)}"
            )
            if not response.is_successful():
                return profiles

            payload = json.loads(response.content)
            if not isinstance(payload, dict) or not isinstance(
                payload.get("data"), list
            ):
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
                info = _parse_symbol_info(entry, symbol)
                key = (
                    f"{info.exchange}:{info.symbol}"
                    if "return_full_ticker" in kwargs
                    else info.symbol
                )
                profiles[key] = info
                fetched += 1
            successful = True
        finally:
            elapsed = perf_counter() - started
            if successful:
                _logger.info(
                    "DNSE ticker batch %d: time_taken=%.3fs, "
                    "status=successful, fetched=%d, total_fetched=%d/%d",
                    start // 20 + 1,
                    elapsed,
                    fetched,
                    len(profiles),
                    len(symbols),
                )
            else:
                _logger.info(
                    "DNSE ticker batch %d: time_taken=%.3fs, status=error",
                    start // 20 + 1,
                    elapsed,
                )
        if start + 20 < len(symbols):
            await asyncio.sleep(random.uniform(0.25, delay))
    return profiles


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
    symbol = utils.normalize_ticker(ticker)
    now = datetime.now(_MARKET_TIMEZONE)
    start = int(now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
    end = int(now.timestamp())
    earliest_start = start - 14 * _SECONDS_PER_DAY
    fields = ("t", "o", "h", "l", "c", "v")

    while True:
        if start < earliest_start:
            return None
        response = await _utils.fetch_url_async(
            f"{_BASE_URL.rstrip('/')}/chart-api/v2/ohlcs/stock"
            f"?symbol={symbol}&resolution=1&from={start}&to={end}"
        )
        if response.status == 404:
            return None
        try:
            payload = json.loads(response.content)
        except json.JSONDecodeError:
            if not response.is_successful():
                raise RuntimeError(
                    f"DNSE quote lookup returned HTTP {response.status}"
                ) from None
            raise
        if not isinstance(payload, dict) or any(
            field not in payload for field in ("t", "o", "h", "l", "c")
        ):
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
    open_price = _get_quote_price(columns[1][0], "o")
    high_price = max(_get_quote_price(value, "h") for value in columns[2])
    low_price = min(_get_quote_price(value, "l") for value in columns[3])
    close = (
        _get_quote_price(columns[4][-1], "c") if columns[4][-1] is not None else None
    )
    market_price = close if close is not None else _get_quote_price(columns[1][-1], "o")
    volume = 0
    for value in columns[5]:
        bar_volume = _get_quote_number(value, "v")
        if bar_volume != int(bar_volume):
            raise ValueError("DNSE quote volume must use whole traded units")
        volume += int(bar_volume)

    info = await get_info(symbol)
    if info is None:
        return None
    return models.StockQuote(
        timestamp=quote_time,
        exchange=info.exchange,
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


def _get_quote_price(value: object, field: str) -> float:
    price = float(_get_quote_number(value, field)) * 1000
    if not math.isfinite(price):
        raise ValueError(f"DNSE quote price {field!r} is out of range")
    return price


async def get_history(
    ticker: str, num_days: int = 30
) -> list[models.StockQuote] | None:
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
    if isinstance(num_days, bool) or not isinstance(num_days, int):
        raise TypeError("num_days must be an integer")
    if num_days <= 0:
        num_days = 30
    symbol = utils.normalize_ticker(ticker)
    today = datetime.now(_MARKET_TIMEZONE).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    end = int(today.timestamp())
    start = end - num_days * _SECONDS_PER_DAY
    response = await _utils.fetch_url_async(
        f"{_BASE_URL.rstrip('/')}/chart-api/v2/ohlcs/stock"
        f"?symbol={symbol}&resolution=1D&from={start}&to={end}"
    )
    if response.status == 404:
        return None
    try:
        payload = json.loads(response.content)
    except json.JSONDecodeError:
        if not response.is_successful():
            raise RuntimeError(
                f"DNSE history lookup returned HTTP {response.status}"
            ) from None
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
        open_price = _get_quote_price(opening, "o")
        close = _get_quote_price(closing, "c") if closing is not None else None
        volume = _get_quote_number(volume, "v")
        if volume != int(volume):
            raise ValueError("DNSE history volume must use whole traded units")
        history_data.append(
            {
                "timestamp": quote_time,
                "market_price": close if close is not None else open_price,
                "open": open_price,
                "high": _get_quote_price(high, "h"),
                "low": _get_quote_price(low, "l"),
                "volume": int(volume),
                "close": close,
            }
        )

    info = await get_info(symbol)
    if info is None:
        return None
    return [
        models.StockQuote(exchange=info.exchange, symbol=symbol, **data)
        for data in history_data
    ]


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
        response = await _utils.fetch_url_async(
            f"{_BASE_URL.rstrip('/')}/chart-api/symbols?type={index_code}"
        )
        if not response.is_successful():
            return []
        payload = json.loads(response.content)
    except Exception:
        return []

    if not isinstance(payload, dict):
        return []
    symbols = payload.get("symbols")
    if not isinstance(symbols, list) or any(
        not isinstance(symbol, str) or not symbol.strip() for symbol in symbols
    ):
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
        response = await _utils.fetch_url_async(
            f"{_BASE_URL.rstrip('/')}/market-api/gics/sectors/{sector_slug}"
        )
        if not response.is_successful():
            return []
        payload = json.loads(response.content)
    except Exception:
        return []

    if not isinstance(payload, dict):
        return []
    symbols = payload.get("symbols")
    if not isinstance(symbols, list) or any(
        not isinstance(symbol, str) or not symbol.strip() for symbol in symbols
    ):
        return []
    return symbols
