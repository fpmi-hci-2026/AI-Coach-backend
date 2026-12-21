"""Проверка соответствия реализованных маршрутов замороженному OpenAPI."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import yaml

from app.main import app

ROOT = Path(__file__).resolve().parents[1]
SPEC_PATH = ROOT / "openapi" / "openapi.yaml"

IMPLEMENTED_OPERATIONS = {
    ("GET", "/health", "healthCheck"),
    ("GET", "/health/db", "healthCheckDb"),
    ("POST", "/api/users/register", "registerUser"),
    ("POST", "/api/users/login", "loginUser"),
    ("GET", "/api/users/me", "getCurrentUser"),
    ("PUT", "/api/users/me/profile", "updateProfile"),
    ("POST", "/api/users/password-reset", "requestPasswordReset"),
    ("POST", "/api/users/password-reset/confirm", "confirmPasswordReset"),
    ("GET", "/api/workouts/form-data", "getFormData"),
    ("POST", "/api/workouts/generate", "generateWorkout"),
    ("POST", "/api/workouts/feedback", "submitFeedback"),
    ("POST", "/api/workouts/items/{workoutItemId}/replace", "replaceWorkoutItem"),
    ("GET", "/api/workouts/history", "getWorkoutHistory"),
    ("GET", "/api/workouts/stats", "getWorkoutStats"),
    ("GET", "/api/workouts/{workoutId}", "getWorkoutById"),
    ("GET", "/api/exercises", "searchExercises"),
    ("GET", "/api/exercises/{exerciseId}", "getExerciseById"),
    ("GET", "/api/admin/difficulty-words", "listDifficultyWords"),
    ("POST", "/api/admin/difficulty-words", "createDifficultyWord"),
    ("GET", "/api/admin/difficulty-words/{wordId}", "getDifficultyWord"),
    ("PUT", "/api/admin/difficulty-words/{wordId}", "updateDifficultyWord"),
    ("DELETE", "/api/admin/difficulty-words/{wordId}", "deleteDifficultyWord"),
    ("GET", "/api/admin/injuries", "listInjuries"),
    ("POST", "/api/admin/injuries", "createInjury"),
    ("GET", "/api/admin/injuries/{injuryId}", "getInjury"),
    ("PUT", "/api/admin/injuries/{injuryId}", "updateInjury"),
    ("DELETE", "/api/admin/injuries/{injuryId}", "deleteInjury"),
    ("GET", "/api/admin/equipment", "listEquipment"),
    ("POST", "/api/admin/equipment", "createEquipment"),
    ("GET", "/api/admin/equipment/{equipmentId}", "getEquipment"),
    ("PUT", "/api/admin/equipment/{equipmentId}", "updateEquipment"),
    ("DELETE", "/api/admin/equipment/{equipmentId}", "deleteEquipment"),
    ("GET", "/api/admin/settings", "listSettings"),
    ("POST", "/api/admin/settings", "createSettings"),
    ("GET", "/api/admin/settings/{settingId}", "getSettings"),
    ("PUT", "/api/admin/settings/{settingId}", "updateSettings"),
    ("DELETE", "/api/admin/settings/{settingId}", "deleteSettings"),
    ("GET", "/api/admin/users", "listUsers"),
    ("GET", "/api/admin/users/{userId}", "getUser"),
    ("PUT", "/api/admin/users/{userId}", "updateUserRole"),
    ("GET", "/api/admin/exercises", "listAdminExercises"),
    ("GET", "/api/admin/exercises/{exerciseId}", "getAdminExercise"),
    ("GET", "/api/admin/audit-log", "listAuditLog"),
    ("GET", "/api/admin/stats", "getAdminStats"),
}

HTTP_METHODS = {"get", "post", "put", "delete", "patch"}


def _runtime_operations() -> dict[tuple[str, str], dict]:
    schema = app.openapi()
    operations: dict[tuple[str, str], dict] = {}
    for path, item in schema["paths"].items():
        for method, operation in item.items():
            if method.lower() in HTTP_METHODS:
                operations[(method.upper(), path)] = operation
    return operations


def test_implemented_routes_match_openapi_operation_ids() -> None:
    spec = yaml.safe_load(SPEC_PATH.read_text(encoding="utf-8"))
    runtime_ops = _runtime_operations()

    for method, path, operation_id in IMPLEMENTED_OPERATIONS:
        operation = runtime_ops.get((method, path))
        assert operation is not None, f"маршрут {method} {path} не реализован"
        assert operation.get("operationId") == operation_id

        spec_op = spec["paths"].get(path, {}).get(method.lower())
        assert spec_op is not None, f"{method} {path} отсутствует в openapi.yaml"
        assert spec_op["operationId"] == operation_id

    # Все реализованные маршруты должны быть описаны в замороженном контракте.
    assert set(runtime_ops) == {(method, path) for method, path, _ in IMPLEMENTED_OPERATIONS}
    for method, path in runtime_ops:
        assert path in spec["paths"], f"лишний путь {path}"
        assert method.lower() in spec["paths"][path], f"лишний метод {method} {path}"


def test_success_status_codes_match_contract() -> None:
    runtime_ops = _runtime_operations()
    assert "201" in runtime_ops[("POST", "/api/users/register")]["responses"]
    assert "200" in runtime_ops[("POST", "/api/users/login")]["responses"]
    assert "202" in runtime_ops[("POST", "/api/users/password-reset")]["responses"]
    assert "200" in runtime_ops[("POST", "/api/users/password-reset/confirm")]["responses"]
    assert "200" in runtime_ops[("GET", "/api/exercises")]["responses"]
    assert "200" in runtime_ops[("GET", "/api/exercises/{exerciseId}")]["responses"]
    assert "200" in runtime_ops[("POST", "/api/workouts/generate")]["responses"]
    assert "201" in runtime_ops[("POST", "/api/admin/injuries")]["responses"]
    assert "201" in runtime_ops[("POST", "/api/admin/equipment")]["responses"]
    assert "201" in runtime_ops[("POST", "/api/admin/settings")]["responses"]
    assert "201" in runtime_ops[("POST", "/api/admin/difficulty-words")]["responses"]


def test_validate_contract_script_passes() -> None:
    result = subprocess.run(
        [sys.executable, str(ROOT / "api-tests" / "validate_contract.py")],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "OpenAPI contract checks passed" in result.stdout
