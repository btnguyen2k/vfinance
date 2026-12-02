"""Vietnamese stock-market profiles, quotes, and history from public sources."""

import logging
from datetime import datetime, timedelta, timezone

from . import _cache, _dnse, models, utils

__all__ = ["get_info", "get_info_multi", "get_quote", "get_history"]

_logger = logging.getLogger(__name__)
_INFO_CACHE_DOMAIN = "SYMBOL-INFO"
_INFO_CACHE_TTL = 24 * 60 * 60
_QUOTE_CACHE_DOMAIN = "STOCK-QUOTE"
_QUOTE_CACHE_TTL = 5 * 60
_HISTORY_CACHE_DOMAIN = "STOCK-HISTORY"
_HISTORY_CACHE_TTL = 7 * 24 * 60 * 60
_MARKET_TIMEZONE = timezone(timedelta(hours=7), "Asia/Ho_Chi_Minh")


async def get_info(ticker: str, **kwargs: object) -> models.SymbolInfo | None:
    """Retrieve a VN stock symbol profile.

    Args:
        ticker (str): CODE, EXCHANGE:CODE, or CODE.VN, such as fpt,
            HOSE:FPT, or FPT.VN. Case and surrounding whitespace are ignored.
            CODE may contain single dots between nonempty ASCII alphanumeric
            parts, such as ABC.Z, but must not end with .VN. Exchange prefixes
            contain only ASCII letters and cannot be combined with .VN.
        **kwargs (object): Optional lookup preferences. Supported option:
            raise_on_error (object): Supplying this keyword requests exceptions
                on lookup failures instead of None, regardless of its value.
                Omit it to receive None on failure. Other keywords are ignored.

    Returns:
        vfinance.models.SymbolInfo | None: An immutable profile containing the
            symbol, reported exchange, company names, instrument type, index
            membership, and available GICS classifications. Returns None when
            the symbol is absent. Invalid input and lookup failures also return
            None unless raise_on_error is supplied.

    Raises:
        TypeError: ticker is not a string and raise_on_error is supplied.
        ValueError: ticker is malformed and raise_on_error is supplied.
        Exception: Another lookup failure occurs and raise_on_error is supplied.
            The original exception is raised.
        asyncio.CancelledError: The task awaiting this lookup is canceled.
    """
    try:
        key = utils.normalize_ticker(ticker)
        info = _cache.get(_INFO_CACHE_DOMAIN, key)
        if info is not None:
            return info

        info = await _dnse.get_info(ticker)
        if info is not None:
            _cache.set(_INFO_CACHE_DOMAIN, key, info, ttl=_INFO_CACHE_TTL)
        return info
    except Exception as error:
        _logger.exception(
            "Failed to retrieve symbol information for ticker %r: %s: %s",
            ticker,
            type(error).__name__,
            error,
        )
        if "raise_on_error" in kwargs:
            raise
        return None


async def get_info_multi(tickers: list[str], **kwargs: object) -> dict[str, models.SymbolInfo]:
    """Retrieve profiles for multiple VN stock symbols.

    Args:
        tickers (list[str]): Tickers in CODE, EXCHANGE:CODE, or CODE.VN format.
            Case and surrounding whitespace are ignored. Invalid entries,
            including non-strings, are skipped; equivalent tickers are looked
            up only once.
        **kwargs (object): Optional lookup preferences. Supported options:
            include_exchange_prefix (object): Supplying this keyword uses each
                profile's reported exchange in EXCHANGE:CODE keys, regardless
                of its value.
            raise_on_error (object): Supplying this keyword re-raises input
                or lookup exceptions instead of returning {}, regardless of
                its value. Other keywords are ignored.

    Returns:
        dict[str, vfinance.models.SymbolInfo]: Available immutable profiles keyed
            by uppercase ticker symbols. Keys use CODE by default or EXCHANGE:CODE
            when include_exchange_prefix is supplied. Unavailable symbols are omitted.
            Empty or entirely invalid input returns {}. Exceptions return {}
            rather than partial results unless raise_on_error is supplied.

    Raises:
        ValueError: A response or profile is invalid and raise_on_error is supplied.
        Exception: Another lookup failure occurs and raise_on_error is supplied.
            The original exception is raised.
        asyncio.CancelledError: The task awaiting this lookup is canceled.
    """
    if not isinstance(tickers, list):
        return {}
    try:
        symbols = []
        for ticker in tickers:
            try:
                symbols.append(utils.normalize_ticker(ticker))
            except (TypeError, ValueError):
                continue
        symbols = list(dict.fromkeys(symbols))

        profiles: dict[str, models.SymbolInfo] = {}
        missing = []
        for symbol in symbols:
            info = _cache.get(_INFO_CACHE_DOMAIN, symbol)
            if info is None or not isinstance(info, models.SymbolInfo):
                missing.append(symbol)
            else:
                profiles[symbol] = info

        if missing:
            fetched = await _dnse.get_info_multi(missing)
            for symbol, info in fetched.items():
                _cache.set(_INFO_CACHE_DOMAIN, symbol, info, ttl=_INFO_CACHE_TTL)
            profiles.update(fetched)
        if "include_exchange_prefix" in kwargs:
            return {f"{info.exchange}:{symbol}": info for symbol, info in profiles.items()}
        return profiles
    except Exception as error:
        _logger.exception(
            "Failed to retrieve symbol information for tickers %r: %s: %s",
            tickers,
            type(error).__name__,
            error,
        )
        if "raise_on_error" in kwargs:
            raise
        return {}


