import tempfile
from pathlib import Path
from unittest.mock import patch
import joblib
import numpy as np
import pandas as pd
import pytest
from agent import model, pipeline, analyzer
from tests.test_core import sample_prices

@pytest.fixture(autouse=True)
def avoid_database_for_scan_tests(monkeypatch):
    monkeypatch.setattr(
        pipeline,
        "record_observed_universe_snapshot",
        lambda symbols: {
            "id": 1,
            "as_of_date": "2026-12-10",
            "symbol_count": len(pipeline.common_stock_symbols(symbols)),
        },
    )


def synthetic_dataset(n=700):
    rng = np.random.default_rng(1)
    data = pd.DataFrame(rng.normal(size=(n, len(model.FEATURES))), columns=model.FEATURES,
                        index=pd.date_range("2020-01-01", periods=n, freq="B"))
    data["target"] = ((data["ret5"] + rng.normal(scale=1.0, size=n)) > 0).astype(int)
    return data

def test_train_model_saves_and_predicts():
    with tempfile.TemporaryDirectory() as tmp, \
         patch.object(model, "MODEL_DIR", Path(tmp)), \
         patch.object(model, "record_model_run") as rec:
        _, metrics = model.train_model(synthetic_dataset(), {"tickers_used": 3})
        assert metrics["tickers_used"] == 3
        assert "baseline_brier_score" in metrics and 0 <= metrics["brier_score"] <= 1
        assert metrics["purged_sessions_per_boundary"] == 5
        assert metrics["fit_date_end"] < metrics["calibration_date_start"]
        assert metrics["calibration_date_end"] < metrics["holdout_date_start"]
        bundle = joblib.load(Path(tmp) / "profit_probability.joblib")
        p = model.predict(bundle, {k: 0.0 for k in model.FEATURES})
        assert 0 <= p <= 1
        assert rec.called

def test_train_model_rejects_small_dataset():
    with pytest.raises(ValueError, match="labelled rows"):
        model.train_model(synthetic_dataset(50))

def test_train_model_rejects_non_dataframe_before_accessing_length():
    for invalid in (None, [], "not a dataframe"):
        with pytest.raises(ValueError, match="pandas DataFrame"):
            model.train_model(invalid)

def test_train_model_rejects_missing_columns():
    with pytest.raises(ValueError, match="model features"):
        model.train_model(pd.DataFrame({"target": [0, 1]}))

class FakeModel:
    def predict_proba(self, X): return np.array([[0.2, 0.8]])

def test_analyze_ticker_records_opportunity_with_datetime():
    bundle = {"model": FakeModel(), "metrics": {}}
    with patch.object(analyzer, "download_history", return_value=sample_prices(400)), \
         patch.object(analyzer, "record_opportunity") as rec:
        result = analyzer.analyze_ticker("AAPL", bundle)
    assert result["decision"] in {"RESEARCH_CANDIDATE", "WATCHLIST", "REJECT"}
    args = rec.call_args[0]
    assert hasattr(args[1], "year")
    latest_features = analyzer.calculate_features(sample_prices(400)).dropna().iloc[-1]
    assert result["expected_return_proxy"] == pytest.approx(float(latest_features["ret5"]))
    assert result["evidence"]["return_metric"] == "observed_trailing_5_session_return_not_forecast"
    assert "not a forecast" in result["explanation"]


def test_run_scan_filters_unknown_tickers_and_counts_failures():
    news = [{"title": "t", "url": "u", "published": "", "text": "", "tickers": ["AAPL", "ZZZZ"]}]

    def fake_analyze(ticker, bundle):
        if ticker == "MSFT":
            raise RuntimeError("boom")
        return {"ticker": ticker, "probability": 0.6, "risk_score": 10.0, "decision": "WATCHLIST"}

    with patch.object(pipeline, "fetch_google_news", return_value=news), \
         patch.object(pipeline, "get_us_tickers", return_value=["AAPL", "MSFT", "NVDA"]), \
         patch.object(pipeline, "load_model", return_value={"model": 1}), \
         patch.object(pipeline, "analyze_ticker", side_effect=fake_analyze), \
         patch.object(pipeline, "get_recent_filings_for", return_value=[]):
        out = pipeline.run_scan(10, "q")

    assert out["failed"] == ["MSFT"]
    assert [r["ticker"] for r in out["results"]].count("AAPL") == 1
    assert "ZZZZ" not in [r["ticker"] for r in out["results"]]
    assert out["scanned"] == 3
    assert out["queued"] == 3 and out["attempted"] == 3
    assert out["analyzed"] == 2 and out["failed"] == ["MSFT"]


