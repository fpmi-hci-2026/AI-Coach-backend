"""Схемы аутентификации, профиля и восстановления доступа."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

UserLevel = Literal["Beginner", "Intermediate", "Expert"]
UserRole = Literal["user", "admin"]


class UserCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    email: EmailStr = Field(max_length=255)
    password: str = Field(min_length=8, max_length=128)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Имя не может быть пустым")
        return cleaned


class UserOut(BaseModel):
    id: int
    name: str
    email: str
    role: UserRole
    level: UserLevel | None
    equipment: list[str]
    injuries: list[str]


class ProfileUpdate(BaseModel):
    """Частичное обновление профиля: отсутствующее/null поле не меняется."""

    model_config = ConfigDict(extra="ignore")

    level: UserLevel | None = None
    equipment: list[str] | None = None
    injuries: list[str] | None = None


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


class MessageResponse(BaseModel):
    detail: str


class PasswordResetRequest(BaseModel):
    email: EmailStr


class PasswordResetConfirm(BaseModel):
    token: str = Field(min_length=16)
    new_password: str = Field(min_length=8, max_length=128)
