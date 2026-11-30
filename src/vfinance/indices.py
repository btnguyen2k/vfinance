"""Vietnamese index and exchange membership from public sources."""

import logging

from . import _cache, _dnse

__all__ = ["get_index_members"]

_logger = logging.getLogger(__name__)
_MEMBERS_CACHE_DOMAIN = "INDEX-MEMBERS"
_MEMBERS_CACHE_TTL = 24 * 60 * 60
_INDEX_CACHE_TTL = 7 * 24 * 60 * 60


async def get_index_members(index_code: str, **kwargs: object) -> list[str]:
    """Retrieve the member symbols of a VN index or exchange list.

    Args:
        index_code (str): VN30, VN100, HNX30, VNIndex, HOSE, HNX, or UPCOM.
            Case and surrounding whitespace are ignored. Stock ticker
            prefixes and suffixes, such as HOSE:VN30 or VN30.VN, are unsupported.
        **kwargs (object): Optional lookup preferences. Supported option:
            raise_on_error (object): Supplying this keyword requests re-raising
                unexpected exceptions instead of an empty list, regardless
                of its value. Other keywords are ignored.

    Returns:
        list[str]: A new list of member symbols in their reported order.
            Unsupported codes and unavailable membership return an empty
            list. Non-string input and unexpected failures also return an
            empty list unless raise_on_error is supplied.

    Raises:
        TypeError: index_code is not a string and raise_on_error is supplied.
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
        members = _cache.get(_MEMBERS_CACHE_DOMAIN, key)
        if members is not None:
            return list(members)

        members = await _dnse.get_index_members(index_code)
        if members:
            ttl = (
                _INDEX_CACHE_TTL
                if key in {"VN30", "VN100", "HNX30"}
                else _MEMBERS_CACHE_TTL
            )
            _cache.set(_MEMBERS_CACHE_DOMAIN, key, members, ttl=ttl)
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
