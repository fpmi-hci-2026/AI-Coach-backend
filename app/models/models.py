"""ORM-модели 14 таблиц PostgreSQL (соответствуют db/001_init.sql и Alembic).

Таблицы:
1. users                    8. workout_history
2. equipment                9. workout_items
3. injuries                10. feedback
4. user_equipment          11. difficulty_level_words
5. user_injuries           12. system_settings
6. exercises               13. password_reset_tokens
7. saved_plans             14. agent_audit_log
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Double,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

ALLOWED_USER_LEVELS = ("Beginner", "Intermediate", "Expert")
ALLOWED_ROLES = ("user", "admin")
ALLOWED_AUDIT_STATUSES = ("success", "error", "denied")
ALLOWED_DIFFICULTY = ("easy", "normal", "hard")


# ---------------------------------------------------------------------------
# 1. Пользователи и справочники
# ---------------------------------------------------------------------------


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("email", name="uq_users_email"),
        CheckConstraint("role IN ('user', 'admin')", name="ck_users_role"),
        CheckConstraint(
            "level IS NULL OR level IN ('Beginner', 'Intermediate', 'Expert')",
            name="ck_users_level",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(
        String(50), nullable=False, server_default=text("'user'"), default="user"
    )
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    level: Mapped[str | None] = mapped_column(String(50), nullable=True)

    equipment_items: Mapped[list["Equipment"]] = relationship(
        secondary="user_equipment",
        back_populates="users",
        lazy="selectin",
    )
    injuries: Mapped[list["Injury"]] = relationship(
        secondary="user_injuries",
        back_populates="users",
        lazy="selectin",
    )
    saved_plans: Mapped[list["SavedPlan"]] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True
    )
    workouts: Mapped[list["WorkoutHistory"]] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True
    )
    feedback: Mapped[list["Feedback"]] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True
    )
    password_reset_tokens: Mapped[list["PasswordResetToken"]] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True
    )


class Equipment(Base):
    __tablename__ = "equipment"
    __table_args__ = (UniqueConstraint("name", name="uq_equipment_name"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    word: Mapped[str] = mapped_column(String(100), nullable=False)

    users: Mapped[list[User]] = relationship(
        secondary="user_equipment", back_populates="equipment_items"
    )


class Injury(Base):
    __tablename__ = "injuries"
    __table_args__ = (UniqueConstraint("name", name="uq_injuries_name"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    word: Mapped[str] = mapped_column(String(100), nullable=False)

    users: Mapped[list[User]] = relationship(secondary="user_injuries", back_populates="injuries")


# ---------------------------------------------------------------------------
# 2. Связи многие-ко-многим
# ---------------------------------------------------------------------------


class UserEquipment(Base):
    __tablename__ = "user_equipment"

    user_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE", name="fk_user_equipment_user"),
        primary_key=True,
    )
    equipment_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("equipment.id", ondelete="CASCADE", name="fk_user_equipment_equipment"),
        primary_key=True,
    )


class UserInjury(Base):
    __tablename__ = "user_injuries"

    user_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE", name="fk_user_injuries_user"),
        primary_key=True,
    )
    injury_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("injuries.id", ondelete="CASCADE", name="fk_user_injuries_injury"),
        primary_key=True,
    )


# ---------------------------------------------------------------------------
# 3. Каталог упражнений
# ---------------------------------------------------------------------------


class Exercise(Base):
    __tablename__ = "exercises"
    __table_args__ = (
        CheckConstraint("is_compound IN (0, 1)", name="ck_exercises_compound"),
        CheckConstraint(
            "level IN ('Beginner', 'Intermediate', 'Expert')", name="ck_exercises_level"
        ),
        Index("ix_exercises_title", "title"),
        Index("ix_exercises_body_part", "body_part"),
        Index("ix_exercises_equipment", "equipment"),
        Index("ix_exercises_level", "level"),
        Index("ix_exercises_features", "features", postgresql_using="gin"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    desc: Mapped[str | None] = mapped_column("desc", Text, nullable=True)
    body_part: Mapped[str] = mapped_column(String(100), nullable=False)
    equipment: Mapped[str] = mapped_column(String(100), nullable=False)
    level: Mapped[str] = mapped_column(String(50), nullable=False)
    type: Mapped[str] = mapped_column(String(100), nullable=False)
    is_compound: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0"), default=0
    )
    features: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb"), default=dict
    )


# ---------------------------------------------------------------------------
# 4. Планы, история и обратная связь
# ---------------------------------------------------------------------------


class SavedPlan(Base):
    __tablename__ = "saved_plans"
    __table_args__ = (Index("ix_saved_plans_user_id", "user_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE", name="fk_saved_plans_user"),
        nullable=False,
    )
    plan_data: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb"), default=dict
    )

    user: Mapped[User] = relationship(back_populates="saved_plans")


class WorkoutHistory(Base):
    __tablename__ = "workout_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE", name="fk_workout_history_user"),
        nullable=False,
    )
    date: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), default=datetime.utcnow
    )
    plan_data: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb"), default=dict
    )

    user: Mapped[User] = relationship(back_populates="workouts")
    items: Mapped[list["WorkoutItem"]] = relationship(
        back_populates="workout",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="WorkoutItem.order",
    )


class WorkoutItem(Base):
    __tablename__ = "workout_items"
    __table_args__ = (
        CheckConstraint('"order" > 0', name="ck_workout_items_order"),
        Index("ix_workout_items_history", "workout_history_id", "order"),
        Index("ix_workout_items_exercise", "exercise_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    workout_history_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey(
            "workout_history.id",
            ondelete="CASCADE",
            name="fk_workout_items_history",
        ),
        nullable=False,
    )
    exercise_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("exercises.id", ondelete="CASCADE", name="fk_workout_items_exercise"),
        nullable=False,
    )
    order: Mapped[int] = mapped_column("order", Integer, nullable=False)
    slot_type: Mapped[str] = mapped_column(String(100), nullable=False)
    is_skipped: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false"), default=False
    )

    workout: Mapped[WorkoutHistory] = relationship(back_populates="items")
    exercise: Mapped[Exercise] = relationship(lazy="joined")
    feedback: Mapped["Feedback | None"] = relationship(
        back_populates="workout_item", cascade="all, delete-orphan", passive_deletes=True
    )


class Feedback(Base):
    __tablename__ = "feedback"
    __table_args__ = (
        UniqueConstraint("workout_item_id", name="uq_feedback_workout_item"),
        CheckConstraint("rating = -1 OR (rating BETWEEN 1 AND 10)", name="ck_feedback_rating"),
        Index("ix_feedback_user", "user_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE", name="fk_feedback_user"),
        nullable=False,
    )
    workout_item_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey(
            "workout_items.id",
            ondelete="CASCADE",
            name="fk_feedback_workout_item",
        ),
        nullable=False,
    )
    timestamp: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), default=datetime.utcnow
    )
    rating: Mapped[int] = mapped_column(Integer, nullable=False)
    perceived_difficulty: Mapped[str | None] = mapped_column(String(50), nullable=True)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)

    user: Mapped[User] = relationship(back_populates="feedback")
    workout_item: Mapped[WorkoutItem] = relationship(back_populates="feedback")


# ---------------------------------------------------------------------------
# 5. Настройки низкого кода
# ---------------------------------------------------------------------------


class DifficultyLevelWord(Base):
    __tablename__ = "difficulty_level_words"
    __table_args__ = (
        UniqueConstraint("word", name="uq_difficulty_level_words_word"),
        CheckConstraint("difficulty_mod >= 0", name="ck_difficulty_mod"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    word: Mapped[str] = mapped_column(String(100), nullable=False)
    difficulty_mod: Mapped[float] = mapped_column(Double, nullable=False)


class SystemSettings(Base):
    __tablename__ = "system_settings"
    __table_args__ = (
        CheckConstraint(
            "weight_body >= 0 AND weight_equip >= 0 AND weight_level >= 0",
            name="ck_system_settings_weights",
        ),
        Index(
            "uq_system_settings_one_active",
            "is_active",
            unique=True,
            postgresql_where=text("is_active"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    weight_body: Mapped[float] = mapped_column(
        Double, nullable=False, server_default=text("0.6"), default=0.6
    )
    weight_equip: Mapped[float] = mapped_column(
        Double, nullable=False, server_default=text("0.3"), default=0.3
    )
    weight_level: Mapped[float] = mapped_column(
        Double, nullable=False, server_default=text("0.4"), default=0.4
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false"), default=False
    )


# ---------------------------------------------------------------------------
# 6. Расширения ЛР4: восстановление доступа и аудит MCP
# ---------------------------------------------------------------------------


class PasswordResetToken(Base):
    __tablename__ = "password_reset_tokens"
    __table_args__ = (UniqueConstraint("token_hash", name="uq_password_reset_token_hash"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE", name="fk_password_reset_user"),
        nullable=False,
    )
    token_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), default=datetime.utcnow
    )

    user: Mapped[User] = relationship(back_populates="password_reset_tokens")


class AgentAuditLog(Base):
    __tablename__ = "agent_audit_log"
    __table_args__ = (
        CheckConstraint(
            "status IN ('success', 'error', 'denied')", name="ck_agent_audit_status"
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    actor: Mapped[str] = mapped_column(
        String(100), nullable=False, server_default=text("'mcp-agent'"), default="mcp-agent"
    )
    action: Mapped[str] = mapped_column(String(100), nullable=False)
    user_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL", name="fk_agent_audit_user"),
        nullable=True,
    )
    payload: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb"), default=dict
    )
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), default=datetime.utcnow
    )

    user: Mapped[User | None] = relationship()


# Индексы с DESC по времени (как в db/001_init.sql); объявлены после классов,
# потому что ссылаются на уже смаппленные колонки.
Index("ix_password_reset_user", PasswordResetToken.user_id, PasswordResetToken.expires_at.desc())
Index("ix_workout_history_user_date", WorkoutHistory.user_id, WorkoutHistory.date.desc())
Index("ix_agent_audit_created", AgentAuditLog.created_at.desc())
Index("ix_agent_audit_action", AgentAuditLog.action, AgentAuditLog.created_at.desc())
Index("ix_agent_audit_user", AgentAuditLog.user_id, AgentAuditLog.created_at.desc())
