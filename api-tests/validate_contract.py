#!/usr/bin/env python3
"""Проверка OpenAPI-контракта AI Fitness Coach (базовые и «замороженные» правила).

Запуск из корня репозитория AI-Coach-backend:
    python api-tests/validate_contract.py
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
SPEC_PATH = ROOT / "openapi" / "openapi.yaml"

# Публичные служебные маршруты вне префикса /api.
ALLOWED_NON_API_PATHS = {"/health", "/health/db"}

# Ключевые договорённости заморозки контракта (ЛР7, Спринт 0).
FROZEN_OPERATION_IDS = {
    "healthCheck",
    "healthCheckDb",
    "registerUser",
    "loginUser",
    "getCurrentUser",
    "updateProfile",
    "requestPasswordReset",
    "confirmPasswordReset",
    "getFormData",
    "generateWorkout",
    "submitFeedback",
    "replaceWorkoutItem",
    "getWorkoutHistory",
    "getWorkoutStats",
    "getWorkoutById",
    "searchExercises",
    "getExerciseById",
    "listDifficultyWords",
    "createDifficultyWord",
    "getDifficultyWord",
    "updateDifficultyWord",
    "deleteDifficultyWord",
    "listInjuries",
    "createInjury",
    "getInjury",
    "updateInjury",
    "deleteInjury",
    "listEquipment",
    "createEquipment",
    "getEquipment",
    "updateEquipment",
    "deleteEquipment",
    "listSettings",
    "createSettings",
    "getSettings",
    "updateSettings",
    "deleteSettings",
    "listUsers",
    "getUser",
    "updateUserRole",
    "listAdminExercises",
    "getAdminExercise",
    "listAuditLog",
    "getAdminStats",
}


def resolve_ref(spec: dict, ref: str):
    node = spec
    for part in ref.lstrip("#/").split("/"):
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return node


def resolve_schema(spec: dict, schema: dict) -> dict:
    """Разрешает $ref и allOf (для проверки обязательных полей схем)."""
    if "$ref" in schema:
        resolved = resolve_ref(spec, schema["$ref"])
        return resolve_schema(spec, resolved) if isinstance(resolved, dict) else {}
    if "allOf" in schema:
        merged: dict = {"properties": {}, "required": []}
        for part in schema["allOf"]:
            resolved = resolve_schema(spec, part)
            merged["properties"].update(resolved.get("properties", {}))
            merged["required"].extend(resolved.get("required", []))
        return merged
    return schema


def check_frozen_contract(spec: dict) -> list[str]:
    """Проверяет поля и ограничения, зафиксированные при заморозке контракта."""
    problems: list[str] = []
    schemas = spec.get("components", {}).get("schemas", {})

    def required(schema_name: str) -> set[str]:
        schema = resolve_schema(spec, schemas.get(schema_name, {}))
        return set(schema.get("required", []))

    def prop(schema_name: str, field: str) -> dict:
        schema = resolve_schema(spec, schemas.get(schema_name, {}))
        return schema.get("properties", {}).get(field, {})

    def need_required(schema_name: str, fields: set[str]) -> None:
        missing = fields - required(schema_name)
        if missing:
            problems.append(f"{schema_name}: нет обязательных полей {sorted(missing)}")

    need_required(
        "WorkoutResponse",
        {"workout_id", "error", "message", "plan", "cooldown", "safety"},
    )
    need_required(
        "WorkoutExercise",
        {
            "id",
            "workout_item_id",
            "title",
            "desc",
            "body_part",
            "equipment",
            "level",
            "type",
            "slot_type",
            "xai",
            "safety_verified",
        },
    )
    need_required("WorkoutItemDetails", {"workout_item_id", "order", "slot_type", "is_skipped", "rating", "xai", "exercise"})
    need_required("WorkoutDetails", {"id", "date", "plan_data", "safety", "items"})
    need_required("FeedbackResult", {"success", "workout_item_id", "rating", "is_skipped", "message"})
    need_required("UserOut", {"id", "name", "email", "role", "level", "equipment", "injuries"})
    need_required("FormData", {"muscles", "equipment", "injuries", "levels", "types"})
    need_required("ReplacementResponse", {"workout_item_id", "previous_exercise", "exercise", "message"})
    need_required("WorkoutHistoryEntry", {"id", "date", "exercises_count", "exercises"})
    need_required("WorkoutStats", {"period_days", "total_workouts", "total_minutes", "avg_rating"})

    if "ProfileUpdate" not in schemas:
        problems.append("Нет схемы ProfileUpdate (PUT /api/users/me/profile)")

    # Пароль: не короче 8 символов.
    password = prop("UserCreate", "password")
    if password.get("minLength", 0) < 8:
        problems.append("UserCreate.password: minLength должен быть >= 8")
    new_password = prop("PasswordResetConfirm", "new_password")
    if new_password.get("minLength", 0) < 8:
        problems.append("PasswordResetConfirm.new_password: minLength должен быть >= 8")

    # Оценка: -1 или 1..10 (0 запрещён).
    rating = prop("FeedbackCreate", "rating")
    one_of = rating.get("oneOf", [])
    has_minus_one = any(branch.get("enum") == [-1] for branch in one_of)
    has_1_10 = any(
        branch.get("minimum") == 1 and branch.get("maximum") == 10 for branch in one_of
    )
    if not (has_minus_one and has_1_10):
        problems.append("FeedbackCreate.rating: ожидается oneOf [-1] или целое 1..10")

    # Наличие ключевых маршрутов.
    paths = spec.get("paths", {})
    expected_paths = {
        "/api/users/me/profile": "put",
        "/api/workouts/items/{workoutItemId}/replace": "post",
        "/api/admin/equipment": "get",
        "/api/admin/equipment/{equipmentId}": "put",
        "/health/db": "get",
    }
    for path, method in expected_paths.items():
        if method not in paths.get(path, {}):
            problems.append(f"Нет маршрута {method.upper()} {path}")
        elif path.startswith("/api") and "security" not in paths[path][method]:
            # Для защищённых маршрутов действует глобальный bearerAuth.
            pass

    return problems


def main() -> int:
    with SPEC_PATH.open(encoding="utf-8") as fh:
        spec = yaml.safe_load(fh)

    operations = []
    for path, item in spec.get("paths", {}).items():
        for method, op in item.items():
            if method.lower() in {"get", "post", "put", "delete", "patch"}:
                operations.append((method.upper(), path, op))

    operation_ids = [op.get("operationId") for _, _, op in operations]
    unique_ids = len(operation_ids) == len(set(operation_ids)) and all(operation_ids)

    text = SPEC_PATH.read_text(encoding="utf-8")
    refs = set(re.findall(r'\$ref: "#([^"]+)"', text))
    missing_refs = sorted(ref for ref in refs if resolve_ref(spec, ref) is None)

    missing_body = [
        f"{method} {path}"
        for method, path, op in operations
        if method in {"POST", "PUT"} and "requestBody" not in op
    ]

    missing_success = [
        f"{method} {path}"
        for method, path, op in operations
        if not any(str(code).startswith("2") for code in op.get("responses", {}))
    ]

    non_api_paths = sorted(
        path
        for path in spec.get("paths", {})
        if not path.startswith("/api/") and path not in ALLOWED_NON_API_PATHS
    )

    frozen_errors = check_frozen_contract(spec)

    known_ids = set(operation_ids)
    missing_operations = sorted(FROZEN_OPERATION_IDS - known_ids)
    unexpected_operations = sorted(known_ids - FROZEN_OPERATION_IDS)

    spec_errors: list[str] = []
    try:
        from openapi_spec_validator import validate

        validate(spec)
    except ImportError:
        print("openapi-spec-validator не установлен — проверка структуры OpenAPI пропущена")
    except Exception as exc:  # noqa: BLE001
        spec_errors.append(str(exc).splitlines()[0])

    print(
        f"paths={len(spec.get('paths', {}))} operations={len(operations)} "
        f"unique_operation_ids={unique_ids} refs={len(refs)} missing_refs={len(missing_refs)}"
    )
    print(f"POST/PUT without requestBody: {missing_body}")
    print(f"Paths outside /api (кроме health): {non_api_paths}")
    print(f"Missing frozen operationIds: {missing_operations}")
    print(f"Unexpected operationIds: {unexpected_operations}")
    print(f"Frozen contract problems: {frozen_errors}")
    print(f"OpenAPI structural errors: {spec_errors}")
    if missing_refs:
        print(f"Missing refs: {missing_refs}")
    if missing_success:
        print(f"Operations without 2xx response: {missing_success}")

    ok = (
        unique_ids
        and not missing_refs
        and not missing_body
        and not missing_success
        and not non_api_paths
        and not frozen_errors
        and not missing_operations
        and not unexpected_operations
        and not spec_errors
    )
    if ok:
        print("OpenAPI contract checks passed")
        return 0
    print("OpenAPI contract checks failed")
    return 1


if __name__ == "__main__":
    sys.exit(main())
