# Point-in-time US stock universe provider assessment

**Status:** Research decision; no paid provider has been purchased or connected.  
**Scope:** US listed common-stock research and survivorship-bias-aware historical evaluation.  
**Decision:** Prefer Massive (formerly Polygon.io) as the first provider to validate, subject to a coverage and licensing proof-of-concept. Do not replace the existing Nasdaq/Yahoo path until the proof-of-concept passes.

## Why this is the next data problem

The application currently records observed Nasdaq screener snapshots from the date the feature was deployed. Those snapshots are useful audit evidence, but they cannot reconstruct historical constituents, delisted companies, ticker changes, or historical listing status.

A provider must therefore supply more than historical prices. We need dated security-master records, stable identity links where available, delisted-security coverage, corporate actions, and a clear licence for the intended use.

## Provider comparison

| Provider | Useful capability | Cost / access observed | Important limitation |
|---|---|---|---|
| **Massive (Polygon.io platform)** | Date-filtered US stock ticker reference endpoint; historical active and delisted records; US stock aggregate history from 2003-09-10; corporate actions. | Stocks Basic is free but has 2 years of price history and 5 API calls/minute. Starter is $29/month (5 years); Developer $79/month (10 years); Advanced $199/month (20+ years). Individual plans are labelled non-professional/personal use. | Historical ticker records are effective-dated using the provider's current maintained database, not a historical copy of what the provider knew on that date. Older records may omit type/exchange fields; filters on those fields can silently exclude real stocks. No single permanent identifier survives every change. |
| **Norgate Data** | Explicit survivorship-bias-free US data; delisted securities and daily historical index constituents. Platinum includes daily prices back to 1990, delisted securities and historical index constituents. | Platinum listed at $630/year; Diamond $787.50/year. Six- or twelve-month subscriptions; Windows-based local database and supported Python integrations. | Historical index membership is excellent for supported indices, but this is not a general downloadable daily security master for every US-listed common stock. Access depends on supported integration; database access ends when subscription lapses. |
| **EOD Historical Data (EODHD)** | Delisted ticker lists and EOD price history; symbol-change history; S&P 500 historical membership information. | Free tier lists 20 API calls/day and one year of EOD history; paid plan details vary by package. | Delisted history depth varies by delisting date. Historical index-membership coverage is uneven: the provider documents reliable S&P 500 membership reconstruction from April 2012, while pre-April-2012 snapshots are incomplete; other indices require separate Marketplace access. |
| **Tiingo** | Long EOD history, corporate actions, and stable permaTicker references for delisted/recycled symbols in fundamentals endpoints. | Power plan listed at $30/month individual; API licence is internal use only. Fundamentals API is an add-on. | Public documentation reviewed does not establish a complete date-by-date US market-wide historical security master/universe suitable for this project's primary survivorship-bias control. |

## Recommendation

Use **Massive as the first proof-of-concept candidate** for the project's intended broad US-market universe, rather than relying only on an index constituent list. Its dated All Tickers endpoint is designed to retrieve the stocks active on a requested date, and its documentation explains how to retrieve inactive/delisted records.

Start with a **time-boxed validation**, not an immediate subscription commitment:

1. Confirm the intended use is within the chosen plan's licence. The currently published individual plans are described as non-professional/personal use; a future customer-facing or commercial product requires a business licence.
2. Test a small set of known cases: a current common stock, a delisted company, a renamed ticker, a merger/acquisition, a share class, an ETF, and a security with sparse older metadata.
3. Request dated universe lists for several dates across the proposed backtest period. Follow all pagination links and record the query date, retrieval time, response metadata and checksum.
4. Do not apply a common-stock type filter or exchange filters to older historical requests until the provider's documented missing-field issue is handled. Missing classification must be represented as unknown, not silently dropped or treated as confirmed common stock.
5. Verify historical prices and split/dividend handling for sample securities against independent evidence. The security-master endpoint and aggregate-history endpoint have different coverage constraints.
6. Compare the resulting security counts and known historical membership against independently documented samples. Record missing and ambiguous securities explicitly.
7. Only then select a subscription tier. Developer ($79/month) gives 10 years of price history; Advanced ($199/month) gives 20+ years. Reference-data history is documented back to 2003-09-10 on paid Stocks plans from Starter upward, but price-history depth remains plan-dependent.

