"""API-тесты администрирования /api/admin/*: CRUD, роли, аудит, статистика."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select, update

from app.models import AgentAuditLog, SystemSettings, User
from app.services.admin import get_admin_stats
from app.services.audit import log_audit
from app.services.workouts import get_active_weights

PASSWORD = "Password123!"
ADMIN_EMAIL = "admin@example.com"
ADMIN_PASSWORD = "AdminTest123!"
FORBIDDEN = "Доступ запрещён"
NOT_FOUND = "Ресурс не найден"


def unique_suffix() -> str:
    return uuid.uuid4().hex[:10]


def admin_headers(client) -> dict[str, str]:
    response = client.post(
        "/api/users/login", data={"username": ADMIN_EMAIL, "password": ADMIN_PASSWORD}
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def user_headers(client) -> dict[str, str]:
    email = f"admin-test-{unique_suffix()}@example.com"
    register = client.post(
        "/api/users/register",
        json={"name": "Пользователь", "email": email, "password": PASSWORD},
    )
    assert register.status_code == 201, register.text
    login = client.post("/api/users/login", data={"username": email, "password": PASSWORD})
    assert login.status_code == 200, login.text
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


# ---------------------------------------------------------------------------
# Доступ
# ---------------------------------------------------------------------------


def test_admin_endpoints_require_auth_and_admin_role(client) -> None:
    headers = user_headers(client)
    get_paths = [
        "/api/admin/injuries",
        "/api/admin/injuries/1",
        "/api/admin/difficulty-words",
        "/api/admin/difficulty-words/1",
        "/api/admin/equipment",
        "/api/admin/equipment/1",
        "/api/admin/settings",
        "/api/admin/settings/1",
        "/api/admin/users",
        "/api/admin/users/1",
        "/api/admin/exercises",
        "/api/admin/exercises/1",
        "/api/admin/audit-log",
        "/api/admin/stats",
    ]
    for path in get_paths:
        assert client.get(path).status_code == 401, path
        forbidden = client.get(path, headers=headers)
        assert forbidden.status_code == 403, path
        assert forbidden.json()["detail"] == FORBIDDEN

    payload = {"name": f"Test-{unique_suffix()}", "word": "Spine_Load"}
    assert client.post("/api/admin/injuries", json=payload).status_code == 401
    assert client.post("/api/admin/injuries", headers=headers, json=payload).status_code == 403
    assert client.put("/api/admin/users/1", headers=headers, json={"role": "admin"}).status_code == 403
    assert client.delete("/api/admin/injuries/1", headers=headers).status_code == 403
    assert client.put("/api/admin/settings/1", headers=headers, json={}).status_code in {403, 422}


# ---------------------------------------------------------------------------
# Injuries CRUD
# ---------------------------------------------------------------------------


def test_admin_injuries_crud(client) -> None:
    headers = admin_headers(client)
    name = f"Тестовое ограничение {unique_suffix()}"

    listing = client.get("/api/admin/injuries", headers=headers)
    assert listing.status_code == 200
    assert listing.headers["Content-Range"].startswith("injuries 0-")
    assert len(listing.json()) >= 3
    page = client.get("/api/admin/injuries?skip=1&limit=1", headers=headers)
    assert page.status_code == 200
    assert page.headers["Content-Range"].startswith("injuries 1-1/")
    assert len(page.json()) == 1

    created = client.post(
        "/api/admin/injuries", headers=headers, json={"name": name, "word": "Spine_Load"}
    )
    assert created.status_code == 201, created.text
    body = created.json()
    injury_id = body["id"]
    assert body == {"id": injury_id, "name": name, "word": "Spine_Load"}

    duplicate = client.post(
        "/api/admin/injuries", headers=headers, json={"name": name, "word": "Spine_Load"}
    )
    assert duplicate.status_code == 409

    for bad in (
        {"name": "   ", "word": "Spine_Load"},
        {"name": "x", "word": ""},
        {"name": "x"},
        {"word": "Spine_Load"},
        {"name": "x" * 101, "word": "Spine_Load"},
    ):
        assert client.post("/api/admin/injuries", headers=headers, json=bad).status_code == 422

    fetched = client.get(f"/api/admin/injuries/{injury_id}", headers=headers)
    assert fetched.status_code == 200
    assert fetched.json()["name"] == name
    assert client.get("/api/admin/injuries/99999999", headers=headers).status_code == 404
    assert client.get("/api/admin/injuries/99999999", headers=headers).json()["detail"] == NOT_FOUND
    assert client.get("/api/admin/injuries/0", headers=headers).status_code == 422

    new_name = f"Обновлённое ограничение {unique_suffix()}"
    updated = client.put(
        f"/api/admin/injuries/{injury_id}",
        headers=headers,
        json={"name": new_name, "word": "Knee_Load"},
    )
    assert updated.status_code == 200
    assert updated.json() == {"id": injury_id, "name": new_name, "word": "Knee_Load"}

    # Дубликат с существующим seed-ограничением → 409
    conflict = client.put(
        f"/api/admin/injuries/{injury_id}",
        headers=headers,
        json={"name": "Knee (Колени)", "word": "Knee_Load"},
    )
    assert conflict.status_code == 409
    assert (
        client.put(
            "/api/admin/injuries/99999999",
            headers=headers,
            json={"name": "Нет", "word": "Spine_Load"},
        ).status_code
        == 404
    )
    assert (
        client.put(
            f"/api/admin/injuries/{injury_id}",
            headers=headers,
            json={"name": "", "word": "Spine_Load"},
        ).status_code
        == 422
    )

    deleted = client.delete(f"/api/admin/injuries/{injury_id}", headers=headers)
    assert deleted.status_code == 200
    assert deleted.json() == {"id": injury_id, "message": "Deleted successfully"}
    # Повторный DELETE несуществующего id → 404
    repeated = client.delete(f"/api/admin/injuries/{injury_id}", headers=headers)
    assert repeated.status_code == 404
    assert repeated.json()["detail"] == NOT_FOUND
    assert client.get(f"/api/admin/injuries/{injury_id}", headers=headers).status_code == 404

    audit = client.get(
        "/api/admin/audit-log?action=create_injury&limit=100", headers=headers
    )
    assert audit.status_code == 200
    assert any(
        entry["payload"].get("id") == injury_id and entry["actor"].startswith("admin:")
        for entry in audit.json()
    )
    for action in ("update_injury", "delete_injury"):
        entries = client.get(
            f"/api/admin/audit-log?action={action}&limit=100", headers=headers
        ).json()
        assert any(entry["payload"].get("id") == injury_id for entry in entries)


# ---------------------------------------------------------------------------
# Difficulty words CRUD
# ---------------------------------------------------------------------------


def test_admin_difficulty_words_crud_and_hot_reload(client, session_factory) -> None:
    headers = admin_headers(client)
    word = f"testword-{unique_suffix()}"

    listing = client.get("/api/admin/difficulty-words", headers=headers)
    assert listing.status_code == 200
    assert listing.headers["Content-Range"].startswith("difficulty-words 0-")
    assert len(listing.json()) >= 12

    created = client.post(
        "/api/admin/difficulty-words",
        headers=headers,
        json={"word": word, "difficulty_mod": 0.7},
    )
    assert created.status_code == 201, created.text
    word_id = created.json()["id"]
    assert created.json() == {"id": word_id, "word": word, "difficulty_mod": 0.7}

    assert (
        client.post(
            "/api/admin/difficulty-words",
            headers=headers,
            json={"word": word, "difficulty_mod": 1.0},
        ).status_code
        == 409
    )
    for bad in (
        {"word": "", "difficulty_mod": 1.0},
        {"word": "x", "difficulty_mod": -0.1},
        {"word": "x"},
    ):
        assert (
            client.post("/api/admin/difficulty-words", headers=headers, json=bad).status_code
            == 422
        )

    fetched = client.get(f"/api/admin/difficulty-words/{word_id}", headers=headers)
    assert fetched.status_code == 200
    assert client.get("/api/admin/difficulty-words/99999999", headers=headers).status_code == 404
    assert client.get("/api/admin/difficulty-words/0", headers=headers).status_code == 422

    updated = client.put(
        f"/api/admin/difficulty-words/{word_id}",
        headers=headers,
        json={"word": word, "difficulty_mod": 1.5},
    )
    assert updated.status_code == 200
    assert updated.json()["difficulty_mod"] == 1.5
    assert (
        client.put(
            f"/api/admin/difficulty-words/{word_id}",
            headers=headers,
            json={"word": "one arm", "difficulty_mod": 1.0},
        ).status_code
        == 409
    )
    assert (
        client.put(
            "/api/admin/difficulty-words/99999999",
            headers=headers,
            json={"word": "ghost", "difficulty_mod": 1.0},
        ).status_code
        == 404
    )
    assert (
        client.put(
            f"/api/admin/difficulty-words/{word_id}",
            headers=headers,
            json={"word": word, "difficulty_mod": -1},
        ).status_code
        == 422
    )

    # Изменение справочника применяется без перезапуска: сервис читает новое слово из БД
    from app.services.workouts import get_difficulty_words

    with session_factory() as session:
        assert any(w == word and mod == 1.5 for w, mod in get_difficulty_words(session))

    deleted = client.delete(f"/api/admin/difficulty-words/{word_id}", headers=headers)
    assert deleted.status_code == 200
    assert deleted.json()["message"] == "Deleted successfully"
    assert client.delete(f"/api/admin/difficulty-words/{word_id}", headers=headers).status_code == 404


# ---------------------------------------------------------------------------
# Equipment CRUD
# ---------------------------------------------------------------------------


def test_admin_equipment_crud_and_conflicts(client) -> None:
    headers = admin_headers(client)
    name = f"TRX-{unique_suffix()}"
    created_id: int | None = None
    user_email = f"equip-user-{unique_suffix()}@example.com"
    user_token: str | None = None
    try:
        listing = client.get("/api/admin/equipment", headers=headers)
        assert listing.status_code == 200
        assert listing.headers["Content-Range"].startswith("equipment 0-")
        assert len(listing.json()) >= 12

        created = client.post(
            "/api/admin/equipment", headers=headers, json={"name": name, "word": name}
        )
        assert created.status_code == 201, created.text
        created_id = created.json()["id"]
        assert created.json() == {"id": created_id, "name": name, "word": name}

        assert (
            client.post(
                "/api/admin/equipment", headers=headers, json={"name": name, "word": name}
            ).status_code
            == 409
        )
        for bad in ({"name": "", "word": "x"}, {"name": "x", "word": "  "}, {"name": "x"}):
            assert client.post("/api/admin/equipment", headers=headers, json=bad).status_code == 422

        assert client.get(f"/api/admin/equipment/{created_id}", headers=headers).status_code == 200
        assert client.get("/api/admin/equipment/99999999", headers=headers).status_code == 404
        assert client.get("/api/admin/equipment/0", headers=headers).status_code == 422

        new_word = f"word-{unique_suffix()}"
        updated = client.put(
            f"/api/admin/equipment/{created_id}",
            headers=headers,
            json={"name": name, "word": new_word},
        )
        assert updated.status_code == 200
        assert updated.json()["word"] == new_word
        assert (
            client.put(
                f"/api/admin/equipment/{created_id}",
                headers=headers,
                json={"name": "Body Only", "word": "Body Only"},
            ).status_code
            == 409
        )
        assert (
            client.put(
                "/api/admin/equipment/99999999",
                headers=headers,
                json={"name": "ghost", "word": "ghost"},
            ).status_code
            == 404
        )

        # Используемый в каталоге инвентарь удалить нельзя → 409
        body_only = next(
            item for item in listing.json() if item["name"] == "Body Only"
        )
        used_delete = client.delete(f"/api/admin/equipment/{body_only['id']}", headers=headers)
        assert used_delete.status_code == 409

        # Инвентарь в профиле пользователя тоже блокирует удаление → 409
        register = client.post(
            "/api/users/register",
            json={"name": "Владелец", "email": user_email, "password": PASSWORD},
        )
        assert register.status_code == 201
        login = client.post(
            "/api/users/login", data={"username": user_email, "password": PASSWORD}
        )
        user_token = login.json()["access_token"]
        profile = client.put(
            "/api/users/me/profile",
            headers={"Authorization": f"Bearer {user_token}"},
            json={"equipment": [name]},
        )
        assert profile.status_code == 200
        in_profile_delete = client.delete(
            f"/api/admin/equipment/{created_id}", headers=headers
        )
        assert in_profile_delete.status_code == 409

        # Очищаем профиль → удаление проходит
        cleared = client.put(
            "/api/users/me/profile",
            headers={"Authorization": f"Bearer {user_token}"},
            json={"equipment": []},
        )
        assert cleared.status_code == 200
        deleted = client.delete(f"/api/admin/equipment/{created_id}", headers=headers)
        assert deleted.status_code == 200
        assert deleted.json() == {"id": created_id, "message": "Deleted successfully"}
        assert client.delete(f"/api/admin/equipment/{created_id}", headers=headers).status_code == 404
        created_id = None
    finally:
        if created_id is not None:
            client.delete(f"/api/admin/equipment/{created_id}", headers=headers)


# ---------------------------------------------------------------------------
# Settings (профили весов)
# ---------------------------------------------------------------------------


def test_admin_settings_crud_single_active_and_hot_reload(client, session_factory) -> None:
    headers = admin_headers(client)
    created_ids: list[int] = []
    with session_factory() as session:
        original = session.scalar(
            select(SystemSettings).where(SystemSettings.is_active.is_(True))
        )
        assert original is not None
        original_id = original.id
        original_values = {
            "name": original.name,
            "weight_body": original.weight_body,
            "weight_equip": original.weight_equip,
            "weight_level": original.weight_level,
        }

    def active_rows() -> list[dict]:
        return [
            item
            for item in client.get("/api/admin/settings?limit=100", headers=headers).json()
            if item["is_active"]
        ]

    try:
        listing = client.get("/api/admin/settings", headers=headers)
        assert listing.status_code == 200
        assert listing.headers["Content-Range"].startswith("settings 0-")
        assert len(active_rows()) == 1

        inactive = client.post(
            "/api/admin/settings",
            headers=headers,
            json={
                "name": f"Неактивный {unique_suffix()}",
                "weight_body": 0.5,
                "weight_equip": 0.5,
                "weight_level": 0.5,
                "is_active": False,
            },
        )
        assert inactive.status_code == 201, inactive.text
        inactive_id = inactive.json()["id"]
        created_ids.append(inactive_id)
        assert inactive.json()["is_active"] is False
        assert len(active_rows()) == 1

        active = client.post(
            "/api/admin/settings",
            headers=headers,
            json={
                "name": f"Активный {unique_suffix()}",
                "weight_body": 0.7,
                "weight_equip": 0.2,
                "weight_level": 0.5,
                "is_active": True,
            },
        )
        assert active.status_code == 201, active.text
        active_id = active.json()["id"]
        created_ids.append(active_id)
        assert active.json()["is_active"] is True
        rows = active_rows()
        assert [row["id"] for row in rows] == [active_id]

        # Активация старого профиля деактивирует новый
        activated = client.put(
            f"/api/admin/settings/{inactive_id}",
            headers=headers,
            json={
                "name": "Снова активный",
                "weight_body": 0.8,
                "weight_equip": 0.1,
                "weight_level": 0.3,
                "is_active": True,
            },
        )
        assert activated.status_code == 200
        assert activated.json()["is_active"] is True
        assert [row["id"] for row in active_rows()] == [inactive_id]

        # Деактивировать активный профиль нельзя → 409
        deactivate = client.put(
            f"/api/admin/settings/{inactive_id}",
            headers=headers,
            json={
                "name": "Снова активный",
                "weight_body": 0.8,
                "weight_equip": 0.1,
                "weight_level": 0.3,
                "is_active": False,
            },
        )
        assert deactivate.status_code == 409

        # Удалить активный профиль нельзя → 409
        assert (
            client.delete(f"/api/admin/settings/{inactive_id}", headers=headers).status_code
            == 409
        )
        assert client.delete(f"/api/admin/settings/{active_id}", headers=headers).status_code == 200
        assert client.delete(f"/api/admin/settings/{active_id}", headers=headers).status_code == 404
        created_ids.remove(active_id)

        # Неактивный профиль удаляется; повторно — 404
        # (inactive_id активен, поэтому сначала вернём seed-профиль активным)
        restore_active = client.put(
            f"/api/admin/settings/{original_id}",
            headers=headers,
            json={**original_values, "is_active": True},
        )
        assert restore_active.status_code == 200
        assert client.delete(f"/api/admin/settings/{inactive_id}", headers=headers).status_code == 200
        created_ids.remove(inactive_id)
        assert client.delete(f"/api/admin/settings/{inactive_id}", headers=headers).status_code == 404

        # 404 и 422
        assert client.get("/api/admin/settings/99999999", headers=headers).status_code == 404
        assert (
            client.put(
                "/api/admin/settings/99999999",
                headers=headers,
                json={
                    "name": "Нет",
                    "weight_body": 0.5,
                    "weight_equip": 0.5,
                    "weight_level": 0.5,
                    "is_active": False,
                },
            ).status_code
            == 404
        )
        assert (
            client.post(
                "/api/admin/settings",
                headers=headers,
                json={
                    "name": "Плохие веса",
                    "weight_body": -0.1,
                    "weight_equip": 0.2,
                    "weight_level": 0.3,
                    "is_active": False,
                },
            ).status_code
            == 422
        )
        assert (
            client.post(
                "/api/admin/settings",
                headers=headers,
                json={
                    "name": "Плохие веса",
                    "weight_body": 1.1,
                    "weight_equip": 0.2,
                    "weight_level": 0.3,
                    "is_active": False,
                },
            ).status_code
            == 422
        )
        assert (
            client.post(
                "/api/admin/settings",
                headers=headers,
                json={
                    "name": "Нет флага",
                    "weight_body": 0.5,
                    "weight_equip": 0.5,
                    "weight_level": 0.5,
                },
            ).status_code
            == 422
        )

        # Веса применяются без перезапуска: сервис читает активный профиль из БД
        changed = client.put(
            f"/api/admin/settings/{original_id}",
            headers=headers,
            json={
                "name": original_values["name"],
                "weight_body": 0.9,
                "weight_equip": 0.15,
                "weight_level": 0.25,
                "is_active": True,
            },
        )
        assert changed.status_code == 200
        with session_factory() as session:
            weights = get_active_weights(session)
            assert weights.weight_body == 0.9
            assert weights.weight_equip == 0.15
            assert weights.weight_level == 0.25

        # Если активного профиля нет, создать неактивный нельзя → 409
        with session_factory() as session:
            session.execute(update(SystemSettings).values(is_active=False))
            session.commit()
        no_active = client.post(
            "/api/admin/settings",
            headers=headers,
            json={
                "name": "Без активного",
                "weight_body": 0.5,
                "weight_equip": 0.5,
                "weight_level": 0.5,
                "is_active": False,
            },
        )
        assert no_active.status_code == 409
    finally:
        with session_factory() as session:
            for setting_id in created_ids:
                row = session.get(SystemSettings, setting_id)
                if row is not None:
                    session.delete(row)
            session.flush()
            session.execute(update(SystemSettings).values(is_active=False))
            original = session.get(SystemSettings, original_id)
            assert original is not None
            original.name = original_values["name"]
            original.weight_body = original_values["weight_body"]
            original.weight_equip = original_values["weight_equip"]
            original.weight_level = original_values["weight_level"]
            original.is_active = True
            session.commit()


# ---------------------------------------------------------------------------
# Users & exercises
# ---------------------------------------------------------------------------


def test_admin_users_list_get_and_role_update(client) -> None:
    headers = admin_headers(client)
    listing = client.get("/api/admin/users?limit=100", headers=headers)
    assert listing.status_code == 200
    assert listing.headers["Content-Range"].startswith("users 0-")
    users = listing.json()
    assert any(user["email"] == ADMIN_EMAIL for user in users)
    for user in users:
        assert "password_hash" not in user
        assert set(user) == {"id", "name", "email", "role", "level", "equipment", "injuries"}

    page = client.get("/api/admin/users?skip=0&limit=1", headers=headers)
    assert page.status_code == 200
    assert len(page.json()) == 1
    assert page.headers["Content-Range"].startswith("users 0-0/")

    email = f"role-user-{unique_suffix()}@example.com"
    register = client.post(
        "/api/users/register",
        json={"name": "Будущий админ", "email": email, "password": PASSWORD},
    )
    assert register.status_code == 201
    user_id = register.json()["id"]
    login = client.post("/api/users/login", data={"username": email, "password": PASSWORD})
    user_token = login.json()["access_token"]
    user_auth = {"Authorization": f"Bearer {user_token}"}

    fetched = client.get(f"/api/admin/users/{user_id}", headers=headers)
    assert fetched.status_code == 200
    assert fetched.json()["role"] == "user"
    assert client.get("/api/admin/users/99999999", headers=headers).status_code == 404

    promoted = client.put(
        f"/api/admin/users/{user_id}", headers=headers, json={"role": "admin"}
    )
    assert promoted.status_code == 200
    assert promoted.json()["role"] == "admin"
    assert client.get("/api/admin/stats", headers=user_auth).status_code == 200

    demoted = client.put(
        f"/api/admin/users/{user_id}", headers=headers, json={"role": "user"}
    )
    assert demoted.status_code == 200
    assert demoted.json()["role"] == "user"
    assert client.get("/api/admin/stats", headers=user_auth).status_code == 403

    assert (
        client.put(
            f"/api/admin/users/{user_id}", headers=headers, json={"role": "superuser"}
        ).status_code
        == 422
    )
    assert (
        client.put(
            "/api/admin/users/99999999", headers=headers, json={"role": "admin"}
        ).status_code
        == 404
    )
    audit = client.get(
        "/api/admin/audit-log?action=update_user_role&limit=100", headers=headers
    ).json()
    assert any(entry["payload"].get("target_user_id") == user_id for entry in audit)


def test_admin_exercises_list_and_get(client) -> None:
    headers = admin_headers(client)
    listing = client.get("/api/admin/exercises", headers=headers)
    assert listing.status_code == 200
    assert listing.headers["Content-Range"] == "exercises 0-49/2909"
    assert len(listing.json()) == 50
    assert listing.json()[0]["id"] == 1

    page = client.get("/api/admin/exercises?skip=10&limit=5", headers=headers)
    assert page.status_code == 200
    assert page.headers["Content-Range"] == "exercises 10-14/2909"
    assert len(page.json()) == 5

    card = client.get("/api/admin/exercises/1", headers=headers)
    assert card.status_code == 200
    assert card.json()["id"] == 1
    assert "features" in card.json()
    assert client.get("/api/admin/exercises/99999999", headers=headers).status_code == 404
    assert client.get("/api/admin/exercises/0", headers=headers).status_code == 422


# ---------------------------------------------------------------------------
# Audit log & stats
# ---------------------------------------------------------------------------


def test_admin_audit_log_filters_pagination_and_masking(client, session_factory) -> None:
    headers = admin_headers(client)
    action = f"unit_masking_{unique_suffix()}"
    with session_factory() as session:
        admin = session.scalar(select(User).where(User.email == ADMIN_EMAIL))
        assert admin is not None
        admin_id = admin.id
        log_audit(
            session,
            actor="mcp-agent",
            action=action,
            user_id=admin_id,
            payload={
                "password": "super-secret",
                "token": "jwt-token",
                "nested": {"client_secret": "shh", "ok": 1},
                "items": [{"api_key": "key", "name": "x"}],
            },
            status="success",
        )

    filtered = client.get(f"/api/admin/audit-log?action={action}", headers=headers)
    assert filtered.status_code == 200
    assert filtered.headers["Content-Range"].startswith("audit-log 0-0/1")
    entries = filtered.json()
    assert len(entries) == 1
    entry = entries[0]
    assert entry["actor"] == "mcp-agent"
    assert entry["user_id"] == admin_id
    assert entry["status"] == "success"
    assert entry["payload"] == {
        "password": "***",
        "token": "***",
        "nested": {"client_secret": "***", "ok": 1},
        "items": [{"api_key": "***", "name": "x"}],
    }
    assert "super-secret" not in filtered.text
    assert "jwt-token" not in filtered.text

    by_user = client.get(
        f"/api/admin/audit-log?user_id={admin_id}&limit=5", headers=headers
    )
    assert by_user.status_code == 200
    assert all(item["user_id"] == admin_id for item in by_user.json())
    assert len(by_user.json()) <= 5

    by_status = client.get("/api/admin/audit-log?status=success&limit=3", headers=headers)
    assert by_status.status_code == 200
    assert all(item["status"] == "success" for item in by_status.json())
    assert len(by_status.json()) <= 3

    page = client.get("/api/admin/audit-log?skip=0&limit=1", headers=headers)
    assert page.status_code == 200
    assert len(page.json()) == 1
    assert page.headers["Content-Range"].startswith("audit-log 0-0/")
    assert client.get("/api/admin/audit-log?status=unknown", headers=headers).status_code == 422
    assert client.get("/api/admin/audit-log?limit=0", headers=headers).status_code == 422
    assert client.get("/api/admin/audit-log?skip=-1", headers=headers).status_code == 422
    assert client.get("/api/admin/audit-log?user_id=0", headers=headers).status_code == 422

    with session_factory() as session:
        count = session.scalar(select(AgentAuditLog.id).where(AgentAuditLog.action == action))
        assert count is not None


def test_admin_stats(client, session_factory) -> None:
    headers = admin_headers(client)
    response = client.get("/api/admin/stats", headers=headers)
    assert response.status_code == 200
    body = response.json()
    assert set(body) >= {
        "users_total",
        "workouts_total",
        "exercises_total",
        "feedback_total",
        "active_settings",
    }
    assert body["users_total"] >= 2
    assert body["workouts_total"] >= 0
    assert body["exercises_total"] >= 2909
    assert body["feedback_total"] >= 0
    assert body["active_settings"] == 1

    with session_factory() as session:
        stats = get_admin_stats(session)
        assert stats.users_total == body["users_total"]
        assert stats.exercises_total == body["exercises_total"]
