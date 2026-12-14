"""Disposable MySQL dump/restore smoke test.

This script is deliberately opt-in and refuses non-loopback hosts. It creates and
drops only two fixed, test-only databases. Never point it at a production server.
"""
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import pymysql


def main():
    if os.getenv("STOCK_AGENT_BACKUP_TEST") != "1":
        raise SystemExit("Refusing to run: set STOCK_AGENT_BACKUP_TEST=1 explicitly.")
    if os.getenv("STOCK_AGENT_BACKUP_TEST_DATABASE") != "stock_agent_backup_test":
        raise SystemExit(
            "Refusing to run: STOCK_AGENT_BACKUP_TEST_DATABASE must be exactly "
            "'stock_agent_backup_test'."
        )

    host = os.getenv("BACKUP_TEST_HOST", "127.0.0.1")
    if host not in {"127.0.0.1", "localhost", "::1"}:
        raise SystemExit("Refusing to run against a non-local database host.")
    port = int(os.getenv("BACKUP_TEST_PORT", "3306"))
    user = os.getenv("BACKUP_TEST_USER", "root")
    password = os.getenv("BACKUP_TEST_PASSWORD", "")

    dump_bin = shutil.which("mysqldump") or shutil.which("mariadb-dump")
    client_bin = shutil.which("mysql") or shutil.which("mariadb")
    if not dump_bin or not client_bin:
        raise SystemExit("Install the MySQL/MariaDB client tools (mysqldump and mysql).")

    source_db = "stock_agent_backup_test_source"
    restored_db = "stock_agent_backup_test_restored"
    connection = pymysql.connect(
        host=host, port=port, user=user, password=password,
        charset="utf8mb4", autocommit=True,
    )

    created_databases = []
    try:
        with connection.cursor() as cursor:
            # Never delete pre-existing databases, even if their names match.
            cursor.execute("SELECT SCHEMA_NAME FROM information_schema.SCHEMATA")
            existing = {row[0] for row in cursor.fetchall()}
            collisions = existing.intersection({source_db, restored_db})
            if collisions:
                raise RuntimeError(
                    "Refusing to use pre-existing test database(s): "
                    + ", ".join(sorted(collisions))
                )
            cursor.execute(f"CREATE DATABASE `{source_db}` CHARACTER SET utf8mb4")
            created_databases.append(source_db)
            cursor.execute(f"CREATE DATABASE `{restored_db}` CHARACTER SET utf8mb4")
            created_databases.append(restored_db)
            cursor.execute(
                f"CREATE TABLE `{source_db}`.recovery_probe ("
                "id INT NOT NULL PRIMARY KEY, payload VARCHAR(100) NOT NULL) ENGINE=InnoDB"
            )
            cursor.execute(
                f"INSERT INTO `{source_db}`.recovery_probe (id, payload) VALUES "
                "(1, 'backup-restore-check'), (2, 'second-row')"
            )

        with tempfile.TemporaryDirectory(prefix="stock-agent-backup-test-") as temp_dir:
            temp = Path(temp_dir)
            defaults_file = temp / "client.cnf"
            dump_file = temp / "recovery.sql"
            defaults_file.write_text(
                "[client]\n"
                f"host={host}\nport={port}\nuser={user}\n"
                f"password={password}\n"
                "default-character-set=utf8mb4\n",
                encoding="utf-8",
            )
            try:
                defaults_file.chmod(0o600)
            except OSError:
                pass

            with dump_file.open("wb") as dump_output:
                subprocess.run(
                    [dump_bin, f"--defaults-extra-file={defaults_file}",
                     "--single-transaction", "--routines", "--skip-comments", source_db],
                    check=True, stdout=dump_output, stderr=subprocess.PIPE,
                )
            if not dump_file.is_file() or dump_file.stat().st_size == 0:
                raise RuntimeError("Database dump was empty.")

            with dump_file.open("rb") as sql_input:
                subprocess.run(
                    [client_bin, f"--defaults-extra-file={defaults_file}", restored_db],
                    check=True, stdin=sql_input, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                )

        with connection.cursor() as cursor:
            cursor.execute(
                f"SELECT id, payload FROM `{restored_db}`.recovery_probe ORDER BY id"
            )
            rows = cursor.fetchall()
        expected = ((1, "backup-restore-check"), (2, "second-row"))
        actual = tuple((row[0], row[1]) for row in rows)
        if actual != expected:
            raise RuntimeError(f"Restored rows did not match: {actual!r}")
        print("PASS: database dump created, restored into a separate database, and verified.")
    finally:
        try:
            with connection.cursor() as cursor:
                for database in reversed(created_databases):
                    cursor.execute(f"DROP DATABASE IF EXISTS `{database}`")
        finally:
            connection.close()


if __name__ == "__main__":
    main()
