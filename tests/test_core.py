"""Тесты конфигурации, безопасности и ORM-метаданных."""

from __future__ import annotations

from app.core.config import Settings
from app.core.security import (
    generate_reset_token,
    hash_password,
    hash_token,
    verify_password,
)
from app.db.base import Base
from app.models import (
    AgentAuditLog,
    DifficultyLevelWord,
    Equipment,
    Exercise,
    Feedback,
    Injury,
    PasswordResetToken,
    SavedPlan,
    SystemSettings,
    User,
    UserEquipment,
    UserInjury,
    WorkoutHistory,
    WorkoutItem,
)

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


def test_orm_metadata_has_14_tables() -> None:
    assert set(Base.metadata.tables) == EXPECTED_TABLES
    models = [
        User,
        Equipment,
        Injury,
        UserEquipment,
        UserInjury,
        Exercise,
        SavedPlan,
        WorkoutHistory,
        WorkoutItem,
        Feedback,
        DifficultyLevelWord,
        SystemSettings,
        PasswordResetToken,
        AgentAuditLog,
    ]
    assert {model.__tablename__ for model in models} == EXPECTED_TABLES


def test_feedback_rating_constraint_in_metadata() -> None:
    from sqlalchemy import CheckConstraint

    constraints = {
        c.name: str(c.sqltext)
        for c in Feedback.__table__.constraints
        if isinstance(c, CheckConstraint)
    }
    assert "ck_feedback_rating" in constraints
    assert "-1" in constraints["ck_feedback_rating"]
    assert "10" in constraints["ck_feedback_rating"]


def test_settings_cors_origins_list() -> None:
    settings = Settings(cors_origins="http://a.test, http://b.test ,")
    assert settings.cors_origins_list == ["http://a.test", "http://b.test"]


def test_password_hashing_and_verification() -> None:
    hashed = hash_password("Password123!")
    assert hashed != "Password123!"
    assert hashed.startswith("$2")
    assert verify_password("Password123!", hashed)
    assert not verify_password("Password123", hashed)
    assert not verify_password("Password123!", "not-a-bcrypt-hash")


def test_password_longer_than_72_bytes_rejected() -> None:
    try:
        hash_password("a" * 73)
    except ValueError as exc:
        assert "72" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("Ожидалось ValueError")


def test_reset_token_generation_and_hashing() -> None:
    token = generate_reset_token()
    assert len(token) >= 32
    assert hash_token(token) == hash_token(token)
    assert hash_token(token) != token
    assert generate_reset_token() != token
