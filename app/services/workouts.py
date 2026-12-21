"""Бизнес-логика тренировок: генерация, детали, история, статистика, feedback, замена."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import (
    DifficultyLevelWord,
    Equipment,
    Exercise,
    Feedback,
    Injury,
    SystemSettings,
    User,
    WorkoutHistory,
    WorkoutItem,
)
from app.schemas.catalog import ExerciseOut
from app.schemas.users import UserLevel
from app.schemas.workouts import (
    SAFETY_GUARANTEE,
    FeedbackCreate,
    FeedbackResult,
    GenerateWorkoutRequest,
    ReplacementResponse,
    ReplaceWorkoutItemRequest,
    SafetySummary,
    WorkoutDetails,
    WorkoutExercise,
    WorkoutHistoryEntry,
    WorkoutHistoryExercise,
    WorkoutItemDetails,
    WorkoutResponse,
    WorkoutStats,
)
from app.services.catalog import CatalogEmptyError
from app.services.recommender import (
    ModelWeights,
    RecommenderSystem,
    SafetyFilter,
    SlotSpec,
    TemplateEngine,
    build_xai,
    equipment_allowed,
)

NOT_FOUND_DETAIL = "Ресурс не найден"
FORBIDDEN_DETAIL = "Доступ запрещён"
FEEDBACK_SAVED_MESSAGE = "Оценка сохранена"
REPLACEMENT_MESSAGE = "Упражнение заменено на безопасный аналог"
NO_REPLACEMENT_MESSAGE = "Нет безопасной альтернативы для замены упражнения"


class WorkoutNotFoundError(LookupError):
    """Тренировка не найдена."""

    def __init__(self) -> None:
        super().__init__(NOT_FOUND_DETAIL)


class WorkoutItemNotFoundError(LookupError):
    """Элемент плана не найден."""

    def __init__(self) -> None:
        super().__init__(NOT_FOUND_DETAIL)


class WorkoutForbiddenError(PermissionError):
    """Тренировка/элемент принадлежит другому пользователю."""

    def __init__(self) -> None:
        super().__init__(FORBIDDEN_DETAIL)


class UnknownGenerateValuesError(ValueError):
    """В запросе генерации/замены переданы значения, которых нет в справочнике."""

    def __init__(self, label: str, unknown: list[str]) -> None:
        self.unknown = unknown
        super().__init__(f"Неизвестные значения {label}: {', '.join(unknown)}")


class NoSafeExercisesError(ValueError):
    """Не удалось подобрать ни одного безопасного упражнения."""

    def __init__(self, message: str | None = None) -> None:
        super().__init__(
            message
            or "Не найдено безопасных упражнений для выбранных мышц с учётом ограничений и инвентаря"
        )


class NoReplacementError(LookupError):
    """Для слота нет безопасной альтернативы."""

    def __init__(self) -> None:
        super().__init__(NO_REPLACEMENT_MESSAGE)


@dataclass
class WorkoutConditions:
    target_muscles: list[str]
    effective_equipment: list[str]
    allowed_equipment: set[str]
    applied_injuries: list[str]
    blocked_flags: list[str]


def _ordered_unique(values: list[str]) -> list[str]:
    result: list[str] = []
    for value in values:
        if value not in result:
            result.append(value)
    return result


def _profile_equipment_names(user: User) -> list[str]:
    return [item.name for item in sorted(user.equipment_items, key=lambda item: item.id)]


def _profile_injury_objects(user: User) -> list[Injury]:
    return sorted(user.injuries, key=lambda item: item.id)


def resolve_conditions(
    session: Session,
    user: User,
    *,
    target_muscles: list[str] | None = None,
    equipment: list[str] | None = None,
    injuries: list[str] | None = None,
) -> WorkoutConditions:
    """Определяет эффективные мышцы, инвентарь и ограничения.

    ``equipment``/``injuries`` = None — берутся из профиля; ``[]`` — только
    Body Only / без ограничений. Неизвестные названия дают
    UnknownGenerateValuesError.
    """
    muscles = list(target_muscles or [])
    if muscles:
        known_muscles = set(session.scalars(select(Exercise.body_part).distinct()).all())
        if not known_muscles:
            raise CatalogEmptyError()
        unknown_muscles = [muscle for muscle in muscles if muscle not in known_muscles]
        if unknown_muscles:
            raise UnknownGenerateValuesError("мышц", unknown_muscles)

    known_equipment = set(session.scalars(select(Equipment.name)).all())
    if equipment is None:
        effective_equipment = _profile_equipment_names(user) or ["Body Only"]
    elif len(equipment) == 0:
        effective_equipment = ["Body Only"]
    else:
        unknown_equipment = [name for name in equipment if name not in known_equipment]
        if unknown_equipment:
            raise UnknownGenerateValuesError("инвентаря", unknown_equipment)
        effective_equipment = _ordered_unique(equipment)
    allowed_equipment = set(effective_equipment) | {"None"}

    if injuries is None:
        injury_objects = _profile_injury_objects(user)
    elif len(injuries) == 0:
        injury_objects = []
    else:
        known_injuries = list(session.scalars(select(Injury).where(Injury.name.in_(injuries))))
        by_name = {item.name: item for item in known_injuries}
        unknown_injuries = [name for name in injuries if name not in by_name]
        if unknown_injuries:
            raise UnknownGenerateValuesError("ограничений", unknown_injuries)
        injury_objects = sorted(by_name.values(), key=lambda item: item.id)

    applied_injuries = [item.name for item in injury_objects]
    blocked_flags = _ordered_unique([item.word for item in injury_objects])
    return WorkoutConditions(
        target_muscles=muscles,
        effective_equipment=effective_equipment,
        allowed_equipment=allowed_equipment,
        applied_injuries=applied_injuries,
        blocked_flags=blocked_flags,
    )


def get_active_weights(session: Session) -> ModelWeights:
    """Читает активный профиль весов из БД (изменения применяются без перезапуска)."""
    settings = session.scalar(
        select(SystemSettings)
        .where(SystemSettings.is_active.is_(True))
        .order_by(SystemSettings.id)
    )
    if settings is None:
        settings = session.scalar(select(SystemSettings).order_by(SystemSettings.id))
    if settings is None:
        return ModelWeights()
    return ModelWeights(
        weight_body=settings.weight_body,
        weight_equip=settings.weight_equip,
        weight_level=settings.weight_level,
    )


def get_difficulty_words(session: Session) -> list[tuple[str, float]]:
    words = session.scalars(select(DifficultyLevelWord).order_by(DifficultyLevelWord.id)).all()
    return [(item.word, item.difficulty_mod) for item in words]


def _make_recommender(session: Session) -> RecommenderSystem:
    return RecommenderSystem(get_active_weights(session), get_difficulty_words(session))


def _safety_summary(conditions: WorkoutConditions, excluded_count: int) -> SafetySummary:
    return SafetySummary(
        applied_injuries=list(conditions.applied_injuries),
        blocked_flags=list(conditions.blocked_flags),
        excluded_count=excluded_count,
        safety_guarantee=SAFETY_GUARANTEE,
    )


def _safety_from_plan_data(plan_data: dict[str, Any] | None) -> SafetySummary:
    raw = (plan_data or {}).get("safety")
    if isinstance(raw, dict):
        try:
            return SafetySummary(
                applied_injuries=list(raw.get("applied_injuries") or []),
                blocked_flags=list(raw.get("blocked_flags") or []),
                excluded_count=int(raw.get("excluded_count") or 0),
                safety_guarantee=str(raw.get("safety_guarantee") or SAFETY_GUARANTEE),
            )
        except (TypeError, ValueError):
            pass
    return SafetySummary(
        applied_injuries=[],
        blocked_flags=[],
        excluded_count=0,
        safety_guarantee=SAFETY_GUARANTEE,
    )


def _workout_exercise(
    exercise: Exercise,
    *,
    workout_item_id: int,
    slot_type: str,
    xai: str,
) -> WorkoutExercise:
    return WorkoutExercise(
        id=exercise.id,
        workout_item_id=workout_item_id,
        title=exercise.title,
        desc=exercise.desc,
        body_part=exercise.body_part,
        equipment=exercise.equipment,
        level=exercise.level,  # type: ignore[arg-type]
        type=exercise.type,
        slot_type=slot_type,
        xai=xai,
        safety_verified=True,
    )


def generate_workout(
    session: Session, user: User, payload: GenerateWorkoutRequest
) -> WorkoutResponse:
    """Генерирует безопасный план, сохраняет тренировку и элементы в одной транзакции."""
    all_exercises = list(session.scalars(select(Exercise).order_by(Exercise.id)).all())
    if not all_exercises:
        raise CatalogEmptyError()

    conditions = resolve_conditions(
        session,
        user,
        target_muscles=payload.target_muscles,
        equipment=payload.equipment,
        injuries=payload.injuries,
    )
    safety_filter = SafetyFilter(conditions.blocked_flags)
    safe_exercises, excluded_count = safety_filter.filter(all_exercises)
    eligible = [
        exercise
        for exercise in safe_exercises
        if equipment_allowed(exercise.equipment, conditions.allowed_equipment)
    ]
    recommender = _make_recommender(session)
    engine = TemplateEngine()
    slots = engine.build_slots(
        conditions.target_muscles, payload.duration, payload.user_level_str
    )

    selected: list[tuple[SlotSpec, Any]] = []
    used_ids: set[int] = set()

    def rank_pool(pool: list[Exercise], slot_kind: str) -> list[Any]:
        return recommender.rank(
            pool,
            target_muscles=conditions.target_muscles,
            user_level=payload.user_level_str,
            available_equipment=conditions.allowed_equipment,
            slot_kind=slot_kind,
        )

    for slot in slots:
        if slot.kind == "cooldown":
            pool = [
                exercise
                for exercise in eligible
                if exercise.id not in used_ids and exercise.type == "Stretching"
            ]
            if not pool:
                continue
            same_muscle = [exercise for exercise in pool if exercise.body_part == slot.body_part]
            if same_muscle:
                pool = same_muscle
            else:
                target_pool = [
                    exercise
                    for exercise in pool
                    if exercise.body_part in conditions.target_muscles
                ]
                if target_pool:
                    pool = target_pool
            best = rank_pool(pool, "cooldown")[0]
            selected.append((slot, best))
            used_ids.add(best.exercise.id)
            continue

        if slot.kind == "warmup":
            pool = [
                exercise
                for exercise in eligible
                if exercise.id not in used_ids
                and exercise.body_part in conditions.target_muscles
            ]
            if not pool:
                continue
            preferred = [
                exercise for exercise in pool if exercise.type in {"Cardio", "Stretching"}
            ]
            if preferred:
                pool = preferred
            best = rank_pool(pool, "warmup")[0]
            selected.append((slot, best))
            used_ids.add(best.exercise.id)
            continue

        def pick(muscle: str) -> Any | None:
            pool = [
                exercise
                for exercise in eligible
                if exercise.id not in used_ids and exercise.body_part == muscle
            ]
            if not pool:
                return None
            want_compound = slot.kind == "compound"
            exact = [
                exercise for exercise in pool if bool(exercise.is_compound) == want_compound
            ]
            if exact:
                pool = exact
            return rank_pool(pool, slot.kind)[0]

        best = pick(slot.body_part)
        if best is None:
            for muscle in conditions.target_muscles:
                if muscle == slot.body_part:
                    continue
                best = pick(muscle)
                if best is not None:
                    break
        if best is None:
            continue
        selected.append((slot, best))
        used_ids.add(best.exercise.id)

    main_selected = [item for item in selected if item[0].kind != "cooldown"]
    if not main_selected:
        raise NoSafeExercisesError()

    covered_muscles = {scored.exercise.body_part for _, scored in main_selected}
    missing_muscles = [
        muscle for muscle in conditions.target_muscles if muscle not in covered_muscles
    ]
    message: str | None = None
    if missing_muscles:
        message = (
            "Не найдено безопасных упражнений для мышц: "
            + ", ".join(missing_muscles)
            + " с учётом ограничений и инвентаря."
        )

    safety = _safety_summary(conditions, excluded_count)
    now = datetime.utcnow()
    plan_data: dict[str, Any] = {
        "duration": payload.duration,
        "target_muscles": list(conditions.target_muscles),
        "user_level_str": payload.user_level_str,
        "equipment": list(conditions.effective_equipment),
        "injuries": list(conditions.applied_injuries),
        "safety": safety.model_dump(),
    }

    try:
        history = WorkoutHistory(user_id=user.id, date=now, plan_data=plan_data)
        session.add(history)
        session.flush()

        created: list[tuple[WorkoutItem, SlotSpec, Any]] = []
        for order, (slot, scored) in enumerate(selected, start=1):
            item = WorkoutItem(
                workout_history_id=history.id,
                exercise_id=scored.exercise.id,
                order=order,
                slot_type=slot.slot_type,
                is_skipped=False,
            )
            session.add(item)
            created.append((item, slot, scored))
        session.flush()

        item_xai: dict[str, str] = {}
        plan_item_ids: list[int] = []
        cooldown_item_ids: list[int] = []
        plan_out: list[WorkoutExercise] = []
        cooldown_out: list[WorkoutExercise] = []
        for item, slot, scored in created:
            is_cooldown = slot.kind == "cooldown"
            xai = build_xai(
                scored.exercise,
                target_muscles=conditions.target_muscles,
                user_level=payload.user_level_str,
                blocked_flags=conditions.blocked_flags,
                slot_kind="cooldown" if is_cooldown else "plan",
                cosine=None if is_cooldown else scored.cosine,
                difficulty=None if is_cooldown else scored.difficulty,
            )
            item_xai[str(item.id)] = xai
            workout_exercise = _workout_exercise(
                scored.exercise,
                workout_item_id=item.id,
                slot_type=slot.slot_type,
                xai=xai,
            )
            if is_cooldown:
                cooldown_item_ids.append(item.id)
                cooldown_out.append(workout_exercise)
            else:
                plan_item_ids.append(item.id)
                plan_out.append(workout_exercise)

        plan_data["item_xai"] = item_xai
        plan_data["plan_item_ids"] = plan_item_ids
        plan_data["cooldown_item_ids"] = cooldown_item_ids
        history.plan_data = plan_data
        session.commit()
    except Exception:
        session.rollback()
        raise

    return WorkoutResponse(
        workout_id=history.id,
        error=False,
        message=message,
        plan=plan_out,
        cooldown=cooldown_out,
        safety=safety,
    )


def _upsert_feedback(
    session: Session,
    *,
    user: User,
    item: WorkoutItem,
    rating: int,
    difficulty: str | None = None,
    comment: str | None = None,
) -> Feedback:
    feedback = session.scalar(
        select(Feedback).where(Feedback.workout_item_id == item.id)
    )
    now = datetime.utcnow()
    if feedback is None:
        feedback = Feedback(
            user_id=user.id,
            workout_item_id=item.id,
            rating=rating,
            perceived_difficulty=difficulty,
            comment=comment,
            timestamp=now,
        )
        session.add(feedback)
    else:
        feedback.user_id = user.id
        feedback.rating = rating
        feedback.perceived_difficulty = difficulty
        feedback.comment = comment
        feedback.timestamp = now
    return feedback


def submit_feedback(session: Session, user: User, payload: FeedbackCreate) -> FeedbackResult:
    """Upsert оценки элемента тренировки; rating=-1 помечает элемент пропущенным."""
    item = session.get(WorkoutItem, payload.workout_item_id)
    if item is None:
        raise WorkoutItemNotFoundError()
    history = session.get(WorkoutHistory, item.workout_history_id)
    if history is None or history.user_id != user.id:
        raise WorkoutForbiddenError()

    _upsert_feedback(
        session,
        user=user,
        item=item,
        rating=payload.rating,
        difficulty=payload.difficulty,
        comment=payload.comment,
    )
    item.is_skipped = payload.rating == -1
    session.commit()
    return FeedbackResult(
        success=True,
        workout_item_id=item.id,
        rating=payload.rating,
        is_skipped=item.is_skipped,
        message=FEEDBACK_SAVED_MESSAGE,
    )


def replace_workout_item(
    session: Session,
    user: User,
    workout_item_id: int,
    payload: ReplaceWorkoutItemRequest | None,
) -> ReplacementResponse:
    """Подбирает безопасный аналог для той же мышцы/слота и обновляет элемент."""
    item = session.get(WorkoutItem, workout_item_id)
    if item is None:
        raise WorkoutItemNotFoundError()
    history = session.get(WorkoutHistory, item.workout_history_id)
    if history is None or history.user_id != user.id:
        raise WorkoutForbiddenError()

    current_exercise = item.exercise or session.get(Exercise, item.exercise_id)
    if current_exercise is None:  # pragma: no cover - защищено FK
        raise WorkoutItemNotFoundError()

    all_exercises = list(session.scalars(select(Exercise).order_by(Exercise.id)).all())
    if not all_exercises:
        raise CatalogEmptyError()

    plan_data = dict(history.plan_data or {})
    target_muscles = list(plan_data.get("target_muscles") or [current_exercise.body_part])
    user_level: UserLevel = plan_data.get("user_level_str") or user.level or "Beginner"  # type: ignore[assignment]
    equipment_override = payload.equipment if payload is not None else None
    injuries_override = payload.injuries if payload is not None else None
    conditions = resolve_conditions(
        session,
        user,
        target_muscles=None,
        equipment=equipment_override,
        injuries=injuries_override,
    )

    safety_filter = SafetyFilter(conditions.blocked_flags)
    _, excluded_count = safety_filter.filter(all_exercises)
    other_used_ids = set(
        session.scalars(
            select(WorkoutItem.exercise_id).where(
                WorkoutItem.workout_history_id == history.id,
                WorkoutItem.id != item.id,
            )
        ).all()
    )
    excluded_ids = other_used_ids | {current_exercise.id}

    is_cooldown = "Cool-down" in item.slot_type or "Растяж" in item.slot_type
    if is_cooldown:
        want_compound = False
    elif "Compound" in item.slot_type:
        want_compound = True
    elif "Isolation" in item.slot_type:
        want_compound = False
    else:
        want_compound = bool(current_exercise.is_compound)

    candidates = [
        exercise
        for exercise in all_exercises
        if exercise.id not in excluded_ids
        and exercise.body_part == current_exercise.body_part
        and safety_filter.is_safe(exercise)
        and equipment_allowed(exercise.equipment, conditions.allowed_equipment)
        and (
            exercise.type == "Stretching"
            if is_cooldown
            else bool(exercise.is_compound) == want_compound
        )
    ]
    if not candidates:
        raise NoReplacementError()

    recommender = _make_recommender(session)
    slot_kind = "cooldown" if is_cooldown else ("compound" if want_compound else "isolation")
    ranked = recommender.rank(
        candidates,
        target_muscles=target_muscles,
        user_level=user_level,
        available_equipment=conditions.allowed_equipment,
        slot_kind=slot_kind,
    )
    best = ranked[0]
    replacement = best.exercise

    item_xai = dict(plan_data.get("item_xai") or {})
    previous_xai = item_xai.get(str(item.id))
    if not previous_xai:
        previous_xai = build_xai(
            current_exercise,
            target_muscles=target_muscles,
            user_level=user_level,
            blocked_flags=conditions.blocked_flags,
            slot_kind="cooldown" if is_cooldown else "plan",
        )
    previous_exercise = _workout_exercise(
        current_exercise,
        workout_item_id=item.id,
        slot_type=item.slot_type,
        xai=previous_xai,
    )

    new_xai = build_xai(
        replacement,
        target_muscles=target_muscles,
        user_level=user_level,
        blocked_flags=conditions.blocked_flags,
        slot_kind="cooldown" if is_cooldown else "plan",
        replaced=not is_cooldown,
    )

    try:
        item.exercise = replacement
        item.exercise_id = replacement.id
        item.is_skipped = False
        _upsert_feedback(
            session,
            user=user,
            item=item,
            rating=-1,
            difficulty=None,
            comment=None,
        )
        item_xai[str(item.id)] = new_xai
        plan_data["item_xai"] = item_xai
        plan_data["safety"] = _safety_summary(conditions, excluded_count).model_dump()
        history.plan_data = plan_data
        session.commit()
    except Exception:
        session.rollback()
        raise

    new_exercise = _workout_exercise(
        replacement,
        workout_item_id=item.id,
        slot_type=item.slot_type,
        xai=new_xai,
    )
    return ReplacementResponse(
        workout_item_id=item.id,
        previous_exercise=previous_exercise,
        exercise=new_exercise,
        message=REPLACEMENT_MESSAGE,
    )


def get_workout_details(session: Session, user: User, workout_id: int) -> WorkoutDetails:
    """Детали плана с XAI, оценками и сводкой безопасности (только владелец)."""
    history = session.get(WorkoutHistory, workout_id)
    if history is None:
        raise WorkoutNotFoundError()
    if history.user_id != user.id:
        raise WorkoutForbiddenError()

    plan_data = dict(history.plan_data or {})
    safety = _safety_from_plan_data(plan_data)
    item_xai = plan_data.get("item_xai") or {}
    target_muscles = list(plan_data.get("target_muscles") or [])
    user_level = plan_data.get("user_level_str") or "Beginner"
    items = list(
        session.scalars(
            select(WorkoutItem)
            .where(WorkoutItem.workout_history_id == history.id)
            .order_by(WorkoutItem.order, WorkoutItem.id)
        ).all()
    )
    out_items: list[WorkoutItemDetails] = []
    for item in items:
        exercise = item.exercise or session.get(Exercise, item.exercise_id)
        if exercise is None:  # pragma: no cover - защищено FK
            continue
        feedback = session.scalar(
            select(Feedback).where(Feedback.workout_item_id == item.id)
        )
        xai = item_xai.get(str(item.id))
        if not xai:
            xai = build_xai(
                exercise,
                target_muscles=target_muscles or [exercise.body_part],
                user_level=user_level,
                blocked_flags=safety.blocked_flags,
                slot_kind="cooldown" if "Cool-down" in item.slot_type else "plan",
            )
        out_items.append(
            WorkoutItemDetails(
                workout_item_id=item.id,
                order=item.order,
                slot_type=item.slot_type,
                is_skipped=bool(item.is_skipped),
                rating=feedback.rating if feedback else None,
                xai=xai,
                exercise=ExerciseOut.model_validate(exercise),
            )
        )
    return WorkoutDetails(
        id=history.id,
        date=history.date,
        plan_data=plan_data,
        safety=safety,
        items=out_items,
    )


def get_workout_history(
    session: Session, user: User, *, skip: int = 0, limit: int = 50
) -> tuple[list[WorkoutHistoryEntry], int]:
    """История тренировок пользователя (новые → старые) с пагинацией."""
    total = (
        session.scalar(
            select(func.count())
            .select_from(WorkoutHistory)
            .where(WorkoutHistory.user_id == user.id)
        )
        or 0
    )
    workouts = list(
        session.scalars(
            select(WorkoutHistory)
            .where(WorkoutHistory.user_id == user.id)
            .order_by(WorkoutHistory.date.desc(), WorkoutHistory.id.desc())
            .offset(skip)
            .limit(limit)
        ).all()
    )
    entries: list[WorkoutHistoryEntry] = []
    for workout in workouts:
        plan_data = dict(workout.plan_data or {})
        items = list(
            session.scalars(
                select(WorkoutItem)
                .where(WorkoutItem.workout_history_id == workout.id)
                .order_by(WorkoutItem.order, WorkoutItem.id)
            ).all()
        )
        exercises: list[WorkoutHistoryExercise] = []
        for item in items:
            exercise = item.exercise or session.get(Exercise, item.exercise_id)
            feedback = session.scalar(
                select(Feedback).where(Feedback.workout_item_id == item.id)
            )
            exercises.append(
                WorkoutHistoryExercise(
                    workout_item_id=item.id,
                    exercise_id=item.exercise_id,
                    title=exercise.title if exercise else "",
                    rating=feedback.rating if feedback else None,
                    skipped=bool(item.is_skipped),
                )
            )
        duration = plan_data.get("duration")
        entries.append(
            WorkoutHistoryEntry(
                id=workout.id,
                date=workout.date,
                duration=duration if isinstance(duration, int) else None,
                muscles=list(plan_data.get("target_muscles") or []),
                level=plan_data.get("user_level_str"),
                exercises_count=len(items),
                exercises=exercises,
            )
        )
    return entries, int(total)


def get_workout_stats(session: Session, user: User, *, period_days: int = 30) -> WorkoutStats:
    """Агрегированная статистика тренировок пользователя за период."""
    since = datetime.utcnow() - timedelta(days=period_days)
    workouts = list(
        session.scalars(
            select(WorkoutHistory).where(
                WorkoutHistory.user_id == user.id,
                WorkoutHistory.date >= since,
            )
        ).all()
    )
    total_workouts = len(workouts)
    total_minutes = 0
    by_muscle: dict[str, int] = {}
    by_level: dict[str, int] = {}
    ratings: list[int] = []
    skipped_count = 0
    replaced_count = 0
    feedback_count = 0

    for workout in workouts:
        plan_data = dict(workout.plan_data or {})
        duration = plan_data.get("duration")
        if isinstance(duration, (int, float)) and not isinstance(duration, bool):
            total_minutes += int(duration)
        for muscle in plan_data.get("target_muscles") or []:
            by_muscle[muscle] = by_muscle.get(muscle, 0) + 1
        level = plan_data.get("user_level_str") or "Unknown"
        by_level[str(level)] = by_level.get(str(level), 0) + 1

        items = list(
            session.scalars(
                select(WorkoutItem).where(WorkoutItem.workout_history_id == workout.id)
            ).all()
        )
        for item in items:
            if item.is_skipped:
                skipped_count += 1
            feedback = session.scalar(
                select(Feedback).where(Feedback.workout_item_id == item.id)
            )
            if feedback is None:
                continue
            feedback_count += 1
            if feedback.rating == -1:
                if not item.is_skipped:
                    replaced_count += 1
            elif 1 <= feedback.rating <= 10:
                ratings.append(feedback.rating)

    avg_rating: float | None = None
    if ratings:
        avg_rating = round(sum(ratings) / len(ratings), 2)
    return WorkoutStats(
        period_days=period_days,
        total_workouts=total_workouts,
        total_minutes=total_minutes,
        avg_rating=avg_rating,
        by_muscle=by_muscle,
        by_level=by_level,
        skipped_count=skipped_count,
        replaced_count=replaced_count,
        feedback_count=feedback_count,
    )
