import logging
from .discovery import get_us_tickers,fetch_google_news,get_recent_filings_for
from .analyzer import analyze_ticker
from .model import load_model
from .config import NEWS_QUERY
from .validation import clamp_int,clean_news_query

log = logging.getLogger(__name__)

def run_scan(max_stocks=100,news_query=None,progress=None):
    max_stocks = clamp_int(max_stocks,1,500,100)
    news_query = clean_news_query(news_query,NEWS_QUERY)
    news = fetch_google_news(news_query)
    universe_error = None
    try:
        universe = get_us_tickers()
    except Exception as exc:
        log.warning("Universe discovery failed: %s",exc)
        universe = []
        universe_error = str(exc)
    known = set(universe)
    mentioned = [t for item in news for t in item["tickers"] if not known or t in known]
    ordered = list(dict.fromkeys(mentioned+universe))
    to_scan = ordered[:max_stocks]
    bundle = load_model()
    results,failed,skipped = [],[],[]
    attempted = 0
    if bundle:
        for i,ticker in enumerate(to_scan):
            if progress:
                progress(i,len(to_scan),ticker)
            attempted += 1
            try:
                result = analyze_ticker(ticker,bundle)
                if result:
                    results.append(result)
                else:
                    skipped.append(ticker)
            except Exception as exc:
                failed.append(ticker)
                log.warning("Analysis failed for %s: %s",ticker,exc,exc_info=log.isEnabledFor(logging.DEBUG))
    results.sort(key=lambda x:(x["probability"],-x["risk_score"]),reverse=True)
    filings = {}
    top = [r["ticker"] for r in results if r["decision"]!="REJECT"][:10]
    if top:
        try:
            for item in get_recent_filings_for(top):
                filings.setdefault(item["ticker"],[]).append(item)
        except Exception as exc:
            log.warning("SEC filing lookup failed: %s",exc)
    return {"news_count":len(news),"universe_count":len(universe),
            "universe_error":universe_error,"queued":len(to_scan),
            "attempted":attempted,"scanned":attempted,"analyzed":len(results),
            "model_available":bundle is not None,
            "not_run_reason":None if bundle is not None else "No trained model is available.",
            "failed":failed,"skipped":skipped,"results":results,
            "news":news[:30],"filings":filings}
