"""Command-line database tools:  python -m agent.db_setup  init | migrate | check | selftest

Exit codes: 0 ok, 10 MySQL not reachable, 11 access denied, 12 database missing, 1 other error.
"""
import os
import re
import secrets
import sys
import pymysql
from . import config
from .db import DatabaseUnavailable, raw_connect, connect
from .migrations import apply_migrations, current_version

EXIT = {"server_down": 10, "access_denied": 11, "missing_db": 12}
NAME_RE = re.compile(r"^[A-Za-z0-9_]{1,40}$")
ENV_PATH = config.ROOT / ".env"


def _read_env(path):
    values = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, _, value = line.partition("=")
                values[key.strip()] = value.strip().strip('"')
    return values


def _write_env(path, updates):
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    seen = set()
    for i, line in enumerate(lines):
        key = line.split("=", 1)[0].strip()
        if key in updates and not line.strip().startswith("#"):
            lines[i] = f"{key}={updates[key]}"
            seen.add(key)
    lines += [f"{k}={v}" for k, v in updates.items() if k not in seen]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def cmd_init():
    admin_user = os.getenv("DB_ADMIN_USER", "root")
    admin_pw = os.getenv("DB_ADMIN_PASSWORD", "")
    existing = _read_env(ENV_PATH)
    host = existing.get("DB_HOST", config.DB_HOST)
    port = int(os.getenv("INSTALL_DB_PORT") or existing.get("DB_PORT") or config.DB_PORT)
    name = existing.get("DB_NAME", config.DB_NAME)
    user = existing.get("DB_USER", config.DB_USER)
    password = existing.get("DB_PASSWORD") or secrets.token_urlsafe(24)
    if not (NAME_RE.match(name) and NAME_RE.match(user)):
        print("DB_NAME and DB_USER may only contain letters, digits and underscores.")
        return 1
    try:
        admin = raw_connect(host=host, port=port, user=admin_user, password=admin_pw)
    except DatabaseUnavailable as exc:
        print(f"{exc} {exc.hint}")
        return EXIT.get(exc.code, 1)
    try:
        with admin.cursor() as cur:
            cur.execute(f"CREATE DATABASE IF NOT EXISTS `{name}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci")
            for account_host in ("localhost", "127.0.0.1"):
                cur.execute("CREATE USER IF NOT EXISTS %s@%s IDENTIFIED BY %s", (user, account_host, password))
                cur.execute("ALTER USER %s@%s IDENTIFIED BY %s", (user, account_host, password))
                cur.execute(f"GRANT ALL PRIVILEGES ON `{name}`.* TO %s@%s", (user, account_host))
            cur.execute("FLUSH PRIVILEGES")
        admin.commit()
    except pymysql.MySQLError as exc:
        print(f"Could not create the database or user: {exc}")
        return 1
    finally:
        admin.close()

    try:  # prove the new account works before saving anything
        raw_connect(host=host, port=port, user=user, password=password, database=name).close()
    except DatabaseUnavailable as exc:
        print(f"Created the account but could not log in with it: {exc} {exc.hint}")
        return EXIT.get(exc.code, 1)

    updates = {"DB_HOST": host, "DB_PORT": str(port), "DB_NAME": name, "DB_USER": user,
               "DB_PASSWORD": password}
    for env_key, setting in (("INSTALL_SEC_USER_AGENT", "SEC_USER_AGENT"),):
        if os.getenv(env_key):
            updates[setting] = os.getenv(env_key)
    if not ENV_PATH.exists():
        updates.setdefault("APP_PORT", "8501")
        updates.setdefault("CHROME_APP_MODE", "true")
        updates.setdefault("LOG_LEVEL", "INFO")
    _write_env(ENV_PATH, updates)
    print(f"Database '{name}' and user '{user}' are ready. Settings saved to .env")
    return 0


