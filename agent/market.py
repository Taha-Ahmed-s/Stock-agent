
import logging
from datetime import datetime, timezone

import numpy as np
import pandas as pd
import yfinance as yf
from yfinance.exceptions import YFRateLimitError

from .config import (
    DATA_MAX_AGE_DAYS,
    PROVIDER_RETRY_ATTEMPTS,
    PROVIDER_RETRY_BASE_DELAY,
)
from .reliability import retry_call, is_retryable_provider_error
from .storage import save_prices

log = logging.getLogger(__name__)


class MarketDataError(RuntimeError):
    """Raised when a provider response cannot safely support analysis."""


def validate_price_frame(frame, ticker=None):
    """Return clean daily OHLCV data; reject unusable or inconsistent rows."""
    if frame is None or frame.empty:
        return pd.DataFrame()

    clean = frame.copy()

    if isinstance(clean.columns, pd.MultiIndex):
        clean.columns = clean.columns.get_level_values(0)

    required = ["Open", "High", "Low", "Close", "Volume"]
    missing = [column for column in required if column not in clean.columns]

    if missing:
        raise ValueError(
            f"Market data is missing required columns: {', '.join(missing)}"
        )

    original_count = len(clean)

    clean.index = pd.to_datetime(clean.index, errors="coerce")
    invalid_dates = int(clean.index.isna().sum())

    clean = clean.loc[~clean.index.isna()].sort_index()

    duplicate_dates = int(clean.index.duplicated(keep="last").sum())
    clean = clean.loc[~clean.index.duplicated(keep="last")]

    numeric = required + (
        ["Adj Close"] if "Adj Close" in clean.columns else []
    )

    for column in numeric:
        clean[column] = pd.to_numeric(clean[column], errors="coerce")

    missing_ohlcv = clean[required].isna().any(axis=1)

    ohlcv_values = clean[required].to_numpy(dtype=float)
    finite_ohlcv = pd.Series(
        np.isfinite(ohlcv_values).all(axis=1),
        index=clean.index,
    )

    positive_prices = (
        clean[["Open", "High", "Low", "Close"]] > 0
    ).all(axis=1)

    nonnegative_volume = clean["Volume"] >= 0

    valid_range = (
        (clean["High"] >= clean["Low"])
        & (
            clean["High"]
            >= clean[["Open", "Close"]].max(axis=1)
        )
        & (
            clean["Low"]
            <= clean[["Open", "Close"]].min(axis=1)
        )
    )

    invalid_adjusted = pd.Series(False, index=clean.index)

    if "Adj Close" in clean.columns:
        adjusted = clean["Adj Close"]
        invalid_adjusted = adjusted.notna() & (
            ~np.isfinite(adjusted) | (adjusted <= 0)
        )

    # Count independent validation reasons.
    # A row may appear in more than one category.
    reasons = {
        "missing_ohlcv": int(missing_ohlcv.sum()),
        "non_finite_ohlcv": int((~finite_ohlcv).sum()),
        "non_positive_ohlc": int((~positive_prices).sum()),
        "negative_volume": int((~nonnegative_volume).sum()),
        "inconsistent_ohlc_range": int((~valid_range).sum()),
        "invalid_adjusted_close": int(invalid_adjusted.sum()),
    }

    valid = (
        ~missing_ohlcv
        & finite_ohlcv
        & positive_prices
        & nonnegative_volume
        & valid_range
        & ~invalid_adjusted
    )

    rejected = int((~valid).sum())

    if invalid_dates or duplicate_dates or rejected:

        # Capture examples of rows rejected by OHLC range validation.
        bad_range_samples = (
            clean.loc[
                ~valid_range,
                ["Open", "High", "Low", "Close"],
            ]
            .head(5)
            .to_dict("index")
        )

        log.warning(
            "Market-data validation: ticker=%s input_rows=%d "
            "invalid_dates=%d duplicate_dates=%d rejected_rows=%d "
            "rejection_reasons=%s bad_ohlc_samples=%s",
            ticker,
            original_count,
            invalid_dates,
            duplicate_dates,
            rejected,
            {
                key: count
                for key, count in reasons.items()
                if count
            },
            bad_range_samples,
        )

    clean = clean.loc[valid].copy()

    if "Adj Close" in clean.columns:
        clean["Adj Close"] = clean["Adj Close"].fillna(
            clean["Close"]
        )

    return clean


