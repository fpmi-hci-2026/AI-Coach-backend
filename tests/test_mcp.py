"""Тесты MCP-сервера на PostgreSQL проекта: 4 tools, 3 resources, 3 prompts, аудит."""

from __future__ import annotations

import asyncio
import json
import uuid

import pytest
from sqlalchemy import select

from app.models import AgentAuditLog, Exercise, Feedback, WorkoutItem
from mcp_server import core, server

PASSWORD = "Password123!"


def unique_email(prefix: str = "mcp") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}@example.com"


def register_user(
    client,
    *,
    level: str | None = None,
    equipment: list[str] | None = None,
    injuries: list[str] | None = None,
) -> tuple[int, str, dict[str, str]]:
    email = unique_email()
    response = client.post(
        "/api/users/register",
        json={"name": "MCP Пользователь", "email": email, "password": PASSWORD},
    )
    assert response.status_code == 201, response.text
    user_id = response.json()["id"]
    login = client.post("/api/users/login", data={"username": email, "password": PASSWORD})
    assert login.status_code == 200, login.text
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    if level is not None or equipment is not None or injuries is not None:
        payload: dict = {}
        if level is not None:
            payload["level"] = level
        if equipment is not None:
            payload["equipment"] = equipment
        if injuries is not None:
            payload["injuries"] = injuries
        update = client.put("/api/users/me/profile", headers=headers, json=payload)
        assert update.status_code == 200, update.text
    return user_id, email, headers


# ---------------------------------------------------------------------------
# Resources / core
# ---------------------------------------------------------------------------


def test_profile_resource_no_secrets_and_unknown_user(client, session_factory) -> None:
    user_id, email, _ = register_user(
        client, level="Beginner", equipment=["Body Only", "Dumbbell"], injuries=["Spine (Позвоночник)"]
    )
    with session_factory() as session:
        profile = core.get_user_profile(session, user_id)
        assert profile["id"] == user_id
        assert profile["email"] == email
        assert profile["level"] == "Beginner"
        assert profile["available_equipment"] == ["Body Only", "Dumbbell"]
        assert profile["active_injuries"] == [
            {"name": "Spine (Позвоночник)", "flag": "Spine_Load"}
        ]
        assert "password" not in profile
        assert "password_hash" not in profile

        with pytest.raises(core.DomainError) as ctx:
            core.get_user_profile(session, 99999999)
        assert ctx.value.code == "USER_NOT_FOUND"


def test_safety_guidelines_resource(client, session_factory) -> None:
    with session_factory() as session:
        rules = core.get_safety_guidelines(session)
        matrix = rules["injury_flag_matrix"]
        assert matrix["Spine (Позвоночник)"]["blocked_flag"] == "Spine_Load"
        assert matrix["Knee (Колени)"]["blocked_flag"] == "Knee_Load"
        assert matrix["Shoulder (Плечи)"]["blocked_flag"] == "Overhead_Mvmt"
        assert "prohibited" in matrix["Spine (Позвоночник)"]
        assert "agent_instructions" in rules


def test_recent_sessions_empty_and_after_generation(client, session_factory) -> None:
    user_id, _, _ = register_user(
        client, level="Beginner", equipment=["Body Only"], injuries=["Spine (Позвоночник)"]
    )
    with session_factory() as session:
        assert core.get_recent_sessions(session, user_id) == []
        plan = core.request_safe_workout_plan(
            session, user_id, ["Quadriceps", "Glutes"], 45, actor="mcp-agent"
        )
        sessions = core.get_recent_sessions(session, user_id)
        assert len(sessions) == 1
        assert sessions[0]["workout_id"] == plan["workout_id"]
        assert sessions[0]["duration"] == 45
        assert sessions[0]["muscles"] == ["Quadriceps", "Glutes"]
        assert sessions[0]["items"]
        first_item = sessions[0]["items"][0]
        assert first_item["exercise"]
        assert first_item["rating"] is None
        assert first_item["is_skipped"] is False

        with pytest.raises(core.DomainError) as ctx:
            core.get_recent_sessions(session, 99999999)
        assert ctx.value.code == "USER_NOT_FOUND"


# ---------------------------------------------------------------------------
# Tools / core
# ---------------------------------------------------------------------------