def cmd_migrate():
    try:
        applied = apply_migrations()
    except DatabaseUnavailable as exc:
        print(f"{exc} {exc.hint}")
        return EXIT.get(exc.code, 1)
    except Exception as exc:
        print(f"Migration failed: {exc}")
        return 1
    print("Applied: " + ", ".join(applied) if applied else "Database schema is up to date.")
    return 0


def cmd_check():
    try:
        with connect() as con:
            con.execute("SELECT 1")
        print(f"MySQL OK at {config.DB_HOST}:{config.DB_PORT}, database '{config.DB_NAME}', "
              f"schema version {current_version() or 'none (run migrate)'}")
        return 0
    except DatabaseUnavailable as exc:
        print(f"{exc} {exc.hint}")
        return EXIT.get(exc.code, 1)
    except pymysql.MySQLError as exc:
        print(f"MySQL error: {exc}")
        return 1


def cmd_selftest():
    """Create / read / update / delete round trip against the real database."""
    from .storage import (save_document, save_prices, record_opportunity, record_model_run,
                          latest_opportunities, recent_documents, table_counts, utcnow)
    import pandas as pd
    failures = []

    def step(label, ok):
        print(("PASS  " if ok else "FAIL  ") + label)
        if not ok:
            failures.append(label)

    try:
        apply_migrations()
        marker = "__selftest__"
        save_document(marker, "https://example.invalid/selftest", "now", "Self-test", "body", "test")
        step("create + read document", any(d["source"] == marker for d in recent_documents(200)))
        with connect() as con:
            con.execute("UPDATE raw_documents SET verification_status=%s WHERE source=%s", ("edited", marker))
            row = con.execute("SELECT verification_status FROM raw_documents WHERE source=%s", (marker,)).fetchone()
        step("update document", bool(row) and row["verification_status"] == "edited")
        frame = pd.DataFrame({"Open": [1.0, float("nan")], "High": [2.0, 2.0], "Low": [0.5, 0.5],
                              "Close": [1.5, 1.6], "Adj Close": [1.5, 1.6], "Volume": [10, 20]},
                             index=pd.to_datetime(["2020-01-02", "2020-01-03"]))
        save_prices("ZZTEST", frame)
        save_prices("ZZTEST", frame)  # second write must update, not fail or duplicate
        with connect() as con:
            n = con.execute("SELECT COUNT(*) AS n FROM prices WHERE ticker='ZZTEST'").fetchone()["n"]
        step("save prices (idempotent upsert)", n == 2)
        record_opportunity("ZZTEST", utcnow(), 0.6, 0.01, 10.0, "WATCHLIST", "selftest", {"k": 1})
        step("record + retrieve opportunity", any(o["ticker"] == "ZZTEST" for o in latest_opportunities(500)))
        record_model_run("selftest", {"ok": True}, "selftest")
        step("record model run", table_counts()["model_runs"] >= 1)
    except Exception as exc:
        step(f"unexpected error: {exc}", False)
    finally:
        try:
            with connect() as con:
                con.execute("DELETE FROM raw_documents WHERE source='__selftest__'")
                con.execute("DELETE FROM prices WHERE ticker='ZZTEST'")
                con.execute("DELETE FROM opportunities WHERE ticker='ZZTEST'")
                con.execute("DELETE FROM model_runs WHERE status='selftest'")
            step("delete test rows", True)
        except Exception as exc:
            step(f"delete test rows: {exc}", False)
    print("ALL CHECKS PASSED" if not failures else f"{len(failures)} CHECK(S) FAILED")
    return 0 if not failures else 1


def main(argv=None):
    argv = argv if argv is not None else sys.argv[1:]
    commands = {"init": cmd_init, "migrate": cmd_migrate, "check": cmd_check, "selftest": cmd_selftest}
    if len(argv) != 1 or argv[0] not in commands:
        print(__doc__)
        return 1
    return commands[argv[0]]()


if __name__ == "__main__":
    sys.exit(main())
