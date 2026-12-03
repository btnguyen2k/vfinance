# Roadmap

Implementation status is tracked here, separately from the
[product overview](../README.md).

## Current status

The package provides packaging and development tooling, private async HTTP
utilities, and async symbol-information, stock-quote, daily-history, index/sector
membership, and current/upcoming corporate-action APIs backed by DNSE/Entrade
for HOSE, HNX, and UPCOM.

## Core capabilities

- [x] Fetch a Vietnamese ticker's information, including company stocks and ETFs.
- [x] Fetch a Vietnamese ticker's quote.
- [x] Fetch a ticker's historical market data.
- [x] Fetch current and upcoming corporate actions, including dividends and share entitlements.
- [ ] Fetch historical corporate actions, new listings, and other market events.

The remaining capabilities require additional data-source adapters and public APIs.
See the [development guide](development.md) for contributor setup and conventions.
