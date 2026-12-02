from nexaro_core.database.migrations import MIGRATIONS_DIR, platform_migrations


def test_platform_migrations_keep_one_global_contiguous_sequence() -> None:
    migrations = platform_migrations()
    assert [migration.version for migration in migrations] == list(range(2, 28))
    assert [migration.name for migration in migrations[-5:]] == [
        "code_validation",
        "desktop_devices",
        "desktop_approval_tokens",
        "factory_patch_engine",
        "project_factory_templates",
    ]


def test_desktop_and_patch_engine_sql_exist_for_both_engines() -> None:
    for engine in ("sqlite", "postgresql"):
        directory = MIGRATIONS_DIR / engine
        assert (directory / "0024_desktop_devices.sql").is_file()
        assert (directory / "0025_desktop_approval_tokens.sql").is_file()
        assert (directory / "0026_factory_patch_engine.sql").is_file()
        assert (directory / "0027_project_factory_templates.sql").is_file()
