import logging
import random
from collections import Counter
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from .market import download_history, calculate_features, make_training_data
from .model import load_model, train_model, predict
from .storage import record_opportunity, latest_opportunities, utcnow
from .discovery import common_stock_symbols
from .config import ROUND_TRIP_COST, HORIZON_DAYS, TRAIN_SEED

log = logging.getLogger(__name__)
__all__ = ["train_from_tickers", "analyze_ticker", "latest_opportunities"]


def _training_failure_reason(exc):
    """Map provider exceptions to stable, non-sensitive diagnostic categories."""
    message = str(exc).lower()
    if "no usable price rows" in message or "no rows" in message or "no data" in message:
        return "no_usable_price_rows"
    if "stale" in message:
        return "stale_price_data"
    if "future bar" in message:
        return "future_dated_price_data"
    if "rate limit" in message or "too many requests" in message:
        return "provider_rate_limited"
    return "provider_or_validation_error"


def train_from_tickers(tickers, max_tickers=80, progress=None):
    """Train on a seeded random sample of eligible common-stock symbols."""
    pool = common_stock_symbols(tickers)
    if not pool:
        raise ValueError(
            "No eligible common-stock symbols were supplied for training."
        )
    sample = random.Random(TRAIN_SEED).sample(
        pool, min(max_tickers, len(pool))
    )
    datasets, failures = [], []
    for i, ticker in enumerate(sample):
        if progress:
            progress(i, len(sample), ticker)
        try:
            history = download_history(ticker, "5y")
            if len(history) < 260:
                failures.append({"ticker": ticker, "reason": "insufficient_history"})
                log.warning(
                    "Training ticker %s skipped: insufficient history (%d rows; need 260)",
                    ticker, len(history),
                )
                continue
            training_data = make_training_data(history, ROUND_TRIP_COST, HORIZON_DAYS)
            if training_data.empty:
                failures.append({"ticker": ticker, "reason": "insufficient_labelled_rows"})
                log.warning("Training ticker %s skipped: no labelled feature rows", ticker)
                continue
            datasets.append(training_data)
        except Exception as exc:
            reason = _training_failure_reason(exc)
            failures.append({"ticker": ticker, "reason": reason})
            log.warning("Training download failed for %s (%s): %s", ticker, reason, exc)
    if not datasets:
        raise RuntimeError(
            "No historical price datasets downloaded. Check your internet connection; "
            "see logs/app.log."
        )
    combined = pd.concat(datasets).sort_index()
    extra = {
        "tickers_requested": len(sample),
        "tickers_used": len(datasets),
        "tickers_failed": len(failures),
        "training_failure_reasons": dict(sorted(Counter(
            item["reason"] for item in failures
        ).items())),
        "training_failures": failures,
    }
    return train_model(combined, extra)


def analyze_ticker(ticker, bundle=None):
    history = download_history(ticker, "2y")

    if len(history) < 220:
        log.info(
            "Analysis skipped for %s: insufficient_history "
            "(%d rows; need 220)",
            ticker,
            len(history),
        )
        return None

    features = calculate_features(history).dropna()

    if features.empty:
        log.warning(
            "Analysis skipped for %s: no_usable_feature_rows "
            "(history_rows=%d, feature_columns=%s)",
            ticker,
            len(history),
            list(features.columns),
        )
        return None

    latest = features.iloc[-1]
    bundle = bundle or load_model()

    if bundle is None:
        log.warning(
            "Analysis skipped for %s: model_unavailable",
            ticker,
        )
        return None

    probability = predict(bundle, latest.to_dict())
    volatility = float(latest["volatility20"])
    volume_ratio = float(latest["volume_ratio20"])
    risk = min(
        100.0,
        max(0.0, volatility * 100 + max(0, 1 - volume_ratio) * 15),
    )
    # This is an observed trailing five-session return, not a forecast. Keep the
    # legacy storage/result key for database compatibility, but label its meaning
    # explicitly in evidence and the UI. Do not manufacture an expected return by
    # mixing a classifier probability with volatility.
    expected_proxy = float(latest["ret5"])
    if not np.isfinite(expected_proxy):
        log.warning(
            "Analysis skipped for %s: invalid_trailing_return",
            ticker,
        )
        return None
        
    if probability >= 0.70 and expected_proxy > ROUND_TRIP_COST and risk < 65:
        decision = "RESEARCH_CANDIDATE"
    elif probability >= 0.55:
        decision = "WATCHLIST"
    else:
        decision = "REJECT"
    explanation = (
        f"Model screening probability of a positive five-session return after assumed "
        f"{ROUND_TRIP_COST:.2%} round-trip costs: {probability:.1%}. "
        f"Observed trailing five-session return (not a forecast): {expected_proxy:.2%}. "
        f"RSI={latest['rsi14']:.1f}; annualized 20-day volatility={volatility:.1%}; "
        f"volume ratio={volume_ratio:.2f}. This is a model screening estimate, "
        f"not a guarantee."
    )
    evidence = {
        "price_provider": "Yahoo Finance via yfinance; not an exchange-direct feed",
        "provider_symbol": ticker,
        "requested_period": "2y",
        "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
        "history_start_date": str(history.index[0].date()),
        "last_price_date": str(history.index[-1].date()),
        "history_rows": int(len(history)),
        "adjusted_close_available": "Adj Close" in history.columns,
        "latest_close": float(latest["close"]),
        "features": {
            key: (None if not np.isfinite(value) else float(value))
            for key, value in latest.to_dict().items()
        },
        "model_metrics": bundle.get("metrics", {}),
        "assumed_round_trip_cost": ROUND_TRIP_COST,
        "horizon_sessions": HORIZON_DAYS,
        "analysis_version": "stage1-return-metric-v2",
        "return_metric": "observed_trailing_5_session_return_not_forecast",
        "risk_metric": "annualized_20_session_volatility_percent_plus_low_volume_penalty_0_to_100_heuristic",
    }
    asof = utcnow()
    record_opportunity(
        ticker,
        asof,
        probability,
        expected_proxy,
        risk,
        decision,
        explanation,
        evidence,
    )
    return {
        "ticker": ticker,
        "probability": probability,
        "expected_return_proxy": expected_proxy,
        "risk_score": risk,
        "decision": decision,
        "explanation": explanation,
        "evidence": evidence,
    }
