import logging
import pandas as pd
import numpy as np
import yfinance as yf
from .storage import save_prices

log = logging.getLogger(__name__)

def validate_price_frame(frame):
    """Return clean daily OHLCV data; reject unusable or internally inconsistent rows."""
    if frame is None or frame.empty:
        return pd.DataFrame()
    clean=frame.copy()
    if isinstance(clean.columns,pd.MultiIndex):
        clean.columns=clean.columns.get_level_values(0)
    required=["Open","High","Low","Close","Volume"]
    missing=[column for column in required if column not in clean.columns]
    if missing:
        raise ValueError(f"Market data is missing required columns: {', '.join(missing)}")
    clean.index=pd.to_datetime(clean.index,errors="coerce")
    clean=clean.loc[~clean.index.isna()].sort_index()
    clean=clean.loc[~clean.index.duplicated(keep="last")]
    numeric=required+( ["Adj Close"] if "Adj Close" in clean.columns else [] )
    for column in numeric:
        clean[column]=pd.to_numeric(clean[column],errors="coerce")
    clean=clean.dropna(subset=required)
    positive=(clean[["Open","High","Low","Close"]]>0).all(axis=1)
    valid_volume=clean["Volume"]>=0
    valid_range=(clean["High"]>=clean["Low"]) & (clean["High"]>=clean[["Open","Close"]].max(axis=1)) & (clean["Low"]<=clean[["Open","Close"]].min(axis=1))
    valid=positive & valid_volume & valid_range
    if "Adj Close" in clean.columns:
        valid &= clean["Adj Close"].isna() | (clean["Adj Close"]>0)
    rejected=int((~valid).sum())
    if rejected:
        log.warning("Discarding %d invalid market-data rows",rejected)
    clean=clean.loc[valid].copy()
    if "Adj Close" in clean.columns:
        # Missing adjusted closes should fall back to raw close, not erase otherwise usable bars.
        clean["Adj Close"]=clean["Adj Close"].fillna(clean["Close"])
    return clean


def download_history(ticker, period="3y"):
    frame=yf.download(ticker,period=period,interval="1d",auto_adjust=False,
                      progress=False,threads=False)
    clean=validate_price_frame(frame)
    if clean.empty:
        return clean
    try:
        save_prices(ticker,clean)
    except Exception:
        # A storage problem should be visible, but must not stop analysis of data already in memory.
        log.exception("Could not store prices for %s",ticker)
    return clean

def calculate_features(frame):
    close = (frame["Adj Close"] if "Adj Close" in frame.columns else frame["Close"]).astype(float)
    volume = frame["Volume"].astype(float)
    raw_close = frame["Close"].astype(float)
    adj_factor = (close/raw_close).replace([np.inf,-np.inf],np.nan).fillna(1.0)
    ret1,ret5,ret20 = close.pct_change(),close.pct_change(5),close.pct_change(20)
    ma20,ma50,ma200 = close.rolling(20).mean(),close.rolling(50).mean(),close.rolling(200).mean()
    delta = close.diff()
    gain = delta.clip(lower=0).rolling(14).mean()
    loss = (-delta.clip(upper=0)).rolling(14).mean()
    rs = gain / loss.replace(0,np.nan)
    rsi = 100 - 100/(1+rs)
    # Explicitly define the mathematically degenerate rolling-window cases.
    rsi = rsi.mask((loss==0) & (gain>0),100.0)
    rsi = rsi.mask((gain==0) & (loss>0),0.0)
    rsi = rsi.mask((gain==0) & (loss==0),50.0)
    ema12,ema26 = close.ewm(span=12,adjust=False).mean(),close.ewm(span=26,adjust=False).mean()
    macd = ema12-ema26
    signal = macd.ewm(span=9,adjust=False).mean()
    return pd.DataFrame({
        "ret1":ret1,"ret5":ret5,"ret20":ret20,
        "dist_ma20":close/ma20-1,"dist_ma50":close/ma50-1,
        "dist_ma200":close/ma200-1,"rsi14":rsi,
        "macd_pct":macd/close,"macd_signal_pct":signal/close,
        "volatility20":ret1.rolling(20).std()*np.sqrt(252),
        "volume_ratio20":volume/volume.rolling(20).mean(),
        "range_pct":(frame["High"]-frame["Low"])*adj_factor/close,
        "close":close
    },index=frame.index).replace([np.inf,-np.inf],np.nan)

def make_training_data(frame,cost=0.002,horizon=5):
    features = calculate_features(frame)
    future_return = features["close"].shift(-horizon)/features["close"]-1
    data = features.drop(columns=["close"]).copy()
    data["target"] = (future_return-cost > 0).astype(int)
    data.loc[future_return.isna(),"target"] = np.nan
    return data.dropna()
