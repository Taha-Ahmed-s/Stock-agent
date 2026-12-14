"""Checks persistence SQL shape and current-opportunity selection."""
from unittest.mock import patch
import pandas as pd
from agent import storage

class FakeCursor:
    rowcount = 1
    def fetchall(self): return []
    def fetchone(self): return None

class FakeConn:
    def __init__(self): self.calls = []
    def execute(self, sql, params=None):
        self.calls.append((sql, [params])); return FakeCursor()
    def executemany(self, sql, rows):
        self.calls.append((sql, list(rows))); return FakeCursor()
    def __enter__(self): return self
    def __exit__(self, *a): return False

def check(conn):
    assert conn.calls, "no SQL was executed"
    for sql, rows in conn.calls:
        for params in rows:
            assert sql.count("%s") == len(params), sql

def run(func, *args):
    conn = FakeConn()
    with patch.object(storage, "connect", return_value=conn):
        func(*args)
    check(conn)
    return conn

def test_opportunity_insert_matches_placeholders():
    run(storage.record_opportunity, "AAPL", storage.utcnow(), 0.6, 0.01, 10.0, "WATCHLIST", "x", {"a": 1})

def test_document_insert_matches_placeholders():
    conn = run(storage.save_document, "src", "https://x", "today", "t", "b")
    assert len(conn.calls[0][1][0]) == 9

def test_model_run_insert_matches_placeholders():
    run(storage.record_model_run, "trained", {"a": 1}, "note")

def test_price_insert_handles_nan_and_matches_placeholders():
    frame = pd.DataFrame({"Open": [1.0, float("nan")], "High": [2, 2], "Low": [1, 1], "Close": [1.5, 1.5],
                          "Adj Close": [1.5, 1.5], "Volume": [10, 20]}, index=pd.to_datetime(["2020-01-02", "2020-01-03"]))
    conn = run(storage.save_prices, "AAPL", frame)
    assert conn.calls[0][1][1][2] is None

def test_latest_opportunities_selects_only_newest_per_ticker():
    with patch.object(storage, "fetch_all", return_value=[]) as fetch:
        storage.latest_opportunities(25)
    sql, params = fetch.call_args.args
    assert "NOT EXISTS" in sql
    assert "newer.asof > o.asof" in sql
    assert "newer.asof = o.asof AND newer.id > o.id" in sql
    assert "ORDER BY o.probability DESC" in sql
    assert params == (25,)

def test_latest_opportunities_clamps_limit():
    with patch.object(storage, "fetch_all", return_value=[]) as fetch:
        storage.latest_opportunities(100000)
    assert fetch.call_args.args[1] == (500,)



def test_table_registry_includes_universe_snapshot_tables():
    assert "universe_snapshots" in storage.TABLES
    assert "universe_snapshot_symbols" in storage.TABLES


def test_opportunity_insert_persists_metric_definition_and_version():
    evidence = {
        "return_metric": "observed_trailing_5_session_return_not_forecast",
        "analysis_version": "stage1-return-metric-v2",
    }
    conn = run(
        storage.record_opportunity,
        "AAPL", storage.utcnow(), 0.6, -0.02, 10.0,
        "WATCHLIST", "x", evidence,
    )
    sql, rows = conn.calls[0]
    params = rows[0]
    assert "return_metric,analysis_version" in sql
    assert params[4] == evidence["return_metric"]
    assert params[5] == evidence["analysis_version"]
