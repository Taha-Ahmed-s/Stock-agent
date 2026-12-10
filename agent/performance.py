"""Forward outcome tracking for stored five-session stock predictions.

Signals are generated from the latest completed daily bar. To avoid assuming
execution at a close that was already used to calculate the signal, evaluation
enters at the next shared stock/benchmark session close and exits five shared
sessions later. This is an observational forward test, not a portfolio backtest.
"""
import json
import logging
from datetime import date

import pandas as pd

from . import market
from .config import HORIZON_DAYS, ROUND_TRIP_COST
from .storage import (
    pending_opportunities,
    record_performance_outcome,
    performance_summary,
)

log = logging.getLogger(__name__)
BENCHMARK_TICKER = "SPY"


def _price_series(frame):
    """Return adjusted close prices keyed by normalized calendar date."""
    if frame is None or frame.empty:
        return pd.Series(dtype=float)
    column = "Adj Close" if "Adj Close" in frame.columns else "Close"
    if column not in frame.columns:
        return pd.Series(dtype=float)
    index = pd.to_datetime(frame.index, errors="coerce")
    values = pd.to_numeric(frame[column], errors="coerce")
    result = pd.Series(values.to_numpy(), index=index)
    result = result[~result.index.isna()]
    result.index = [stamp.date() for stamp in result.index]
    result = result[~result.index.duplicated(keep="last")].dropna()
    return result[result > 0].sort_index()


def _evaluate_one(opportunity, stock_frame, benchmark_series, horizon=HORIZON_DAYS):
    """Evaluate from the first shared session AFTER the signal's price date.

    Missing provider dates are retryable: they remain pending instead of being
    written as terminal unavailable outcomes. Only malformed stored evidence is
    terminally unavailable.
    """
    try:
        evidence = opportunity.get("evidence_json") or "{}"
        if isinstance(evidence, str):
            evidence = json.loads(evidence)
        signal_date = date.fromisoformat(str(evidence["last_price_date"])[:10])
    except (KeyError, TypeError, ValueError, json.JSONDecodeError):
        return {"status": "unavailable", "reason": "Missing or invalid prediction price date."}

    stock = _price_series(stock_frame)
    if stock.empty or benchmark_series is None or benchmark_series.empty:
        return {"status": "pending", "reason": "Stock or benchmark price history is not available yet."}

    common_dates = sorted(
        d for d in set(stock.index).intersection(benchmark_series.index)
        if d > signal_date
    )
    if not common_dates:
        return {"status": "pending", "reason": "No shared session after the signal date is available yet."}
    exit_index = int(horizon)
    if exit_index >= len(common_dates):
        return {"status": "pending", "reason": f"{horizon} future shared sessions after entry are not available yet."}

    entry_date = common_dates[0]
    exit_date = common_dates[exit_index]
    stock_entry = float(stock.loc[entry_date])
    stock_exit = float(stock.loc[exit_date])
    benchmark_entry = float(benchmark_series.loc[entry_date])
    benchmark_exit = float(benchmark_series.loc[exit_date])
    stock_return = stock_exit / stock_entry - 1.0
    benchmark_return = benchmark_exit / benchmark_entry - 1.0
    excess_return = stock_return - benchmark_return
    return {
        "status": "matured",
        "entry_date": entry_date,
        "exit_date": exit_date,
        "entry_price": stock_entry,
        "exit_price": stock_exit,
        "benchmark_entry_price": benchmark_entry,
        "benchmark_exit_price": benchmark_exit,
        "stock_return": stock_return,
        "benchmark_return": benchmark_return,
        "excess_return": excess_return,
        "cost_adjusted_return": stock_return - ROUND_TRIP_COST,
        "cost_adjusted_excess_return": excess_return - ROUND_TRIP_COST,
        "horizon_sessions": int(horizon),
        "benchmark_ticker": BENCHMARK_TICKER,
        "price_source": "Yahoo Finance via yfinance; adjusted close",
        "entry_rule": "next shared trading-session close after signal price date",
    }


def update_pending_outcomes(limit=500):
    """Mature pending predictions; provider gaps and failures remain retryable."""
    pending = pending_opportunities(limit)
    if not pending:
        return {"checked": 0, "matured": 0, "unavailable": 0, "pending": 0}

    try:
        benchmark_frame = market.download_history(BENCHMARK_TICKER, "5y")
        benchmark = _price_series(benchmark_frame)
    except Exception:
        log.exception("Could not retrieve benchmark history; outcomes remain pending.")
        return {"checked": len(pending), "matured": 0, "unavailable": 0, "pending": len(pending)}

    stock_cache = {}
    counts = {"checked": 0, "matured": 0, "unavailable": 0, "pending": 0}
    for opportunity in pending:
        counts["checked"] += 1
        ticker = opportunity["ticker"]
        try:
            if ticker not in stock_cache:
                stock_cache[ticker] = market.download_history(ticker, "5y")
            result = _evaluate_one(opportunity, stock_cache[ticker], benchmark)
        except Exception:
            log.exception("Could not update forward outcome for %s", ticker)
            counts["pending"] += 1
            continue

        status = result["status"]
        if status == "pending":
            counts["pending"] += 1
            continue
        record_performance_outcome(opportunity["id"], ticker, opportunity["asof"], result)
        counts[status] += 1
    return counts


def get_performance_report():
    """Return matured outcomes grouped by decision and forecast-probability band."""
    return performance_summary()
