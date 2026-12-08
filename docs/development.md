# Development and publishing

Contributor setup, repository conventions, and release procedures for vfinance.
See the [product overview](../README.md) and [roadmap](roadmap.md) for product scope
and implementation status.

## Repository layout

```text
vfinance
|-- .github
|   `-- workflows
|       `-- ci.yaml         # Linux/Windows checks and distribution builds
|-- docs
|   |-- development.md     # Contributor and release guide
|   `-- roadmap.md         # Planned features and implementation status
|-- src
|   `-- vfinance
|       |-- __init__.py     # Package entry point and version
|       |-- _cache.py       # Private LRU domains and per-entry TTL
|       |-- _dnse.py        # Private DNSE/Entrade data adapter
|       |-- _utils.py       # Private async HTTP utilities
|       |-- events.py       # Public corporate-action lookups and filtering
|       |-- indices.py      # Public index lookups and exchange membership
|       |-- models.py       # Shared business data models
|       |-- sectors.py      # Public sector discovery and membership
|       |-- stocks.py       # Public symbol information, quote, and history APIs
|       |-- utils.py        # Ticker normalization and corporate-action categories
|       `-- py.typed        # PEP 561 typing marker
|-- tests
|   |-- test_cache.py       # Domain lifecycle, LRU behavior, and TTL
|   |-- test_dnse.py        # Symbol JSON parsing and fetching
|   |-- test_events.py      # Corporate-action filtering, caching, and errors
|   |-- test_indices.py     # Public membership delegation, caching, and errors
|   |-- test_package.py     # Installation and package-data smoke tests
|   |-- test_sectors.py     # Public sector discovery, caching, and errors
|   |-- test_stocks.py      # Public stock API delegation, caching, and errors
|   |-- test_ticker_utils.py # Public ticker normalization
|   `-- test_utils.py       # HTTP helper behavior and error handling
|-- .editorconfig
|-- .gitignore
|-- LICENSE.md
|-- README.md              # Product features and business value
|-- pyproject.toml         # Metadata, dependencies, build and tool settings
`-- uv.lock                # Reproducible development and CI dependencies
```

The `src` layout ensures imports use the installed package rather than accidentally
using a directory in the repository root. Add implementation modules under
`src/vfinance` and corresponding tests under `tests`.
uv is the single tool for Python installation, virtual environments, dependencies,
building, and publishing. The build backend is uv's native `uv_build`; no separate
build or upload tool is needed.

## Development environment

**Requires Python 3.12 or newer.** Install
[uv](https://docs.astral.sh/uv/getting-started/installation/) 0.13.10 or newer,
then run these commands from the repository root. Restart your terminal after
installation if `uv` is not yet on your PATH.

```sh
uv sync --locked --python 3.12
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked pytest --cov=src --cov-report=term-missing
```

These commands work in PowerShell, Linux, and macOS. uv installs Python when
needed, creates `.venv`, and installs the package in editable mode together with
the `dev` dependency group. Source changes are available without reinstalling.
Environment activation and a separate `venv` command are unnecessary: `uv run`
uses the project environment.

The `dev` group also includes uv, making it available when `.venv` is activated.
A fresh machine still needs an initial uv installation before `uv sync` can run;
GitHub Actions uses `astral-sh/setup-uv` for that bootstrap.

CloudScraper and Playwright share the optional runtime extra `web-crawler`.
The `dev` group includes both clients so all HTTP-helper
tests run with the normal contributor and CI commands. A runtime-only checkout
can use `uv sync --locked --no-dev`; add `--extra web-crawler` only when those
private helpers are needed.

Use `uv run --locked ruff format .` to apply formatting. To use another supported
interpreter, replace `3.12` in the sync command with its version.
CI checks Python 3.12 and the latest stable Python on Linux and Windows, then
builds and tests the wheel separately.

Virtual environments, build output, caches, and local credentials are already
excluded by `.gitignore`. Do not commit them. Keep `uv.lock` in version control;
it makes contributor and CI environments reproducible without pinning the
dependencies of people installing the published package.

## Symbol information

`vfinance.stocks.get_info(ticker)` is async and returns a `SymbolInfo` from
`vfinance.models`, populated with DNSE/Entrade profiles for company stocks and
other instruments such as ETFs. It accepts `CODE`, `EXCHANGE:CODE`, or `CODE.VN`,
ignoring case and surrounding whitespace.
The `CODE.VN` form is supported for compatibility with yfinance inputs.
These forms cannot be combined: `EXCHANGE:CODE.VN` is invalid. Codes may contain
single dots between nonempty alphanumeric parts, such as `ABC.Z`; `ABC.Z.VN`
and `HOSE:ABC.Z` both identify `ABC.Z`. Repeated input suffixes, such as
`ABC.VN.VN`, are invalid. Other dotted endings, such
as `.US`, remain part of the code rather than being treated as country suffixes.
`vfinance.utils.normalize_ticker` exposes the same uppercase code extraction
for reuse. Prefixes are discarded rather than validated against the source;
the returned exchange is the uppercase reported listing venue.

```python
import asyncio

from vfinance.stocks import get_info


async def main() -> None:
    info = await get_info("HOSE:BID")
    if info is not None:
        print(info.symbol, info.exchange, info.name)


