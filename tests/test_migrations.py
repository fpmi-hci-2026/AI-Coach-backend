"""Проверка Alembic-миграций: baseline создаёт 14 таблиц, откат и повторный накат работают."""

from __future__ import annotations

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url

EXPECTED_TABLES = {
    "users",
    "equipment",
    "injuries",
    "user_equipment",
    "user_injuries",
    "exercises",
    "saved_plans",
    "workout_history",
    "workout_items",
    "feedback",
    "difficulty_level_words",
    "system_settings",
    "password_reset_tokens",
    "agent_audit_log",
}


def test_migration_creates_14_tables(prepared_db) -> None:
    inspector = inspect(prepared_db)
    tables = set(inspector.get_table_names())
    assert EXPECTED_TABLES.issubset(tables)
    assert tables == EXPECTED_TABLES | {"alembic_version"}

    # Проверяем ключевые объекты схемы.
    indexes = {idx["name"] for idx in inspector.get_indexes("exercises")}
    assert "ix_exercises_features" in indexes
    settings_indexes = {idx["name"] for idx in inspector.get_indexes("system_settings")}
    assert "uq_system_settings_one_active" in settings_indexes
    assert inspector.get_foreign_keys("feedback")


def test_alembic_downgrade_and_upgrade_cycle(test_database_url: str) -> None:
    from alembic import command
    from alembic.config import Config

    url = make_url(test_database_url)
    temp_db = "ai_coach_migration_cycle"
    admin_engine = create_engine(
        url.set(database="postgres"), isolation_level="AUTOCOMMIT"
    )
    temp_url = url.set(database=temp_db)
    temp_engine = None
    try:
        try:
            with admin_engine.connect() as conn:
                conn.execute(text(f'DROP DATABASE IF EXISTS "{temp_db}" WITH (FORCE)'))
                conn.execute(text(f'CREATE DATABASE "{temp_db}"'))
        except Exception as exc:  # noqa: BLE001
            import pytest

            pytest.skip(f"Нет прав на создание временной БД: {exc}")

        from tests.conftest import ROOT

        cfg = Config(str(ROOT / "alembic.ini"))
        cfg.set_main_option("script_location", str(ROOT / "alembic"))
        cfg.set_main_option("sqlalchemy.url", temp_url.render_as_string(hide_password=False).replace("%", "%%"))

        command.upgrade(cfg, "head")
        temp_engine = create_engine(temp_url)
        assert EXPECTED_TABLES.issubset(set(inspect(temp_engine).get_table_names()))

        command.downgrade(cfg, "base")
        remaining = set(inspect(temp_engine).get_table_names())
        assert not (EXPECTED_TABLES & remaining), f"После downgrade остались таблицы: {remaining}"

        command.upgrade(cfg, "head")
        assert EXPECTED_TABLES.issubset(set(inspect(temp_engine).get_table_names()))
    finally:
        if temp_engine is not None:
            temp_engine.dispose()
        try:
            with admin_engine.connect() as conn:
                conn.execute(text(f'DROP DATABASE IF EXISTS "{temp_db}" WITH (FORCE)'))
        finally:
            admin_engine.dispose()
