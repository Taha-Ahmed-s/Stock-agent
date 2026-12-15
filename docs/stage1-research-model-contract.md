# Stage 1 research model contract

## Scope and production isolation

This branch adds research utilities only. `agent/research.py` is not imported by
`agent.analyzer`, `agent.pipeline`, the Streamlit application, or the legacy
five-session trainer. Existing model artifacts, production decisions, database
rows, and forward outcomes are not rewritten.

## Current production baseline

The uploaded source snapshot uses 12 price/volume features: `ret1`, `ret5`,
`ret20`, `dist_ma20`, `dist_ma50`, `dist_ma200`, `rsi14`, `macd_pct`,
`macd_signal_pct`, `volatility20`, `volume_ratio20`, and `range_pct`.

The legacy target is a binary indicator that the stock's next-session-entry,
subsequent five-session return exceeds the configured round-trip cost. It is not
a benchmark-relative target. The production classifier is a median-imputed,
standard-scaled Logistic Regression model with balanced class weights and
sigmoid calibration. The current saved artifact uses the global feature list
at inference time and does not enforce a persisted feature-schema version.

## Research target definitions

`build_multi_horizon_targets` creates direction and benchmark-outperformance
labels for 5, 10, and 20 sessions. It uses adjusted close when available,
excludes the signal date, enters on the first session shared by the stock and
benchmark after the signal, and exits `horizon` shared sessions after entry.

* `direction_h`: stock return is greater than the configured round-trip cost.
* `outperform_h`: stock return minus benchmark return is greater than that cost.
* Unmatured outcomes are NaN, not negative labels.

SPY can be supplied as the benchmark initially. Sector-relative labels should be
added as a separately named target family after sector ETF mappings and historical
availability have been validated.

## Validation contract

`purged_walk_forward_splits` groups repeated ticker observations by normalized
calendar date, uses expanding training windows, and leaves an embargo gap before
each test block. The caller must set the embargo to at least the maximum target
horizon (20 sessions for the complete research task family). For stricter
purging, observations whose label exit date overlaps a test interval must also
be removed using their actual label end dates; this utility's fixed embargo is a
conservative date-gap primitive, not a complete portfolio backtest.

## Known data risks requiring point-in-time inputs

* Current-universe historical downloads can create survivorship bias.
* Current Nasdaq screener membership is not a historical constituent universe.
* Fundamental and news features must be timestamped by publication/availability,
  not fiscal period end or later-corrected vendor timestamp.
* Stock and benchmark price calendars must be aligned; missing sessions must not
  be treated as zero returns.
* Corporate-action-adjusted price histories can be revised by vendors. A
  reproducible training dataset should eventually be snapshotted and versioned.
* Existing Yahoo Finance downloads are not an exchange-direct historical feed.

## Exit criteria before replacing production

1. Build and freeze a point-in-time, survivorship-aware research dataset.
2. Run all six targets with at least 20-session label purging and date-grouped
   walk-forward validation.
3. Compare Logistic Regression, simple momentum and other candidate models on
   identical folds and samples.
4. Report calibration, ranking, cost-adjusted return, benchmark excess return,
   drawdown, coverage, and regime-specific performance.
5. Review model and feature versions, then separately approve any production
   integration. No live brokerage execution is in scope.
