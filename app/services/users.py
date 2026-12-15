"""Бизнес-логика пользователей: регистрация, вход, профиль, сброс пароля."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import (
    generate_reset_token,
    hash_token,
    hash_user_password,
    verify_password,
)
from app.models import Equipment, Injury, PasswordResetToken, User
from app.schemas.users import ProfileUpdate, UserCreate, UserOut

logger = logging.getLogger(__name__)


class UserAlreadyExistsError(ValueError):
    """Email уже зарегистрирован."""

    def __init__(self) -> None:
        super().__init__("Пользователь с таким email уже существует")


class InvalidCredentialsError(ValueError):
    """Неверный email или пароль."""

    def __init__(self) -> None:
        super().__init__("Неверный email или пароль")


class InvalidResetTokenError(ValueError):
    """Токен сброса пароля не найден, просрочен или уже использован."""

    def __init__(self) -> None:
        super().__init__("Недействительный или просроченный токен")


class UnknownReferenceError(ValueError):
    """В профиле переданы названия, которых нет в справочнике."""

    def __init__(self, label: str, unknown: list[str]) -> None:
        self.unknown = unknown
        super().__init__(f"Неизвестные значения {label}: {', '.join(unknown)}")


def normalize_email(email: str) -> str:
    """Email хранится и сравнивается в нижнем регистре без пробелов."""
    return email.strip().lower()


def to_user_out(user: User) -> UserOut:
    """Преобразует ORM-пользователя в ответ API (без password_hash)."""
    return UserOut(
        id=user.id,
        name=user.name,
        email=user.email,
        role=user.role,  # type: ignore[arg-type]
        level=user.level,  # type: ignore[arg-type]
        equipment=[item.name for item in sorted(user.equipment_items, key=lambda item: item.id)],
        injuries=[item.name for item in sorted(user.injuries, key=lambda item: item.id)],
    )


def register_user(session: Session, data: UserCreate) -> User:
    """Создаёт пользователя с ролью ``user`` и bcrypt-хешем пароля."""
    email = normalize_email(str(data.email))
    existing = session.scalar(select(User).where(func.lower(User.email) == email))
    if existing is not None:
        raise UserAlreadyExistsError()

    user = User(
        name=data.name,
        email=email,
        role="user",
        password_hash=hash_user_password(data.password),
        level=None,
    )
    session.add(user)
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise UserAlreadyExistsError() from exc
    session.refresh(user)
    return user


def authenticate_user(session: Session, email: str, password: str) -> User:
    """Проверяет email и пароль; при ошибке бросает InvalidCredentialsError."""
    normalized = normalize_email(email)
    user = session.scalar(select(User).where(func.lower(User.email) == normalized))
    if user is None or not verify_password(password, user.password_hash):
        raise InvalidCredentialsError()
    return user


def _dedupe(values: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if value not in seen:
            seen.add(value)
            result.append(value)
    return result


def update_user_profile(session: Session, user: User, data: ProfileUpdate) -> User:
    """Частично обновляет профиль пользователя.

    Поле, отсутствующее в запросе или равное ``null``, не изменяется.
    Пустой список очищает соответствующий список (``[]``).
    Неизвестные названия инвентаря/ограничений дают UnknownReferenceError.
    """
    provided = data.model_fields_set

    if "level" in provided and data.level is not None:
        user.level = data.level

    if "equipment" in provided and data.equipment is not None:
        names = _dedupe(data.equipment)
        if names:
            items = list(session.scalars(select(Equipment).where(Equipment.name.in_(names))))
            by_name = {item.name: item for item in items}
            unknown = [name for name in names if name not in by_name]
            if unknown:
                raise UnknownReferenceError("инвентаря", unknown)
            user.equipment_items = [by_name[name] for name in names]
        else:
            user.equipment_items = []

    if "injuries" in provided and data.injuries is not None:
        names = _dedupe(data.injuries)
        if names:
            items = list(session.scalars(select(Injury).where(Injury.name.in_(names))))
            by_name = {item.name: item for item in items}
            unknown = [name for name in names if name not in by_name]
            if unknown:
                raise UnknownReferenceError("ограничений", unknown)
            user.injuries = [by_name[name] for name in names]
        else:
            user.injuries = []

    session.commit()
    session.refresh(user)
    return user


def request_password_reset(session: Session, email: str) -> str | None:
    """Создаёт одноразовый токен сброса (TTL из настроек) для существующего email.

    Возвращает сырой токен (только для серверного лога в local/dev) или None,
    если пользователь не найден. В БД сохраняется только SHA-256-хеш токена.
    """
    normalized = normalize_email(email)
    user = session.scalar(select(User).where(func.lower(User.email) == normalized))
    if user is None:
        return None

    settings = get_settings()
    token = generate_reset_token()
    now = datetime.utcnow()
    session.add(
        PasswordResetToken(
            user_id=user.id,
            token_hash=hash_token(token),
            expires_at=now + timedelta(minutes=settings.reset_token_ttl_minutes),
            created_at=now,
        )
    )
    session.commit()

    # Доставка писем не входит в объём ЛР7: в local/dev токен пишется в лог
    # сервера (не в HTTP-ответ). В production токен в лог не попадает.
    if settings.app_env.strip().lower() not in {"production", "prod"}:
        logger.info(
            "Токен сброса пароля для %s (TTL %s мин): %s",
            user.email,
            settings.reset_token_ttl_minutes,
            token,
        )
    return token


def confirm_password_reset(session: Session, token: str, new_password: str) -> None:
    """Меняет пароль по одноразовому токену; помечает токен использованным."""
    row = session.scalar(
        select(PasswordResetToken).where(PasswordResetToken.token_hash == hash_token(token))
    )
    now = datetime.utcnow()
    if row is None or row.used_at is not None or row.expires_at <= now:
        raise InvalidResetTokenError()

    user = session.get(User, row.user_id)
    if user is None:
        raise InvalidResetTokenError()

    user.password_hash = hash_user_password(new_password)
    row.used_at = now
    # Остальные активные токены пользователя тоже гасим, чтобы ими нельзя было воспользоваться.
    session.execute(
        update(PasswordResetToken)
        .where(
            PasswordResetToken.user_id == user.id,
            PasswordResetToken.id != row.id,
            PasswordResetToken.used_at.is_(None),
        )
        .values(used_at=now)
    )
    session.commit()
