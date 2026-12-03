# Public market-data API research

Research dates: **2026-11-30** for the initial corporate-action investigation and
**2026-12-02** for the extended VNDIRECT/DNSE investigation, live probes, and
new-listing/IPO follow-up; **2026-12-03** for index quotes/history and
sector-series feasibility, including the heatmap's anonymous sector snapshot feed.

This document records provider capabilities, observed behavior, limitations, and
integration proposals. It is not a list of implemented or unimplemented public
vfinance functions.

VNDIRECT offers useful anonymous corporate-event, financial, price-history, and
trading-flow endpoints. DNSE's anonymous website APIs provide per-symbol
corporate-action history and a market-wide current/upcoming feed. Its website
GraphQL supports batched stock snapshots, depth, and index snapshots, but requires
session-aware handling and field-specific units. Its index chart route supplies
minute and daily bars. The heatmap's anonymous MQTT feed supplies sector activity
snapshots and period returns, but no native sector index level or OHLC history
was verified for slugs such as `ngan-hang`. DNSE OpenAPI is a separate, documented
service whose production responses were not verified here.

DNSE and VNDIRECT also expose listing-date metadata. HNX's public auction
calendar distinguishes SOE IPO auctions from divestments and other public
offerings; these are different datasets from new listings.

## Dividend and corporate-action history

The initial findings below are from **2026-11-30**. The extended investigation
later in this document adds coverage, pagination, date, and unit checks, including
the **2026-12-02** discovery of DNSE's anonymous corporate-action history route.

### Recommendation

Evaluate DNSE's anonymous `/senses-api/corporate-actions/history` alongside
VNDIRECT before finalizing the event-history source. The inspected DNSE FPT
history reached 2007, whereas the inspected dated VNDIRECT sample reached 2022;
this does not establish complete or interchangeable coverage. VNDIRECT remains
useful for the structured cash amounts and share ratios already verified. Use
VSDC or issuer announcements to verify amounts, entitlement ratios, and missing
dates.

Do not infer corporate actions from price-history gaps, and do not describe the
result as a complete ledger of dividends actually paid. Source coverage,
scheduled payments, and confirmed execution are separate concerns.

### Sources investigated

