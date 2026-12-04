"""Vietnamese stock-market sector discovery, membership, and trading snapshots."""

import logging
import string
import unicodedata

from . import _cache, _dnse, models, utils

__all__ = ["get_sector_list", "get_sector_members", "get_all_sector_snapshots", "get_sector_snapshot"]

_logger = logging.getLogger(__name__)
_SECTOR_CACHE_DOMAIN = "SECTOR-MEMBERS"
_SECTOR_CACHE_TTL = 7 * 24 * 60 * 60
_SNAPSHOTS_CACHE_DOMAIN = "SECTOR-SNAPSHOTS"
_SNAPSHOTS_CACHE_TTL = 15 * 60


async def get_sector_list() -> dict[str, str]:
    """List supported VN stock-market sectors by slug.

    Returns:
        dict[str, str]: A new mapping from supported sector slugs, such as
            "ngan-hang", to their Vietnamese industry-group names. Both slugs
            and names can be passed to get_sector_members and
            get_sector_snapshot. Returns {} when no sector definitions
            are available.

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
        slug = _resolve_sector_slug(sector)
        if slug is None:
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


async def get_all_sector_snapshots(**kwargs: object) -> dict[str, models.SectorVolatility]:
    """Retrieve the latest available trading snapshots for VN market sectors.

    Args:
        **kwargs (object): Optional lookup preferences. Supported option:
            raise_on_error (object): Supplying this keyword re-raises lookup
                exceptions instead of returning {}, regardless of its value.
                Other keywords are ignored.

    Returns:
        dict[str, vfinance.models.SectorVolatility]: A mapping of sector
            slugs to immutable snapshots containing sector identity,
            constituent count, an Asia/Ho_Chi_Minh timestamp, price returns
            in percentage points, volume in shares, and capitalization and
            gross traded value in VND. Returns {} when no snapshots are
            available. Lookup failures are logged and also return {} unless
            raise_on_error is supplied. Treat the mapping as read-only; copy
            it before changing its entries. Recent trades may not appear
            immediately.

    Raises:
        ConnectionError: A data connection fails and raise_on_error is supplied.
        TimeoutError: A snapshot lookup times out and raise_on_error is supplied.
        RuntimeError: Snapshot retrieval is rejected and raise_on_error is
            supplied.
        OSError: A data connection or transfer fails and raise_on_error is
            supplied.
        paho.mqtt.client.WebsocketConnectionError: A data connection cannot be
            established and raise_on_error is supplied.
        google.protobuf.message.DecodeError: Snapshot data cannot be decoded
            and raise_on_error is supplied.
        ValueError: Snapshot data is invalid and raise_on_error is supplied.
        pydantic.ValidationError: A snapshot field is invalid or non-finite
            and raise_on_error is supplied.
        Exception: Another lookup failure occurs and raise_on_error is supplied.
            The original exception is raised.
        asyncio.CancelledError: The task awaiting the lookup is canceled,
            regardless of raise_on_error.
    """
    try:
        snapshots: dict[str, models.SectorVolatility] | None = _cache.get(_SNAPSHOTS_CACHE_DOMAIN, "ALL")
        if snapshots is None:
            snapshots = dict(await _dnse.get_all_sector_snapshots())
            _cache.set(_SNAPSHOTS_CACHE_DOMAIN, "ALL", snapshots, ttl=_SNAPSHOTS_CACHE_TTL)
        return snapshots or {}
    except Exception as error:
        _logger.exception(
            "Failed to retrieve sector snapshots: %s: %s",
            type(error).__name__,
            error,
        )
        if "raise_on_error" in kwargs:
            raise
        return {}


async def get_sector_snapshot(sector: str, **kwargs: object) -> models.SectorVolatility | None:
    """Retrieve the latest available trading snapshot for a VN market sector.

    Args:
        sector (str): Industry-group name, such as "Ngân Hàng", or supported
            slug, such as "ngan-hang". Case is ignored. Punctuation and repeated
            whitespace separate words; Vietnamese accents are retained.
        **kwargs (object): Optional lookup preferences. Supported option:
            raise_on_error (object): Supplying this keyword re-raises input
                or lookup exceptions instead of returning None, regardless
                of its value. Other keywords are ignored.

    Returns:
        vfinance.models.SectorVolatility | None: An immutable snapshot
            containing sector identity, constituent count, an Asia/Ho_Chi_Minh
            timestamp, price returns in percentage points, volume in shares,
            and capitalization and gross traded value in VND. Unsupported
            sectors and unavailable snapshots return None, including when
            raise_on_error is supplied. Input and lookup failures are logged
            and also return None unless that keyword is supplied. Recent
            trades may not appear immediately.

    Raises:
        TypeError: sector is not a string and raise_on_error is supplied.
        ConnectionError: A data connection fails and raise_on_error is supplied.
        TimeoutError: A snapshot lookup times out and raise_on_error is supplied.
        RuntimeError: Snapshot retrieval is rejected and raise_on_error is
            supplied.
        OSError: A data connection or transfer fails and raise_on_error is
            supplied.
        paho.mqtt.client.WebsocketConnectionError: A data connection cannot be
            established and raise_on_error is supplied.
        google.protobuf.message.DecodeError: Snapshot data cannot be decoded
            and raise_on_error is supplied.
        ValueError: Snapshot data is invalid and raise_on_error is supplied.
        pydantic.ValidationError: A snapshot field is invalid or non-finite
            and raise_on_error is supplied.
        Exception: Another input or lookup failure occurs and raise_on_error
            is supplied. The original exception is raised.
        asyncio.CancelledError: The task awaiting the lookup is canceled,
            regardless of raise_on_error.
    """
    try:
        slug = _resolve_sector_slug(sector)
    except Exception as error:
        _logger.exception(
            "Failed to retrieve sector snapshot for sector %r: %s: %s",
            sector,
            type(error).__name__,
            error,
        )
        if "raise_on_error" in kwargs:
            raise
        return None

    if slug is None:
        return None
    snapshots = await get_all_sector_snapshots(**kwargs)
    return snapshots.get(slug)


def _resolve_sector_slug(sector: str) -> str | None:
    if not isinstance(sector, str):
        raise TypeError("sector must be a string")
    words = "".join(
        " " if char in string.punctuation or unicodedata.category(char).startswith("P") else char for char in sector
    ).split()
    slug = _dnse.DNSE_GICS_SECTORS.get(" ".join(words).upper())
    if slug is not None:
        return slug
    slug = "-".join(words).lower()
    return slug if slug in _dnse.DNSE_GICS_SECTORS.values() else None