def test_scan_limit_is_clamped():
    with patch.object(pipeline, "fetch_google_news", return_value=[]), \
         patch.object(pipeline, "get_us_tickers", return_value=["A"+chr(65+i%26)*2 for i in range(600)]), \
         patch.object(pipeline, "load_model", return_value=None):
        out = pipeline.run_scan(99999, "q")
    assert out["scanned"] <= 500

def test_train_model_keeps_all_same_date_rows_in_one_partition():
    base=synthetic_dataset(700)
    repeated=pd.concat([base,base.assign(ret1=base["ret1"]*0.9)])
    with tempfile.TemporaryDirectory() as tmp, \
         patch.object(model, "MODEL_DIR", Path(tmp)), \
         patch.object(model, "record_model_run"):
        _,metrics=model.train_model(repeated)
    assert metrics["fit_date_end"] < metrics["calibration_date_start"]
    assert metrics["calibration_date_end"] < metrics["holdout_date_start"]
    assert metrics["fit_rows"]+metrics["calibration_rows"]+metrics["holdout_rows"] < len(repeated)

def test_train_model_rejects_non_binary_targets():
    data=synthetic_dataset()
    data.iloc[0,data.columns.get_loc("target")]=2
    with pytest.raises(ValueError, match="binary values"):
        model.train_model(data)


from datetime import date


def test_scan_selection_filters_symbols_and_rotates_deterministically():
    universe = ["AAPL", "BRK-B", "XYZ-U", "MSFT", "NVDA", "ABC-P", "GOOG"]
    first = pipeline.select_scan_universe(
        universe, ["NVDA", "BRK-B", "NVDA"], 4, date(2026, 1, 5)
    )
    repeated = pipeline.select_scan_universe(
        universe, ["NVDA", "BRK-B", "NVDA"], 4, date(2026, 1, 5)
    )
    next_day = pipeline.select_scan_universe(
        universe, ["NVDA", "BRK-B", "NVDA"], 4, date(2026, 1, 6)
    )
    assert first == repeated
    assert first[0] == "NVDA"
    assert set(first).issubset({"AAPL", "BRK-B", "MSFT", "NVDA", "GOOG"})
    assert len(first) == 4
    assert first != next_day


def test_scan_ranking_prioritizes_decision_then_probability_then_risk():
    rows = [
        {"ticker": "AAA", "decision": "WATCHLIST", "probability": 0.99, "risk_score": 1},
        {"ticker": "BBB", "decision": "RESEARCH_CANDIDATE", "probability": 0.72, "risk_score": 30},
        {"ticker": "CCC", "decision": "RESEARCH_CANDIDATE", "probability": 0.72, "risk_score": 10},
        {"ticker": "DDD", "decision": "REJECT", "probability": 0.99, "risk_score": 0},
    ]
    assert [row["ticker"] for row in sorted(rows, key=pipeline._result_sort_key)] == [
        "CCC", "BBB", "AAA", "DDD"
    ]


def test_run_scan_excludes_non_common_share_classes():
    news = [{
        "title": "stocks", "url": "u", "published": "", "text": "",
        "tickers": ["AAPL", "XYZ-U", "ABC-P"],
    }]
    with patch.object(pipeline, "fetch_google_news", return_value=news), \
         patch.object(
             pipeline, "get_us_tickers",
             return_value=["AAPL", "MSFT", "XYZ-U", "ABC-P"],
         ), \
         patch.object(pipeline, "load_model", return_value={"model": 1}), \
         patch.object(
             pipeline, "analyze_ticker",
             side_effect=lambda ticker, bundle: {
                 "ticker": ticker, "probability": 0.6, "risk_score": 10,
                 "decision": "WATCHLIST",
             },
         ), \
         patch.object(pipeline, "get_recent_filings_for", return_value=[]):
        out = pipeline.run_scan(10, "q")
    assert out["queued"] == 2
    assert {row["ticker"] for row in out["results"]} == {"AAPL", "MSFT"}
    assert out["eligible_universe_count"] == 2


