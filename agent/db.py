"""MySQL access layer (PyMySQL). Works with MySQL 8 and with the MariaDB that ships with XAMPP."""
import logging
import pymysql
import pymysql.cursors
from . import config

log = logging.getLogger(__name__)


class DatabaseUnavailable(Exception):
    """Raised when MySQL cannot be used; `code` says why and `hint` says what to do."""

    def __init__(self, code, message, hint):
        super().__init__(message)
        self.code = code
        self.hint = hint


def _classify(exc):
    errno = exc.args[0] if exc.args else None
    where = f"{config.DB_HOST}:{config.DB_PORT}"
    if errno in (2002, 2003, 2006, 2013):
        return DatabaseUnavailable(
            "server_down", f"Cannot reach MySQL at {where}.",
            "Start MySQL (XAMPP Control Panel -> Start next to MySQL), or run Start App.bat, "
            "which tries to start it. Check DB_HOST / DB_PORT in .env.")
    if errno == 1045:
        return DatabaseUnavailable(
            "access_denied", f"MySQL rejected user '{config.DB_USER}'.",
            "Run Install.bat again to recreate the database user, or fix DB_USER / DB_PASSWORD in .env.")
    if errno == 1049:
        return DatabaseUnavailable(
            "missing_db", f"Database '{config.DB_NAME}' does not exist.",
            "Run Install.bat to create it.")
    return DatabaseUnavailable("other", f"MySQL error: {exc}", "See logs/app.log for details.")


def raw_connect(host=None, port=None, user=None, password=None, database=None, timeout=5):
    """Open a raw PyMySQL connection; translate connection errors to DatabaseUnavailable."""
    kwargs = dict(host=host or config.DB_HOST, port=port or config.DB_PORT,
                  user=user if user is not None else config.DB_USER,
                  password=password if password is not None else config.DB_PASSWORD,
                  charset="utf8mb4", cursorclass=pymysql.cursors.DictCursor,
                  connect_timeout=timeout, autocommit=False)
    if database:
        kwargs["database"] = database
    try:
        return pymysql.connect(**kwargs)
    except pymysql.err.OperationalError as exc:
        err = _classify(exc)
        log.error("Database connection failed: %s", exc)
        raise err from exc


class Connection:
    """Small wrapper: commit on success, roll back on error, always close."""

    def __init__(self, raw):
        self._raw = raw

    def execute(self, sql, params=None):
        cursor = self._raw.cursor()
        cursor.execute(sql, params)
        return cursor

    def executemany(self, sql, rows):
        cursor = self._raw.cursor()
        cursor.executemany(sql, rows)
        return cursor

    def commit(self):
        self._raw.commit()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        try:
            if exc_type is None:
                self._raw.commit()
            else:
                self._raw.rollback()
                if issubclass(exc_type, pymysql.MySQLError):
                    log.error("Database operation failed and was rolled back: %s", exc)
        finally:
            self._raw.close()
        return False


def connect():
    return Connection(raw_connect(database=config.DB_NAME))


def fetch_all(sql, params=None):
    with connect() as con:
        return list(con.execute(sql, params).fetchall())


def fetch_one(sql, params=None):
    with connect() as con:
        return con.execute(sql, params).fetchone()