asyncio.run(main())
```

Import the model with `from vfinance.models import SymbolInfo`; it is not
re-exported from `vfinance.stocks` or the package root. Public APIs expose only
objects defined in their own module. Use normal dependency imports rather than
underscore aliases added solely to hide imports; only declared API exports are
subject to the no-re-export rule.

`vfinance.models.SymbolInfo` contains `exchange`, `symbol`, `name`, and `overview`.
Optional fields are `english_name`, `short_name`, `website`, `symbol_type`,
`index_code`, `industry`, `sub_industry`, `sector`, `industry_group`, and
`industry_group_slug`.
Lookup results uppercase `symbol_type` and `index_code`. The classification fields
contain the unchanged GICS labels and industry-group slug, not the source's separate
non-GICS industry fields. Missing or null optional values are `None`; supplied
empty strings remain empty. This response has no overview or website, so the
overview is empty and the website remains `None`.

`vfinance.models.StockQuote` contains a `datetime.datetime` timestamp, its
ISO 8601 `timestamp_str`, exchange, symbol, float-valued `market_price`, `open`,
`high`, and `low` prices, integer `volume`, and optional `close` and
`price_adjustment` floats. Its `corp_actions` tuple stores associated immutable
`CorpAction` objects and defaults to empty. Stock prices use VND per traded unit,
and stock volume counts traded units. Index quotes use points and the reported
index volume. All input fields except `close`, `corp_actions`,
and `price_adjustment` are required. Both optional prices default to `None`.
`timestamp_str` is derived automatically from `timestamp`,
using the fixed `YYYY-MM-DDTHH:MM:SS` layout and the original UTC offset, if present.
Clock fractional seconds are omitted; seconds or fractions in the UTC offset are
preserved. The original `timestamp` retains its precision and timezone information.
Omitting `close` leaves it as `None`, indicating trading is ongoing and the closing
price is not finalized. Like `SymbolInfo`, it is immutable. Import it from
`vfinance.models`, not the package root or an API module.

`vfinance.models.SectorVolatility` represents one sector's trading activity and
price returns. All stored fields are required. Its computed `timestamp_str`
uses the same timestamp formatting as `StockQuote`.

The business models inherit from Pydantic v2 `BaseModel`. Constructors use keyword
arguments and strict type validation; numeric strings and boolean volumes are
not accepted. Undeclared input fields are ignored and omitted from serialized
output. Non-finite numeric values are rejected with `pydantic.ValidationError`.
Source-specific parsing and normalization remain in the adapters; models do not
change text case or strip supplied whitespace.

Use `model_dump()` for Python dictionaries, `model_dump(mode="json")` for
JSON-compatible dictionaries, and `model_dump_json()` for JSON strings.
Date/time values are serialized in ISO format, and `None` becomes `null`.

```python
from vfinance.models import SymbolInfo

info = SymbolInfo(exchange="HOSE", symbol="FPT", name="FPT", overview="")
info_json = info.model_dump_json()
restored = SymbolInfo.model_validate_json(info_json)
```

`StockQuote.timestamp_str` and `SectorVolatility.timestamp_str` are computed
from `timestamp`; supplied input values are ignored. Normal dumps include it, so
`StockQuote.model_validate_json(quote.model_dump_json())` accepts a quote's JSON
and recomputes the field from the validated timestamp. Use
`quote.model_dump_json(round_trip=True)` to omit computed output fields.
For trusted updates, use `model_copy(update={...})` instead of
`dataclasses.replace`. Copy updates are not revalidated; use `model_validate`
or `model_validate_json` for untrusted input.

The private `vfinance._dnse.get_info` adapter fetches
`https://api.dnse.com.vn/market-api/tickers?symbol=<CODE>` and selects a matching
symbol from the JSON `data` list. It returns `None` for HTTP 404 or no match.
Malformed tickers raise `ValueError` (or `TypeError` for non-string input).
Other HTTP failures raise `RuntimeError`; normalization, JSON parsing, profile
validation, and transport exceptions propagate unchanged. The JSON uses
`gicsIndustryGroup` and `gicsIndustryGroupSlug` for the group fields.

`vfinance._dnse.get_info_multi(tickers, **kwargs)` uses the same profile parser for bulk
lookups. It skips malformed entries in the input list, normalizes and de-duplicates
symbols, and requests up to `batch_size` symbols per call, defaulting to 20.
Boolean, non-integer, and non-positive batch sizes also use 20.
Between batches it asynchronously
pauses for a uniformly random duration between `delay / 2` and `delay`, where
`delay` is the positive `delay_seconds_between_batch` option (default 0.5 seconds).
Boolean, nonnumeric, non-finite, and non-positive values use the default.
Missing symbols are omitted.
Results are always keyed by normalized uppercase bare ticker codes.
Each batch enables two retries for connection failures and HTTP 403/408, using
the HTTP helper's exponential backoff.
A final HTTP error stops further requests and returns the profiles already collected,
or `{}` when none have been collected. Network, decoding, and profile validation
exceptions propagate, as does cancellation.

Each bulk profile batch emits an INFO log through `vfinance._dnse` with its batch
number, elapsed seconds, and successful/error status. Successful batches also
report the number of matching profiles fetched in that batch and cumulative
fetched/total requested counts. The total uses normalized, de-duplicated symbols.
Timing includes fetching and parsing but excludes the pause between batches.

The public `vfinance.stocks.get_info` wrapper also returns `None` for ordinary
lookup errors, including non-string input, HTTP failures, and transport/parsing
failures, and logs the ticker, exception type and message, and original traceback
through the `vfinance.stocks` logger. It does not configure logging handlers.
Supplying the `raise_on_error` keyword, regardless of its value, re-raises the
original exception after logging it. Missing symbols still return `None`, and
cancellation always propagates without being logged as a lookup failure.
By default, `None` does not distinguish an unknown symbol from a failed lookup.
The public normalization utility raises
`ValueError` for malformed strings and `TypeError` for non-string inputs; it
does not check whether a symbol exists.

