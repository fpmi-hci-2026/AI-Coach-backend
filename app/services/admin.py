"""Бизнес-логика администрирования: справочники, веса, пользователи, аудит, статистика."""

from __future__ import annotations

from typing import TypeVar

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import (
    AgentAuditLog,
    DifficultyLevelWord,
    Equipment,
    Exercise,
    Feedback,
    Injury,
    SystemSettings,
    User,
    UserEquipment,
    WorkoutHistory,
)
from app.schemas.admin import (
    AdminStats,
    DeletedResponse,
    DifficultyWordInput,
    EquipmentInput,
    InjuryInput,
    SystemSettingsInput,
)
from app.services.audit import log_audit

T = TypeVar("T")


class AdminNotFoundError(LookupError):
    """Запись справочника/пользователь не найдены."""

    def __init__(self) -> None:
        super().__init__("Ресурс не найден")


class AdminConflictError(ValueError):
    """Конфликт состояния: дубликат, нарушение инварианта, ссылочная целостность."""


def admin_actor(admin: User) -> str:
    return f"admin:{admin.email}"


def _paginate(session: Session, model: type[T], skip: int, limit: int) -> tuple[list[T], int]:
    total = session.scalar(select(func.count()).select_from(model)) or 0
    items = list(
        session.scalars(select(model).order_by(model.id).offset(skip).limit(limit)).all()
    )
    return items, int(total)


# ---------------------------------------------------------------------------
# Ограничения (injuries)
# ---------------------------------------------------------------------------


def list_injuries(session: Session, *, skip: int = 0, limit: int = 50) -> tuple[list[Injury], int]:
    return _paginate(session, Injury, skip, limit)


def get_injury(session: Session, injury_id: int) -> Injury:
    injury = session.get(Injury, injury_id)
    if injury is None:
        raise AdminNotFoundError()
    return injury


def create_injury(session: Session, admin: User, data: InjuryInput) -> Injury:
    if session.scalar(select(Injury).where(Injury.name == data.name)) is not None:
        raise AdminConflictError("Ограничение с таким названием уже существует")
    injury = Injury(name=data.name, word=data.word)
    session.add(injury)
    try:
        session.flush()
        log_audit(
            session,
            actor=admin_actor(admin),
            action="create_injury",
            user_id=admin.id,
            payload={"id": injury.id, "name": injury.name, "word": injury.word},
            commit=False,
        )
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise AdminConflictError("Ограничение с таким названием уже существует") from exc
    session.refresh(injury)
    return injury


def update_injury(session: Session, admin: User, injury_id: int, data: InjuryInput) -> Injury:
    injury = get_injury(session, injury_id)
    duplicate = session.scalar(
        select(Injury).where(Injury.name == data.name, Injury.id != injury_id)
    )
    if duplicate is not None:
        raise AdminConflictError("Ограничение с таким названием уже существует")
    injury.name = data.name
    injury.word = data.word
    try:
        log_audit(
            session,
            actor=admin_actor(admin),
            action="update_injury",
            user_id=admin.id,
            payload={"id": injury.id, "name": injury.name, "word": injury.word},
            commit=False,
        )
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise AdminConflictError("Ограничение с таким названием уже существует") from exc
    session.refresh(injury)
    return injury


def delete_injury(session: Session, admin: User, injury_id: int) -> DeletedResponse:
    injury = get_injury(session, injury_id)
    name = injury.name
    session.delete(injury)
    log_audit(
        session,
        actor=admin_actor(admin),
        action="delete_injury",
        user_id=admin.id,
        payload={"id": injury_id, "name": name},
        commit=False,
    )
    session.commit()
    return DeletedResponse(id=injury_id)


# ---------------------------------------------------------------------------
# Слова сложности (difficulty-words)
# ---------------------------------------------------------------------------


def list_difficulty_words(
    session: Session, *, skip: int = 0, limit: int = 50
) -> tuple[list[DifficultyLevelWord], int]:
    return _paginate(session, DifficultyLevelWord, skip, limit)


