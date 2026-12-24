"""API-тесты справочников form-data и каталога упражнений."""

from __future__ import annotations

import logging
import re
import uuid

import pytest
from sqlalchemy import func, select

from app.db.session import get_db
from app.main import app
from app.models import Exercise

EXPECTED_MUSCLES = [
    "Abdominals",
    "Abductors",
    "Adductors",
    "Biceps",
    "Calves",
    "Chest",
    "Forearms",
    "Glutes",
    "Hamstrings",
    "Lats",
    "Lower Back",
    "Middle Back",
    "Neck",
    "Quadriceps",
    "Shoulders",
    "Traps",
    "Triceps",
]
EXPECTED_EQUIPMENT = [
    "Body Only",
    "Dumbbell",
    "Barbell",
    "EZ Curl Bar",
    "Cable",
    "Machine",
    "Kettlebells",
    "Bands",
    "Medicine Ball",
    "Exercise Ball",
    "Foam Roll",
    "None",
]
EXPECTED_INJURIES = ["Knee (Колени)", "Spine (Позвоночник)", "Shoulder (Плечи)"]
EXPECTED_TYPES = [
    "Cardio",
    "Olympic Weightlifting",
    "Plyometrics",
    "Powerlifting",
    "Strength",
    "Stretching",
    "Strongman",
]
EXERCISE_KEYS = {
    "id",
    "title",
    "desc",
    "body_part",
    "equipment",
    "level",
    "type",
    "is_compound",
    "features",
}


def total_from_range(header_value: str) -> int:
    return int(header_value.rsplit("/", 1)[1])


# ---------------------------------------------------------------------------
# GET /api/workouts/form-data
# ---------------------------------------------------------------------------


def test_form_data_public_and_from_database(client) -> None:
    response = client.get("/api/workouts/form-data")

    assert response.status_code == 200
    body = response.json()
    assert body == {
        "muscles": EXPECTED_MUSCLES,
        "equipment": EXPECTED_EQUIPMENT,
        "injuries": EXPECTED_INJURIES,
        "levels": ["Beginner", "Intermediate", "Expert"],
        "types": EXPECTED_TYPES,
    }
    assert "Back" not in body["muscles"]
    assert "Core" not in body["muscles"]


def test_form_data_empty_database_returns_500(client) -> None:
    class EmptySession:
        def scalars(self, _stmt):
            class Result:
                def all(self):
                    return []

            return Result()

    def empty_db():
        yield EmptySession()

    app.dependency_overrides[get_db] = empty_db
    try:
        response = client.get("/api/workouts/form-data")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 500
    assert response.json() == {"detail": "База пуста"}


# ---------------------------------------------------------------------------
# GET /api/exercises
# ---------------------------------------------------------------------------


def test_exercises_default_page(client) -> None:
    response = client.get("/api/exercises")

    assert response.status_code == 200
    assert response.headers["Content-Range"] == "exercises 0-49/2909"
    body = response.json()
    assert len(body) == 50
    assert set(body[0]) == EXERCISE_KEYS
    ids = [item["id"] for item in body]
    assert ids == sorted(ids)


def test_exercises_pagination_and_content_range(client) -> None:
    middle = client.get("/api/exercises", params={"skip": 10, "limit": 5})
    assert middle.status_code == 200
    assert len(middle.json()) == 5
    assert middle.headers["Content-Range"] == "exercises 10-14/2909"

    last = client.get("/api/exercises", params={"skip": 2905, "limit": 50})
    assert last.status_code == 200
    assert len(last.json()) == 4
    assert last.headers["Content-Range"] == "exercises 2905-2908/2909"

    beyond = client.get("/api/exercises", params={"skip": 9999, "limit": 50})
    assert beyond.status_code == 200
    assert beyond.json() == []
    assert beyond.headers["Content-Range"] == "exercises */2909"

    max_limit = client.get("/api/exercises", params={"limit": 100})
    assert max_limit.status_code == 200
    assert len(max_limit.json()) == 100
    assert max_limit.headers["Content-Range"] == "exercises 0-99/2909"


@pytest.mark.parametrize(
    "params",
    [
        {"limit": 0},
        {"limit": 101},
        {"limit": -1},
        {"skip": -1},
        {"skip": "abc"},
        {"limit": "abc"},
        {"level": "Pro"},
        {"q": "x" * 101},
    ],
)
def test_exercises_invalid_query_returns_422(client, params) -> None:
    response = client.get("/api/exercises", params=params)
    assert response.status_code == 422
    assert "detail" in response.json()


