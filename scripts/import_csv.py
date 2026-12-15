#!/usr/bin/env python3
"""Импорт каталога упражнений из data/Dataset_features.csv в PostgreSQL.

Запуск из корня репозитория AI-Coach-backend:
    python scripts/import_csv.py
    python scripts/import_csv.py --if-empty
    python scripts/import_csv.py --csv data/Dataset_features.csv --skip-invalid

Скрипт идемпотентен: упражнения сопоставляются по названию (title) и
обновляются при повторном запуске, дубликаты не создаются.
"""

from __future__ import annotations

import argparse
import csv
import sys
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import create_engine, func, select  # noqa: E402
from sqlalchemy.orm import Session, sessionmaker  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.models import Exercise  # noqa: E402

DEFAULT_CSV_PATH = ROOT / "data" / "Dataset_features.csv"
EXPECTED_DATASET_ROWS = 2909

ALLOWED_LEVELS = ("Beginner", "Intermediate", "Expert")

# Нормализация значений Equipment из датасета к справочнику equipment.
# E-Z Curl Bar -> EZ Curl Bar, Other -> None (в справочнике оборудования — None).
_NORMALIZED_EQUIPMENT = [
    "Body Only",
    "Dumbbell",
    "Barbell",
    "EZ Curl Bar",
    "Cable",
    "Machine",
    "Kettlebells",
    "Bands",
    "Medicine Ball",
    "Exercise Ball",
    "Foam Roll",
    "None",
]
_EQUIPMENT_BY_LOWER = {name.lower(): name for name in _NORMALIZED_EQUIPMENT}
EQUIPMENT_ALIASES = {
    "e-z curl bar": "EZ Curl Bar",
    "ez curl bar": "EZ Curl Bar",
    "other": "None",
    "none": "None",
}

# Признаки начинаются с Knee_Load и идут до конца CSV (флаги безопасности,
# Level_Num/Level_Score, Part_* и Equip_* — one-hot/бинарные признаки модели).
FIRST_FEATURE_COLUMN = "Knee_Load"


class DatasetValidationError(ValueError):
    """Ошибка валидации CSV: содержит список проблемных строк."""

    def __init__(self, errors: list[dict[str, Any]]):
        self.errors = errors
        preview = "; ".join(
            f"строка {e['row']} ({e.get('title', '?')}): {e['error']}" for e in errors[:5]
        )
        super().__init__(f"Найдено ошибок в CSV: {len(errors)}. {preview}")


def normalize_equipment(value: str) -> str:
    """Приводит Equipment к каноническому названию справочника."""
    cleaned = " ".join((value or "").strip().split())
    lower = cleaned.lower()
    if lower in _EQUIPMENT_BY_LOWER:
        return _EQUIPMENT_BY_LOWER[lower]
    return EQUIPMENT_ALIASES.get(lower, cleaned)


def normalize_text(value: str | None) -> str:
    return " ".join((value or "").strip().split())


def _parse_binary(value: str) -> int:
    cleaned = value.strip().lower()
    if cleaned in {"1", "true"}:
        return 1
    if cleaned in {"0", "false"}:
        return 0
    raise ValueError(f"ожидается 0/1, получено {value!r}")


def _parse_feature_value(value: str, column: str) -> int | float:
    cleaned = (value or "").strip()
    if cleaned == "":
        raise ValueError(f"пустое значение признака {column}")
    low = cleaned.lower()
    if low == "true":
        return 1
    if low == "false":
        return 0
    try:
        return int(cleaned)
    except ValueError:
        pass
    try:
        return float(cleaned)
    except ValueError as exc:
        raise ValueError(f"нечисловое значение признака {column}: {value!r}") from exc


