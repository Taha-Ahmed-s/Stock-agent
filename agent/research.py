"""Research-only multi-horizon labels and purged walk-forward splits.

This module is intentionally not imported by the production scanner or legacy
five-session trainer. It provides reproducible targets for model experiments
without changing existing stored predictions or production decisions.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterator, Sequence

import numpy as np
import pandas as pd

DEFAULT_HORIZONS = (5, 10, 20)
RESEARCH_TARGET_VERSION = "dual-objective-shared-session-v1"


class ResearchDataError(ValueError):
    """Raised when supplied histories cannot safely support research labels."""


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


def build_multi_horizon_targets(
    stock_frame: pd.DataFrame,
    benchmark_frame: pd.DataFrame,
    cost: float = 0.002,
    horizons: Sequence[int] = DEFAULT_HORIZONS,
) -> pd.DataFrame:
    """Return one row per stock signal date with six future binary labels.

    Signal date is excluded. Entry is the first shared stock/benchmark session
    after the signal date; exit is `horizon` shared sessions after entry. Direction
    is positive stock return after the supplied round-trip cost. Outperformance
    is positive stock-minus-benchmark return after the same cost. Outcomes that
    have not matured are NaN, never silently labelled negative.
    """
    if not np.isfinite(cost) or cost < 0:
        raise ValueError("cost must be a finite non-negative decimal")
    normalized = tuple(sorted(set(horizons)))
    if not normalized or any(
        not isinstance(h, int) or isinstance(h, bool) or h < 1 for h in normalized
    ):
        raise ValueError("horizons must contain positive integers")

    stock = _prices(stock_frame, "stock")
    benchmark = _prices(benchmark_frame, "benchmark")
    shared = stock.index.intersection(benchmark.index).sort_values()
    rows = []
    for signal_date in stock.index:
        future = shared[shared > signal_date]
        row = {"signal_date": signal_date}
        for horizon in normalized:
            suffix = str(horizon)
            row[f"direction_{suffix}"] = np.nan
            row[f"outperform_{suffix}"] = np.nan
            row[f"stock_return_{suffix}"] = np.nan
            row[f"benchmark_return_{suffix}"] = np.nan
            row[f"excess_return_{suffix}"] = np.nan
            if len(future) <= horizon:
                continue
            entry_date = future[0]
            exit_date = future[horizon]
            stock_return = float(stock.loc[exit_date] / stock.loc[entry_date] - 1.0)
            benchmark_return = float(
                benchmark.loc[exit_date] / benchmark.loc[entry_date] - 1.0
            )
            excess_return = stock_return - benchmark_return
            row[f"direction_{suffix}"] = int(stock_return > cost)
            row[f"outperform_{suffix}"] = int(excess_return > cost)
            row[f"stock_return_{suffix}"] = stock_return
            row[f"benchmark_return_{suffix}"] = benchmark_return
            row[f"excess_return_{suffix}"] = excess_return
        rows.append(row)
    if not rows:
        raise ResearchDataError("No stock signal dates were available")
    result = pd.DataFrame(rows).set_index("signal_date").sort_index()
    result.index.name = "signal_date"
    return result


@dataclass(frozen=True)
class WalkForwardFold:
    fold: int
    train_dates: pd.DatetimeIndex
    test_dates: pd.DatetimeIndex


def purged_walk_forward_splits(
    dates,
    n_splits: int = 4,
    test_size: int | None = None,
    embargo_sessions: int = 20,
) -> Iterator[WalkForwardFold]:
    """Yield expanding chronological folds with a gap before each test block.

    `dates` may contain repeated dates for multiple tickers. Splits are made on
    unique normalized dates, so a date can never appear in both train and test.
    The caller should set embargo_sessions to at least the maximum label horizon.
    """
    if n_splits < 1 or embargo_sessions < 0:
        raise ValueError("n_splits must be positive and embargo_sessions non-negative")
    parsed = pd.to_datetime(pd.Index(dates), errors="coerce")
    if parsed.isna().any():
        raise ValueError("dates must all be valid timestamps")
    unique = pd.DatetimeIndex(parsed.normalize().unique()).sort_values()
    if test_size is None:
        test_size = max(1, len(unique) // (n_splits + 2))
    if test_size < 1:
        raise ValueError("test_size must be positive")
    first_test_start = len(unique) - n_splits * test_size
    if first_test_start - embargo_sessions <= 0:
        raise ValueError("not enough distinct dates for requested folds and embargo")

    for fold in range(n_splits):
        test_start = first_test_start + fold * test_size
        test_end = min(test_start + test_size, len(unique))
        train_end = test_start - embargo_sessions
        if train_end <= 0:
            raise ValueError("fold has no training dates after embargo")
        train_dates = unique[:train_end]
        test_dates = unique[test_start:test_end]
        if len(test_dates) == 0:
            continue
        yield WalkForwardFold(fold + 1, train_dates, test_dates)