def test_request_safe_workout_plan_safety_and_audit(client, session_factory) -> None:
    user_id, _, _ = register_user(
        client,
        level="Intermediate",
        equipment=["Body Only", "Dumbbell", "Bands"],
        injuries=["Spine (Позвоночник)"],
    )
    with session_factory() as session:
        result = core.request_safe_workout_plan(
            session, user_id, ["Quadriceps", "Glutes"], 45, intensity_preference="moderate"
        )
        assert result["workout_id"] > 0
        assert result["applied_safety_constraints"] == ["Spine (Позвоночник)"]
        assert result["blocked_load_flags"] == ["Spine_Load"]
        assert result["safety"]["safety_guarantee"] == "0% противопоказанных упражнений в плане"
        assert result["plan_summary"]["estimated_duration"] == 45
        assert result["slots"]
        assert result["cooldown"]
        for slot in result["slots"]:
            assert slot["safety_verified"] is True
            assert slot["reason"]
        # Проверяем по БД, что ни одно упражнение плана не имеет Spine_Load=1
        items = list(
            session.scalars(
                select(WorkoutItem).where(
                    WorkoutItem.workout_history_id == result["workout_id"]
                )
            ).all()
        )
        assert len(items) == len(result["slots"]) + len(result["cooldown"])
        for item in items:
            exercise = session.get(Exercise, item.exercise_id)
            assert exercise is not None
            assert exercise.features.get("Spine_Load", 0) == 0

        audits = list(
            session.scalars(
                select(AgentAuditLog)
                .where(AgentAuditLog.action == "request_safe_workout_plan")
                .order_by(AgentAuditLog.id.desc())
            ).all()
        )
        assert audits
        latest = audits[0]
        assert latest.actor == "mcp-agent"
        assert latest.status == "success"
        assert latest.user_id == user_id
        assert latest.payload["duration"] == 45
        assert latest.payload["target_muscles"] == ["Quadriceps", "Glutes"]


def test_request_safe_workout_plan_validation_and_errors(client, session_factory) -> None:
    user_id, _, _ = register_user(client, level="Beginner", equipment=["Body Only"], injuries=[])
    with session_factory() as session:
        with pytest.raises(core.DomainError) as ctx:
            core.request_safe_workout_plan(session, user_id, [], 45)
        assert ctx.value.code == "VALIDATION_ERROR"

        with pytest.raises(core.DomainError) as ctx:
            core.request_safe_workout_plan(session, user_id, ["Chest"], 15)
        assert ctx.value.code == "VALIDATION_ERROR"

        with pytest.raises(core.DomainError) as ctx:
            core.request_safe_workout_plan(session, user_id, ["Chest"], 121)
        assert ctx.value.code == "VALIDATION_ERROR"

        with pytest.raises(core.DomainError) as ctx:
            core.request_safe_workout_plan(session, user_id, ["Chest"] * 9, 45)
        assert ctx.value.code == "VALIDATION_ERROR"

        with pytest.raises(core.DomainError) as ctx:
            core.request_safe_workout_plan(session, user_id, ["UnknownMuscle"], 45)
        assert ctx.value.code == "VALIDATION_ERROR"

        with pytest.raises(core.DomainError) as ctx:
            core.request_safe_workout_plan(session, 99999999, ["Chest"], 45)
        assert ctx.value.code == "USER_NOT_FOUND"

        errors = list(
            session.scalars(
                select(AgentAuditLog).where(
                    AgentAuditLog.action == "request_safe_workout_plan",
                    AgentAuditLog.status == "error",
                )
            ).all()
        )
        assert errors
        assert all(entry.user_id is None or entry.user_id == user_id for entry in errors)


