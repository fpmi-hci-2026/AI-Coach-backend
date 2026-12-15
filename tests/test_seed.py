"""Тесты seed справочников и пользователей."""

from __future__ import annotations

import pytest
from sqlalchemy import func, select

from app.core.security import verify_password
from app.models import (
    DifficultyLevelWord,
    Equipment,
    Injury,
    SystemSettings,
    User,
)
from scripts.seed_db import seed_all, seed_users


def test_seed_data_present(prepared_db, session_factory) -> None:
    with session_factory() as session:
        assert session.scalar(select(func.count()).select_from(Equipment)) == 12
        assert session.scalar(select(func.count()).select_from(Injury)) == 3
        assert session.scalar(select(func.count()).select_from(DifficultyLevelWord)) == 12
        active_settings = session.scalars(
            select(SystemSettings).where(SystemSettings.is_active.is_(True))
        ).all()
        assert len(active_settings) == 1
        assert active_settings[0].name == "Стандартные веса"

        admin = session.scalar(select(User).where(User.email == "admin@example.com"))
        user = session.scalar(select(User).where(User.email == "user@example.com"))
        assert admin is not None and admin.role == "admin"
        assert user is not None and user.role == "user"
        assert user.password_hash != "UserTest123!"
        assert verify_password("UserTest123!", user.password_hash)
        assert not verify_password("WrongPassword", user.password_hash)
        assert {item.name for item in user.equipment_items} == {"Body Only", "Dumbbell", "Bands"}
        assert [item.name for item in user.injuries] == ["Spine (Позвоночник)"]


def test_seed_is_idempotent(prepared_db, session_factory) -> None:
    with session_factory() as session:
        result = seed_all(
            session,
            admin_email="admin@example.com",
            admin_password="AdminTest123!",
            user_email="user@example.com",
            user_password="UserTest123!",
            include_users=True,
        )
    assert result["reference"] == {
        "equipment": 0,
        "injuries": 0,
        "difficulty_words": 0,
        "settings": 0,
    }
    assert result["users"] == {"admin": "exists", "user": "exists"}


def test_seed_rejects_short_password(prepared_db, session_factory) -> None:
    with session_factory() as session, pytest.raises(ValueError, match="не короче 8"):
        seed_users(
            session,
            admin_email="new-admin@example.com",
            admin_password="short",
            user_email="new-user@example.com",
            user_password="UserTest123!",
        )
