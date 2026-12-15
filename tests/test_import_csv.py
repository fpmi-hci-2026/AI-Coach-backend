"""Тесты импорта датасета и нормализации Equipment."""

from __future__ import annotations

import json

import pytest
from sqlalchemy import func, select, text

from app.models import Exercise
from scripts.import_csv import (
    DEFAULT_CSV_PATH,
    EXPECTED_DATASET_ROWS,
    DatasetValidationError,
    import_dataset,
    normalize_equipment,
    parse_dataset_csv,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("E-Z Curl Bar", "EZ Curl Bar"),
        ("e-z curl bar", "EZ Curl Bar"),
        ("EZ Curl Bar", "EZ Curl Bar"),
        ("Other", "None"),
        ("other", "None"),
        ("None", "None"),
        ("  Dumbbell  ", "Dumbbell"),
        ("body only", "Body Only"),
        ("Неизвестный инвентарь", "Неизвестный инвентарь"),
    ],
)
def test_normalize_equipment(raw: str, expected: str) -> None:
    assert normalize_equipment(raw) == expected


def test_parse_real_dataset() -> None:
    records, errors, feature_columns = parse_dataset_csv(DEFAULT_CSV_PATH)

    assert errors == []
    assert len(records) == EXPECTED_DATASET_ROWS == 2909
    assert len(feature_columns) == 34
    for column in ("Knee_Load", "Spine_Load", "Overhead_Mvmt", "Part_Quadriceps", "Equip_Other"):
        assert column in feature_columns

    equipments = {record["equipment"] for record in records}
    assert "E-Z Curl Bar" not in equipments
    assert "Other" not in equipments
    assert {"EZ Curl Bar", "None"} <= equipments
    assert len(equipments) == 12

    for record in records:
        assert record["title"]
        assert record["level"] in {"Beginner", "Intermediate", "Expert"}
        assert record["is_compound"] in (0, 1)
        assert set(record["features"]) == set(feature_columns)
        for value in record["features"].values():
            assert isinstance(value, (int, float))
            assert not isinstance(value, bool)
        assert record["features"]["Knee_Load"] in (0, 1)
        assert record["features"]["Spine_Load"] in (0, 1)
        assert record["features"]["Overhead_Mvmt"] in (0, 1)


def test_parse_invalid_csv_reports_errors(tmp_path) -> None:
    csv_path = tmp_path / "bad.csv"
    csv_path.write_text(
        "Title,Desc,Type,BodyPart,Equipment,Level,Is_Compound,Knee_Load,Spine_Load,Overhead_Mvmt\n"
        "Good exercise,Desc,Strength,Chest,Other,Beginner,1,0,0,0\n"
        ",No title,Strength,Chest,Body Only,Beginner,0,0,0,0\n"
        "Bad level,Desc,Strength,Chest,Body Only,Guru,0,0,0,0\n"
        "Bad flag,Desc,Strength,Chest,Body Only,Beginner,0,2,0,0\n",
        encoding="utf-8",
    )
    records, errors, feature_columns = parse_dataset_csv(csv_path)

    assert len(records) == 1
    assert records[0]["equipment"] == "None"
    assert len(errors) == 3
    assert {err["row"] for err in errors} == {3, 4, 5}
    assert feature_columns == ["Knee_Load", "Spine_Load", "Overhead_Mvmt"]


def test_import_rejects_invalid_without_flag(tmp_path, session_factory) -> None:
    csv_path = tmp_path / "bad.csv"
    csv_path.write_text(
        "Title,Desc,Type,BodyPart,Equipment,Level,Is_Compound,Knee_Load,Spine_Load,Overhead_Mvmt\n"
        "Bad level,Desc,Strength,Chest,Body Only,Guru,0,0,0,0\n",
        encoding="utf-8",
    )
    with session_factory() as session, pytest.raises(DatasetValidationError):
        import_dataset(session, csv_path)


def test_full_dataset_imported_and_normalized(prepared_db, session_factory) -> None:
    with session_factory() as session:
        total = session.scalar(select(func.count()).select_from(Exercise))
        ez_count = session.scalar(
            select(func.count()).select_from(Exercise).where(Exercise.equipment == "EZ Curl Bar")
        )
        none_count = session.scalar(
            select(func.count()).select_from(Exercise).where(Exercise.equipment == "None")
        )
        legacy_equipment = session.scalar(
            select(func.count())
            .select_from(Exercise)
            .where(Exercise.equipment.in_(["E-Z Curl Bar", "Other"]))
        )
        sample = session.scalar(
            select(Exercise).where(Exercise.title == "Partner plank band row")
        )
        assert session.bind is not None

    assert total == 2909
    assert ez_count == 22
    assert none_count == 254
    assert legacy_equipment == 0
    assert sample is not None
    assert sample.equipment == "Bands"
    assert sample.desc is not None
    assert sample.features["Knee_Load"] == 0
    assert sample.features["Spine_Load"] == 0
    assert sample.features["Overhead_Mvmt"] == 0
    assert sample.features["Part_Abdominals"] == 1
    assert sample.features["Equip_Bands"] == 1


def test_import_is_idempotent(prepared_db, session_factory) -> None:
    with session_factory() as session:
        skipped = import_dataset(session, DEFAULT_CSV_PATH, if_empty=True)
        assert skipped["skipped"] is True
        assert skipped["existing"] == 2909

        report = import_dataset(session, DEFAULT_CSV_PATH)
        assert report["total_rows"] == 2909
        assert report["inserted"] == 0
        assert report["updated"] == 2909
        assert report["invalid"] == 0
        assert session.scalar(select(func.count()).select_from(Exercise)) == 2909

        # JSONB-признаки реально сохранены в PostgreSQL и доступны для запросов.
        flag_value = session.execute(
            text(
                "SELECT features->>'Spine_Load' FROM exercises WHERE title = 'Partner plank band row'"
            )
        ).scalar_one()
        assert flag_value == "0"
        features = session.execute(
            text(
                "SELECT features FROM exercises WHERE title = 'Partner plank band row'"
            )
        ).scalar_one()
        if isinstance(features, str):
            features = json.loads(features)
        assert features["Knee_Load"] == 0
