"""Unit-тесты JWT, длинных паролей и in-process лимитера."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from jose import jwt

from app.core.config import Settings, get_settings
from app.core.rate_limit import InMemoryRateLimiter
from app.core.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    hash_user_password,
    verify_password,
)


def test_create_and_decode_access_token_roundtrip(monkeypatch) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "access_token_expire_minutes", 15)

    token = create_access_token("anna@example.com")
    assert decode_access_token(token) == "anna@example.com"

    payload = jwt.decode(
        token, settings.secret_key, algorithms=[settings.jwt_algorithm]
    )
    assert payload["sub"] == "anna@example.com"
    assert payload["exp"] - payload["iat"] == 15 * 60


def test_decode_access_token_rejects_bad_tokens(monkeypatch) -> None:
    settings = get_settings()
    assert decode_access_token("not-a-token") is None

    expired = create_access_token(
        "anna@example.com", expires_delta=timedelta(seconds=-10)
    )
    assert decode_access_token(expired) is None

    other_secret = jwt.encode(
        {"sub": "anna@example.com", "exp": datetime.now(timezone.utc) + timedelta(minutes=5)},
        "wrong-secret",
        algorithm="HS256",
    )
    assert decode_access_token(other_secret) is None

    no_subject = jwt.encode(
        {"exp": datetime.now(timezone.utc) + timedelta(minutes=5)},
        settings.secret_key,
        algorithm="HS256",
    )
    assert decode_access_token(no_subject) is None

    empty_subject = jwt.encode(
        {"sub": "", "exp": datetime.now(timezone.utc) + timedelta(minutes=5)},
        settings.secret_key,
        algorithm="HS256",
    )
    assert decode_access_token(empty_subject) is None


def test_hash_user_password_supports_long_passwords() -> None:
    long_password = "пароль" * 20  # 120 символов, 240 байт UTF-8
    assert 72 < len(long_password.encode("utf-8"))
    hashed = hash_user_password(long_password)
    assert hashed.startswith("sha256$")
    assert verify_password(long_password, hashed)
    assert not verify_password(long_password[:-1] + "!", hashed)
    assert not verify_password("short", hashed)

    short_hashed = hash_user_password("Password123!")
    assert not short_hashed.startswith("sha256$")
    assert verify_password("Password123!", short_hashed)
    assert not verify_password("Password123!", "sha256$broken")
    assert not verify_password("Password123!", "$2b$broken")


def test_hash_password_keeps_bcrypt_byte_limit() -> None:
    try:
        hash_password("я" * 40)  # 80 байт UTF-8
    except ValueError as exc:
        assert "72" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("ожидалось ValueError")


def test_in_memory_rate_limiter_window_and_reset() -> None:
    limiter = InMemoryRateLimiter()
    key = ("127.0.0.1", "/api/users/login")

    assert limiter.allow(key, limit=2, window_seconds=10, now=100.0) == (True, 0)
    assert limiter.allow(key, limit=2, window_seconds=10, now=101.0) == (True, 0)

    allowed, retry_after = limiter.allow(key, limit=2, window_seconds=10, now=102.0)
    assert allowed is False
    assert retry_after >= 1

    # Другой ключ не зависит от первого.
    assert limiter.allow(("127.0.0.1", "/api/users/me"), limit=2, window_seconds=10, now=102.0) == (
        True,
        0,
    )

    # Окно сдвинулось: первый запрос (100.0) вышел из окна.
    assert limiter.allow(key, limit=2, window_seconds=10, now=110.1) == (True, 0)

    limiter.reset()
    assert limiter.allow(key, limit=1, window_seconds=10, now=110.2) == (True, 0)


def test_settings_rate_limit_defaults() -> None:
    defaults = Settings(_env_file=None)
    assert defaults.rate_limit_enabled is True
    assert defaults.rate_limit_max_requests == 20
    assert defaults.rate_limit_window_seconds == 60
