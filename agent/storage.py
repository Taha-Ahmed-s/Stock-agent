"""Persistence functions (MySQL). Public function names match the original SQLite version."""
import hashlib
import json
import logging
import math
from datetime import datetime, timezone
from .db import connect, fetch_all

log = logging.getLogger(__name__)

TABLES = ("raw_documents", "prices", "opportunities", "model_runs", "performance_outcomes")

_DOC_SQL = ("INSERT INTO raw_documents "
            "(source,url,url_sha256,published_at,retrieved_at,title,body,body_sha256,verification_status) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) ON DUPLICATE KEY UPDATE id=id")

_PRICE_SQL = ("INSERT INTO prices "
              "(ticker,price_date,open_price,high_price,low_price,close_price,adj_close,volume,source,retrieved_at) "
              "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) "
              "ON DUPLICATE KEY UPDATE open_price=VALUES(open_price), high_price=VALUES(high_price), "
              "low_price=VALUES(low_price), close_price=VALUES(close_price), adj_close=VALUES(adj_close), "
              "volume=VALUES(volume), retrieved_at=VALUES(retrieved_at)")

_OPP_SQL = ("INSERT INTO opportunities "
            "(ticker,asof,probability,expected_return,risk_score,decision,explanation,evidence_json) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s)")

_RUN_SQL = "INSERT INTO model_runs (created_at,status,metrics_json,note) VALUES (%s,%s,%s,%s)"


def utcnow():
    """Naive UTC datetime (MySQL DATETIME has no timezone)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def sha256_text(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _doc_row(source, url, published_at, title, body, status, retrieved):
    return (source[:191], url, sha256_text(url), (published_at or "")[:100], retrieved,
            title, body, sha256_text(body), status)


def save_documents(rows):
    """rows: iterable of (source, url, published_at, title, body, status)."""
    retrieved = utcnow()
    data = [_doc_row(s, u, p, t, b, st, retrieved) for s, u, p, t, b, st in rows]
    if not data:
        return 0
    with connect() as con:
        con.executemany(_DOC_SQL, data)
    return len(data)


def save_document(source, url, published_at, title, body, status="unverified"):
    save_documents([(source, url, published_at, title, body, status)])
    return sha256_text(body)


def _number(value):
    try:
        if value is None:
            return None
        number = float(value)
        return number if math.isfinite(number) else None
    except (TypeError, ValueError):
        return None


def save_prices(ticker, frame, source="Yahoo Finance via yfinance"):
    if frame is None or frame.empty:
        return 0
    retrieved = utcnow()
    rows = []
    for idx, row in frame.iterrows():
        rows.append((ticker, idx.date(), _number(row.get("Open")), _number(row.get("High")),
                     _number(row.get("Low")), _number(row.get("Close")), _number(row.get("Adj Close")),
                     _number(row.get("Volume")), source, retrieved))
    with connect() as con:
        con.executemany(_PRICE_SQL, rows)
    return len(rows)


def record_opportunity(ticker, asof, probability, expected_return, risk_score,
                       decision, explanation, evidence):
    with connect() as con:
        con.execute(_OPP_SQL, (ticker, asof, probability, expected_return, risk_score,
                               decision, explanation, json.dumps(evidence, default=str)))


def record_model_run(status, metrics, note):
    with connect() as con:
        con.execute(_RUN_SQL, (utcnow(), status, json.dumps(metrics), str(note)))


def latest_opportunities(limit=100):
    """Return only each ticker's newest opportunity, then rank those current records."""
    safe_limit = max(1, min(int(limit), 500))
    sql = (
        "SELECT o.* FROM opportunities AS o "
        "WHERE NOT EXISTS ("
        "SELECT 1 FROM opportunities AS newer "
        "WHERE newer.ticker = o.ticker "
        "AND (newer.asof > o.asof OR "
        "(newer.asof = o.asof AND newer.id > o.id))"
        ") ORDER BY o.probability DESC, o.risk_score ASC, "
        "o.asof DESC, o.id DESC LIMIT %s"
    )
    return fetch_all(sql, (safe_limit,))


