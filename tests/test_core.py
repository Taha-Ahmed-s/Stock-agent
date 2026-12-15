import pandas as pd
import numpy as np
from agent.storage import sha256_text
from agent.market import calculate_features,make_training_data,validate_price_frame
from agent.discovery import extract_tickers,TICKER_RE,common_stock_symbols
from agent.validation import clean_news_query,clamp_int,is_valid_ticker

def sample_prices(n=320):
    index = pd.date_range("2020-01-01",periods=n,freq="B")
    rng = np.random.default_rng(7)
    close = 100*np.exp(np.cumsum(rng.normal(0.0005,0.015,n)))
    return pd.DataFrame({
        "Open":close*0.999,"High":close*1.01,"Low":close*0.99,
        "Close":close,"Adj Close":close,
        "Volume":rng.integers(100000,1000000,n)
    },index=index)

def test_hash_is_deterministic():
    assert sha256_text("abc")==sha256_text("abc")
    assert sha256_text("abc")!=sha256_text("abd")

def test_features_exist_and_rsi_bounds():
    frame = calculate_features(sample_prices())
    assert "rsi14" in frame
    assert frame["rsi14"].dropna().between(0,100).all()

def test_labels_are_binary():
    frame = make_training_data(sample_prices())
    assert set(frame["target"].unique()).issubset({0,1})
    assert len(frame)>0

def test_training_labels_match_forward_evaluation_entry_and_exit():
    dates = pd.date_range("2025-01-01", periods=240, freq="B")
    close = np.full(240, 100.0)

    # Signal at index 205:
    # Old target: 100 -> 101 over five sessions (positive).
    # Correct target: 100 -> 100 over five sessions after entry (negative).
    close[210] = 101.0
    close[211] = 100.0

    # Signal at index 215:
    # Entry at 216 = 100; exit at 221 = 101 (positive).
    close[221] = 101.0

    prices = pd.DataFrame({
        "Open": close,
        "High": close * 1.01,
        "Low": close * 0.99,
        "Close": close,
        "Adj Close": close,
        "Volume": np.full(240, 500000),
    }, index=dates)

    result = make_training_data(prices, cost=0.002, horizon=5)

    assert result.loc[dates[205], "target"] == 0
    assert result.loc[dates[215], "target"] == 1

    # The final six signal dates cannot have a complete t+1 to t+6 outcome.
    assert all(date not in result.index for date in dates[-6:])

def test_range_pct_uses_adjusted_scale():
    prices = sample_prices()
    prices["Adj Close"] = prices["Close"]*0.5   # e.g. heavy dividend/split adjustment
    frame = calculate_features(prices)
    assert abs(frame["range_pct"].dropna().iloc[-1]-0.02/0.99)<0.01

def test_ticker_regex_compiles_and_extracts():
    assert TICKER_RE.pattern
    found = extract_tickers("NVDA surges after earnings; FDA approves $MRNA drug, CEO says")
    assert found==["MRNA","NVDA"]

def test_single_letters_and_acronyms_ignored_unless_cashtag():
    assert extract_tickers("A new report from the U.S. SEC and the CEO")==[]
    assert extract_tickers("$A jumps")==["A"]

def test_common_stock_filter():
    assert common_stock_symbols(["AAPL","BRK-B","WARRANTW1","MSFT"])==["AAPL","BRK-B","MSFT"]

def test_validation_helpers():
    assert clean_news_query("   ","default")=="default"
    assert clean_news_query("a   b","d")=="a b"
    assert len(clean_news_query("x"*500,"d"))==200
    assert clamp_int("9999",1,500,100)==500
    assert clamp_int("abc",1,500,100)==100
    assert is_valid_ticker("AAPL") and not is_valid_ticker("aapl; DROP")


