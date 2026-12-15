"""Экспорт всех ORM-моделей и регистрация их в metadata Base."""

from app.models.models import (
    AgentAuditLog,
    DifficultyLevelWord,
    Equipment,
    Exercise,
    Feedback,
    Injury,
    PasswordResetToken,
    SavedPlan,
    SystemSettings,
    User,
    UserEquipment,
    UserInjury,
    WorkoutHistory,
    WorkoutItem,
)

__all__ = [
    "AgentAuditLog",
    "DifficultyLevelWord",
    "Equipment",
    "Exercise",
    "Feedback",
    "Injury",
    "PasswordResetToken",
    "SavedPlan",
    "SystemSettings",
    "User",
    "UserEquipment",
    "UserInjury",
    "WorkoutHistory",
    "WorkoutItem",
]
