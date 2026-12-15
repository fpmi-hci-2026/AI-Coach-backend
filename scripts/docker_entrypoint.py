#!/usr/bin/env python3
"""Точка входа контейнера: миграции → seed → импорт датасета → Uvicorn.

Управляется переменными окружения:
- RUN_MIGRATIONS (по умолчанию true)
- RUN_SEED (по умолчанию true)
- IMPORT_DATASET (по умолчанию true; импорт выполняется, только если каталог пуст)
- PORT (по умолчанию 8000)
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _enabled(name: str, default: bool = True) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() not in {"0", "false", "no", "off"}


def _run(command: list[str]) -> None:
    print("+", " ".join(command), flush=True)
    subprocess.run(command, cwd=ROOT, check=True)


def main() -> None:
    if _enabled("RUN_MIGRATIONS"):
        _run([sys.executable, "-m", "alembic", "upgrade", "head"])

    if _enabled("RUN_SEED"):
        _run([sys.executable, str(ROOT / "scripts" / "seed_db.py")])

    if _enabled("IMPORT_DATASET"):
        _run([sys.executable, str(ROOT / "scripts" / "import_csv.py"), "--if-empty"])

    port = os.getenv("PORT", "8000")
    uvicorn_cmd = [
        sys.executable,
        "-m",
        "uvicorn",
        "app.main:app",
        "--host",
        "0.0.0.0",
        "--port",
        port,
    ]
    print("+", " ".join(uvicorn_cmd), flush=True)
    os.execvp(sys.executable, uvicorn_cmd)


if __name__ == "__main__":
    main()
