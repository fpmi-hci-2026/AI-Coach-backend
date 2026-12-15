"""Простой in-process лимитер запросов (без Redis) для /api/users/*."""

from __future__ import annotations

import threading
import time
from collections import defaultdict

from fastapi import HTTPException, Request, status

from app.core.config import get_settings

RATE_LIMIT_DETAIL = "Слишком много запросов. Повторите позже."


class InMemoryRateLimiter:
    """Скользящее окно запросов в памяти процесса.

    Ключ — обычно ``(IP клиента, путь запроса)``. Для каждого ключа хранится
    список моментов запросов внутри окна. Потокобезопасен за счёт Lock.
    """

    def __init__(self) -> None:
        self._hits: dict[tuple[str, str], list[float]] = defaultdict(list)
        self._lock = threading.Lock()

    def reset(self) -> None:
        """Полностью очищает счётчики (используется в тестах)."""
        with self._lock:
            self._hits.clear()

    def allow(
        self,
        key: tuple[str, str],
        *,
        limit: int,
        window_seconds: int,
        now: float | None = None,
    ) -> tuple[bool, int]:
        """Проверяет и учитывает запрос.

        Возвращает ``(allowed, retry_after_seconds)``. Если запрос отклонён,
        счётчик не увеличивается, а ``retry_after_seconds`` показывает, через
        сколько секунд освободится место в окне.
        """
        current = time.monotonic() if now is None else now
        cutoff = current - window_seconds
        with self._lock:
            recent = [moment for moment in self._hits.get(key, []) if moment > cutoff]
            if len(recent) >= limit:
                retry_after = max(1, int(recent[0] + window_seconds - current) + 1)
                self._hits[key] = recent
                return False, retry_after
            recent.append(current)
            self._hits[key] = recent
        return True, 0


user_rate_limiter = InMemoryRateLimiter()


def rate_limit_users(request: Request) -> None:
    """Зависимость FastAPI: ограничивает частоту запросов к /api/users/*.

    Лимит задаётся настройками ``RATE_LIMIT_MAX_REQUESTS`` и
    ``RATE_LIMIT_WINDOW_SECONDS``; ключ — IP клиента + путь запроса.
    При превышении возвращает 429 с ``detail`` из контракта OpenAPI.
    """
    settings = get_settings()
    if not settings.rate_limit_enabled:
        return
    client_host = request.client.host if request.client else "unknown"
    key = (client_host, request.url.path)
    allowed, retry_after = user_rate_limiter.allow(
        key,
        limit=settings.rate_limit_max_requests,
        window_seconds=settings.rate_limit_window_seconds,
    )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=RATE_LIMIT_DETAIL,
            headers={"Retry-After": str(retry_after)},
        )