Norgate is the strongest alternative if the project narrows its first rigorous backtest to supported historical indices and prioritizes curated survivorship-bias-free data over a broad daily market universe. Its Platinum plan is also a useful benchmark for validating sample histories. EODHD and Tiingo remain possible supplementary sources, not the default primary universe source on the evidence reviewed.

## Integration design (before writing provider-specific code)

Keep the current modular architecture. Add a provider adapter rather than replacing discovery, storage, or pipeline logic with Massive-specific requests.

Proposed boundary:

- HistoricalUniverseProvider.fetch_universe(as_of_date) returns a page-complete, normalized set of security records and source metadata.
- Preserve raw provider symbol, company name, exchange, security type, active status, delisting date, CIK/FIGI identifiers when supplied, provider update timestamp, retrieval timestamp, and requested as-of date.
- Keep security identity separate from ticker symbol. Tickers can be reused or changed; never use ticker alone as the permanent identity key.
- Store the raw/normalized evidence and a content hash. Keep snapshots immutable and idempotent, as with migration 004.
- Represent classifications as common_stock, non_common, or unknown. Do not convert missing historical fields into a false assertion that a security is not a common stock.
- Keep observed Nasdaq snapshots and provider-reconstructed historical universes distinguishable by source and methodology. Never overwrite one with the other.
- Add provider-specific API credentials only through .env; never commit keys or place them in browser-visible state.
- Retain Yahoo/Nasdaq as the current operational source until the alternative passes tests and an operator explicitly enables it.

## Acceptance criteria for the proof-of-concept

- Historical universe queries are reproducible for the same provider/date/query parameters.
- Pagination is complete; partial pages cannot be mistaken for a complete universe.
- Delisted, renamed, acquired and ticker-reuse cases are represented without conflating symbols and issuers.
- Unknown historical classifications remain visible and are not silently discarded.
- Raw evidence, retrieval time, as-of date, provider/version and content hash are persisted.
- Corporate-action handling is documented and tested against sample split/dividend cases.
- API errors, rate limits and incomplete responses fail clearly; they do not produce a falsely complete snapshot.
- Tests use mocked HTTP responses and never require a paid API key in CI.
- The provider is not enabled for training/backtests until the above checks pass.

## Sources

- Massive pricing: https://massive.com/pricing
- Massive historical ticker/security-master guidance: https://massive.com/knowledge-base/article/does-massive-have-a-downloadable-security-master
- Massive ticker changes and acquisitions: https://massive.com/knowledge-base/article/how-does-massive-handle-ticker-changes-and-acquisitions
- Massive historical price coverage: https://massive.com/knowledge-base/article/how-much-historical-stock-data-does-massive-have
- Norgate pricing: https://norgatedata.com/prices.php
- Norgate data content: https://norgatedata.com/data-content-tables.php
- Norgate historical constituent FAQ: https://norgatedata.com/data-package-faq.php
- EODHD delisted data: https://eodhd.com/financial-apis/delisted-stock-companies-data-2
- EODHD index constituent coverage: https://eodhd.com/financial-apis/stock-etfs-fundamental-data-feeds
- EODHD plans: https://eodhd.com/help/plans
- Tiingo pricing: https://www.tiingo.com/about/pricing
- Tiingo fundamentals and permaTicker: https://www.tiingo.com/documentation/fundamentals

Pricing and product terms can change. Re-check provider pages and obtain the correct written licence before purchasing or distributing data.
