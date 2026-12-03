# Roadmap

Implementation status is tracked here, separately from the
[product overview](../README.md).

## Current status

The package provides packaging and development tooling, private async HTTP
utilities, and async public APIs for symbol information, stock quotes and daily
history, index quotes and index/exchange membership, sector discovery and
membership, and current/upcoming corporate actions for HOSE, HNX, and UPCOM.

A private adapter also supports historical corporate actions; a standalone
public API for this capability is not yet available. Index daily-history data
has been verified, but its adapter and public API are not yet implemented.

## Available public capabilities

- [x] Fetch Vietnamese stock and ETF profiles individually or in batches.
- [x] Fetch a Vietnamese ticker's quote.
- [x] Fetch a ticker's daily historical market data.
- [x] Include deduplicated financial corporate actions and price-adjustment references in stock history.
- [x] Fetch index quotes in index points.
- [x] Fetch index constituents and exchange-wide symbol lists.
- [x] List supported sectors and fetch sector members.
- [x] Fetch current and upcoming corporate actions, including dividends and share entitlements.

## Planned public capabilities

- [ ] Expose standalone historical corporate-action lookups.
- [ ] Fetch index daily history using the verified data source.
- [ ] Fetch sector quotes and history after verifying a matching provider series or defining a synthetic-index methodology.
- [ ] Fetch new listings and other market events.

See the [provider research](research.md) for verified endpoints, coverage, and
limitations. Research findings do not imply an implemented public API.
See the [development guide](development.md) for contributor setup and conventions.