def test_training_rejects_universe_without_eligible_common_stocks():
    with pytest.raises(ValueError, match="No eligible common-stock symbols"):
        analyzer.train_from_tickers(["XYZ-U", "ABC-P"])


def test_run_scan_continues_when_news_provider_is_unavailable():
    with patch.object(pipeline, "fetch_google_news", side_effect=RuntimeError("RSS unavailable")), \
         patch.object(pipeline, "get_us_tickers", return_value=["AAPL"]), \
         patch.object(pipeline, "load_model", return_value=None):
        out = pipeline.run_scan(10, "q")

    assert out["news_count"] == 0
    assert out["news_error"] == "RSS unavailable"
    assert out["universe_count"] == 1
    assert out["queued"] == 1
    assert out["model_available"] is False



def test_run_scan_persists_observed_universe_snapshot_without_blocking_scan():
    snapshot = {
        "id": 22, "as_of_date": "2026-12-10",
        "symbol_count": 2, "source": "Nasdaq screener API",
    }
    with patch.object(pipeline, "fetch_google_news", return_value=[]), \
         patch.object(pipeline, "get_us_tickers", return_value=["AAPL", "MSFT"]), \
         patch.object(pipeline, "record_observed_universe_snapshot", return_value=snapshot) as save, \
         patch.object(pipeline, "load_model", return_value=None):
        out = pipeline.run_scan(10, "q")

    save.assert_called_once_with(["AAPL", "MSFT"])
    assert out["universe_snapshot"] == snapshot
    assert out["universe_snapshot_error"] is None


def test_run_scan_survives_snapshot_persistence_failure():
    with patch.object(pipeline, "fetch_google_news", return_value=[]), \
         patch.object(pipeline, "get_us_tickers", return_value=["AAPL"]), \
         patch.object(
             pipeline, "record_observed_universe_snapshot",
             side_effect=RuntimeError("database unavailable"),
         ), \
         patch.object(pipeline, "load_model", return_value=None):
        out = pipeline.run_scan(10, "q")

    assert out["universe_snapshot"] is None
    assert out["universe_snapshot_error"] == "database unavailable"
    assert out["universe_count"] == 1


def test_run_scan_does_not_record_snapshot_when_universe_provider_fails():
    with patch.object(pipeline, "fetch_google_news", return_value=[]), \
         patch.object(pipeline, "get_us_tickers", side_effect=RuntimeError("provider unavailable")), \
         patch.object(pipeline, "record_observed_universe_snapshot") as save, \
         patch.object(pipeline, "load_model", return_value=None):
        out = pipeline.run_scan(10, "q")

    save.assert_not_called()
    assert out["universe_error"] == "provider unavailable"
    assert out["universe_snapshot"] is None



def test_training_counts_only_tickers_with_labelled_rows_and_reports_failures():
    aapl_history = sample_prices(300)
    nvda_history = sample_prices(301)
    valid_rows = pd.DataFrame(
        {"feature": [1]}, index=pd.to_datetime(["2026-01-01"])
    )
    outcomes = {
        "AAPL": aapl_history,
        "MSFT": aapl_history.iloc[:100],
        "NVDA": nvda_history,
        "GOOG": aapl_history.copy(),
    }

    def download(ticker, period):
        if ticker == "GOOG":
            raise RuntimeError("Market-data provider returned no usable price rows.")
        return outcomes[ticker]

    def make_data(frame, cost, horizon):
        if frame is outcomes["NVDA"]:
            return valid_rows.iloc[:0]
        return valid_rows

    with patch.object(analyzer, "download_history", side_effect=download), \
         patch.object(analyzer, "make_training_data", side_effect=make_data), \
         patch.object(analyzer, "train_model", return_value=("model", {"ok": True})) as train:
        result = analyzer.train_from_tickers(
            ["AAPL", "MSFT", "NVDA", "GOOG"], max_tickers=4
        )

    assert result == ("model", {"ok": True})
    metrics = train.call_args.args[1]
    assert metrics["tickers_requested"] == 4
    assert metrics["tickers_used"] == 1
    assert metrics["tickers_failed"] == 3
    assert metrics["training_failure_reasons"] == {
        "insufficient_history": 1,
        "insufficient_labelled_rows": 1,
        "no_usable_price_rows": 1,
    }
    assert {item["ticker"] for item in metrics["training_failures"]} == {
        "MSFT", "NVDA", "GOOG"
    }
