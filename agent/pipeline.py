import logging
from datetime import datetime, timezone

from .discovery import (
    common_stock_symbols,
    fetch_google_news,
    get_recent_filings_for,
    get_us_tickers,
)
from .analyzer import analyze_ticker
from .model import load_model
from .config import NEWS_QUERY
from .validation import clamp_int, clean_news_query
from .universe import record_observed_universe_snapshot

log = logging.getLogger(__name__)

_DECISION_ORDER = {
    "RESEARCH_CANDIDATE": 0,
    "WATCHLIST": 1,
    "REJECT": 2,
}


def select_scan_universe(universe, mentioned, max_stocks, scan_date=None):
    """Select eligible common stocks, prioritizing news mentions and rotating the rest.

    The rotation is deterministic for a given date and input universe. This avoids
    alphabetical favoritism while making a scan reproducible after the fact.
    """
    eligible = list(dict.fromkeys(common_stock_symbols(universe)))
    eligible_set = set(eligible)
    news_first = list(dict.fromkeys(
        ticker for ticker in mentioned if ticker in eligible_set
    ))
    remaining = sorted(eligible_set.difference(news_first))
    if remaining:
        day_number = (scan_date or datetime.now(timezone.utc).date()).toordinal()
        offset = day_number % len(remaining)
        remaining = remaining[offset:] + remaining[:offset]
    return (news_first + remaining)[:max_stocks]


def _result_sort_key(result):
    """Prioritize decision quality, then probability, then lower estimated risk."""
    decision_rank = _DECISION_ORDER.get(result.get("decision"), len(_DECISION_ORDER))
    try:
        probability = float(result.get("probability", 0.0))
    except (TypeError, ValueError):
        probability = 0.0
    try:
        risk = float(result.get("risk_score", float("inf")))
    except (TypeError, ValueError):
        risk = float("inf")
    return decision_rank, -probability, risk, str(result.get("ticker", ""))


def run_scan(max_stocks=100, news_query=None, progress=None):
    max_stocks = clamp_int(max_stocks, 1, 500, 100)
    news_query = clean_news_query(news_query, NEWS_QUERY)
    news_error = None
    try:
        news = fetch_google_news(news_query)
    except Exception as exc:
        # News is a prioritization input, not a prerequisite for a market scan.
        log.warning("News discovery failed; continuing without news prioritization: %s", exc)
        news = []
        news_error = str(exc)

    universe_error = None
    try:
        universe = get_us_tickers()
    except Exception as exc:
        log.warning("Universe discovery failed: %s", exc)
        universe = []
        universe_error = str(exc)

    universe_snapshot = None
    universe_snapshot_error = None
    if universe and universe_error is None:
        try:
            universe_snapshot = record_observed_universe_snapshot(universe)
        except Exception as exc:
            # Snapshot persistence is useful audit evidence, but must not block a scan.
            universe_snapshot_error = str(exc)
            log.warning("Could not persist observed ticker-universe snapshot: %s", exc)

    mentioned = [
        ticker
        for item in news
        for ticker in item.get("tickers", [])
    ]
    to_scan = select_scan_universe(universe, mentioned, max_stocks)
    bundle = load_model()
    results, failed, skipped = [], [], []
    attempted = 0
    if bundle:
        for i, ticker in enumerate(to_scan):
            if progress:
                progress(i, len(to_scan), ticker)
            attempted += 1
            try:
                result = analyze_ticker(ticker, bundle)
                if result:
                    results.append(result)
                else:
                    skipped.append(ticker)
            except Exception as exc:
                failed.append(ticker)
                log.warning(
                    "Analysis failed for %s: %s",
                    ticker,
                    exc,
                    exc_info=log.isEnabledFor(logging.DEBUG),
                )
    results.sort(key=_result_sort_key)
    filings = {}
    top = [
        result["ticker"]
        for result in results
        if result.get("decision") != "REJECT"
    ][:10]
    if top:
        try:
            for item in get_recent_filings_for(top):
                filings.setdefault(item["ticker"], []).append(item)
        except Exception as exc:
            log.warning("SEC filing lookup failed: %s", exc)
    return {
        "news_count": len(news),
        "news_error": news_error,
        "universe_count": len(universe),
        "eligible_universe_count": len(common_stock_symbols(universe)),
        "universe_error": universe_error,
        "universe_snapshot": universe_snapshot,
        "universe_snapshot_error": universe_snapshot_error,
        "queued": len(to_scan),
        "attempted": attempted,
        "scanned": attempted,
        "analyzed": len(results),
        "model_available": bundle is not None,
        "not_run_reason": None if bundle is not None else "No trained model is available.",
        "failed": failed,
        "skipped": skipped,
        "results": results,
        "news": news[:30],
        "filings": filings,
    }
