"""Конфигурация приложения (переменные окружения и файл .env)."""

from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Настройки AI Coach Backend.

    Значения читаются из переменных окружения и файла `.env` в корне
    репозитория. В репозитории хранится только `.env.example`, реальные
    секреты (SECRET_KEY, пароли БД) в git не попадают.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_env: str = "local"
    log_level: str = "info"

    # --- PostgreSQL ---
    database_url: str = "postgresql+pg8000://ai_coach:ai_coach_dev@localhost:5432/ai_coach"

    # --- JWT / безопасность ---
    secret_key: str = "change-me-in-production"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60 * 24 * 7  # 7 дней
    reset_token_ttl_minutes: int = 30

    # --- Ограничение частоты запросов (in-process, без Redis) ---
    rate_limit_enabled: bool = True
    rate_limit_max_requests: int = 20
    rate_limit_window_seconds: int = 60

    # --- CORS (через запятую) ---
    cors_origins: str = (
        "http://localhost:3000,"
        "http://127.0.0.1:3000,"
        "http://localhost:8081,"
        "http://localhost:19006"
    )

    # --- Seed администратора и тестового пользователя ---
    seed_admin_email: str = "admin@example.com"
    seed_admin_password: str | None = None
    seed_admin_name: str = "Методист"
    seed_user_email: str = "user@example.com"
    seed_user_password: str | None = None
    seed_user_name: str = "Анна"

    @property
    def cors_origins_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    """Возвращает закэшированный экземпляр настроек."""
    return Settings()
