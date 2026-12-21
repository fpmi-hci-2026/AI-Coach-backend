"""MCP-сервер AI Fitness Coach (FastMCP): 4 Tools, 3 Resources, 3 Prompts.

Работает поверх PostgreSQL проекта через общий сервисный слой backend.
Транспорт: stdio (по умолчанию) или streamable-http (MCP_TRANSPORT=http,
порт по умолчанию 8001, чтобы не конфликтовать с REST API на 8000).
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.db.session import SessionLocal  # noqa: E402
from mcp_server import core  # noqa: E402

ACTOR_NAME = os.environ.get("MCP_ACTOR", "mcp-agent")
MCP_HOST = os.environ.get("MCP_HOST", "127.0.0.1")
MCP_PORT = int(os.environ.get("MCP_PORT", "8001"))

mcp = FastMCP("ai-fitness-coach", host=MCP_HOST, port=MCP_PORT)


# ===========================================================================
# 1. MCP RESOURCES (контекст для агента)
# ===========================================================================


@mcp.resource("profile://user/{user_id}")
def resource_user_profile(user_id: int) -> str:
    """Профиль атлета: уровень, инвентарь и медицинские ограничения (без паролей)."""
    with SessionLocal() as session:
        try:
            data = core.get_user_profile(session, user_id)
            core.log_resource_access(
                session,
                actor=ACTOR_NAME,
                action="read_profile",
                user_id=user_id,
                payload={"user_id": user_id},
            )
            return json.dumps(data, ensure_ascii=False, indent=2)
        except core.DomainError as exc:
            core.log_resource_access(
                session,
                actor=ACTOR_NAME,
                action="read_profile",
                user_id=None,
                payload={"user_id": user_id},
                status="error",
                detail=exc.message,
            )
            return json.dumps(core.error_envelope(exc), ensure_ascii=False)


@mcp.resource("guidelines://safety-rules")
def resource_safety_guidelines() -> str:
    """Биомеханический справочник соответствия травм и запрещённых нагрузок."""
    with SessionLocal() as session:
        data = core.get_safety_guidelines(session)
        core.log_resource_access(
            session,
            actor=ACTOR_NAME,
            action="read_guidelines",
            user_id=None,
            payload={},
        )
        return json.dumps(data, ensure_ascii=False, indent=2)


@mcp.resource("history://user/{user_id}/recent-sessions")
def resource_recent_sessions(user_id: int) -> str:
    """История недавних тренировок с оценками и фактами пропусков."""
    with SessionLocal() as session:
        try:
            data = core.get_recent_sessions(session, user_id, limit=5)
            core.log_resource_access(
                session,
                actor=ACTOR_NAME,
                action="read_history",
                user_id=user_id,
                payload={"user_id": user_id},
            )
            return json.dumps(
                {"user_id": user_id, "recent_workouts": data},
                ensure_ascii=False,
                indent=2,
            )
        except core.DomainError as exc:
            core.log_resource_access(
                session,
                actor=ACTOR_NAME,
                action="read_history",
                user_id=None,
                payload={"user_id": user_id},
                status="error",
                detail=exc.message,
            )
            return json.dumps(core.error_envelope(exc), ensure_ascii=False)


# ===========================================================================
# 2. MCP TOOLS (действия ассистента)
# ===========================================================================


@mcp.tool()
def request_safe_workout_plan(
    user_id: int,
    target_muscles: list[str],
    duration: int,
    intensity_preference: str | None = None,
) -> dict[str, Any]:
    """Запросить генерацию безопасного плана тренировки у математического ядра."""
    with SessionLocal() as session:
        try:
            data = core.request_safe_workout_plan(
                session,
                user_id,
                target_muscles,
                duration,
                intensity_preference,
                actor=ACTOR_NAME,
            )
            return {"ok": True, "data": data}
        except core.DomainError as exc:
            return core.error_envelope(exc)


@mcp.tool()
def find_exercise_replacement(
    user_id: int,
    workout_item_id: int,
    reason: str | None = None,
) -> dict[str, Any]:
    """Подобрать безопасное альтернативное упражнение при боли или отсутствии инвентаря."""
    with SessionLocal() as session:
        try:
            data = core.find_exercise_replacement(
                session, user_id, workout_item_id, reason, actor=ACTOR_NAME
            )
            return {"ok": True, "data": data}
        except core.DomainError as exc:
            return core.error_envelope(exc)


@mcp.tool()
def log_coaching_feedback(
    user_id: int,
    workout_item_id: int,
    perceived_effort: int,
    comment: str | None = None,
) -> dict[str, Any]:
    """Зафиксировать субъективную оценку нагрузки по шкале RPE (1–10) или пропуск (-1)."""
    with SessionLocal() as session:
        try:
            data = core.log_coaching_feedback(
                session, user_id, workout_item_id, perceived_effort, comment, actor=ACTOR_NAME
            )
            return {"ok": True, "data": data}
        except core.DomainError as exc:
            return core.error_envelope(exc)


@mcp.tool()
def register_injury_constraint(
    user_id: int,
    injury_name: str,
) -> dict[str, Any]:
    """Зарегистрировать новое медицинское ограничение (травму) со слов пользователя."""
    with SessionLocal() as session:
        try:
            data = core.register_injury_constraint(
                session, user_id, injury_name, actor=ACTOR_NAME
            )
            return {"ok": True, "data": data}
        except core.DomainError as exc:
            return core.error_envelope(exc)


# ===========================================================================
# 3. MCP PROMPTS (сценарии коучинга)
# ===========================================================================


@mcp.prompt()
def workout_consultation(user_id: int, target_muscles: str, duration: int) -> str:
    """Сценарий предтренировочного брифинга и безопасной генерации."""
    return f"""