Successful profiles are cached in the internal `SYMBOL-INFO` domain using the
normalized bare symbol as the key and a TTL of 86400 seconds (24 hours).
Equivalent ticker formats share a cached profile, and only cache misses reach
the adapter. Missing symbols and failed lookups are not cached, so they can be
retried immediately.

`vfinance.stocks.get_info_multi(tickers)` shares this per-symbol cache and TTL
with `get_info`. It requires a list, skips invalid entries, normalizes and
de-duplicates valid tickers, and passes only cache misses to
`vfinance._dnse.get_info_multi`. Each returned profile is cached individually;
cache hits retain their original expiry. The result is a new dictionary keyed
by uppercase bare ticker codes by default, merging cached and fetched profiles.
Supplying `include_exchange_prefix`, regardless of its value, changes the keys
to `EXCHANGE:CODE` using each profile's reported exchange. Both formats share
the same bare-code cache keys and expiry; profile values remain unchanged.
Missing profiles are omitted rather than negatively cached.

Adapter partial results are merged and cached normally. If input processing or
the adapter raises an exception, the public wrapper logs it and returns `{}`,
even when some requested profiles were already cached. Supplying
`raise_on_error`, regardless of its value, re-raises the original exception;
cancellation propagates without failure logging. Other public kwargs are ignored.

Fetching uses the standard-library HTTP helper and offloads network operations
from the event loop. No browser installation is needed. Symbol API tests use
synthetic JSON and mocked transports, not live requests.

## Stock quotes

`vfinance.stocks.get_quote(ticker)` is async and returns the latest available
trading-period `StockQuote`, or `None` when a quote is unavailable. It accepts
the same ticker formats and `raise_on_error` option as `get_info`, including
presence-based exception propagation regardless of the option's value.
Lookup failures are logged with ticker context and the original traceback;
cancellation propagates without failure logging.

```python
import asyncio

from vfinance import stocks


async def main():
    quote = await stocks.get_quote("FPT")
    if quote is not None:
        print(quote.model_dump_json())


asyncio.run(main())
```

Successful quotes are cached in `STOCK-QUOTE`, keyed by the normalized symbol,
for 300 seconds (5 minutes). Missing quotes and failures are not cached.
Equivalent ticker formats share the same cached quote without renewing its TTL.

## Private quote lookup

`vfinance._dnse.get_quote` aggregates the latest available period's one-minute bars.
It normalizes the ticker and requests
`/chart-api/v2/ohlcs/stock?symbol=<CODE>&resolution=1&from=<START>&to=<END>`,
starting at midnight today in Asia/Ho_Chi_Minh (UTC+7) and ending at the current
time. Both bounds are Unix seconds. Empty arrays move the end to `nextTime`
and move the start backward in whole-day steps until the range is valid.
The search includes today and at most 14 previous calendar days; older cursors
return `None` without requesting an out-of-range day.
This matters on weekends and holidays: DNSE returns null arrays for reversed
ranges, which otherwise look like invalid-symbol responses.

The last `t` sets the timestamp, the first `o` sets the opening price, the maximum
`h` and minimum `l` set the high and low, and the sum of `v` sets total volume.
The last `c` sets both `close` and `market_price`. If it is null, `close` remains
`None` and `market_price` uses the last `o` instead.
Timestamps become timezone-aware UTC+7 datetimes, and prices are multiplied by
1000 to convert the response's thousands of VND to VND. Every volume entry must
represent whole traded units; zero prices remain zero.
`get_info` supplies the authoritative listing exchange, rather than trusting a
ticker prefix, and is fetched only after quote data is available.

HTTP 404, JSON that is not an object or lacks any of `t`, `o`, `h`, `l`, or `c`,
all-null arrays, exhausted history (`nextTime=0` or the 14-day limit), and an
unavailable listing profile return `None`. This does not depend on specific
error status/code/message fields. A usable quote also requires the `v` array.
Other HTTP failures, malformed quote data, transport errors, and cancellation
propagate. An empty response whose `nextTime` does not move backward is rejected
instead of looping indefinitely. Tests use a controlled market clock and
synthetic responses.

`vfinance._dnse.get_index_quote(index)` uses the same candle validation,
aggregation, and 14-day lookback through `/chart-api/v2/ohlcs/index`. It accepts
`VN30`, `VN100`, `VNINDEX`, `HNX`, `HNX30`, and `UPCOM`, ignoring case and
surrounding whitespace. Unsupported or non-string input returns `None` without
HTTP requests. It returns `StockQuote` with prices in index points, without the
stock price multiplier or a company-profile lookup. The exchange is `HOSE` for
the VN indices, `HNX` for HNX/HNX30, and `UPCOM` for UPCOM. Corporate actions and
price adjustments retain their empty/`None` defaults.

## Stock history

`vfinance.stocks.get_history(ticker, num_days=30)` returns the available daily
quotes within the preceding calendar-day window ending at Asia/Ho_Chi_Minh
midnight today. The start is inclusive and today's midnight is exclusive.
Non-positive counts use 30 days; requests are limited to the last five calendar
years. Results are ordered oldest to newest. An empty list means there are no
available quotes in the selected window; `None` means an unavailable symbol or
an ordinary lookup failure.

