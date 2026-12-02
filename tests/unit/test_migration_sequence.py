from nexaro_core.database.migrations import MIGRATIONS_DIR, platform_migrations


def test_platform_migrations_keep_one_global_contiguous_sequence() -> None:
    migrations = platform_migrations()
    assert [migration.version for migration in migrations] == list(range(2, 27))
    assert [migration.name for migration in migrations[-4:]] == [
        "code_validation",
        "desktop_devices",
        "desktop_approval_tokens",
        "factory_patch_engine",
    ]
