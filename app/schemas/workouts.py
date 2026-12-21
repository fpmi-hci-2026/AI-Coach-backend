"""Схемы тренировок: генерация, обратная связь, замена, история, статистика."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.catalog import ExerciseOut
from app.schemas.users import UserLevel

Difficulty = Literal["easy", "normal", "hard"]

SAFETY_GUARANTEE = "0% противопоказанных упражнений в плане"


def _clean_strings(values: list[str]) -> list[str]:
    """Убирает пробелы по краям, пустые значения и дубликаты (порядок сохраняется)."""
    result: list[str] = []
    for value in values:
        cleaned = value.strip()
        if cleaned and cleaned not in result:
            result.append(cleaned)
    return result


class GenerateWorkoutRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    target_muscles: list[str] = Field(min_length=1, max_length=8)
    duration: int = Field(ge=30, le=120)
    user_level_str: UserLevel
    equipment: list[str] | None = None
    injuries: list[str] | None = None

    @field_validator("target_muscles")
    @classmethod
    def validate_target_muscles(cls, value: list[str]) -> list[str]:
        cleaned = _clean_strings(value)
        if not cleaned:
            raise ValueError("Список целевых мышц не может быть пустым")
        if len(cleaned) > 8:
            raise ValueError("Можно выбрать не более 8 целевых мышц")
        return cleaned

    @field_validator("equipment", "injuries")
    @classmethod
    def validate_optional_lists(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        return _clean_strings(value)


class WorkoutExercise(BaseModel):
    id: int
    workout_item_id: int
    title: str
    desc: str | None = None
    body_part: str
    equipment: str
    level: UserLevel
    type: str
    slot_type: str
    xai: str
    safety_verified: bool = True


class SafetySummary(BaseModel):
    applied_injuries: list[str]
    blocked_flags: list[str]
    excluded_count: int
    safety_guarantee: str = SAFETY_GUARANTEE


class WorkoutResponse(BaseModel):
    workout_id: int
    error: bool = False
    message: str | None = None
    plan: list[WorkoutExercise]
    cooldown: list[WorkoutExercise]
    safety: SafetySummary


class WorkoutItemDetails(BaseModel):
    workout_item_id: int
    order: int
    slot_type: str
    is_skipped: bool
    rating: int | None
    xai: str
    exercise: ExerciseOut


class WorkoutDetails(BaseModel):
    id: int
    date: datetime
    plan_data: dict[str, Any]
    safety: SafetySummary
    items: list[WorkoutItemDetails]


class FeedbackCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    workout_item_id: int = Field(ge=1)
    rating: int
    difficulty: Difficulty | None = None
    comment: str | None = Field(default=None, max_length=1000)

    @field_validator("rating", mode="before")
    @classmethod
    def validate_rating(cls, value: Any) -> int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError("Оценка должна быть целым числом: -1 или от 1 до 10")
        if value != -1 and not (1 <= value <= 10):
            raise ValueError("Оценка должна быть -1 (пропуск) или от 1 до 10")
        return value


class FeedbackResult(BaseModel):
    success: bool
    workout_item_id: int
    rating: int
    is_skipped: bool
    message: str


class ReplaceWorkoutItemRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    equipment: list[str] | None = None
    injuries: list[str] | None = None

    @field_validator("equipment", "injuries")
    @classmethod
    def validate_optional_lists(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        return _clean_strings(value)


class ReplacementResponse(BaseModel):
    workout_item_id: int
    previous_exercise: WorkoutExercise
    exercise: WorkoutExercise
    message: str


class WorkoutHistoryExercise(BaseModel):
    workout_item_id: int
    exercise_id: int
    title: str
    rating: int | None
    skipped: bool


class WorkoutHistoryEntry(BaseModel):
    id: int
    date: datetime
    duration: int | None = None
    muscles: list[str] = Field(default_factory=list)
    level: str | None = None
    exercises_count: int
    exercises: list[WorkoutHistoryExercise]


class WorkoutStats(BaseModel):
    period_days: int
    total_workouts: int
    total_minutes: int
    avg_rating: float | None
    by_muscle: dict[str, int] = Field(default_factory=dict)
    by_level: dict[str, int] = Field(default_factory=dict)
    skipped_count: int = 0
    replaced_count: int = 0
    feedback_count: int = 0
