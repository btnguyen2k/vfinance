"""Shared business models for Vietnamese market research."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, computed_field

from . import utils

__all__ = ["SymbolInfo", "StockQuote", "CorpAction", "SectorVolatility"]


class SymbolInfo(BaseModel):
    """Immutable profile details for researching a Vietnamese market instrument.

    The exchange, symbol, name, and overview fields are required. All remaining
    fields default to None. Supplied text is preserved. Undeclared input fields
    are ignored.

    Attributes:
        exchange (str): Listing exchange, such as HOSE, HNX, or UPCOM.
            Lookup results use uppercase.
        symbol (str): Bare instrument CODE. Lookup results use uppercase.
        name (str): Instrument or company name.
        overview (str): Instrument or issuer description; empty if unavailable.
        english_name (str | None): English-language name, if available.
        short_name (str | None): Abbreviated name, if available.
        website (str | None): Reported website address, if available.
        symbol_type (str | None): Reported instrument type, uppercased by
            lookups, such as STOCK or ETF.
        index_code (str | None): Reported index membership code, uppercased by
            lookups, such as VN30. An explicitly empty code remains empty.
        industry (str | None): Reported GICS industry label, without changes.
        sub_industry (str | None): Reported GICS sub-industry label, without
            changes.
        sector (str | None): Reported GICS sector label, without changes.
        industry_group (str | None): Reported GICS industry-group label, without
            changes.
        industry_group_slug (str | None): Reported GICS industry-group slug,
            without changes.

    Raises:
        pydantic.ValidationError: A required field is missing, a value has an
            incorrect type, or an immutable field is changed.
    """

    model_config = ConfigDict(frozen=True, strict=True, extra="ignore", allow_inf_nan=False)

    exchange: str
    symbol: str
    name: str
    overview: str
    english_name: str | None = None
    short_name: str | None = None
    website: str | None = None
    symbol_type: str | None = None
    index_code: str | None = None
    industry: str | None = None
    sub_industry: str | None = None
    sector: str | None = None
    industry_group: str | None = None
    industry_group_slug: str | None = None


class CorpAction(BaseModel):
    """Immutable corporate action details for a Vietnamese market instrument.

    All stored fields are required. The action_date, amount, and ratio fields
    accept None. Datetimes retain their timezone information. Undeclared input
    fields, including supplied computed date strings, are ignored.

    Attributes:
        exchange (str): Listing exchange, such as HOSE, HNX, or UPCOM.
            Lookup results use uppercase.
        symbol (str): Bare instrument CODE. Lookup results use uppercase.
        action_type (vfinance.utils.CorpActionType): Corporate-action category.
            Must be DIVIDEND, BONUS_SHARES, STOCK_DIVIDEND, EGM, AGM,
            ISSUE_SHARES, or OTHER; values are case-sensitive.
            Corresponding string constants are defined in vfinance.utils.
        ex_rights_date (datetime.datetime): Ex-rights date for the entitlement.
        ex_rights_date_str (str): Read-only ISO 8601 representation of
            ex_rights_date to seconds, preserving its UTC offset.
        record_date (datetime.datetime): Shareholder entitlement record date.
        record_date_str (str): Read-only ISO 8601 representation of record_date
            to seconds, preserving its UTC offset.
        action_date (datetime.datetime | None): Scheduled payment or action
            date, or None if unavailable. A scheduled date does not establish
            that the action has been executed.
        action_date_str (str | None): Read-only ISO 8601 representation of
            action_date, preserving fractional seconds and its UTC offset;
            None if action_date is None.
        url (str): Announcement or event-details URL; empty if unavailable.
        title (str): Announcement or event title.
        amount (float | None): Finite amount in VND per share: the cash dividend
            for DIVIDEND or subscription price for ISSUE_SHARES. None when not
            applicable.
        ratio (float | None): Finite number of new or offered shares per
            existing share, or None when not applicable.
            For BONUS_SHARES, STOCK_DIVIDEND, and ISSUE_SHARES, lookups use
            0.01 (1%) when the announcement omits ratio details.

    Raises:
        pydantic.ValidationError: A stored field is missing, a value has an
            incorrect type, the action type is not a supported code, an amount
            or ratio is not finite, or an immutable field is changed.
    """

    model_config = ConfigDict(frozen=True, strict=True, extra="ignore", allow_inf_nan=False)

    exchange: str
    symbol: str
    action_type: utils.CorpActionType
    ex_rights_date: datetime
    record_date: datetime
    action_date: datetime | None
    url: str
    title: str
    amount: float | None
    ratio: float | None

    @computed_field
    @property
    def ex_rights_date_str(self) -> str:
        """Return the ex-rights date to seconds with its existing UTC offset."""
        return self.ex_rights_date.isoformat(timespec="seconds")

    @computed_field
    @property
    def record_date_str(self) -> str:
        """Return the record date to seconds with its existing UTC offset."""
        return self.record_date.isoformat(timespec="seconds")

    @computed_field
    @property
    def action_date_str(self) -> str | None:
        """Return the scheduled action date in ISO 8601 format, if available."""
        return self.action_date.isoformat() if self.action_date is not None else None


class StockQuote(BaseModel):
    """Immutable stock prices or index values and volume for a trading period.

    All stored fields except close, corp_actions, and price_adjustment are
    required. Stock prices are in Vietnamese dong (VND) per traded unit, and
    volume counts traded units. Index quotes instead use index points and
    the reported index volume. All price fields must be finite.
    Timestamp timezone information is preserved. Undeclared input fields,
    including supplied timestamp_str values, are ignored.

    Attributes:
        timestamp (datetime.datetime): Date and time represented by the quote.
        timestamp_str (str): Read-only timestamp formatted as YYYY-MM-DDTHH:MM:SS,
            followed by its unchanged UTC offset, if present.
        exchange (str): Instrument or index exchange, such as HOSE, HNX, or UPCOM.
        symbol (str): Bare instrument or index CODE, such as FPT or VN30.
            Lookup results use uppercase.
        market_price (float): Latest available market price for the trading period.
        open (float): Opening price for the trading period.
        high (float): Highest price reached during the trading period.
        low (float): Lowest price reached during the trading period.
        volume (int): Total traded volume for the trading period.
        close (float | None): Final closing price for the trading period.
            Might be None while trading is ongoing and the closing price
            has not been finalized. Defaults to None.
        corp_actions (tuple[vfinance.models.CorpAction, ...]): Associated cash
            dividends, bonus shares, stock dividends, and share issuances whose
            ex-rights date matches the quote's date. Defaults to an empty tuple.
        price_adjustment (float | None): Reference stock price in VND after financial
            actions. Each action's reduction is calculated independently from
            the preceding available daily quote's close; the sum of those reductions
            is subtracted from that close. Does not replace the quoted OHLC
            prices. Defaults to None. For daily history, remains None when no
            actions are attached or the preceding close is unavailable.

    Raises:
        pydantic.ValidationError: A required field is missing, a value has an
            incorrect type, a price is not finite, a nested corporate action
            is invalid, or an immutable field is changed.
    """

    model_config = ConfigDict(frozen=True, strict=True, extra="ignore", allow_inf_nan=False)

    timestamp: datetime
    exchange: str
    symbol: str
    market_price: float
    open: float
    high: float
    low: float
    volume: int
    close: float | None = None
    corp_actions: tuple[CorpAction, ...] = ()
    price_adjustment: float | None = None

    @computed_field
    @property
    def timestamp_str(self) -> str:
        """Return YYYY-MM-DDTHH:MM:SS with the timestamp's existing UTC offset."""
        return self.timestamp.isoformat(timespec="seconds")


