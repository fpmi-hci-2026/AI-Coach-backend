"""Журнал аудита действий администраторов и MCP-агента (agent_audit_log)."""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.models import AgentAuditLog

SENSITIVE_KEY_PARTS = ("password", "token", "secret", "auth", "api_key", "apikey")


def sanitize_payload(value: Any) -> Any:
    """Рекурсивно маскирует секретные поля (пароли, токены, ключи) значением ``***``."""
    if isinstance(value, dict):
        clean: dict[str, Any] = {}
        for key, item in value.items():
            key_text = str(key).lower()
            if any(part in key_text for part in SENSITIVE_KEY_PARTS):
                clean[key] = "***"
            else:
                clean[key] = sanitize_payload(item)
        return clean
    if isinstance(value, (list, tuple)):
        return [sanitize_payload(item) for item in value]
    return value


def build_audit_entry(
    *,
    actor: str,
    action: str,
    user_id: int | None = None,
    payload: dict[str, Any] | None = None,
    status: str = "success",
    detail: str | None = None,
) -> AgentAuditLog:
    """Создаёт ORM-запись аудита с очищенным payload (без коммита)."""
    return AgentAuditLog(
        actor=actor,
        action=action,
        user_id=user_id,
        payload=sanitize_payload(payload or {}),
        status=status,
        detail=detail,
    )


def log_audit(
    session: Session,
    *,
    actor: str,
    action: str,
    user_id: int | None = None,
    payload: dict[str, Any] | None = None,
    status: str = "success",
    detail: str | None = None,
    commit: bool = True,
) -> AgentAuditLog:
    """Добавляет запись в agent_audit_log и (по умолчанию) коммитит сессию."""
    entry = build_audit_entry(
        actor=actor,
        action=action,
        user_id=user_id,
        payload=payload,
        status=status,
        detail=detail,
    )
    session.add(entry)
    if commit:
        session.commit()
        session.refresh(entry)
    return entry
