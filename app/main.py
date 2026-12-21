"""Точка входа FastAPI-приложения AI Coach Backend."""

from __future__ import annotations

import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.admin import router as admin_router
from app.api.exercises import router as exercises_router
from app.api.health import router as health_router
from app.api.users import router as users_router
from app.api.workouts import router as workouts_router
from app.core.config import get_settings

settings = get_settings()

# Логи приложения (в т.ч. токен сброса пароля в local/dev) идут в stderr рядом
# с логами Uvicorn. Уровень задаётся LOG_LEVEL; в production токен не логируется.
logging.basicConfig(
    level=getattr(logging, settings.log_level.upper(), logging.INFO),
    format="%(levelname)s %(name)s: %(message)s",
)

app = FastAPI(
    title="AI Coach API",
    version="1.0.0",
    description=(
        "Бэкенд AI-фитнес-ассистента: аккаунты и JWT, каталог упражнений, "
        "генерация безопасных планов тренировок, история, статистика, "
        "обратная связь и администрирование справочников."
    ),
)

# CORS для веб- и мобильного клиентов; Content-Range нужен для пагинации.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Range"],
)

app.include_router(health_router)
app.include_router(users_router)
app.include_router(workouts_router)
app.include_router(exercises_router)
app.include_router(admin_router)
