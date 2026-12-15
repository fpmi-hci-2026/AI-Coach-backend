"""Схемы справочников и каталога упражнений."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict


class FormData(BaseModel):
    muscles: list[str]
    equipment: list[str]
    injuries: list[str]
    levels: list[str]
    types: list[str]


class ExerciseOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    desc: str | None = None
    body_part: str
    equipment: str
    level: Literal["Beginner", "Intermediate", "Expert"]
    type: str
    is_compound: int
    features: dict[str, Any] = {}
