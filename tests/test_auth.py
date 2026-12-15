"""API-тесты аутентификации, профиля и восстановления доступа."""

from __future__ import annotations

import logging
import re
import uuid
from datetime import datetime, timedelta

import pytest
from jose import jwt
from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.security import (
    create_access_token,
    hash_token,
    verify_password,
)
from app.models import PasswordResetToken, User, UserEquipment, UserInjury

PASSWORD = "Password123!"
INVALID_TOKEN_DETAIL = "Не удалось проверить учетные данные (Токен недействителен)"


def unique_email(prefix: str = "user") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}@example.com"


def register(client, *, email: str | None = None, password: str = PASSWORD, name: str = "Анна"):
    email = email or unique_email()
    response = client.post(
        "/api/users/register",
        json={"name": name, "email": email, "password": password},
    )
    return response, email


def login(client, email: str, password: str = PASSWORD):
    return client.post(
        "/api/users/login",
        data={"username": email, "password": password},
    )


def auth_header(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def token_for(client, email: str, password: str = PASSWORD) -> str:
    response = login(client, email, password)
    assert response.status_code == 200, response.text
    return response.json()["access_token"]


# ---------------------------------------------------------------------------
# Регистрация
# ---------------------------------------------------------------------------


def test_register_success_and_password_hashed(client, session_factory) -> None:
    response, email = register(client, email="Mixed.User+1@Example.com", name="  Анна  ")

    assert response.status_code == 201
    body = response.json()
    assert set(body) == {"id", "name", "email", "role", "level", "equipment", "injuries"}
    assert body["name"] == "Анна"
    assert body["email"] == "mixed.user+1@example.com"
    assert body["role"] == "user"
    assert body["level"] is None
    assert body["equipment"] == []
    assert body["injuries"] == []
    assert "password_hash" not in body

    with session_factory() as session:
        user = session.scalar(select(User).where(User.email == email.lower()))
        assert user is not None
        assert user.password_hash != PASSWORD
        assert user.password_hash.startswith("$2")
        assert verify_password(PASSWORD, user.password_hash)


def test_register_duplicate_email_returns_400(client) -> None:
    first, email = register(client)
    assert first.status_code == 201

    duplicate = client.post(
        "/api/users/register",
        json={"name": "Другая", "email": email.upper(), "password": PASSWORD},
    )

    assert duplicate.status_code == 400
    assert duplicate.json() == {"detail": "Пользователь с таким email уже существует"}


@pytest.mark.parametrize(
    "payload",
    [
        {"name": "Анна", "email": "anna@example.com", "password": "short"},
        {"name": "Анна", "email": "anna@example.com", "password": "x" * 129},
        {"name": "Анна", "email": "not-an-email", "password": PASSWORD},
        {"name": "   ", "email": "anna@example.com", "password": PASSWORD},
        {"name": "", "email": "anna@example.com", "password": PASSWORD},
        {"name": "Анна", "email": "anna@example.com"},
        {"email": "anna@example.com", "password": PASSWORD},
    ],
)
def test_register_validation_errors_return_422(client, payload) -> None:
    response = client.post("/api/users/register", json=payload)
    assert response.status_code == 422
    assert "detail" in response.json()


def test_register_supports_long_password_up_to_128_chars(client) -> None:
    password = "A" * 100
    response, email = register(client, password=password)
    assert response.status_code == 201

    assert login(client, email, password).status_code == 200
    # Пароль длиннее 72 байт не должен обрезаться bcrypt.
    altered_tail = "A" * 72 + "B" * 28
    assert login(client, email, altered_tail).status_code == 401


# ---------------------------------------------------------------------------
# Вход и JWT
# ---------------------------------------------------------------------------


def test_login_success_returns_jwt_with_7_day_expiry(client) -> None:
    _, email = register(client)

    response = login(client, email.upper())

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"access_token", "token_type"}
    assert body["token_type"] == "bearer"

    settings = get_settings()
    payload = jwt.decode(
        body["access_token"], settings.secret_key, algorithms=[settings.jwt_algorithm]
    )
    assert payload["sub"] == email
    assert payload["exp"] - payload["iat"] == settings.access_token_expire_minutes * 60
    assert settings.access_token_expire_minutes == 7 * 24 * 60


