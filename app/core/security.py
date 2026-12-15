"""Хеширование паролей, JWT и служебные функции безопасности."""

from __future__ import annotations

import base64
import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

import bcrypt
from jose import JWTError, jwt

from app.core.config import get_settings

# bcrypt учитывает только первые 72 байта пароля.
BCRYPT_MAX_PASSWORD_BYTES = 72
# Префикс хешей паролей длиннее 72 байт: перед bcrypt используется SHA-256.
LONG_PASSWORD_PREFIX = "sha256$"


def hash_password(password: str) -> str:
    """Возвращает bcrypt-хеш пароля в виде строки."""
    encoded = password.encode("utf-8")
    if len(encoded) > BCRYPT_MAX_PASSWORD_BYTES:
        raise ValueError("Пароль не должен превышать 72 байта в UTF-8")
    return bcrypt.hashpw(encoded, bcrypt.gensalt()).decode("utf-8")


def _long_password_digest(password: str) -> bytes:
    """SHA-256-дайджест длинного пароля в base64 (44 байта, влезает в bcrypt)."""
    digest = hashlib.sha256(password.encode("utf-8")).digest()
    return base64.b64encode(digest)


def hash_user_password(password: str) -> str:
    """Хеширует пароль пользователя длиной до 128 символов (в т.ч. > 72 байт UTF-8).

    Для паролей до 72 байт используется обычный bcrypt (совместимо с seed).
    Для более длинных — bcrypt от SHA-256-дайджеста с префиксом ``sha256$``,
    чтобы не терять символы после 72-го байта.
    """
    if len(password.encode("utf-8")) <= BCRYPT_MAX_PASSWORD_BYTES:
        return hash_password(password)
    hashed = bcrypt.hashpw(_long_password_digest(password), bcrypt.gensalt()).decode("utf-8")
    return f"{LONG_PASSWORD_PREFIX}{hashed}"


def verify_password(password: str, password_hash: str) -> bool:
    """Проверяет пароль по bcrypt-хешу; при некорректном хеше возвращает False."""
    try:
        if password_hash.startswith(LONG_PASSWORD_PREFIX):
            bcrypt_hash = password_hash[len(LONG_PASSWORD_PREFIX) :]
            return bcrypt.checkpw(_long_password_digest(password), bcrypt_hash.encode("utf-8"))
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except (ValueError, TypeError):
        return False


def generate_reset_token() -> str:
    """Генерирует криптостойкий одноразовый токен сброса пароля."""
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    """Хеширует токен (SHA-256) — в БД хранится только хеш."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_access_token(subject: str, expires_delta: timedelta | None = None) -> str:
    """Создаёт JWT HS256 с ``sub`` (email) и сроком действия из настроек."""
    settings = get_settings()
    now = datetime.now(timezone.utc)
    if expires_delta is None:
        expires_delta = timedelta(minutes=settings.access_token_expire_minutes)
    payload: dict[str, Any] = {
        "sub": subject,
        "iat": now,
        "exp": now + expires_delta,
    }
    return jwt.encode(payload, settings.secret_key, algorithm=settings.jwt_algorithm)


def decode_access_token(token: str) -> str | None:
    """Проверяет подпись и срок JWT; возвращает ``sub`` (email) или None."""
    settings = get_settings()
    try:
        payload = jwt.decode(
            token,
            settings.secret_key,
            algorithms=[settings.jwt_algorithm],
        )
    except JWTError:
        return None
    subject = payload.get("sub")
    if not isinstance(subject, str) or not subject:
        return None
    return subject
