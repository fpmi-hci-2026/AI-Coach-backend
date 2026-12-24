# Инфраструктура AI Coach Backend

Документ описывает контейнерное окружение, CI/CD и публикацию бэкенда.
Актуализировано в ЛР8: добавлены workouts/admin API, MCP-сервер на PostgreSQL,
169 тестов (покрытие 97,24 %), сервис `mcp` в Docker Compose и запуск
Docker smoke независимо от статуса SonarQube при отсутствии секретов.

## Состав репозитория

| Путь | Назначение |
| ---- | ---------- |
| `app/` | FastAPI-приложение (config, db, models, schemas, services, api) |
| `app/api/users.py` | регистрация, вход (JWT), `me`, профиль, восстановление пароля |
| `app/api/workouts.py` | `form-data`, generate, feedback, replace, детали, история, статистика |
| `app/api/admin.py` | CRUD справочников/настроек, пользователи, упражнения, аудит, статистика |
| `app/api/exercises.py` | `GET /api/exercises`, `GET /api/exercises/{exerciseId}` |
| `app/api/deps.py` | `get_current_user`, `require_admin` |
| `app/core/rate_limit.py` | in-process лимитер `/api/users/*` (429) |
| `app/schemas/`, `app/services/` | Pydantic-схемы и бизнес-логика (recommender, workouts, admin, audit) |
| `mcp_server/` | MCP-сервер на PostgreSQL (`core.py` + FastMCP `server.py`) |
| `alembic/` | миграции Alembic (`0001_initial_schema` — 14 таблиц) |
| `scripts/` | `import_csv.py`, `seed_db.py`, `docker_entrypoint.py`, `export_openapi.py` |
| `data/` | `Dataset_features.csv` (2909 упражнений) |
| `tests/` | тесты `pytest` (PostgreSQL, миграции, импорт, seed, workouts, admin, MCP) |
| `openapi/openapi.yaml` | замороженный контракт API (31 путь / 44 операции) |
| `db/` | эталонный SQL-файл схемы и справочных данных |
| `api-tests/` | проверка контракта и smoke-тесты |
| `Dockerfile` | образ бэкенда (миграции + seed + импорт при старте) |
| `docker-compose.yml` | локальный запуск `api`, `db` и `mcp` |
| `.github/workflows/ci.yml` | CI: контракт → тесты → SonarQube → Docker |
| `.github/workflows/release.yml` | публикация образа в GHCR по тегу `v*` |
| `render.yaml` | описание сервиса для Render.com |
| `sonar-project.properties` | настройки SonarQube для project key `ai-coach-backend` |

## Локальный запуск

```powershell
cd AI-Coach-backend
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
| `mcp` | локальная сборка `Dockerfile` | `8001` | MCP-сервер (streamable-http, `/mcp`) |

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
| `docker` | `docker compose config`, `docker compose up -d --build --wait` (api+db+mcp), проверка `/health`, `/health/db`, 2909 упражнений и администратора, остановка стека |

Job `docker` зависит от `contract` и `test`; job `sonar` остаётся в пайплайне
и не блокирует Docker smoke при отсутствии секретов. При наличии
`SONAR_TOKEN`/`SONAR_HOST_URL` сканирование выполняется с
`sonar.qualitygate.wait=true`; **quality gate не считается подтверждённым,
пока секреты не заданы**.

### SonarQube

Для сканирования нужны секреты репозитория:

| Секрет | Назначение |
| ------ | ---------- |
| `SONAR_TOKEN` | токен пользователя SonarQube |
| `SONAR_HOST_URL` | адрес сервера (для SonarCloud — `https://sonarcloud.io`) |

`sonar-project.properties` содержит `sonar.qualitygate.wait=true`, поэтому job
завершается ошибкой при непройденном quality gate. Пока секрет `SONAR_TOKEN`
не добавлен, шаг сканирования пропускается с предупреждением в логе job
`sonar`.

## Переменные окружения

