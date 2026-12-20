# Investor flow, synthetic IBKR Flex

Scenario `investor-flow-v1`. The account `U0000001`, data, prices and tickers `TSTUS`/`TSTEU` are fictitious. Do not run against production or an existing account. From `data-engine`: `PYTHONPATH=. python -m pytest -q tests/test_investor_flow_ibkr.py`. This uses strict local request authentication, an empty disposable SQLite database, and no connection to the network.

To reuse in a local app fixture, create a disposable EUR tenant (Flex owner for the offline XML upload), initialize a plan starting 2026-12-17 (monthly amount 250), and use valuation dates 2026-12-17 and 2026-12-18. Seed an EUR-base/USD-quote conversion of 0.80 EUR per USD on both dates. Repeat with a fresh tenant without the rate, and optionally with only a 40-day-old rate. Submit both XML files in date order using `POST /api/portfolio/import/ibkr/xml` with body `{"xml": "<file contents>"}`, twice for each day. New operations are 2 buys and 2 deposits on day 0, then 2 cash events on day 1. Each duplicate submission adds nothing to the ledger and returns the same snapshot ID.

| Expected with usable FX | Dec 17 | Dec 18 |
| --- | ---: | ---: |
| EUR cash | 1,999 | 2,074 |
| USD cash | 699 | 699 |
| Cash in EUR | 2,558.20 | 2,633.20 |
| Shares (50 each) in EUR | 1,400.00 | 1,490.00 |
| NAV in EUR | 3,958.20 | 4,123.20 |
| External flow in EUR | 3,960 | 75 |

On day 1, TSTUS is 550 USD / 440 EUR, TSTEU is 1,050 EUR. History has six rows, including 1 USD and 1 EUR commission on the respective buys, and a cash withdrawal of -25 EUR. Plan's net flows are 4,035 EUR. The portfolio gained 90 EUR from prices: (4,123.20 − 3,958.20 − 75) / 3,958.20 = 2.2737608%. The tearsheet does not annualize this one-day period or report an XIRR for it. Without usable FX, EUR-only subtotal is 3,124 at day 1; the USD is still reported in native currency and no complete base NAV or return can be inferred. Plan flags incomplete coverage and blocks suggestions.
