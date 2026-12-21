"""Детерминированное ядро подбора тренировки: SafetyFilter, RecommenderSystem,
TemplateEngine и XAI-объяснения.

Модуль не зависит от FastAPI и легко тестируется unit-тестами: на вход
подаются ORM-объекты упражнений/настройки, на выход — выбранные слоты.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Iterable

from app.models import Exercise

ALL_SAFETY_FLAGS: tuple[str, ...] = ("Knee_Load", "Spine_Load", "Overhead_Mvmt")
# «None» в датасете означает упражнение без инвентаря — оно доступно всегда.
NO_EQUIPMENT_VALUES = frozenset({"None"})
LEVEL_RANK: dict[str, int] = {"Beginner": 0, "Intermediate": 1, "Expert": 2}
LEVEL_SCORE: dict[str, float] = {"Beginner": 0.25, "Intermediate": 0.5, "Expert": 1.0}

WARMUP_SLOT = "Разминка (Warm-up)"
COMPOUND_SLOT = "Базовое (Compound)"
ISOLATION_SLOT = "Изолирующее (Isolation)"
COOLDOWN_SLOT = "Растяжка (Cool-down)"


@dataclass(frozen=True)
class ModelWeights:
    """Веса активного профиля настроек (system_settings)."""

    weight_body: float = 0.6
    weight_equip: float = 0.3
    weight_level: float = 0.4


@dataclass(frozen=True)
class SlotSpec:
    """Слот плана тренировки."""

    order: int
    slot_type: str
    kind: str  # warmup | compound | isolation | cooldown
    body_part: str


@dataclass
class ScoredExercise:
    """Упражнение с оценкой релевантности и компонентами XAI."""

    exercise: Exercise
    score: float
    cosine: float
    difficulty: float
    body_match: float
    equip_match: float
    level_match: float
    slot_fit: float


def _to_number(value: Any) -> float:
    if isinstance(value, bool):
        return 1.0 if value else 0.0
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        text = value.strip().lower()
        if text in {"", "none", "null", "false"}:
            return 0.0
        if text == "true":
            return 1.0
        try:
            return float(text)
        except ValueError:
            return 0.0
    return 0.0


def is_flag_active(features: dict[str, Any] | None, flag: str) -> bool:
    """Возвращает True, если биомеханический флаг упражнения активен (равен 1)."""
    if not features:
        return False
    if flag not in features:
        return False
    return _to_number(features.get(flag)) != 0.0


class SafetyFilter:
    """100 % исключение упражнений с активными флагами ограничений пользователя."""

    def __init__(self, blocked_flags: Iterable[str]) -> None:
        self.blocked_flags: list[str] = list(dict.fromkeys(blocked_flags))

    def is_safe(self, exercise: Exercise) -> bool:
        features = exercise.features or {}
        return not any(is_flag_active(features, flag) for flag in self.blocked_flags)

    def filter(self, exercises: Iterable[Exercise]) -> tuple[list[Exercise], int]:
        """Возвращает (безопасные упражнения, число исключённых)."""
        safe: list[Exercise] = []
        excluded = 0
        for exercise in exercises:
            if self.is_safe(exercise):
                safe.append(exercise)
            else:
                excluded += 1
        return safe, excluded


def equipment_allowed(exercise_equipment: str, available: set[str]) -> bool:
    """Упражнение доступно, если инвентарь выбран или не требует инвентаря."""
    return exercise_equipment in available or exercise_equipment in NO_EQUIPMENT_VALUES


def level_match_score(exercise_level: str, user_level: str) -> float:
    """Насколько уровень упражнения подходит уровню пользователя."""
    exercise_rank = LEVEL_RANK.get(exercise_level, 0)
    user_rank = LEVEL_RANK.get(user_level, 0)
    if exercise_rank == user_rank:
        return 1.0
    if exercise_rank < user_rank:
        return 0.8
    return max(0.0, 1.0 - 0.5 * (exercise_rank - user_rank))


def slot_fit_score(exercise: Exercise, slot_kind: str) -> float:
    """Соответствие упражнения типу слота (базовое/изолирующее/заминка/разминка)."""
    is_compound = bool(exercise.is_compound)
    if slot_kind == "compound":
        return 1.0 if is_compound else 0.25
    if slot_kind == "isolation":
        return 1.0 if not is_compound else 0.25
    if slot_kind == "cooldown":
        return 1.0 if exercise.type == "Stretching" else 0.1
    if slot_kind == "warmup":
        if exercise.type in {"Cardio", "Stretching"}:
            return 1.0
        return 0.6 if is_compound else 0.3
    return 0.5


def _cosine(left: list[float], right: list[float]) -> float:
    if len(left) != len(right) or not left:
        return 0.0
    dot = sum(a * b for a, b in zip(left, right))
    norm_left = math.sqrt(sum(a * a for a in left))
    norm_right = math.sqrt(sum(b * b for b in right))
    if norm_left == 0.0 or norm_right == 0.0:
        return 0.0
    return max(0.0, min(1.0, dot / (norm_left * norm_right)))


class RecommenderSystem:
    """Гибридный скоринг: веса профиля + k-NN (косинусная близость) + слова сложности."""

    def __init__(
        self,
        weights: ModelWeights | None = None,
        difficulty_words: Iterable[Any] | None = None,
    ) -> None:
        self.weights = weights or ModelWeights()
        self.difficulty_words: list[tuple[str, float]] = []
        for item in difficulty_words or []:
            if isinstance(item, (tuple, list)):
                word, mod = item[0], item[1]
            else:
                word, mod = getattr(item, "word", ""), getattr(item, "difficulty_mod", 0.0)
            if word:
                self.difficulty_words.append((str(word).lower(), float(mod)))

    def difficulty_modifier(self, title: str) -> float:
        """Сумма модификаторов сложности для слов, встречающихся в названии."""
        lowered = (title or "").lower()
        return round(sum(mod for word, mod in self.difficulty_words if word in lowered), 4)

    @staticmethod
    def _equipment_key_name(key: str) -> str:
        name = key[len("Equip_") :]
        if name == "E-Z Curl Bar":
            return "EZ Curl Bar"
        return name

    def cosine_similarity(
        self,
        exercise: Exercise,
        target_muscles: list[str],
        available_equipment: set[str],
    ) -> float:
        """Косинусная близость вектора признаков упражнения к профилю запроса."""
        features = exercise.features or {}
        keys = sorted(features.keys())
        if not keys:
            return 0.0
        exercise_vector: list[float] = []
        ideal_vector: list[float] = []
        target_set = set(target_muscles)
        for key in keys:
            exercise_vector.append(_to_number(features.get(key)))
            if key.startswith("Part_"):
                ideal_vector.append(1.0 if key[len("Part_") :] in target_set else 0.0)
            elif key.startswith("Equip_"):
                name = self._equipment_key_name(key)
                ideal_vector.append(1.0 if name in available_equipment or name == "None" else 0.0)
            elif key == "Level_Num":
                ideal_vector.append(1.0)
            elif key == "Level_Score":
                ideal_vector.append(0.5)
            else:
                ideal_vector.append(0.0)
        return round(_cosine(exercise_vector, ideal_vector), 4)

    def score(
        self,
        exercise: Exercise,
        *,
        target_muscles: list[str],
        user_level: str,
        available_equipment: set[str],
        slot_kind: str,
    ) -> ScoredExercise:
        body_match = 1.0 if exercise.body_part in target_muscles else 0.0
        equip_match = 1.0 if equipment_allowed(exercise.equipment, available_equipment) else 0.0
        level_match = level_match_score(exercise.level, user_level)
        slot_fit = slot_fit_score(exercise, slot_kind)
        cosine = self.cosine_similarity(exercise, target_muscles, available_equipment)
        difficulty = self.difficulty_modifier(exercise.title)
        penalty_factor = {"Beginner": 0.2, "Intermediate": 0.1, "Expert": 0.05}.get(
            user_level, 0.1
        )
        score = (
            self.weights.weight_body * body_match
            + self.weights.weight_equip * equip_match
            + self.weights.weight_level * level_match
            + 0.25 * cosine
            + 0.15 * slot_fit
            - penalty_factor * difficulty
        )
        return ScoredExercise(
            exercise=exercise,
            score=round(score, 6),
            cosine=cosine,
            difficulty=difficulty,
            body_match=body_match,
            equip_match=equip_match,
            level_match=level_match,
            slot_fit=slot_fit,
        )

    def rank(
        self,
        exercises: Iterable[Exercise],
        *,
        target_muscles: list[str],
        user_level: str,
        available_equipment: set[str],
        slot_kind: str,
    ) -> list[ScoredExercise]:
        """Сортирует упражнения по убыванию оценки (при равенстве — по id)."""
        scored = [
            self.score(
                exercise,
                target_muscles=target_muscles,
                user_level=user_level,
                available_equipment=available_equipment,
                slot_kind=slot_kind,
            )
            for exercise in exercises
        ]
        scored.sort(key=lambda item: (-item.score, item.exercise.id))
        return scored


class TemplateEngine:
    """Компоновка слотов плана по длительности, уровню и целевым мышцам."""

    @staticmethod
    def main_count(duration: int, muscles_count: int) -> int:
        base = int(duration / 10 + 0.5)
        return min(10, max(3, base, muscles_count))

    @staticmethod
    def cooldown_count(duration: int) -> int:
        if duration <= 45:
            return 1
        if duration <= 90:
            return 2
        return 3

    def build_slots(
        self, target_muscles: list[str], duration: int, user_level: str = "Beginner"
    ) -> list[SlotSpec]:
        """Возвращает упорядоченный список слотов: разминка → основа → заминка."""
        if not target_muscles:
            return []
        slots: list[SlotSpec] = []
        order = 1
        slots.append(SlotSpec(order, WARMUP_SLOT, "warmup", target_muscles[0]))
        order += 1

        main_total = self.main_count(duration, len(target_muscles))
        compound_count = (main_total + 1) // 2
        # Для новичков доля базовых упражнений чуть ниже, для опытных — выше.
        if user_level == "Beginner" and main_total >= 4:
            compound_count = max(1, main_total // 2)
        for index in range(main_total):
            muscle = target_muscles[index % len(target_muscles)]
            kind = "compound" if index < compound_count else "isolation"
            slot_type = COMPOUND_SLOT if kind == "compound" else ISOLATION_SLOT
            slots.append(SlotSpec(order, slot_type, kind, muscle))
            order += 1

        for index in range(self.cooldown_count(duration)):
            muscle = target_muscles[index % len(target_muscles)]
            slots.append(SlotSpec(order, COOLDOWN_SLOT, "cooldown", muscle))
            order += 1
        return slots


def describe_flags(features: dict[str, Any] | None, flags: Iterable[str] | None = None) -> str:
    """Текстовое описание проверенных флагов: ``Spine_Load = 0, Knee_Load = 0``."""
    flags_to_check = list(dict.fromkeys(flags)) if flags else list(ALL_SAFETY_FLAGS)
    return ", ".join(
        f"{flag} = {1 if is_flag_active(features, flag) else 0}" for flag in flags_to_check
    )


def build_xai(
    exercise: Exercise,
    *,
    target_muscles: list[str],
    user_level: str,
    blocked_flags: list[str],
    slot_kind: str = "plan",
    cosine: float | None = None,
    difficulty: float | None = None,
    replaced: bool = False,
) -> str:
    """Формирует объяснение «почему рекомендовано» (XAI) на русском языке."""
    flag_text = describe_flags(exercise.features, blocked_flags or None)
    if slot_kind == "cooldown":
        return (
            f"Заминка: растяжение целевой мышцы {exercise.body_part}, безопасно при ваших "
            f"ограничениях ({flag_text}); инвентарь {exercise.equipment}."
        )
    if replaced:
        return (
            f"Замена: та же мышца {exercise.body_part}, {flag_text}; инвентарь "
            f"{exercise.equipment}, уровень {exercise.level} подходит для {user_level}."
        )
    target = (
        exercise.body_part
        if exercise.body_part in target_muscles
        else (target_muscles[0] if target_muscles else exercise.body_part)
    )
    parts = [
        f"Безопасно: {flag_text}.",
        f"Совпадает с целевой мышцей {target} и доступным инвентарём {exercise.equipment}.",
        f"Уровень {exercise.level} подходит для {user_level}.",
    ]
    if cosine is not None:
        parts.append(f"Близость профиля (k-NN): {cosine:.2f}.")
    if difficulty is not None:
        parts.append(f"Сложность по словам-модификаторам: {difficulty:.1f}.")
    return " ".join(parts)
