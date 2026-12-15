# AI Coach Backend

Бэкенд AI-фитнес-ассистента (FastAPI + PostgreSQL 16 + SQLAlchemy 2 + Alembic).
Текущее состояние (ЛР7, Спринт 0): настроены конфигурация, подключение к БД,
ORM-модели 14 таблиц, Alembic-миграции, seed справочников и тестовых
пользователей, импорт каталога из 2909 упражнений, замороженный контракт
OpenAPI и CI с PostgreSQL, тестами, покрытием и SonarQube.

## Структура

| Путь | Назначение |
| ---- | ---------- |
| `app/main.py` | создание FastAPI-приложения, CORS |
| `app/api/health.py` | `GET /health` (живость) и `GET /health/db` (доступность PostgreSQL) |
| `app/core/config.py` | настройки `pydantic-settings` из `.env` / переменных окружения |
| `app/core/security.py` | bcrypt-хеширование паролей, токены сброса |
| `app/db/` | декларативная база SQLAlchemy, engine, `SessionLocal`, `get_db` |
| `app/models/models.py` | ORM-модели 14 таблиц |
| `alembic/` | миграции Alembic (baseline `0001_initial_schema`) |
| `scripts/import_csv.py` | импорт и нормализация `data/Dataset_features.csv` (идемпотентно) |
| `scripts/seed_db.py` | seed справочников, администратора и тестового пользователя |
| `scripts/docker_entrypoint.py` | старт контейнера: миграции → seed → импорт → Uvicorn |
| `data/Dataset_features.csv` | датасет: 2909 упражнений, 41 колонка (34 признака в `features`) |
| `openapi/openapi.yaml` | замороженный контракт API (31 путь, 44 операции) |
| `db/` | эталонный SQL-файл схемы и справочных данных (для документации/psql) |
| `api-tests/validate_contract.py` | проверка структуры OpenAPI и замороженных договорённостей |
| `tests/` | pytest: health, миграции, импорт CSV, seed, безопасность, ORM |
| `.github/workflows/ci.yml` | CI: контракт → тесты на PostgreSQL → SonarQube → Docker |
| `docker-compose.yml`, `Dockerfile` | локальный запуск `api` + `db` |
| `render.yaml` | описание сервиса для Render.com |

## Локальный запуск

Требуется Python 3.11+ и PostgreSQL 16+ (или Docker).

```powershell
cd "D:\Code\BSU\P4MI\Lab1\AI-Coach-backend"
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
# отредактируйте .env: DATABASE_URL, SECRET_KEY, SEED_*_PASSWORD
```

Если PostgreSQL ещё не запущен, можно поднять только БД из compose:

```powershell
docker compose up -d db
```

Примените схему и заполните справочники/каталог:

```powershell
python -m alembic upgrade head
python scripts/seed_db.py
python scripts/import_csv.py
```

Запуск приложения:

```powershell
uvicorn app.main:app --reload
```

Проверка:

```powershell
curl.exe http://127.0.0.1:8000/health
curl.exe http://127.0.0.1:8000/health/db
python api-tests/validate_contract.py
```

Swagger UI доступен по адресу <http://127.0.0.1:8000/docs>.

### Seed пользователей

`scripts/seed_db.py` создаёт справочники (12 единиц инвентаря, 3 ограничения,
12 слов сложности, профиль весов по умолчанию) и, если заданы
`SEED_ADMIN_PASSWORD` и `SEED_USER_PASSWORD` (не короче 8 символов), —
администратора (`SEED_ADMIN_EMAIL`, роль `admin`) и тестового пользователя
(`SEED_USER_EMAIL`, роль `user`, уровень Beginner, инвентарь Body Only/Dumbbell/Bands,
ограничение Spine (Позвоночник)). Без паролей создаются только справочники.
Скрипт идемпотентен.

### Импорт датасета

`scripts/import_csv.py` читает `data/Dataset_features.csv`, валидирует строки
(обязательные поля, `Level`, `Is_Compound`, флаги `Knee_Load`/`Spine_Load`/`Overhead_Mvmt`)
и сохраняет 34 числовых признака в JSONB `exercises.features`.
Нормализация `Equipment`: `E-Z Curl Bar` → `EZ Curl Bar`, `Other` → `None`.
Повторный запуск обновляет записи по `title` и не создаёт дублей.
Флаги: `--if-empty` (пропустить, если каталог уже заполнен), `--skip-invalid`
(пропускать ошибки с отчётом), `--csv <path>`, `--database-url <url>`.

## Тесты

Тесты используют отдельную БД PostgreSQL (схема пересоздаётся через Alembic,
затем выполняются seed и импорт датасета):

```powershell
$env:TEST_DATABASE_URL = "postgresql+pg8000://ai_coach:ai_coach_dev@localhost:5432/ai_coach_test"
python -m pytest -q --cov=app --cov-report=term-missing --cov-fail-under=60
```

## Docker

```powershell
Copy-Item .env.example .env
docker compose up --build
```

Compose поднимает `api` и `db` (PostgreSQL 16). При старте API-контейнер
выполняет `alembic upgrade head`, `scripts/seed_db.py` и
`scripts/import_csv.py --if-empty`, затем запускает Uvicorn. Данные хранятся
в volume `pgdata`. Образ работает от непривилегированного пользователя
`appuser`, healthcheck обращается к `/health`.

## CI

`ci.yml` запускается на push в `master`, `main`, `develop`, `lab*`,
`feature/**` и на pull request в `master`/`main`/`develop`:

1. `contract` — валидация структуры OpenAPI и `validate_contract.py`;
2. `test` — PostgreSQL 16 как сервис, `alembic upgrade head`, `pytest` с
   покрытием и порогом 60 %, артефакты покрытия и Swagger;
3. `sonar` — сканирование SonarQube с `sonar.qualitygate.wait=true`
   (выполняется при заданных секретах `SONAR_TOKEN`/`SONAR_HOST_URL`);
4. `docker` — `docker compose config`, сборка и запуск стека, проверка
   `/health`, `/health/db`, наличия 2909 упражнений и администратора.

Job `docker` зависит от `contract`, `test` и `sonar`: падение тестов или
quality gate блокирует сборку.

## Контракт API (заморожен в Спринте 0)

- все прикладные маршруты — под `/api`; служебные — `/health`, `/health/db`;
- `POST /api/workouts/generate` возвращает `workout_id`, элементы с
  `workout_item_id`, `xai`, `safety_verified` и сводку `safety`;
- `POST /api/workouts/feedback` принимает `rating` 1–10 или `-1` (0 запрещён);
- `POST /api/workouts/items/{workoutItemId}/replace` — безопасная замена упражнения;
- `GET/PUT /api/users/me`, `PUT /api/users/me/profile` — уровень, инвентарь, ограничения;
- `GET /api/workouts/form-data` отдаёт `muscles`, `equipment`, `injuries`, `levels`, `types`;
- CRUD `/api/admin/equipment` добавлен для админки;
- пароль — от 8 до 128 символов.

Подробности и примеры — в [`openapi/openapi.yaml`](openapi/openapi.yaml).

## Документация

- инфраструктура: [`docs/infra.md`](docs/infra.md);
- план работ по бэкенду: `../AI-Coach.wiki/План работ по бэкенду (ЛР4).md`;
- отчёты по ЛР: `../AI-Coach.wiki/`.
