"""Public ticker and corporate-action utilities.

Attributes:
    CorpActionType: Supported corporate-action category codes.
    DIVIDEND (str): Cash dividends.
    BONUS_SHARES (str): Bonus share distributions.
    STOCK_DIVIDEND (str): Dividends paid in shares.
    EGM (str): Extraordinary shareholder meetings.
    AGM (str): Annual shareholder meetings.
    ISSUE_SHARES (str): Additional share issuance.
    OTHER (str): Unclassified corporate actions.
"""

import re
from datetime import datetime
from typing import Literal

__all__ = [
    "CorpActionType",
    "DIVIDEND",
    "BONUS_SHARES",
    "STOCK_DIVIDEND",
    "EGM",
    "AGM",
    "ISSUE_SHARES",
    "OTHER",
    "normalize_ticker",
]

type CorpActionType = Literal["DIVIDEND", "BONUS_SHARES", "STOCK_DIVIDEND", "EGM", "AGM", "ISSUE_SHARES", "OTHER"]

DIVIDEND: CorpActionType = "DIVIDEND"
BONUS_SHARES: CorpActionType = "BONUS_SHARES"
STOCK_DIVIDEND: CorpActionType = "STOCK_DIVIDEND"
EGM: CorpActionType = "EGM"
AGM: CorpActionType = "AGM"
ISSUE_SHARES: CorpActionType = "ISSUE_SHARES"
OTHER: CorpActionType = "OTHER"


def normalize_ticker(ticker: str) -> str:
    """Normalize a VN stock ticker and return its bare symbol.

    Args:
        ticker (str): Stock ticker in format CODE, EXCHANGE:CODE, or CODE.VN,
            such as Abc, HOSE:ABC, or abc.vn. CODE.VN is accepted for
            compatibility with yfinance inputs. Case and surrounding whitespace
            are ignored. These formats cannot be combined: EXCHANGE:CODE.VN is
            invalid. After case normalization, CODE contains nonempty ASCII
            alphanumeric parts separated by single dots, such as ABC.Z.
            An exchange prefix contains only ASCII letters. CODE itself must
            not end with .VN.

    Returns:
        str: The uppercase bare ticker CODE, such as "ABC.Z".
            Internal dots are preserved.

    Raises:
        TypeError: ticker is not a string.
        ValueError: ticker is empty or does not match a supported format.

    Notes:
        Exchange prefixes are discarded, not validated against a listing.
        Normalization does not confirm that an instrument exists. Only .VN is
        recognized as an input country suffix; other dotted endings are part of CODE.
    """
    if not isinstance(ticker, str):
        raise TypeError("ticker must be a string")

    normalized = ticker.strip().upper()
    if ":" not in normalized:
        normalized = normalized.removesuffix(".VN")

    match = re.fullmatch(r"(?:[A-Z]+:)?([A-Z0-9]+(?:\.[A-Z0-9]+)*)", normalized)
    if match is None or match.group(1).endswith(".VN"):
        raise ValueError("Invalid ticker format: use CODE, EXCHANGE:CODE, or CODE.VN")
    return match.group(1)


def _get_history_window(today: datetime, num_days: int) -> tuple[int, int, int]:
    """Return epoch-second window bounds and the five-year request length in days."""
    try:
        earliest = today.replace(year=today.year - 5)
    except ValueError:
        earliest = today.replace(year=today.year - 5, day=28)
    end = int(today.timestamp())
    start = max(int(earliest.timestamp()), end - num_days * 24 * 60 * 60)
    return start, end, (today - earliest).days