@pytest.mark.parametrize(
    "bad_sort",
    ["title", "asc", "TITLE_ASC", "id_asc ", "", "title_asc;drop table exercises"],
)
def test_exercises_invalid_sort_returns_422(client, bad_sort) -> None:
    response = client.get("/api/exercises", params={"sort": bad_sort})
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert any(error.get("loc") == ["query", "sort"] for error in detail)


def test_exercises_default_order_matches_id_asc(client) -> None:
    default = client.get("/api/exercises", params={"limit": 100})
    explicit = client.get("/api/exercises", params={"sort": "id_asc", "limit": 100})

    assert default.status_code == 200
    assert explicit.status_code == 200
    assert default.headers["Content-Range"] == "exercises 0-99/2909"
    assert explicit.headers["Content-Range"] == "exercises 0-99/2909"
    assert default.json() == explicit.json()
    ids = [item["id"] for item in default.json()]
    assert ids == sorted(ids)


SORT_ORDERS = {
    "title_asc": (func.lower(Exercise.title).asc(), Exercise.id.asc()),
    "title_desc": (func.lower(Exercise.title).desc(), Exercise.id.asc()),
    "id_asc": (Exercise.id.asc(),),
    "id_desc": (Exercise.id.desc(),),
}


@pytest.mark.parametrize("sort", ["title_asc", "title_desc", "id_asc", "id_desc"])
def test_exercises_sort_modes_match_database(client, session_factory, sort) -> None:
    response = client.get("/api/exercises", params={"sort": sort, "limit": 50})
    assert response.status_code == 200
    assert response.headers["Content-Range"] == "exercises 0-49/2909"
    body = response.json()
    assert len(body) == 50

    with session_factory() as session:
        expected_ids = list(
            session.scalars(
                select(Exercise.id).order_by(*SORT_ORDERS[sort]).limit(50)
            ).all()
        )
    assert [item["id"] for item in body] == expected_ids

    titles = [item["title"].lower() for item in body]
    if sort == "title_asc":
        assert titles == sorted(titles)
    elif sort == "title_desc":
        assert titles == sorted(titles, reverse=True)
    elif sort == "id_asc":
        assert [item["id"] for item in body] == sorted(item["id"] for item in body)
    else:
        assert [item["id"] for item in body] == sorted(
            (item["id"] for item in body), reverse=True
        )


def test_exercises_sort_title_case_insensitive_and_tie_breaker(
    client, session_factory
) -> None:
    prefix = f"SortTie{uuid.uuid4().hex[:8]}"
    created_ids: list[int] = []
    try:
        with session_factory() as session:
            exercises = [
                Exercise(
                    title=f"{prefix} ZETA",
                    desc=None,
                    body_part="Chest",
                    equipment="Body Only",
                    level="Beginner",
                    type="Strength",
                    is_compound=0,
                    features={},
                ),
                Exercise(
                    title=f"{prefix} alpha",
                    desc=None,
                    body_part="Chest",
                    equipment="Body Only",
                    level="Beginner",
                    type="Strength",
                    is_compound=0,
                    features={},
                ),
                Exercise(
                    title=f"{prefix} Tie",
                    desc=None,
                    body_part="Chest",
                    equipment="Body Only",
                    level="Beginner",
                    type="Strength",
                    is_compound=0,
                    features={},
                ),
                Exercise(
                    title=f"{prefix} TIE",
                    desc=None,
                    body_part="Chest",
                    equipment="Body Only",
                    level="Beginner",
                    type="Strength",
                    is_compound=0,
                    features={},
                ),
            ]
            session.add_all(exercises)
            session.commit()
            created_ids = [item.id for item in exercises]

        zeta_id, alpha_id, tie_mixed_id, tie_upper_id = created_ids

        asc = client.get(
            "/api/exercises", params={"q": prefix, "sort": "title_asc"}
        )
        assert asc.status_code == 200
        assert asc.headers["Content-Range"] == "exercises 0-3/4"
        assert [item["id"] for item in asc.json()] == [
            alpha_id,
            tie_mixed_id,
            tie_upper_id,
            zeta_id,
        ]

        desc = client.get(
            "/api/exercises", params={"q": prefix, "sort": "title_desc"}
        )
        assert desc.status_code == 200
        assert desc.headers["Content-Range"] == "exercises 0-3/4"
        assert [item["id"] for item in desc.json()] == [
            zeta_id,
            tie_mixed_id,
            tie_upper_id,
            alpha_id,
        ]
    finally:
        with session_factory() as session:
            for exercise_id in created_ids:
                exercise = session.get(Exercise, exercise_id)
                if exercise is not None:
                    session.delete(exercise)
            session.commit()