def parse_dataset_csv(csv_path: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    """Читает и валидирует CSV.

    Возвращает (records, errors, feature_columns). Ошибочные строки не попадают
    в records, а описываются в errors (номер строки, title, причина).
    """
    records: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []

    with csv_path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        if not reader.fieldnames:
            raise DatasetValidationError(
                [{"row": 0, "title": "", "error": "файл пуст или не содержит заголовка"}]
            )
        header = list(reader.fieldnames)
        if FIRST_FEATURE_COLUMN not in header:
            raise DatasetValidationError(
                [
                    {
                        "row": 0,
                        "title": "",
                        "error": f"в CSV нет колонки {FIRST_FEATURE_COLUMN}",
                    }
                ]
            )
        feature_columns = header[header.index(FIRST_FEATURE_COLUMN) :]

        for row_number, row in enumerate(reader, start=2):
            title = normalize_text(row.get("Title"))
            try:
                if not title:
                    raise ValueError("пустое поле Title")
                type_ = normalize_text(row.get("Type"))
                body_part = normalize_text(row.get("BodyPart"))
                equipment = normalize_equipment(row.get("Equipment", ""))
                level = normalize_text(row.get("Level"))
                if not type_:
                    raise ValueError("пустое поле Type")
                if not body_part:
                    raise ValueError("пустое поле BodyPart")
                if not equipment:
                    raise ValueError("пустое поле Equipment")
                if level not in ALLOWED_LEVELS:
                    raise ValueError(f"недопустимый Level: {level!r}")

                is_compound = _parse_binary(row.get("Is_Compound", ""))
                if is_compound not in (0, 1):
                    raise ValueError("Is_Compound должен быть 0 или 1")

                features: dict[str, int | float] = {}
                for column in feature_columns:
                    features[column] = _parse_feature_value(row.get(column, ""), column)
                for flag in ("Knee_Load", "Spine_Load", "Overhead_Mvmt"):
                    if flag in features and features[flag] not in (0, 1):
                        raise ValueError(f"флаг безопасности {flag} должен быть 0 или 1")

                desc_raw = (row.get("Desc") or "").strip()
                records.append(
                    {
                        "title": title,
                        "desc": desc_raw or None,
                        "body_part": body_part,
                        "equipment": equipment,
                        "level": level,
                        "type": type_,
                        "is_compound": is_compound,
                        "features": features,
                    }
                )
            except ValueError as exc:
                errors.append({"row": row_number, "title": title, "error": str(exc)})

    return records, errors, feature_columns


def import_dataset(
    session: Session,
    csv_path: Path,
    *,
    skip_invalid: bool = False,
    if_empty: bool = False,
) -> dict[str, Any]:
    """Импортирует упражнения в БД (upsert по title). Коммитит транзакцию."""
    existing_count = session.scalar(select(func.count()).select_from(Exercise)) or 0
    if if_empty and existing_count > 0:
        return {
            "skipped": True,
            "reason": "exercises table is not empty",
            "existing": existing_count,
            "total_rows": 0,
            "inserted": 0,
            "updated": 0,
            "invalid": 0,
            "equipment_counts": {},
            "errors": [],
            "feature_columns": [],
            "skipped_rows": 0,
        }

    records, errors, feature_columns = parse_dataset_csv(csv_path)
    if errors and not skip_invalid:
        raise DatasetValidationError(errors)

    existing = {exercise.title: exercise for exercise in session.scalars(select(Exercise))}
    inserted = 0
    updated = 0
    seen_titles: set[str] = set()
    equipment_counter: Counter[str] = Counter()

    for record in records:
        title = record["title"]
        # При дубликате title внутри CSV обновляем ту же запись, а не создаём вторую.
        exercise = existing.get(title)
        if exercise is None:
            exercise = Exercise(title=title)
            session.add(exercise)
            existing[title] = exercise
            inserted += 1
        elif title in seen_titles:
            updated += 1
        else:
            updated += 1
        seen_titles.add(title)

        exercise.desc = record["desc"]
        exercise.body_part = record["body_part"]
        exercise.equipment = record["equipment"]
        exercise.level = record["level"]
        exercise.type = record["type"]
        exercise.is_compound = record["is_compound"]
        exercise.features = record["features"]
        equipment_counter[record["equipment"]] += 1

    session.commit()
    return {
        "skipped": False,
        "total_rows": len(records) + len(errors),
        "inserted": inserted,
        "updated": updated,
        "invalid": len(errors),
        "skipped_rows": len(errors) if skip_invalid else 0,
        "equipment_counts": dict(sorted(equipment_counter.items())),
        "errors": errors,
        "feature_columns": feature_columns,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Импорт каталога упражнений из CSV")
    parser.add_argument("--csv", type=Path, default=DEFAULT_CSV_PATH, help="Путь к CSV")
    parser.add_argument("--database-url", default=None, help="Переопределить DATABASE_URL")
    parser.add_argument(
        "--if-empty",
        action="store_true",
        help="Ничего не делать, если в таблице exercises уже есть записи",
    )
    parser.add_argument(
        "--skip-invalid",
        action="store_true",
        help="Пропускать некорректные строки вместо аварийного завершения",
    )
    args = parser.parse_args(argv)

    csv_path = args.csv if args.csv.is_absolute() else (ROOT / args.csv)
    if not csv_path.exists():
        print(f"CSV-файл не найден: {csv_path}", file=sys.stderr)
        return 1

    settings = get_settings()
    database_url = args.database_url or settings.database_url
    engine = create_engine(database_url)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    try:
        with factory() as session:
            report = import_dataset(
                session,
                csv_path,
                skip_invalid=args.skip_invalid,
                if_empty=args.if_empty,
            )
    except DatasetValidationError as exc:
        print(str(exc), file=sys.stderr)
        for err in exc.errors[:20]:
            print(
                f"  строка {err['row']}: {err['title'] or '<без названия>'} — {err['error']}",
                file=sys.stderr,
            )
        return 1
    except Exception as exc:  # pragma: no cover - инфраструктурные ошибки
        print(f"Ошибка импорта: {exc}", file=sys.stderr)
        return 1

    if report["skipped"]:
        print(
            f"Импорт пропущен: в таблице exercises уже {report['existing']} записей "
            "(--if-empty)."
        )
        return 0

    print(
        f"CSV: {csv_path.name}; строк: {report['total_rows']}; "
        f"добавлено: {report['inserted']}; обновлено: {report['updated']}; "
        f"ошибок: {report['invalid']}"
    )
    if report["total_rows"] != EXPECTED_DATASET_ROWS:
        print(
            f"Предупреждение: ожидалось {EXPECTED_DATASET_ROWS} строк датасета, "
            f"обработано {report['total_rows']}.",
            file=sys.stderr,
        )
    print(f"Признаков в features: {len(report['feature_columns'])}")
    print("Распределение по Equipment после нормализации:")
    for name, count in report["equipment_counts"].items():
        print(f"  {name}: {count}")
    if report["invalid"]:
        print("Пропущенные строки (первые 20):", file=sys.stderr)
        for err in report["errors"][:20]:
            print(
                f"  строка {err['row']}: {err['title'] or '<без названия>'} — {err['error']}",
                file=sys.stderr,
            )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
