"""Бизнес-ядро MCP-сервера AI Coach поверх PostgreSQL и сервисов backend.

Не зависит от FastMCP: функции принимают SQLAlchemy Session и могут
тестироваться напрямую. Все действия пишутся в agent_audit_log с маскированием
секретов (через app.services.audit).
"""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError as PydanticValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Injury, User, WorkoutHistory, WorkoutItem
from app.schemas.workouts import FeedbackCreate, GenerateWorkoutRequest
from app.services.audit import log_audit
from app.services.catalog import CatalogEmptyError
from app.services.workouts import (
    NoReplacementError,
    NoSafeExercisesError,
    UnknownGenerateValuesError,
    WorkoutForbiddenError,
    WorkoutItemNotFoundError,
    generate_workout,
    replace_workout_item,
    submit_feedback,
)


class DomainError(Exception):
    """Исключение предметной области с машиночитаемым кодом ошибки."""

    def __init__(
        self, code: str, message: str, details: dict[str, Any] | None = None
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}


def error_envelope(exc: DomainError) -> dict[str, Any]:
    return {
        "ok": False,
        "error": {"code": exc.code, "message": exc.message, "details": exc.details},
    }


SAFETY_TEXT: dict[str, dict[str, str]] = {
    "Spine (Позвоночник)": {
        "prohibited": "Осевая нагрузка, становые тяги, приседания со штангой, армейский жим стоя",
        "recommended": "Упражнения с упором грудью, движения с собственным весом на полу",
    },
    "Knee (Колени)": {
        "prohibited": "Глубокие выпады, прыжки, разгибания ног в тренажере с большим весом",
        "recommended": "Ягодичный мост, румынская тяга с легким весом, планка",
    },
    "Shoulder (Плечи)": {
        "prohibited": "Жимы над головой, тяга штанги к подбородку, глубокие отжимания на брусьях",
        "recommended": "Разведения в наклоне, подтягивания нейтральным хватом, жим на горизонтальной скамье",
    },
}


def _audit(
    session: Session,
    *,
    actor: str,
    action: str,
    user_id: int | None,
    payload: dict[str, Any],
    status: str = "success",
    detail: str | None = None,
) -> None:
    """Пишет запись аудита; ошибка аудита не должна ломать ответ инструмента."""
    try:
        log_audit(
            session,
            actor=actor,
            action=action,
            user_id=user_id,
            payload=payload,
            status=status,
            detail=detail,
        )
    except Exception:  # pragma: no cover - защита от сбоя журнала
        session.rollback()


def log_resource_access(
    session: Session,
    *,
    actor: str,
    action: str,
    user_id: int | None,
    payload: dict[str, Any] | None = None,
    status: str = "success",
    detail: str | None = None,
) -> None:
    _audit(
        session,
        actor=actor,
        action=action,
        user_id=user_id,
        payload=payload or {},
        status=status,
        detail=detail,
    )


def _get_user(session: Session, user_id: int) -> User:
    user = session.get(User, user_id)
    if user is None:
        raise DomainError("USER_NOT_FOUND", f"Пользователь с id={user_id} не найден.")
    return user


def _user_exists(session: Session, user_id: int) -> bool:
    return session.get(User, user_id) is not None


# ---------------------------------------------------------------------------
# Resources (чтение контекста)
# ---------------------------------------------------------------------------


def get_user_profile(session: Session, user_id: int) -> dict[str, Any]:
    """Профиль пользователя без пароля/хешей: уровень, инвентарь, ограничения."""
    user = _get_user(session, user_id)
    equipment = [
        item.name for item in sorted(user.equipment_items, key=lambda item: item.id)
    ] or ["Body Only"]
    injuries = [
        {"name": item.name, "flag": item.word}
        for item in sorted(user.injuries, key=lambda item: item.id)
    ]
    return {
        "id": user.id,
        "name": user.name,
        "email": user.email,
        "role": user.role,
        "level": user.level or "Beginner",
        "available_equipment": equipment,
        "active_injuries": injuries,
    }


def get_safety_guidelines(session: Session) -> dict[str, Any]:
    """Справочник биомеханических правил (формируется из справочника injuries БД)."""
    injuries = list(session.scalars(select(Injury).order_by(Injury.id)).all())
    matrix: dict[str, dict[str, str]] = {}
    for injury in injuries:
        extra = SAFETY_TEXT.get(injury.name, {})
        matrix[injury.name] = {
            "blocked_flag": injury.word,
            "prohibited": extra.get(
                "prohibited",
                f"Упражнения с активным флагом {injury.word}",
            ),
            "recommended": extra.get(
                "recommended",
                "Упражнения, у которых флаг ограничения равен 0",
            ),
        }
    return {
        "rules_version": "1.0",
        "description": "Медицинские правила исключения нагрузок по биомеханическим флагам",
        "injury_flag_matrix": matrix,
        "agent_instructions": (
            "1. Никогда не отменяйте ограничения пользователя. "
            "2. При жалобах на боль сразу предлагайте замену упражнения. "
            "3. Не ставьте медицинских диагнозов."
        ),
    }


