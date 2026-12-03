"""Vietnamese stock-market sector discovery and membership."""

import logging
import string
import unicodedata

from . import _cache, _dnse, utils

__all__ = ["get_sector_list", "get_sector_members"]

_logger = logging.getLogger(__name__)
_SECTOR_CACHE_DOMAIN = "SECTOR-MEMBERS"
_SECTOR_CACHE_TTL = 7 * 24 * 60 * 60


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


async def get_sector_members(sector: str, **kwargs: object) -> list[str]:
    """Retrieve bare ticker codes for members of a VN market sector.

    Args:
        sector (str): Industry-group name, such as "Ng\u00e2n H\u00e0ng", or supported
            slug, such as "ngan-hang". Case is ignored. Punctuation and repeated
            whitespace separate words; Vietnamese accents are retained.
        **kwargs (object): Optional lookup preferences. Supported option:
            raise_on_error (object): Supplying this keyword requests re-raising
                input or lookup exceptions instead of an empty list, regardless
                of its value. Other keywords are ignored.

    Returns:
        list[str]: A new list of uppercase bare ticker codes, such as
            ["BID", "CTG"], in their reported order.
            Unsupported sectors and unavailable membership return [].
            Non-string input, malformed member tickers, and other failures
            are logged and also return [] unless raise_on_error is supplied.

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
