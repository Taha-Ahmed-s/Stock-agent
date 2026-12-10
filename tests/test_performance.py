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
    dates = pd.bdate_range("2026-01-05", periods=7)
    stock = prices(dates, [100, 101, 102, 103, 104, 105, 106])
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


def test_performance_summary_returns_decision_and_probability_groups():
    with patch.object(storage, "fetch_all", side_effect=[[{"decision": "WATCHLIST"}], [{"probability_bucket": "70%+"}]]) as fetch:
        result = storage.performance_summary()
    assert result["by_decision"][0]["decision"] == "WATCHLIST"
    assert result["by_probability"][0]["probability_bucket"] == "70%+"
    assert fetch.call_count == 2
    assert "observations" in fetch.call_args_list[0].args[0]
    assert "win_rate" in fetch.call_args_list[0].args[0]
    assert "probability_bucket" in fetch.call_args_list[1].args[0]


def test_outcome_insert_has_matching_placeholders():
    class Cursor:
        rowcount = 1

    class Connection:
        def __init__(self):
            self.calls = []

        def execute(self, sql, params):
            self.calls.append((sql, params))
            return Cursor()

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    conn = Connection()
    result = {
        "status": "matured", "entry_date": date(2026, 1, 5),
        "exit_date": date(2026, 1, 12), "entry_price": 100.0,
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
    assert sql.count("%s") == len(params) == 20