async def get_quote(ticker: str, **kwargs: object) -> models.StockQuote | None:
    """Retrieve a VN stock quote for the latest available trading period.

    Args:
        ticker (str): CODE, EXCHANGE:CODE, or CODE.VN, such as fpt,
            HOSE:FPT, or FPT.VN. Case and surrounding whitespace are ignored.
            CODE may contain single dots between nonempty ASCII alphanumeric
            parts, such as ABC.Z, but must not end with .VN. Exchange prefixes
            contain only ASCII letters and cannot be combined with .VN.
        **kwargs (object): Optional lookup preferences. Supported option:
            raise_on_error (object): Supplying this keyword requests exceptions
                on lookup failures instead of None, regardless of its value.
                Omit it to receive None on failure. Other keywords are ignored.

    Returns:
        vfinance.models.StockQuote | None: An immutable quote containing its
            date and time in Asia/Ho_Chi_Minh, reported listing exchange, symbol,
            latest market price and OHLC prices in VND, and total volume in
            traded units for the period. The closing price may be None if it has
            not been finalized. Returns None when a quote is unavailable.
            Invalid input and lookup failures also return None unless
            raise_on_error is supplied.

    Raises:
        TypeError: ticker is not a string and raise_on_error is supplied.
        ValueError: ticker is malformed or quote values are invalid and
            raise_on_error is supplied.
        Exception: Another lookup failure occurs and raise_on_error is supplied.
            The original exception is raised.
        asyncio.CancelledError: The task awaiting this lookup is canceled.
    """
    try:
        key = utils.normalize_ticker(ticker)
        quote = _cache.get(_QUOTE_CACHE_DOMAIN, key)
        if quote is not None:
            return quote

        quote = await _dnse.get_quote(ticker)
        if quote is not None:
            _cache.set(_QUOTE_CACHE_DOMAIN, key, quote, ttl=_QUOTE_CACHE_TTL)
        return quote
    except Exception as error:
        _logger.exception(
            "Failed to retrieve stock quote for ticker %r: %s: %s",
            ticker,
            type(error).__name__,
            error,
        )
        if "raise_on_error" in kwargs:
            raise
        return None


async def get_history(ticker: str, num_days: int = 30, **kwargs: object) -> list[models.StockQuote] | None:
    """Retrieve available daily VN stock quotes for a recent calendar period.

    Args:
        ticker (str): CODE, EXCHANGE:CODE, or CODE.VN, such as fpt,
            HOSE:FPT, or FPT.VN. Case and surrounding whitespace are ignored.
            CODE may contain single dots between nonempty ASCII alphanumeric
            parts, such as ABC.Z, but must not end with .VN. Exchange prefixes
            contain only ASCII letters and cannot be combined with .VN.
        num_days (int): Number of calendar days to request before today's
            midnight in Asia/Ho_Chi_Minh. Defaults to 30; non-positive integers
            also use 30.
        **kwargs (object): Optional lookup preferences. Supported option:
            raise_on_error (object): Supplying this keyword requests exceptions
                on lookup failures instead of None, regardless of its value.
                Omit it to receive None on failure. Other keywords are ignored.

    Returns:
        list[vfinance.models.StockQuote] | None: Daily quotes ordered oldest
            to newest within the requested calendar period, ending at midnight
            today in Asia/Ho_Chi_Minh and limited to the last five years.
            Each quote contains the symbol, reported exchange, market and OHLC
            prices in VND, and volume in traded units. Closing prices may be
            None if not finalized. Returns an empty list when no quotes are
            available in the period, or None when the symbol is unavailable.
            Invalid input and lookup failures also return None unless
            raise_on_error is supplied. Recently completed trading sessions
            may not appear immediately.

    Raises:
        TypeError: ticker is not a string or num_days is not an integer, and
            raise_on_error is supplied.
        ValueError: ticker is malformed or history values are invalid, and
            raise_on_error is supplied.
        Exception: Another lookup failure occurs and raise_on_error is supplied.
            The original exception is raised.
        asyncio.CancelledError: The task awaiting this lookup is canceled.
    """
    try:
        if isinstance(num_days, bool) or not isinstance(num_days, int):
            raise TypeError("num_days must be an integer")
        days = num_days if num_days > 0 else 30
        key = utils.normalize_ticker(ticker)
        today = datetime.now(_MARKET_TIMEZONE).replace(hour=0, minute=0, second=0, microsecond=0)
        try:
            earliest = today.replace(year=today.year - 5)
        except ValueError:
            earliest = today.replace(year=today.year - 5, day=28)
        end = int(today.timestamp())
        start = max(int(earliest.timestamp()), end - days * 24 * 60 * 60)

        history = _cache.get(_HISTORY_CACHE_DOMAIN, key)
        if history is None:
            history = await _dnse.get_history(ticker, (today - earliest).days)
            if history is None:
                return None
            history = sorted(history, key=lambda quote: quote.timestamp)
            _cache.set(_HISTORY_CACHE_DOMAIN, key, history, ttl=_HISTORY_CACHE_TTL)
        return [quote for quote in history if start <= quote.timestamp.timestamp() < end]
    except Exception as error:
        _logger.exception(
            "Failed to retrieve stock history for ticker %r (num_days=%r): %s: %s",
            ticker,
            num_days,
            type(error).__name__,
            error,
        )
        if "raise_on_error" in kwargs:
            raise
        return None
