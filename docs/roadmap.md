# Roadmap

Implementation status is tracked here, separately from the
[product overview](../README.md).

## Current status

The package provides packaging and development tooling, private async HTTP
utilities, and async public APIs for symbol information, stock and index quotes
and daily history, index/exchange membership, sector discovery, membership,
and activity snapshots, and current/upcoming corporate actions for HOSE, HNX,
and UPCOM.

A private adapter also supports historical corporate actions; a standalone
public API for this capability is not yet available.

## Available public capabilities

- [x] Fetch Vietnamese stock and ETF profiles individually or in batches.
- [x] Fetch a Vietnamese ticker's quote.
- [x] Fetch a ticker's daily historical market data.
- [x] Include deduplicated financial corporate actions and price-adjustment references in stock history.
- [x] Fetch index quotes in index points.
- [x] Fetch index daily history in index points.
- [x] Fetch index constituents and exchange-wide symbol lists.
- [x] List supported sectors and fetch sector members.
- [x] Fetch sector activity and price-return snapshots individually or market-wide.
- [x] Fetch current and upcoming corporate actions, including dividends and share entitlements.

## Planned public capabilities

- [ ] Expose standalone historical corporate-action lookups.
- [ ] Fetch sector quotes and history after verifying a matching provider series or defining a synthetic-index methodology.
- [ ] Fetch new listings and other market events.

See the [provider research](research.md) for verified endpoints, coverage, and
limitations. Research findings do not imply an implemented public API.
See the [development guide](development.md) for contributor setup and conventions.