def get_recent_sessions(
    session: Session, user_id: int, limit: int = 5
) -> list[dict[str, Any]]:
    """Последние тренировки пользователя с оценками, пропусками и комментариями."""
    _get_user(session, user_id)
    limit = max(1, min(int(limit), 20))
    workouts = list(
        session.scalars(
            select(WorkoutHistory)
            .where(WorkoutHistory.user_id == user_id)
            .order_by(WorkoutHistory.date.desc(), WorkoutHistory.id.desc())
            .limit(limit)
        ).all()
    )
    results: list[dict[str, Any]] = []
    for workout in workouts:
        plan_data = dict(workout.plan_data or {})
        items = list(
            session.scalars(
                select(WorkoutItem)
                .where(WorkoutItem.workout_history_id == workout.id)
                .order_by(WorkoutItem.order, WorkoutItem.id)
            ).all()
        )
        item_rows: list[dict[str, Any]] = []
        for item in items:
            feedback = item.feedback
            exercise = item.exercise
            item_rows.append(
                {
                    "workout_item_id": item.id,
                    "order": item.order,
                    "slot_type": item.slot_type,
                    "exercise": exercise.title if exercise else "",
                    "is_skipped": bool(item.is_skipped),
                    "rating": feedback.rating if feedback else None,
                    "comment": feedback.comment if feedback else None,
                }
            )
        results.append(
            {
                "workout_id": workout.id,
                "date": workout.date.isoformat() if workout.date else None,
                "duration": plan_data.get("duration"),
                "muscles": list(plan_data.get("target_muscles") or []),
                "items": item_rows,
            }
        )
    return results


# ---------------------------------------------------------------------------
# Tools (действия агента)
# ---------------------------------------------------------------------------


def request_safe_workout_plan(
    session: Session,
    user_id: int,
    target_muscles: list[str],
    duration: int,
    intensity_preference: str | None = None,
    actor: str = "mcp-agent",
) -> dict[str, Any]:
    """Детерминированная генерация безопасного плана через общее ядро backend."""
    action = "request_safe_workout_plan"
    payload: dict[str, Any] = {
        "user_id": user_id,
        "target_muscles": list(target_muscles or []),
        "duration": duration,
        "intensity": intensity_preference,
    }
    try:
        if not target_muscles:
            raise DomainError("VALIDATION_ERROR", "Список целевых мышц не может быть пустым.")
        if len(target_muscles) > 8:
            raise DomainError("VALIDATION_ERROR", "Можно выбрать не более 8 целевых мышц.")
        if isinstance(duration, bool) or not isinstance(duration, int) or not (30 <= duration <= 120):
            raise DomainError(
                "VALIDATION_ERROR",
                "Длительность тренировки должна составлять от 30 до 120 минут.",
            )
        user = _get_user(session, user_id)
        level = user.level or "Beginner"
        request = GenerateWorkoutRequest(
            target_muscles=list(target_muscles),
            duration=duration,
            user_level_str=level,
        )
        response = generate_workout(session, user, request)
        result = {
            "workout_id": response.workout_id,
            "user": user.name,
            "applied_safety_constraints": response.safety.applied_injuries,
            "blocked_load_flags": response.safety.blocked_flags,
            "safety": response.safety.model_dump(),
            "plan_summary": {
                "total_slots": len(response.plan) + len(response.cooldown),
                "estimated_duration": duration,
            },
            "slots": [
                {
                    "workout_item_id": item.workout_item_id,
                    "order": index,
                    "type": item.slot_type,
                    "exercise": item.title,
                    "body_part": item.body_part,
                    "equipment": item.equipment,
                    "safety_verified": item.safety_verified,
                    "reason": item.xai,
                }
                for index, item in enumerate(response.plan, start=1)
            ],
            "cooldown": [
                {
                    "workout_item_id": item.workout_item_id,
                    "order": len(response.plan) + index,
                    "exercise": item.title,
                    "type": item.type,
                    "slot_type": item.slot_type,
                    "reason": item.xai,
                }
                for index, item in enumerate(response.cooldown, start=1)
            ],
            "message": response.message,
        }
        _audit(session, actor=actor, action=action, user_id=user.id, payload=payload)
        return result
    except DomainError as exc:
        session.rollback()
        _audit(
            session,
            actor=actor,
            action=action,
            user_id=user_id if _user_exists(session, user_id) else None,
            payload=payload,
            status="denied" if exc.code == "FORBIDDEN" else "error",
            detail=exc.message,
        )
        raise
    except UnknownGenerateValuesError as exc:
        session.rollback()
        _audit(
            session,
            actor=actor,
            action=action,
            user_id=user_id if _user_exists(session, user_id) else None,
            payload=payload,
            status="error",
            detail=str(exc),
        )
        raise DomainError("VALIDATION_ERROR", str(exc), {"unknown": exc.unknown}) from exc
    except NoSafeExercisesError as exc:
        session.rollback()
        _audit(
            session,
            actor=actor,
            action=action,
            user_id=user_id if _user_exists(session, user_id) else None,
            payload=payload,
            status="error",
            detail=str(exc),
        )
        raise DomainError(
            "NO_SAFE_EXERCISES",
            str(exc),
            {"hint": "Ослабьте ограничения или выберите другую группу мышц."},
        ) from exc
    except CatalogEmptyError as exc:
        session.rollback()
        raise DomainError("DB_EMPTY", "База упражнений пуста.") from exc
    except PydanticValidationError as exc:
        session.rollback()
        message = "; ".join(str(error.get("msg", "")) for error in exc.errors())
        raise DomainError("VALIDATION_ERROR", message) from exc


