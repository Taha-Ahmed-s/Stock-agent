"""Massive point-in-time US stock-universe API adapter.

This module retrieves and normalizes provider evidence only. It does not persist
records or enable the provider in the production scan/training pipeline.
"""
from dataclasses import dataclass
from datetime import date, datetime, timezone
from urllib.parse import urlparse

import requests

from .config import MASSIVE_API_KEY, PROVIDER_RETRY_ATTEMPTS, PROVIDER_RETRY_BASE_DELAY
from .reliability import retry_call


BASE_URL = "https://api.massive.com/v3/reference/tickers"
PROVIDER_NAME = "Massive"
PAGE_LIMIT = 1000
MAX_PAGES = 1000
KNOWN_NON_COMMON_TYPES = {"ETF", "ETN", "PFD", "WARRANT", "UNIT", "RIGHT", "FUND"}


class HistoricalUniverseError(RuntimeError):
    """Raised when provider evidence is invalid or incomplete."""


@dataclass(frozen=True)
class HistoricalSecurity:
    """Normalized security identity plus the original provider record."""

    ticker: str
    name: str | None
    market: str | None
    locale: str | None
    security_type: str | None
    active: bool | None
    primary_exchange: str | None
    cik: str | None
    composite_figi: str | None
    share_class_figi: str | None
    last_updated_utc: str | None
    classification: str
    raw_record: dict


@dataclass(frozen=True)
class HistoricalUniverseSnapshot:
    """Complete result for one provider/date query."""

    as_of_date: date
    retrieved_at: datetime
    provider: str
    active_on_date: bool
    pages_fetched: int
    request_ids: tuple[str, ...]
    records: tuple[HistoricalSecurity, ...]


def _parse_as_of_date(value):
    if isinstance(value, datetime):
        raise ValueError("as_of_date must be a date, not a datetime.")
    if isinstance(value, str):
        try:
            value = date.fromisoformat(value)
        except ValueError as exc:
            raise ValueError("as_of_date must use YYYY-MM-DD format.") from exc
    if not isinstance(value, date):
        raise ValueError("as_of_date must be a date or YYYY-MM-DD string.")
    return value


def _classification(security_type):
    if not security_type:
        return "unknown"
    value = str(security_type).strip().upper()
    if value == "CS":
        return "common_stock"
    if value in KNOWN_NON_COMMON_TYPES:
        return "non_common"
    return "unknown"


def normalize_security(record):
    """Normalize a provider row without dropping records with missing metadata."""
    if not isinstance(record, dict):
        raise HistoricalUniverseError("Provider returned a non-object security record.")
    ticker = str(record.get("ticker") or "").strip().upper()
    if not ticker:
        raise HistoricalUniverseError("Provider returned a security record without a ticker.")
    market = record.get("market")
    if market and str(market).lower() != "stocks":
        raise HistoricalUniverseError("Provider returned a record outside the US stocks market.")
    active = record.get("active")
    if active is not None and not isinstance(active, bool):
        raise HistoricalUniverseError("Provider returned an invalid active flag.")

    security_type = record.get("type")
    return HistoricalSecurity(
        ticker=ticker,
        name=record.get("name"),
        market=market,
        locale=record.get("locale"),
        security_type=security_type,
        active=active,
        primary_exchange=record.get("primary_exchange"),
        cik=record.get("cik"),
        composite_figi=record.get("composite_figi"),
        share_class_figi=record.get("share_class_figi"),
        last_updated_utc=record.get("last_updated_utc"),
        classification=_classification(security_type),
        raw_record=dict(record),
    )


def _validate_next_url(next_url):
    parsed = urlparse(next_url)
    if (
        parsed.scheme != "https"
        or parsed.hostname != "api.massive.com"
        or parsed.username
        or parsed.password
        or parsed.port not in (None, 443)
    ):
        raise HistoricalUniverseError(
            "Provider pagination returned an unexpected URL; refusing to forward credentials."
        )
    return next_url


def _fetch_page(url, api_key, params=None):
    def request_page():
        response = requests.get(
            url,
            params={**(params or {}), "apiKey": api_key},
            timeout=25,
        )
        response.raise_for_status()
        return response

    return retry_call(
        request_page,
        attempts=PROVIDER_RETRY_ATTEMPTS,
        base_delay=PROVIDER_RETRY_BASE_DELAY,
    )


def fetch_historical_universe(as_of_date, api_key=None):
    """Fetch all securities actively traded on a requested date.

    All pages are required. The adapter deliberately does not apply a common-stock
    filter: older provider records can omit type/exchange metadata, which must
    remain visible as unknown rather than being silently discarded.
    """
    requested_date = _parse_as_of_date(as_of_date)
    credential = (api_key if api_key is not None else MASSIVE_API_KEY or "").strip()
    if not credential:
        raise RuntimeError(
            "Massive API access is disabled. Set MASSIVE_API_KEY in the local .env "
            "file or pass an API key explicitly for a controlled test."
        )

    params = {
        "market": "stocks",
        "date": requested_date.isoformat(),
        "active": "true",
        "limit": PAGE_LIMIT,
    }
    url = BASE_URL
    records = []
    request_ids = []
    visited_urls = set()
    pages_fetched = 0

    while url:
        if pages_fetched >= MAX_PAGES:
            raise HistoricalUniverseError("Provider pagination exceeded the safety page limit.")
        if url in visited_urls:
            raise HistoricalUniverseError("Provider pagination repeated a page URL.")
        visited_urls.add(url)

        response = _fetch_page(url, credential, params=params if pages_fetched == 0 else None)
        try:
            payload = response.json()
        except ValueError as exc:
            raise HistoricalUniverseError("Provider returned invalid JSON.") from exc
        if not isinstance(payload, dict):
            raise HistoricalUniverseError("Provider response must be a JSON object.")
        if payload.get("status") not in (None, "OK"):
            raise HistoricalUniverseError("Provider reported an unsuccessful universe response.")
        page_records = payload.get("results")
        if not isinstance(page_records, list):
            raise HistoricalUniverseError("Provider response is missing its results array.")

        records.extend(normalize_security(item) for item in page_records)
        request_id = payload.get("request_id")
        if request_id:
            request_ids.append(str(request_id))
        pages_fetched += 1

        next_url = payload.get("next_url")
        if next_url:
            url = _validate_next_url(next_url)
        else:
            url = None

    if not records:
        raise HistoricalUniverseError("Provider returned an empty historical stock universe.")

    unique = {}
    for record in records:
        key = (record.ticker, record.share_class_figi or record.composite_figi or record.cik or "")
        if key in unique and unique[key].raw_record != record.raw_record:
            raise HistoricalUniverseError(
                "Provider returned conflicting duplicate security identities across pages."
            )
        unique[key] = record

    return HistoricalUniverseSnapshot(
        as_of_date=requested_date,
        retrieved_at=datetime.now(timezone.utc),
        provider=PROVIDER_NAME,
        active_on_date=True,
        pages_fetched=pages_fetched,
        request_ids=tuple(request_ids),
        records=tuple(unique.values()),
    )
