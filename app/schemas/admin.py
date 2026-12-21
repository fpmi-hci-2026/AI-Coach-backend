"""Схемы административных справочников, настроек, аудита и статистики."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

AuditStatus = Literal["success", "error", "denied"]


def _strip_required(value: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError("Значение не может быть пустым")
    return cleaned


class DifficultyWordInput(BaseModel):
    word: str = Field(min_length=1, max_length=100)
    difficulty_mod: float = Field(ge=0, allow_inf_nan=False)

    @field_validator("word")
    @classmethod
    def validate_word(cls, value: str) -> str:
        return _strip_required(value)


class DifficultyWordOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    word: str
    difficulty_mod: float


class InjuryInput(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    word: str = Field(min_length=1, max_length=100)

    @field_validator("name", "word")
    @classmethod
    def validate_fields(cls, value: str) -> str:
        return _strip_required(value)


class InjuryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    word: str


class EquipmentInput(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    word: str = Field(min_length=1, max_length=100)

    @field_validator("name", "word")
    @classmethod
    def validate_fields(cls, value: str) -> str:
        return _strip_required(value)


class EquipmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    word: str


class SystemSettingsInput(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    weight_body: float = Field(ge=0, le=1, allow_inf_nan=False)
    weight_equip: float = Field(ge=0, le=1, allow_inf_nan=False)
    weight_level: float = Field(ge=0, le=1, allow_inf_nan=False)
    is_active: bool

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        return _strip_required(value)


class SystemSettingsOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    weight_body: float
    weight_equip: float
    weight_level: float
    is_active: bool


class UserRoleUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    role: Literal["user", "admin"]


class DeletedResponse(BaseModel):
    id: int
    message: str = "Deleted successfully"


class AuditLogEntry(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    actor: str
    action: str
    user_id: int | None
    payload: dict[str, Any]
    status: AuditStatus
    detail: str | None
    created_at: datetime


class AdminStats(BaseModel):
    users_total: int
    workouts_total: int
    exercises_total: int
    feedback_total: int
    active_settings: int = 0