def find_exercise_replacement(
    session: Session,
    user_id: int,
    workout_item_id: int,
    reason: str | None = None,
    actor: str = "mcp-agent",
) -> dict[str, Any]:
    """Подбирает безопасную замену для слота (через общее ядро backend)."""
    action = "find_exercise_replacement"
    payload: dict[str, Any] = {
        "user_id": user_id,
        "workout_item_id": workout_item_id,
        "reason": reason,
    }
    user: User | None = None
    try:
        user = _get_user(session, user_id)
        item = session.get(WorkoutItem, workout_item_id)
        if item is None:
            raise DomainError(
                "WORKOUT_ITEM_NOT_FOUND",
                f"Элемент плана с id={workout_item_id} не найден.",
            )
        history = session.get(WorkoutHistory, item.workout_history_id)
        if history is None or history.user_id != user_id:
            raise DomainError(
                "FORBIDDEN", "Запрещено изменять тренировку другого пользователя."
            )
        response = replace_workout_item(session, user, workout_item_id, None)
        result = {
            "workout_item_id": response.workout_item_id,
            "original_exercise": response.previous_exercise.title,
            "replacement_exercise": {
                "id": response.exercise.id,
                "title": response.exercise.title,
                "equipment": response.exercise.equipment,
                "body_part": response.exercise.body_part,
                "xai": response.exercise.xai,
            },
            "safety_note": (
                "Упражнение заменено с сохранением целевой мышечной группы "
                "и ограничений здоровья."
            ),
        }
        _audit(session, actor=actor, action=action, user_id=user.id, payload=payload)
        return result
    except DomainError as exc:
        session.rollback()
        _audit(
            session,
            actor=actor,
            action=action,
            user_id=user_id if _user_exists(session, user_id) else None,
            payload=payload,
            status="denied" if exc.code == "FORBIDDEN" else "error",
            detail=exc.message,
        )
        raise
    except WorkoutForbiddenError as exc:
        session.rollback()
        _audit(
            session,
            actor=actor,
            action=action,
            user_id=user_id if _user_exists(session, user_id) else None,
            payload=payload,
            status="denied",
            detail="Чужой слот",
        )
        raise DomainError(
            "FORBIDDEN", "Запрещено изменять тренировку другого пользователя."
        ) from exc
    except WorkoutItemNotFoundError as exc:
        session.rollback()
        _audit(
            session,
            actor=actor,
            action=action,
            user_id=user_id if _user_exists(session, user_id) else None,
            payload=payload,
            status="error",
            detail=str(exc),
        )
        raise DomainError(
            "WORKOUT_ITEM_NOT_FOUND", f"Элемент плана с id={workout_item_id} не найден."
        ) from exc
    except NoReplacementError as exc:
        session.rollback()
        _audit(
            session,
            actor=actor,
            action=action,
            user_id=user_id if _user_exists(session, user_id) else None,
            payload=payload,
            status="error",
            detail=str(exc),
        )
        raise DomainError(
            "NO_SAFE_EXERCISES",
            f"Нет безопасных альтернатив для элемента {workout_item_id}.",
        ) from exc