def test_login_invalid_credentials_returns_401(client) -> None:
    _, email = register(client)

    wrong_password = login(client, email, "WrongPassword1!")
    assert wrong_password.status_code == 401
    assert wrong_password.json() == {"detail": "Неверный email или пароль"}

    unknown_email = login(client, unique_email("missing"), PASSWORD)
    assert unknown_email.status_code == 401
    assert unknown_email.json() == {"detail": "Неверный email или пароль"}


def test_login_missing_form_field_returns_422(client) -> None:
    response = client.post("/api/users/login", data={"username": "user@example.com"})
    assert response.status_code == 422


# ---------------------------------------------------------------------------
# Профиль /api/users/me
# ---------------------------------------------------------------------------


def test_me_returns_seed_user_with_equipment_and_injuries(client) -> None:
    token = token_for(client, "user@example.com", "UserTest123!")

    response = client.get("/api/users/me", headers=auth_header(token))

    assert response.status_code == 200
    body = response.json()
    assert body["email"] == "user@example.com"
    assert body["role"] == "user"
    assert body["level"] == "Beginner"
    assert body["equipment"] == ["Body Only", "Dumbbell", "Bands"]
    assert body["injuries"] == ["Spine (Позвоночник)"]
    assert "password_hash" not in body


def test_me_requires_valid_bearer_token(client) -> None:
    no_header = client.get("/api/users/me")
    assert no_header.status_code == 401
    assert no_header.json() == {"detail": INVALID_TOKEN_DETAIL}

    malformed = client.get("/api/users/me", headers=auth_header("not-a-jwt"))
    assert malformed.status_code == 401
    assert malformed.json() == {"detail": INVALID_TOKEN_DETAIL}

    expired = create_access_token("user@example.com", expires_delta=timedelta(seconds=-5))
    expired_response = client.get("/api/users/me", headers=auth_header(expired))
    assert expired_response.status_code == 401
    assert expired_response.json() == {"detail": INVALID_TOKEN_DETAIL}

    deleted = create_access_token(unique_email("ghost"))
    deleted_response = client.get("/api/users/me", headers=auth_header(deleted))
    assert deleted_response.status_code == 401
    assert deleted_response.json() == {"detail": INVALID_TOKEN_DETAIL}

    wrong_secret = jwt.encode(
        {"sub": "user@example.com", "exp": datetime.utcnow() + timedelta(minutes=5)},
        "another-secret",
        algorithm="HS256",
    )
    wrong_secret_response = client.get("/api/users/me", headers=auth_header(wrong_secret))
    assert wrong_secret_response.status_code == 401
    assert wrong_secret_response.json() == {"detail": INVALID_TOKEN_DETAIL}


# ---------------------------------------------------------------------------
# Обновление профиля
# ---------------------------------------------------------------------------


