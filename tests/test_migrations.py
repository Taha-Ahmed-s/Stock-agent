from agent import migrations, config

def test_split_statements_ignores_comments():
    sql = "-- c\nCREATE TABLE a (id INT);\n\n-- d\nCREATE TABLE b (id INT);\n"
    assert migrations.split_statements(sql) == ["CREATE TABLE a (id INT)", "CREATE TABLE b (id INT)"]

def test_initial_migration_defines_all_tables():
    text = (config.MIGRATIONS_DIR / "001_initial.sql").read_text(encoding="utf-8")
    statements = migrations.split_statements(text)
    for table in ("raw_documents", "prices", "opportunities", "model_runs"):
        assert any(f"CREATE TABLE IF NOT EXISTS {table}" in s for s in statements)
    assert "?" not in text   # no SQLite-style placeholders

def test_migration_files_are_ordered_and_unique():
    names = [p.stem for p in migrations.migration_files()]
    assert names == sorted(names) and len(names) == len(set(names))


def test_applied_migration_checksum_mismatch_fails_closed(tmp_path):
    migration=tmp_path/"001_initial.sql"
    migration.write_text("CREATE TABLE example (id INT);",encoding="utf-8")
    try:
        migrations.verify_applied_migrations({"001_initial":"wrong-checksum"},[migration])
    except RuntimeError as exc:
        assert "has changed" in str(exc)
        assert "new numbered migration" in str(exc)
    else:
        raise AssertionError("expected migration checksum mismatch to fail")



def test_universe_snapshot_migration_creates_metadata_and_member_tables():
    text = (config.MIGRATIONS_DIR / "004_universe_snapshots.sql").read_text(encoding="utf-8")
    statements = migrations.split_statements(text)
    assert any("CREATE TABLE IF NOT EXISTS universe_snapshots" in s for s in statements)
    assert any("CREATE TABLE IF NOT EXISTS universe_snapshot_symbols" in s for s in statements)
    assert "symbols_sha256" in text
    assert "retrieved_at" in text
    assert "fk_universe_symbol_snapshot" in text


def test_opportunity_metric_metadata_migration_is_additive():
    text = (config.MIGRATIONS_DIR / "005_opportunity_metric_metadata.sql").read_text(
        encoding="utf-8"
    )
    normalized = " ".join(migrations.split_statements(text)).lower()
    assert "alter table opportunities" in normalized
    assert "add column return_metric" in normalized
    assert "add column analysis_version" in normalized