Вы — профессиональный AI-тренер. Ваша задача — провести консультацию и составить план.
Пользователь: id={user_id}. Желаемые мышцы: {target_muscles}. Время: {duration} мин.

Инструкция:
1. Прочитайте ресурс profile://user/{user_id} и сверьте ограничения с guidelines://safety-rules.
2. Вызовите инструмент request_safe_workout_plan.
3. Презентуйте план пользователю. Обязательно объясните, какие упражнения были исключены ради безопасности спины/суставов.
    """.strip()


@mcp.prompt()
def exercise_troubleshooting(user_id: int, workout_item_id: int, discomfort_description: str) -> str:
    """Сценарий адаптации упражнения при возникновении дискомфорта или боли."""
    return f"""
Пользователь id={user_id} жалуется на дискомфорт при выполнении слота {workout_item_id}:
Жалоба: "{discomfort_description}".

Инструкция:
1. Успокойте пользователя и порекомендуйте немедленно прекратить подход через боль.
2. Вызовите find_exercise_replacement(user_id={user_id}, workout_item_id={workout_item_id}, reason="{discomfort_description}").
3. Объясните технику предложенного альтернативного упражнения.
    """.strip()


@mcp.prompt()
def post_workout_debrief(user_id: int, workout_id: int) -> str:
    """Сценарий опроса после тренировки и фиксации усталости."""
    return f"""
Проведите краткий опрос пользователя id={user_id} по завершённой тренировке {workout_id}.
Спросите:
1. Насколько тяжело дались подходы по шкале от 1 до 10?
2. Были ли боли или дискомфорт в суставах?
После ответа вызовите log_coaching_feedback для сохранения данных.
    """.strip()


def main() -> None:
    transport = os.environ.get("MCP_TRANSPORT", "stdio").lower()
    if transport in {"http", "streamable-http", "streamable_http"}:
        import uvicorn

        app = mcp.streamable_http_app()
        uvicorn.run(app, host=MCP_HOST, port=MCP_PORT)
    else:
        mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