def get_difficulty_word(session: Session, word_id: int) -> DifficultyLevelWord:
    word = session.get(DifficultyLevelWord, word_id)
    if word is None:
        raise AdminNotFoundError()
    return word


def create_difficulty_word(
    session: Session, admin: User, data: DifficultyWordInput
) -> DifficultyLevelWord:
    if session.scalar(
        select(DifficultyLevelWord).where(DifficultyLevelWord.word == data.word)
    ) is not None:
        raise AdminConflictError("Слово с таким значением уже существует")
    word = DifficultyLevelWord(word=data.word, difficulty_mod=data.difficulty_mod)
    session.add(word)
    try:
        session.flush()
        log_audit(
            session,
            actor=admin_actor(admin),
            action="create_difficulty_word",
            user_id=admin.id,
            payload={"id": word.id, "word": word.word, "difficulty_mod": word.difficulty_mod},
            commit=False,
        )
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise AdminConflictError("Слово с таким значением уже существует") from exc
    session.refresh(word)
    return word


def update_difficulty_word(
    session: Session, admin: User, word_id: int, data: DifficultyWordInput
) -> DifficultyLevelWord:
    word = get_difficulty_word(session, word_id)
    duplicate = session.scalar(
        select(DifficultyLevelWord).where(
            DifficultyLevelWord.word == data.word, DifficultyLevelWord.id != word_id
        )
    )
    if duplicate is not None:
        raise AdminConflictError("Слово с таким значением уже существует")
    word.word = data.word
    word.difficulty_mod = data.difficulty_mod
    try:
        log_audit(
            session,
            actor=admin_actor(admin),
            action="update_difficulty_word",
            user_id=admin.id,
            payload={"id": word.id, "word": word.word, "difficulty_mod": word.difficulty_mod},
            commit=False,
        )
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise AdminConflictError("Слово с таким значением уже существует") from exc
    session.refresh(word)
    return word


def delete_difficulty_word(session: Session, admin: User, word_id: int) -> DeletedResponse:
    word = get_difficulty_word(session, word_id)
    value = word.word
    session.delete(word)
    log_audit(
        session,
        actor=admin_actor(admin),
        action="delete_difficulty_word",
        user_id=admin.id,
        payload={"id": word_id, "word": value},
        commit=False,
    )
    session.commit()
    return DeletedResponse(id=word_id)


# ---------------------------------------------------------------------------
# Инвентарь (equipment)
# ---------------------------------------------------------------------------


def list_equipment(
    session: Session, *, skip: int = 0, limit: int = 50
) -> tuple[list[Equipment], int]:
    return _paginate(session, Equipment, skip, limit)


def get_equipment(session: Session, equipment_id: int) -> Equipment:
    equipment = session.get(Equipment, equipment_id)
    if equipment is None:
        raise AdminNotFoundError()
    return equipment


def create_equipment(session: Session, admin: User, data: EquipmentInput) -> Equipment:
    if session.scalar(select(Equipment).where(Equipment.name == data.name)) is not None:
        raise AdminConflictError("Инвентарь с таким названием уже существует")
    equipment = Equipment(name=data.name, word=data.word)
    session.add(equipment)
    try:
        session.flush()
        log_audit(
            session,
            actor=admin_actor(admin),
            action="create_equipment",
            user_id=admin.id,
            payload={"id": equipment.id, "name": equipment.name, "word": equipment.word},
            commit=False,
        )
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise AdminConflictError("Инвентарь с таким названием уже существует") from exc
    session.refresh(equipment)
    return equipment