def test_rsi_handles_no_losses_and_flat_prices():
    rising=sample_prices(80)
    rising["Close"]=np.arange(1,81,dtype=float)
    rising["Adj Close"]=rising["Close"]
    rising["Open"]=rising["Close"]
    rising["High"]=rising["Close"]+1
    rising["Low"]=rising["Close"]-1
    assert calculate_features(rising)["rsi14"].dropna().iloc[-1]==100.0

    flat=sample_prices(80)
    for column in ("Open","High","Low","Close","Adj Close"):
        flat[column]=100.0
    assert calculate_features(flat)["rsi14"].dropna().iloc[-1]==50.0

    falling=sample_prices(80)
    falling["Close"]=np.arange(80,0,-1,dtype=float)
    falling["Adj Close"]=falling["Close"]
    falling["Open"]=falling["Close"]
    falling["High"]=falling["Close"]+1
    falling["Low"]=falling["Close"]-1
    assert calculate_features(falling)["rsi14"].dropna().iloc[-1]==0.0


def test_validate_price_frame_deduplicates_and_drops_invalid_rows():
    frame=sample_prices(5)
    frame.iloc[2,frame.columns.get_loc("High")]=1.0
    frame=pd.concat([frame,frame.iloc[[0]]])
    clean=validate_price_frame(frame)
    assert clean.index.is_unique
    assert len(clean)==4

    missing_adjusted=sample_prices(5)
    missing_adjusted.loc[missing_adjusted.index[-1],"Adj Close"]=np.nan
    fallback=validate_price_frame(missing_adjusted)
    assert fallback["Adj Close"].iloc[-1]==fallback["Close"].iloc[-1]


def test_validate_price_frame_rejects_missing_required_columns():
    try:
        validate_price_frame(pd.DataFrame({"Close":[10.0]}))
    except ValueError as exc:
        assert "required columns" in str(exc)
    else:
        raise AssertionError("expected ValueError")


def test_screener_security_filter_requires_positive_common_stock_evidence():
    from agent.discovery import _is_common_stock_screener_row

    assert _is_common_stock_screener_row({
        "symbol": "AAPL", "name": "Apple Inc. Common Stock"
    })
    assert _is_common_stock_screener_row({
        "symbol": "ABC", "securityType": "CS", "name": "Example issuer"
    })
    assert not _is_common_stock_screener_row({
        "symbol": "OXBRW", "name": "Oxbridge Re Holdings Limited"
    })
    assert not _is_common_stock_screener_row({
        "symbol": "PACHW", "name": "Example Acquisition Corp. Warrant"
    })
    assert not _is_common_stock_screener_row({
        "symbol": "UNKNOWN", "name": "Example issuer", "securityType": "OTHER"
    })
    assert not _is_common_stock_screener_row({
        "symbol": "MISSING", "name": ""
    })
    assert not _is_common_stock_screener_row({
        "symbol": "AMBIG", "name": "Example Holdings Inc."
    })
    assert _is_common_stock_screener_row({
        "symbol": "ORD", "name": "Example Holdings Ordinary Shares"
    })


def test_screener_security_filter_rejects_non_common_types_even_with_common_name():
    from agent.discovery import _is_common_stock_screener_row

    for security_type in ("WARRANT", "RIGHT", "UNIT", "PFD", "ETF", "UNKNOWN"):
        assert not _is_common_stock_screener_row({
            "symbol": "TEST", "securityType": security_type,
            "name": "Example Company Common Stock",
        })

def test_saaqu_acquisition_units_are_not_classified_as_common_stock():
    from agent.discovery import _is_common_stock_screener_row

    assert not _is_common_stock_screener_row({
        "symbol": "SAAQU",
        "name": "Space Asset Acquisition Units",
    })

def test_nasdaq_screener_realistic_security_name_examples():
    from agent.discovery import _is_common_stock_screener_row

    # Shapes and display names observed in Nasdaq's public screener response.
    assert not _is_common_stock_screener_row({
        "symbol": "SAAQU",
        "name": "Space Asset Acquisition Corp. Units",
    })
    assert _is_common_stock_screener_row({
        "symbol": "AAPL",
        "name": "Apple Inc. Common Stock",
    })
    assert _is_common_stock_screener_row({
        "symbol": "MSFT",
        "name": "Microsoft Corporation Common Stock",
    })
    assert not _is_common_stock_screener_row({
        "symbol": "OXBRW",
        "name": "Oxbridge Re Holdings Limited Warrant expiring 3/26/2029",
    })


def test_common_stock_filter_rejects_non_dict_screener_rows():
    from agent.discovery import _is_common_stock_screener_row

    assert not _is_common_stock_screener_row(None)
    assert not _is_common_stock_screener_row("AAPL")
