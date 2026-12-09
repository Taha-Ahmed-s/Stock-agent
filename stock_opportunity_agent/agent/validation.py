import re

TICKER_FULL = re.compile(r"^[A-Z][A-Z0-9.\-]{0,9}$")


def is_valid_ticker(value):
    return bool(value) and bool(TICKER_FULL.match(value))


def clean_news_query(value, default):
    text = re.sub(r"\s+", " ", (value or "")).strip()
    return text[:200] if text else default


def clamp_int(value, low, high, default):
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, number))
