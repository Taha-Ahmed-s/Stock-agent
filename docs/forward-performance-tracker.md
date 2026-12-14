# Forward Performance Tracker

Run from the project root after database migrations have been applied:

```bash
python scripts/update_performance.py
```

The updater checks stored predictions and, once five shared trading sessions
have elapsed, records adjusted-close stock return and SPY benchmark return over
the same entry/exit dates. It also records excess return and simple assumed
round-trip-cost-adjusted returns.

The tracker is an observational forward test, not a historical portfolio
backtest. It does not model position sizing, portfolio exposure, slippage,
market impact, execution timing, or overlapping capital. Results must include
sample sizes and should not be treated as evidence of profitability when the
sample is small.

Predictions without five future shared sessions remain pending and can be
retried. A terminal outcome is recorded once per prediction; corrections to
source prices require an explicit reconciliation process rather than silently
overwriting historical outcomes. Prices come from Yahoo Finance through
yfinance and are not exchange-direct data.
