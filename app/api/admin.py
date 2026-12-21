"""Административные эндпоинты /api/admin/* (только роль admin)."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response, status
from sqlalchemy.orm import Session

from app.api.deps import require_admin
from app.db.session import get_db
from app.models import User
from app.schemas.admin import (
    AdminStats,
    AuditLogEntry,
    DeletedResponse,
    DifficultyWordInput,
    DifficultyWordOut,
    EquipmentInput,
    EquipmentOut,
    InjuryInput,
    InjuryOut,
    SystemSettingsInput,
    SystemSettingsOut,
    UserRoleUpdate,
)
from app.schemas.catalog import ExerciseOut
from app.schemas.users import UserOut
from app.services import admin as admin_service
from app.services.admin import AdminConflictError, AdminNotFoundError
from app.services.catalog import build_content_range
from app.services.users import to_user_out

router = APIRouter(prefix="/api/admin", tags=["Admin"])

NOT_FOUND_DETAIL = "Ресурс не найден"


def _not_found() -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=NOT_FOUND_DETAIL)


def _conflict(exc: Exception) -> HTTPException:
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))


# ---------------------------------------------------------------------------
# Difficulty words
# ---------------------------------------------------------------------------


@router.get(
    "/difficulty-words",
    response_model=list[DifficultyWordOut],
    operation_id="listDifficultyWords",
    summary="Список слов-модификаторов сложности",
)
def list_difficulty_words(
    response: Response,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> list[DifficultyWordOut]:
    items, total = admin_service.list_difficulty_words(db, skip=skip, limit=limit)
    response.headers["Content-Range"] = build_content_range(
        "difficulty-words", skip, len(items), total
    )
    return [DifficultyWordOut.model_validate(item) for item in items]


@router.post(
    "/difficulty-words",
    response_model=DifficultyWordOut,
    status_code=status.HTTP_201_CREATED,
    operation_id="createDifficultyWord",
    summary="Создать слово-модификатор",
)
def create_difficulty_word(
    payload: DifficultyWordInput,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> DifficultyWordOut:
    try:
        item = admin_service.create_difficulty_word(db, admin, payload)
    except AdminConflictError as exc:
        raise _conflict(exc) from exc
    return DifficultyWordOut.model_validate(item)


@router.get(
    "/difficulty-words/{wordId}",
    response_model=DifficultyWordOut,
    operation_id="getDifficultyWord",
    summary="Получить слово-модификатор",
)
def get_difficulty_word(
    wordId: int = Path(ge=1),
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> DifficultyWordOut:
    try:
        item = admin_service.get_difficulty_word(db, wordId)
    except AdminNotFoundError as exc:
        raise _not_found() from exc
    return DifficultyWordOut.model_validate(item)


@router.put(
    "/difficulty-words/{wordId}",
    response_model=DifficultyWordOut,
    operation_id="updateDifficultyWord",
    summary="Изменить слово-модификатор",
)
def update_difficulty_word(
    payload: DifficultyWordInput,
    wordId: int = Path(ge=1),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> DifficultyWordOut:
    try:
        item = admin_service.update_difficulty_word(db, admin, wordId, payload)
    except AdminNotFoundError as exc:
        raise _not_found() from exc
    except AdminConflictError as exc:
        raise _conflict(exc) from exc
    return DifficultyWordOut.model_validate(item)


@router.delete(
    "/difficulty-words/{wordId}",
    response_model=DeletedResponse,
    operation_id="deleteDifficultyWord",
    summary="Удалить слово-модификатор",
)
def delete_difficulty_word(
    wordId: int = Path(ge=1),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> DeletedResponse:
    try:
        return admin_service.delete_difficulty_word(db, admin, wordId)
    except AdminNotFoundError as exc:
        raise _not_found() from exc


# ---------------------------------------------------------------------------
# Injuries
# ---------------------------------------------------------------------------


@router.get(
    "/injuries",
    response_model=list[InjuryOut],
    operation_id="listInjuries",
    summary="Список медицинских ограничений",
)
def list_injuries(
    response: Response,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> list[InjuryOut]:
    items, total = admin_service.list_injuries(db, skip=skip, limit=limit)
    response.headers["Content-Range"] = build_content_range(
        "injuries", skip, len(items), total
    )
    return [InjuryOut.model_validate(item) for item in items]


@router.post(
    "/injuries",
    response_model=InjuryOut,
    status_code=status.HTTP_201_CREATED,
    operation_id="createInjury",
    summary="Создать ограничение",
)
def create_injury(
    payload: InjuryInput,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> InjuryOut:
    try:
        item = admin_service.create_injury(db, admin, payload)
    except AdminConflictError as exc:
        raise _conflict(exc) from exc
    return InjuryOut.model_validate(item)


@router.get(
    "/injuries/{injuryId}",
    response_model=InjuryOut,
    operation_id="getInjury",
    summary="Получить ограничение",
)
def get_injury(
    injuryId: int = Path(ge=1),
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> InjuryOut:
    try:
        item = admin_service.get_injury(db, injuryId)
    except AdminNotFoundError as exc:
        raise _not_found() from exc
    return InjuryOut.model_validate(item)


@router.put(
    "/injuries/{injuryId}",
    response_model=InjuryOut,
    operation_id="updateInjury",
    summary="Изменить ограничение",
)
def update_injury(
    payload: InjuryInput,
    injuryId: int = Path(ge=1),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> InjuryOut:
    try:
        item = admin_service.update_injury(db, admin, injuryId, payload)
    except AdminNotFoundError as exc:
        raise _not_found() from exc
    except AdminConflictError as exc:
        raise _conflict(exc) from exc
    return InjuryOut.model_validate(item)


@router.delete(
    "/injuries/{injuryId}",
    response_model=DeletedResponse,
    operation_id="deleteInjury",
    summary="Удалить ограничение",
)
def delete_injury(
    injuryId: int = Path(ge=1),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> DeletedResponse:
    try:
        return admin_service.delete_injury(db, admin, injuryId)
    except AdminNotFoundError as exc:
        raise _not_found() from exc


# ---------------------------------------------------------------------------
# Equipment
# ---------------------------------------------------------------------------


@router.get(
    "/equipment",
    response_model=list[EquipmentOut],
    operation_id="listEquipment",
    summary="Список инвентаря",
)
def list_equipment(
    response: Response,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> list[EquipmentOut]:
    items, total = admin_service.list_equipment(db, skip=skip, limit=limit)
    response.headers["Content-Range"] = build_content_range(
        "equipment", skip, len(items), total
    )
    return [EquipmentOut.model_validate(item) for item in items]


@router.post(
    "/equipment",
    response_model=EquipmentOut,
    status_code=status.HTTP_201_CREATED,
    operation_id="createEquipment",
    summary="Создать единицу инвентаря",
)
def create_equipment(
    payload: EquipmentInput,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> EquipmentOut:
    try:
        item = admin_service.create_equipment(db, admin, payload)
    except AdminConflictError as exc:
        raise _conflict(exc) from exc
    return EquipmentOut.model_validate(item)


@router.get(
    "/equipment/{equipmentId}",
    response_model=EquipmentOut,
    operation_id="getEquipment",
    summary="Получить единицу инвентаря",
)
def get_equipment(
    equipmentId: int = Path(ge=1),
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> EquipmentOut:
    try:
        item = admin_service.get_equipment(db, equipmentId)
    except AdminNotFoundError as exc:
        raise _not_found() from exc
    return EquipmentOut.model_validate(item)


@router.put(
    "/equipment/{equipmentId}",
    response_model=EquipmentOut,
    operation_id="updateEquipment",
    summary="Изменить единицу инвентаря",
)
def update_equipment(
    payload: EquipmentInput,
    equipmentId: int = Path(ge=1),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> EquipmentOut:
    try:
        item = admin_service.update_equipment(db, admin, equipmentId, payload)
    except AdminNotFoundError as exc:
        raise _not_found() from exc
    except AdminConflictError as exc:
        raise _conflict(exc) from exc
    return EquipmentOut.model_validate(item)


@router.delete(
    "/equipment/{equipmentId}",
    response_model=DeletedResponse,
    operation_id="deleteEquipment",
    summary="Удалить единицу инвентаря",
)
def delete_equipment(
    equipmentId: int = Path(ge=1),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> DeletedResponse:
    try:
        return admin_service.delete_equipment(db, admin, equipmentId)
    except AdminNotFoundError as exc:
        raise _not_found() from exc
    except AdminConflictError as exc:
        raise _conflict(exc) from exc


# ---------------------------------------------------------------------------
# Settings (профили весов)
# ---------------------------------------------------------------------------


@router.get(
    "/settings",
    response_model=list[SystemSettingsOut],
    operation_id="listSettings",
    summary="Список профилей весов",
)
def list_settings(
    response: Response,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> list[SystemSettingsOut]:
    items, total = admin_service.list_settings(db, skip=skip, limit=limit)
    response.headers["Content-Range"] = build_content_range(
        "settings", skip, len(items), total
    )
    return [SystemSettingsOut.model_validate(item) for item in items]


@router.post(
    "/settings",
    response_model=SystemSettingsOut,
    status_code=status.HTTP_201_CREATED,
    operation_id="createSettings",
    summary="Создать профиль весов",
)
def create_settings(
    payload: SystemSettingsInput,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> SystemSettingsOut:
    try:
        item = admin_service.create_settings(db, admin, payload)
    except AdminConflictError as exc:
        raise _conflict(exc) from exc
    return SystemSettingsOut.model_validate(item)


@router.get(
    "/settings/{settingId}",
    response_model=SystemSettingsOut,
    operation_id="getSettings",
    summary="Получить профиль весов",
)
def get_settings(
    settingId: int = Path(ge=1),
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> SystemSettingsOut:
    try:
        item = admin_service.get_settings(db, settingId)
    except AdminNotFoundError as exc:
        raise _not_found() from exc
    return SystemSettingsOut.model_validate(item)


@router.put(
    "/settings/{settingId}",
    response_model=SystemSettingsOut,
    operation_id="updateSettings",
    summary="Изменить/активировать профиль весов",
)
def update_settings(
    payload: SystemSettingsInput,
    settingId: int = Path(ge=1),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> SystemSettingsOut:
    try:
        item = admin_service.update_settings(db, admin, settingId, payload)
    except AdminNotFoundError as exc:
        raise _not_found() from exc
    except AdminConflictError as exc:
        raise _conflict(exc) from exc
    return SystemSettingsOut.model_validate(item)


@router.delete(
    "/settings/{settingId}",
    response_model=DeletedResponse,
    operation_id="deleteSettings",
    summary="Удалить профиль весов",
)
def delete_settings(
    settingId: int = Path(ge=1),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> DeletedResponse:
    try:
        return admin_service.delete_settings(db, admin, settingId)
    except AdminNotFoundError as exc:
        raise _not_found() from exc
    except AdminConflictError as exc:
        raise _conflict(exc) from exc


# ---------------------------------------------------------------------------
# Users
# ---------------------------------------------------------------------------


@router.get(
    "/users",
    response_model=list[UserOut],
    operation_id="listUsers",
    summary="Список пользователей",
)
def list_users(
    response: Response,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> list[UserOut]:
    items, total = admin_service.list_users(db, skip=skip, limit=limit)
    response.headers["Content-Range"] = build_content_range(
        "users", skip, len(items), total
    )
    return [to_user_out(item) for item in items]


@router.get(
    "/users/{userId}",
    response_model=UserOut,
    operation_id="getUser",
    summary="Карточка пользователя",
)
def get_user(
    userId: int = Path(ge=1),
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> UserOut:
    try:
        user = admin_service.get_user(db, userId)
    except AdminNotFoundError as exc:
        raise _not_found() from exc
    return to_user_out(user)


@router.put(
    "/users/{userId}",
    response_model=UserOut,
    operation_id="updateUserRole",
    summary="Изменить роль пользователя",
)
def update_user_role(
    payload: UserRoleUpdate,
    userId: int = Path(ge=1),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> UserOut:
    try:
        user = admin_service.update_user_role(db, admin, userId, payload.role)
    except AdminNotFoundError as exc:
        raise _not_found() from exc
    return to_user_out(user)


# ---------------------------------------------------------------------------
# Exercises
# ---------------------------------------------------------------------------


@router.get(
    "/exercises",
    response_model=list[ExerciseOut],
    operation_id="listAdminExercises",
    summary="Каталог упражнений для админки",
)
def list_admin_exercises(
    response: Response,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> list[ExerciseOut]:
    items, total = admin_service.list_exercises(db, skip=skip, limit=limit)
    response.headers["Content-Range"] = build_content_range(
        "exercises", skip, len(items), total
    )
    return [ExerciseOut.model_validate(item) for item in items]


@router.get(
    "/exercises/{exerciseId}",
    response_model=ExerciseOut,
    operation_id="getAdminExercise",
    summary="Карточка упражнения для админки",
)
def get_admin_exercise(
    exerciseId: int = Path(ge=1),
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> ExerciseOut:
    try:
        exercise = admin_service.get_exercise(db, exerciseId)
    except AdminNotFoundError as exc:
        raise _not_found() from exc
    return ExerciseOut.model_validate(exercise)


# ---------------------------------------------------------------------------
# Audit log & stats
# ---------------------------------------------------------------------------


@router.get(
    "/audit-log",
    response_model=list[AuditLogEntry],
    operation_id="listAuditLog",
    summary="Журнал действий MCP-агента и администраторов",
)
def list_audit_log(
    response: Response,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    action: str | None = Query(default=None),
    user_id: int | None = Query(default=None, ge=1),
    status_filter: Literal["success", "error", "denied"] | None = Query(
        default=None, alias="status"
    ),
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> list[AuditLogEntry]:
    items, total = admin_service.list_audit_log(
        db,
        skip=skip,
        limit=limit,
        action=action,
        user_id=user_id,
        status=status_filter,
    )
    response.headers["Content-Range"] = build_content_range(
        "audit-log", skip, len(items), total
    )
    return [AuditLogEntry.model_validate(item) for item in items]


@router.get(
    "/stats",
    response_model=AdminStats,
    operation_id="getAdminStats",
    summary="Статистика админки",
)
def get_admin_stats(
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AdminStats:
    return admin_service.get_admin_stats(db)
