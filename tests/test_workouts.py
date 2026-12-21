"""API- и сервисные тесты тренировок: генерация, feedback, замена, детали, история, статистика."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta

import pytest
from sqlalchemy import func, select

from app.models import (
    Exercise,
    Feedback,
    SystemSettings,
    WorkoutHistory,
    WorkoutItem,
)
from app.services.catalog import CatalogEmptyError
from app.services.workouts import generate_workout
from app.schemas.workouts import GenerateWorkoutRequest

PASSWORD = "Password123!"
NOT_FOUND = "Ресурс не найден"
FORBIDDEN = "Доступ запрещён"


def unique_email(prefix: str = "workout") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}@example.com"


def create_user(
    client,
    *,
    level: str | None = None,
    equipment: list[str] | None = None,
    injuries: list[str] | None = None,
    profile_update: bool = False,
) -> tuple[dict[str, str], int]:
    email = unique_email()
    response = client.post(
        "/api/users/register",
        json={"name": "Тест", "email": email, "password": PASSWORD},
    )
    assert response.status_code == 201, response.text
    user_id = response.json()["id"]
    login = client.post("/api/users/login", data={"username": email, "password": PASSWORD})
    assert login.status_code == 200, login.text
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    if level is not None or equipment is not None or injuries is not None or profile_update:
        payload: dict = {}
        if level is not None:
            payload["level"] = level
        if equipment is not None:
            payload["equipment"] = equipment
        if injuries is not None:
            payload["injuries"] = injuries
        update = client.put("/api/users/me/profile", headers=headers, json=payload)
        assert update.status_code == 200, update.text
    return headers, user_id


def generate(client, headers: dict[str, str], **overrides):
    body = {
        "target_muscles": ["Quadriceps", "Glutes"],
        "duration": 45,
        "user_level_str": "Beginner",
    }
    body.update(overrides)
    return client.post("/api/workouts/generate", headers=headers, json=body)


def exercise_features(client, exercise_id: int) -> dict:
    response = client.get(f"/api/exercises/{exercise_id}")
    assert response.status_code == 200
    return response.json()["features"]


# ---------------------------------------------------------------------------
# Генерация
# ---------------------------------------------------------------------------


def test_generate_requires_auth(client) -> None:
    response = client.post(
        "/api/workouts/generate",
        json={"target_muscles": ["Chest"], "duration": 45, "user_level_str": "Beginner"},
    )
    assert response.status_code == 401


@pytest.mark.parametrize(
    "payload",
    [
        {"target_muscles": [], "duration": 45, "user_level_str": "Beginner"},
        {"target_muscles": ["Chest"], "duration": 29, "user_level_str": "Beginner"},
        {"target_muscles": ["Chest"], "duration": 121, "user_level_str": "Beginner"},
        {"target_muscles": ["Chest"], "duration": 45, "user_level_str": "Pro"},
        {"target_muscles": ["Chest"] * 9, "duration": 45, "user_level_str": "Beginner"},
        {"target_muscles": ["  "], "duration": 45, "user_level_str": "Beginner"},
        {"duration": 45, "user_level_str": "Beginner"},
    ],
)
def test_generate_validation_errors(client, payload) -> None:
    headers, _ = create_user(client)
    response = client.post("/api/workouts/generate", headers=headers, json=payload)
    assert response.status_code == 422


def test_generate_unknown_values_return_422(client) -> None:
    headers, _ = create_user(client, equipment=["Body Only"], injuries=[])
    cases = [
        ({"target_muscles": ["UnknownMuscle"]}, "Неизвестные значения мышц"),
        ({"equipment": ["Jetpack"]}, "Неизвестные значения инвентаря"),
        ({"injuries": ["UnknownInjury"]}, "Неизвестные значения ограничений"),
    ]
    for overrides, expected in cases:
        response = generate(client, headers, **overrides)
        assert response.status_code == 422, response.text
        assert expected in response.json()["detail"]


def test_generate_uses_profile_defaults_and_safety(client) -> None:
    headers, _ = create_user(
        client,
        level="Beginner",
        equipment=["Body Only", "Dumbbell"],
        injuries=["Spine (Позвоночник)"],
    )
    response = generate(client, headers, duration=45)
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {"workout_id", "error", "message", "plan", "cooldown", "safety"}
    assert body["error"] is False
    assert isinstance(body["workout_id"], int) and body["workout_id"] > 0
    assert body["plan"], "план не должен быть пустым"
    safety = body["safety"]
    assert safety["applied_injuries"] == ["Spine (Позвоночник)"]
    assert safety["blocked_flags"] == ["Spine_Load"]
    assert safety["excluded_count"] > 0
    assert safety["safety_guarantee"] == "0% противопоказанных упражнений в плане"

    items = body["plan"] + body["cooldown"]
    for item in items:
        assert item["workout_item_id"] > 0
        assert item["safety_verified"] is True
        assert "Spine_Load = 0" in item["xai"]
        assert item["equipment"] in {"Body Only", "Dumbbell", "None"}
        features = exercise_features(client, item["id"])
        assert features["Spine_Load"] == 0
        if item in body["plan"]:
            assert item["slot_type"] != "Растяжка (Cool-down)"
    assert any(item["slot_type"] == "Растяжка (Cool-down)" for item in body["cooldown"])


def test_generate_explicit_empty_lists_override_profile(client) -> None:
    headers, _ = create_user(
        client,
        level="Beginner",
        equipment=["Dumbbell", "Bands"],
        injuries=["Knee (Колени)", "Spine (Позвоночник)"],
    )
    response = generate(
        client, headers, equipment=[], injuries=[], target_muscles=["Chest"], duration=30
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["safety"]["applied_injuries"] == []
    assert body["safety"]["blocked_flags"] == []
    assert body["safety"]["excluded_count"] == 0
    for item in body["plan"] + body["cooldown"]:
        assert item["equipment"] in {"Body Only", "None"}
        features = exercise_features(client, item["id"])
        assert "Spine_Load = 0" in item["xai"]


def test_generate_explicit_equipment_restricts_catalog(client) -> None:
    headers, _ = create_user(client, equipment=["Body Only"], injuries=[])
    response = generate(
        client,
        headers,
        target_muscles=["Chest"],
        duration=30,
        equipment=["Dumbbell"],
        injuries=[],
    )
    assert response.status_code == 200, response.text
    for item in response.json()["plan"] + response.json()["cooldown"]:
        assert item["equipment"] in {"Dumbbell", "None"}


def test_generate_all_injuries_block_all_flags(client) -> None:
    headers, _ = create_user(
        client,
        level="Intermediate",
        equipment=["Body Only", "Dumbbell", "Bands"],
        injuries=["Knee (Колени)", "Spine (Позвоночник)", "Shoulder (Плечи)"],
    )
    response = generate(
        client,
        headers,
        target_muscles=["Chest", "Quadriceps", "Glutes"],
        duration=60,
        user_level_str="Intermediate",
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body["safety"]["blocked_flags"]) == {"Knee_Load", "Spine_Load", "Overhead_Mvmt"}
    assert len(body["safety"]["applied_injuries"]) == 3
    assert body["safety"]["excluded_count"] > 0
    for item in body["plan"] + body["cooldown"]:
        features = exercise_features(client, item["id"])
        assert features["Knee_Load"] == 0
        assert features["Spine_Load"] == 0
        assert features["Overhead_Mvmt"] == 0
        assert "Knee_Load = 0" in item["xai"]
        assert "Spine_Load = 0" in item["xai"]
        assert "Overhead_Mvmt = 0" in item["xai"]


def test_generate_duration_changes_slot_count(client) -> None:
    headers, _ = create_user(client, level="Intermediate", equipment=["Body Only", "Dumbbell"], injuries=[])
    short = generate(client, headers, duration=30, target_muscles=["Chest"])
    long = generate(client, headers, duration=90, target_muscles=["Chest"])
    assert short.status_code == 200 and long.status_code == 200
    assert len(long.json()["plan"]) > len(short.json()["plan"])
    assert len(long.json()["cooldown"]) >= len(short.json()["cooldown"])
    slot_types = {item["slot_type"] for item in long.json()["plan"]}
    assert any("Compound" in slot for slot in slot_types) or any(
        "Isolation" in slot for slot in slot_types
    )
    assert all("k-NN" in item["xai"] for item in long.json()["plan"])


def test_generate_partial_muscle_availability_sets_message(client, session_factory) -> None:
    # Мышца, для которой все упражнения противопоказаны при Spine_Load,
    # не попадает в план, но остальные целевые мышцы получают упражнения,
    # а message сообщает о пропущенной мышце.
    headers, _ = create_user(
        client, level="Beginner", equipment=["Body Only"], injuries=["Spine (Позвоночник)"]
    )
    custom_muscle = f"TestBlocked-{uuid.uuid4().hex[:8]}"
    exercise_id: int | None = None
    with session_factory() as session:
        blocked = Exercise(
            title=f"Blocked-{custom_muscle}",
            desc=None,
            body_part=custom_muscle,
            equipment="Body Only",
            level="Beginner",
            type="Strength",
            is_compound=1,
            features={"Knee_Load": 0, "Spine_Load": 1, "Overhead_Mvmt": 0},
        )
        session.add(blocked)
        session.commit()
        exercise_id = blocked.id
    try:
        response = generate(
            client,
            headers,
            target_muscles=[custom_muscle, "Chest"],
            duration=45,
            injuries=["Spine (Позвоночник)"],
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["plan"]
        assert all(item["body_part"] != custom_muscle for item in body["plan"])
        assert body["message"] is not None
        assert custom_muscle in body["message"]
    finally:
        with session_factory() as session:
            if exercise_id is not None:
                exercise = session.get(Exercise, exercise_id)
                if exercise is not None:
                    session.delete(exercise)
                    session.commit()


def test_generate_empty_catalog_raises_service_error() -> None:
    class _EmptyResult:
        def all(self):
            return []

    class _EmptySession:
        def scalars(self, _stmt):
            return _EmptyResult()

        def rollback(self):
            return None

    class _User:
        id = 1
        equipment_items = []
        injuries = []

    payload = GenerateWorkoutRequest(
        target_muscles=["Chest"], duration=45, user_level_str="Beginner"
    )
    with pytest.raises(CatalogEmptyError):
        generate_workout(_EmptySession(), _User(), payload)  # type: ignore[arg-type]


def test_generate_applies_changed_weights_without_restart(client, session_factory) -> None:
    headers, _ = create_user(client, level="Beginner", equipment=["Body Only"], injuries=[])
    with session_factory() as session:
        original = session.scalar(select(SystemSettings).where(SystemSettings.is_active.is_(True)))
        assert original is not None
        original_values = (original.weight_body, original.weight_equip, original.weight_level)
        original.weight_body = 0.9
        original.weight_equip = 0.1
        original.weight_level = 0.2
        session.commit()
    try:
        response = generate(client, headers, target_muscles=["Chest"], duration=30)
        assert response.status_code == 200
        assert response.json()["plan"]
    finally:
        with session_factory() as session:
            settings = session.get(SystemSettings, original.id)
            assert settings is not None
            settings.weight_body, settings.weight_equip, settings.weight_level = original_values
            session.commit()


# ---------------------------------------------------------------------------
# Детали тренировки
# ---------------------------------------------------------------------------


def test_workout_details_owner_and_fields(client) -> None:
    headers, _ = create_user(client, level="Beginner", equipment=["Body Only"], injuries=[])
    other_headers, _ = create_user(client)
    generated = generate(client, headers, target_muscles=["Chest"], duration=30).json()
    workout_id = generated["workout_id"]

    response = client.get(f"/api/workouts/{workout_id}", headers=headers)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["id"] == workout_id
    assert "date" in body
    assert body["plan_data"]["duration"] == 30
    assert body["plan_data"]["target_muscles"] == ["Chest"]
    assert body["plan_data"]["user_level_str"] == "Beginner"
    assert body["safety"]["safety_guarantee"]
    assert len(body["items"]) == len(generated["plan"]) + len(generated["cooldown"])
    assert [item["order"] for item in body["items"]] == list(range(1, len(body["items"]) + 1))
    for item in body["items"]:
        assert item["rating"] is None
        assert item["is_skipped"] is False
        assert item["xai"]
        assert item["exercise"]["id"] > 0
        assert item["exercise"]["features"]

    assert client.get(f"/api/workouts/{workout_id}", headers=other_headers).status_code == 403
    assert client.get("/api/workouts/99999999", headers=headers).status_code == 404
    assert client.get("/api/workouts/0", headers=headers).status_code == 422
    assert client.get(f"/api/workouts/{workout_id}").status_code == 401


# ---------------------------------------------------------------------------
# Обратная связь
# ---------------------------------------------------------------------------


def test_feedback_upsert_skip_and_validation(client, session_factory) -> None:
    headers, user_id = create_user(client, level="Beginner", equipment=["Body Only"], injuries=[])
    other_headers, _ = create_user(client)
    generated = generate(client, headers, target_muscles=["Chest"], duration=30).json()
    item_id = generated["plan"][0]["workout_item_id"]
    workout_id = generated["workout_id"]

    # Оценка 8 с комментарием
    response = client.post(
        "/api/workouts/feedback",
        headers=headers,
        json={
            "workout_item_id": item_id,
            "rating": 8,
            "difficulty": "normal",
            "comment": "Комфортная нагрузка",
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body == {
        "success": True,
        "workout_item_id": item_id,
        "rating": 8,
        "is_skipped": False,
        "message": "Оценка сохранена",
    }

    # Повторная оценка — upsert, одна запись feedback
    response = client.post(
        "/api/workouts/feedback",
        headers=headers,
        json={"workout_item_id": item_id, "rating": 5},
    )
    assert response.status_code == 200
    assert response.json()["rating"] == 5
    with session_factory() as session:
        count = session.scalar(
            select(func.count()).select_from(Feedback).where(Feedback.workout_item_id == item_id)
        )
        assert count == 1
        row = session.scalar(select(Feedback).where(Feedback.workout_item_id == item_id))
        assert row is not None
        assert row.user_id == user_id
        assert row.rating == 5
        assert row.comment is None

    # rating=-1 → is_skipped=true
    response = client.post(
        "/api/workouts/feedback",
        headers=headers,
        json={"workout_item_id": item_id, "rating": -1, "comment": "Не подошло"},
    )
    assert response.status_code == 200
    assert response.json()["is_skipped"] is True
    assert response.json()["rating"] == -1

    details = client.get(f"/api/workouts/{workout_id}", headers=headers).json()
    item_details = next(item for item in details["items"] if item["workout_item_id"] == item_id)
    assert item_details["is_skipped"] is True
    assert item_details["rating"] == -1

    history = client.get("/api/workouts/history", headers=headers).json()
    history_item = next(
        item
        for item in history[0]["exercises"]
        if item["workout_item_id"] == item_id
    )
    assert history_item["skipped"] is True
    assert history_item["rating"] == -1

    # Оценка 1–10 снова снимает пропуск
    response = client.post(
        "/api/workouts/feedback",
        headers=headers,
        json={"workout_item_id": item_id, "rating": 10, "difficulty": "hard"},
    )
    assert response.status_code == 200
    assert response.json()["is_skipped"] is False

    # Валидация рейтинга
    for bad_rating in (0, 11, -2, "8", 8.5, True):
        bad = client.post(
            "/api/workouts/feedback",
            headers=headers,
            json={"workout_item_id": item_id, "rating": bad_rating},
        )
        assert bad.status_code == 422, (bad_rating, bad.text)

    # Валидация difficulty/comment
    assert (
        client.post(
            "/api/workouts/feedback",
            headers=headers,
            json={"workout_item_id": item_id, "rating": 5, "difficulty": "extreme"},
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/workouts/feedback",
            headers=headers,
            json={"workout_item_id": item_id, "rating": 5, "comment": "x" * 1001},
        ).status_code
        == 422
    )

    # Чужой элемент, несуществующий элемент, без авторизации
    foreign = client.post(
        "/api/workouts/feedback",
        headers=other_headers,
        json={"workout_item_id": item_id, "rating": 7},
    )
    assert foreign.status_code == 403
    assert foreign.json()["detail"] == FORBIDDEN

    missing = client.post(
        "/api/workouts/feedback",
        headers=headers,
        json={"workout_item_id": 99999999, "rating": 7},
    )
    assert missing.status_code == 404
    assert missing.json()["detail"] == NOT_FOUND

    assert (
        client.post(
            "/api/workouts/feedback",
            json={"workout_item_id": item_id, "rating": 7},
        ).status_code
        == 401
    )


# ---------------------------------------------------------------------------
# Замена упражнения
# ---------------------------------------------------------------------------


def test_replace_updates_slot_feedback_and_xai(client, session_factory) -> None:
    headers, user_id = create_user(
        client,
        level="Beginner",
        equipment=["Body Only", "Dumbbell"],
        injuries=["Spine (Позвоночник)"],
    )
    generated = generate(
        client, headers, target_muscles=["Quadriceps", "Glutes"], duration=45
    ).json()
    workout_id = generated["workout_id"]
    # Возьмём элемент основного плана (не заминку)
    target_item = generated["plan"][1] if len(generated["plan"]) > 1 else generated["plan"][0]
    item_id = target_item["workout_item_id"]

    # Первичная оценка, чтобы проверить перезапись на -1
    assert (
        client.post(
            "/api/workouts/feedback",
            headers=headers,
            json={"workout_item_id": item_id, "rating": 9},
        ).status_code
        == 200
    )

    response = client.post(
        f"/api/workouts/items/{item_id}/replace", headers=headers, json={}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {"workout_item_id", "previous_exercise", "exercise", "message"}
    assert body["workout_item_id"] == item_id
    assert body["message"] == "Упражнение заменено на безопасный аналог"
    previous = body["previous_exercise"]
    replacement = body["exercise"]
    assert previous["id"] == target_item["id"]
    assert previous["workout_item_id"] == item_id
    assert replacement["workout_item_id"] == item_id
    assert replacement["id"] != previous["id"]
    assert replacement["body_part"] == previous["body_part"]
    assert replacement["slot_type"] == previous["slot_type"]
    assert replacement["safety_verified"] is True
    assert replacement["xai"].startswith("Замена")
    assert "Spine_Load = 0" in replacement["xai"]
    assert replacement["equipment"] in {"Body Only", "Dumbbell", "None"}
    features = exercise_features(client, replacement["id"])
    assert features["Spine_Load"] == 0

    details = client.get(f"/api/workouts/{workout_id}", headers=headers).json()
    item_details = next(item for item in details["items"] if item["workout_item_id"] == item_id)
    assert item_details["exercise"]["id"] == replacement["id"]
    assert item_details["is_skipped"] is False
    assert item_details["rating"] == -1
    assert item_details["xai"] == replacement["xai"]

    with session_factory() as session:
        feedback = session.scalar(select(Feedback).where(Feedback.workout_item_id == item_id))
        assert feedback is not None
        assert feedback.rating == -1
        assert feedback.user_id == user_id
        db_item = session.get(WorkoutItem, item_id)
        assert db_item is not None
        assert db_item.is_skipped is False
        assert db_item.exercise_id == replacement["id"]

    # История: rating=-1, skipped=false
    history = client.get("/api/workouts/history", headers=headers).json()
    hist_item = next(
        item for item in history[0]["exercises"] if item["workout_item_id"] == item_id
    )
    assert hist_item["rating"] == -1
    assert hist_item["skipped"] is False


def test_replace_without_body_and_with_overrides(client) -> None:
    headers, _ = create_user(
        client,
        level="Beginner",
        equipment=["Body Only", "Dumbbell", "Bands"],
        injuries=["Spine (Позвоночник)"],
    )
    generated = generate(client, headers, target_muscles=["Chest"], duration=45).json()
    main_item = next(
        item
        for item in generated["plan"]
        if "Compound" in item["slot_type"] or "Isolation" in item["slot_type"]
    )
    item_id = main_item["workout_item_id"]

    # Пустое тело запроса (без JSON) допустимо
    no_body = client.post(f"/api/workouts/items/{item_id}/replace", headers=headers)
    assert no_body.status_code == 200, no_body.text
    new_id = no_body.json()["exercise"]["id"]
    assert new_id != main_item["id"]

    # Явные переопределения: только Body Only и без ограничений
    override = client.post(
        f"/api/workouts/items/{item_id}/replace",
        headers=headers,
        json={"equipment": [], "injuries": []},
    )
    assert override.status_code == 200, override.text
    assert override.json()["exercise"]["equipment"] in {"Body Only", "None"}
    assert override.json()["exercise"]["id"] != new_id

    # Замена заминки остаётся растяжкой
    cooldown_item = generated["cooldown"][0]
    cooldown_replace = client.post(
        f"/api/workouts/items/{cooldown_item['workout_item_id']}/replace",
        headers=headers,
        json={},
    )
    assert cooldown_replace.status_code in {200, 409}
    if cooldown_replace.status_code == 200:
        assert cooldown_replace.json()["exercise"]["type"] == "Stretching"
        assert cooldown_replace.json()["exercise"]["slot_type"] == cooldown_item["slot_type"]

    # Неизвестные значения → 422
    bad = client.post(
        f"/api/workouts/items/{item_id}/replace",
        headers=headers,
        json={"equipment": ["Jetpack"]},
    )
    assert bad.status_code == 422
    bad_injury = client.post(
        f"/api/workouts/items/{item_id}/replace",
        headers=headers,
        json={"injuries": ["Unknown"]},
    )
    assert bad_injury.status_code == 422


def test_replace_owner_not_found_and_validation(client) -> None:
    headers, _ = create_user(client, level="Beginner", equipment=["Body Only"], injuries=[])
    other_headers, _ = create_user(client)
    generated = generate(client, headers, target_muscles=["Chest"], duration=30).json()
    item_id = generated["plan"][0]["workout_item_id"]

    foreign = client.post(
        f"/api/workouts/items/{item_id}/replace", headers=other_headers, json={}
    )
    assert foreign.status_code == 403
    assert foreign.json()["detail"] == FORBIDDEN

    missing = client.post(
        "/api/workouts/items/99999999/replace", headers=headers, json={}
    )
    assert missing.status_code == 404
    assert missing.json()["detail"] == NOT_FOUND

    assert (
        client.post("/api/workouts/items/0/replace", headers=headers, json={}).status_code
        == 422
    )
    assert (
        client.post(f"/api/workouts/items/{item_id}/replace", json={}).status_code == 401
    )


def test_replace_returns_409_when_no_safe_alternative(client, session_factory) -> None:
    headers, user_id = create_user(
        client, level="Beginner", equipment=["Body Only"], injuries=["Spine (Позвоночник)"]
    )
    custom_muscle = f"TestMuscle-{uuid.uuid4().hex[:8]}"
    history_id: int | None = None
    exercise_ids: list[int] = []
    with session_factory() as session:
        only = Exercise(
            title=f"Only-{custom_muscle}",
            desc=None,
            body_part=custom_muscle,
            equipment="Body Only",
            level="Beginner",
            type="Strength",
            is_compound=1,
            features={"Knee_Load": 0, "Spine_Load": 0, "Overhead_Mvmt": 0},
        )
        unsafe = Exercise(
            title=f"Unsafe-{custom_muscle}",
            desc=None,
            body_part=custom_muscle,
            equipment="Body Only",
            level="Beginner",
            type="Strength",
            is_compound=1,
            features={"Knee_Load": 0, "Spine_Load": 1, "Overhead_Mvmt": 0},
        )
        session.add_all([only, unsafe])
        session.flush()
        exercise_ids = [only.id, unsafe.id]
        history = WorkoutHistory(
            user_id=user_id,
            plan_data={"duration": 30, "target_muscles": [custom_muscle], "user_level_str": "Beginner"},
        )
        session.add(history)
        session.flush()
        history_id = history.id
        item = WorkoutItem(
            workout_history_id=history.id,
            exercise_id=only.id,
            order=1,
            slot_type="Базовое (Compound)",
            is_skipped=False,
        )
        session.add(item)
        session.commit()
        item_id = item.id

    try:
        response = client.post(
            f"/api/workouts/items/{item_id}/replace", headers=headers, json={}
        )
        assert response.status_code == 409, response.text
        assert response.json()["detail"] == "Нет безопасной альтернативы для замены упражнения"
    finally:
        with session_factory() as session:
            if history_id is not None:
                history = session.get(WorkoutHistory, history_id)
                if history is not None:
                    session.delete(history)
                    session.flush()
            for exercise_id in exercise_ids:
                exercise = session.get(Exercise, exercise_id)
                if exercise is not None:
                    session.delete(exercise)
            session.commit()


# ---------------------------------------------------------------------------
# История
# ---------------------------------------------------------------------------


def test_history_order_pagination_and_content_range(client) -> None:
    headers, _ = create_user(client, level="Beginner", equipment=["Body Only"], injuries=[])
    other_headers, _ = create_user(client)

    created_ids: list[int] = []
    for duration in (30, 45, 60):
        response = generate(client, headers, target_muscles=["Chest"], duration=duration)
        assert response.status_code == 200
        created_ids.append(response.json()["workout_id"])

    response = client.get("/api/workouts/history", headers=headers)
    assert response.status_code == 200
    assert response.headers["Content-Range"] == "workouts 0-2/3"
    entries = response.json()
    assert [entry["id"] for entry in entries] == list(reversed(created_ids))
    for entry in entries:
        assert entry["exercises_count"] == len(entry["exercises"])
        assert entry["muscles"] == ["Chest"]
        assert entry["level"] == "Beginner"
        assert entry["duration"] in {30, 45, 60}
        for exercise in entry["exercises"]:
            assert set(exercise) == {
                "workout_item_id",
                "exercise_id",
                "title",
                "rating",
                "skipped",
            }

    page = client.get("/api/workouts/history?skip=1&limit=1", headers=headers)
    assert page.status_code == 200
    assert page.headers["Content-Range"] == "workouts 1-1/3"
    assert len(page.json()) == 1
    assert page.json()[0]["id"] == created_ids[1]

    empty = client.get("/api/workouts/history?skip=10&limit=5", headers=headers)
    assert empty.status_code == 200
    assert empty.json() == []
    assert empty.headers["Content-Range"] == "workouts */3"

    # Чужая история не содержит наши тренировки
    foreign = client.get("/api/workouts/history", headers=other_headers)
    assert foreign.status_code == 200
    assert all(entry["id"] not in created_ids for entry in foreign.json())

    assert client.get("/api/workouts/history?skip=-1", headers=headers).status_code == 422
    assert client.get("/api/workouts/history?limit=0", headers=headers).status_code == 422
    assert client.get("/api/workouts/history?limit=101", headers=headers).status_code == 422
    assert client.get("/api/workouts/history").status_code == 401


# ---------------------------------------------------------------------------
# Статистика
# ---------------------------------------------------------------------------


def test_stats_aggregates_period_filters_and_validation(client, session_factory) -> None:
    headers, user_id = create_user(client, level="Beginner", equipment=["Body Only"], injuries=[])
    other_headers, _ = create_user(client)

    first = generate(
        client,
        headers,
        target_muscles=["Quadriceps", "Glutes"],
        duration=30,
        user_level_str="Beginner",
    ).json()
    second = generate(
        client,
        headers,
        target_muscles=["Quadriceps"],
        duration=45,
        user_level_str="Intermediate",
    ).json()

    # Оценки: 8, 6, пропуск -1, замена (rating=-1, is_skipped=false)
    assert (
        client.post(
            "/api/workouts/feedback",
            headers=headers,
            json={"workout_item_id": first["plan"][0]["workout_item_id"], "rating": 8},
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/workouts/feedback",
            headers=headers,
            json={"workout_item_id": first["plan"][1]["workout_item_id"], "rating": 6},
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/workouts/feedback",
            headers=headers,
            json={"workout_item_id": second["plan"][0]["workout_item_id"], "rating": -1},
        ).status_code
        == 200
    )
    replace_item_id = second["plan"][1]["workout_item_id"]
    replaced = client.post(
        f"/api/workouts/items/{replace_item_id}/replace", headers=headers, json={}
    )
    assert replaced.status_code == 200

    stats = client.get("/api/workouts/stats?period_days=30", headers=headers)
    assert stats.status_code == 200, stats.text
    body = stats.json()
    assert body["period_days"] == 30
    assert body["total_workouts"] == 2
    assert body["total_minutes"] == 75
    assert body["avg_rating"] == 7.0
    assert body["by_muscle"] == {"Quadriceps": 2, "Glutes": 1}
    assert body["by_level"] == {"Beginner": 1, "Intermediate": 1}
    assert body["skipped_count"] == 1
    assert body["replaced_count"] == 1
    assert body["feedback_count"] == 4

    # Старая тренировка вне периода 30 дней, но внутри 90
    with session_factory() as session:
        old = WorkoutHistory(
            user_id=user_id,
            date=datetime.utcnow() - timedelta(days=60),
            plan_data={
                "duration": 20,
                "target_muscles": ["Chest"],
                "user_level_str": "Beginner",
            },
        )
        session.add(old)
        session.commit()

    stats_30 = client.get("/api/workouts/stats?period_days=30", headers=headers).json()
    stats_90 = client.get("/api/workouts/stats?period_days=90", headers=headers).json()
    assert stats_30["total_workouts"] == 2
    assert stats_30["total_minutes"] == 75
    assert stats_90["total_workouts"] == 3
    assert stats_90["total_minutes"] == 95
    assert stats_90["by_muscle"]["Chest"] == 1

    # У другого пользователя пустая статистика
    other_stats = client.get("/api/workouts/stats", headers=other_headers)
    assert other_stats.status_code == 200
    assert other_stats.json()["total_workouts"] == 0
    assert other_stats.json()["avg_rating"] is None
    assert other_stats.json()["total_minutes"] == 0
    assert other_stats.json()["by_muscle"] == {}

    assert client.get("/api/workouts/stats?period_days=0", headers=headers).status_code == 422
    assert client.get("/api/workouts/stats?period_days=366", headers=headers).status_code == 422
    assert client.get("/api/workouts/stats").status_code == 401
