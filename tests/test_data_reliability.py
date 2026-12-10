from datetime import date

import pandas as pd
import pytest
import requests

from agent import discovery
from agent.market import MarketDataError, validate_freshness
from agent.reliability import retry_call


def test_retry_call_retries_transient_request_error_without_real_sleep():
    calls = []
    sleeps = []

    def operation():
        calls.append(1)
        if len(calls) == 1:
            raise requests.ConnectionError("temporary network failure")
        return "ok"

    result = retry_call(operation, attempts=3, base_delay=0.5, sleep=sleeps.append)
    assert result == "ok"
    assert len(calls) == 2
    assert len(sleeps) == 1
    assert 0.5 <= sleeps[0] <= 0.6


def test_retry_call_does_not_retry_client_error():
    response = requests.Response()
    response.status_code = 404
    error = requests.HTTPError("not found", response=response)
    calls = []

    def operation():
        calls.append(1)
        raise error

    with pytest.raises(requests.HTTPError):
        retry_call(operation, attempts=4, sleep=lambda _: None)
    assert len(calls) == 1


def test_validate_freshness_accepts_recent_data():
    frame = pd.DataFrame({"Close": [10.0]}, index=pd.to_datetime(["2026-12-08"]))
    assert validate_freshness(frame, max_age_days=7, as_of=date(2026, 12, 10)) == date(2026, 12, 8)


def test_validate_freshness_rejects_stale_data():
    frame = pd.DataFrame({"Close": [10.0]}, index=pd.to_datetime(["2026-11-01"]))
    with pytest.raises(MarketDataError, match="stale"):
        validate_freshness(frame, max_age_days=7, as_of=date(2026, 12, 10))


def test_validate_freshness_rejects_future_dated_data():
    frame = pd.DataFrame({"Close": [10.0]}, index=pd.to_datetime(["2026-12-11"]))
    with pytest.raises(MarketDataError, match="future bar"):
        validate_freshness(frame, max_age_days=7, as_of=date(2026, 12, 10))


def test_validate_freshness_rejects_empty_data():
    with pytest.raises(MarketDataError, match="no usable price rows"):
        validate_freshness(pd.DataFrame(), max_age_days=7, as_of=date(2026, 12, 10))


def test_sec_lookup_fails_closed_without_real_contact_identity(monkeypatch):
    monkeypatch.setattr(discovery, "SEC_USER_AGENT", "")
    with pytest.raises(RuntimeError, match="SEC requests are disabled"):
        discovery.build_ticker_cik_map()


def test_sec_lookup_rejects_example_placeholder(monkeypatch):
    monkeypatch.setattr(discovery, "SEC_USER_AGENT", "Stock Agent contact@example.com")
    with pytest.raises(RuntimeError, match="SEC requests are disabled"):
        discovery.build_ticker_cik_map()