def update_equipment(
    session: Session, admin: User, equipment_id: int, data: EquipmentInput
) -> Equipment:
    equipment = get_equipment(session, equipment_id)
    duplicate = session.scalar(
        select(Equipment).where(Equipment.name == data.name, Equipment.id != equipment_id)
    )
    if duplicate is not None:
        raise AdminConflictError("Инвентарь с таким названием уже существует")
    equipment.name = data.name
    equipment.word = data.word
    try:
        log_audit(
            session,
            actor=admin_actor(admin),
            action="update_equipment",
            user_id=admin.id,
            payload={"id": equipment.id, "name": equipment.name, "word": equipment.word},
            commit=False,
        )
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise AdminConflictError("Инвентарь с таким названием уже существует") from exc
    session.refresh(equipment)
    return equipment


def delete_equipment(session: Session, admin: User, equipment_id: int) -> DeletedResponse:
    equipment = get_equipment(session, equipment_id)
    name = equipment.name
    used_in_exercises = session.scalar(
        select(func.count()).select_from(Exercise).where(Exercise.equipment == name)
    )
    if used_in_exercises:
        raise AdminConflictError(
            "Инвентарь используется в упражнениях каталога и не может быть удалён"
        )
    used_in_profiles = session.scalar(
        select(func.count())
        .select_from(UserEquipment)
        .where(UserEquipment.equipment_id == equipment_id)
    )
    if used_in_profiles:
        raise AdminConflictError("Инвентарь указан в профилях пользователей и не может быть удалён")
    session.delete(equipment)
    log_audit(
        session,
        actor=admin_actor(admin),
        action="delete_equipment",
        user_id=admin.id,
        payload={"id": equipment_id, "name": name},
        commit=False,
    )
    session.commit()
    return DeletedResponse(id=equipment_id)


# ---------------------------------------------------------------------------
# Профили весов (settings)
# ---------------------------------------------------------------------------


def list_settings(
    session: Session, *, skip: int = 0, limit: int = 50
) -> tuple[list[SystemSettings], int]:
    return _paginate(session, SystemSettings, skip, limit)


def get_settings(session: Session, setting_id: int) -> SystemSettings:
    settings = session.get(SystemSettings, setting_id)
    if settings is None:
        raise AdminNotFoundError()
    return settings


def _has_active_settings(session: Session) -> bool:
    return (
        session.scalar(
            select(func.count())
            .select_from(SystemSettings)
            .where(SystemSettings.is_active.is_(True))
        )
        or 0
    ) > 0


def _deactivate_other_settings(session: Session, keep_id: int | None = None) -> None:
    stmt = update(SystemSettings).where(SystemSettings.is_active.is_(True))
    if keep_id is not None:
        stmt = stmt.where(SystemSettings.id != keep_id)
    session.execute(stmt.values(is_active=False))


def create_settings(
    session: Session, admin: User, data: SystemSettingsInput
) -> SystemSettings:
    if not data.is_active and not _has_active_settings(session):
        raise AdminConflictError("Должен существовать хотя бы один активный профиль весов")
    if data.is_active:
        _deactivate_other_settings(session)
    settings = SystemSettings(
        name=data.name,
        weight_body=data.weight_body,
        weight_equip=data.weight_equip,
        weight_level=data.weight_level,
        is_active=data.is_active,
    )
    session.add(settings)
    try:
        session.flush()
        log_audit(
            session,
            actor=admin_actor(admin),
            action="create_settings",
            user_id=admin.id,
            payload={
                "id": settings.id,
                "name": settings.name,
                "weight_body": settings.weight_body,
                "weight_equip": settings.weight_equip,
                "weight_level": settings.weight_level,
                "is_active": settings.is_active,
            },
            commit=False,
        )
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise AdminConflictError("Нарушен инвариант активного профиля весов") from exc
    session.refresh(settings)
    return settings