def log_coaching_feedback(
    session: Session,
    user_id: int,
    workout_item_id: int,
    perceived_effort: int,
    comment: str | None = None,
    actor: str = "mcp-agent",
) -> dict[str, Any]:
    """Сохраняет оценку RPE 1–10 или пропуск -1 через общий сервис feedback."""
    action = "log_coaching_feedback"
    payload: dict[str, Any] = {
        "user_id": user_id,
        "workout_item_id": workout_item_id,
        "rating": perceived_effort,
        "comment": comment,
    }
    try:
        if isinstance(perceived_effort, bool) or not isinstance(perceived_effort, int):
            raise DomainError(
                "VALIDATION_ERROR",
                "Оценка effort должна быть целым числом от 1 до 10 (или -1 для пропуска).",
            )
        if perceived_effort != -1 and not (1 <= perceived_effort <= 10):
            raise DomainError(
                "VALIDATION_ERROR",
                "Оценка effort должна быть от 1 до 10 (или -1 для пропуска).",
            )
        user = _get_user(session, user_id)
        item = session.get(WorkoutItem, workout_item_id)
        if item is None:
            raise DomainError(
                "WORKOUT_ITEM_NOT_FOUND", f"Элемент с id={workout_item_id} не найден."
            )
        history = session.get(WorkoutHistory, item.workout_history_id)
        if history is None or history.user_id != user_id:
            raise DomainError("FORBIDDEN", "Нельзя оценивать чужую тренировку.")
        try:
            data = FeedbackCreate(
                workout_item_id=workout_item_id,
                rating=perceived_effort,
                comment=comment,
            )
        except PydanticValidationError as exc:
            message = "; ".join(str(error.get("msg", "")) for error in exc.errors())
            raise DomainError("VALIDATION_ERROR", message) from exc
        response = submit_feedback(session, user, data)
        result = {
            "success": response.success,
            "workout_item_id": response.workout_item_id,
            "rating": response.rating,
            "is_skipped": response.is_skipped,
            "message": response.message,
        }
        _audit(session, actor=actor, action=action, user_id=user.id, payload=payload)
        return result
    except DomainError as exc:
        session.rollback()
        _audit(
            session,
            actor=actor,
            action=action,
            user_id=user_id if _user_exists(session, user_id) else None,
            payload=payload,
            status="denied" if exc.code == "FORBIDDEN" else "error",
            detail=exc.message,
        )
        raise
    except WorkoutForbiddenError as exc:
        session.rollback()
        _audit(
            session,
            actor=actor,
            action=action,
            user_id=user_id if _user_exists(session, user_id) else None,
            payload=payload,
            status="denied",
            detail="Чужой слот",
        )
        raise DomainError("FORBIDDEN", "Нельзя оценивать чужую тренировку.") from exc
    except WorkoutItemNotFoundError as exc:
        session.rollback()
        _audit(
            session,
            actor=actor,
            action=action,
            user_id=user_id if _user_exists(session, user_id) else None,
            payload=payload,
            status="error",
            detail=str(exc),
        )
        raise DomainError(
            "WORKOUT_ITEM_NOT_FOUND", f"Элемент с id={workout_item_id} не найден."
        ) from exc


def register_injury_constraint(
    session: Session,
    user_id: int,
    injury_name: str,
    actor: str = "mcp-agent",
) -> dict[str, Any]:
    """Добавляет медицинское ограничение в профиль пользователя."""
    action = "register_injury_constraint"
    payload: dict[str, Any] = {"user_id": user_id, "injury_name": injury_name}
    try:
        user = _get_user(session, user_id)
        injury = session.scalar(select(Injury).where(Injury.name == injury_name))
        if injury is None:
            raise DomainError(
                "UNKNOWN_INJURY",
                f"Ограничение '{injury_name}' отсутствует в медицинском классификаторе.",
            )
        if any(item.id == injury.id for item in user.injuries):
            raise DomainError(
                "INJURY_ALREADY_EXISTS",
                f"Ограничение '{injury_name}' уже привязано к профилю.",
            )
        user.injuries = [*user.injuries, injury]
        session.commit()
        result = {
            "success": True,
            "user_id": user_id,
            "registered_injury": injury.name,
            "safety_flag": injury.word,
            "note": (
                "Ограничение активно. Все последующие планы будут исключать "
                "нагрузку по данному флагу."
            ),
        }
        _audit(session, actor=actor, action=action, user_id=user_id, payload=payload)
        return result
    except DomainError as exc:
        session.rollback()
        _audit(
            session,
            actor=actor,
            action=action,
            user_id=user_id if _user_exists(session, user_id) else None,
            payload=payload,
            status="error",
            detail=exc.message,
        )
        raise
