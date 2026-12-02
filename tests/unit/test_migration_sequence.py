from pathlib import Path

from nexaro_core.database.migrations import MIGRATIONS_DIR, platform_migrations


def test_platform_migrations_keep_one_global_contiguous_sequence() -> None:
    migrations = platform_migrations()
    assert [migration.version for migration in migrations] == list(range(1, 26))
    assert [migration.name for migration in migrations[-3:]] == [
        "code_validation",
        "desktop_devices",
        "desktop_approval_tokens",
    ]


def test_desktop_migration_sql_exists_for_both_database_engines() -> None:
    for engine in ("sqlite", "postgresql"):
        directory = MIGRATIONS_DIR / engine
        assert (directory / "0024_desktop_devices.sql").is_file()
        assert (directory / "0025_desktop_approval_tokens.sql").is_file()
