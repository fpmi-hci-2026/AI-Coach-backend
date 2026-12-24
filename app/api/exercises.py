"""Эндпоинты публичного каталога упражнений."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response, status
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.catalog import ExerciseOut
from app.services.catalog import (
    SortOption,
    build_content_range,
    get_exercise,
    search_exercises,
)

router = APIRouter(prefix="/api/exercises", tags=["Catalog"])

NOT_FOUND_DETAIL = "Ресурс не найден"


@router.get(
    "",
    response_model=list[ExerciseOut],
    operation_id="searchExercises",
    summary="Поиск упражнений в каталоге",
)
def list_exercises(
    response: Response,
    q: str | None = Query(default=None, max_length=100),
    body_part: str | None = Query(default=None),
    equipment: str | None = Query(default=None),
    level: Literal["Beginner", "Intermediate", "Expert"] | None = Query(default=None),
    type_: str | None = Query(default=None, alias="type"),
    sort: SortOption | None = Query(default=None),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
) -> list[ExerciseOut]:
    """Поиск по названию (без учёта регистра), точные фильтры, сортировка и пагинация."""
    items, total = search_exercises(
        db,
        q=q,
        body_part=body_part,
        equipment=equipment,
        level=level,
        type_=type_,
        sort=sort,
        skip=skip,
        limit=limit,
    )
    response.headers["Content-Range"] = build_content_range(
        "exercises", skip, len(items), total
    )
    return [ExerciseOut.model_validate(item) for item in items]


@router.get(
    "/{exerciseId}",
    response_model=ExerciseOut,
    operation_id="getExerciseById",
    summary="Карточка упражнения",
)
def get_exercise_by_id(
    exerciseId: int = Path(ge=1),
    db: Session = Depends(get_db),
) -> ExerciseOut:
    """Возвращает упражнение по id или 404."""
    exercise = get_exercise(db, exerciseId)
    if exercise is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=NOT_FOUND_DETAIL,
        )
    return ExerciseOut.model_validate(exercise)