def pending_opportunities(limit=500):
    """Return predictions without a recorded terminal forward outcome."""
    safe_limit = max(1, min(int(limit), 2000))
    sql = (
        "SELECT o.id, o.ticker, o.asof, o.decision, o.probability, o.evidence_json "
        "FROM opportunities AS o LEFT JOIN performance_outcomes AS p "
        "ON p.opportunity_id = o.id WHERE p.id IS NULL "
        "ORDER BY o.asof ASC, o.id ASC LIMIT %s"
    )
    return fetch_all(sql, (safe_limit,))


def record_performance_outcome(opportunity_id, ticker, prediction_asof, outcome):
    """Insert one terminal outcome for a prediction; unique key makes it idempotent."""
    sql = (
        "INSERT INTO performance_outcomes "
        "(opportunity_id,ticker,prediction_asof,status,entry_date,exit_date,"
        "entry_price,exit_price,benchmark_ticker,benchmark_entry_price,benchmark_exit_price,"
        "stock_return,benchmark_return,excess_return,cost_adjusted_return,"
        "cost_adjusted_excess_return,horizon_sessions,price_source,reason,retrieved_at) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) "
        "ON DUPLICATE KEY UPDATE opportunity_id=opportunity_id"
    )
    values = (
        opportunity_id, ticker, prediction_asof, outcome.get("status"),
        outcome.get("entry_date"), outcome.get("exit_date"),
        outcome.get("entry_price"), outcome.get("exit_price"),
        outcome.get("benchmark_ticker"), outcome.get("benchmark_entry_price"),
        outcome.get("benchmark_exit_price"), outcome.get("stock_return"),
        outcome.get("benchmark_return"), outcome.get("excess_return"),
        outcome.get("cost_adjusted_return"), outcome.get("cost_adjusted_excess_return"),
        outcome.get("horizon_sessions"), outcome.get("price_source"),
        outcome.get("entry_rule"), outcome.get("reason"), utcnow(),
    )
    with connect() as con:
        con.execute(sql, values)


def performance_summary():
    """Summarize matured outcomes by prediction decision and probability bucket."""
    by_decision = fetch_all(
        "SELECT o.decision, COUNT(*) AS observations, "
        "AVG(p.cost_adjusted_return > 0) AS win_rate, "
        "AVG(p.stock_return) AS avg_stock_return, "
        "AVG(p.benchmark_return) AS avg_benchmark_return, "
        "AVG(p.excess_return) AS avg_excess_return, "
        "AVG(p.cost_adjusted_return) AS avg_cost_adjusted_return, "
        "AVG(p.cost_adjusted_excess_return) AS avg_cost_adjusted_excess_return "
        "FROM performance_outcomes AS p JOIN opportunities AS o ON o.id=p.opportunity_id "
        "WHERE p.status='matured' GROUP BY o.decision ORDER BY o.decision"
    )
    by_probability = fetch_all(
        "SELECT CASE WHEN o.probability < 0.50 THEN '<50%' "
        "WHEN o.probability < 0.55 THEN '50-54.9%' "
        "WHEN o.probability < 0.60 THEN '55-59.9%' "
        "WHEN o.probability < 0.70 THEN '60-69.9%' "
        "ELSE '70%+' END AS probability_bucket, "
        "COUNT(*) AS observations, AVG(p.cost_adjusted_return > 0) AS win_rate, "
        "AVG(p.cost_adjusted_return) AS avg_cost_adjusted_return, "
        "AVG(p.cost_adjusted_excess_return) AS avg_cost_adjusted_excess_return "
        "FROM performance_outcomes AS p JOIN opportunities AS o ON o.id=p.opportunity_id "
        "WHERE p.status='matured' GROUP BY probability_bucket "
        "ORDER BY MIN(o.probability)"
    )
    return {"by_decision": by_decision, "by_probability": by_probability}


def table_counts():
    with connect() as con:
        return {t: int(con.execute(f"SELECT COUNT(*) AS n FROM {t}").fetchone()["n"]) for t in TABLES}


def recent_documents(limit=100):
    return fetch_all("SELECT source,url,published_at,retrieved_at,title,body_sha256,verification_status "
                     "FROM raw_documents ORDER BY id DESC LIMIT %s", (int(limit),))


def recent_model_runs(limit=10):
    return fetch_all("SELECT id,created_at,status,metrics_json FROM model_runs ORDER BY id DESC LIMIT %s",
                     (int(limit),))
