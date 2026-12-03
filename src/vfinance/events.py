"""Vietnamese stock market events from public sources."""

import logging

from . import _cache, _dnse, models, utils

__all__ = ["get_upcoming_corp_actions"]

_logger = logging.getLogger(__name__)
_ACTIONS_CACHE_DOMAIN = "CORP-ACTIONS"
_ACTIONS_CACHE_TTL = 24 * 60 * 60


async def get_upcoming_corp_actions(**kwargs: object) -> list[models.CorpAction]:
    """Retrieve current and upcoming corporate actions for listed VN stocks.

    Args:
        **kwargs (object): Optional lookup preferences. Supported options:
            filter_symbol (str): Restrict results to a ticker in CODE,
                EXCHANGE:CODE, or CODE.VN format. Matching uses the uppercase
                bare CODE, ignoring case, surrounding whitespace, and any
                exchange prefix. CODE may contain single dots between nonempty
                ASCII alphanumeric parts, but must not end with .VN. An exchange
                prefix contains only ASCII letters and cannot be combined with
                .VN. Omit this keyword to include all symbols.
            filter_action_type (str): Restrict results to DIVIDEND,
                BONUS_SHARES, STOCK_DIVIDEND, EGM, AGM, ISSUE_SHARES, or OTHER.
                Corresponding string constants are defined in vfinance.utils.
                Matching ignores case and surrounding whitespace. Unsupported
                codes match no actions. Omit this keyword to include all types.
            raise_on_error (object): Supplying this keyword re-raises input
                or lookup exceptions instead of returning [], regardless of
                its value. Other keywords are ignored.

    Returns:
        list[vfinance.models.CorpAction]: A new list of matching immutable
            actions in their reported order. Each action describes its symbol,
            exchange, category, announcement details, entitlement and scheduled
            action dates, and applicable cash dividend, subscription price,
            or share ratio.
            Both filters must match when combined. Returns [] when no actions
            match. Input and lookup failures also return [] unless
            raise_on_error is supplied. New or revised announcements may not
            appear immediately.

    Raises:
        TypeError: A supplied filter is not a string and raise_on_error is
            supplied.
        ValueError: filter_symbol is malformed and raise_on_error is supplied.
        Exception: Another lookup failure occurs and raise_on_error is supplied.
            The original exception is raised.
        asyncio.CancelledError: The task awaiting the lookup is canceled.
    """
    try:
        symbol = None
        if "filter_symbol" in kwargs:
            value = kwargs["filter_symbol"]
            if not isinstance(value, str):
                raise TypeError("filter_symbol must be a string")
            symbol = utils.normalize_ticker(value)
        action_type = None
        if "filter_action_type" in kwargs:
            value = kwargs["filter_action_type"]
            if not isinstance(value, str):
                raise TypeError("filter_action_type must be a string")
            action_type = value.strip().upper()

        actions: list[models.CorpAction] | None = _cache.get(_ACTIONS_CACHE_DOMAIN, "UPCOMING")
        if actions is None:
            actions = list(await _dnse.get_upcoming_corp_actions())
            _cache.set(_ACTIONS_CACHE_DOMAIN, "UPCOMING", actions, ttl=_ACTIONS_CACHE_TTL)
        return [
            action
            for action in actions or []
            if (symbol is None or action.symbol == symbol)
            and (action_type is None or action.action_type.upper() == action_type)
        ]
    except Exception as error:
        _logger.exception(
            "Failed to retrieve upcoming corporate actions (filter_symbol=%r, filter_action_type=%r): %s: %s",
            kwargs.get("filter_symbol"),
            kwargs.get("filter_action_type"),
            type(error).__name__,
            error,
        )
        if "raise_on_error" in kwargs:
            raise
        return []
