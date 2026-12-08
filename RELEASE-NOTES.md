# vfinance Release Notes

## 2026-12-08 - v0.3.4

### Fixed/Improvements

- Patch(corp-action): handle cases where share ratio is missing in DNSE corporate-action details

## 2026-12-05 - v0.3.3

### Added/Refactoring/Deprecation

- Feat(http): add configurable retries with exponential backoff

## 2026-12-05 - v0.3.2

### Added/Refactoring/Deprecation

- Feat(stocks): support configurable profile batch sizes

## 2026-12-05 - v0.3.1

### Fixed/Improvements

- Fix(events): parse comma and dot decimals in corporate actions
- Patch(stocks): adjust profile batch pauses

## 2026-12-04 - v0.3.0

### Added/Refactoring/Deprecation

- Feat(events): add upcoming corporate action lookup
- Feat(indices): add API to return supported sector slugs and names
- Feat(indices): add daily index history lookup
- Feat(indices): add index quote lookup
- Feat(sectors): add sector snapshot lookups
- Feat(stocks): add corporate actions and price adjustments to history

### Fixed/Improvements

- Patch(events): include subscription prices for share issuances

## 2026-12-02 - v0.2.0

### Added/Refactoring/Deprecation

- Feat(indices): add VN market index and exchange membership lookup
- Feat(indices): add VN market sector membership lookup
- Feat(stocks): add bulk profile lookup

## 2026-11-30 - v0.1.0

### Added/Refactoring/Deprecation

- Feat(stocks): add Vietnamese daily stock history
- Feat(stocks): add Vietnamese market symbol profiles
- Feat(stocks): add Vietnamese stock quotes