def update_settings(
    session: Session, admin: User, setting_id: int, data: SystemSettingsInput
) -> SystemSettings:
    settings = get_settings(session, setting_id)
    if not data.is_active and settings.is_active:
        raise AdminConflictError("Нельзя деактивировать активный профиль весов")
    if data.is_active:
        _deactivate_other_settings(session, keep_id=setting_id)
    settings.name = data.name
    settings.weight_body = data.weight_body
    settings.weight_equip = data.weight_equip
    settings.weight_level = data.weight_level
    settings.is_active = data.is_active
    try:
        log_audit(
            session,
            actor=admin_actor(admin),
            action="update_settings",
            user_id=admin.id,
            payload={
                "id": settings.id,
                "name": settings.name,
                "weight_body": settings.weight_body,
                "weight_equip": settings.weight_equip,
                "weight_level": settings.weight_level,
                "is_active": settings.is_active,
            },
            commit=False,
        )
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise AdminConflictError("Нарушен инвариант активного профиля весов") from exc
    session.refresh(settings)
    return settings


def delete_settings(session: Session, admin: User, setting_id: int) -> DeletedResponse:
    settings = get_settings(session, setting_id)
    if settings.is_active:
        raise AdminConflictError("Нельзя удалить активный профиль весов")
    name = settings.name
    session.delete(settings)
    log_audit(
        session,
        actor=admin_actor(admin),
        action="delete_settings",
        user_id=admin.id,
        payload={"id": setting_id, "name": name},
        commit=False,
    )
    session.commit()
    return DeletedResponse(id=setting_id)


# ---------------------------------------------------------------------------
# Пользователи, упражнения, аудит, статистика
# ---------------------------------------------------------------------------


def list_users(session: Session, *, skip: int = 0, limit: int = 50) -> tuple[list[User], int]:
    return _paginate(session, User, skip, limit)


def get_user(session: Session, user_id: int) -> User:
    user = session.get(User, user_id)
    if user is None:
        raise AdminNotFoundError()
    return user


def update_user_role(session: Session, admin: User, user_id: int, role: str) -> User:
    user = get_user(session, user_id)
    previous = user.role
    user.role = role
    log_audit(
        session,
        actor=admin_actor(admin),
        action="update_user_role",
        user_id=user.id,
        payload={"target_user_id": user.id, "previous_role": previous, "role": role},
        commit=False,
    )
    session.commit()
    session.refresh(user)
    return user


def list_exercises(
    session: Session, *, skip: int = 0, limit: int = 50
) -> tuple[list[Exercise], int]:
    return _paginate(session, Exercise, skip, limit)


def get_exercise(session: Session, exercise_id: int) -> Exercise:
    exercise = session.get(Exercise, exercise_id)
    if exercise is None:
        raise AdminNotFoundError()
    return exercise


def list_audit_log(
    session: Session,
    *,
    skip: int = 0,
    limit: int = 50,
    action: str | None = None,
    user_id: int | None = None,
    status: str | None = None,
) -> tuple[list[AgentAuditLog], int]:
    filters = []
    if action:
        filters.append(AgentAuditLog.action == action)
    if user_id is not None:
        filters.append(AgentAuditLog.user_id == user_id)
    if status:
        filters.append(AgentAuditLog.status == status)
    total = (
        session.scalar(select(func.count()).select_from(AgentAuditLog).where(*filters)) or 0
    )
    items = list(
        session.scalars(
            select(AgentAuditLog)
            .where(*filters)
            .order_by(AgentAuditLog.created_at.desc(), AgentAuditLog.id.desc())
            .offset(skip)
            .limit(limit)
        ).all()
    )
    return items, int(total)


def get_admin_stats(session: Session) -> AdminStats:
    def count(model: type) -> int:
        return int(session.scalar(select(func.count()).select_from(model)) or 0)

    active_settings = int(
        session.scalar(
            select(func.count())
            .select_from(SystemSettings)
            .where(SystemSettings.is_active.is_(True))
        )
        or 0
    )
    return AdminStats(
        users_total=count(User),
        workouts_total=count(WorkoutHistory),
        exercises_total=count(Exercise),
        feedback_total=count(Feedback),
        active_settings=active_settings,
    )
