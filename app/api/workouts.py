"""Эндпоинты тренировок: справочники, генерация, feedback, замена, история, статистика."""

from __future__ import annotations

from fastapi import APIRouter, Body, Depends, HTTPException, Path, Query, Response, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.session import get_db
from app.models import User
from app.schemas.catalog import FormData
from app.schemas.workouts import (
    FeedbackCreate,
    FeedbackResult,
    GenerateWorkoutRequest,
    ReplacementResponse,
    ReplaceWorkoutItemRequest,
    WorkoutDetails,
    WorkoutHistoryEntry,
    WorkoutResponse,
    WorkoutStats,
)
from app.services.catalog import CatalogEmptyError, build_content_range, get_form_data
from app.services.workouts import (
    NoReplacementError,
    NoSafeExercisesError,
    UnknownGenerateValuesError,
    WorkoutForbiddenError,
    WorkoutItemNotFoundError,
    WorkoutNotFoundError,
    generate_workout,
    get_workout_details,
    get_workout_history,
    get_workout_stats,
    replace_workout_item,
    submit_feedback,
)

router = APIRouter(prefix="/api/workouts", tags=["Workouts"])

NOT_FOUND_DETAIL = "Ресурс не найден"
FORBIDDEN_DETAIL = "Доступ запрещён"


@router.get(
    "/form-data",
    response_model=FormData,
    operation_id="getFormData",
    summary="Справочники для анкеты",
)
def form_data(db: Session = Depends(get_db)) -> FormData:
    """Публично отдаёт мышцы, инвентарь, ограничения, уровни и типы из БД."""
    try:
        return get_form_data(db)
    except CatalogEmptyError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="База пуста",
        ) from exc


@router.post(
    "/generate",
    response_model=WorkoutResponse,
    operation_id="generateWorkout",
    summary="Сгенерировать безопасный план тренировки",
)
def generate(
    payload: GenerateWorkoutRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> WorkoutResponse:
    """SafetyFilter + k-NN-ранжирование + TemplateEngine + XAI; сохраняет план в БД."""
    try:
        return generate_workout(db, current_user, payload)
    except CatalogEmptyError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="База пуста",
        ) from exc
    except UnknownGenerateValuesError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    except NoSafeExercisesError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc


@router.post(
    "/feedback",
    response_model=FeedbackResult,
    operation_id="submitFeedback",
    summary="Оценка или пропуск упражнения",
)
def feedback(
    payload: FeedbackCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> FeedbackResult:
    """Upsert оценки 1–10 или -1 (пропуск/замена) с проверкой владельца."""
    try:
        return submit_feedback(db, current_user, payload)
    except WorkoutItemNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=NOT_FOUND_DETAIL,
        ) from exc
    except WorkoutForbiddenError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=FORBIDDEN_DETAIL,
        ) from exc


@router.post(
    "/items/{workoutItemId}/replace",
    response_model=ReplacementResponse,
    operation_id="replaceWorkoutItem",
    summary="Заменить упражнение в плане на безопасный аналог",
)
def replace_item(
    workoutItemId: int = Path(ge=1),
    payload: ReplaceWorkoutItemRequest | None = Body(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ReplacementResponse:
    """Подбирает безопасный аналог для той же мышцы/слота; 409 если альтернативы нет."""
    try:
        return replace_workout_item(db, current_user, workoutItemId, payload)
    except WorkoutItemNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=NOT_FOUND_DETAIL,
        ) from exc
    except WorkoutForbiddenError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=FORBIDDEN_DETAIL,
        ) from exc
    except NoReplacementError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except UnknownGenerateValuesError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    except CatalogEmptyError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="База пуста",
        ) from exc


@router.get(
    "/history",
    response_model=list[WorkoutHistoryEntry],
    operation_id="getWorkoutHistory",
    summary="История тренировок пользователя",
)
def history(
    response: Response,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[WorkoutHistoryEntry]:
    """Тренировки текущего пользователя, новые → старые, с Content-Range."""
    entries, total = get_workout_history(db, current_user, skip=skip, limit=limit)
    response.headers["Content-Range"] = build_content_range(
        "workouts", skip, len(entries), total
    )
    return entries


@router.get(
    "/stats",
    response_model=WorkoutStats,
    operation_id="getWorkoutStats",
    summary="Агрегированная статистика пользователя",
)
def stats(
    period_days: int = Query(default=30, ge=1, le=365),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> WorkoutStats:
    """Агрегаты по периоду: тренировки, минуты, средняя оценка, мышцы, пропуски/замены."""
    return get_workout_stats(db, current_user, period_days=period_days)


@router.get(
    "/{workoutId}",
    response_model=WorkoutDetails,
    operation_id="getWorkoutById",
    summary="План тренировки и объяснение",
)
def workout_details(
    workoutId: int = Path(ge=1),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> WorkoutDetails:
    """Детали плана с workout_item_id, xai, оценками и safety (только владелец)."""
    try:
        return get_workout_details(db, current_user, workoutId)
    except WorkoutNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=NOT_FOUND_DETAIL,
        ) from exc
    except WorkoutForbiddenError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=FORBIDDEN_DETAIL,
        ) from exc
