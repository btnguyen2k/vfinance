"""Fetch Vietnam stock market data from public sources."""

import json
from importlib import resources
from importlib.metadata import version

from . import _dnse

__all__ = ["__version__"]

__version__ = version("vfinance")

try:
    _sectors_resource = json.loads(
        resources.files("vfinance")
        .joinpath("resources", "dnse_gics_sectors.json")
        .read_text(encoding="utf-8")
    )
    _dnse.DNSE_GICS_SECTORS = (
        _sectors_resource.get("data", {}) if isinstance(_sectors_resource, dict) else {}
    )
    if not isinstance(_dnse.DNSE_GICS_SECTORS, dict) or any(
        not isinstance(name, str)
        or not name.strip()
        or not isinstance(slug, str)
        or not slug.strip()
        for name, slug in _dnse.DNSE_GICS_SECTORS.items()
    ):
        _dnse.DNSE_GICS_SECTORS = {}
except (OSError, UnicodeError, json.JSONDecodeError):
    _dnse.DNSE_GICS_SECTORS = {}
