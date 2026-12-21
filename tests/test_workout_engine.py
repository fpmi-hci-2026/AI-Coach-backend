"""Unit-тесты ядра подбора: SafetyFilter, RecommenderSystem, TemplateEngine, XAI, аудит."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.models import Exercise
from app.services.audit import build_audit_entry, log_audit, sanitize_payload
from app.services.recommender import (
    COOLDOWN_SLOT,
    ISOLATION_SLOT,
    ALL_SAFETY_FLAGS,
    ModelWeights,
    RecommenderSystem,
    SafetyFilter,
    TemplateEngine,
    build_xai,
    describe_flags,
    equipment_allowed,
    is_flag_active,
    level_match_score,
    slot_fit_score,
)


def make_exercise(
    exercise_id: int,
    *,
    title: str = "Exercise",
    body_part: str = "Chest",
    equipment: str = "Body Only",
    level: str = "Beginner",
    type_: str = "Strength",
    is_compound: int = 1,
    features: dict | None = None,
) -> Exercise:
    base_features = {
        "Knee_Load": 0,
        "Spine_Load": 0,
        "Overhead_Mvmt": 0,
        f"Part_{body_part}": 1,
        f"Equip_{equipment}": 1,
        "Level_Num": 0,
        "Level_Score": 0.25,
    }
    if features:
        base_features.update(features)
    return Exercise(
        id=exercise_id,
        title=title,
        desc=None,
        body_part=body_part,
        equipment=equipment,
        level=level,
        type=type_,
        is_compound=is_compound,
        features=base_features,
    )


# ---------------------------------------------------------------------------
# SafetyFilter
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (0, False),
        (1, True),
        (0.0, False),
        (1.0, True),
        (False, False),
        (True, True),
        ("0", False),
        ("1", True),
        ("false", False),
        ("true", True),
        (None, False),
        ("abc", False),
    ],
)
def test_is_flag_active_handles_feature_values(value, expected) -> None:
    assert is_flag_active({"Spine_Load": value}, "Spine_Load") is expected


def test_is_flag_active_missing_feature_is_false() -> None:
    assert is_flag_active({}, "Spine_Load") is False
    assert is_flag_active(None, "Spine_Load") is False


def test_safety_filter_excludes_all_blocked_flags() -> None:
    exercises = [
        make_exercise(1, features={"Spine_Load": 1}),
        make_exercise(2, features={"Knee_Load": 1}),
        make_exercise(3, features={"Overhead_Mvmt": 1}),
        make_exercise(4),
        make_exercise(5, features={"Knee_Load": 1, "Spine_Load": 1}),
    ]
    safety = SafetyFilter(["Spine_Load", "Knee_Load", "Spine_Load"])
    assert safety.blocked_flags == ["Spine_Load", "Knee_Load"]

    safe, excluded = safety.filter(exercises)
    # Упражнение 3 с Overhead_Mvmt безопасно для Spine/Knee, упражнение 4 — без флагов.
    assert [item.id for item in safe] == [3, 4]
    assert excluded == 3
    assert safety.is_safe(exercises[3]) is True
    assert safety.is_safe(exercises[0]) is False


def test_safety_filter_without_injuries_keeps_everything() -> None:
    exercises = [make_exercise(1, features={"Spine_Load": 1}), make_exercise(2)]
    safe, excluded = SafetyFilter([]).filter(exercises)
    assert len(safe) == 2
    assert excluded == 0


# ---------------------------------------------------------------------------
# Вспомогательные функции скоринга
# ---------------------------------------------------------------------------


def test_equipment_allowed() -> None:
    assert equipment_allowed("Body Only", {"Body Only"}) is True
    assert equipment_allowed("None", set()) is True
    assert equipment_allowed("Body Only", set()) is False
    assert equipment_allowed("Dumbbell", {"Body Only"}) is False
    assert equipment_allowed("Dumbbell", {"Body Only", "Dumbbell"}) is True


def test_level_match_score() -> None:
    assert level_match_score("Beginner", "Beginner") == 1.0
    assert level_match_score("Beginner", "Expert") == 0.8
    assert level_match_score("Intermediate", "Expert") == 0.8
    assert level_match_score("Intermediate", "Beginner") == 0.5
    assert level_match_score("Expert", "Beginner") == 0.0
    assert level_match_score("Unknown", "Unknown") == 1.0


def test_slot_fit_score() -> None:
    compound = make_exercise(1, is_compound=1)
    isolation = make_exercise(2, is_compound=0)
    stretch = make_exercise(3, type_="Stretching", is_compound=0)
    cardio = make_exercise(4, type_="Cardio", is_compound=0)

    assert slot_fit_score(compound, "compound") == 1.0
    assert slot_fit_score(isolation, "compound") == 0.25
    assert slot_fit_score(isolation, "isolation") == 1.0
    assert slot_fit_score(compound, "isolation") == 0.25
    assert slot_fit_score(stretch, "cooldown") == 1.0
    assert slot_fit_score(compound, "cooldown") == 0.1
    assert slot_fit_score(cardio, "warmup") == 1.0
    assert slot_fit_score(compound, "warmup") == 0.6
    assert slot_fit_score(isolation, "warmup") == 0.3
    assert slot_fit_score(compound, "unknown") == 0.5


# ---------------------------------------------------------------------------
# RecommenderSystem
# ---------------------------------------------------------------------------


def test_difficulty_modifier_sums_matching_words_case_insensitive() -> None:
    words = [
        SimpleNamespace(word="one arm", difficulty_mod=1.0),
        ("explosive", 0.5),
        ("weighted", 0.5),
    ]
    recommender = RecommenderSystem(ModelWeights(), words)
    assert recommender.difficulty_modifier("One Arm Explosive Push-up") == 1.5
    assert recommender.difficulty_modifier("Simple Push-up") == 0.0
    assert recommender.difficulty_modifier("") == 0.0


def test_cosine_similarity_prefers_target_muscle_and_equipment() -> None:
    recommender = RecommenderSystem()
    matching = make_exercise(
        1,
        body_part="Chest",
        equipment="Dumbbell",
        features={"Part_Chest": 1, "Equip_Dumbbell": 1, "Equip_Body Only": 0},
    )
    other = make_exercise(
        2,
        body_part="Calves",
        equipment="Machine",
        features={"Part_Chest": 0, "Part_Calves": 1, "Equip_Dumbbell": 0, "Equip_Machine": 1},
    )
    matching_cosine = recommender.cosine_similarity(matching, ["Chest"], {"Dumbbell"})
    other_cosine = recommender.cosine_similarity(other, ["Chest"], {"Dumbbell"})
    assert 0.0 <= other_cosine < matching_cosine <= 1.0
    empty_features = Exercise(
        id=3,
        title="Empty",
        desc=None,
        body_part="Chest",
        equipment="Body Only",
        level="Beginner",
        type="Strength",
        is_compound=0,
        features={},
    )
    assert recommender.cosine_similarity(empty_features, ["Chest"], {"Body Only"}) == 0.0


def test_cosine_similarity_handles_ez_curl_bar_alias() -> None:
    recommender = RecommenderSystem()
    exercise = make_exercise(
        1,
        equipment="EZ Curl Bar",
        features={"Equip_E-Z Curl Bar": 1, "Part_Chest": 1},
    )
    assert recommender.cosine_similarity(exercise, ["Chest"], {"EZ Curl Bar"}) > 0.0


def test_weights_change_score() -> None:
    exercise = make_exercise(1, body_part="Chest", equipment="Dumbbell")
    body_heavy = RecommenderSystem(ModelWeights(weight_body=1.0, weight_equip=0.0, weight_level=0.0))
    equip_heavy = RecommenderSystem(ModelWeights(weight_body=0.0, weight_equip=1.0, weight_level=0.0))
    other_muscle = make_exercise(2, body_part="Calves", equipment="Dumbbell")

    assert body_heavy.score(
        exercise, target_muscles=["Chest"], user_level="Beginner",
        available_equipment={"Dumbbell"}, slot_kind="compound",
    ).score > body_heavy.score(
        other_muscle, target_muscles=["Chest"], user_level="Beginner",
        available_equipment={"Dumbbell"}, slot_kind="compound",
    ).score
    assert equip_heavy.score(
        exercise, target_muscles=["Chest"], user_level="Beginner",
        available_equipment={"Dumbbell"}, slot_kind="compound",
    ).equip_match == 1.0


def test_rank_prefers_compound_for_compound_slot_and_penalizes_difficulty() -> None:
    words = [("hard", 3.0)]
    recommender = RecommenderSystem(ModelWeights(), words)
    compound = make_exercise(10, title="Simple Press", is_compound=1)
    isolation = make_exercise(11, title="Simple Curl", is_compound=0)
    ranked = recommender.rank(
        [isolation, compound],
        target_muscles=["Chest"],
        user_level="Beginner",
        available_equipment={"Body Only"},
        slot_kind="compound",
    )
    assert ranked[0].exercise.id == 10
    assert ranked[0].slot_fit == 1.0

    hard = make_exercise(12, title="Hard Press", is_compound=1)
    easy = make_exercise(13, title="Easy Press", is_compound=1)
    ranked_hard = recommender.rank(
        [hard, easy],
        target_muscles=["Chest"],
        user_level="Beginner",
        available_equipment={"Body Only"},
        slot_kind="compound",
    )
    assert ranked_hard[0].exercise.id == 13
    assert ranked_hard[0].difficulty < ranked_hard[1].difficulty


def test_rank_is_deterministic_on_ties() -> None:
    recommender = RecommenderSystem()
    first = make_exercise(2, title="Same")
    second = make_exercise(1, title="Same")
    ranked = recommender.rank(
        [first, second],
        target_muscles=["Chest"],
        user_level="Beginner",
        available_equipment={"Body Only"},
        slot_kind="isolation",
    )
    assert [item.exercise.id for item in ranked] == [1, 2]


# ---------------------------------------------------------------------------
# TemplateEngine
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("duration", [30, 45, 60, 90, 120])
def test_template_engine_slots_structure(duration: int) -> None:
    engine = TemplateEngine()
    slots = engine.build_slots(["Quadriceps", "Glutes"], duration, "Intermediate")
    assert [slot.order for slot in slots] == list(range(1, len(slots) + 1))
    assert slots[0].kind == "warmup"
    assert slots[-1].kind == "cooldown"
    main_slots = [slot for slot in slots if slot.kind in {"compound", "isolation"}]
    assert len(main_slots) == min(10, max(3, int(duration / 10 + 0.5), 2))
    assert {slot.body_part for slot in main_slots} == {"Quadriceps", "Glutes"}
    compound_slots = [slot for slot in main_slots if slot.kind == "compound"]
    assert compound_slots
    assert all(slot.slot_type for slot in slots)


def test_template_engine_cooldown_count_and_empty_muscles() -> None:
    engine = TemplateEngine()
    assert TemplateEngine.cooldown_count(30) == 1
    assert TemplateEngine.cooldown_count(45) == 1
    assert TemplateEngine.cooldown_count(60) == 2
    assert TemplateEngine.cooldown_count(90) == 2
    assert TemplateEngine.cooldown_count(120) == 3
    assert engine.build_slots([], 45) == []


def test_template_engine_beginner_has_fewer_compound_slots() -> None:
    engine = TemplateEngine()
    beginner = engine.build_slots(["Chest"], 60, "Beginner")
    expert = engine.build_slots(["Chest"], 60, "Expert")
    assert sum(1 for slot in beginner if slot.kind == "compound") <= sum(
        1 for slot in expert if slot.kind == "compound"
    )
    assert any(slot.slot_type == COOLDOWN_SLOT for slot in beginner)
    assert any(slot.slot_type == ISOLATION_SLOT for slot in beginner)


def test_template_engine_covers_many_muscles() -> None:
    engine = TemplateEngine()
    muscles = ["Chest", "Back", "Lats", "Glutes"]
    slots = engine.build_slots(muscles, 30, "Beginner")
    main_slots = [slot for slot in slots if slot.kind in {"compound", "isolation"}]
    assert {slot.body_part for slot in main_slots} == set(muscles)


# ---------------------------------------------------------------------------
# XAI
# ---------------------------------------------------------------------------


def test_describe_flags_defaults_to_all_safety_flags() -> None:
    text = describe_flags({"Spine_Load": 1})
    assert "Spine_Load = 1" in text
    assert "Knee_Load = 0" in text
    for flag in ALL_SAFETY_FLAGS:
        assert flag in text
    assert describe_flags({}, ["Spine_Load"]) == "Spine_Load = 0"


def test_build_xai_plan_cooldown_replace() -> None:
    exercise = make_exercise(
        1, title="Push-up", body_part="Chest", equipment="Body Only", level="Beginner"
    )
    plan_xai = build_xai(
        exercise,
        target_muscles=["Chest"],
        user_level="Beginner",
        blocked_flags=["Spine_Load"],
        cosine=0.87,
        difficulty=0.5,
    )
    assert "Spine_Load = 0" in plan_xai
    assert "Chest" in plan_xai
    assert "Body Only" in plan_xai
    assert "k-NN" in plan_xai
    assert "0.87" in plan_xai
    assert "0.5" in plan_xai

    cooldown = build_xai(
        exercise,
        target_muscles=["Chest"],
        user_level="Beginner",
        blocked_flags=[],
        slot_kind="cooldown",
    )
    assert cooldown.startswith("Заминка")
    assert "Knee_Load = 0" in cooldown

    replaced = build_xai(
        exercise,
        target_muscles=["Chest"],
        user_level="Intermediate",
        blocked_flags=["Spine_Load"],
        replaced=True,
    )
    assert replaced.startswith("Замена")
    assert "Spine_Load = 0" in replaced


# ---------------------------------------------------------------------------
# Аудит и маскирование секретов
# ---------------------------------------------------------------------------


def test_sanitize_payload_masks_secrets_recursively() -> None:
    payload = {
        "password": "p",
        "access_token": "t",
        "client_secret": "s",
        "Authorization": "Bearer x",
        "api_key": "k",
        "name": "ok",
        "nested": {"token": "t2", "safe": [1, {"password_hash": "h"}]},
    }
    clean = sanitize_payload(payload)
    assert clean["password"] == "***"
    assert clean["access_token"] == "***"
    assert clean["client_secret"] == "***"
    assert clean["Authorization"] == "***"
    assert clean["api_key"] == "***"
    assert clean["name"] == "ok"
    assert clean["nested"]["token"] == "***"
    assert clean["nested"]["safe"][1]["password_hash"] == "***"
    assert sanitize_payload("plain") == "plain"


def test_build_audit_entry_defaults() -> None:
    entry = build_audit_entry(actor="mcp-agent", action="test", payload={"token": "secret"})
    assert entry.actor == "mcp-agent"
    assert entry.status == "success"
    assert entry.payload == {"token": "***"}


def test_log_audit_commits_entry(session_factory) -> None:
    with session_factory() as session:
        entry = log_audit(
            session,
            actor="admin:test@example.com",
            action="unit_test_audit",
            user_id=None,
            payload={"password": "hidden", "value": 1},
        )
        assert entry.id is not None
        assert entry.payload == {"password": "***", "value": 1}