def validate_freshness(
    frame,
    max_age_days=DATA_MAX_AGE_DAYS,
    as_of=None,
):
    """Reject price history whose newest bar is too old."""

    if frame is None or frame.empty:
        raise MarketDataError(
            "Market-data provider returned no usable price rows."
        )

    latest = pd.Timestamp(frame.index.max()).date()

    today = as_of or datetime.now(timezone.utc).date()

    age_days = (today - latest).days

    if age_days < 0:
        raise MarketDataError(
            f"Market data contains a future bar dated {latest}."
        )

    if age_days > max_age_days:
        raise MarketDataError(
            f"Market data is stale: latest bar {latest} "
            f"is {age_days} days old "
            f"(maximum allowed: {max_age_days})."
        )

    return latest


def download_history(ticker, period="3y"):

    def fetch():
        frame = yf.download(
            ticker,
            period=period,
            interval="1d",
            auto_adjust=False,
            progress=False,
            threads=False,
        )

        if frame is None or frame.empty:
            raise MarketDataError(
                f"Yahoo Finance returned no rows for {ticker}."
            )

        return frame

    raw = retry_call(
        fetch,
        attempts=PROVIDER_RETRY_ATTEMPTS,
        base_delay=PROVIDER_RETRY_BASE_DELAY,
        should_retry=lambda exc: is_retryable_provider_error(
            exc,
            additional_exceptions=(
                TimeoutError,
                ConnectionError,
                YFRateLimitError,
            ),
        ),
    )

    # Pass ticker through so rejected rows can be traced to their symbol.
    clean = validate_price_frame(raw, ticker=ticker)

    validate_freshness(clean)

    try:
        save_prices(ticker, clean)
    except Exception:
        # Storage failure is visible but does not discard usable data.
        log.exception(
            "Could not store prices for %s",
            ticker,
        )

    return clean


def calculate_features(frame):

    close = (
        frame["Adj Close"]
        if "Adj Close" in frame.columns
        else frame["Close"]
    ).astype(float)

    volume = frame["Volume"].astype(float)
    raw_close = frame["Close"].astype(float)

    adj_factor = (
        (close / raw_close)
        .replace([np.inf, -np.inf], np.nan)
        .fillna(1.0)
    )

    ret1 = close.pct_change()
    ret5 = close.pct_change(5)
    ret20 = close.pct_change(20)

    ma20 = close.rolling(20).mean()
    ma50 = close.rolling(50).mean()
    ma200 = close.rolling(200).mean()

    delta = close.diff()

    gain = delta.clip(lower=0).rolling(14).mean()
    loss = (-delta.clip(upper=0)).rolling(14).mean()

    rs = gain / loss.replace(0, np.nan)

    rsi = 100 - 100 / (1 + rs)

    rsi = rsi.mask(
        (loss == 0) & (gain > 0),
        100.0,
    )

    rsi = rsi.mask(
        (gain == 0) & (loss > 0),
        0.0,
    )

    rsi = rsi.mask(
        (gain == 0) & (loss == 0),
        50.0,
    )

    ema12 = close.ewm(
        span=12,
        adjust=False,
    ).mean()

    ema26 = close.ewm(
        span=26,
        adjust=False,
    ).mean()

    macd = ema12 - ema26

    signal = macd.ewm(
        span=9,
        adjust=False,
    ).mean()

    return pd.DataFrame(
        {
            "ret1": ret1,
            "ret5": ret5,
            "ret20": ret20,
            "dist_ma20": close / ma20 - 1,
            "dist_ma50": close / ma50 - 1,
            "dist_ma200": close / ma200 - 1,
            "rsi14": rsi,
            "macd_pct": macd / close,
            "macd_signal_pct": signal / close,
            "volatility20": (
                ret1.rolling(20).std() * np.sqrt(252)
            ),
            "volume_ratio20": (
                volume / volume.rolling(20).mean()
            ),
            "range_pct": (
                (frame["High"] - frame["Low"])
                * adj_factor
                / close
            ),
            "close": close,
        },
        index=frame.index,
    ).replace([np.inf, -np.inf], np.nan)



def make_training_data(frame, cost=0.002, horizon=5):
    features = calculate_features(frame)

    # Match the forward evaluator:
    # enter at the next trading-session close,
    # exit after the specified number of holding sessions.
    entry_close = features["close"].shift(-1)
    exit_close = features["close"].shift(-(horizon + 1))
    future_return = exit_close / entry_close - 1

    data = features.drop(columns=["close"]).copy()
    data["target"] = (future_return > cost).astype(int)

    # Remove rows without a complete future outcome.
    data.loc[future_return.isna(), "target"] = np.nan

    return data.dropna()
