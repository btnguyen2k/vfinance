"""Vietnamese market index quotes, history, and index, exchange, and sector membership."""

import logging
import string
import unicodedata
from datetime import datetime, timedelta, timezone

from . import _cache, _dnse, models, utils

__all__ = ["get_index_members", "get_index_quote", "get_index_history", "get_sector_members", "get_sector_list"]

_logger = logging.getLogger(__name__)
_MEMBERS_CACHE_DOMAIN = "INDEX-MEMBERS"
_MEMBERS_CACHE_TTL = 24 * 60 * 60
_INDEX_CACHE_TTL = 7 * 24 * 60 * 60
_QUOTE_CACHE_DOMAIN = "INDEX-QUOTE"
_QUOTE_CACHE_TTL = 5 * 60
_HISTORY_CACHE_DOMAIN = "INDEX-HISTORY"
_HISTORY_CACHE_TTL = 7 * 24 * 60 * 60
_SECTOR_CACHE_DOMAIN = "SECTOR-MEMBERS"
_SECTOR_CACHE_TTL = 7 * 24 * 60 * 60
_MARKET_TIMEZONE = timezone(timedelta(hours=7), "Asia/Ho_Chi_Minh")
_INDEX_EXCHANGES = {
    "VN30": "HOSE",
    "VN100": "HOSE",
    "VNINDEX": "HOSE",
    "HOSE": "HOSE",
    "HNX30": "HNX",
    "HNX": "HNX",
    "UPCOM": "UPCOM",
}


async def get_index_members(index_code: str, **kwargs: object) -> list[str]:
    """Retrieve ticker symbols for members of a VN index or exchange list.

    Args:
        index_code (str): One of VN30, VN100, HNX30, VNIndex, HOSE, HNX, or UPCOM.
            Matching is case-insensitive and ignores surrounding whitespace.
        **kwargs (object): Optional lookup preferences. Supported options:
            include_exchange_prefix (object): Supplying this keyword returns
                EXCHANGE:CODE symbols, regardless of its value.
            raise_on_error (object): Supplying this keyword requests re-raising
                input or lookup exceptions instead of an empty list, regardless
                of its value. Other keywords are ignored.

    Returns:
        list[str]: A new list of uppercase ticker symbols in their reported order.
            Symbols use CODE by default, such as ["BID", "CTG"], or EXCHANGE:CODE
            when include_exchange_prefix is supplied, such as ["HOSE:BID", "HOSE:CTG"].
            Unsupported codes and unavailable membership return [].
            Non-string input, malformed member tickers, and other failures
            also return [] unless raise_on_error is supplied.

    Raises:
        TypeError: index_code is not a string and raise_on_error is supplied.
        ValueError: A member ticker is malformed and raise_on_error is supplied.
        Exception: Another failure occurs and raise_on_error is supplied.
            The original exception is raised.
        asyncio.CancelledError: The task awaiting this lookup is canceled.

    Notes:
        Exchange-wide lists may include other listed instruments, not only stocks.
    """
    try:
        if not isinstance(index_code, str):
            raise TypeError("index_code must be a string")
        key = index_code.strip().upper()
        cached_members: list[str] | None = _cache.get(_MEMBERS_CACHE_DOMAIN, key)
        if cached_members is not None:
            members = cached_members
        else:
            members = await _dnse.get_index_members(index_code)
            members = [utils.normalize_ticker(symbol) for symbol in members]
            if members:
                ttl = _INDEX_CACHE_TTL if key in {"VN30", "VN100", "HNX30"} else _MEMBERS_CACHE_TTL
                _cache.set(_MEMBERS_CACHE_DOMAIN, key, members, ttl=ttl)

        if "include_exchange_prefix" in kwargs and members:
            exchange = _INDEX_EXCHANGES[key]
            return [f"{exchange}:{symbol}" for symbol in members]
        return list(members)
    except Exception as error:
        _logger.exception(
            "Failed to retrieve index members for index code %r: %s: %s",
            index_code,
            type(error).__name__,
            error,
        )
        if "raise_on_error" in kwargs:
            raise
        return []


