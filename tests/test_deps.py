"""Тесты зависимостей авторизации get_current_user и require_admin."""

from __future__ import annotations

from datetime import timedelta

import pytest
from fastapi import Depends, FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.api.deps import (
    FORBIDDEN_DETAIL,
    INVALID_CREDENTIALS_DETAIL,
    get_current_user,
    require_admin,
)
from app.core.security import create_access_token
from app.db.session import get_db
from app.main import app as main_app
from app.models import User


def test_require_admin_allows_admin_and_forbids_user() -> None:
    admin = User(id=1, name="Админ", email="admin@example.com", role="admin", password_hash="x")
    user = User(id=2, name="Анна", email="anna@example.com", role="user", password_hash="x")

    assert require_admin(user=admin) is admin
    with pytest.raises(HTTPException) as exc_info:
        require_admin(user=user)
    assert exc_info.value.status_code == 403
    assert exc_info.value.detail == FORBIDDEN_DETAIL == "Доступ запрещён"


def test_get_current_user_direct_errors_and_success(session_factory) -> None:
    with session_factory() as session:
        with pytest.raises(HTTPException) as missing:
            get_current_user(token=None, db=session)
        assert missing.value.status_code == 401
        assert missing.value.detail == INVALID_CREDENTIALS_DETAIL

        with pytest.raises(HTTPException) as malformed:
            get_current_user(token="garbage", db=session)
        assert malformed.value.status_code == 401
        assert malformed.value.detail == INVALID_CREDENTIALS_DETAIL

        expired = create_access_token("user@example.com", expires_delta=timedelta(seconds=-1))
        with pytest.raises(HTTPException) as expired_exc:
            get_current_user(token=expired, db=session)
        assert expired_exc.value.status_code == 401
        assert expired_exc.value.detail == INVALID_CREDENTIALS_DETAIL

        ghost = create_access_token("ghost-user@example.com")
        with pytest.raises(HTTPException) as ghost_exc:
            get_current_user(token=ghost, db=session)
        assert ghost_exc.value.status_code == 401
        assert ghost_exc.value.detail == INVALID_CREDENTIALS_DETAIL

        valid = create_access_token("user@example.com")
        user = get_current_user(token=valid, db=session)
        assert user.email == "user@example.com"
        assert user.role == "user"
        assert user in session.scalars(select(User).where(User.email == "user@example.com"))


def test_require_admin_via_http_route(client, session_factory) -> None:
    """Проверяем проводку require_admin в FastAPI: user → 403, admin → 200."""

    def override_get_db():
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    test_app = FastAPI()

    @test_app.get("/api/admin/ping")
    def ping(admin: User = Depends(require_admin)):
        return {"admin": admin.email}

    test_app.dependency_overrides[get_db] = override_get_db

    user_token = client.post(
        "/api/users/login",
        data={"username": "user@example.com", "password": "UserTest123!"},
    ).json()["access_token"]
    admin_token = client.post(
        "/api/users/login",
        data={"username": "admin@example.com", "password": "AdminTest123!"},
    ).json()["access_token"]

    with TestClient(test_app) as admin_client:
        forbidden = admin_client.get(
            "/api/admin/ping", headers={"Authorization": f"Bearer {user_token}"}
        )
        assert forbidden.status_code == 403
        assert forbidden.json() == {"detail": "Доступ запрещён"}

        allowed = admin_client.get(
            "/api/admin/ping", headers={"Authorization": f"Bearer {admin_token}"}
        )
        assert allowed.status_code == 200
        assert allowed.json() == {"admin": "admin@example.com"}

    assert main_app is not None