The wrapper uses the same presence-based `raise_on_error`, detailed failure
logging, ignored extra keywords, and cancellation behavior as the other stock
APIs. Returned lists are independent of the cached list; their quote objects
remain immutable.

```python
import asyncio

from vfinance import stocks


async def main():
    history = await stocks.get_history("FPT", num_days=30)
    if history is not None:
        for quote in history:
            print(quote.timestamp_str, quote.close, quote.volume)


asyncio.run(main())
```

The normalized ticker identifies a shared five-calendar-year dataset in
`STOCK-HISTORY`, reused for 604800 seconds (7 days). Leap-day lookbacks use
February 28 when the target year has no February 29. Different `num_days` values
filter the same cached dataset rather than fetching or retaining separate
partial histories. Empty datasets are cached; unavailable symbols and lookup
errors are not. Reads do not renew expiry.

All per-symbol corporate actions are independently cached in
`CORP-ACTIONS-HISTORY`, keyed by the same normalized ticker for 604800 seconds.
Empty action histories are cached, but lookup and calculation failures do not
populate this cache. Each call filters actions to the same calendar window as
quotes and retains only `DIVIDEND`, `BONUS_SHARES`, `STOCK_DIVIDEND`, and
`ISSUE_SHARES`. Match ex-rights dates and quote dates in Asia/Ho_Chi_Minh,
interpreting timezone-naive action dates as market dates without changing the
original action objects.
Same-day actions with equal `action_type`, `amount`, and `ratio` are
deduplicated, retaining the first matching action regardless of title or other
metadata. Distinct matching actions are retained in `StockQuote.corp_actions`,
including multiple actions on one date. Deduplication happens only while
enriching quotes; the cached corporate-action dataset is unchanged.
Cached quote objects and OHLC values are also unchanged.

The previous close is the preceding available daily quote's actual `close`,
including a quote before the requested window when present in the shared
history. If there is no preceding quote or its close is `None`, attach the
actions but leave `price_adjustment=None`. Otherwise, with previous close P,
calculate an independent adjusted price for each action:

- Cash dividend: `P - amount`.
- Bonus shares or stock dividend: `P / (1 + ratio)`.
- Share issuance: `(P + ratio * amount) / (1 + ratio)`.

Each delta is P minus that action's adjusted price. The final reference price is
`P - sum(all deltas)`, not a compounded or combined-ratio adjustment. It does
not replace any OHLC field. Invalid or non-finite adjustments follow the normal
history error policy.

The calendar window is evaluated on every call, but newly completed sessions
can be absent until the seven-day cache expires. The private adapter is queried
again after expiry rather than at every market midnight.

## Private daily history lookup

`vfinance._dnse.get_history(ticker, num_days=30)` requests daily bars with
`resolution=1D` from the chart endpoint. The window ends at midnight today in
Asia/Ho_Chi_Minh and starts `num_days` calendar days earlier. Non-positive
integers use 30 days; booleans and non-integer counts raise `TypeError`.
The window counts calendar days, not trading sessions, so weekends and holidays
can leave fewer daily bars than the requested number of days.

Each aligned `t`, `o`, `h`, `l`, `c`, and `v` row becomes a `StockQuote` in response
order. Timestamps retain the market timezone, prices are converted to VND, and
volume must represent whole traded units. Each day's close is also its
`market_price`; a null close remains `None` and uses that same day's open for
`market_price`. All daily bars are validated before one `get_info` lookup supplies
the authoritative exchange for the result.

Empty arrays return `[]` without a profile lookup. HTTP 404, missing required
fields, all-null arrays, or an unavailable listing profile return `None`.
Other HTTP failures, malformed JSON or daily bars, transport errors, and
cancellation propagate as in the private quote adapter.

## Index quotes

`vfinance.indices.get_index_quote(index)` delegates to
`vfinance._dnse.get_index_quote` for `VN30`, `VN100`, `VNINDEX`, `HNX`, `HNX30`,
and `UPCOM`. Successful immutable quotes are cached in `INDEX-QUOTE` for 300
seconds (5 minutes), keyed by the stripped uppercase index code. Reads do not
renew expiry. Prices remain in index points, not VND; this cache is separate
from stock quotes and index membership.

Unsupported indices and unavailable quotes return `None` and are not cached.
Non-string input and lookup exceptions are logged with the original input,
exception type/message, and traceback. They return `None` unless
`raise_on_error` is supplied, regardless of its value, in which case the original
exception is re-raised. Other keywords are ignored. Cancellation propagates
without failure logging or caching.

## Index history

`vfinance.indices.get_index_history(index, num_days=30)` shares a five-calendar-year
dataset per stripped uppercase index code in `INDEX-HISTORY` for 604800 seconds
(7 days), including empty datasets. Every call returns a new list ordered oldest
to newest, filtered to an inclusive start and an exclusive Asia/Ho_Chi_Minh
midnight today. Non-positive counts use 30 days; booleans and non-integers are
rejected. Stock and index history use `utils._get_history_window` for the same
five-year lower bound, including the February 28 fallback on leap-day lookbacks.

Cache reads do not renew expiry, and crossing market midnight does not invalidate
the dataset. Newly completed sessions can remain absent until expiry. Missing
history and failures are not cached. Input and lookup exceptions are logged with
the original index, requested day count, exception type/message, and traceback.
They return `None` unless `raise_on_error` is supplied, regardless of its value;
other keywords are ignored. Cancellation propagates without failure logging.