async def get_index_quote(index: str, **kwargs: object) -> models.StockQuote | None:
    """Retrieve a VN market index quote for the latest available trading period.

    Args:
        index (str): VN30, VN100, VNINDEX, HNX, HNX30, or UPCOM. Matching is
            case-insensitive and ignores surrounding whitespace.
        **kwargs (object): Optional lookup preferences. Supported option:
            raise_on_error (object): Supplying this keyword re-raises input
                or lookup exceptions instead of returning None, regardless
                of its value. Other keywords are ignored.

    Returns:
        vfinance.models.StockQuote | None: An immutable quote containing the
            normalized index code, its HOSE, HNX, or UPCOM exchange, a timestamp
            in Asia/Ho_Chi_Minh, market and OHLC values in index points, and
            reported index volume. A missing close remains None; market_price
            then uses the latest available opening value, which need not equal
            the period's open. Corporate actions are empty and price_adjustment
            is None. Unsupported codes and unavailable quotes return None,
            including when raise_on_error is supplied. Non-string input and
            lookup failures are logged and also return None unless that
            keyword is supplied.

    Raises:
        TypeError: index is not a string and raise_on_error is supplied.
        ValueError: Quote values are invalid and raise_on_error is supplied.
        RuntimeError: The quote lookup fails and raise_on_error is supplied.
        json.JSONDecodeError: A quote response is invalid JSON and
            raise_on_error is supplied.
        urllib.error.URLError: A data connection or redirect fails and
            raise_on_error is supplied.
        OSError: A data request times out or its response cannot be read and
            raise_on_error is supplied.
        http.client.HTTPException: A data response is invalid or incomplete
            and raise_on_error is supplied.
        EOFError: A compressed data response is truncated and raise_on_error
            is supplied.
        zlib.error: A data response cannot be decompressed and raise_on_error
            is supplied.
        Exception: Another lookup failure occurs and raise_on_error is
            supplied. The original exception is raised.
        asyncio.CancelledError: The task awaiting this lookup is canceled,
            regardless of raise_on_error.
    """
    try:
        if not isinstance(index, str):
            raise TypeError("index must be a string")
        key = index.strip().upper()
        quote: models.StockQuote | None = _cache.get(_QUOTE_CACHE_DOMAIN, key)
        if quote is not None:
            return quote

        quote = await _dnse.get_index_quote(index)
        if quote is not None:
            _cache.set(_QUOTE_CACHE_DOMAIN, key, quote, ttl=_QUOTE_CACHE_TTL)
        return quote
    except Exception as error:
        _logger.exception(
            "Failed to retrieve index quote for index %r: %s: %s",
            index,
            type(error).__name__,
            error,
        )
        if "raise_on_error" in kwargs:
            raise
        return None


async def get_index_history(index: str, num_days: int = 30, **kwargs: object) -> list[models.StockQuote] | None:
    """Retrieve daily VN market index quotes for a recent calendar period.

    Args:
        index (str): VN30, VN100, VNINDEX, HNX, HNX30, or UPCOM. Matching is
            case-insensitive and ignores surrounding whitespace.
        num_days (int): Number of calendar days before today's midnight in
            Asia/Ho_Chi_Minh. Defaults to 30; non-positive integers also use
            30. Booleans and non-integers are rejected. Larger windows are
            limited to the last five calendar years.
        **kwargs (object): Optional lookup preferences. Supported option:
            raise_on_error (object): Supplying this keyword re-raises input
                or lookup exceptions instead of returning None, regardless
                of its value. Other keywords are ignored.

    Returns:
        list[vfinance.models.StockQuote] | None: A new list of immutable daily
            quotes ordered oldest to newest, with an inclusive period start
            and an exclusive end at today's Asia/Ho_Chi_Minh midnight.
            Each quote contains the normalized index code, its exchange,
            a market-timezone timestamp, market and OHLC values in index
            points, and reported whole-unit volume. A missing close remains
            None and uses the same day's opening value for market_price.
            Corporate actions are empty and price_adjustment is None.
            Returns [] when no quotes are available in the requested period,
            or None for unsupported indices and unavailable history. Invalid
            input and lookup failures are logged and also return None unless
            raise_on_error is supplied. Recently completed trading sessions
            may not appear immediately.

    Raises:
        TypeError: index is not a string, or num_days is a boolean or
            non-integer, and raise_on_error is supplied.
        ValueError: History values or the HTTP content encoding are invalid
            and raise_on_error is supplied.
        RuntimeError: The history lookup fails and raise_on_error is supplied.
        json.JSONDecodeError: A history response is invalid JSON and
            raise_on_error is supplied.
        urllib.error.URLError: A data connection or redirect fails and
            raise_on_error is supplied.
        OSError: A data request times out or its response cannot be read and
            raise_on_error is supplied.
        http.client.HTTPException: A data response is invalid or incomplete
            and raise_on_error is supplied.
        EOFError: A compressed data response is truncated and raise_on_error
            is supplied.
        zlib.error: A data response cannot be decompressed and raise_on_error
            is supplied.
        Exception: Another lookup failure occurs and raise_on_error is
            supplied. The original exception is raised.
        asyncio.CancelledError: The task awaiting this lookup is canceled,
            regardless of raise_on_error.
    """
    try:
        if isinstance(num_days, bool) or not isinstance(num_days, int):
            raise TypeError("num_days must be an integer")
        if not isinstance(index, str):
            raise TypeError("index must be a string")
        days = num_days if num_days > 0 else 30
        key = index.strip().upper()
        today = datetime.now(_MARKET_TIMEZONE).replace(hour=0, minute=0, second=0, microsecond=0)
        start, end, history_days = utils._get_history_window(today, days)

        history: list[models.StockQuote] | None = _cache.get(_HISTORY_CACHE_DOMAIN, key)
        if history is None:
            history = await _dnse.get_index_history(index, history_days)
            if history is None:
                return None
            history = sorted(history, key=lambda quote: quote.timestamp)
            _cache.set(_HISTORY_CACHE_DOMAIN, key, history, ttl=_HISTORY_CACHE_TTL)
        return [quote for quote in history if start <= quote.timestamp.timestamp() < end]
    except Exception as error:
        _logger.exception(
            "Failed to retrieve index history for index %r (num_days=%r): %s: %s",
            index,
            num_days,
            type(error).__name__,
            error,
        )
        if "raise_on_error" in kwargs:
            raise
        return None