def test_request_safe_workout_plan_no_safe_exercises(client, session_factory) -> None:
    user_id, _, _ = register_user(
        client, level="Beginner", equipment=["Body Only"], injuries=["Spine (Позвоночник)"]
    )
    custom_muscle = f"McpBlocked-{uuid.uuid4().hex[:8]}"
    with session_factory() as session:
        blocked = Exercise(
            title=f"McpBlocked-{custom_muscle}",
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
        with session_factory() as session:
            with pytest.raises(core.DomainError) as ctx:
                core.request_safe_workout_plan(session, user_id, [custom_muscle], 45)
            assert ctx.value.code == "NO_SAFE_EXERCISES"
            audit = session.scalar(
                select(AgentAuditLog)
                .where(AgentAuditLog.action == "request_safe_workout_plan")
                .order_by(AgentAuditLog.id.desc())
            )
            assert audit is not None
            assert audit.status == "error"
    finally:
        with session_factory() as session:
            exercise = session.get(Exercise, exercise_id)
            if exercise is not None:
                session.delete(exercise)
                session.commit()


def test_find_exercise_replacement_and_ownership(client, session_factory) -> None:
    owner_id, _, _ = register_user(
        client,
        level="Beginner",
        equipment=["Body Only", "Dumbbell"],
        injuries=["Spine (Позвоночник)"],
    )
    other_id, _, _ = register_user(client, level="Beginner", equipment=["Body Only"], injuries=[])
    with session_factory() as session:
        plan = core.request_safe_workout_plan(
            session, owner_id, ["Quadriceps", "Glutes"], 45
        )
        item_id = plan["slots"][0]["workout_item_id"]

        replacement = core.find_exercise_replacement(
            session, owner_id, item_id, reason="Дискомфорт в колене"
        )
        assert replacement["workout_item_id"] == item_id
        assert replacement["original_exercise"] == plan["slots"][0]["exercise"]
        assert replacement["replacement_exercise"]["title"] != plan["slots"][0]["exercise"]
        assert replacement["replacement_exercise"]["xai"].startswith("Замена")
        assert "Spine_Load = 0" in replacement["replacement_exercise"]["xai"]

        # Чужой слот → FORBIDDEN + denied в аудите
        with pytest.raises(core.DomainError) as ctx:
            core.find_exercise_replacement(session, other_id, item_id, reason="Чужое")
        assert ctx.value.code == "FORBIDDEN"
        denied = session.scalars(
            select(AgentAuditLog).where(
                AgentAuditLog.action == "find_exercise_replacement",
                AgentAuditLog.status == "denied",
            )
        ).all()
        assert any(entry.user_id == other_id for entry in denied)

        with pytest.raises(core.DomainError) as ctx:
            core.find_exercise_replacement(session, owner_id, 99999999)
        assert ctx.value.code == "WORKOUT_ITEM_NOT_FOUND"

        with pytest.raises(core.DomainError) as ctx:
            core.find_exercise_replacement(session, 99999999, item_id)
        assert ctx.value.code == "USER_NOT_FOUND"


def test_log_coaching_feedback_rules_and_ownership(client, session_factory) -> None:
    owner_id, _, _ = register_user(
        client, level="Beginner", equipment=["Body Only"], injuries=["Spine (Позвоночник)"]
    )
    other_id, _, _ = register_user(client, level="Beginner", equipment=["Body Only"], injuries=[])
    with session_factory() as session:
        plan = core.request_safe_workout_plan(session, owner_id, ["Quadriceps"], 45)
        item_id = plan["slots"][0]["workout_item_id"]

        result = core.log_coaching_feedback(session, owner_id, item_id, 8, comment="Отлично")
        assert result["success"] is True
        assert result["rating"] == 8
        assert result["is_skipped"] is False

        skipped = core.log_coaching_feedback(session, owner_id, item_id, -1)
        assert skipped["is_skipped"] is True

        with session_factory() as fresh:
            feedback = fresh.scalar(
                select(Feedback).where(Feedback.workout_item_id == item_id)
            )
            assert feedback is not None
            assert feedback.rating == -1

        for bad in (0, 11, -2):
            with pytest.raises(core.DomainError) as ctx:
                core.log_coaching_feedback(session, owner_id, item_id, bad)
            assert ctx.value.code == "VALIDATION_ERROR"

        with pytest.raises(core.DomainError) as ctx:
            core.log_coaching_feedback(session, owner_id, item_id, 5, comment="x" * 1001)
        assert ctx.value.code == "VALIDATION_ERROR"

        with pytest.raises(core.DomainError) as ctx:
            core.log_coaching_feedback(session, other_id, item_id, 5)
        assert ctx.value.code == "FORBIDDEN"

        with pytest.raises(core.DomainError) as ctx:
            core.log_coaching_feedback(session, owner_id, 99999999, 5)
        assert ctx.value.code == "WORKOUT_ITEM_NOT_FOUND"

        with pytest.raises(core.DomainError) as ctx:
            core.log_coaching_feedback(session, 99999999, item_id, 5)
        assert ctx.value.code == "USER_NOT_FOUND"


def test_register_injury_constraint(client, session_factory) -> None:
    user_id, _, _ = register_user(client, level="Beginner", equipment=["Body Only"], injuries=[])
    with session_factory() as session:
        result = core.register_injury_constraint(session, user_id, "Knee (Колени)")
        assert result["success"] is True
        assert result["registered_injury"] == "Knee (Колени)"
        assert result["safety_flag"] == "Knee_Load"

        with session_factory() as fresh:
            profile = core.get_user_profile(fresh, user_id)
            assert profile["active_injuries"] == [
                {"name": "Knee (Колени)", "flag": "Knee_Load"}
            ]

        with pytest.raises(core.DomainError) as ctx:
            core.register_injury_constraint(session, user_id, "Knee (Колени)")
        assert ctx.value.code == "INJURY_ALREADY_EXISTS"

        with pytest.raises(core.DomainError) as ctx:
            core.register_injury_constraint(session, user_id, "Несуществующая травма")
        assert ctx.value.code == "UNKNOWN_INJURY"

        with pytest.raises(core.DomainError) as ctx:
            core.register_injury_constraint(session, 99999999, "Knee (Колени)")
        assert ctx.value.code == "USER_NOT_FOUND"

        audits = list(
            session.scalars(
                select(AgentAuditLog).where(
                    AgentAuditLog.action == "register_injury_constraint"
                )
            ).all()
        )
        assert any(entry.status == "success" and entry.user_id == user_id for entry in audits)


# ---------------------------------------------------------------------------
# FastMCP adapters (server.py)
# ---------------------------------------------------------------------------


def test_server_tools_resources_prompts_envelopes(client, session_factory, monkeypatch) -> None:
    monkeypatch.setattr(server, "SessionLocal", session_factory)
    user_id, _, _ = register_user(
        client,
        level="Beginner",
        equipment=["Body Only", "Dumbbell"],
        injuries=["Spine (Позвоночник)"],
    )

    profile_raw = server.resource_user_profile(user_id=user_id)
    profile = json.loads(profile_raw)
    assert profile["name"] == "MCP Пользователь"
    assert "password" not in profile
    assert "password_hash" not in profile

    rules = json.loads(server.resource_safety_guidelines())
    assert "injury_flag_matrix" in rules

    plan_envelope = server.request_safe_workout_plan(
        user_id=user_id, target_muscles=["Quadriceps", "Glutes"], duration=45
    )
    assert plan_envelope["ok"] is True
    assert plan_envelope["data"]["slots"]
    item_id = plan_envelope["data"]["slots"][0]["workout_item_id"]

    history = json.loads(server.resource_recent_sessions(user_id=user_id))
    assert history["user_id"] == user_id
    assert history["recent_workouts"]
    assert history["recent_workouts"][0]["workout_id"] == plan_envelope["data"]["workout_id"]

    replacement = server.find_exercise_replacement(
        user_id=user_id, workout_item_id=item_id, reason="Тест"
    )
    assert replacement["ok"] is True
    assert replacement["data"]["replacement_exercise"]["title"]

    feedback = server.log_coaching_feedback(
        user_id=user_id, workout_item_id=item_id, perceived_effort=7, comment="Нормально"
    )
    assert feedback["ok"] is True
    assert feedback["data"]["rating"] == 7

    injury = server.register_injury_constraint(user_id=user_id, injury_name="Shoulder (Плечи)")
    assert injury["ok"] is True
    assert injury["data"]["safety_flag"] == "Overhead_Mvmt"

    # Ошибки в конверте
    invalid = server.request_safe_workout_plan(
        user_id=user_id, target_muscles=[], duration=45
    )
    assert invalid["ok"] is False
    assert invalid["error"]["code"] == "VALIDATION_ERROR"

    missing_profile = json.loads(server.resource_user_profile(user_id=99999999))
    assert missing_profile["ok"] is False
    assert missing_profile["error"]["code"] == "USER_NOT_FOUND"

    missing_history = json.loads(server.resource_recent_sessions(user_id=99999999))
    assert missing_history["ok"] is False

    prompt = server.workout_consultation(
        user_id=user_id, target_muscles="Ноги", duration=45
    )
    assert f"id={user_id}" in prompt
    assert "Ноги" in prompt
    troubleshooting = server.exercise_troubleshooting(
        user_id=user_id, workout_item_id=item_id, discomfort_description="Боль в колене"
    )
    assert "find_exercise_replacement" in troubleshooting
    debrief = server.post_workout_debrief(
        user_id=user_id, workout_id=plan_envelope["data"]["workout_id"]
    )
    assert "log_coaching_feedback" in debrief

    # Аудит чтения ресурсов
    with session_factory() as session:
        actions = set(
            session.scalars(
                select(AgentAuditLog.action).where(AgentAuditLog.actor == "mcp-agent")
            ).all()
        )
        assert {"read_profile", "read_guidelines", "read_history"} <= actions


def test_fastmcp_registers_primitives() -> None:
    tools = asyncio.run(server.mcp.list_tools())
    tool_names = {tool.name for tool in tools}
    assert tool_names == {
        "request_safe_workout_plan",
        "find_exercise_replacement",
        "log_coaching_feedback",
        "register_injury_constraint",
    }

    prompts = asyncio.run(server.mcp.list_prompts())
    assert {prompt.name for prompt in prompts} == {
        "workout_consultation",
        "exercise_troubleshooting",
        "post_workout_debrief",
    }

    resources = asyncio.run(server.mcp.list_resources())
    assert any(str(resource.uri) == "guidelines://safety-rules" for resource in resources)
    templates = asyncio.run(server.mcp.list_resource_templates())
    template_uris = {template.uriTemplate for template in templates}
    assert "profile://user/{user_id}" in template_uris
    assert "history://user/{user_id}/recent-sessions" in template_uris
