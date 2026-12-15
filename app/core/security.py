"""Хеширование паролей и служебные функции безопасности."""

from __future__ import annotations

import hashlib
import secrets

import bcrypt

# bcrypt учитывает только первые 72 байта пароля.
BCRYPT_MAX_PASSWORD_BYTES = 72


def hash_password(password: str) -> str:
    """Возвращает bcrypt-хеш пароля в виде строки."""
    encoded = password.encode("utf-8")
    if len(encoded) > BCRYPT_MAX_PASSWORD_BYTES:
        raise ValueError("Пароль не должен превышать 72 байта в UTF-8")
    return bcrypt.hashpw(encoded, bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    """Проверяет пароль по bcrypt-хешу; при некорректном хеше возвращает False."""
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except (ValueError, TypeError):
        return False


def generate_reset_token() -> str:
    """Генерирует криптостойкий одноразовый токен сброса пароля."""
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    """Хеширует токен (SHA-256) — в БД хранится только хеш."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()
