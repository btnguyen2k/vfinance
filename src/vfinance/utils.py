"""Public ticker and corporate-action utilities.

Attributes:
    CORP_ACTION_TYPES (dict[str, str]): Vietnamese corporate-action labels
        mapped to canonical DIVIDEND, BONUS_SHARES, STOCK_DIVIDEND, EGM, AGM,
        and ISSUE_SHARES codes. Unclassified actions use OTHER.
"""

import re

__all__ = ["CORP_ACTION_TYPES", "normalize_ticker"]

CORP_ACTION_TYPES: dict[str, str] = {
    "Tr\u1ea3 c\u1ed5 t\u1ee9c b\u1eb1ng ti\u1ec1n m\u1eb7t": "DIVIDEND",
    "Th\u01b0\u1edfng c\u1ed5 phi\u1ebfu": "BONUS_SHARES",
    "Tr\u1ea3 c\u1ed5 t\u1ee9c b\u1eb1ng c\u1ed5 phi\u1ebfu": "STOCK_DIVIDEND",
    "H\u1ecdp \u0110HC\u0110 b\u1ea5t th\u01b0\u1eddng": "EGM",
    "H\u1ecdp \u0110HC\u0110 th\u01b0\u1eddng ni\u00ean": "AGM",
    "Ph\u00e1t h\u00e0nh th\u00eam": "ISSUE_SHARES",
}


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
