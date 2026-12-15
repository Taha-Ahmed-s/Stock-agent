from datetime import date, datetime
from unittest.mock import patch

import pytest

from agent import storage, universe


class Cursor:
    def __init__(self, row=None):
        self.row = row

    def fetchone(self):
        return self.row


class Connection:
    def __init__(self):
        self.calls = []

    def execute(self, sql, params=None):
        self.calls.append((sql, params))
        if sql.startswith("SELECT id,retrieved_at"):
            return Cursor({"id": 17, "retrieved_at": datetime(2026, 12, 10, 12, 0)})
        return Cursor()

    def executemany(self, sql, rows):
        rows = list(rows)
        self.calls.append((sql, rows))
        return Cursor()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def test_record_universe_snapshot_is_idempotent_and_inserts_sorted_symbols():
    con = Connection()
    with patch.object(storage, "connect", return_value=con), \
         patch.object(storage, "utcnow", return_value=datetime(2026, 12, 10, 12, 0)):
        result = storage.record_universe_snapshot(
            date(2026, 12, 10), ["MSFT", "AAPL", "AAPL"], "Nasdaq", "common-v1"
        )

    assert result["id"] == 17
    assert result["symbol_count"] == 2
    assert result["symbols_sha256"] == storage.sha256_text("AAPL\nMSFT")
    assert result["retrieved_at"] == "2026-12-10T12:00:00"
    insert_sql, insert_params = con.calls[0]
    assert insert_sql.count("%s") == len(insert_params) == 6
    member_sql, member_rows = con.calls[2]
    assert member_sql.count("%s") == 2
    assert member_rows == [(17, "AAPL"), (17, "MSFT")]


@pytest.mark.parametrize(
    "as_of_date,symbols,source,filter_version",
    [
        (date(2026, 12, 10), [], "Nasdaq", "v1"),
        (datetime(2026, 12, 10, 12), ["AAPL"], "Nasdaq", "v1"),
        ("not-a-date", ["AAPL"], "Nasdaq", "v1"),
        (date(2026, 12, 10), ["BRK-B"], "Nasdaq", "v1"),
        (date(2026, 12, 10), ["AAPL"], "", "v1"),
        (date(2026, 12, 10), ["AAPL"], "Nasdaq", ""),
    ],
)
def test_record_universe_snapshot_rejects_invalid_or_empty_evidence(
    as_of_date, symbols, source, filter_version
):
    with pytest.raises(ValueError):
        storage.record_universe_snapshot(as_of_date, symbols, source, filter_version)


def test_snapshot_comparison_reports_only_observed_additions_and_removals():
    older = {
        "id": 10, "as_of_date": "2026-12-01",
        "retrieved_at": "2026-12-01 12:00:00", "source": "Nasdaq",
        "filter_version": "v1", "symbol_count": 3,
    }
    newer = {
        "id": 11, "as_of_date": "2026-12-10",
        "retrieved_at": "2026-12-10 12:00:00", "source": "Nasdaq",
        "filter_version": "v1", "symbol_count": 3,
    }
    with patch.object(
        storage, "fetch_all",
        side_effect=[
            [older], [newer],
            [{"ticker": "AAPL"}, {"ticker": "MSFT"}, {"ticker": "XYZ"}],
            [{"ticker": "AAPL"}, {"ticker": "NVDA"}, {"ticker": "XYZ"}],
        ],
    ):
        result = storage.compare_universe_snapshots(10, 11)

    assert result["added"] == ["NVDA"]
    assert result["removed"] == ["MSFT"]
    assert result["unchanged_count"] == 2
    assert "not historical point-in-time membership" in result["comparison_scope"]


def test_snapshot_comparison_rejects_unknown_or_reversed_snapshots():
    with patch.object(storage, "fetch_all", side_effect=[[], []]):
        with pytest.raises(ValueError, match="Both snapshot IDs"):
            storage.compare_universe_snapshots(1, 2)

    later = {"id": 2, "as_of_date": "2026-12-10", "retrieved_at": "2026-12-10 12:00:00"}
    earlier = {"id": 1, "as_of_date": "2026-12-01", "retrieved_at": "2026-12-01 12:00:00"}
    with patch.object(storage, "fetch_all", side_effect=[[later], [earlier]]):
        with pytest.raises(ValueError, match="must not be later"):
            storage.compare_universe_snapshots(2, 1)


def test_list_universe_snapshots_clamps_limit():
    with patch.object(storage, "fetch_all", return_value=[]) as fetch:
        storage.list_universe_snapshots(9999)
    assert fetch.call_args.args[1] == (500,)


def test_observed_snapshot_applies_common_stock_filter_and_labels_source():
    with patch.object(universe, "record_universe_snapshot", return_value={"id": 4}) as save:
        result = universe.record_observed_universe_snapshot(
            ["AAPL", "BRK-B", "MSFT", "XYZ-U", "AAPL"], date(2026, 12, 10)
        )
    assert result == {"id": 4}
    kwargs = save.call_args.kwargs
    assert kwargs["symbols"] == ["AAPL", "BRK-B", "MSFT"]
    assert kwargs["source"] == universe.UNIVERSE_SOURCE
    assert kwargs["filter_version"] == universe.UNIVERSE_FILTER_VERSION


def test_observed_snapshot_does_not_turn_empty_or_unavailable_universe_into_membership():
    with pytest.raises(ValueError, match="empty or unavailable"):
        universe.record_observed_universe_snapshot([])



def test_snapshot_comparison_rejects_different_sources_or_filter_versions():
    older = {
        "id": 1, "as_of_date": "2026-12-01", "retrieved_at": "2026-12-01 12:00:00",
        "source": "Nasdaq", "filter_version": "v1",
    }
    newer = {
        "id": 2, "as_of_date": "2026-12-10", "retrieved_at": "2026-12-10 12:00:00",
        "source": "Other provider", "filter_version": "v1",
    }
    with patch.object(storage, "fetch_all", side_effect=[[older], [newer]]):
        with pytest.raises(ValueError, match="same source and eligibility-filter"):
            storage.compare_universe_snapshots(1, 2)


def test_universe_snapshot_symbols_returns_sorted_stored_membership():
    with patch.object(
        storage, "fetch_all",
        return_value=[{"ticker": "AAPL"}, {"ticker": "MSFT"}],
    ) as fetch:
        assert storage.universe_snapshot_symbols(17) == ["AAPL", "MSFT"]
    assert fetch.call_args.args[1] == (17,)
