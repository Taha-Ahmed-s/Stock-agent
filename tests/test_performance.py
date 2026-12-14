import json
from datetime import date
from unittest.mock import patch

import pandas as pd
import pytest

from agent import performance, storage


def prices(dates, values):
    return pd.DataFrame(
        {"Adj Close": values, "Close": values},
        index=pd.to_datetime(dates),
    )


def opportunity():
    return {
        "id": 7,
        "ticker": "AAA",
        "asof": pd.Timestamp("2026-01-02"),
        "decision": "RESEARCH_CANDIDATE",
        "probability": 0.75,
        "evidence_json": json.dumps({"last_price_date": "2026-01-02"}),
    }


def test_evaluate_one_enters_next_shared_session_and_exits_five_sessions_later():
    dates = pd.bdate_range("2026-01-02", periods=7)
    stock = prices(dates, [100, 101, 102, 103, 104, 110, 111])
    benchmark = pd.Series([100, 100, 101, 101, 102, 103, 104],
                          index=[stamp.date() for stamp in dates])
    result = performance._evaluate_one(opportunity(), stock, benchmark)
    assert result["status"] == "matured"
    assert result["entry_date"] == dates[1].date()
    assert result["exit_date"] == dates[6].date()
    assert result["entry_price"] == 101
    assert result["stock_return"] == pytest.approx(111 / 101 - 1)
    assert result["benchmark_return"] == pytest.approx(104 / 100 - 1)
    assert result["excess_return"] == pytest.approx(result["stock_return"] - result["benchmark_return"])
    assert result["cost_adjusted_return"] == pytest.approx(result["stock_return"] - 0.002)
    assert "next shared trading-session close" in result["entry_rule"]


def test_evaluate_one_waits_until_five_sessions_after_next_session_entry():
    dates = pd.bdate_range("2026-01-02", periods=6)
    stock = prices(dates, [100, 101, 102, 103, 104, 105])
    benchmark = pd.Series([100] * 6, index=[stamp.date() for stamp in dates])
    result = performance._evaluate_one(opportunity(), stock, benchmark)
    assert result["status"] == "pending"


def test_evaluate_one_keeps_missing_stock_entry_date_pending_for_retry():
    dates = pd.bdate_range("2026-01-02", periods=7)
    # The stock provider has only the signal-day bar; benchmark history exists,
    # but no shared post-signal session is available yet.
    stock = prices([dates[0]], [100])
    benchmark = pd.Series([100] * 7, index=[stamp.date() for stamp in dates])
    result = performance._evaluate_one(opportunity(), stock, benchmark)
    assert result["status"] == "pending"
    assert "No shared session" in result["reason"]



def test_evaluate_one_marks_malformed_evidence_unavailable():
    row = opportunity()
    row["evidence_json"] = "{not-json"
    dates = pd.bdate_range("2026-01-02", periods=7)
    result = performance._evaluate_one(
        row,
        prices(dates, [100] * 7),
        pd.Series([100] * 7, index=[stamp.date() for stamp in dates]),
    )
    assert result["status"] == "unavailable"


def test_update_pending_outcomes_records_matured_and_keeps_pending_retryable():
    row = opportunity()
    dates = pd.bdate_range("2026-01-02", periods=7)
    stock = prices(dates, [100, 101, 102, 103, 104, 110, 111])
    benchmark_frame = prices(dates, [100, 100, 101, 101, 102, 103, 104])
    with patch.object(performance, "pending_opportunities", return_value=[row]), \
         patch.object(performance.market, "download_history",
                      side_effect=[benchmark_frame, stock]), \
         patch.object(performance, "record_performance_outcome") as record:
        counts = performance.update_pending_outcomes()
    assert counts == {"checked": 1, "matured": 1, "unavailable": 0, "pending": 0}
    assert record.call_args.args[0] == 7


def test_pending_opportunities_sql_is_idempotent_and_ordered():
    with patch.object(storage, "fetch_all", return_value=[]) as fetch:
        storage.pending_opportunities(20)
    sql, params = fetch.call_args.args
    assert "LEFT JOIN performance_outcomes" in sql
    assert "p.id IS NULL" in sql
    assert "ORDER BY o.asof ASC, o.id ASC" in sql
    assert params == (20,)


