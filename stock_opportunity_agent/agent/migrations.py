"""Tiny versioned-migration runner: migrations/NNN_name.sql applied once, in order."""
import hashlib
import logging
from datetime import datetime, timezone
from . import config
from .db import connect

log = logging.getLogger(__name__)


def split_statements(sql):
    lines = [line for line in sql.splitlines() if not line.strip().startswith("--")]
    return [part.strip() for part in "\n".join(lines).split(";") if part.strip()]


def _checksum(text):
    return hashlib.sha256(text.replace("\r\n", "\n").encode("utf-8")).hexdigest()


def migration_files():
    return sorted(config.MIGRATIONS_DIR.glob("*.sql"))


def verify_applied_migrations(done, paths=None):
    """Fail closed if an already-applied migration was edited in place."""
    for path in paths if paths is not None else migration_files():
        if path.stem not in done:
            continue
        digest=_checksum(path.read_text(encoding="utf-8"))
        if done[path.stem] != digest:
            raise RuntimeError(
                f"Applied migration {path.stem} has changed. Restore its original contents "
                "and add a new numbered migration for schema changes."
            )


def apply_migrations():
    """Apply pending migrations. Returns the list of versions applied now."""
    applied_now = []
    with connect() as con:
        con.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations ("
            "version VARCHAR(64) NOT NULL PRIMARY KEY, checksum CHAR(64) NOT NULL, "
            "applied_at DATETIME NOT NULL) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4")
        lock = con.execute("SELECT GET_LOCK('stock_agent_migrate', 30) AS got").fetchone()
        if not lock or lock["got"] != 1:
            raise RuntimeError("Another process is applying migrations; try again in a moment.")
        try:
            done = {r["version"]: r["checksum"]
                    for r in con.execute("SELECT version, checksum FROM schema_migrations").fetchall()}
            files=migration_files()
            verify_applied_migrations(done,files)
            for path in files:
                text = path.read_text(encoding="utf-8")
                digest = _checksum(text)
                if path.stem in done:
                    continue
                log.info("Applying migration %s", path.stem)
                for statement in split_statements(text):
                    con.execute(statement)
                con.execute("INSERT INTO schema_migrations (version, checksum, applied_at) VALUES (%s,%s,%s)",
                            (path.stem, digest, datetime.now(timezone.utc).replace(tzinfo=None)))
                con.commit()
                applied_now.append(path.stem)
        finally:
            con.execute("SELECT RELEASE_LOCK('stock_agent_migrate')")
    return applied_now


def current_version():
    with connect() as con:
        row = con.execute("SELECT MAX(version) AS v FROM schema_migrations").fetchone()
    return row["v"] if row else None