class SectorVolatility(BaseModel):
    """Immutable trading activity and price returns for a VN stock-market sector.

    All stored fields are required. Return values use percentage points, so
    2.44 represents 2.44%, not 0.0244. Market capitalization and traded value
    use Vietnamese dong (VND), and volume counts shares. All numeric values
    must be finite. Supplied text and timestamp timezone information are
    preserved. Undeclared input fields, including timestamp_str, are ignored.

    Attributes:
        timestamp (datetime.datetime): As-of date and time of the snapshot.
        timestamp_str (str): Read-only timestamp formatted as YYYY-MM-DDTHH:MM:SS,
            followed by its unchanged UTC offset, if present.
        sector (str): Sector name.
        slug (str): Sector slug.
        total_stocks (int): Number of constituent stocks.
        volatility (float): Daily sector price return, in percentage points.
        market_cap (float): Sector market capitalization in VND.
        volume (float): Traded volume in shares.
        gross_trade_value (float): Gross traded value in VND.
        volatility_7d (float): 7-day price return, in percentage points.
        volatility_1m (float): 1-month price return, in percentage points.
        volatility_3m (float): 3-month price return, in percentage points.
        volatility_6m (float): 6-month price return, in percentage points.
        volatility_1y (float): 1-year price return, in percentage points.
        volatility_3y (float): 3-year price return, in percentage points.
        volatility_5y (float): 5-year price return, in percentage points.

    Raises:
        pydantic.ValidationError: A stored field is missing, a value has an
            incorrect type, a numeric value is not finite, or an immutable
            field is changed.
    """

    model_config = ConfigDict(frozen=True, strict=True, extra="ignore", allow_inf_nan=False)

    timestamp: datetime
    sector: str
    slug: str
    total_stocks: int
    volatility: float
    market_cap: float
    volume: float
    gross_trade_value: float
    volatility_7d: float
    volatility_1m: float
    volatility_3m: float
    volatility_6m: float
    volatility_1y: float
    volatility_3y: float
    volatility_5y: float

    @computed_field
    @property
    def timestamp_str(self) -> str:
        """Return YYYY-MM-DDTHH:MM:SS with the timestamp's existing UTC offset."""
        return self.timestamp.isoformat(timespec="seconds")
