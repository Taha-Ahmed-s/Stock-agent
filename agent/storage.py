"""Persistence functions (MySQL). Public function names match the original SQLite version."""
import hashlib
import json
import logging
import math
from datetime import datetime, timezone
from .db import connect, fetch_all

log = logging.getLogger(__name__)

TABLES = (
    "raw_documents",
    "prices",
    "opportunities",
    "model_runs",
    "performance_outcomes",
    "universe_snapshots",
    "universe_snapshot_symbols",
)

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
            "(ticker,asof,probability,expected_return,return_metric,analysis_version,"
            "risk_score,decision,explanation,evidence_json) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)")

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
    evidence = evidence if isinstance(evidence, dict) else {}
    return_metric = evidence.get("return_metric")
    analysis_version = evidence.get("analysis_version")
    with connect() as con:
        con.execute(_OPP_SQL, (
            ticker, asof, probability, expected_return, return_metric,
            analysis_version, risk_score, decision, explanation,
            json.dumps(evidence, default=str),
        ))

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
        "cost_adjusted_excess_return,horizon_sessions,price_source,entry_rule,reason,retrieved_at) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) "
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
    """Summarize matured observations by the decision assigned at prediction time."""
    sql = (
        "SELECT o.decision, COUNT(*) AS observations, "
        "AVG(p.stock_return) AS avg_stock_return, "
        "AVG(p.benchmark_return) AS avg_benchmark_return, "
        "AVG(p.excess_return) AS avg_excess_return, "
        "AVG(p.cost_adjusted_return) AS avg_cost_adjusted_return, "
        "AVG(p.cost_adjusted_excess_return) AS avg_cost_adjusted_excess_return "
        "FROM performance_outcomes AS p "
        "JOIN opportunities AS o ON o.id = p.opportunity_id "
        "WHERE p.status = 'matured' GROUP BY o.decision ORDER BY o.decision"
    )
    return fetch_all(sql)

def table_counts():
    with connect() as con:
        return {t: int(con.execute(f"SELECT COUNT(*) AS n FROM {t}").fetchone()["n"]) for t in TABLES}

def recent_documents(limit=100):
    return fetch_all("SELECT source,url,published_at,retrieved_at,title,body_sha256,verification_status "
                     "FROM raw_documents ORDER BY id DESC LIMIT %s", (int(limit),))

def recent_model_runs(limit=10):
    return fetch_all("SELECT id,created_at,status,metrics_json FROM model_runs ORDER BY id DESC LIMIT %s",
                     (int(limit),))


def decision_quality_rows(group_by="decision"):
    """Aggregate matured forward outcomes by decision or predicted-probability band."""
    if group_by == "decision":
        group_expr = "o.decision"
        order_expr = "o.decision"
    elif group_by == "probability":
        group_expr = (
            "CASE WHEN o.probability < 0.50 THEN '<0.50' "
            "WHEN o.probability < 0.55 THEN '0.50-0.549' "
            "WHEN o.probability < 0.70 THEN '0.55-0.699' "
            "WHEN o.probability < 0.80 THEN '0.70-0.799' "
            "ELSE '>=0.80' END"
        )
        # Ordering by raw probability is rejected by MySQL with
        # ONLY_FULL_GROUP_BY because that expression is not grouped.
        # MIN preserves ascending probability-band order within each group.
        order_expr = "MIN(o.probability) ASC"
    else:
        raise ValueError("group_by must be 'decision' or 'probability'")
    sql = (
        "SELECT " + group_expr + " AS group_name, COUNT(*) AS observations, "
        "SUM(CASE WHEN p.cost_adjusted_return > 0 THEN 1 ELSE 0 END) AS wins, "
        "AVG(p.cost_adjusted_return) AS avg_cost_adjusted_return, "
        "AVG(p.cost_adjusted_excess_return) AS avg_cost_adjusted_excess_return, "
        "AVG(p.benchmark_return) AS avg_benchmark_return "
        "FROM performance_outcomes AS p "
        "JOIN opportunities AS o ON o.id = p.opportunity_id "
        "WHERE p.status = 'matured' GROUP BY " + group_expr +
        " ORDER BY " + order_expr
    )
    return fetch_all(sql)


def performance_outcome_counts():
    """Count all predictions and their outcome states, including those still pending."""
    sql = (
        "SELECT COUNT(*) AS predictions, "
        "SUM(CASE WHEN p.status = 'matured' THEN 1 ELSE 0 END) AS matured, "
        "SUM(CASE WHEN p.status = 'unavailable' THEN 1 ELSE 0 END) AS unavailable, "
        "SUM(CASE WHEN p.id IS NULL THEN 1 ELSE 0 END) AS pending "
        "FROM opportunities AS o LEFT JOIN performance_outcomes AS p "
        "ON p.opportunity_id = o.id"
    )
    rows = fetch_all(sql)
    return rows[0] if rows else {
        "predictions": 0, "matured": 0, "unavailable": 0, "pending": 0
    }


