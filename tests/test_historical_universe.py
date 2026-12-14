from datetime import date
from unittest.mock import patch

import pytest
import requests

from agent import historical_universe as historical


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self.payload


def test_fetches_all_pages_and_preserves_unknown_historical_metadata(monkeypatch):
    calls = []
    pages = [
        FakeResponse({
            "status": "OK",
            "request_id": "page-1",
            "results": [
                {"ticker": "LEH", "name": "Lehman Brothers", "market": "stocks",
                 "type": "CS", "active": True, "cik": "0000806085"},
                {"ticker": "OLDX", "name": "Older issuer", "market": "stocks",
                 "active": True},
            ],
            "next_url": "https://api.massive.com/v3/reference/tickers?cursor=next-page",
        }),
        FakeResponse({
            "status": "OK",
            "request_id": "page-2",
            "results": [
                {"ticker": "PREF", "name": "Preferred Example", "market": "stocks",
                 "type": "PFD", "active": True},
            ],
        }),
    ]

    def get(url, params=None, timeout=None):
        calls.append((url, params, timeout))
        return pages[len(calls) - 1]

    monkeypatch.setattr(historical.requests, "get", get)
    monkeypatch.setattr(historical, "PROVIDER_RETRY_ATTEMPTS", 1)
    result = historical.fetch_historical_universe(date(2008, 1, 15), api_key="test-key")

    assert result.as_of_date == date(2008, 1, 15)
    assert result.pages_fetched == 2
    assert result.request_ids == ("page-1", "page-2")
    assert [row.ticker for row in result.records] == ["LEH", "OLDX", "PREF"]
    assert result.records[0].classification == "common_stock"
    assert result.records[1].classification == "unknown"
    assert result.records[1].security_type is None
    assert result.records[1].raw_record["name"] == "Older issuer"
    assert result.records[2].classification == "non_common"
    assert calls[0][1] == {
        "market": "stocks", "date": "2008-01-15", "active": "true",
        "limit": historical.PAGE_LIMIT, "apiKey": "test-key",
    }
    assert calls[1][1] == {"apiKey": "test-key"}


@pytest.mark.parametrize("value", [None, "not-a-date"])
def test_rejects_invalid_as_of_date(value):
    with pytest.raises(ValueError):
        historical.fetch_historical_universe(value, api_key="test-key")


def test_rejects_datetime_as_of_date():
    from datetime import datetime

    with pytest.raises(ValueError, match="not a datetime"):
        historical.fetch_historical_universe(datetime(2026, 12, 11), api_key="test-key")


def test_requires_api_key_without_making_network_request(monkeypatch):
    monkeypatch.setattr(historical, "MASSIVE_API_KEY", "")
    monkeypatch.setattr(
        historical.requests, "get",
        lambda *args, **kwargs: pytest.fail("network request must not be made"),
    )
    with pytest.raises(RuntimeError, match="MASSIVE_API_KEY"):
        historical.fetch_historical_universe(date(2020, 1, 2))


@pytest.mark.parametrize(
    "next_url",
    [
        "http://api.massive.com/v3/reference/tickers?cursor=x",
        "https://evil.example/v3/reference/tickers?cursor=x",
        "https://api.massive.com.evil.example/v3/reference/tickers?cursor=x",
        "https://user:pass@api.massive.com/v3/reference/tickers?cursor=x",
    ],
)
def test_rejects_untrusted_pagination_url_before_sending_credentials(next_url, monkeypatch):
    monkeypatch.setattr(
        historical, "_fetch_page",
        lambda *args, **kwargs: FakeResponse({
            "status": "OK", "results": [], "next_url": next_url,
        }),
    )
    with pytest.raises(historical.HistoricalUniverseError, match="refusing to forward credentials"):
        historical.fetch_historical_universe(date(2020, 1, 2), api_key="secret-test-key")


def test_rejects_malformed_page_instead_of_returning_partial_universe(monkeypatch):
    monkeypatch.setattr(
        historical, "_fetch_page",
        lambda *args, **kwargs: FakeResponse({"status": "OK", "results": "not-a-list"}),
    )
    with pytest.raises(historical.HistoricalUniverseError, match="results array"):
        historical.fetch_historical_universe(date(2020, 1, 2), api_key="test-key")


def test_retries_transient_provider_failure(monkeypatch):
    calls = []

    def get(*args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise requests.ConnectionError("temporary connection failure")
        return FakeResponse({"status": "OK", "results": [{"ticker": "AAPL", "name": "Apple Inc.", "market": "stocks", "type": "CS", "active": True}]})

    monkeypatch.setattr(historical.requests, "get", get)
    monkeypatch.setattr(historical, "PROVIDER_RETRY_ATTEMPTS", 2)
    monkeypatch.setattr(historical, "PROVIDER_RETRY_BASE_DELAY", 0)
    result = historical.fetch_historical_universe(date(2020, 1, 2), api_key="test-key")

    assert len(calls) == 2
    assert result.pages_fetched == 1
    assert [record.ticker for record in result.records] == ["AAPL"]
    assert result.records[0].classification == "common_stock"


def test_rejects_conflicting_duplicate_identity(monkeypatch):
    monkeypatch.setattr(
        historical, "_fetch_page",
        lambda *args, **kwargs: FakeResponse({
            "status": "OK",
            "results": [
                {"ticker": "ABC", "name": "Company One", "market": "stocks", "type": "CS"},
                {"ticker": "ABC", "name": "Company Two", "market": "stocks", "type": "CS"},
            ],
        }),
    )
    with pytest.raises(historical.HistoricalUniverseError, match="conflicting duplicate"):
        historical.fetch_historical_universe(date(2020, 1, 2), api_key="test-key")
