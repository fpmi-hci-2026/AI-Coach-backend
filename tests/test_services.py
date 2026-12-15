"""Unit-тесты сервисного слоя (каталог, пользователи)."""

from __future__ import annotations

import logging

import pytest
from sqlalchemy import func, select

from app.core.config import get_settings
from app.models import Equipment, Injury, PasswordResetToken, User
from app.schemas.users import ProfileUpdate, UserCreate
from app.services.catalog import (
    CatalogEmptyError,
    build_content_range,
    escape_like,
    get_form_data,
)
from app.services.users import (
    InvalidCredentialsError,
    InvalidResetTokenError,
    UnknownReferenceError,
    UserAlreadyExistsError,
    normalize_email,
    request_password_reset,
    to_user_out,
)


def test_escape_like() -> None:
    assert escape_like("100%_done\\") == "100\\%\\_done\\\\"
    assert escape_like("press") == "press"


def test_build_content_range() -> None:
    assert build_content_range("exercises", 0, 50, 2909) == "exercises 0-49/2909"
    assert build_content_range("exercises", 10, 5, 2909) == "exercises 10-14/2909"
    assert build_content_range("exercises", 0, 0, 0) == "exercises */0"
    assert build_content_range("exercises", 9999, 0, 2909) == "exercises */2909"


class _EmptyResult:
    def all(self):
        return []


class _EmptySession:
    def scalars(self, _stmt):
        return _EmptyResult()


def test_get_form_data_raises_when_exercises_empty() -> None:
    with pytest.raises(CatalogEmptyError):
        get_form_data(_EmptySession())  # type: ignore[arg-type]


def test_normalize_email() -> None:
    assert normalize_email("  Anna@Example.COM ") == "anna@example.com"


def test_error_messages() -> None:
    assert str(UserAlreadyExistsError()) == "Пользователь с таким email уже существует"
    assert str(InvalidCredentialsError()) == "Неверный email или пароль"
    assert str(InvalidResetTokenError()) == "Недействительный или просроченный токен"
    error = UnknownReferenceError("инвентаря", ["TRX", "Ghost"])
    assert str(error) == "Неизвестные значения инвентаря: TRX, Ghost"
    assert error.unknown == ["TRX", "Ghost"]


def test_to_user_out_sorts_and_hides_password_hash() -> None:
    user = User(
        id=7,
        name="Анна",
        email="anna@example.com",
        role="user",
        password_hash="secret-hash",
        level="Beginner",
    )
    user.equipment_items = [
        Equipment(id=2, name="Dumbbell", word="Dumbbell"),
        Equipment(id=1, name="Body Only", word="Body Only"),
    ]
    user.injuries = [Injury(id=2, name="Spine (Позвоночник)", word="Spine_Load")]

    out = to_user_out(user)

    assert out.equipment == ["Body Only", "Dumbbell"]
    assert out.injuries == ["Spine (Позвоночник)"]
    dumped = out.model_dump()
    assert "password_hash" not in dumped
    assert dumped["id"] == 7


def test_request_password_reset_production_does_not_log_token(
    session_factory, caplog, monkeypatch
) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "app_env", "production")

    with caplog.at_level(logging.INFO, logger="app.services.users"):
        with session_factory() as session:
            token = request_password_reset(session, "user@example.com")

    assert token is not None
    assert token not in caplog.text

    with session_factory() as session:
        count = session.scalar(
            select(func.count())
            .select_from(PasswordResetToken)
            .where(PasswordResetToken.token_hash == token)
        )
    # В БД хранится только хеш, поэтому поиск по сырому токену ничего не находит.
    assert count == 0


def test_profile_update_schema_fields_set() -> None:
    update = ProfileUpdate(level="Beginner")
    assert update.model_fields_set == {"level"}
    assert update.equipment is None
    assert update.injuries is None

    create = UserCreate(name="Анна", email="anna@example.com", password="Password123!")
    assert create.name == "Анна"
