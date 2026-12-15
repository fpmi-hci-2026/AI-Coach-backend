"""Служебные эндпоинты проверки живости и доступности БД."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db.session import get_db

APP_VERSION = "1.0.0"

router = APIRouter(tags=["service"])


@router.get(
    "/health",
    operation_id="healthCheck",
    summary="Проверка живости сервиса",
)
def health() -> dict[str, str]:
    """Возвращает признак того, что приложение запущено и отвечает (без обращения к БД)."""
    return {"status": "ok", "version": APP_VERSION}


@router.get(
    "/health/db",
    operation_id="healthCheckDb",
    summary="Проверка подключения к PostgreSQL",
    responses={
        200: {"description": "База данных доступна"},
        503: {"description": "База данных недоступна"},
    },
)
def health_db(db: Session = Depends(get_db)) -> dict[str, str]:
    """Проверяет соединение с БД простым запросом SELECT 1."""
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError as exc:  # pragma: no cover - проверяется через override зависимости
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="База данных недоступна",
        ) from exc
    return {"status": "ok", "database": "ok"}
