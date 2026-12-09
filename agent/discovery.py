import json
import logging
import re
import time
import requests
import feedparser
from urllib.parse import quote_plus
from .config import SEC_USER_AGENT, NEWS_QUERY
from .storage import save_documents

log = logging.getLogger(__name__)

# 1-5 capital letters as a whole word, optionally with a $ cashtag.
TICKER_RE = re.compile(r"(?<![A-Za-z0-9])(\$)?([A-Z]{1,5})(?![A-Za-z0-9])")

# All-caps words that show up in headlines but are not what the headline is about.
NOT_TICKERS = {
    "US", "USA", "UK", "EU", "UN", "CEO", "CFO", "COO", "CTO", "FDA", "SEC", "IPO", "ETF", "GDP",
    "FED", "EPS", "CPI", "PPI", "IRS", "DOJ", "FTC", "NYSE", "NASDAQ", "AI", "IT", "OR", "AND",
    "THE", "FOR", "NEW", "ALL", "ARE", "ON", "OF", "TO", "IN", "AT", "BY", "AS", "IS", "UP",
    "NOW", "BIG", "TOP", "BUY", "SELL", "HOLD", "WSJ", "CNBC", "AP", "PR", "TV", "Q",
}


def extract_tickers(title):
    """Ticker-like words from a headline. Cashtags ($NVDA) always count; plain all-caps words
    must be 2+ letters and not a common acronym. Callers should still validate against the
    ticker universe, because this is only a heuristic."""
    found = set()
    for match in TICKER_RE.finditer(title or ""):
        cashtag, word = match.group(1), match.group(2)
        if cashtag or (len(word) > 1 and word not in NOT_TICKERS):
            found.add(word)
    return sorted(found)


def get_us_tickers(limit=5000):
    headers = {"User-Agent": "Mozilla/5.0", "Accept": "application/json, text/plain, */*"}
    symbols = set()
    for exchange in ("nasdaq", "nyse", "amex"):
        url = f"https://api.nasdaq.com/api/screener/stocks?tableonly=true&limit={limit}&exchange={exchange}"
        response = requests.get(url, headers=headers, timeout=25)
        response.raise_for_status()
        rows = response.json().get("data", {}).get("table", {}).get("rows", []) or []
        for row in rows:
            symbol = (row.get("symbol") or "").strip().upper()
            if re.fullmatch(r"[A-Z][A-Z0-9.\-]{0,9}", symbol):
                symbols.add(symbol.replace(".", "-"))
        time.sleep(0.3)
    if not symbols:
        raise RuntimeError("Stock universe endpoint returned no symbols.")
    return sorted(symbols)


def common_stock_symbols(symbols):
    """Plain 1-5 letter symbols only: drops share classes, warrants, units and preferreds."""
    return [s for s in symbols if re.fullmatch(r"[A-Z]{1,5}", s)]


def fetch_google_news(query=None, max_items=80):
    query = query or NEWS_QUERY
    url = "https://news.google.com/rss/search?q=" + quote_plus(query) + "&hl=en-US&gl=US&ceid=US:en"
    feed = feedparser.parse(url)
    if getattr(feed, "bozo", False) and not feed.entries:
        log.warning("Google News feed could not be read: %s", getattr(feed, "bozo_exception", "unknown"))
    results, docs = [], []
    for entry in feed.entries[:max_items]:
        title = entry.get("title", "")
        summary = entry.get("summary", "")
        link = entry.get("link", "")
        published = entry.get("published", "")
        body = (title + "\n" + summary).strip()
        if title and link:
            docs.append(("Google News RSS discovery index", link, published, title, body,
                         "discovered_not_primary"))
            results.append({"title": title, "url": link, "published": published, "text": body,
                            "tickers": extract_tickers(title)})
    save_documents(docs)
    return results


_CIK_CACHE = None


def build_ticker_cik_map():
    response = requests.get("https://www.sec.gov/files/company_tickers.json",
                            headers={"User-Agent": SEC_USER_AGENT}, timeout=20)
    response.raise_for_status()
    return {row["ticker"].upper(): row["cik_str"] for row in response.json().values()}


def fetch_sec_recent_filings(ticker_to_cik, max_per_company=5):
    headers = {"User-Agent": SEC_USER_AGENT, "Accept-Encoding": "gzip, deflate"}
    wanted = {"8-K", "10-Q", "10-K", "S-1", "6-K"}
    results, docs = [], []
    for ticker, cik in ticker_to_cik.items():
        url = f"https://data.sec.gov/submissions/CIK{int(cik):010d}.json"
        try:
            response = requests.get(url, headers=headers, timeout=20)
            response.raise_for_status()
            recent = response.json().get("filings", {}).get("recent", {})
            columns = zip(recent.get("form", []), recent.get("filingDate", []),
                          recent.get("accessionNumber", []), recent.get("primaryDocument", []))
            count = 0
            for form, date, accession, doc in columns:
                if form not in wanted:
                    continue
                filing_url = (f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/"
                              f"{accession.replace('-', '')}/{doc}")
                item = {"ticker": ticker, "form": form, "date": date, "url": filing_url}
                docs.append(("SEC EDGAR filing index", filing_url, date, f"{ticker} {form} filing",
                             json.dumps(item, sort_keys=True), "official_source_link"))
                results.append(item)
                count += 1
                if count >= max_per_company:
                    break
            time.sleep(0.12)
        except requests.RequestException as exc:
            log.warning("SEC lookup failed for %s: %s", ticker, exc)
    save_documents(docs)
    return results


def get_recent_filings_for(tickers, per_company=3):
    """Recent SEC filing links for a few tickers (used for the top scan candidates)."""
    global _CIK_CACHE
    if _CIK_CACHE is None:
        _CIK_CACHE = build_ticker_cik_map()
    subset = {t: _CIK_CACHE[t] for t in tickers if t in _CIK_CACHE}
    return fetch_sec_recent_filings(subset, per_company)
