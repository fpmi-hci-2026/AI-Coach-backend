"""Общие фикстуры pytest: чистая тестовая БД PostgreSQL, миграции, seed, импорт.

Тестовая БД задаётся переменной окружения TEST_DATABASE_URL (в CI — сервис
postgres). По умолчанию используется локальная БД ai_coach_test.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

TEST_DATABASE_URL = (
    os.environ.get("TEST_DATABASE_URL")
    or "postgresql+pg8000://ai_coach:ai_coach_dev@localhost:5432/ai_coach_test"
)
# Приложение и Alembic читают DATABASE_URL через Settings; направляем их на тестовую БД.
os.environ["DATABASE_URL"] = TEST_DATABASE_URL
os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("SECRET_KEY", "test-secret-key")
os.environ.setdefault("SEED_ADMIN_PASSWORD", "AdminTest123!")
os.environ.setdefault("SEED_USER_PASSWORD", "UserTest123!")

from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402


def _run_alembic_upgrade(database_url: str) -> None:
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    command.upgrade(cfg, "head")


@pytest.fixture(scope="session")
def test_database_url() -> str:
    return TEST_DATABASE_URL


@pytest.fixture(scope="session")
def prepared_db():
    """Чистая схема через Alembic + seed + импорт датасета (один раз на сессию)."""
    from app.core.config import get_settings
    from scripts.import_csv import DEFAULT_CSV_PATH, import_dataset
    from scripts.seed_db import seed_all

    get_settings.cache_clear()
    engine = create_engine(TEST_DATABASE_URL, pool_pre_ping=True)
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))

    _run_alembic_upgrade(TEST_DATABASE_URL)

    session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with session_factory() as session:
        seed_all(
            session,
            admin_email="admin@example.com",
            admin_password="AdminTest123!",
            user_email="user@example.com",
            user_password="UserTest123!",
            include_users=True,
        )
        import_dataset(session, DEFAULT_CSV_PATH)

    yield engine
    engine.dispose()


@pytest.fixture(scope="session")
def session_factory(prepared_db):
    return sessionmaker(bind=prepared_db, autoflush=False, expire_on_commit=False)


@pytest.fixture(scope="session")
def client(prepared_db):
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(autouse=True)
def reset_rate_limiter():
    """Сбрасывает in-process лимитер между тестами, чтобы тесты не влияли друг на друга."""
    from app.core.rate_limit import user_rate_limiter

    user_rate_limiter.reset()
    yield
    user_rate_limiter.reset()
