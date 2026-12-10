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


def test_evaluate_one_calculates_five_shared_session_excess_return():
    dates = pd.bdate_range("2026-01-02", periods=7)
    stock = prices(dates, [100, 101, 102, 103, 104, 110, 111])
    benchmark = pd.Series([100, 100, 101, 101, 102, 103, 104],
                          index=[stamp.date() for stamp in dates])
    result = performance._evaluate_one(opportunity(), stock, benchmark)
    assert result["status"] == "matured"
    assert result["entry_date"] == date(2026, 1, 2)
    assert result["exit_date"] == dates[5].date()
    assert result["stock_return"] == pytest.approx(0.10)
    assert result["benchmark_return"] == pytest.approx(0.03)
    assert result["excess_return"] == pytest.approx(0.07)
    assert result["cost_adjusted_return"] == pytest.approx(0.098)


def test_evaluate_one_waits_until_five_future_sessions_exist():
    dates = pd.bdate_range("2026-01-02", periods=5)
    stock = prices(dates, [100, 101, 102, 103, 104])
    benchmark = pd.Series([100, 100, 101, 101, 102],
                          index=[stamp.date() for stamp in dates])
    result = performance._evaluate_one(opportunity(), stock, benchmark)
    assert result["status"] == "pending"


def test_evaluate_one_marks_missing_entry_date_unavailable():
    dates = pd.bdate_range("2026-01-05", periods=7)
    stock = prices(dates, [100, 101, 102, 103, 104, 105, 106])
    benchmark = pd.Series([100] * 7, index=[stamp.date() for stamp in dates])
    result = performance._evaluate_one(opportunity(), stock, benchmark)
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
    }
    with patch.object(storage, "connect", return_value=conn):
        storage.record_performance_outcome(1, "AAA", pd.Timestamp("2026-01-02"), result)
    sql, params = conn.calls[0]
    assert sql.count("%s") == len(params) == 20