async def get_sector_members(sector: str, **kwargs: object) -> list[str]:
    """Retrieve bare ticker codes for members of a VN market sector.

    Args:
        sector (str): Industry-group name, such as "Ngân Hàng", or supported
            slug, such as "ngan-hang". Names and slugs ignore case.
        **kwargs (object): Optional lookup preferences. Supported option:
            raise_on_error (object): Supplying this keyword requests re-raising
                input or lookup exceptions instead of an empty list, regardless
                of its value. Other keywords are ignored.

    Returns:
        list[str]: A new list of uppercase bare ticker codes, such as
            ["BID", "CTG"], in their reported order.
            Unsupported sectors and unavailable membership return [].
            Non-string input, malformed member tickers, and other failures
            also return [] unless raise_on_error is supplied.

    Raises:
        TypeError: sector is not a string and raise_on_error is supplied.
        ValueError: A member ticker is malformed and raise_on_error is supplied.
        Exception: Another failure occurs and raise_on_error is supplied.
            The original exception is raised.
        asyncio.CancelledError: The task awaiting this lookup is canceled.
    """
    try:
        if not isinstance(sector, str):
            raise TypeError("sector must be a string")
        words = "".join(
            " " if char in string.punctuation or unicodedata.category(char).startswith("P") else char for char in sector
        ).split()
        slug = _dnse.DNSE_GICS_SECTORS.get(" ".join(words).upper())
        if slug is None:
            slug = "-".join(words).lower()
            if slug not in _dnse.DNSE_GICS_SECTORS.values():
                return []

        cached_members: list[str] | None = _cache.get(_SECTOR_CACHE_DOMAIN, slug)
        if cached_members is not None:
            return list(cached_members)

        members = await _dnse.get_sector_members(slug)
        members = [utils.normalize_ticker(symbol) for symbol in members]
        if members:
            _cache.set(_SECTOR_CACHE_DOMAIN, slug, members, ttl=_SECTOR_CACHE_TTL)
        return list(members)
    except Exception as error:
        _logger.exception(
            "Failed to retrieve sector members for sector %r: %s: %s",
            sector,
            type(error).__name__,
            error,
        )
        if "raise_on_error" in kwargs:
            raise
        return []


async def get_sector_list() -> dict[str, str]:
    """List supported VN stock-market sectors by slug.

    Returns:
        dict[str, str]: A new mapping from supported sector slugs, such as
            "ngan-hang", to their Vietnamese industry-group names. Both slugs
            and names can be passed to get_sector_members. Returns {} when
            no sector definitions are available.

    Raises:
        asyncio.CancelledError: The task awaiting this lookup is canceled.
    """
    return {slug: name for name, slug in _dnse.DNSE_GICS_SECTORS.items()}