| Переменная | По умолчанию | Назначение |
| --- | --- | --- |
| `APP_ENV` | `local` | `production`/`prod` отключает запись токена сброса пароля в лог сервера |
| `SECRET_KEY` | `change-me-in-production` | подпись JWT HS256 (обязательно заменить в production) |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `10080` | срок JWT (7 дней) |
| `RESET_TOKEN_TTL_MINUTES` | `30` | срок одноразового токена сброса пароля |
| `RATE_LIMIT_ENABLED` | `true` | включить in-process лимитер `/api/users/*` |
| `RATE_LIMIT_MAX_REQUESTS` | `20` | запросов на IP+путь за окно |
| `RATE_LIMIT_WINDOW_SECONDS` | `60` | размер окна в секундах |
| `CORS_ORIGINS` | локальные origin | список origin через запятую (включает продовый домен web) |
| `MCP_TRANSPORT` | `stdio` | транспорт MCP: `stdio` или `http` (streamable-http) |
| `MCP_HOST` | `127.0.0.1` | адрес HTTP-транспорта MCP |
| `MCP_PORT` | `8001` | порт HTTP-транспорта MCP (не конфликтует с API 8000) |
| `MCP_ACTOR` | `mcp-agent` | имя актора в `agent_audit_log` |

Доставка писем для сброса пароля в объём ЛР7 не входит: в local/dev сырой
токен пишется в лог сервера (`app.services.users`) и не возвращается в
HTTP-ответе; при `APP_ENV=production` токен не логируется. В БД хранится
только SHA-256-хеш токена.

## Публикация и деплой

`release.yml` запускается по тегу `v*`: собирает образ и публикует его в
`ghcr.io/<owner>/<repo>` с тегами версии и `latest` (используется встроенный
`GITHUB_TOKEN`).

`render.yaml` описывает web-сервис (runtime: Docker, plan: free,
healthcheck: `/health`). Переменные `DATABASE_URL`, `SEED_*_PASSWORD`,
`SEED_*_EMAIL`, `CORS_ORIGINS` задаются в панели Render (`sync: false`),
`SECRET_KEY` генерируется Render (`generateValue: true`), `APP_ENV=production`
и `RATE_LIMIT_*` заданы явно. При старте контейнер сам применяет миграции,
seed и импорт датасета.

### Состояние деплоя на Render

Бэкенд задеплоен на Render: <https://ai-coach-backend-8im3.onrender.com>.
Health-check'и `/health` и `/health/db` работают:

- <https://ai-coach-backend-8im3.onrender.com/health>
- <https://ai-coach-backend-8im3.onrender.com/health/db>

MCP-сервер на Render не задеплоен: `render.yaml` содержит только web-сервис
`ai-coach-backend`, а `mcp_server/` запускается локально или в Docker Compose
отдельным сервисом `mcp` (streamable-http, порт 8001).

На бесплатном тарифе Render сервис может засыпать при простое; первый запрос
после паузы может быть медленнее (холодный старт).

### Как задеплоить на Render (если сервис пересоздаётся)

1. **New → Blueprint** → выбрать `fpmi-hci-2026/AI-Coach-backend`, Render
   прочитает `render.yaml`.
2. Создать PostgreSQL в Render и прописать его External Database URL в
   `DATABASE_URL` сервиса, заменив `postgresql://` на `postgresql+pg8000://`.
3. Задать `SEED_ADMIN_EMAIL`, `SEED_ADMIN_PASSWORD`, `SEED_USER_EMAIL`,
   `SEED_USER_PASSWORD`, `CORS_ORIGINS` (локальные origin + домен web после
   его деплоя). `SECRET_KEY` генерируется Render.
4. Дождаться деплоя и проверить:
   `GET https://ai-coach-backend-8im3.onrender.com/health`,
   `GET https://ai-coach-backend-8im3.onrender.com/health/db`,
   `GET https://ai-coach-backend-8im3.onrender.com/api/workouts/form-data`,
   `GET https://ai-coach-backend-8im3.onrender.com/docs`.
5. Для web-фронтенда указать
   `NEXT_PUBLIC_API_URL=https://ai-coach-backend-8im3.onrender.com`; после
   деплоя web добавить его домен в `CORS_ORIGINS`, затем передеплоить backend.

## Дополнительные проверки

- `python api-tests/validate_contract.py` — `paths=31 operations=44`,
  замороженные правила без ошибок (контракт в ЛР8 не изменялся);
- `python -m openapi_spec_validator openapi/openapi.yaml` — OK;
- `python -m pytest -q --cov=app --cov-fail-under=60` — 169 passed, покрытие
  `app` 97,24 % (на временном PostgreSQL 17, порт 55432);
- `python -m alembic check` — «No new upgrade operations detected»;
- новые таблицы/миграции в рамках ЛР8 не требовались (использованы
  существующие таблицы, `xai`/`safety` хранятся в `workout_history.plan_data`);
- MCP проверен официальным Python MCP-клиентом (stdio и streamable-http) и
  MCP Inspector CLI (`tools/list`); фактические проверки — в отчёте ЛР8.
