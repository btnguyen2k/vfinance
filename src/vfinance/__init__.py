"""Fetch Vietnam stock market data from public sources."""

import json
from importlib import resources
from importlib.metadata import version

__all__ = ["__version__"]

__version__ = version("vfinance")

try:
    _DNSE_GICS_SECTORS = json.loads(
        resources.files("vfinance")
        .joinpath("resources", "dnse_gics_sectors.json")
        .read_text(encoding="utf-8")
    )
except (OSError, UnicodeError, json.JSONDecodeError):
    _DNSE_GICS_SECTORS = {}
