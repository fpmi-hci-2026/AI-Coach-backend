# Инфраструктура AI Coach Backend

Документ описывает контейнерное окружение, CI/CD и публикацию бэкенда.
Актуализировано в ЛР7 (Спринт 0): добавлены Alembic-миграции, PostgreSQL,
seed/импорт датасета и исправленный CI.

## Состав репозитория

| Путь | Назначение |
| ---- | ---------- |
| `app/` | FastAPI-приложение (config, db, models, api) |
| `alembic/` | миграции Alembic (`0001_initial_schema` — 14 таблиц) |
| `scripts/` | `import_csv.py`, `seed_db.py`, `docker_entrypoint.py`, `export_openapi.py` |
| `data/` | `Dataset_features.csv` (2909 упражнений) |
| `tests/` | тесты `pytest` (PostgreSQL, миграции, импорт, seed) |
| `openapi/openapi.yaml` | замороженный контракт API |
| `db/` | эталонный SQL-файл схемы и справочных данных |
| `api-tests/` | проверка контракта и smoke-тесты |
| `Dockerfile` | образ бэкенда (миграции + seed + импорт при старте) |
| `docker-compose.yml` | локальный запуск `api` и `db` |
| `.github/workflows/ci.yml` | CI: контракт → тесты → SonarQube → Docker |
| `.github/workflows/release.yml` | публикация образа в GHCR по тегу `v*` |
| `render.yaml` | описание сервиса для Render.com |
| `sonar-project.properties` | настройки SonarQube для project key `ai-coach-backend` |

## Локальный запуск

```powershell
cd "D:\Code\BSU\P4MI\Lab1\AI-Coach-backend"
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
docker compose up -d db          # или локальный PostgreSQL
python -m alembic upgrade head
python scripts/seed_db.py
python scripts/import_csv.py
uvicorn app.main:app --reload
```

Проверка:

```powershell
curl.exe http://127.0.0.1:8000/health
curl.exe http://127.0.0.1:8000/health/db
python api-tests/validate_contract.py
python -m pytest -q --cov=app --cov-report=term-missing --cov-fail-under=60
```

## Docker

```powershell
Copy-Item .env.example .env
docker compose config --quiet
docker compose up --build
```

| Сервис | Образ | Порт | Назначение |
| ------ | ----- | ---- | ---------- |
| `api` | локальная сборка `Dockerfile` | `8000` | FastAPI |
| `db` | `postgres:16-alpine` | `5432` (`POSTGRES_PORT`) | PostgreSQL |

При старте контейнера `api` выполняется `scripts/docker_entrypoint.py`:
`alembic upgrade head` → `scripts/seed_db.py` → `scripts/import_csv.py --if-empty`
→ `uvicorn`. Справочники и пользователи создаются, если заданы
`SEED_ADMIN_PASSWORD`/`SEED_USER_PASSWORD` (в `.env`); без них создаются только
справочники и импортируется датасет. Повторный запуск безопасен
(идемпотентность обеспечивается скриптами и `--if-empty`). Данные хранятся в
volume `pgdata`.

Образ работает от непривилегированного пользователя `appuser`, healthcheck
обращается к `/health`.

## CI

`ci.yml` запускается на push в `master`, `main`, `develop`, `lab*`,
`feature/**` и на pull request в `master`/`main`/`develop`.

| Job | Что делает |
| --- | --- |
| `contract` | `openapi-spec-validator` + `python api-tests/validate_contract.py` |
| `test` | PostgreSQL 16 сервис, `alembic upgrade head`, `pytest --cov=app --cov-fail-under=60`, артефакты `coverage-report` и `swagger-spec` |
| `sonar` | `SonarSource/sonarqube-scan-action@v5`, `-Dsonar.qualitygate.wait=true` |
| `docker` | `docker compose config`, `docker compose up -d --build --wait`, проверка `/health`, `/health/db`, 2909 упражнений и администратора, остановка стека |

Job `docker` зависит от `contract`, `test` и `sonar`: если контракт, тесты
или quality gate упали, образ не собирается и стек не запускается.

### SonarQube

Для сканирования нужны секреты репозитория:

| Секрет | Назначение |
| ------ | ---------- |
| `SONAR_TOKEN` | токен пользователя SonarQube |
| `SONAR_HOST_URL` | адрес сервера (для SonarCloud — `https://sonarcloud.io`) |

`sonar-project.properties` содержит `sonar.qualitygate.wait=true`, поэтому job
завершается ошибкой при непройденном quality gate. Пока секрет `SONAR_TOKEN`
не добавлен, шаг сканирования пропускается с предупреждением в логе job
`sonar`; после добавления секретов quality gate блокирует сборку.

## Публикация и деплой

`release.yml` запускается по тегу `v*`: собирает образ и публикует его в
`ghcr.io/<owner>/<repo>` с тегами версии и `latest` (используется встроенный
`GITHUB_TOKEN`).

`render.yaml` описывает web-сервис (runtime: Docker, plan: free,
healthcheck: `/health`). Переменные `DATABASE_URL`, `SEED_*_PASSWORD`,
`SEED_*_EMAIL`, `CORS_ORIGINS` задаются в панели Render (`sync: false`),
`SECRET_KEY` генерируется Render (`generateValue: true`). При старте
контейнер сам применяет миграции, seed и импорт датасета.
