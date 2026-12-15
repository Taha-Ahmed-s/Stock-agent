import numpy as np
import pandas as pd
import pytest

from agent.research import (
    RESEARCH_TARGET_VERSION,
    ResearchDataError,
    build_multi_horizon_targets,
    purged_walk_forward_splits,
)


def prices(values, dates=None):
    dates = pd.bdate_range("2024-01-02", periods=len(values)) if dates is None else dates
    values = np.asarray(values, dtype=float)
    return pd.DataFrame({"Adj Close": values, "Close": values}, index=dates)


def test_builds_direction_and_relative_targets_for_all_horizons():
    dates = pd.bdate_range("2024-01-02", periods=30)
    stock = prices(np.linspace(100, 140, 30), dates)
    benchmark = prices(np.linspace(100, 110, 30), dates)
    result = build_multi_horizon_targets(stock, benchmark, cost=0.0)
    assert RESEARCH_TARGET_VERSION == "dual-objective-shared-session-v1"
    for horizon in (5, 10, 20):
        assert result[f"direction_{horizon}"].dropna().eq(1).all()
        assert result[f"outperform_{horizon}"].dropna().eq(1).all()
        assert result[f"stock_return_{horizon}"].notna().any()
    assert result[["direction_20", "outperform_20"]].iloc[-1].isna().all()


def test_labels_use_only_shared_sessions_and_leave_unmatured_missing():
    stock_dates = pd.bdate_range("2024-01-02", periods=15)
    benchmark_dates = stock_dates.delete([2, 5])
    stock = prices(np.arange(100, 115), stock_dates)
    benchmark = prices(np.arange(100, 113), benchmark_dates)
    result = build_multi_horizon_targets(stock, benchmark, horizons=(5,))
    assert pd.isna(result.iloc[-1]["direction_5"])
    assert pd.isna(result.iloc[-1]["outperform_5"])


def test_rejects_invalid_price_history_and_cost():
    with pytest.raises(ResearchDataError):
        build_multi_horizon_targets(pd.DataFrame(), prices([1, 2, 3]))
    with pytest.raises(ValueError, match="cost"):
        build_multi_horizon_targets(prices([1, 2, 3]), prices([1, 2, 3]), cost=-1)


def test_walk_forward_splits_are_chronological_purged_and_date_grouped():
    dates = list(pd.bdate_range("2020-01-01", periods=160))
    dates = dates + dates
    folds = list(purged_walk_forward_splits(
        dates, n_splits=4, test_size=20, embargo_sessions=20
    ))
    assert len(folds) == 4
    for fold in folds:
        assert fold.train_dates.max() < fold.test_dates.min()
        assert len(set(fold.train_dates).intersection(fold.test_dates)) == 0
        assert (fold.test_dates.min() - fold.train_dates.max()).days > 20
    assert folds[0].train_dates.max() < folds[1].test_dates.min()


def test_walk_forward_rejects_invalid_dates_and_insufficient_history():
    with pytest.raises(ValueError, match="valid timestamps"):
        list(purged_walk_forward_splits(["bad-date"]))
    with pytest.raises(ValueError, match="not enough"):
        list(purged_walk_forward_splits(
            pd.bdate_range("2024-01-01", periods=30),
            n_splits=4, test_size=5, embargo_sessions=20
        ))
