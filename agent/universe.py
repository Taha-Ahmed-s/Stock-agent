"""Capture and compare observed eligible ticker-universe snapshots.

Snapshots begin when collection is enabled. They are not a substitute for licensed
point-in-time constituent history or a delisted-company database.
"""
from datetime import datetime, timezone

from .discovery import common_stock_symbols
from .storage import record_universe_snapshot

UNIVERSE_SOURCE = "Nasdaq screener API (NASDAQ/NYSE/AMEX)"
UNIVERSE_FILTER_VERSION = "common-stock-1-5-alpha-v1"


def record_observed_universe_snapshot(symbols, as_of_date=None):
    """Persist one complete observed universe after applying the versioned filter."""
    eligible = sorted(set(common_stock_symbols(symbols or [])))
    if not eligible:
        raise ValueError("Cannot record an empty or unavailable ticker-universe snapshot.")
    observed_date = as_of_date or datetime.now(timezone.utc).date()
    return record_universe_snapshot(
        as_of_date=observed_date,
        symbols=eligible,
        source=UNIVERSE_SOURCE,
        filter_version=UNIVERSE_FILTER_VERSION,
    )