def test_profile_update_partial_null_clear_and_persist(client, session_factory) -> None:
    _, email = register(client)
    token = token_for(client, email)
    headers = auth_header(token)

    full = client.put(
        "/api/users/me/profile",
        headers=headers,
        json={
            "level": "Beginner",
            "equipment": ["Body Only", "Dumbbell", "Dumbbell"],
            "injuries": ["Spine (Позвоночник)"],
        },
    )
    assert full.status_code == 200
    body = full.json()
    assert body["level"] == "Beginner"
    assert body["equipment"] == ["Body Only", "Dumbbell"]
    assert body["injuries"] == ["Spine (Позвоночник)"]

    with session_factory() as session:
        user = session.scalar(select(User).where(User.email == email))
        assert user is not None
        assert session.scalar(
            select(func.count()).select_from(UserEquipment).where(UserEquipment.user_id == user.id)
        ) == 2
        assert session.scalar(
            select(func.count()).select_from(UserInjury).where(UserInjury.user_id == user.id)
        ) == 1

    only_level = client.put("/api/users/me/profile", headers=headers, json={"level": "Expert"})
    assert only_level.status_code == 200
    assert only_level.json()["level"] == "Expert"
    assert only_level.json()["equipment"] == ["Body Only", "Dumbbell"]
    assert only_level.json()["injuries"] == ["Spine (Позвоночник)"]

    null_equipment = client.put(
        "/api/users/me/profile",
        headers=headers,
        json={"equipment": None, "injuries": []},
    )
    assert null_equipment.status_code == 200
    assert null_equipment.json()["level"] == "Expert"
    assert null_equipment.json()["equipment"] == ["Body Only", "Dumbbell"]
    assert null_equipment.json()["injuries"] == []

    null_level = client.put("/api/users/me/profile", headers=headers, json={"level": None})
    assert null_level.status_code == 200
    assert null_level.json()["level"] == "Expert"

    empty_payload = client.put("/api/users/me/profile", headers=headers, json={})
    assert empty_payload.status_code == 200
    assert empty_payload.json()["equipment"] == ["Body Only", "Dumbbell"]

    clear_equipment = client.put("/api/users/me/profile", headers=headers, json={"equipment": []})
    assert clear_equipment.status_code == 200
    assert clear_equipment.json()["equipment"] == []

    me = client.get("/api/users/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["level"] == "Expert"
    assert me.json()["equipment"] == []
    assert me.json()["injuries"] == []


def test_profile_update_unknown_names_and_validation(client) -> None:
    _, email = register(client)
    token = token_for(client, email)
    headers = auth_header(token)

    unknown_equipment = client.put(
        "/api/users/me/profile", headers=headers, json={"equipment": ["Dumbbell", "TRX", "Ghost"]}
    )
    assert unknown_equipment.status_code == 400
    assert unknown_equipment.json() == {
        "detail": "Неизвестные значения инвентаря: TRX, Ghost"
    }

    unknown_injury = client.put(
        "/api/users/me/profile", headers=headers, json={"injuries": ["Кифоз"]}
    )
    assert unknown_injury.status_code == 400
    assert unknown_injury.json() == {"detail": "Неизвестные значения ограничений: Кифоз"}

    invalid_level = client.put("/api/users/me/profile", headers=headers, json={"level": "Pro"})
    assert invalid_level.status_code == 422

    wrong_type = client.put(
        "/api/users/me/profile", headers=headers, json={"equipment": "Dumbbell"}
    )
    assert wrong_type.status_code == 422

    unauthorized = client.put("/api/users/me/profile", json={"level": "Expert"})
    assert unauthorized.status_code == 401
    assert unauthorized.json() == {"detail": INVALID_TOKEN_DETAIL}

    # Неудачные запросы не изменили профиль.
    me = client.get("/api/users/me", headers=headers).json()
    assert me["level"] is None
    assert me["equipment"] == []
    assert me["injuries"] == []


# ---------------------------------------------------------------------------
# Восстановление пароля
# ---------------------------------------------------------------------------


def _extract_reset_token(caplog_text: str) -> str:
    match = re.search(r"Токен сброса пароля для .*?\(TTL \d+ мин\): (\S+)", caplog_text)
    assert match is not None, caplog_text
    return match.group(1)


def test_password_reset_confirm_full_flow(client, session_factory, caplog) -> None:
    old_password = "OldPassword123!"
    new_password = "NewPassword456!"
    _, email = register(client, password=old_password)

    with caplog.at_level(logging.INFO, logger="app.services.users"):
        response = client.post("/api/users/password-reset", json={"email": email.upper()})

    assert response.status_code == 202
    assert response.json() == {"detail": "Если аккаунт существует, письмо отправлено"}
    assert "token" not in response.text.lower()

    token = _extract_reset_token(caplog.text)
    assert token not in response.text

    with session_factory() as session:
        user = session.scalar(select(User).where(User.email == email))
        assert user is not None
        row = session.scalar(
            select(PasswordResetToken).where(PasswordResetToken.user_id == user.id)
        )
        assert row is not None
        assert row.token_hash == hash_token(token)
        assert row.token_hash != token
        assert row.used_at is None
        ttl = (row.expires_at - datetime.utcnow()).total_seconds()
        assert 29 * 60 <= ttl <= 30 * 60

    confirm = client.post(
        "/api/users/password-reset/confirm",
        json={"token": token, "new_password": new_password},
    )
    assert confirm.status_code == 200
    assert confirm.json() == {"detail": "Пароль обновлён"}

    assert login(client, email, old_password).status_code == 401
    assert login(client, email, new_password).status_code == 200

    reuse = client.post(
        "/api/users/password-reset/confirm",
        json={"token": token, "new_password": "AnotherPassword789!"},
    )
    assert reuse.status_code == 400
    assert reuse.json() == {"detail": "Недействительный или просроченный токен"}
    assert login(client, email, new_password).status_code == 200


def test_password_reset_unknown_email_does_not_reveal_account(
    client, session_factory, caplog
) -> None:
    with session_factory() as session:
        before = session.scalar(select(func.count()).select_from(PasswordResetToken))

    with caplog.at_level(logging.INFO, logger="app.services.users"):
        response = client.post("/api/users/password-reset", json={"email": unique_email("nobody")})

    assert response.status_code == 202
    assert response.json() == {"detail": "Если аккаунт существует, письмо отправлено"}
    assert "Токен сброса" not in caplog.text
    with session_factory() as session:
        after = session.scalar(select(func.count()).select_from(PasswordResetToken))
    assert after == before

    assert client.post("/api/users/password-reset", json={"email": "bad-email"}).status_code == 422
    assert client.post("/api/users/password-reset", json={}).status_code == 422


def test_password_reset_confirm_rejects_invalid_expired_and_old_tokens(
    client, session_factory, caplog
) -> None:
    _, email = register(client)
    with session_factory() as session:
        user = session.scalar(select(User).where(User.email == email))
        assert user is not None
        expired_token = "expired-token-1234567890abcdef"
        session.add(
            PasswordResetToken(
                user_id=user.id,
                token_hash=hash_token(expired_token),
                expires_at=datetime.utcnow() - timedelta(seconds=1),
            )
        )
        session.commit()

    expired = client.post(
        "/api/users/password-reset/confirm",
        json={"token": expired_token, "new_password": "NewPassword456!"},
    )
    assert expired.status_code == 400
    assert expired.json() == {"detail": "Недействительный или просроченный токен"}

    unknown = client.post(
        "/api/users/password-reset/confirm",
        json={"token": "unknown-token-1234567890abcdef", "new_password": "NewPassword456!"},
    )
    assert unknown.status_code == 400
    assert unknown.json() == {"detail": "Недействительный или просроченный токен"}

    short_token = client.post(
        "/api/users/password-reset/confirm",
        json={"token": "short", "new_password": "NewPassword456!"},
    )
    assert short_token.status_code == 422

    short_password = client.post(
        "/api/users/password-reset/confirm",
        json={"token": "unknown-token-1234567890abcdef", "new_password": "short"},
    )
    assert short_password.status_code == 422

    # Два запроса подряд: после успешного сброса второй активный токен гасится.
    with caplog.at_level(logging.INFO, logger="app.services.users"):
        assert client.post("/api/users/password-reset", json={"email": email}).status_code == 202
        first_token = _extract_reset_token(caplog.text)
        caplog.clear()
        assert client.post("/api/users/password-reset", json={"email": email}).status_code == 202
        second_token = _extract_reset_token(caplog.text)

    assert first_token != second_token
    success = client.post(
        "/api/users/password-reset/confirm",
        json={"token": first_token, "new_password": "NewPassword456!"},
    )
    assert success.status_code == 200
    second = client.post(
        "/api/users/password-reset/confirm",
        json={"token": second_token, "new_password": "OtherPassword789!"},
    )
    assert second.status_code == 400


# ---------------------------------------------------------------------------
# Ограничение частоты запросов
# ---------------------------------------------------------------------------


def test_rate_limit_returns_429_for_users_endpoints(client, monkeypatch) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "rate_limit_max_requests", 2)

    payload = {"email": unique_email("ratelimit")}
    assert client.post("/api/users/password-reset", json=payload).status_code == 202
    assert client.post("/api/users/password-reset", json=payload).status_code == 202

    limited = client.post("/api/users/password-reset", json=payload)
    assert limited.status_code == 429
    assert limited.json() == {"detail": "Слишком много запросов. Повторите позже."}
    assert int(limited.headers["Retry-After"]) >= 1

    # Отдельный путь имеет собственный счётчик.
    other_path = client.post(
        "/api/users/password-reset/confirm",
        json={"token": "unknown-token-1234567890abcdef", "new_password": "NewPassword456!"},
    )
    assert other_path.status_code == 400


def test_rate_limit_can_be_disabled(client, monkeypatch) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "rate_limit_enabled", False)
    monkeypatch.setattr(settings, "rate_limit_max_requests", 1)

    payload = {"email": unique_email("disabled")}
    for _ in range(3):
        assert client.post("/api/users/password-reset", json=payload).status_code == 202
