"""Vietnamese stock-market profiles, quotes, and history from public sources."""

import logging
import math
from datetime import date, datetime, timedelta, timezone

from . import _cache, _dnse, models, utils

__all__ = ["get_info", "get_info_multi", "get_quote", "get_history"]

_logger = logging.getLogger(__name__)
_INFO_CACHE_DOMAIN = "SYMBOL-INFO"
_INFO_CACHE_TTL = 24 * 60 * 60
_QUOTE_CACHE_DOMAIN = "STOCK-QUOTE"
_QUOTE_CACHE_TTL = 5 * 60
_HISTORY_CACHE_DOMAIN = "STOCK-HISTORY"
_HISTORY_CACHE_TTL = 7 * 24 * 60 * 60
_CORP_ACTIONS_HISTORY_CACHE_DOMAIN = "CORP-ACTIONS-HISTORY"
_HISTORY_ACTION_TYPES = (utils.DIVIDEND, utils.BONUS_SHARES, utils.STOCK_DIVIDEND, utils.ISSUE_SHARES)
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
            also use 30. Booleans and non-integers are rejected.
        **kwargs (object): Optional lookup preferences. Supported option:
            raise_on_error (object): Supplying this keyword requests exceptions
                on lookup failures instead of None, regardless of its value.
                Omit it to receive None on failure. Other keywords are ignored.

    Returns:
        list[vfinance.models.StockQuote] | None: Daily quotes ordered oldest
            to newest within the requested calendar period, ending at midnight
            today in Asia/Ho_Chi_Minh and limited to the last five years.
            Each quote contains the symbol, reported exchange, market and OHLC
            prices in VND, and volume in traded units. Matching cash dividends,
            bonus shares, stock dividends, and share issuances are attached
            on their ex-rights date in corp_actions. Actions with equal types,
            amounts, and ratios on the same date appear only once. The price_adjustment
            reference price subtracts the sum of independent action reductions
            from the preceding available daily quote's close, which may fall
            before the requested period. Quoted OHLC prices are unchanged.
            Closing prices may be None if not finalized. Returns an empty list
            when no quotes are available in the period, or None when the symbol
            is unavailable.
            Invalid input and lookup failures also return None unless
            raise_on_error is supplied. Recently completed trading sessions
            may not appear immediately.

    Raises:
        TypeError: ticker is not a string, or num_days is a boolean or
            non-integer, and raise_on_error is supplied.
        ValueError: ticker is malformed, history data or its encoding is
            invalid, or an action lacks a usable amount or share ratio, and
            raise_on_error is supplied.
        RuntimeError: A history or corporate-action lookup fails and
            raise_on_error is supplied.
        json.JSONDecodeError: A data response is invalid JSON and
            raise_on_error is supplied.
        pydantic.ValidationError: Returned quote fields are invalid and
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
        Exception: Another lookup or adjustment failure occurs and
            raise_on_error is supplied. The original exception is raised.
        asyncio.CancelledError: The task awaiting this lookup is canceled.
    """
    try:
        if isinstance(num_days, bool) or not isinstance(num_days, int):
            raise TypeError("num_days must be an integer")
        days = num_days if num_days > 0 else 30
        key = utils.normalize_ticker(ticker)
        today = datetime.now(_MARKET_TIMEZONE).replace(hour=0, minute=0, second=0, microsecond=0)
        start, end, history_days = utils._get_history_window(today, days)

        history = _cache.get(_HISTORY_CACHE_DOMAIN, key)
        if history is None:
            history = await _dnse.get_history(ticker, history_days)
            if history is None:
                return None
            history = sorted(history, key=lambda quote: quote.timestamp)
            _cache.set(_HISTORY_CACHE_DOMAIN, key, history, ttl=_HISTORY_CACHE_TTL)

        corp_actions = _cache.get(_CORP_ACTIONS_HISTORY_CACHE_DOMAIN, key)
        cache_corp_actions = corp_actions is None
        if cache_corp_actions:
            corp_actions = list(await _dnse.get_corp_actions_history(key))
        actions_by_date: dict[date, list[models.CorpAction]] = {}
        seen_actions: set[tuple[date, utils.CorpActionType, float | None, float | None]] = set()
        for action in corp_actions or []:
            if action.symbol != key or action.action_type not in _HISTORY_ACTION_TYPES:
                continue
            ex_rights_date = action.ex_rights_date
            if ex_rights_date.utcoffset() is None:
                ex_rights_date = ex_rights_date.replace(tzinfo=_MARKET_TIMEZONE)
            if start <= ex_rights_date.timestamp() < end:
                market_date = ex_rights_date.astimezone(_MARKET_TIMEZONE).date()
                action_key = (market_date, action.action_type, action.amount, action.ratio)
                if action_key in seen_actions:
                    continue
                actions_by_date.setdefault(market_date, []).append(action)
                seen_actions.add(action_key)

        result: list[models.StockQuote] = []
        previous_close: float | None = None
        for quote in history:
            if start <= quote.timestamp.timestamp() < end:
                actions = tuple(actions_by_date.get(quote.timestamp.astimezone(_MARKET_TIMEZONE).date(), ()))
                if actions:
                    adjustment = (
                        _calculate_price_adjustment(previous_close, actions) if previous_close is not None else None
                    )
                    quote = models.StockQuote.model_validate(
                        {
                            **quote.model_dump(round_trip=True),
                            "corp_actions": actions,
                            "price_adjustment": adjustment,
                        }
                    )
                result.append(quote)
            previous_close = quote.close
        if cache_corp_actions:
            _cache.set(_CORP_ACTIONS_HISTORY_CACHE_DOMAIN, key, corp_actions, ttl=_HISTORY_CACHE_TTL)
        return result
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


def _calculate_price_adjustment(previous_close: float, actions: tuple[models.CorpAction, ...]) -> float:
    deltas = []
    for action in actions:
        if action.action_type == utils.DIVIDEND:
            if action.amount is None:
                raise ValueError(f"{action.action_type} for {action.symbol} is missing an amount")
            adjusted_price = previous_close - action.amount
        else:
            ratio = action.ratio
            if ratio is None:
                raise ValueError(f"{action.action_type} for {action.symbol} is missing a share ratio")
            if ratio == -1:
                raise ValueError(f"{action.action_type} for {action.symbol} has an invalid share ratio")
            if action.action_type == utils.ISSUE_SHARES:
                if action.amount is None:
                    raise ValueError(f"{action.action_type} for {action.symbol} is missing an issuance price")
                adjusted_price = (previous_close + ratio * action.amount) / (1 + ratio)
            else:
                adjusted_price = previous_close / (1 + ratio)
        deltas.append(previous_close - adjusted_price)
    # All reductions use the same prior close; do not compound the actions.
    return previous_close - math.fsum(deltas)
