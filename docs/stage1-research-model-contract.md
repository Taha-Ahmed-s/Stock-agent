# Stage 1 research model contract and completion boundaries

## Production isolation

This branch adds research and validation capabilities only. The production
scanner, legacy five-session trainer, Streamlit pages, database predictions,
stored forward outcomes, and existing model artifact are not rewritten by the
research module. No research model is promoted automatically.

## Current production baseline

The model uses 12 price/volume features: ret1, ret5, ret20, dist_ma20,
dist_ma50, dist_ma200, rsi14, macd_pct, macd_signal_pct, volatility20,
volume_ratio20, and range_pct.

The legacy target is whether the stock's next-session-entry, subsequent
five-session return exceeds configured round-trip cost. It is not a
market-relative target. The production classifier uses median imputation,
standard scaling, balanced Logistic Regression and sigmoid calibration.
New bundles store feature names, feature-schema version, model version and
target definition. Inference checks stored feature names and probability
shape/range. Legacy bundles without feature names remain readable for backward
compatibility and should be explicitly retrained before schema changes.

## Research target contract

The research module creates six targets for 5, 10 and 20 sessions:

* direction_h: stock return from next shared-session close to the close
  horizon further shared sessions later exceeds round-trip cost.
* outperform_h: stock return minus SPY return over the same dates exceeds
  the same cost.
* label_end_date_h: actual exit date for each matured label.
* Incomplete future outcomes remain missing, never negative.

The signal date is excluded. Entry and exit use shared stock/benchmark sessions,
matching the forward evaluator's entry convention. SPY is the initial benchmark.
Sector-relative targets require a validated historical sector ETF mapping and
are not inferred in this stage.

build_research_panel joins causal price/volume features from the existing
feature function with future labels. It does not fetch data or write to the
production database.

## Validation

purged_walk_forward_splits groups all tickers on a date into the same fold,
uses expanding chronological windows, measures embargo in observed sessions,
and removes training rows whose actual label end date reaches or crosses the
first test date. Use at least 20 embargo sessions for the full target family.

evaluate_walk_forward evaluates Logistic Regression or Random Forest with
preprocessing fitted only on each training fold. It reports fold-level and mean
Brier score, prevalence-baseline Brier, accuracy, AUC when defined, and
top-decile positive rate. It does not save a model or write production data.

## Universe and survivorship limitations

The live discovery path uses current Nasdaq screener membership and records
observed universe snapshots. It does not contain complete historical
point-in-time membership. A snapshot is evidence only for its recorded date;
membership must not be forward-filled or backfilled to dates without a
snapshot. Training on today's surviving companies creates survivorship bias.

The common-stock helper accepts standard ordinary share-class suffixes such
as BRK-B while continuing to exclude common unit, warrant, right and preferred
suffix patterns. Explicit screener security metadata remains the primary
instrument classification source. A symbol-only list cannot conclusively
classify every security.

## Data and feature limitations

* Current features are price/volume-only; no fundamentals, news sentiment,
  sector strength or market-regime features are introduced in Stage 1.
* Fundamental/news features must be timestamped by public availability.
* Yahoo Finance histories are not exchange-direct point-in-time records and
  may be retrospectively adjusted.
* Missing stock/benchmark sessions are not treated as zero returns.
* Current screener membership cannot reconstruct delisted stocks or past
  index constituents.
* Research panels built from a current ticker list remain exploratory.

## Stage 1 exit criteria

Implemented in this branch:
1. Feature-schema metadata and inference compatibility checks.
2. Six direction/outperformance targets at 5, 10 and 20 sessions.
3. Actual label-end dates for purging overlapping future outcomes.
4. Date-grouped expanding walk-forward split and evaluation utilities.
5. Research panel builder using the existing causal feature function.
6. Ordinary class-share ticker eligibility support.
7. Automated CI test workflow.

Still requiring external historical evidence:
1. Complete survivorship-aware point-in-time universe history.
2. Frozen, reproducible historical data from a suitable provider.
3. Actual performance evidence across all six targets on that dataset.
4. Repeatable out-of-sample advantage after costs.

Those evidence-dependent items cannot be manufactured by code changes. Keep
this branch research-only until the data and results are independently reviewed.
Do not replace the production model or enable brokerage execution on the basis
of code tests alone.