def test_outcome_insert_has_matching_placeholders():
    class Cursor:
        rowcount = 1
    class Connection:
        def __init__(self): self.calls = []
        def execute(self, sql, params): self.calls.append((sql, params)); return Cursor()
        def __enter__(self): return self
        def __exit__(self, *args): return False
    conn = Connection()
    result = {
        "status": "matured", "entry_date": date(2026, 1, 2),
        "exit_date": date(2026, 1, 9), "entry_price": 100.0,
        "exit_price": 105.0, "benchmark_ticker": "SPY",
        "benchmark_entry_price": 100.0, "benchmark_exit_price": 102.0,
        "stock_return": .05, "benchmark_return": .02, "excess_return": .03,
        "cost_adjusted_return": .048, "cost_adjusted_excess_return": .028,
        "horizon_sessions": 5, "price_source": "fixture",
        "entry_rule": "next shared trading-session close after signal price date",
    }
    with patch.object(storage, "connect", return_value=conn):
        storage.record_performance_outcome(1, "AAA", pd.Timestamp("2026-01-02"), result)
    sql, params = conn.calls[0]
    assert sql.count("%s") == len(params) == 21


from agent.performance import wilson_interval, get_decision_quality_report


def test_wilson_interval_handles_empty_and_full_win_samples():
    assert wilson_interval(0, 0) == (None, None)
    low, high = wilson_interval(10, 10)
    assert 0 < low < 1
    assert low < high <= 1


def test_wilson_interval_contains_observed_rate():
    low, high = wilson_interval(6, 10)
    assert low < 0.6 < high


def test_decision_quality_report_adds_sample_aware_win_rates():
    decision_rows = [{
        "group_name": "RESEARCH_CANDIDATE", "observations": 10, "wins": 6,
        "avg_cost_adjusted_return": 0.01,
        "avg_cost_adjusted_excess_return": 0.005,
        "avg_benchmark_return": 0.002,
    }]
    bucket_rows = [{
        "group_name": "0.70-0.799", "observations": 4, "wins": 3,
        "avg_cost_adjusted_return": 0.02,
        "avg_cost_adjusted_excess_return": 0.01,
        "avg_benchmark_return": 0.003,
    }]
    coverage = {"predictions": 20, "matured": 14, "unavailable": 1, "pending": 5}
    with patch("agent.storage.decision_quality_rows", side_effect=[decision_rows, bucket_rows]), \
         patch("agent.storage.performance_outcome_counts", return_value=coverage):
        report = get_decision_quality_report()
    row = report["by_decision"][0]
    assert row["win_rate"] == 0.6
    assert row["win_rate_95ci_low"] < 0.6 < row["win_rate_95ci_high"]
    assert report["by_probability"][0]["win_rate"] == 0.75
    assert report["coverage"]["pending"] == 5


def test_decision_quality_rows_rejects_unknown_grouping():
    with pytest.raises(ValueError, match="group_by"):
        storage.decision_quality_rows("ticker")


def test_probability_bucket_query_has_matured_filter_and_ordered_bands():
    with patch.object(storage, "fetch_all", return_value=[]) as fetch:
        storage.decision_quality_rows("probability")
    sql = fetch.call_args.args[0]
    assert "p.status = 'matured'" in sql
    assert "o.probability < 0.50" in sql
    assert "o.probability < 0.80" in sql
    assert "ORDER BY MIN(o.probability) ASC" in sql
    assert "ORDER BY CASE WHEN o.probability" not in sql


def test_performance_outcome_coverage_counts_pending_predictions():
    with patch.object(storage, "fetch_all", return_value=[{
        "predictions": 12, "matured": 7, "unavailable": 1, "pending": 4
    }]) as fetch:
        counts = storage.performance_outcome_counts()
    assert counts["predictions"] == 12
    assert counts["matured"] == 7
    assert counts["pending"] == 4
    assert "LEFT JOIN performance_outcomes" in fetch.call_args.args[0]
