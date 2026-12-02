# Dividend and corporate-action history

Research date: **2026-11-30**. The APIs below are proposals, not implemented
package features.

## Recommendation

Start with a private VNDIRECT adapter for structured dividend and corporate-event
data. Use VSDC or issuer announcements to verify amounts, entitlement ratios, and
dates that the structured feed does not provide.

Do not infer corporate actions from price-history gaps, and do not describe the
result as a complete ledger of dividends actually paid. Source coverage,
scheduled payments, and confirmed execution are separate concerns.

## Sources investigated

| Source                                                                                                                   | Findings                                                                                                                                                                                              | Recommended role                                                                          |
|--------------------------------------------------------------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|-------------------------------------------------------------------------------------------|
| [VNDIRECT events API](https://api-finfo.vndirect.com.vn/v4/events?size=100&sort=effectiveDate:desc&q=code:FPT~locale:VN) | Unauthenticated HTTP 200 responses returned cash dividends, stock dividends, bonus shares, issuance, meetings, and listing changes. Ticker, locale, type, date filters, and pagination were verified. | Initial structured-data adapter, with explicit coverage limitations.                      |
| [DNSE corporate actions](https://developers.dnse.com.vn/docs/dnse/get-corporate-actions/)                                | The documented `GET /market/corporate-actions` feed excludes past events.                                                                                                                             | Upcoming/current events, not historical backfill.                                         |
| [SSI corporate actions](https://developers.ssi.com.vn/docs/api-reference/data-corporateActions)                          | Documents historical retrieval, pagination, and date windows of at most five days. Requires a Bearer token with `data:corporateActions:get`; an unauthenticated request returned HTTP 401.            | Optional authenticated provider. Historical responses were not verified with credentials. |
| [VSDC announcements](https://vsdc.vn/vi/ad/202790)                                                                       | Official announcements provide record dates, payment dates, cash amounts, and entitlement ratios. The inspected source is HTML, not a simple history JSON feed.                                       | Authoritative verification and enrichment.                                                |
| [TCBS legacy dividend endpoint](https://apipubaws.tcbs.com.vn/tcanalysis/v1/ticker/FPT/dividend)                         | Returned a Cloudflare HTTP 403 in the research environment.                                                                                                                                           | Not a reliable default based on this investigation.                                       |

VNDIRECT responses were checked for FPT, VNM, SHS, QNS, and VND. These samples do
not establish complete market-wide coverage or a permanent API contract.

## Verified VNDIRECT request

```text
https://api-finfo.vndirect.com.vn/v4/events?size=100&page=1&sort=effectiveDate:desc&q=code:FPT~locale:VN
```

Verified query components:

- `code:FPT`: ticker filter.
- `locale:VN`: Vietnamese records, avoiding Vietnamese/English duplicates.
- `page=1`, `page=2`, and `size`: pagination. Page 2 returned older records.
- `sort=effectiveDate:desc`: descending effective-date order.
- `type:DIVIDEND`: cash-dividend filter.
- `effectiveDate:gte:2025-01-01~effectiveDate:lte:2025-12-31`: date-range filter.

Combine query predicates with `~`. Build requests with proper URL encoding rather
than interpolating unchecked user input.

Observed event codes:

| Code                     | Observed meaning                                                                              |
|--------------------------|-----------------------------------------------------------------------------------------------|
| `DIVIDEND`               | Cash dividend.                                                                                |
| `STOCKDIV`               | Stock dividend.                                                                               |
| `KINDDIV`                | Bonus shares.                                                                                 |
| `ISSUE`                  | Share issuance; classify as a rights issue only when the details support that interpretation. |
| `MEETING`                | Shareholder meeting.                                                                          |
| `LISTED`                 | Listing/trading changes, including additional shares; not necessarily a new company listing.  |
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

## Normalization and coverage constraints

### Separate dates and execution status

Keep announcement/source-disclosure, ex-dividend, record, payment, and issuance
dates separate. Use optional calendar dates where only a date is reported.

The inspected FPT feed did not expose a dedicated record-date field. Do not
manufacture one as "ex-date plus one day"; weekends and market holidays matter.
Also, a provider's `disclosureDate` is not necessarily the original issuer
announcement date.

Date-field meanings depend on the action. In the verified FPT cash example,
`expiredDate` matched the payment date. In the bonus-share example, it matched the
record date. There is no safe global mapping from this field to one business date.

`actualDate` can contain a future scheduled date. Likewise,
`UPDATE_ACTUAL_DATE` is a source update flag, not proof that a payment completed.
Do not infer "paid" or "executed" solely from a date or update flag.

### Preserve monetary and share-ratio units

VNDIRECT's `dividend=1000` is already **1,000 VND per share**. Do not reuse the
DNSE quote adapter's multiplication by 1,000.

A cash-dividend percentage is based on par value, not dividend yield. A
stock/bonus ratio describes additional shares, not a cash payment. Keep those
meanings distinct and retain the original ratio description when available.

Preserve the dividend fiscal year and payment round: a dividend for one fiscal
year can be paid in the following calendar year, sometimes in several rounds.

### Preserve identity and acknowledge incomplete history

Use provider event IDs for identity. Multiple legitimate payouts or action types
can share an ex-dividend date; do not deduplicate by ticker/date alone. A `newsId`
can also be shared by more than one event.

The inspected FPT dataset contained dated events from 2022 onward. A cash-dividend
query covering 2000 through 2021 returned no records. This establishes only that
the source returned no matching records, not that FPT paid no earlier dividends.
Do not promise complete lifetime or five-year coverage without checking it.

The unauthenticated endpoint is not an established long-term API contract. No
affirmative data-redistribution license was verified. Public accessibility does
not establish commercial reuse or redistribution rights.

## Cross-checked FPT examples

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

## Proposed vfinance integration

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

## Implementation TODOs

- [ ] Confirm provider usage terms and required historical coverage.
- [ ] Add a private `_vndirect` adapter using the existing standard-library async HTTP helper.
- [ ] Implement encoded filters and bounded pagination, including optional metadata and repeated-page guards.
- [ ] Define an immutable event model with explicit units and optional business dates.
- [ ] Normalize verified event types without treating every issuance as a rights issue or every listing change as a new listing.
- [ ] Add public event/dividend wrappers consistent with the existing stock APIs.
- [ ] Decide how to enrich missing dates and verify events against VSDC or issuer announcements.
- [ ] Choose an explicit event-cache freshness policy that accounts for announcements, corrections, and cancellations.
- [ ] Add focused cases for dividends, bonuses, issuance, missing dates, pagination, duplicate identities, same-date payouts, failures, and cancellation.
- [ ] Document actual coverage and limitations; update the roadmap only after implementation.