`vfinance._dnse.get_index_history(index, num_days=30)` requests
`/chart-api/v2/ohlcs/index` with `resolution=1D`. It accepts `VN30`, `VN100`,
`VNINDEX`, `HNX`, `HNX30`, and `UPCOM`, ignoring case and surrounding whitespace.
Invalid indices return `None` before validating the day count or making requests.
For supported indices, the requested calendar-day window and count validation
match the private stock-history adapter; the private lookup has no five-year cap.

The adapters share daily-bar validation and parsing, but index values remain in
points rather than being multiplied by 1000. The private index adapter retains
response order, resolves exchanges from the supported-index mapping, and makes
no company-profile or corporate-action requests. A null close uses the same
day's open for `market_price`; corporate actions and price adjustments retain
their empty/`None` defaults. Empty arrays return `[]`; HTTP 404, missing required
fields, and all-null arrays return `None`. Other failures propagate as in the
private stock-history adapter.

## Index and exchange membership

`vfinance.indices.get_index_members(index_code)` delegates to
`vfinance._dnse.get_index_members`. Supported codes are `VN30`, `VN100`, `HNX30`,
`VNIndex`, `HOSE`, `HNX`, and `UPCOM`, ignoring case and surrounding whitespace.
The adapter requests `/chart-api/symbols?type=<CODE>` and returns the supplied
symbols in response order without filtering.

The public wrapper normalizes each returned symbol with `utils.normalize_ticker`
before caching it. Cached members contain uppercase bare ticker codes, such as
`["BID", "CTG"]`. Internal dots, reported order, and duplicates are preserved.

Supplying `include_exchange_prefix`, regardless of its value, returns
`EXCHANGE:CODE` symbols. `VN30`, `VN100`, `VNIndex`, and `HOSE` use `HOSE`;
`HNX30` and `HNX` use `HNX`; `UPCOM` uses `UPCOM`.

Non-empty lists are cached in `INDEX-MEMBERS`, keyed by the stripped uppercase
index code. `VN30`, `VN100`, and `HNX30` use 604800 seconds (7 days); the other
supported lists use 86400 seconds (24 hours). Reads do not renew expiry, and
every public call returns a fresh list to protect cached membership from mutation.
Both output formats share the same cached members; formatting does not alter
the cached list or its expiry.

The adapter returns `[]` for unsupported codes, empty membership, and
transport/HTTP/decoding errors. Empty results are not cached, so failures can be
retried immediately. Wrapper errors, including non-string input and malformed
member tickers, are logged with the original index code and traceback and return
`[]` unless the presence-based `raise_on_error` keyword is supplied. Other keywords are ignored,
and cancellation propagates without failure logging, as in `vfinance.stocks`.
The option does not turn the adapter's empty results into exceptions.

## Sector membership

The bundled `resources/dnse_gics_sectors.json` contains `desc`, `timestamp`, and
`data`. The updater records each write's timestamp in ISO format with the
Asia/Ho_Chi_Minh offset (`+07:00`) and keeps the mapping's keys sorted under `data`.

Package initialization loads only `data` into `vfinance._dnse.DNSE_GICS_SECTORS`,
mapping industry-group labels to DNSE slugs. Missing, unreadable, invalid JSON,
or missing/invalid `data` produces an empty dict instead of preventing imports.

Public sector lookups are defined in `vfinance.sectors`, not re-exported from
`vfinance.indices`.

`vfinance.sectors.get_sector_list()` returns a fresh slug-to-name dictionary
from this mapping without HTTP requests or additional caching. Labels are
preserved, and an empty mapping yields `{}`. Mutating the result does not
change the shared definitions or later lookups.

`vfinance._dnse.get_sector_members(sector_slug)` accepts only slugs from that
mapping, ignoring input case and surrounding whitespace. It requests
`/market-api/gics/sectors/<SLUG>` and returns the reported `symbols` in response
order. Unsupported inputs, unavailable mappings, HTTP/transport/decoding errors,
and invalid symbol lists return `[]`; cancellation propagates unchanged.

`vfinance.sectors.get_sector_members(sector)` first tries the sanitized uppercase
industry-group name, then a lowercase hyphen-separated slug. ASCII and Unicode
punctuation become word separators, repeated whitespace is collapsed, and
Vietnamese accents are retained. The resolved slug is passed to the private
sector adapter. Returned symbols are normalized to the same uppercase bare
ticker-code format as public index membership before caching.

Non-empty results are cached in `SECTOR-MEMBERS` for 604800 seconds (7 days),
keyed by the resolved slug so name and slug variants share membership. Every call
returns a fresh list; empty results and failures are not cached. Wrapper logging
uses `vfinance.sectors`. Ignored keywords, presence-based `raise_on_error`, and
cancellation follow the public index-membership API.

## Sector snapshots

`vfinance.sectors.get_all_sector_snapshots(**kwargs)` retrieves the market-wide
dataset through `vfinance._dnse.get_all_sector_snapshots`. Successful results,
including empty dictionaries, are cached in `SECTOR-SNAPSHOTS` under `ALL` for
900 seconds (15 minutes). The adapter result is copied before caching.
Nonempty bulk results return the cached dictionary of immutable
`models.SectorVolatility` objects directly; callers must copy the mapping
before changing its entries. Empty results return `{}`. Reads do not renew
expiry.

`vfinance.sectors.get_sector_snapshot(sector, **kwargs)` uses the same
name/slug resolver as sector membership. Unsupported names/slugs and unavailable
definitions return `None` without retrieving snapshots. Supported inputs
delegate to the public bulk lookup and select the normalized slug from that
shared dataset; a missing entry returns `None`.