| Source                                                                                                                   | Findings                                                                                                                                                                                                                       | Recommended role                                                                                     |
|--------------------------------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------|
| [VNDIRECT events API](https://api-finfo.vndirect.com.vn/v4/events?size=100&sort=effectiveDate:desc&q=code:FPT~locale:VN) | Unauthenticated HTTP 200 responses returned cash dividends, stock dividends, bonus shares, issuance, meetings, and listing changes. Ticker, locale, type, date filters, and pagination were verified.                          | Structured-data candidate, with explicit coverage limitations.                                       |
| [DNSE website corporate-action history][dnse-website-corporate-history]                                                  | Anonymous `GET /senses-api/corporate-actions/history` supports `symbol`, `page`, and `page_size`. FPT reported 72 events, with inspected records back to 2007; VNM filtering and an empty missing-symbol result were verified. | Additional historical-data candidate; coverage and normalization need comparison with VNDIRECT.      |
| [DNSE website current/upcoming actions][dnse-website-corporate-actions]                                                  | Anonymous market-wide feed supports `page` and `page_size`; tested company/type filters were ignored. Small pages overlapped, and `total` differed from the returned count.                                                    | Fetch a sufficiently large page and filter locally; do not assume reliable totals or disjoint pages. |
| [DNSE OpenAPI corporate actions](https://developers.dnse.com.vn/docs/dnse/get-corporate-actions/)                        | The separate documented `GET /market/corporate-actions` feed excludes past events. This restriction does not describe the anonymous website history route.                                                                     | Documented upcoming/current feed; production response not verified.                                  |
| [SSI corporate actions](https://developers.ssi.com.vn/docs/api-reference/data-corporateActions)                          | Documents historical retrieval, pagination, and date windows of at most five days. Requires a Bearer token with `data:corporateActions:get`; an unauthenticated request returned HTTP 401.                                     | Optional authenticated provider. Historical responses were not verified with credentials.            |
| [VSDC announcements](https://vsdc.vn/vi/ad/202790)                                                                       | Official announcements provide record dates, payment dates, cash amounts, and entitlement ratios. The inspected source is HTML, not a simple history JSON feed.                                                                | Authoritative verification and enrichment.                                                           |
| [TCBS legacy dividend endpoint](https://apipubaws.tcbs.com.vn/tcanalysis/v1/ticker/FPT/dividend)                         | Returned a Cloudflare HTTP 403 in the research environment.                                                                                                                                                                    | Not a reliable default based on this investigation.                                                  |

VNDIRECT responses were checked for FPT, VNM, SHS, QNS, and VND. These samples do
not establish complete market-wide coverage or a permanent API contract.
The SSI and TCBS requests in this section were not repeated on 2026-12-02.

### Verified VNDIRECT request

```text
https://api-finfo.vndirect.com.vn/v4/events?size=100&page=1&sort=effectiveDate:desc&q=code:FPT~locale:VN
```

Verified query components:

- `code:FPT`: ticker filter.
- `locale:VN`: Vietnamese records, avoiding Vietnamese/English duplicates.
- `page=1`, `page=2`, and `size`: pagination. Page 2 returned distinct records.
- `sort=effectiveDate:desc`: descending effective-date order.
- `type:DIVIDEND`: cash-dividend filter.
- `effectiveDate:gte:2025-01-01~effectiveDate:lte:2025-12-31`: date-range filter.

Combine query predicates with `~`. Build requests with proper URL encoding rather
than interpolating unchecked user input.

Observed event codes, including aliases checked again on 2026-12-02:

| Code                     | Observed meaning                                                                              |
|--------------------------|-----------------------------------------------------------------------------------------------|
| `DIVIDEND`               | Cash dividend.                                                                                |
| `STOCKDIV`               | Stock dividend.                                                                               |
| `KINDDIV`                | Bonus shares.                                                                                 |
| `ISSUE`                  | Share issuance; classify as a rights issue only when the details support that interpretation. |
| `MEETING`                | Shareholder meeting.                                                                          |
| `meetingRight`           | Meeting entitlement/record-date announcement.                                                 |
| `LISTED`                 | Listing/trading changes, including additional shares; not necessarily a new company listing.  |
| `updateListed`           | Additional listing announcement.                                                              |
| `schedDiv`, `schedIssue` | Scheduled/proposed dividends or issuance.                                                     |

Other codes and aliases exist. Preserve the source code rather than silently
discarding an event whose normalized category is unknown.

Useful fields include `id`, `code`, `group`, `type`, `typeDesc`, `note`, `newsId`,
`dividend`, `ratio`, `divYear`, `divPeriod`, `disclosureDate`, `effectiveDate`,
`actualDate`, `expiredDate`, and `status`. Issuance records can also contain
`price`, `numberOfShares`, subscription dates, and rights-trading dates.

Pagination metadata is not present on every page: the inspected second VNM page
omitted `totalElements` and `totalPages`. Do not require those fields on each
response, and guard against repeated pages or endless pagination.

### Normalization and coverage constraints

#### Separate dates and execution status

Keep announcement/source-disclosure, ex-dividend, record, payment, and issuance
dates separate. Use optional calendar dates where only a date is reported.

The inspected VNDIRECT FPT feed did not expose a dedicated record-date field. Do not
manufacture one as "ex-date plus one day"; weekends and market holidays matter.
Also, a provider's `disclosureDate` is not necessarily the original issuer
announcement date.

Date-field meanings depend on the action. In the verified FPT cash example,
`expiredDate` matched the payment date. In the bonus-share example, it matched the
record date. There is no safe global mapping from this field to one business date.

`actualDate` can contain a future scheduled date. Likewise,
`UPDATE_ACTUAL_DATE` is a source update flag, not proof that a payment completed.
Do not infer "paid" or "executed" solely from a date or update flag.

#### Preserve monetary and share-ratio units

VNDIRECT's `dividend=1000` is already **1,000 VND per share**. Do not reuse the
DNSE quote adapter's multiplication by 1,000.

A cash-dividend percentage is based on par value, not dividend yield. A
stock/bonus ratio describes additional shares, not a cash payment. Keep those
meanings distinct and retain the original ratio description when available.

Preserve the dividend fiscal year and payment round: a dividend for one fiscal
year can be paid in the following calendar year, sometimes in several rounds.

#### Preserve identity and acknowledge incomplete history

Use provider event IDs for identity. Multiple legitimate payouts or action types
can share an ex-dividend date; do not deduplicate by ticker/date alone. A `newsId`
can also be shared by more than one event.

The inspected VNDIRECT FPT dataset contained dated events from 2022 onward. A
VNDIRECT cash-dividend query covering 2000 through 2021 returned no records. This
establishes only that this source returned no matching records, not that FPT paid
no earlier dividends. The later DNSE history probe returned older FPT events,
including an ex-rights date in 2007. Neither sample establishes gap-free lifetime
or five-year coverage.

These anonymous feeds are not established long-term API contracts. No
affirmative data-redistribution license was verified. Public accessibility does
not establish commercial reuse or redistribution rights.

### Cross-checked FPT examples

- Cash dividend: VNDIRECT reported `dividend=1000`, `ratio=10`,
  `effectiveDate=2026-11-27`, and `actualDate=2026-12-10`.
  [VSDC's announcement](https://vsdc.vn/vi/ad/202790) confirms a 10% cash dividend
  of 1,000 VND/share, record date 2026-11-30, and payment date 2026-12-10. As of
  the research date, this was a scheduled payment, not a completed payment.
- Bonus shares: VNDIRECT reported `KINDDIV`, `ratio=10`,
  `effectiveDate=2026-09-21`, and `expiredDate=2026-09-22`.
  [VSDC's announcement](https://vsdc.vn/vi/ad/200218) confirms the 2026-09-22 record
  date and one new share for every ten existing shares, with fractional shares
  rounded down under the issuer's stated rules.

### Proposed vfinance integration

- `stocks.get_events(ticker, ...)`: normalized corporate events.
- `stocks.get_dividends(ticker, ...)`: dividend-only filtering over the same data.
- A separate immutable Pydantic event model, rather than dividend fields on
  `StockQuote`.

The model should preserve the symbol, normalized action type, source/event ID,
source code, description, separate optional dates, cash amount, share ratio,
subscription price where applicable, dividend fiscal year, and payment round.
Unknown values should remain `None`.

Follow the existing ticker-normalization, async, logging, error, and cancellation
conventions. Preserve the distinction between an empty successful result and a
failed lookup. Keep business-facing API documentation separate from provider
implementation details.

### Corporate-action implementation TODOs

- [ ] Confirm provider usage terms and required historical coverage.
- [ ] Compare DNSE's anonymous per-symbol history with VNDIRECT for older coverage, event identity, date semantics, and structured amount/ratio availability before choosing or combining sources.
- [ ] Complete corporate-event support in the private `_vndirect` adapter using the existing standard-library async HTTP helper.
- [ ] Implement provider-specific encoded filters and bounded pagination, including optional/inconsistent metadata, overlapping pages, and repeated-page guards; filter DNSE's upcoming feed locally.
- [ ] Define an immutable event model with explicit units and optional business dates.
- [ ] Normalize verified event types without treating every issuance as a rights issue or every listing change as a new listing.
- [ ] Add public event/dividend wrappers consistent with the existing stock APIs.
- [ ] Decide how to enrich missing dates and verify events against VSDC or issuer announcements.
- [ ] Choose an explicit event-cache freshness policy that accounts for announcements, corrections, and cancellations.
- [ ] Add focused cases for dividends, bonuses, issuance, missing dates, pagination, duplicate identities, same-date payouts, failures, and cancellation.
- [ ] Document actual coverage and limitations; update the roadmap only after implementation.

## New listings and IPO auctions

These **2026-12-02** follow-up probes are separate from the original 53-case
VNDIRECT/DNSE batch below. Its request settings and aggregate counts do not
describe these additional checks.

Use listing metadata to find recently listed securities, and auction calendars
for offerings. Keep IPOs, first trading/listing, exchange transfers or relistings,
and additional-share listings separate; none of those labels is interchangeable.

### DNSE new-listing metadata

[DNSE's anonymous listing feed][dnse-new-listed] is also used by its
[first-party website client][dnse-website-client], whose
`getListedSymbolsByDate` call supplies `listedDate` and `groupType`:

```text
GET https://api.dnse.com.vn/market-api/tickers/new-listed?listedDate=2026-11-01&groupType=STOCK
```

The JSON response has `data`, `size`, and `total`. Records include `symbol`,
`floor`, `type`, `groupType`, `listedDate`, optional `deListedDate`, company
names, and classifications.

- `listedDate` behaved as an **inclusive lower bound**, not an exact-date filter.
  A November 27 request included that day's ETF; November 26 included warrants
  from November 26 and the November 27 ETF.
- `groupType=STOCK` is **not company-shares-only**. The November 1 request
  returned 177 rows: 7 `STOCK`, 1 `ETF`, and 169 `COVERED_WARRANT`, all with
  `groupType=STOCK`. Filter `type == "STOCK"` locally for company shares; no
  server-side stock-only filter was verified.
- A January 1 request returned 661 securities across those types, with observed
  listing dates January 7 through November 27. A December 2 request was empty.
- Some records have an earlier delisting date and a later listing date: VNE
  showed June 26 and July 13, respectively. Do not interpret every result as
  an IPO or first-ever listing; transfers and relistings can appear.

These checks establish useful recent-listing metadata, not an upcoming-IPO
announcement calendar.

### VNDIRECT listing-date and listing-event queries

The [stocks endpoint][vndirect-new-listed] supports a stock-type predicate,
listing-date lower bound, and descending listing-date ordering:

```text
GET https://api-finfo.vndirect.com.vn/v4/stocks?q=type:STOCK~listedDate:gte:2026-01-01&sort=listedDate:desc&size=5
```

The response reported 47 matches. The five inspected rows were BMJ and AMY
(November 20), HIO (November 16), GDA (November 12), and VUG (November 9).
Useful fields include `code`, `floor`, `listedDate`, `companyName`, and
`status`. Inspect status separately; a listing-date record is not an offering
announcement or proof of a first-ever listing.

`/v4/events?q=locale:VN~type:LISTED` also returns additional-share listings,
not just newly listed companies. Inspected FUEVFVND, FUEVN100, and E1VFVN30
records each concerned 100,000 additional ETF shares. The tested
`type:IPO` query returned no records; this does not prove that no IPO data
exists under another event code or route.

### HNX official auction calendar

The [official HNX calendar][hnx-auction-calendar] exposes an anonymous
form-POST endpoint. This request returned an HTML table, not JSON:

```http
POST https://hnx.vn/ModuleAuctions/AuctionsLichDauGia/NextPageLichDauGia
Content-Type: application/x-www-form-urlencoded
X-Requested-With: XMLHttpRequest

pFromdate=01/01/2020&pToDate=31/12/2026&pIssuerID=0&pStocktype=10&pAutionTime=1&pOrderBy=AUCTION_DATE&pOrderType=DESC&pNumPage=1&pAction=1&pNumRecord=10
```

Dates use `dd/MM/yyyy`; `pIssuerID=0` selects all issuers and
`pStocktype=10` selects shares. Preserve the site's spelling
**`pAutionTime`** for the auction-category filter:

| Value | Category | Observed 2020-2026 result |
|-------|----------|---------------------------|
| `0` | All auction categories. | Site-provided selector value. |
| `1` | SOE equitization/IPO. | Six rows; newest inspected auction was Picomat on February 22, 2022. |
| `2` | State-capital/divestment sales. | First page returned ten rows, including December 7 and 18, 2026 auctions. |
| `3` | SSC-licensed public offerings; not necessarily IPOs. | Four rows; newest inspected auction was September 26, 2025. |

The category filters returned distinct datasets. The table includes issuer,
security, capital, offering volume, and auction date. The website also references
`POST /ModuleAuctions/AuctionsLichDauGia/ChiTietTinLichDauGia` with
`pAucTionID`; that detail route was discovered but **not live-validated**.

This is an HNX auction schedule, not a comprehensive private-company IPO
pipeline or an all-exchange first-trading calendar. Its sparse IPO-category
results need coverage and freshness checks before use as a default source.

The form POST succeeded with Windows' normal certificate validation. Python's
`urllib` failed certificate-chain validation in this environment; verification
was not disabled. VNDIRECT's
`/category/thong-tin-dau-gia/feed/` returned Cloudflare HTTP 403, so that RSS
route was not established as a working fallback.

### Listing/IPO integration TODOs

- [ ] Keep security-type and event-category filters explicit; do not merge warrants, ETFs, additional listings, or divestments into a company-IPO feed.
- [ ] Validate HNX HTML pagination/detail retrieval, date semantics, and auction coverage before building a normalized IPO/offering interface.
- [ ] Compare exchange/issuer first-trading announcements with listing metadata when first-ever listing or upcoming-listing coverage is required.

## VNDIRECT and DNSE: extended investigation

### Discovery and evidence

| API family                     | Discovery and verification                                                                                                                                                                                                                                                                                       |
|--------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| VNDIRECT `/v4/events`          | A search for the legacy route supplied a candidate, followed by direct requests. The original discovery did not establish an official VNDIRECT specification. It should not be attributed to browser DevTools or a particular client without that evidence.                                                      |
| Other VNDIRECT Finfo routes    | A [public Finfo client][vndirect-client] provided adjacent endpoint leads. The endpoint inventory below was then tested directly; the client is not a provider contract.                                                                                                                                         |
| DNSE OpenAPI corporate actions | The official [Market Data catalog][dnse-catalog] led to the [corporate-actions page][dnse-corporate-actions]. Its historical-coverage restriction applies to `/market/corporate-actions`, not all DNSE services.                                                                                                 |
| DNSE website corporate actions | The user-supplied current/upcoming URL was tested directly. A [public client][dnse-corporate-client] supplied the `/history?symbol=...&page=...` lead; [DNSE's own website JavaScript][dnse-website-client] corroborated the separate methods. Anonymous probes verified the history route and parameters below. |
| DNSE website GraphQL           | A [public realtime client][dnse-realtime-client] supplied operation names, fields, and conversion hypotheses. Anonymous requests and independent price/flow comparisons verified the observations below.                                                                                                         |
| DNSE OpenAPI                   | The official catalog, [SDK README][dnse-sdk-readme], [signing helper][dnse-sdk-common], and [2026-09-15 specification][dnse-openapi-spec] establish documented capabilities. Production access and authenticated response schemas remain unverified.                                                             |

Repository links are pinned to the revisions inspected. Third-party clients are
discovery aids, not authoritative evidence of coverage, units, access policy, or
redistribution rights.

### Live-probe scope and results

The counts and request settings in this subsection cover the earlier extended
VNDIRECT/GraphQL probe batch only. The later website corporate-action follow-up
is documented separately below and is not included in these counts.

Requests ran on **2026-12-02, 01:31-02:04 UTC / 08:31-09:04 UTC+7**, covering
pre-open resets and the beginning of the trading session. Samples were BID and
FPT on HOSE, SHS on HNX, and QNS on UPCOM. `VFINANCENOTFOUND` was the missing-symbol
sentinel.

There were **53 data/transport probes**: 35 VNDIRECT cases, 17 DNSE/Yahoo
cross-check cases, and one independent curl connection check. Results were
**45 HTTP 200, four HTTP 404, one HTTP 422, and three connection timeouts**.
The VNDIRECT 404s were request-validation responses caused by an omitted `order`
parameter, not evidence that the requested tickers were missing. Documentation,
repository, and search requests are excluded from these counts.

The programmatic probes used standard-library HTTPS requests, no credentials or
cookies, and no package cache. Headers were `Accept: application/json` and
`User-Agent: vfinance-api-research/0.1`; GraphQL requests also sent JSON content
type. Requests had a 12-second timeout, a 1 MiB response cap, no automatic retries,
and a 0.35-second pause between requests to a provider. The largest requested page
was 100 rows. Provider-side caching was not bypassed.

No load test, maximum-batch search, authenticated session, account/trading
operation, or UAT/sandbox request was performed. News probes retained metadata,
not article bodies; shareholder probes retained code/date/type information, not
holder identities or contact details. These samples do not establish full-market
or gap-free historical coverage.

### VNDIRECT anonymous Finfo inventory

Base URL: `https://api-finfo.vndirect.com.vn/v4/`. All listed families returned
successful anonymous JSON responses with valid tested parameters.

| Route                     | Tested behavior and useful data                                                                                                                                                                             | Cases                      |
|---------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|----------------------------|
| `events`                  | FPT locale/type/date filters, two-page traversal, and a bounded 74-record Vietnamese sample. Corporate-action dates need action-specific interpretation.                                                    | V01-V05, V27               |
| `stock_prices`            | Four-symbol daily OHLC, raw and adjusted prices, matched volume/value, negotiated volume/value, and same-day rows. Oldest returned BID bar: 2014-01-24, with 3,203 rows in metadata.                        | V06, V21-V22, V34          |
| `company_profiles`        | BID company metadata; unknown code returned HTTP 200 with an empty `data` list.                                                                                                                             | V07, V19                   |
| `financial_statements`    | BID annual and quarterly item rows. Latest sampled periods: 2025-12-31 annual and 2026-09-30 quarterly; metadata reported 4,024 and 10,711 item rows respectively. Oldest returned annual item: 2003-12-31. | V08-V09, V23               |
| `financial_models`        | Definition lookup for sampled statement items using `codeList:BID` and `itemCode`. Returned item labels and model/form distinctions.                                                                        | V10                        |
| `ratios`                  | Historical BID P/E observations; latest sampled date 2026-12-01, with 2,235 rows in metadata.                                                                                                               | V11                        |
| `ratios/latest`           | Four symbols by four metrics returned 16 rows. P/E, outstanding shares, trailing EPS, and market capitalization were checked. Has a different query/envelope contract from ordinary list routes.            | V12-V13, V24, V26, V28-V33 |
| `foreigns`                | Foreign buy/sell/net quantities and values, foreign room, completed-day and current-day records.                                                                                                            | V14, V20, V35              |
| `proprietary_trading`     | BID proprietary buy/sell quantities and values; latest returned dates were 2026-12-01 and 2026-11-30. This does not establish a fixed publication lag.                                                      | V15                        |
| `news`                    | BID-tagged news metadata and a successful join from an FPT cash event's `newsId`.                                                                                                                           | V16, V25                   |
| `shareholders`            | Dated ownership-record schema, inspected through code/date/type projections. A dated record is not automatically a current ownership snapshot.                                                              | V17                        |
| `industry_classification` | Hierarchical industry codes and CSV membership. Level 2 metadata reported 19 rows; two sampled groups' member counts agreed with `totalCount`.                                                              | V18                        |

#### Reproducible query forms

Parameters below are shown decoded; URL-encode them when replaying. The earlier
events example remains applicable.

```text
GET /financial_statements
q=code:BID~reportType:ANNUAL
sort=fiscalDate:desc
size=2

GET /financial_models
q=codeList:BID~itemCode:12230.0,600012.0
size=10

GET /ratios/latest
filter=ratioCode:PRICE_TO_EARNINGS,OUTSTANDING_SHARES,EPS_TR,MARKETCAP
where=code:BID,FPT,SHS,QNS
order=reportDate
size=100

GET /foreigns
q=code:BID,FPT,SHS,QNS~tradingDate:2026-12-01
sort=code:asc
size=4

GET /news
q=newsId:10995673
fields=newsId,newsDate,newsTime,newsSource,newsUrl
size=1
```

For completed prices, V06 used
`q=code:BID,FPT,SHS,QNS~date:gte:2026-11-24~date:lte:2026-12-01`,
`sort=date:desc~code:asc`, and `size=4`. V21 used
`q=code:FPT~date:2026-11-26&size=1`; V22 used
`q=code:BID&sort=date:asc&size=1`.

#### Pagination, batching, and errors

Ordinary list routes returned `data` and page metadata. FPT events page 1 with
`size=2` reported 74 elements and 37 pages; page 2 returned distinct IDs but only
`currentPage` and `size`, without totals. Totals must remain optional.

`ratios/latest` returned only `{"data": [...]}`. With four requested symbols and
one metric, **`size=1` still returned four rows**. Do not assume it follows list
pagination or feed it through a generic pagination loop.

The tested latest-ratio form requires **`order=reportDate`**. Omitting `order`
returned HTTP 404; isolated controls exposed provider code `FFv4-103` and message
`Param 'order' must not empty`. After restoring `order`, a valid BID query
returned one row, an unknown-only query returned HTTP 200 with `data: []`, and a
mixed valid/unknown query returned BID only. `where=code:BID,BID` returned two
identical BID rows: deduplicate inputs locally.

Consequently, do not interpret every HTTP 404 as an unknown ticker, conflate an
empty successful result with transport/validation failure, or assume all
providers collapse duplicate input symbols.

#### Event coverage and future dates

The bounded FPT sample contained 74 Vietnamese records: 15 `LISTED`, 10
`DIVIDEND`, three `KINDDIV`, five `MEETING`, five `meetingRight`, two `STOCKDIV`,
16 `updateListed`, 10 `schedIssue`, and eight `schedDiv`.

**34 records had no `effectiveDate`**. The oldest dated record was 2022-03-02.
Eight `LISTED` records had future effective dates between 2027-10-11 and
2036-06-24, despite disclosures in 2022-2026. For example, a disclosure dated
2026-08-20 carried an effective date of 2036-06-24.

Descending effective-date order is therefore not equivalent to latest
announcement order or historical-only events. Future dates require announcement
context; this probe does not establish that they are errors. Preserve source
dates rather than silently repairing them. Date filters also exclude undated
records, so define the intended business date and coverage before exposing an
event-history query.

The latest FPT cash record still reported 1,000 VND/share, fiscal year 2026,
round 1, ex-date 2026-11-27, and scheduled payment 2026-12-10. Its numeric
`newsId=10995673.0` joined successfully to news metadata with string
`newsId="10995673"` and news date 2026-11-19. Canonicalize integral join keys
without changing opaque event identity.

#### Financial definitions and point-in-time limits

Financial statements are long-form **item rows**, not one row per report.
Resolve definitions using at least `(modelType, itemCode)`: the sampled
`itemCode=12230` appeared under model types 101 and 111, with different
`formType` values. Identifiers were sometimes JSON floats despite representing
integral codes. Numeric values can be negative, and units must be resolved per
item rather than applying the price adapter's multiplier.

Latest ratios do not share one as-of date. BID's P/E and market capitalization
were dated 2026-12-01, trailing EPS 2026-09-30, and outstanding shares
**2026-12-31**, a future period label at retrieval time. The same future
outstanding-share date appeared for all four symbols.

Neither a fiscal/report date nor provider `createdDate`/`modifiedDate` establishes
original public availability. The oldest BID annual item had fiscal date
2003-12-31 but provider creation date 2019-12-01. Preserve period dates, provider
updates, and retrieval time separately; these endpoints do not establish a
point-in-time-safe backtesting dataset.

For BID, market capitalization was 234,902,530,084,600, equal to 7,778,229,473
shares times 30,200 VND. This supports unscaled VND for this `MARKETCAP` value,
not the price-field multiplier. However, QNS market capitalization divided by
outstanding shares implied 48,331 VND rather than its 48,400 VND last close.
Do not assume every valuation metric uses the same price basis.

#### Classification boundaries

Industry codes such as `"0500"` and parent `"0001"` retain leading zeros;
`industryLevel` was also a string. `codeList` was CSV, not a JSON list.
The sampled Oil & Gas and Chemicals groups had 27 and 61 members respectively.

The hierarchy resembles ICB and the community client labels it that way, but
no authoritative VNDIRECT taxonomy/version statement was found. Do not declare
an ICB version or equate these codes with DNSE's GICS industry groups.

### DNSE anonymous website APIs

The following are distinct from `openapi.dnse.com.vn`. Corporate-action routes use
`https://api-bo.dnse.com.vn/senses-api`; the GraphQL, profile, and chart routes
below use `https://api.dnse.com.vn`. The heatmap snapshot feed instead uses MQTT
over WebSocket.

| Route or operation                                                    | Observed result                                                                                                                                                                                                  | Cases                      |
|-----------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|----------------------------|
| `POST https://api.dnse.com.vn/price-api/query`                        | The two stock operations below returned four symbols in one HTTP response. Stock snapshots were checked before open and again at 09:02/09:04 local time.                                                         | D01, D13-D14, D17          |
| `GetKrxStockInfoBySymbols`                                            | `data.GetKrxStockInfoBySymbols.si` contains price bands, reference/matched prices, OHLC, cumulative matched volume/value, foreign quantities, timestamps, and market/session identifiers. Tested with `board:2`. | D01-D03, D13-D14, D17      |
| `GetTopPriceOfSymbols`                                                | `data.GetTopPriceOfSymbols.data.tp` contains the first three bid/offer prices and quantities and a separate timestamp.                                                                                           | D01-D03, D13-D14, D17      |
| `GET /market-api/tickers?symbol=BID,FPT,SHS,QNS`                      | Four profiles. Compared with snapshots, `marketId` 6/7/8 matched HOSE/HNX/UPCOM for these instruments. The profile envelope uses `data`, `from`, `size`, `to`, and `total`.                                      | D04                        |
| `GET /chart-api/v2/ohlcs/stock`                                       | Daily OHLCV arrays for each symbol; five completed bars per eight-calendar-day request. A separate FPT pre-dividend bar exposed adjusted pricing. Current-day-only daily requests later returned empty arrays.   | D05-D08, D12, D15-D16      |
| `GET https://api-bo.dnse.com.vn/senses-api/corporate-actions`         | Market-wide current/upcoming actions. `page` and `page_size` worked; tested company/type filters were ignored. Pagination overlap and inconsistent totals were observed.                                         | Corporate-action follow-up |
| `GET https://api-bo.dnse.com.vn/senses-api/corporate-actions/history` | Anonymous per-symbol history with `symbol`, `page`, and `page_size`. FPT reported 72 events and inspected dates back to 2007; VNM reported 77 events. An unknown symbol returned an empty list.                  | Corporate-action follow-up |
| `GetLatestKrxMarketIndexByIndexName`                                  | Anonymous VN30 snapshot with index value, previous close, reported high/low, cumulative volume, and timestamp.                                                                                                   | Index/sector follow-up     |
| `GET /chart-api/v2/ohlcs/index`                                       | VN30 minute and daily OHLCV; a five-year request returned 1,242 daily bars. VNINDEX daily bars also worked. Current-day-only daily requests returned empty arrays.                                               | Index/sector follow-up     |
| `GET /market-api/gics/sectors/ngan-hang`                              | Sector name, ID, and 28 member symbols only; no aggregate price or OHLC fields.                                                                                                                                  | Index/sector follow-up     |
| MQTT `stats/sector/volatility` at `wss://datafeed.dnse.com.vn/wss` | Anonymous binary Protobuf snapshots with sector volume, traded value, market capitalization, stock counts, and period returns; 22 sectors observed. | Sector heatmap follow-up |

#### Corporate-action follow-up: upcoming feed and per-symbol history

Verified anonymously on **2026-12-02**, using standard-library HTTPS requests
without credentials or cookies. These probes are separate from the earlier
53-case batch. The website routes are not the documented OpenAPI
`/market/corporate-actions`; that route's exclusion of past events does not apply
to the website history route.

Reproducible requests:

```text
GET https://api-bo.dnse.com.vn/senses-api/corporate-actions?page=1&page_size=1000
GET https://api-bo.dnse.com.vn/senses-api/corporate-actions/history?symbol=FPT&page=1&page_size=20
```

Both responses use a `corporateActions` list with `page`, `pageSize`, and `total`
metadata. The recognized query parameter is **`page_size`**, despite the
camel-case response field.

| Query parameter | Current/upcoming route | History route |
|-----------------|------------------------|---------------|
| `page` | Recognized; defaults to 1. | Recognized; FPT pages 1, 2, and 4 were inspected. |
| `page_size` | Recognized; default 1000, and a request for 2 returned two rows. | Recognized; default 20, and a request for 3 returned three FPT rows. |
| `symbol` | Ignored for FPT, VNM, and a nonexistent symbol; returned the unchanged market-wide feed. | Filters by company; FPT and VNM returned only their requested symbols, and `ZZZZZZ` returned an empty list with `total=0`. |
| `symbols`, `ticker` | Tested and ignored. | Not tested. |
| `eventType`, `event_type`, `eventTypes`, `type` | Tested and ignored; results still contained multiple event types. | Not tested. |
| `pageSize`, `size`, `limit` | Tested and ignored. | Not tested. |

Unsupported parameters returned **HTTP 200 without applying the requested
filter**. Compare returned symbols/event IDs rather than treating a successful
status as proof of parameter support. No working server-side company/type filter
was found for the upcoming route; fetch that feed and filter locally. The
first-party website client likewise calls `getCorporateActions()` without
parameters, while its history methods pass query parameters or a symbol.

FPT history reported **72 events**: pages 1 and 2 returned 20 rows each, and page
4 returned 12. The oldest inspected `exRightsDate` was **2007-03-06**, and the
newest was **2026-11-27**. VNM's first page returned 20 VNM-only rows with
`total=77`. These observations establish accessible older records, not complete
lifetime or gap-free coverage.

The FPT cash event with `exRightsDate=2026-11-27` had
`actionDate=2026-12-10`, still in the future at retrieval. A record appearing in
the history route therefore does not prove its payment/action was completed.
Keep ex-rights, record, and action dates separate; the upcoming sample also
contained empty `actionDate` strings. Preserve `eventId` for identity and the
supplied event name/content: response `eventType=0` covered cash dividends, stock
dividends, meetings, and other events, not a single normalized action category.
Structured numeric cash amounts and share ratios were not verified in these
DNSE payloads.

The upcoming default response contained **61 rows despite `total=65`**. Small
pages also overlapped: event ID `35305503` appeared on both pages 1 and 2 with
`page_size=2`. Do not assume totals equal returned unique records or that pages
are disjoint. Prefer one sufficiently large page for the current feed, deduplicate
by source event ID, and retain bounded/repeated-page guards where pagination is
needed. The tested defaults and page sizes are not established server limits.

#### Reproducible GraphQL request

POST the following document as the JSON `query` value, with
`Content-Type: application/json`. No authorization, cookies, origin, or referer
headers were supplied in the successful probes.

```graphql
{
  GetKrxStockInfoBySymbols(symbols: ["BID", "FPT", "SHS", "QNS"], board: 2) {
    si {
      symbol highLimitPrice lowLimitPrice referencePrice
      matchPrice matchQuantity totalVolumeTraded grossTradeAmount
      openPrice highestPrice lowestPrice averagePrice
      buyForeignQuantity sellForeignQuantity tradingTime
      marketId productGrpId securityGroupId tradingSessionId
    }
  }
  GetTopPriceOfSymbols(symbolList: ["BID", "FPT", "SHS", "QNS"]) {
    data {
      tp {
        symbol
        bidPrice1 bidQtty1 bidPrice2 bidQtty2 bidPrice3 bidQtty3
        offerPrice1 offerQtty1 offerPrice2 offerQtty2 offerPrice3 offerQtty3
        time
      }
    }
  }
}
```

Input `["BID","VFINANCENOTFOUND","BID"]` returned one BID row per operation,
omitting the missing symbol and collapsing duplicates without GraphQL errors.
Response order differed from input order in the four-symbol request: map by
embedded symbol, not list position.

Selecting `vfinanceInvalidField` under `si` returned **HTTP 422** and a GraphQL
schema error naming `KrxStockInfo`. Inspect both HTTP status and the GraphQL
`errors` envelope; successful transport alone is insufficient. Neither the full
meaning of `board:2` nor the complete market/session enumerations was verified.
Four-symbol success does not establish a server batch maximum.

#### Session behavior and timestamp semantics

At 08:31 and 08:56 local time, all four snapshots had zero matched/OHLC prices,
quantities, traded value, and depth. Reference prices and bands remained nonzero;
timestamps were populated with that morning's reset/update time.

At **09:02**, SHS and QNS had nonzero matches and cumulative trading. BID and
FPT still had zero matched prices and volume, although all four symbols had
nonzero order-book levels. The HOSE snapshots' `tradingTime` values advanced with
book updates while matched volume remained zero.

Thus `tradingTime` is **not guaranteed to be the last executed-trade time**.
HTTP 200, a populated/fresh timestamp, and an open market do not establish an
available last-trade price for every instrument. The observed session IDs were
14 before open, then 2 for these HOSE snapshots and 7 for SHS/QNS; these are
observations, not a verified enum mapping.

QNS reference price was 48.3 while the prior close was 48.4. The
[DNSE priceboard notes][dnse-priceboard-notes] distinguish UPCOM's prior-session
weighted-average reference from the last close. Do not substitute reference
price universally for previous close or current market price.

The two GraphQL operations also carried different timestamps. A single HTTP
request does not establish an atomic snapshot across quote and depth fields.
Use explicit availability/fallback and freshness policies before replacing the
existing quote path.

#### Nonzero unit cross-checks

At 09:02 and 09:04, QNS provided a stable comparison across providers:

| Quantity                  | DNSE GraphQL raw | VNDIRECT raw        | Supported conversion in this sample          |
|---------------------------|------------------|---------------------|----------------------------------------------|
| Matched price / close     | `48.1`           | `48.1`              | Price fields use thousands of VND.           |
| Cumulative matched volume | `830`            | `nmVolume=8300`     | GraphQL total volume x 10 to shares.         |
| Cumulative matched value  | `0.40017`        | `nmValue=400170000` | GraphQL traded value x 1,000,000,000 to VND. |
| Foreign buy quantity      | `250`            | `buyVol=2500`       | GraphQL foreign quantity x 10 to shares.     |
| Foreign sell quantity     | `550`            | `sellVol=5500`      | GraphQL foreign quantity x 10 to shares.     |

The converted value divided by converted volume was 48,213.253 VND/share,
consistent with GraphQL `averagePrice=48.213` and VNDIRECT
`average=48.2132530120482` after price conversion.

SHS illustrated non-atomic sampling: GraphQL totals advanced from 610 to 710,
while the intervening VNDIRECT row reported 6,600 shares. Its 83,800,000 VND
turnover lay between the converted GraphQL values of 77,500,000 and 90,100,000.
These observations support the conversions without requiring moving totals to
match exactly.

The community client's price/quantity/value multipliers are therefore supported
for these tested nonzero fields, not accepted solely from client code. Scaling
of individual `matchQuantity` and bid/offer quantities was **not independently
verified**, nor were all instruments, auction states, or negotiated/odd-lot
inclusion rules. Do not apply a blanket quantity multiplier to every DNSE API:
the chart endpoint's completed-day volumes below use a different raw scale.

At 09:04, daily chart requests for SHS and QNS covering only the current day
returned HTTP 200 with empty OHLCV arrays despite nonzero GraphQL trading.
Do not assume `resolution=1D` supplies a running intraday candle. This does not
establish the behavior of minute resolutions.

#### Index and sector quotes/history follow-up (2026-12-03)

Anonymous requests verified index snapshots and candles at `api.dnse.com.vn`.
The v2 heatmap also supplied anonymous sector snapshots over MQTT/WebSocket.
These are website feeds, not the separate OpenAPI REST routes documented below.

| Requirement | Finding |
|-------------|---------|
| Index quote, such as VN30 | Supported: a latest-index GraphQL snapshot and one-minute OHLCV candles were verified. |
| Index quote history | Supported: daily OHLCV candles with Unix-second date-range parameters were verified. |
| Sector quote, such as `ngan-hang` | Native activity snapshots verified via MQTT: traded value, volume, market capitalization, stock counts, and period returns. A sector index level or OHLC quote was not verified. |
| Sector quote history | Period returns are available, but no daily sector OHLC history series was verified. A separately verified provider index or an explicitly defined synthetic basket is still needed for a price series. |

**Latest index snapshot.** POST the following document as the JSON `query` value
to `https://api.dnse.com.vn/price-api/query`, with
`Content-Type: application/json`:

```graphql
{
  GetLatestKrxMarketIndexByIndexName(indexName: "VN30") {
    indexName
    valueIndexes
    priorValueIndexes
    highestValueIndexes
    lowestValueIndexes
    totalVolumeTraded
    transactTime
  }
}
```

The observed VN30 snapshot contained `valueIndexes=1752.87`,
`priorValueIndexes=1772.48`, and
`transactTime="2026-12-03T04:59:30.023Z"`. The previous value agreed with the
December 2 daily close. The inspected snapshot schema had no opening-price
field; minute candles can supply a running OHLC summary when that shape is
required. Snapshot and candle responses must not be assumed to share one
as-of instant.

**Index candles.** The route is:

```text
GET https://api.dnse.com.vn/chart-api/v2/ohlcs/index?symbol=VN30&resolution=1D&from=<unix_seconds>&to=<unix_seconds>
```

Verified parameters are `symbol`, `resolution`, `from`, and `to`. Both `1`
(one minute) and `1D` (daily) returned aligned `t`, `o`, `h`, `l`, `c`, and `v`
arrays, plus `nextTime`.

The [five-year VN30 request][dnse-vn30-history] used `from=1638464400` and
`to=1796230800`, corresponding to 2021-12-03 and 2026-12-03 at UTC+7 midnight.
It returned **1,242 daily bars**, from **2021-12-03 through 2026-12-02**; the last
close was **1772.48**. This verifies the sampled range, not a server range limit
or gap-free coverage guarantee. A recent `VNINDEX` daily request also succeeded.
In contrast, the stock candle route rejected `VN30` and `VNINDEX` with HTTP 400
and `invalid symbol`; index support is not a stock-route alias.

The [current-day minute request][dnse-vn30-minute] returned **135 bars**, ending
at **2026-12-03T11:29:00+07:00**. A current-day-only `1D` request returned empty
arrays despite available minute data. Use snapshots or minute candles for a
running quote rather than assuming a current daily candle exists.

Index prices are **points**, not thousands of VND. Do not apply the stock
adapter's x 1,000 price conversion. The stock GraphQL volume/value conversions
above were not independently established for index snapshots and must not be
reused without validation.

**Native sector activity snapshots.** The [v2 sector heatmap][dnse-sector-heatmap]
uses an MQTT feed rather than a sector REST OHLC endpoint. Its
[frontend connection/topic definitions][dnse-sector-feed-client] identify:

| Item | Verified value |
|------|----------------|
| WebSocket endpoint | `wss://datafeed.dnse.com.vn/wss` |
| Protocol | MQTT 3.1.1, WebSocket subprotocol `mqtt` |
| All-sector snapshot topic | `stats/sector/volatility` |
| Banking constituent-stock topic | `stats/stock/volatility/ngan-hang` |

On 2026-12-03, anonymous connect, subscribe, and snapshot receipt succeeded
without a username/password, account token, cookies, or browser session. A
one-shot Python probe using `aiomqtt` and `proto-plus` decoded **22 sectors**,
including `slug="ngan-hang"` with **28 stocks**. Its top-level snapshot timestamp
was `2026-12-03T08:00:05.338894943Z`; retain provider as-of time separately from
retrieval time. Filter the all-sector list by `slug` for one sector; the banking
stock topic returns constituents, not the aggregate banking snapshot.

Messages are **binary Protocol Buffers, not JSON**. The envelope's field 1
carries a message-type number; field 2 contains the payload. The all-sector
snapshot had message type **730**, with a `ListSectorVolatility` payload. The
[published socket worker][dnse-sector-protobuf-worker] defines these payload
fields (`-` means the field is absent from that message):

| Field | `SectorVolatility` field number | `ListSectorVolatility` field number | Type |
|-------|---------------------------------|-------------------------------------|------|
| `data` | - | 1 | Repeated `SectorVolatility` |
| `id` | 1 | - | String |
| `slug` | 2 | - | String |
| `name` | 3 | - | String |
| `priceVolatilityKey` | 4 | 3 | Repeated string |
| `priceVolatilityValue` | 5 | 4 | Repeated double |
| `matchPrice` | 6 | 5 | Double |
| `volume` | 7 | 6 | Double |
| `marketCap` | 8 | 7 | Double |
| `totalStocks` | 9 | 8 | int32 |
| `priceChangeToday` | 10 | - | Double |
| `grossTradeValue` | 11 | 9 | Double |
| `time` | 12 | 2 | Timestamp with seconds/nanoseconds |

The observed return keys were
`["1d", "7d", "1m", "3m", "6m", "1y", "3y", "5y"]`, aligned with
`priceVolatilityValue`. The [UI data mapping][dnse-sector-heatmap-client] and
[chart sizing][dnse-sector-heatmap-chart] show that `type=value` sizes tiles by
`grossTradeValue`; volume and market-cap modes use `volume` and `marketCap`.
Sector percentage labels/colors use `priceVolatilityValue[0]`, the daily price
return in the captured data. They are **not percentage changes in the selected
turnover, volume, or capitalization metric**. Period returns do not provide
daily OHLC bars or establish a sector index's price level.

The constituent topic uses a **different schema**: `ListStockVolatility` has
`data` (field 1, repeated `StockVolatility`) and `time` (field 2, Timestamp).
`StockVolatility` fields are `1 symbol` (string), `2 priceChangePrevSession`,
`3 matchPrice`, `4 volume`, `5 marketCap`, `6 highLimitPrice`,
`7 referencePrice`, `8 lowLimitPrice`, `9 changed`, `10 closePrice`,
`11 expectedTradePrice`, `12 symbolMatchPrice`, `13 tradingSessionId`, and
`14 grossTradeValue`; all except `symbol` are doubles. Do not decode this topic
with the sector schema or assume its envelope type is 730. Protobuf can skip
unknown fields, so a decode without an exception does not prove a schema match.

An ABB constituent probe matched MQTT `symbolMatchPrice`, `volume`, and
`grossTradeValue` to stock GraphQL `matchPrice`, `totalVolumeTraded`, and
`grossTradeAmount`, respectively. The same MQTT record's `matchPrice` differed
from `symbolMatchPrice`. This does not independently calibrate sector aggregate
units. The explicitly agreed sector-adapter normalization contract is:

| Field | Normalization |
|-------|---------------|
| Price returns | Unchanged; 2.44 means 2.44% |
| `volume` | Multiply by 10 into shares |
| `marketCap` | Unchanged in VND |
| `grossTradeValue` | Multiply by 1,000,000,000 into VND |

These conversions are the integration contract, not independent aggregate-unit
verification from the constituent probe. The sector `matchPrice` and
`priceChangeToday` meanings remain unverified; do not map the snapshot directly
into `StockQuote` as a validated price/OHLC quote.

**Sector price-series boundary.** The [banking-sector endpoint][dnse-banking-sector]
returned only `name`, `sectorId="12"`, and **28 member symbols**. The inspected
[sector-page JavaScript][dnse-sector-page-client] fetches those symbols and
passes them to a constituent stock board; it does not establish a sector index
price or history series. That board is distinct from the v2 heatmap's native
activity snapshot feed.

For the same recent daily window, `/chart-api/v2/ohlcs/index` with
`symbol=ngan-hang` returned HTTP 400 and `invalid symbol`. The tested
`/chart-api/v2/ohlcs/sector` and `/chart-api/v2/ohlcs/industry` variants returned
HTTP 500 with an upstream `code=404, message=Not Found` message. These are bounded
negative findings, not proof that no other route or provider exposes a matching
sector index.

**Integration recommendation.** DNSE is suitable for index quote/history
adapters, with index-specific price units and supported-symbol handling. Native
sector activity snapshots are available without constructing a basket and use
the separate `models.SectorVolatility` model under the normalization contract
above. Sector index-level quotes and OHLC history still require a verified
mapping to a provider-defined index or a synthetic-index methodology covering
weights, base level, historical membership, rebalancing, and corporate-action
treatment. Sector membership alone is not a price series, and today's
constituents do not establish a historical basket.

### Cross-source price, adjustment, and volume checks

Completed session **2026-12-01**:

| Symbol | VNDIRECT close | DNSE daily close | VNDIRECT `nmVolume` | DNSE daily volume |
|--------|----------------|------------------|---------------------|-------------------|
| BID    | 30.2           | 30.2             | 4,348,500           | 4,348,500         |
| FPT    | 45.6           | 45.6             | 11,809,100          | 11,809,100        |
| SHS    | 12.6           | 12.6             | 4,729,235           | 4,722,100         |
| QNS    | 48.4           | 48.4             | 272,276             | 272,100           |

These are raw provider values. Yahoo's
`https://query1.finance.yahoo.com/v8/finance/chart/BID.VN?interval=1d&range=1mo`
returned currency `VND` and a BID close/regular-market price of 30,200, supporting
the x 1,000 price conversion. Its December 1 volume was zero, so it was not a
usable volume authority.

Unscaled daily volumes agreed for BID/FPT but not SHS/QNS. Price agreement does
not establish equal volume definitions; odd-lot inclusion or corrections were
not verified as explanations.

**Recent price agreement does not establish an unadjusted history series.**
For FPT on 2026-11-26, before the verified cash ex-date, VNDIRECT returned raw
`close=44.5` and `adClose=43.499`, while DNSE returned `c=43.5`. The DNSE close
aligned with adjusted rather than raw pricing, within 1 VND after conversion.
This sample does not establish either provider's full adjustment formula,
split treatment, volume adjustment, or total-return semantics.

The adjustment check can be replayed with
`https://api.dnse.com.vn/chart-api/v2/ohlcs/stock?symbol=FPT&resolution=1D&from=1795626000&to=1795712400`.
Those boundaries cover 2026-11-26 in UTC+7. Completed-bar comparison requests used
`from=1795453200&to=1796144400`, `resolution=1D`, and each of the four symbols.
Current-day checks used `from=1796144400` and `to=1796177079` for SHS or
`to=1796177080` for QNS.

VNDIRECT's latest foreign-flow rows had already reset to December 2 zeros before
open, while completed prices still represented December 1; later December 2
foreign-flow rows became nonzero. Always compare trading dates as well as fetch
times. Source timestamps, fiscal periods, and retrieval timestamps are separate
dimensions.

### DNSE documented OpenAPI: useful but not live-validated

Production REST host: **`https://openapi.dnse.com.vn`**. The official SDK describes
registered API key/secret credentials and signed requests. This is not the same
service as the anonymous website APIs at `api.dnse.com.vn` and
`api-bo.dnse.com.vn`.

| Capability                                | Documented route or transport                                                                          | Evidence and limitation                                                                                                                           |
|-------------------------------------------|--------------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------|
| Corporate actions                         | `GET /market/corporate-actions`                                                                        | Official page limits coverage to current/upcoming events from the current ex-rights date; excludes past events. Not a historical backfill source. |
| Trading calendar and sessions             | `/market/working-dates`, `/market/trading-session`                                                     | Calendar documentation describes a one-year window. Working-dates production request timed out.                                                   |
| Instruments and definitions               | `/market/instruments`, `/price/{symbol}/secdef`                                                        | Specification/SDK capability; no authenticated payload tested.                                                                                    |
| OHLC and previous close                   | `/price/ohlc`, `/price/{symbol}/close`                                                                 | Separate contracts from the anonymous chart API; not probed.                                                                                      |
| Trades and volume profiles                | `/price/{symbol}/trades`, `/price/{symbol}/trades/latest`, `/price/{symbol}/trades/volume-profile`     | Catalog/specification leads; inclusion in the catalog does not establish anonymous availability.                                                  |
| Current and historical quotes             | `/price/{symbol}/quotes/latest`, `/price/{symbol}/quotes`                                              | Documented capabilities; these REST routes were not validated through the website GraphQL tests.                                                  |
| Foreign trading, indices, expected prices | `/price/{symbol}/foreign-trading`, `/price/{indexName}/market-index`, `/price/{symbol}/expected-price` | Useful future market-data candidates; documentation only.                                                                                         |
| Streaming market data                     | `wss://ws-openapi.dnse.com.vn`                                                                         | SDK documents subscriptions; no connection, authentication, or delivery semantics tested.                                                         |

There are material version/specification differences:

- The inspected SDK README/signing helper default to version `2026-07-23`.
  The latest checked specification is `2026-09-15`.
- That specification declares **`https://openapi-uat.dnse.com.vn`**, not the
  production host. Do not copy its server URL into a production adapter.
- Its 31 paths do not include `/market/corporate-actions`, although the website
  catalog documents it. This is a catalog/specification discrepancy, not proof
  that the endpoint does not exist.
- Most inspected market paths mark `X-API-Key` and `X-Signature` required.
  `/price/{symbol}/quotes` explicitly marks them optional, while the
  market-index path leaves those required flags unspecified. Do not conclude
  that every endpoint has the same anonymous-access policy.

The SDK README also mentions corporate-action history under trading/account
functionality. That mention alone does not verify an anonymous history feed;
the separately verified website `/senses-api/corporate-actions/history` route
above is independent evidence and should not be conflated with account APIs.

Unsigned production GETs to `/market/corporate-actions` and
`/market/working-dates`, with `version: 2026-09-15`, timed out at 12 seconds.
An independent corporate-actions curl check with an eight-second connect timeout
and 12-second total limit also failed to connect: curl exit 28, HTTP `000`.
No server HTTP status was received. These are **transport failures, not observed
401/403 responses or proof of an authentication requirement**.

### Cache hints, access limits, and reuse rights

Sampled VNDIRECT responses advertised the following `Cache-Control` values:

| Routes                                                                                                      | Observed `max-age` |
|-------------------------------------------------------------------------------------------------------------|--------------------|
| `events`, `news`                                                                                            | 60 seconds         |
| `foreigns`                                                                                                  | 10 seconds         |
| `stock_prices`, `ratios`, `ratios/latest`, `proprietary_trading`, `shareholders`, `industry_classification` | 300 seconds        |

These are HTTP caching hints, not a publication-frequency contract, real-time
guarantee, or numeric request-rate limit. Polling more frequently may simply
retrieve a cached snapshot. No authoritative numeric rate limit or affirmative
market-data redistribution license was verified in the reviewed material.

The indexed [VNDIRECT commercial API product page][vndirect-commercial-api]
returned HTTP 403, so its full terms were not reviewed. DNSE's public developer
pages and SDK availability likewise do not establish a redistribution grant.
Anonymous reachability, an SDK/client's source-code license, and rights to
redistribute market data are separate questions. Module disclaimers do not
resolve provider usage rights.

### Additional integration TODOs

- [ ] Confirm provider terms, production access, supported versions, and data-redistribution rights before selecting new default sources.
- [ ] Define required event coverage and date-filter semantics, including undated and future-effective records; retain source identity and dates.
- [ ] Add contract fixtures for missing pagination totals, latest-ratio `order` validation, successful empty results, duplicate inputs, GraphQL errors, and unknown enum/category values.
- [ ] Reuse per-symbol caching and fetch only misses; deduplicate normalized symbol/metric inputs before batching and coalesce concurrent misses where useful.
- [ ] Choose bounded internal batches without presenting tested batch sizes as server limits; map returned records by their identifiers, not input position.
- [ ] Separate cache policies for profiles, events, completed bars, live snapshots, financial periods, and flows. Do not cache transport failures as missing symbols.
- [ ] Preserve provider report/trading dates and retrieval time independently; avoid merging latest metrics or flows as though they shared one as-of instant.
- [ ] Define adjusted/unadjusted history semantics and verify splits, cash dividends, rounding, corrections, and historical-volume treatment before mixing providers.
- [ ] For GraphQL quotes, define no-trade/auction/off-hours behavior and last-price fallback explicitly; do not treat book updates as executed trades.
- [ ] Independently verify per-trade and depth quantity units, remaining instrument/board coverage, and session/sentinel-price enumerations. Do not generalize the verified cumulative/foreign conversions without fixtures.
- [ ] Investigate volume-definition differences for SHS/QNS and behavior of current-day daily versus minute bars.
- [ ] Add index quote/history adapters using the verified website APIs; validate supported index aliases, point-based prices, snapshot/candle alignment, volume/value units, and off-hours behavior independently of stock adapters.
- [ ] Before exposing sector activity snapshots publicly, independently cross-check aggregate unit conversions, `matchPrice`/`priceChangeToday` meanings, update cadence, off-hours freshness, and missing-data behavior in the MQTT feed.
- [ ] Before adding sector index-level quotes or OHLC history, verify a matching provider series or define synthetic-index weights, base level, historical membership/rebalancing, and corporate-action treatment.
- [ ] Resolve financial item/model definitions, item-specific units, restatements, and publication-time availability before adding fundamental-data models.
- [ ] Keep VNDIRECT classification codes/version separate from DNSE GICS until an authoritative mapping is available.
- [ ] Treat ownership records and news as dated, licensed data; settle privacy, attribution, and content-reuse requirements before exposing them.
- [ ] Evaluate documented calendar, tick, quote, and streaming services only after obtaining appropriate access and validating production payloads.

[vndirect-client]: https://github.com/happywindapp/web_tool/blob/c2c597ffbe40650ed7151222f2edcd93acefca63/src/vn-stock-price-board/js/data/vndirect-finfo-client.js
[dnse-realtime-client]: https://github.com/NhMinh-2610/Breakout_AI/blob/c9563de3e24f7fdc7890786ef20903e9853073ab/breakout_ai/realtime.py
[dnse-catalog]: https://developers.dnse.com.vn/docs/dnse/market-data/
[dnse-corporate-actions]: https://developers.dnse.com.vn/docs/dnse/get-corporate-actions/
[dnse-website-corporate-actions]: https://api-bo.dnse.com.vn/senses-api/corporate-actions?page=1&page_size=1000
[dnse-website-corporate-history]: https://api-bo.dnse.com.vn/senses-api/corporate-actions/history?symbol=FPT&page=1&page_size=20
[dnse-website-client]: https://banggia.dnse.com.vn/_app/immutable/chunks/1e3_Dz6e.js
[dnse-vn30-history]: https://api.dnse.com.vn/chart-api/v2/ohlcs/index?symbol=VN30&resolution=1D&from=1638464400&to=1796230800
[dnse-vn30-minute]: https://api.dnse.com.vn/chart-api/v2/ohlcs/index?symbol=VN30&resolution=1&from=1796230800&to=1796273782
[dnse-banking-sector]: https://api.dnse.com.vn/market-api/gics/sectors/ngan-hang
[dnse-sector-page-client]: https://banggia.dnse.com.vn/_app/immutable/nodes/8.CVZevzDS.js
[dnse-sector-heatmap]: https://banggia.dnse.com.vn/v2/nganh/bieu-do-nhiet?type=value
[dnse-sector-feed-client]: https://banggia.dnse.com.vn/v2/_next/static/chunks/2mny5c8d9slyn.js
[dnse-sector-heatmap-client]: https://banggia.dnse.com.vn/v2/_next/static/chunks/2mu6byo-_1e0y.js
[dnse-sector-heatmap-chart]: https://banggia.dnse.com.vn/v2/_next/static/chunks/2_r69dr121vij.js
[dnse-sector-protobuf-worker]: https://banggia.dnse.com.vn/v2/assets/socketWorker.3c8a27e4.js
[dnse-new-listed]: https://api.dnse.com.vn/market-api/tickers/new-listed?listedDate=2026-11-01&groupType=STOCK
[vndirect-new-listed]: https://api-finfo.vndirect.com.vn/v4/stocks?q=type:STOCK~listedDate:gte:2026-01-01&sort=listedDate:desc&size=5
[hnx-auction-calendar]: https://hnx.vn/vi-vn/dau-gia/lich-dau-gia.html
[dnse-corporate-client]: https://github.com/GoProBros/GreenDragonTrading.NET/blob/bf36731a442a8c6e534ec8af9abd5b35efb2cf7b/GreenDragonTrading.Infrastructure/Services/DnseService.cs
[dnse-sdk-readme]: https://github.com/dnse-tech/openapi-sdk/blob/8ae244f199ae9c82f342e8d409a8762d73af644a/python/README.md
[dnse-sdk-common]: https://github.com/dnse-tech/openapi-sdk/blob/8ae244f199ae9c82f342e8d409a8762d73af644a/python/dnse/api/common.py
[dnse-openapi-spec]: https://github.com/dnse-tech/openapi-sdk/blob/8ae244f199ae9c82f342e8d409a8762d73af644a/spec/dnse-openapi-2026-09-15.yaml
[dnse-priceboard-notes]: https://www.dnse.com.vn/tin-tuc/huong-dan-chi-tiet-cach-doc-bang-gia-chung-khoan
[vndirect-commercial-api]: https://www.vndirect.com.vn/en/institutional-customer/international-markets/apis-white-labeling-2/
