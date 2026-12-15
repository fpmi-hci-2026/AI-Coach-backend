"""Точка входа FastAPI-приложения AI Coach Backend."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.exercises import router as exercises_router
from app.api.health import router as health_router
from app.api.users import router as users_router
from app.api.workouts import router as workouts_router
from app.core.config import get_settings

settings = get_settings()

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
