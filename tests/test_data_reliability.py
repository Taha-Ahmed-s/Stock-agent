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


def test_download_history_retries_and_saves_only_fresh_valid_data(monkeypatch):
    from unittest.mock import patch

    from agent import market

    today = date.today()
    index = pd.bdate_range(end=pd.Timestamp(today), periods=3)
    prices = pd.DataFrame(
        {
            "Open": [10.0, 10.2, 10.4],
            "High": [10.5, 10.7, 10.9],
            "Low": [9.8, 10.0, 10.2],
            "Close": [10.2, 10.4, 10.6],
            "Adj Close": [10.2, 10.4, 10.6],
            "Volume": [1000, 1100, 1200],
        },
        index=index,
    )
    calls = []

    def provider(*args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise requests.ConnectionError("temporary provider failure")
        return prices

    monkeypatch.setattr(market.yf, "download", provider)
    monkeypatch.setattr(market, "PROVIDER_RETRY_BASE_DELAY", 0)
    with patch.object(market, "save_prices") as save:
        result = market.download_history("TEST", period="1mo")

    assert len(calls) == 2
    assert len(result) == 3
    save.assert_called_once_with("TEST", result)


def test_google_news_fetch_retries_and_records_discovery(monkeypatch):
    from unittest.mock import patch

    response = requests.Response()
    response.status_code = 200
    response._content = (
        b'<?xml version="1.0"?><rss version="2.0"><channel>'
        b'<title>News</title><item><title>NVDA reports results</title>'
        b'<link>https://example.org/story</link><pubDate>Tue, 10 Dec 2026 10:00:00 GMT</pubDate>'
        b'<description>Company news</description></item></channel></rss>'
    )
    calls = []

    def get(*args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise requests.ConnectionError("temporary RSS outage")
        return response

    monkeypatch.setattr(discovery.requests, "get", get)
    monkeypatch.setattr(discovery, "PROVIDER_RETRY_BASE_DELAY", 0)
    with patch.object(discovery, "save_documents") as save:
        results = discovery.fetch_google_news("NVDA", max_items=5)

    assert len(calls) == 2
    assert len(results) == 1
    assert results[0]["tickers"] == ["NVDA"]
    save.assert_called_once()


def test_retry_call_custom_predicate_does_not_retry_http_404():
    response = requests.Response()
    response.status_code = 404
    error = requests.HTTPError("not found", response=response)
    calls = []

    def operation():
        calls.append(1)
        raise error

    from agent.reliability import is_retryable_provider_error

    with pytest.raises(requests.HTTPError):
        retry_call(
            operation,
            attempts=4,
            should_retry=lambda exc: is_retryable_provider_error(
                exc, additional_exceptions=(ValueError,)
            ),
            sleep=lambda _: None,
        )
    assert len(calls) == 1


def test_price_validation_rejects_infinite_ohlcv_values():
    from agent.market import validate_price_frame

    frame = pd.DataFrame(
        {
            "Open": [10.0, float("inf")],
            "High": [11.0, float("inf")],
            "Low": [9.0, 9.0],
            "Close": [10.5, 10.5],
            "Adj Close": [10.5, 10.5],
            "Volume": [1000.0, 1000.0],
        },
        index=pd.to_datetime(["2026-12-09", "2026-12-10"]),
    )
    clean = validate_price_frame(frame)
    assert len(clean) == 1
    assert clean.index[0] == pd.Timestamp("2026-12-09")


def test_price_validation_rejects_infinite_adjusted_close_but_keeps_missing_fallback():
    from agent.market import validate_price_frame

    frame = pd.DataFrame(
        {
            "Open": [10.0, 10.0],
            "High": [11.0, 11.0],
            "Low": [9.0, 9.0],
            "Close": [10.5, 10.5],
            "Adj Close": [float("inf"), float("nan")],
            "Volume": [1000.0, 1000.0],
        },
        index=pd.to_datetime(["2026-12-09", "2026-12-10"]),
    )
    clean = validate_price_frame(frame)
    assert len(clean) == 1
    assert clean.loc[pd.Timestamp("2026-12-10"), "Adj Close"] == 10.5


def test_empty_exchange_response_is_allowed_when_other_exchanges_have_symbols(monkeypatch):
    responses = {
        "nasdaq": {"data": {"table": {"rows": [{"symbol": "AAPL", "name": "Apple Inc. Common Stock"}]}}},
        "nyse": {"data": {"table": {"rows": []}}},
        "amex": {"data": {"table": {"rows": [{"symbol": "SPY", "name": "SPDR S&P 500 ETF Trust"}]}}},
    }

    class FakeResponse:
        def __init__(self, payload):
            self.payload = payload

        def raise_for_status(self):
            return None

        def json(self):
            return self.payload

    def get(url, **kwargs):
        exchange = url.split("exchange=")[1]
        return FakeResponse(responses[exchange])

    monkeypatch.setattr(discovery.requests, "get", get)
    monkeypatch.setattr(discovery.time, "sleep", lambda _: None)
    assert discovery.get_us_tickers() == ["AAPL"]



@pytest.mark.parametrize(
    "row, expected",
    [
        ({"symbol": "AAPL", "securityType": "Common Stock"}, True),
        ({"symbol": "OXBRW", "securityType": "Warrant"}, False),
        ({"symbol": "BDMDW", "name": "Example Warrant"}, False),
        ({"symbol": "SPY", "name": "SPDR S&P 500 ETF Trust"}, False),
        ({"symbol": "MSFT", "name": "Microsoft Corporation"}, False),
        ({"symbol": "UNKNOWN"}, False),
        ({"symbol": "ABC", "securityType": "unrecognized"}, False),
    ],
)
def test_screener_row_classification_uses_metadata_not_ticker_suffix(row, expected):
    assert discovery._is_common_stock_screener_row(row) is expected


def test_screener_classification_does_not_reject_common_stock_just_for_w_suffix():
    assert discovery._is_common_stock_screener_row(
        {"symbol": "ABW", "securityType": "Common Stock"}
    )


def test_price_validation_reports_specific_rejection_reasons(caplog):
    from agent.market import validate_price_frame

    frame = pd.DataFrame(
        {
            "Open": [10.0, 10.0, 10.0, 10.0],
            "High": [11.0, 11.0, 9.0, 11.0],
            "Low": [9.0, 9.0, 9.5, 9.0],
            "Close": [10.5, float("inf"), 10.0, 10.5],
            "Adj Close": [10.5, 10.5, 10.0, 0.0],
            "Volume": [1000.0, 1000.0, 1000.0, 1000.0],
        },
        index=pd.to_datetime(
            ["2026-12-09", "2026-12-10", "2026-12-11", "2026-12-12"]
        ),
    )
    clean = validate_price_frame(frame)
    assert len(clean) == 1
    message = " ".join(record.getMessage() for record in caplog.records)
    assert "rejected_rows=3" in message
    assert "non_finite_ohlcv" in message
    assert "inconsistent_ohlc_range" in message
    assert "invalid_adjusted_close" in message


def test_logging_setup_is_idempotent_after_module_reload(tmp_path):
    import importlib
    import logging
    from agent import logging_setup

    root = logging.getLogger()
    before = [h for h in root.handlers if getattr(h, "_stock_agent_handler", False)]
    try:
        logging_setup.setup_logging(tmp_path, "INFO")
        importlib.reload(logging_setup)
        logging_setup.setup_logging(tmp_path, "DEBUG")
        marked = [h for h in root.handlers if getattr(h, "_stock_agent_handler", False)]
        assert len(marked) == 1
        assert marked[0].level == logging.DEBUG
    finally:
        for handler in list(root.handlers):
            if getattr(handler, "_stock_agent_handler", False) and handler not in before:
                root.removeHandler(handler)
                handler.close()