Bulk lookup failures are logged once through `vfinance.sectors` and return `{}`
unless `raise_on_error` is present, regardless of its value, in which case the
original exception propagates. The single-sector lookup logs its input failures
and returns `None` by default, while leaving lookup failure handling to the bulk
API. Errors are not cached, other keywords are ignored, and cancellation
propagates without failure logging.

`vfinance._dnse.get_all_sector_snapshots(**kwargs)` retrieves one all-sector
snapshot and returns immutable `models.SectorVolatility` objects keyed by sector
slug. All keywords are ignored. A valid empty sector list returns `{}`; this
private adapter has no cache.

`vfinance._dnse_mqtt` connects anonymously to
`wss://datafeed.dnse.com.vn/wss`, subscribes to `stats/sector/volatility`, and
decodes the type-730 Protobuf envelope. Each sector's own timestamp is converted
to Asia/Ho_Chi_Minh, rather than replaced with retrieval time or the enclosing
list's timestamp.

The adapter matches returns by their period keys, not array positions. It
requires `1d`, `7d`, `1m`, `3m`, `6m`, `1y`, `3y`, and `5y`; additional periods
are ignored. Returns remain percentage points, so 2.44 means 2.44%. Volume is
multiplied by 10 into shares, market capitalization remains unchanged in VND,
and gross traded value is multiplied by 1,000,000,000 into VND. No extra rounding
is applied. These activity snapshots do not establish sector index levels or
OHLC history.

Each lookup owns a Paho MQTT client and its TLS/WebSocket connection. Blocking
connection and receive work runs through `asyncio.to_thread`, so ordinary
`asyncio.run` works on Windows without replacing the caller's event-loop policy.
A 20-second monotonic receive deadline bounds polling. Cancellation signals the
worker to stop; any in-flight blocking operation must return before the worker
can disconnect and close its socket. Connection, subscription, decoding, and
validation failures propagate without logging or fallback data. Missing names,
slugs, timestamps, required periods, duplicate slugs, and malformed period
mappings are rejected; model validation rejects non-finite normalized values.

## Corporate actions

`vfinance.events.get_upcoming_corp_actions(**kwargs)` retrieves one market-wide
dataset through `vfinance._dnse.get_upcoming_corp_actions`. Successful results,
including empty lists, are cached in `CORP-ACTIONS` under `UPCOMING` for
86400 seconds (24 hours). Reads do not renew expiry. The cached list is copied
from the adapter result, and every public return is a fresh list of immutable
`models.CorpAction` objects.

`filter_symbol` is normalized with `utils.normalize_ticker` and compared by
bare CODE. `filter_action_type` matches canonical action codes without case
sensitivity or surrounding whitespace; unsupported codes match nothing. Both
filters must match when combined. Validate supplied filters as strings before
lookup, and filter after retrieving the shared dataset rather than caching a
filtered subset. Canonical string constants such as `utils.DIVIDEND` and
`utils.BONUS_SHARES` are public and remain ordinary strings. Their shared
`utils.CorpActionType` literal alias types `models.CorpAction.action_type` and
the adapter mapping values. Model validation rejects unsupported or noncanonical
codes; `filter_action_type` still accepts arbitrary strings for case-insensitive
matching. The DNSE adapter keeps its human-readable
label-to-code mapping private in `_dnse._CORP_ACTION_TYPES`, referencing these
constants and falling back to `utils.OTHER`.

The private adapter fetches 100-row pages from the anonymous corporate-action
feed until an empty page, preserving first-seen order and deduplicating by event
ID rather than trusting totals. Repeated pages without progress raise an error.
Listing exchanges come from the bulk symbol-profile lookup. Its private
`delay_seconds_between_batch` option controls randomized pauses between pages
and profile batches; the public wrapper does not expose transport options.
Missing scheduled action dates become `None`, and empty announcement URLs
remain empty strings. Cash dividends and subscription prices are VND per share,
stored in `amount` for `DIVIDEND` and `ISSUE_SHARES`, respectively. Issuance
prices must follow the price label, so a cash dividend from a combined
announcement is not mistaken for the subscription price. DNSE numeric text has
no thousands separators: both `,` and `.` are decimal separators for amounts
and share ratios. For example, `226.9` and `226,9` both mean 226.9 VND per share,
while `13,500` means 13.5 VND per share. Missing or invalid issuance prices raise
an error. Share ratios divide new or offered shares by existing shares.
For `BONUS_SHARES`, `STOCK_DIVIDEND`, and `ISSUE_SHARES`, an announcement
without a share-ratio label uses `0.01` (1%). A stated but unparseable ratio
still raises an error.

`vfinance._dnse.get_corp_actions_history(ticker, **kwargs)` retrieves all
available per-symbol history from `/senses-api/corporate-actions/history`,
including all action types by default. Its optional `filter_action_types`
accepts a nonempty list of strings and matches action codes without case
sensitivity or surrounding whitespace. Omitted, empty, non-list, or mixed-type
filters include all action types; unsupported codes in a valid list match no
actions. It normalizes and checks returned symbols, shares the upcoming
adapter's pagination, event-ID deduplication and repeated-page guard, and applies the same
`delay_seconds_between_batch` validation and randomized inter-page pauses.
It does not rely on page totals, short pages, or source ordering. Resolve the
listing exchange once after finding relevant entries, and return actions sorted
by ex-rights date ascending. Empty or entirely irrelevant history returns `[]`
without a profile request; an unavailable required profile raises an error.

