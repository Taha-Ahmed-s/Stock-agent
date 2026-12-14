"""Database failure translation and transaction safety tests (no live DB required)."""
from unittest.mock import MagicMock, patch

import pymysql
import pytest

from agent import db
from agent.config import DB_HOST, DB_PORT


@pytest.mark.parametrize(
    ("errno", "code"),
    [
        (2002, "server_down"),
        (2003, "server_down"),
        (2006, "server_down"),
        (2013, "server_down"),
        (1045, "access_denied"),
        (1049, "missing_db"),
        (9999, "other"),
    ],
)
def test_operational_errors_are_classified(errno, code):
    error = pymysql.err.OperationalError(errno, "simulated failure")
    translated = db._classify(error)
    assert isinstance(translated, db.DatabaseUnavailable)
    assert translated.code == code
    assert translated.hint


def test_raw_connect_translates_connection_refused_without_network():
    error = pymysql.err.OperationalError(2003, "simulated connection refused")
    with patch.object(db.pymysql, "connect", side_effect=error):
        with pytest.raises(db.DatabaseUnavailable) as caught:
            db.raw_connect()
    assert caught.value.code == "server_down"
    assert f"{DB_HOST}:{DB_PORT}" in str(caught.value)


def test_connection_commits_and_closes_after_success():
    raw = MagicMock()
    connection = db.Connection(raw)
    with connection:
        pass
    raw.commit.assert_called_once_with()
    raw.rollback.assert_not_called()
    raw.close.assert_called_once_with()


def test_connection_rolls_back_and_closes_after_error():
    raw = MagicMock()
    connection = db.Connection(raw)
    with pytest.raises(ValueError, match="simulated"):
        with connection:
            raise ValueError("simulated failure")
    raw.rollback.assert_called_once_with()
    raw.commit.assert_not_called()
    raw.close.assert_called_once_with()


def test_connection_rolls_back_mysql_errors_and_logs_them(caplog):
    raw = MagicMock()
    connection = db.Connection(raw)
    error = pymysql.err.OperationalError(2006, "simulated server gone away")
    with caplog.at_level("ERROR", logger="agent.db"):
        with pytest.raises(pymysql.err.OperationalError):
            with connection:
                raise error
    raw.rollback.assert_called_once_with()
    raw.close.assert_called_once_with()
    assert "rolled back" in caplog.text
