import numpy as np
import pandas as pd
import pytest

from agent import research
from agent.research import (
    RESEARCH_TARGET_VERSION, ResearchDataError, build_multi_horizon_targets,
    build_research_panel, evaluate_walk_forward, purged_walk_forward_splits,
)


def prices(values, dates=None):
    dates = pd.bdate_range("2024-01-02", periods=len(values)) if dates is None else dates
    values = np.asarray(values, dtype=float)
    return pd.DataFrame({
        "Open": values, "High": values * 1.01, "Low": values * 0.99,
        "Close": values, "Adj Close": values, "Volume": np.full(len(values), 1_000_000),
    }, index=dates)


def test_builds_direction_and_relative_targets_for_all_horizons():
    dates = pd.bdate_range("2024-01-02", periods=30)
    stock = prices(np.linspace(100, 140, 30), dates)
    benchmark = prices(np.linspace(100, 110, 30), dates)
    result = build_multi_horizon_targets(stock, benchmark, cost=0.0)
    assert RESEARCH_TARGET_VERSION == "dual-objective-shared-session-v2"
    for horizon in (5, 10, 20):
        assert result[f"direction_{horizon}"].dropna().eq(1).all()
        assert result[f"outperform_{horizon}"].dropna().eq(1).all()
        assert result[f"stock_return_{horizon}"].notna().any()
        assert result[f"label_end_date_{horizon}"].notna().any()
    assert result[["direction_20", "outperform_20"]].iloc[-1].isna().all()


def test_labels_use_only_shared_sessions_and_leave_unmatured_missing():
    dates = pd.bdate_range("2024-01-02", periods=15)
    stock = prices(np.arange(100, 115), dates)
    benchmark = prices(np.arange(100, 113), dates.delete([2, 5]))
    result = build_multi_horizon_targets(stock, benchmark, horizons=(5,))
    assert pd.isna(result.iloc[-1]["direction_5"])
    assert pd.isna(result.iloc[-1]["outperform_5"])


def test_rejects_invalid_price_history_cost_and_empty_calendar():
    with pytest.raises(ResearchDataError):
        build_multi_horizon_targets(pd.DataFrame(), prices([1, 2, 3]))
    with pytest.raises(ValueError, match="cost"):
        build_multi_horizon_targets(prices([1, 2, 3]), prices([1, 2, 3]), cost=-1)
    with pytest.raises(ValueError, match="cost"):
        build_multi_horizon_targets(prices([1, 2, 3]), prices([1, 2, 3]), cost=float("nan"))
    stock = prices([1, 2], pd.to_datetime(["2024-01-01", "2024-01-02"]))
    benchmark = prices([1, 2], pd.to_datetime(["2024-02-01", "2024-02-02"]))
    with pytest.raises(ResearchDataError, match="shared"):
        build_multi_horizon_targets(stock, benchmark)


def test_walk_forward_purges_by_sessions_and_actual_label_end_dates():
    dates = pd.bdate_range("2020-01-01", periods=180)
    frame = pd.DataFrame({
        "signal": list(dates) + list(dates),
        "end": list(dates + pd.offsets.BDay(5)) + list(dates + pd.offsets.BDay(20)),
    })
    folds = list(purged_walk_forward_splits(
        frame.signal, n_splits=4, test_size=20,
        embargo_sessions=20, label_end_dates=frame.end,
    ))
    assert len(folds) == 4
    for fold in folds:
        assert (frame.iloc[fold.train_indices].end < fold.test_dates.min()).all()
        assert frame.iloc[fold.train_indices].signal.max() < fold.test_dates.min()
        assert set(fold.train_indices).isdisjoint(set(fold.test_indices))


def test_walk_forward_rejects_bad_or_insufficient_dates_and_alignment():
    with pytest.raises(ValueError, match="valid timestamps"):
        list(purged_walk_forward_splits(["bad-date"]))
    with pytest.raises(ValueError, match="not enough"):
        list(purged_walk_forward_splits(
            pd.bdate_range("2024-01-01", periods=30),
            n_splits=4, test_size=5, embargo_sessions=20
        ))
    with pytest.raises(ValueError, match="align"):
        list(purged_walk_forward_splits(
            pd.bdate_range("2024-01-01", periods=50),
            n_splits=2, test_size=5, label_end_dates=[]
        ))


def test_research_panel_joins_causal_features_and_labels(monkeypatch):
    dates = pd.bdate_range("2023-01-02", periods=260)
    stock = prices(np.linspace(50, 90, len(dates)), dates)
    benchmark = prices(np.linspace(100, 110, len(dates)), dates)
    from agent.market import calculate_features
    monkeypatch.setattr(research, "DEFAULT_HORIZONS", (5,))
    panel = build_research_panel("aapl", stock, benchmark, cost=0.0, horizons=(5,))
    assert not panel.empty
    assert panel.ticker.eq("AAPL").all()
    assert panel.benchmark_ticker.eq("SPY").all()
    assert panel.target_version.eq(RESEARCH_TARGET_VERSION).all()
    assert {"direction_5", "outperform_5", "label_end_date_5", "ret5"}.issubset(panel.columns)


def test_walk_forward_evaluation_runs_and_reports_prevalence_baseline():
    dates = pd.bdate_range("2018-01-01", periods=220)
    rng = np.random.default_rng(7)
    x = rng.normal(size=len(dates))
    y = (x + rng.normal(scale=0.7, size=len(dates)) > 0).astype(int)
    frame = pd.DataFrame({"signal_date": dates, "feature": x, "target": y,
                          "label_end": dates + pd.offsets.BDay(5)})
    result = evaluate_walk_forward(
        frame, "target", ["feature"], label_end_column="label_end",
        n_splits=3, test_size=25, embargo_sessions=20,
    )
    assert result["evaluated_folds"] == 3
    assert result["mean_brier_score"] is not None
    assert result["mean_prevalence_baseline_brier"] is not None
    assert result["warning"].startswith("Research evaluation only")