Both adapters classify labels without case sensitivity. Financial parsing tries
the action-specific `titleEvent` and `note` text before the shared article
`title`, while retaining the original title on the model. Share ratios support
both existing:new notation and percentages, converting percentages to new shares
per existing share. Prefer action-specific financial details over ratios from
shared multi-action articles. Transport, data, and cancellation errors propagate
from the private history adapter without partial results.

Failures in the public upcoming-actions wrapper are not cached. They are logged
through `vfinance.events`, including filter context, exception type/message, and
the original traceback, and return
`[]` unless the presence-based `raise_on_error` keyword is supplied.
Other keywords are ignored, and cancellation propagates without failure logging.

## Internal cache

`vfinance._cache` holds a process-wide dictionary of named `Cache` instances.
Each instance represents one domain backed by a cachetools `LRUCache`, counting
entries rather than bytes. Module-level `create_domain`, `delete_domain`, `set`,
`get`, and `delete` manage this registry and dispatch to the registered instance.
Domain names and keys are used unchanged. Creating a domain defaults to 1000
entries; non-positive or non-integer sizes, including booleans, use 1000.

cachetools exposes a [read-only maximum size](https://cachetools.readthedocs.io/en/stable/#cachetools.Cache.maxsize).
Creating an existing domain does nothing: its values and limit are retained.
Delete and recreate the domain to change its capacity, discarding its old values.
Deleting missing domains or keys is harmless.

```python
import vfinance._cache as cache

cache.create_domain("symbol-info", max_size=1000)
cache.set("symbol-info", "FPT", {"name": "CTCP FPT"}, ttl=300)
info = cache.get("symbol-info", "FPT")
cache.delete("symbol-info", "FPT")
cache.delete_domain("symbol-info")
```

Module-level `set` creates missing domains, including when its value is `None`;
`None` removes the key instead of being cached. Every write wraps the value in a new
`CacheEntry` and restarts its TTL, even if the key and value are unchanged.
Positive integer TTLs are seconds measured with a monotonic clock. Non-positive
or non-integer TTLs, including booleans, disable expiry. Unrepresentably large
positive TTLs use an infinite deadline.

`get` returns the original value or `None` for a missing domain/key or expired
entry. An expired entry is removed when read; there is no background expiry
sweep. Successful reads update LRU order without extending the TTL. A full
domain evicts its least recently used entry.

Module functions share named domains across all callers in the same process.
For independent storage outside the registry, construct `Cache(max_size=...)`
directly. Its `set(key, value, ttl=0)`, `get(key)`, and `delete(key)` methods do not
take a domain name.

A registry lock protects domain lifecycle and lookup, and a per-instance lock
protects each domain's cache operations across threads. Returned values are
references and are not protected against external mutation. Cache classes and
functions remain internal and are not re-exported from the package root.
Cache tests isolate the module registry and use a controlled clock rather than
sleeping.

## HTTP utilities

Private helpers in `vfinance._utils` return `HttpResponse` objects.
CloudScraper and Playwright client types are imported only for type checking.
Public data APIs use the standard-library helper and require neither optional
client. The other helpers still use caller-owned scraper or browser objects.

`fetch_url_async(url, **kwargs)` uses only standard-library HTTP operations:
it copies `headers` into a GET request and accepts a socket `timeout` in seconds
(30 by default; invalid values fall back to 30). HTTP(S) redirects are followed unless
`allow_redirects=False`, which returns an absolute pending `redirect_url`.
Unsupported kwargs are ignored. Fetching, decoding, and response cleanup run
in a worker thread; cancellation does not stop that blocking worker.

The `retries` option is the number of additional attempts, defaulting to 0.
Boolean, non-integer, and negative values also use 0; `retries=2` allows one
initial request and two retries. Connection failures (`urllib.error.URLError`,
`ConnectionError`, and `TimeoutError`) and HTTP 403/408 trigger retries with
non-blocking waits of 1, 2, 4, ... seconds. The socket timeout applies per attempt.
Every response is closed before retrying. Exhausted HTTP retries return the
last response; exhausted connection retries raise the last exception. Other
HTTP statuses and decoding failures are not retried. Cancellation during
backoff propagates immediately without starting another request.

The standard-library helper decodes gzip/deflate content and the declared
charset, falling back to UTF-8 for missing or unknown charsets and replacing
undecodable characters. Unsupported content encodings raise `ValueError`.
It accepts only HTTP(S) URLs and does not render JavaScript.

The Playwright helper accepts a `Browser` from the async API and returns the rendered
DOM after navigation (`load` by default), rather than the raw response body.
It creates and closes an isolated context/page for each call, leaving the
caller's browser open. Its `timeout` is in milliseconds (30,000 by default;
0 disables it); supported context and navigation options are copied explicitly.
All helpers return ordinary HTTP error statuses and propagate request,
navigation, and content-reading exceptions to the awaiting caller.

**WebKit is the default browser for Playwright-based fetching.** Launch it with
`await playwright.webkit.launch(headless=True)` inside
`async with async_playwright() as playwright`, then pass it to
`fetch_url_playwright_async`. The helper itself remains browser-agnostic and does
not launch a browser; the caller is responsible for closing its browser.

For real browser use, install WebKit after syncing dependencies:

```sh
uv run --locked playwright install webkit
```

On Linux, including Docker builds, also install WebKit's system dependencies:

```sh
uv run --locked playwright install --with-deps webkit
```

The unit tests mock browser APIs and do not require browser downloads.

## Dependency management

