"""Эндпоинты тренировок: справочники формы (Спринт 1)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.catalog import FormData
from app.services.catalog import CatalogEmptyError, get_form_data

router = APIRouter(prefix="/api/workouts", tags=["Workouts"])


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
