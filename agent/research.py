"""Research-only multi-horizon labels, panels, and walk-forward evaluation."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterator, Sequence

import numpy as np
import pandas as pd

DEFAULT_HORIZONS = (5, 10, 20)
RESEARCH_TARGET_VERSION = "dual-objective-shared-session-v2"


class ResearchDataError(ValueError):
    """Unsafe or insufficient research input."""


def _prices(frame: pd.DataFrame, name: str) -> pd.Series:
    if not isinstance(frame, pd.DataFrame) or frame.empty:
        raise ResearchDataError(f"{name} price history is empty")
    column = "Adj Close" if "Adj Close" in frame.columns else "Close"
    if column not in frame.columns:
        raise ResearchDataError(f"{name} requires Adj Close or Close")
    index = pd.to_datetime(frame.index, errors="coerce")
    values = pd.to_numeric(frame[column], errors="coerce").to_numpy(dtype=float)
    series = pd.Series(values, index=index)
    series = series[~series.index.isna()]
    series.index = pd.DatetimeIndex(series.index.date)
    series = series[~series.index.duplicated(keep="last")].sort_index()
    series = series[np.isfinite(series) & (series > 0)]
    if series.empty:
        raise ResearchDataError(f"{name} has no valid positive prices")
    return series


def _horizons(values: Sequence[int]) -> tuple[int, ...]:
    try:
        items = tuple(values)
    except TypeError as exc:
        raise ValueError("horizons must be an iterable of positive integers") from exc
    if not items or any(
        not isinstance(h, (int, np.integer)) or isinstance(h, (bool, np.bool_)) or h < 1
        for h in items
    ):
        raise ValueError("horizons must contain positive integers")
    return tuple(sorted(set(int(h) for h in items)))


def build_multi_horizon_targets(
    stock_frame: pd.DataFrame,
    benchmark_frame: pd.DataFrame,
    cost: float = 0.002,
    horizons: Sequence[int] = DEFAULT_HORIZONS,
) -> pd.DataFrame:
    """Build direction and benchmark-outperformance labels for each signal date.

    Signal date is excluded. Entry is the first shared stock/benchmark session
    after signal; exit is horizon shared sessions after entry. Incomplete future
    labels remain NaN. Outperformance is stock return minus benchmark return
    greater than the supplied round-trip cost.
    """
    if not np.isfinite(cost) or cost < 0:
        raise ValueError("cost must be a finite non-negative decimal")
    horizons = _horizons(horizons)
    stock, benchmark = _prices(stock_frame, "stock"), _prices(benchmark_frame, "benchmark")
    shared = stock.index.intersection(benchmark.index).sort_values()
    if shared.empty:
        raise ResearchDataError("Stock and benchmark have no shared trading sessions")

    rows = []
    for signal_date in stock.index:
        future = shared[shared > signal_date]
        row = {"signal_date": signal_date}
        for horizon in horizons:
            suffix = str(horizon)
            for field in ("direction", "outperform", "stock_return",
                          "benchmark_return", "excess_return", "entry_date",
                          "label_end_date"):
                row[f"{field}_{suffix}"] = np.nan
            if len(future) <= horizon:
                continue
            entry_date, exit_date = future[0], future[horizon]
            stock_return = float(stock.loc[exit_date] / stock.loc[entry_date] - 1)
            benchmark_return = float(
                benchmark.loc[exit_date] / benchmark.loc[entry_date] - 1
            )
            excess_return = stock_return - benchmark_return
            row[f"direction_{suffix}"] = int(stock_return > cost)
            row[f"outperform_{suffix}"] = int(excess_return > cost)
            row[f"stock_return_{suffix}"] = stock_return
            row[f"benchmark_return_{suffix}"] = benchmark_return
            row[f"excess_return_{suffix}"] = excess_return
            row[f"entry_date_{suffix}"] = entry_date
            row[f"label_end_date_{suffix}"] = exit_date
        rows.append(row)
    if not rows:
        raise ResearchDataError("No stock signal dates were available")
    return pd.DataFrame(rows).set_index("signal_date").sort_index()


def build_research_panel(
    ticker: str,
    stock_frame: pd.DataFrame,
    benchmark_frame: pd.DataFrame,
    cost: float = 0.002,
    horizons: Sequence[int] = DEFAULT_HORIZONS,
    benchmark_ticker: str = "SPY",
) -> pd.DataFrame:
    """Join causal price/volume features with forward labels for one ticker."""
    from .market import calculate_features

    ticker = str(ticker or "").strip().upper()
    benchmark_ticker = str(benchmark_ticker or "").strip().upper()
    if not ticker or not benchmark_ticker:
        raise ValueError("ticker and benchmark_ticker are required")
    features = calculate_features(stock_frame).drop(columns=["close"], errors="ignore")
    features.index = pd.to_datetime(features.index, errors="coerce").normalize()
    features = features.loc[~features.index.isna()]
    features = features[~features.index.duplicated(keep="last")].sort_index()
    targets = build_multi_horizon_targets(
        stock_frame, benchmark_frame, cost=cost, horizons=horizons
    )
    targets.index = pd.to_datetime(targets.index).normalize()
    panel = features.join(targets, how="inner").replace([np.inf, -np.inf], np.nan)
    panel = panel.dropna(subset=list(features.columns))
    panel.insert(0, "ticker", ticker)
    panel.insert(1, "signal_date", panel.index)
    panel["target_version"] = RESEARCH_TARGET_VERSION
    panel["benchmark_ticker"] = benchmark_ticker
    return panel.reset_index(drop=True)


@dataclass(frozen=True)
class WalkForwardFold:
    fold: int
    train_indices: np.ndarray
    test_indices: np.ndarray
    train_dates: pd.DatetimeIndex
    test_dates: pd.DatetimeIndex


def purged_walk_forward_splits(
    dates,
    n_splits: int = 4,
    test_size: int | None = None,
    embargo_sessions: int = 20,
    label_end_dates=None,
) -> Iterator[WalkForwardFold]:
    """Expanding date-grouped folds with trading-session and label-overlap purging.

    Dates may repeat for multiple tickers. Label end dates, if supplied, must
    align row-for-row; training rows whose labels reach the first test date are
    excluded. Embargo is measured in distinct observed dates, not calendar days.
    """
    if not isinstance(n_splits, int) or isinstance(n_splits, bool) or n_splits < 1:
        raise ValueError("n_splits must be a positive integer")
    if not isinstance(embargo_sessions, int) or isinstance(embargo_sessions, bool) or embargo_sessions < 0:
        raise ValueError("embargo_sessions must be a non-negative integer")
    parsed = pd.to_datetime(pd.Index(dates), errors="coerce")
    if parsed.isna().any():
        raise ValueError("dates must all be valid timestamps")
    row_dates = pd.DatetimeIndex(parsed.normalize())
    unique = row_dates.unique().sort_values()
    if test_size is None:
        test_size = max(1, len(unique) // (n_splits + 2))
    if not isinstance(test_size, int) or isinstance(test_size, bool) or test_size < 1:
        raise ValueError("test_size must be a positive integer")
    first_start = len(unique) - n_splits * test_size
    if first_start - embargo_sessions <= 0:
        raise ValueError("not enough distinct dates for requested folds and embargo")

    ends = None
    if label_end_dates is not None:
        if len(label_end_dates) != len(row_dates):
            raise ValueError("label_end_dates must align with dates row-for-row")
        ends = pd.DatetimeIndex(pd.to_datetime(pd.Index(label_end_dates), errors="coerce")).normalize()
        if ends.isna().any():
            raise ValueError("label_end_dates must contain valid timestamps")

    positions = pd.Series(np.arange(len(unique)), index=unique)
    row_positions = row_dates.map(positions).to_numpy(dtype=int)
    for number in range(n_splits):
        start = first_start + number * test_size
        stop = min(start + test_size, len(unique))
        test_dates = unique[start:stop]
        first_test_date = test_dates[0]
        train_mask = row_positions < (start - embargo_sessions)
        if ends is not None:
            train_mask &= np.asarray(ends < first_test_date)
        train_indices = np.flatnonzero(train_mask)
        test_indices = np.flatnonzero(np.isin(row_dates, test_dates))
        if not len(train_indices) or not len(test_indices):
            raise ValueError(f"fold {number + 1} has no rows after purging")
        train_dates = row_dates.take(train_indices).unique().sort_values()
        yield WalkForwardFold(
            number + 1, train_indices, test_indices, train_dates, test_dates
        )


def evaluate_walk_forward(
    dataset: pd.DataFrame,
    target_column: str,
    feature_columns: Sequence[str],
    date_column: str = "signal_date",
    label_end_column: str | None = None,
    n_splits: int = 4,
    test_size: int | None = None,
    embargo_sessions: int = 20,
    model_kind: str = "logistic",
) -> dict:
    """Evaluate logistic or random-forest classification without saving artifacts."""
    from sklearn.ensemble import RandomForestClassifier
    from sklearn.impute import SimpleImputer
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import accuracy_score, brier_score_loss, roc_auc_score
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import StandardScaler

    if not isinstance(dataset, pd.DataFrame) or dataset.empty:
        raise ValueError("dataset must be a non-empty DataFrame")
    features = list(feature_columns)
    required = set(features + [target_column, date_column])
    if label_end_column:
        required.add(label_end_column)
    missing = sorted(required.difference(dataset.columns))
    if missing:
        raise ValueError(f"dataset is missing required columns: {missing}")
    if not features:
        raise ValueError("at least one feature column is required")
    if model_kind not in {"logistic", "random_forest"}:
        raise ValueError("model_kind must be 'logistic' or 'random_forest'")

    work = dataset.copy().reset_index(drop=True)
    work[target_column] = pd.to_numeric(work[target_column], errors="coerce")
    work = work.loc[work[target_column].isin([0, 1])].copy()
    work[date_column] = pd.to_datetime(work[date_column], errors="coerce")
    if work[date_column].isna().any():
        raise ValueError("dataset contains invalid observation dates")
    if label_end_column:
        work[label_end_column] = pd.to_datetime(work[label_end_column], errors="coerce")
        work = work.loc[work[label_end_column].notna()].copy()
    work = work.reset_index(drop=True)
    if work.empty:
        raise ValueError("no mature binary-labelled rows available for evaluation")

    folds = purged_walk_forward_splits(
        work[date_column], n_splits=n_splits, test_size=test_size,
        embargo_sessions=embargo_sessions,
        label_end_dates=work[label_end_column] if label_end_column else None,
    )
    reports = []
    for fold in folds:
        train, test = work.iloc[fold.train_indices], work.iloc[fold.test_indices]
        y_train, y_test = train[target_column].astype(int), test[target_column].astype(int)
        if y_train.nunique() < 2:
            reports.append({"fold": fold.fold, "status": "skipped_single_class_training"})
            continue
        if model_kind == "logistic":
            estimator = Pipeline([
                ("imputer", SimpleImputer(strategy="median")),
                ("scaler", StandardScaler()),
                ("classifier", LogisticRegression(
                    max_iter=2000, class_weight="balanced", random_state=42
                )),
            ])
        else:
            estimator = Pipeline([
                ("imputer", SimpleImputer(strategy="median")),
                ("classifier", RandomForestClassifier(
                    n_estimators=300, min_samples_leaf=10,
                    class_weight="balanced_subsample", random_state=42, n_jobs=-1,
                )),
            ])
        estimator.fit(train[features], y_train)
        probability = estimator.predict_proba(test[features])[:, 1]
        ranked = test.assign(_probability=probability)
        top = ranked.nlargest(max(1, int(np.ceil(len(ranked) * 0.10))), "_probability")
        prevalence = float(y_train.mean())
        reports.append({
            "fold": fold.fold, "status": "evaluated",
            "train_rows": int(len(train)), "test_rows": int(len(test)),
            "train_start": str(fold.train_dates.min().date()),
            "train_end": str(fold.train_dates.max().date()),
            "test_start": str(fold.test_dates.min().date()),
            "test_end": str(fold.test_dates.max().date()),
            "brier_score": float(brier_score_loss(y_test, probability)),
            "prevalence_baseline_brier": float(
                brier_score_loss(y_test, np.full(len(y_test), prevalence))
            ),
            "accuracy": float(accuracy_score(y_test, probability >= 0.5)),
            "roc_auc": (
                float(roc_auc_score(y_test, probability)) if y_test.nunique() == 2 else None
            ),
            "test_positive_rate": float(y_test.mean()),
            "top_decile_positive_rate": float(top[target_column].mean()),
        })
    valid = [item for item in reports if item["status"] == "evaluated"]
    def mean_metric(key):
        values = [item[key] for item in valid if item.get(key) is not None]
        return float(np.mean(values)) if values else None
    return {
        "target": target_column, "model_kind": model_kind,
        "folds": reports, "evaluated_folds": len(valid),
        "mean_brier_score": mean_metric("brier_score"),
        "mean_prevalence_baseline_brier": mean_metric("prevalence_baseline_brier"),
        "mean_accuracy": mean_metric("accuracy"),
        "mean_roc_auc": mean_metric("roc_auc"),
        "warning": "Research evaluation only; not a portfolio backtest and not a correction for survivorship bias.",
    }