Use `uv add <package>` for runtime dependencies and `uv add --dev <package>` for
development tools. Use `uv add --optional <extra> <package>` for optional
runtime dependencies. Use `uv remove <package>` or `uv remove --dev <package>`
to remove them. uv updates `pyproject.toml`, `uv.lock`, and the environment together.

Keep an explicit upper bound on each direct dependency; raise it deliberately
when adopting a new major version. For example, use
`uv add --dev "pytest>=9.2.0,<10"` to keep pytest below version 10.
Pre-1.0 development tools use `<1`; the build backend retains its narrower range.

Set runtime dependency minimums to `major.minor.0`, for example
`cloudscraper>=1.2.0,<2`. For `0.0.x` versions, use the specific patch minimum
(for example `>=0.0.5`), not `>=0.0.0`. This minimum-version rule does not apply
to the build backend or the `dev` dependency group.

To update locked dependencies within the declared version ranges:

```sh
uv lock --upgrade
uv sync --locked
```

Commit `pyproject.toml` and `uv.lock` together when changing dependencies.
Generate committed lockfiles against public PyPI with
`uv lock --default-index https://pypi.org/simple`. An alternate local index
recorded in the lockfile will fail CI unless it is also configured in the project.
Use `--locked` for routine development and CI so stale lockfiles fail rather
than being silently rewritten.

## Build and publish

The version has a single source: `project.version` in `pyproject.toml`.
`vfinance.__version__` reads the installed package metadata.
Before a release, update the version using uv:

```sh
uv version --bump patch
```

Replace `patch` with `minor` or `major` as appropriate; add `--dry-run` to preview
the change. Commit the updated `pyproject.toml` and `uv.lock`.
Keep the license-file paths aligned with `LICENSE.md`.
Build into an empty `dist` directory so old releases are not accidentally uploaded:

```sh
uv build --no-sources
uv publish --dry-run --index testpypi
```

This creates a wheel and a source distribution under `dist`. `--no-sources`
ensures the build does not depend on local dependency-source overrides.
The publishing dry run checks the files and target without uploading; it does
not verify credentials or guarantee that an index will accept the release.

When ready, confirm ownership or availability of the `vfinance` name on each
index. Set `UV_PUBLISH_TOKEN` in your current shell to a **TestPyPI API token**,
then upload to the explicitly configured TestPyPI index:

```sh
uv publish --index testpypi
```

After reviewing that release, replace `UV_PUBLISH_TOKEN` with a **PyPI API token**
and publish to PyPI:

```sh
uv publish --dry-run
uv publish
```

Both upload commands use the artifacts in `dist`. TestPyPI is an explicit index:
it is not used to resolve project dependencies. Never commit tokens or store them
in `pyproject.toml` or `uv.lock`.

### Automated releases

[The release workflow](../.github/workflows/release.yaml) runs when a PR from
another branch **in this repository** into `release` is closed **and merged**.
Closing an unmerged PR or merging a PR directly from a fork does not publish.
Use same-repository release PRs, such as `dev` -> `release`; GitHub gives fork
PR workflows a read-only token that cannot push release metadata.
The workflow:

1. Pins the merged PR's commit SHA and calls the reusable CI workflow for the
   full test matrix and distribution checks.
2. Runs semantic release in dry-run mode to calculate the version and notes.
   It rejects versions already recorded in the changelog, updates it, and runs
   `uv version "$VERSION" --no-sync` to update `pyproject.toml` and `uv.lock`,
   and commits the metadata to `release`, producing commit **C**.
3. Creates the GitHub release at C using the planned version and generated
   release notes.
4. Checks out C, builds the wheel and source distribution with
   `uv build --no-sources`, and publishes them to PyPI through OIDC in the
   `pypi` environment. This is the only job with `id-token: write`; CI is not
   repeated after the metadata-only commit.
5. Creates or reuses the open `release` -> `main` PR after the GitHub release
   succeeds, independently of PyPI publication. This PR follows the current
   `release` branch, which may advance beyond C; the published tag and
   distributions remain pinned to C.

Metadata is pushed with a normal, non-forced Git push.
Release messages and an optional `#!VERSION` directive can be supplied in
`.semrelease/this_release`. The dry-run action generates the release notes used
for both the changelog and publication; the workflow does not parse the message
file. The file is cleared in C, so no later cleanup commit can discard newly
added release messages. Comment-only metadata keeps the action's commit-history
fallback during the dry run.

Only the changelog is updated among Markdown files. Version labels in other
documents are left unchanged.

Before the first automated publication:

1. Create the GitHub environment **`pypi`**, preferably with required reviewers
   and a deployment policy restricted to `release`.
2. Configure a PyPI [Trusted Publisher](https://docs.pypi.org/trusted-publishers/adding-a-publisher/)
   with owner **`btnguyen2k`**, repository **`vfinance`**, workflow filename
   **`release.yaml`**, and environment **`pypi`**. If the PyPI project does not
   exist, configure a [pending publisher](https://docs.pypi.org/trusted-publishers/creating-a-project-through-oidc/)
   for project name **`vfinance`** instead. A pending publisher does not reserve
   the name before its first upload.
3. Allow the workflow's `GITHUB_TOKEN` to push metadata commits to `release`
   under the repository's branch protection rules, and enable **Allow GitHub
   Actions to create and approve pull requests** in the Actions settings.

No PyPI API token is needed for automated releases. A PR created with
`GITHUB_TOKEN` does not automatically trigger PR CI; handle those checks
separately if `main` requires them.

A failed PyPI publication does not roll back the GitHub release or metadata
commit. Inspect the published state before retrying; versions already recorded
in the changelog are intentionally rejected during preparation.
