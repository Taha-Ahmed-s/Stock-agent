import numpy as np
import pandas as pd

from agent.discovery import common_stock_symbols
from agent.research import build_research_panel, evaluate_walk_forward
from tests.test_core import sample_prices


def test_common_stock_symbols_accepts_standard_class_shares_and_rejects_other_suffixes():
    assert common_stock_symbols([
        "AAPL", "BRK-B", "BRK-A", "BF-B", "BF-A",
        "XYZ-U", "ABC-P", "WXYZ-W", "bad_symbol", "TOOLONG",
    ]) == ["AAPL", "BRK-B", "BRK-A", "BF-B", "BF-A"]


def test_research_panel_joins_causal_features_and_versioned_labels():
    dates = pd.bdate_range("2022-01-03", periods=320)
    stock = sample_prices(320)
    stock.index = dates
    benchmark = pd.DataFrame({
        "Adj Close": np.linspace(100, 125, 320),
        "Close": np.linspace(100, 125, 320),
    }, index=dates)
    panel = build_research_panel("BRK-B", stock, benchmark, cost=0.0)
    assert not panel.empty
    assert set(panel["ticker"]) == {"BRK-B"}
    assert set(panel["benchmark_ticker"]) == {"SPY"}
    assert set(panel["target_version"]) == {"dual-objective-shared-session-v2"}
    assert {"direction_5", "direction_10", "direction_20",
            "outperform_5", "outperform_10", "outperform_20",
            "label_end_date_20"}.issubset(panel.columns)
    assert panel["direction_20"].notna().any()
    assert panel["direction_20"].isna().any()


def test_walk_forward_evaluation_reports_baseline_and_does_not_save_model():
    rng = np.random.default_rng(11)
    dates = pd.bdate_range("2020-01-01", periods=180)
    rows = []
    for date in dates:
        for ticker in ("AAA", "BBB", "CCC"):
            feature = float(rng.normal())
            target = int(feature + rng.normal(scale=0.5) > 0)
            rows.append({
                "signal_date": date,
                "label_end": date + pd.offsets.BDay(5),
                "feature": feature,
                "target": target,
            })
    result = evaluate_walk_forward(
        pd.DataFrame(rows), "target", ["feature"],
        label_end_column="label_end", n_splits=3, test_size=20,
        embargo_sessions=20, model_kind="logistic",
    )
    assert result["evaluated_folds"] == 3
    assert result["mean_brier_score"] is not None
    assert result["mean_prevalence_baseline_brier"] is not None
    assert len(result["folds"]) == 3
    assert "not a portfolio backtest" in result["warning"]