def record_universe_snapshot(as_of_date, symbols, source, filter_version):
    """Persist an immutable, content-addressed observation of an eligible ticker universe.

    Repeating the same date/source/filter/content is idempotent. A different
    constituent set on the same date creates a separate snapshot rather than
    overwriting evidence.
    """
    import re
    from datetime import date

    if isinstance(as_of_date, datetime):
        raise ValueError("as_of_date must be a date, not a datetime.")
    if isinstance(as_of_date, str):
        try:
            as_of_date = date.fromisoformat(as_of_date)
        except ValueError as exc:
            raise ValueError("as_of_date must use YYYY-MM-DD format.") from exc
    if not isinstance(as_of_date, date):
        raise ValueError("as_of_date must be a date or YYYY-MM-DD string.")
    source = str(source or "").strip()
    filter_version = str(filter_version or "").strip()
    if not source or len(source) > 128:
        raise ValueError("source must contain 1-128 characters.")
    if not filter_version or len(filter_version) > 64:
        raise ValueError("filter_version must contain 1-64 characters.")

    normalized = sorted({str(symbol).strip().upper() for symbol in (symbols or [])})
    if not normalized:
        raise ValueError("An empty universe cannot be recorded as a successful snapshot.")
    if any(not re.fullmatch(r"[A-Z]{1,5}", symbol) for symbol in normalized):
        raise ValueError("Snapshot symbols must be eligible 1-5 letter common-stock tickers.")
    digest = sha256_text("\n".join(normalized))
    retrieved = utcnow()
    with connect() as con:
        con.execute(
            "INSERT INTO universe_snapshots "
            "(as_of_date,retrieved_at,source,filter_version,symbol_count,symbols_sha256) "
            "VALUES (%s,%s,%s,%s,%s,%s) ON DUPLICATE KEY UPDATE id=id",
            (as_of_date, retrieved, source, filter_version, len(normalized), digest),
        )
        row = con.execute(
            "SELECT id,retrieved_at FROM universe_snapshots WHERE as_of_date=%s AND source=%s "
            "AND filter_version=%s AND symbols_sha256=%s",
            (as_of_date, source, filter_version, digest),
        ).fetchone()
        if not row:
            raise RuntimeError("Could not retrieve the persisted universe snapshot.")
        snapshot_id = int(row["id"])
        con.executemany(
            "INSERT INTO universe_snapshot_symbols (snapshot_id,ticker) VALUES (%s,%s) "
            "ON DUPLICATE KEY UPDATE ticker=ticker",
            [(snapshot_id, ticker) for ticker in normalized],
        )
    return {
        "id": snapshot_id,
        "as_of_date": as_of_date.isoformat(),
        "retrieved_at": row["retrieved_at"].isoformat()
        if hasattr(row["retrieved_at"], "isoformat") else str(row["retrieved_at"]),
        "source": source,
        "filter_version": filter_version,
        "symbol_count": len(normalized),
        "symbols_sha256": digest,
    }


def list_universe_snapshots(limit=50):
    """List actual observed snapshots, newest first."""
    safe_limit = max(1, min(int(limit), 500))
    return fetch_all(
        "SELECT id,as_of_date,retrieved_at,source,filter_version,symbol_count,symbols_sha256 "
        "FROM universe_snapshots ORDER BY as_of_date DESC,retrieved_at DESC,id DESC LIMIT %s",
        (safe_limit,),
    )


def compare_universe_snapshots(older_snapshot_id, newer_snapshot_id):
    """Compare two recorded snapshots; never infer membership for unobserved dates."""
    older_rows = fetch_all(
        "SELECT id,as_of_date,retrieved_at,source,filter_version,symbol_count "
        "FROM universe_snapshots WHERE id=%s",
        (int(older_snapshot_id),),
    )
    newer_rows = fetch_all(
        "SELECT id,as_of_date,retrieved_at,source,filter_version,symbol_count "
        "FROM universe_snapshots WHERE id=%s",
        (int(newer_snapshot_id),),
    )
    if not older_rows or not newer_rows:
        raise ValueError("Both snapshot IDs must refer to recorded universe snapshots.")
    older, newer = older_rows[0], newer_rows[0]
    if (older.get("source"), older.get("filter_version")) != (
        newer.get("source"), newer.get("filter_version")
    ):
        raise ValueError("Snapshots must use the same source and eligibility-filter version.")
    older_time = (str(older["as_of_date"]), str(older["retrieved_at"]), int(older["id"]))
    newer_time = (str(newer["as_of_date"]), str(newer["retrieved_at"]), int(newer["id"]))
    if older_time > newer_time:
        raise ValueError("The older snapshot must not be later than the newer snapshot.")
    older_symbols = {
        row["ticker"] for row in fetch_all(
            "SELECT ticker FROM universe_snapshot_symbols WHERE snapshot_id=%s ORDER BY ticker",
            (int(older_snapshot_id),),
        )
    }
    newer_symbols = {
        row["ticker"] for row in fetch_all(
            "SELECT ticker FROM universe_snapshot_symbols WHERE snapshot_id=%s ORDER BY ticker",
            (int(newer_snapshot_id),),
        )
    }
    return {
        "older_snapshot": older,
        "newer_snapshot": newer,
        "added": sorted(newer_symbols - older_symbols),
        "removed": sorted(older_symbols - newer_symbols),
        "unchanged_count": len(older_symbols & newer_symbols),
        "comparison_scope": "observed snapshots only; not historical point-in-time membership",
    }



def universe_snapshot_symbols(snapshot_id):
    """Return the exact sorted ticker membership stored for one observed snapshot."""
    rows = fetch_all(
        "SELECT ticker FROM universe_snapshot_symbols WHERE snapshot_id=%s ORDER BY ticker",
        (int(snapshot_id),),
    )
    return [row["ticker"] for row in rows]
