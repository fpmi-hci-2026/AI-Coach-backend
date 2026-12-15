#!/usr/bin/env python3
"""Seed справочников и тестовых пользователей (идемпотентно).

Запуск из корня репозитория AI-Coach-backend:
    python scripts/seed_db.py

Пароли администратора и тестового пользователя берутся из переменных
окружения SEED_ADMIN_PASSWORD / SEED_USER_PASSWORD (или аргументов CLI).
Если пароли не заданы, загружаются только справочники (без пользователей).
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import create_engine, func, select  # noqa: E402
from sqlalchemy.orm import Session, sessionmaker  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.models import (  # noqa: E402
    DifficultyLevelWord,
    Equipment,
    Injury,
    SystemSettings,
    User,
)

# Справочник инвентаря в нормализованном виде (совпадает с данными после import_csv).
EQUIPMENT_SEED: list[tuple[str, str]] = [
    ("Body Only", "Body Only"),
    ("Dumbbell", "Dumbbell"),
    ("Barbell", "Barbell"),
    ("EZ Curl Bar", "EZ Curl Bar"),
    ("Cable", "Cable"),
    ("Machine", "Machine"),
    ("Kettlebells", "Kettlebells"),
    ("Bands", "Bands"),
    ("Medicine Ball", "Medicine Ball"),
    ("Exercise Ball", "Exercise Ball"),
    ("Foam Roll", "Foam Roll"),
    ("None", "None"),
]

# Флаги должны совпадать с ключами features упражнений.
INJURY_SEED: list[tuple[str, str]] = [
    ("Knee (Колени)", "Knee_Load"),
    ("Spine (Позвоночник)", "Spine_Load"),
    ("Shoulder (Плечи)", "Overhead_Mvmt"),
]

DIFFICULTY_WORDS_SEED: list[tuple[str, float]] = [
    ("one arm", 1.0),
    ("one leg", 1.0),
    ("weighted", 0.5),
    ("decline", 1.0),
    ("incline", 0.3),
    ("side to side", 0.6),
    ("alternating", 0.4),
    ("plyo", 1.0),
    ("explosive", 1.0),
    ("clapping", 1.5),
    ("behind the neck", 0.8),
    ("wide grip", 0.2),
]

DEFAULT_SETTINGS = {
    "name": "Стандартные веса",
    "weight_body": 0.6,
    "weight_equip": 0.3,
    "weight_level": 0.4,
    "is_active": True,
}

# Профиль тестового пользователя для демонстрации (домашний инвентарь + ограничение).
TEST_USER_EQUIPMENT = ["Body Only", "Dumbbell", "Bands"]
TEST_USER_INJURIES = ["Spine (Позвоночник)"]
TEST_USER_LEVEL = "Beginner"


def seed_reference_data(session: Session) -> dict[str, int]:
    """Загружает справочники и профиль весов по умолчанию (idempotent)."""
    result = {"equipment": 0, "injuries": 0, "difficulty_words": 0, "settings": 0}

    existing_equipment = set(session.scalars(select(Equipment.name)))
    for name, word in EQUIPMENT_SEED:
        if name not in existing_equipment:
            session.add(Equipment(name=name, word=word))
            result["equipment"] += 1

    existing_injuries = set(session.scalars(select(Injury.name)))
    for name, word in INJURY_SEED:
        if name not in existing_injuries:
            session.add(Injury(name=name, word=word))
            result["injuries"] += 1

    existing_words = set(session.scalars(select(DifficultyLevelWord.word)))
    for word, mod in DIFFICULTY_WORDS_SEED:
        if word not in existing_words:
            session.add(DifficultyLevelWord(word=word, difficulty_mod=mod))
            result["difficulty_words"] += 1

    settings_count = session.scalar(select(func.count()).select_from(SystemSettings)) or 0
    if settings_count == 0:
        session.add(SystemSettings(**DEFAULT_SETTINGS))
        result["settings"] += 1

    session.flush()
    return result


def _validate_password(password: str, env_name: str) -> None:
    if len(password) < 8:
        raise ValueError(f"{env_name}: пароль должен быть не короче 8 символов")
    if len(password.encode("utf-8")) > 72:
        raise ValueError(f"{env_name}: пароль не должен превышать 72 байта в UTF-8")


def seed_users(
    session: Session,
    *,
    admin_email: str,
    admin_password: str,
    admin_name: str = "Методист",
    user_email: str,
    user_password: str,
    user_name: str = "Анна",
) -> dict[str, str]:
    """Создаёт администратора и тестового пользователя (если их ещё нет)."""
    _validate_password(admin_password, "SEED_ADMIN_PASSWORD")
    _validate_password(user_password, "SEED_USER_PASSWORD")

    status: dict[str, str] = {}
    admin_email = admin_email.strip().lower()
    user_email = user_email.strip().lower()

    admin = session.scalar(select(User).where(User.email == admin_email))
    if admin is None:
        admin = User(
            name=admin_name,
            email=admin_email,
            role="admin",
            password_hash=hash_password(admin_password),
            level="Intermediate",
        )
        session.add(admin)
        status["admin"] = "created"
    else:
        status["admin"] = "exists"

    user = session.scalar(select(User).where(User.email == user_email))
    if user is None:
        user = User(
            name=user_name,
            email=user_email,
            role="user",
            password_hash=hash_password(user_password),
            level=TEST_USER_LEVEL,
        )
        session.add(user)
        session.flush()
        status["user"] = "created"
    else:
        status["user"] = "exists"

    # Профиль тестового пользователя заполняем только если связи ещё не заданы.
    equipment = list(
        session.scalars(select(Equipment).where(Equipment.name.in_(TEST_USER_EQUIPMENT)))
    )
    if equipment and not user.equipment_items:
        user.equipment_items = equipment

    injuries = list(session.scalars(select(Injury).where(Injury.name.in_(TEST_USER_INJURIES))))
    if injuries and not user.injuries:
        user.injuries = injuries

    session.flush()
    return status


def seed_all(
    session: Session,
    *,
    admin_email: str | None = None,
    admin_password: str | None = None,
    admin_name: str | None = None,
    user_email: str | None = None,
    user_password: str | None = None,
    user_name: str | None = None,
    include_users: bool = True,
) -> dict:
    """Полный seed: справочники + (опционально) пользователи. Коммитит транзакцию."""
    settings = get_settings()
    reference = seed_reference_data(session)
    users: dict[str, str] = {}

    admin_pw = admin_password or settings.seed_admin_password
    user_pw = user_password or settings.seed_user_password
    if include_users and admin_pw and user_pw:
        users = seed_users(
            session,
            admin_email=admin_email or settings.seed_admin_email,
            admin_password=admin_pw,
            admin_name=admin_name or settings.seed_admin_name,
            user_email=user_email or settings.seed_user_email,
            user_password=user_pw,
            user_name=user_name or settings.seed_user_name,
        )
    session.commit()
    return {"reference": reference, "users": users}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Seed справочников и пользователей AI Coach")
    parser.add_argument("--database-url", default=None, help="Переопределить DATABASE_URL")
    parser.add_argument("--skip-users", action="store_true", help="Не создавать пользователей")
    parser.add_argument("--admin-email", default=None)
    parser.add_argument("--admin-password", default=None)
    parser.add_argument("--user-email", default=None)
    parser.add_argument("--user-password", default=None)
    args = parser.parse_args(argv)

    settings = get_settings()
    database_url = args.database_url or settings.database_url
    admin_pw = args.admin_password or settings.seed_admin_password
    user_pw = args.user_password or settings.seed_user_password
    include_users = not args.skip_users and bool(admin_pw and user_pw)

    engine = create_engine(database_url)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    try:
        with factory() as session:
            result = seed_all(
                session,
                admin_email=args.admin_email,
                admin_password=admin_pw,
                user_email=args.user_email,
                user_password=user_pw,
                include_users=include_users,
            )
    except Exception as exc:
        print(f"Ошибка seed: {exc}", file=sys.stderr)
        return 1

    ref = result["reference"]
    print(
        "Справочники: "
        f"equipment +{ref['equipment']}, injuries +{ref['injuries']}, "
        f"difficulty_words +{ref['difficulty_words']}, settings +{ref['settings']}"
    )
    if result["users"]:
        print(
            "Пользователи: "
            f"admin={result['users'].get('admin')}, user={result['users'].get('user')}"
        )
    elif not args.skip_users:
        print(
            "Пользователи не созданы: задайте SEED_ADMIN_PASSWORD и SEED_USER_PASSWORD "
            "(или --admin-password/--user-password).",
            file=sys.stderr,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
