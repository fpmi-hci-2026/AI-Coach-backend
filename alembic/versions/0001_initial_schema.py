"""Начальная схема БД: 14 таблиц, ограничения и индексы (baseline ЛР4).

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-15
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001_initial_schema"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Пользователи и справочники
    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("role", sa.String(length=50), nullable=False, server_default=sa.text("'user'")),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column("level", sa.String(length=50), nullable=True),
        sa.UniqueConstraint("email", name="uq_users_email"),
        sa.CheckConstraint("role IN ('user', 'admin')", name="ck_users_role"),
        sa.CheckConstraint(
            "level IS NULL OR level IN ('Beginner', 'Intermediate', 'Expert')",
            name="ck_users_level",
        ),
    )

    op.create_table(
        "equipment",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("word", sa.String(length=100), nullable=False),
        sa.UniqueConstraint("name", name="uq_equipment_name"),
    )

    op.create_table(
        "injuries",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("word", sa.String(length=100), nullable=False),
        sa.UniqueConstraint("name", name="uq_injuries_name"),
    )

    # 2. Связи многие-ко-многим
    op.create_table(
        "user_equipment",
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("equipment_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name="fk_user_equipment_user", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["equipment_id"],
            ["equipment.id"],
            name="fk_user_equipment_equipment",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("user_id", "equipment_id"),
    )

    op.create_table(
        "user_injuries",
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("injury_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name="fk_user_injuries_user", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["injury_id"], ["injuries.id"], name="fk_user_injuries_injury", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("user_id", "injury_id"),
    )

    # 3. Каталог упражнений
    op.create_table(
        "exercises",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("desc", sa.Text(), nullable=True),
        sa.Column("body_part", sa.String(length=100), nullable=False),
        sa.Column("equipment", sa.String(length=100), nullable=False),
        sa.Column("level", sa.String(length=50), nullable=False),
        sa.Column("type", sa.String(length=100), nullable=False),
        sa.Column("is_compound", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column(
            "features",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.CheckConstraint("is_compound IN (0, 1)", name="ck_exercises_compound"),
        sa.CheckConstraint(
            "level IN ('Beginner', 'Intermediate', 'Expert')", name="ck_exercises_level"
        ),
    )
    op.create_index("ix_exercises_title", "exercises", ["title"])
    op.create_index("ix_exercises_body_part", "exercises", ["body_part"])
    op.create_index("ix_exercises_equipment", "exercises", ["equipment"])
    op.create_index("ix_exercises_level", "exercises", ["level"])
    op.create_index("ix_exercises_features", "exercises", ["features"], postgresql_using="gin")

    # 4. Планы, история и обратная связь
    op.create_table(
        "saved_plans",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column(
            "plan_data",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name="fk_saved_plans_user", ondelete="CASCADE"
        ),
    )
    op.create_index("ix_saved_plans_user_id", "saved_plans", ["user_id"])

    op.create_table(
        "workout_history",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column(
            "date",
            sa.DateTime(),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column(
            "plan_data",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name="fk_workout_history_user", ondelete="CASCADE"
        ),
    )
    op.execute("CREATE INDEX ix_workout_history_user_date ON workout_history (user_id, date DESC)")

    op.create_table(
        "workout_items",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("workout_history_id", sa.Integer(), nullable=False),
        sa.Column("exercise_id", sa.Integer(), nullable=False),
        sa.Column("order", sa.Integer(), nullable=False),
        sa.Column("slot_type", sa.String(length=100), nullable=False),
        sa.Column("is_skipped", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.ForeignKeyConstraint(
            ["workout_history_id"],
            ["workout_history.id"],
            name="fk_workout_items_history",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["exercise_id"],
            ["exercises.id"],
            name="fk_workout_items_exercise",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint('"order" > 0', name="ck_workout_items_order"),
    )
    op.create_index("ix_workout_items_history", "workout_items", ["workout_history_id", "order"])
    op.create_index("ix_workout_items_exercise", "workout_items", ["exercise_id"])

    op.create_table(
        "feedback",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("workout_item_id", sa.Integer(), nullable=False),
        sa.Column(
            "timestamp",
            sa.DateTime(),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column("rating", sa.Integer(), nullable=False),
        sa.Column("perceived_difficulty", sa.String(length=50), nullable=True),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name="fk_feedback_user", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["workout_item_id"],
            ["workout_items.id"],
            name="fk_feedback_workout_item",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint("workout_item_id", name="uq_feedback_workout_item"),
        sa.CheckConstraint("rating = -1 OR (rating BETWEEN 1 AND 10)", name="ck_feedback_rating"),
    )
    op.create_index("ix_feedback_user", "feedback", ["user_id"])

    # 5. Настройки низкого кода
    op.create_table(
        "difficulty_level_words",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("word", sa.String(length=100), nullable=False),
        sa.Column("difficulty_mod", sa.Double(), nullable=False),
        sa.UniqueConstraint("word", name="uq_difficulty_level_words_word"),
        sa.CheckConstraint("difficulty_mod >= 0", name="ck_difficulty_mod"),
    )

    op.create_table(
        "system_settings",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column(
            "weight_body", sa.Double(), nullable=False, server_default=sa.text("0.6")
        ),
        sa.Column(
            "weight_equip", sa.Double(), nullable=False, server_default=sa.text("0.3")
        ),
        sa.Column(
            "weight_level", sa.Double(), nullable=False, server_default=sa.text("0.4")
        ),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.CheckConstraint(
            "weight_body >= 0 AND weight_equip >= 0 AND weight_level >= 0",
            name="ck_system_settings_weights",
        ),
    )
    op.create_index(
        "uq_system_settings_one_active",
        "system_settings",
        ["is_active"],
        unique=True,
        postgresql_where=sa.text("is_active"),
    )

    # 6. Расширения ЛР4: восстановление доступа и аудит MCP
    op.create_table(
        "password_reset_tokens",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("token_hash", sa.String(length=255), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("used_at", sa.DateTime(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_password_reset_user",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint("token_hash", name="uq_password_reset_token_hash"),
    )
    op.execute(
        "CREATE INDEX ix_password_reset_user ON password_reset_tokens (user_id, expires_at DESC)"
    )

    op.create_table(
        "agent_audit_log",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column(
            "actor",
            sa.String(length=100),
            nullable=False,
            server_default=sa.text("'mcp-agent'"),
        ),
        sa.Column("action", sa.String(length=100), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=True),
        sa.Column(
            "payload",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("status", sa.String(length=30), nullable=False),
        sa.Column("detail", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name="fk_agent_audit_user", ondelete="SET NULL"
        ),
        sa.CheckConstraint(
            "status IN ('success', 'error', 'denied')", name="ck_agent_audit_status"
        ),
    )
    op.execute("CREATE INDEX ix_agent_audit_created ON agent_audit_log (created_at DESC)")
    op.execute(
        "CREATE INDEX ix_agent_audit_action ON agent_audit_log (action, created_at DESC)"
    )
    op.execute(
        "CREATE INDEX ix_agent_audit_user ON agent_audit_log (user_id, created_at DESC)"
    )


def downgrade() -> None:
    op.drop_table("agent_audit_log")
    op.drop_table("password_reset_tokens")
    op.drop_table("system_settings")
    op.drop_table("difficulty_level_words")
    op.drop_table("feedback")
    op.drop_table("workout_items")
    op.drop_table("workout_history")
    op.drop_table("saved_plans")
    op.drop_table("exercises")
    op.drop_table("user_injuries")
    op.drop_table("user_equipment")
    op.drop_table("injuries")
    op.drop_table("equipment")
    op.drop_table("users")