def test_exercises_sort_with_filters_and_pagination(client, session_factory) -> None:
    with session_factory() as session:
        filters = (
            Exercise.title.ilike("%press%"),
            Exercise.body_part == "Chest",
            Exercise.level == "Beginner",
        )
        total = int(
            session.scalar(
                select(func.count()).select_from(Exercise).where(*filters)
            )
            or 0
        )
        assert total > 15
        expected_ids = list(
            session.scalars(
                select(Exercise.id)
                .where(*filters)
                .order_by(func.lower(Exercise.title).desc(), Exercise.id.asc())
                .offset(5)
                .limit(10)
            ).all()
        )

    response = client.get(
        "/api/exercises",
        params={
            "q": "press",
            "body_part": "Chest",
            "level": "Beginner",
            "sort": "title_desc",
            "skip": 5,
            "limit": 10,
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert [item["id"] for item in body] == expected_ids
    assert (
        response.headers["Content-Range"]
        == f"exercises 5-{5 + len(expected_ids) - 1}/{total}"
    )
    assert all(
        item["body_part"] == "Chest"
        and item["level"] == "Beginner"
        and "press" in item["title"].lower()
        for item in body
    )

    beyond = client.get(
        "/api/exercises",
        params={
            "q": "press",
            "body_part": "Chest",
            "level": "Beginner",
            "sort": "title_desc",
            "skip": total,
            "limit": 10,
        },
    )
    assert beyond.status_code == 200
    assert beyond.json() == []
    assert beyond.headers["Content-Range"] == f"exercises */{total}"


def test_exercises_search_case_insensitive(client) -> None:
    lower = client.get("/api/exercises", params={"q": "press", "limit": 100})
    upper = client.get("/api/exercises", params={"q": "PRESS", "limit": 100})

    assert lower.status_code == 200
    assert upper.status_code == 200
    assert total_from_range(lower.headers["Content-Range"]) > 0
    assert lower.headers["Content-Range"] == upper.headers["Content-Range"]
    assert [item["id"] for item in lower.json()] == [item["id"] for item in upper.json()]
    assert all("press" in item["title"].lower() for item in lower.json())

    empty = client.get("/api/exercises", params={"q": "zzz-no-such-exercise"})
    assert empty.status_code == 200
    assert empty.json() == []
    assert empty.headers["Content-Range"] == "exercises */0"

    blank = client.get("/api/exercises", params={"q": "   ", "limit": 1})
    assert blank.status_code == 200
    assert blank.headers["Content-Range"] == "exercises 0-0/2909"


def test_exercises_filters_match_database(client, session_factory) -> None:
    with session_factory() as session:
        def count_where(*conditions) -> int:
            return int(
                session.scalar(select(func.count()).select_from(Exercise).where(*conditions)) or 0
            )

        chest_total = count_where(Exercise.body_part == "Chest")
        beginner_total = count_where(Exercise.level == "Beginner")
        cardio_total = count_where(Exercise.type == "Cardio")
        combined_total = count_where(
            Exercise.body_part == "Chest",
            Exercise.level == "Beginner",
            Exercise.type == "Strength",
        )

    chest = client.get("/api/exercises", params={"body_part": "Chest", "limit": 100})
    assert chest.status_code == 200
    assert total_from_range(chest.headers["Content-Range"]) == chest_total
    assert all(item["body_part"] == "Chest" for item in chest.json())

    ez_bar = client.get("/api/exercises", params={"equipment": "EZ Curl Bar", "limit": 100})
    assert ez_bar.status_code == 200
    assert total_from_range(ez_bar.headers["Content-Range"]) == 22
    assert all(item["equipment"] == "EZ Curl Bar" for item in ez_bar.json())

    none_equipment = client.get("/api/exercises", params={"equipment": "None", "limit": 100})
    assert none_equipment.status_code == 200
    assert total_from_range(none_equipment.headers["Content-Range"]) == 254

    beginner = client.get("/api/exercises", params={"level": "Beginner", "limit": 100})
    assert beginner.status_code == 200
    assert total_from_range(beginner.headers["Content-Range"]) == beginner_total
    assert all(item["level"] == "Beginner" for item in beginner.json())

    cardio = client.get("/api/exercises", params={"type": "Cardio", "limit": 100})
    assert cardio.status_code == 200
    assert total_from_range(cardio.headers["Content-Range"]) == cardio_total
    assert all(item["type"] == "Cardio" for item in cardio.json())

    combined = client.get(
        "/api/exercises",
        params={"body_part": "Chest", "level": "Beginner", "type": "Strength", "limit": 100},
    )
    assert combined.status_code == 200
    assert total_from_range(combined.headers["Content-Range"]) == combined_total
    assert all(
        item["body_part"] == "Chest"
        and item["level"] == "Beginner"
        and item["type"] == "Strength"
        for item in combined.json()
    )

    unknown = client.get("/api/exercises", params={"body_part": "Back"})
    assert unknown.status_code == 200
    assert unknown.json() == []
    assert unknown.headers["Content-Range"] == "exercises */0"


# ---------------------------------------------------------------------------
# GET /api/exercises/{exerciseId}
# ---------------------------------------------------------------------------


def test_cors_exposes_content_range_for_web_origin(client) -> None:
    response = client.get("/api/exercises", headers={"Origin": "http://localhost:3000"})

    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") == "http://localhost:3000"
    assert "Content-Range" in response.headers.get("access-control-expose-headers", "")


def test_exercise_card_and_not_found(client) -> None:
    first = client.get("/api/exercises", params={"limit": 1}).json()[0]

    card = client.get(f"/api/exercises/{first['id']}")
    assert card.status_code == 200
    assert card.json() == first
    assert set(card.json()) == EXERCISE_KEYS

    missing = client.get("/api/exercises/999999")
    assert missing.status_code == 404
    assert missing.json() == {"detail": "Ресурс не найден"}

    assert client.get("/api/exercises/0").status_code == 422
    assert client.get("/api/exercises/abc").status_code == 422


# ---------------------------------------------------------------------------
# Сквозной сценарий через реальный API
# ---------------------------------------------------------------------------


def test_sprint1_end_to_end_scenario(client, caplog) -> None:
    email = f"e2e-{uuid.uuid4().hex[:10]}@example.com"
    old_password = "OldPassword123!"
    new_password = "NewPassword456!"

    # 1. Регистрация
    registered = client.post(
        "/api/users/register",
        json={"name": "Дарья", "email": email, "password": old_password},
    )
    assert registered.status_code == 201
    user_id = registered.json()["id"]

    # 2. Вход
    logged_in = client.post(
        "/api/users/login",
        data={"username": email, "password": old_password},
    )
    assert logged_in.status_code == 200
    token = logged_in.json()["access_token"]
    assert logged_in.json()["token_type"] == "bearer"
    headers = {"Authorization": f"Bearer {token}"}

    # 3. Профиль me
    me = client.get("/api/users/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["id"] == user_id

    # 4. Обновление профиля
    updated = client.put(
        "/api/users/me/profile",
        headers=headers,
        json={
            "level": "Beginner",
            "equipment": ["Body Only", "Dumbbell"],
            "injuries": ["Spine (Позвоночник)"],
        },
    )
    assert updated.status_code == 200
    assert updated.json()["equipment"] == ["Body Only", "Dumbbell"]
    assert updated.json()["injuries"] == ["Spine (Позвоночник)"]

    # 5. Справочники
    form_data = client.get("/api/workouts/form-data")
    assert form_data.status_code == 200
    assert "Chest" in form_data.json()["muscles"]
    assert "Dumbbell" in form_data.json()["equipment"]

    # 6. Каталог: поиск + фильтры + пагинация
    catalog = client.get(
        "/api/exercises",
        params={
            "q": "press",
            "body_part": "Chest",
            "equipment": "Body Only",
            "level": "Beginner",
            "skip": 0,
            "limit": 10,
        },
    )
    assert catalog.status_code == 200
    assert "Content-Range" in catalog.headers
    items = catalog.json()
    assert isinstance(items, list)

    # Если фильтр слишком узкий для датасета, берём первую карточку из общего списка.
    if items:
        exercise_id = items[0]["id"]
    else:
        exercise_id = client.get("/api/exercises", params={"limit": 1}).json()[0]["id"]

    # 7. Карточка упражнения
    card = client.get(f"/api/exercises/{exercise_id}")
    assert card.status_code == 200
    assert card.json()["id"] == exercise_id

    # 8. Запрос сброса пароля (токен только в серверном логе)
    with caplog.at_level(logging.INFO, logger="app.services.users"):
        reset = client.post("/api/users/password-reset", json={"email": email})
    assert reset.status_code == 202
    match = re.search(r"\(TTL \d+ мин\): (\S+)", caplog.text)
    assert match is not None
    reset_token = match.group(1)
    assert reset_token not in reset.text

    # 9. Подтверждение сброса и вход с новым паролем
    confirm = client.post(
        "/api/users/password-reset/confirm",
        json={"token": reset_token, "new_password": new_password},
    )
    assert confirm.status_code == 200
    assert confirm.json() == {"detail": "Пароль обновлён"}
    assert client.post(
        "/api/users/login", data={"username": email, "password": old_password}
    ).status_code == 401
    new_login = client.post(
        "/api/users/login", data={"username": email, "password": new_password}
    )
    assert new_login.status_code == 200
    assert client.get(
        "/api/users/me",
        headers={"Authorization": f"Bearer {new_login.json()['access_token']}"},
    ).status_code == 200
