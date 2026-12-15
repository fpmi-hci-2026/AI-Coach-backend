# AI Coach Backend

Бэкенд AI-фитнес-ассистента (FastAPI + PostgreSQL 16 + SQLAlchemy 2 + Alembic).
Текущее состояние (ЛР7, Спринт 1): настроены конфигурация, подключение к БД,
ORM-модели 14 таблиц, Alembic-миграции, seed справочников и тестовых
пользователей, импорт каталога из 2909 упражнений, замороженный контракт
OpenAPI, CI с PostgreSQL, тестами, покрытием и SonarQube.

**Реализованные API-операции Спринта 1:**
`POST /api/users/register`, `POST /api/users/login`, `GET /api/users/me`,
`PUT /api/users/me/profile`, `POST /api/users/password-reset`,
`POST /api/users/password-reset/confirm`, `GET /api/workouts/form-data`,
`GET /api/exercises`, `GET /api/exercises/{exerciseId}`, а также
`GET /health` и `GET /health/db`. Контракт OpenAPI не менялся.

## Структура

| Путь | Назначение |
| ---- | ---------- |
| `app/main.py` | создание FastAPI-приложения, CORS, подключение роутеров |
| `app/api/health.py` | `GET /health` (живость) и `GET /health/db` (доступность PostgreSQL) |
| `app/api/users.py` | регистрация, вход, `me`, профиль, сброс пароля |
| `app/api/workouts.py` | `GET /api/workouts/form-data` (справочники для анкеты) |
| `app/api/exercises.py` | каталог упражнений: поиск, фильтры, пагинация, карточка |
| `app/api/deps.py` | `get_current_user` (JWT Bearer), `require_admin` (403 для не-admin) |
| `app/core/config.py` | настройки `pydantic-settings` из `.env` / переменных окружения |
| `app/core/security.py` | bcrypt-хеширование паролей, JWT HS256, токены сброса |
| `app/core/rate_limit.py` | in-process лимитер запросов (429) без Redis |
| `app/schemas/` | Pydantic-схемы запросов/ответов |
| `app/services/` | бизнес-логика пользователей и каталога |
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
| `tests/` | pytest: API auth/каталога, зависимости, сервисы, контракт, миграции, импорт, seed |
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

## Реализованные эндпоинты Спринта 1

Все ответы/ошибки — в формате FastAPI `{ "detail": ... }`. Подробные схемы —
в [`openapi/openapi.yaml`](openapi/openapi.yaml).

| Метод и путь | Доступ | Что делает | Основные статусы |
| --- | --- | --- | --- |
| `POST /api/users/register` | публичный | JSON `{name, email, password}` → `UserOut` (роль `user`, bcrypt, пустые списки профиля) | `201`, `400` дубликат email, `422`, `429` |
| `POST /api/users/login` | публичный | `application/x-www-form-urlencoded` `username` (email) + `password` → `{access_token, token_type: "bearer"}` | `200`, `401`, `422`, `429` |
| `GET /api/users/me` | Bearer | `UserOut` с `level`, `equipment[]`, `injuries[]` (без `password_hash`) | `200`, `401` |
| `PUT /api/users/me/profile` | Bearer | Частичное обновление `level`/`equipment`/`injuries`; отсутствующее или `null` поле не меняется, `[]` очищает | `200`, `400` неизвестные названия, `401`, `422` |
| `POST /api/users/password-reset` | публичный | Всегда `202`; для существующего email создаёт одноразовый токен TTL 30 мин (в БД — только SHA-256-хеш) | `202`, `422`, `429` |
| `POST /api/users/password-reset/confirm` | публичный | `{token, new_password}`; токен одноразовый, проверяются срок и использование | `200`, `400` неверный/просроченный/использованный токен, `422`, `429` |
| `GET /api/workouts/form-data` | публичный | `muscles` (17 из `exercises.body_part`), `equipment` (12), `injuries` (3), `levels`, `types` (7) | `200`, `500` «База пуста» |
| `GET /api/exercises` | публичный | `q` (поиск по `title` без учёта регистра), `body_part`, `equipment`, `level`, `type`, `skip`, `limit`; заголовок `Content-Range` | `200`, `422` |
| `GET /api/exercises/{exerciseId}` | публичный | Карточка `Exercise` | `200`, `404`, `422` |
| `GET /health`, `GET /health/db` | публичный | Живость сервиса и проверка PostgreSQL | `200` (у `/health/db` ещё `503`) |

Точные тексты `detail`:

- дубликат email при регистрации (`400`): `Пользователь с таким email уже существует`;
- неверный вход (`401`): `Неверный email или пароль`;
- отсутствующий/невалидный/просроченный JWT (`401`): `Не удалось проверить учетные данные (Токен недействителен)`;
- не администратор на admin-маршруте (`403`): `Доступ запрещён`;
- несуществующее упражнение (`404`): `Ресурс не найден`;
- неизвестный инвентарь/ограничение при обновлении профиля (`400`): `Неизвестные значения инвентаря: ...` / `Неизвестные значения ограничений: ...`;
- неверный/просроченный/использованный reset-токен (`400`): `Недействительный или просроченный токен`;
- превышение лимита запросов (`429`): `Слишком много запросов. Повторите позже.`;
- подтверждение сброса пароля (`200`): `Пароль обновлён`;
- запрос сброса (`202`): `Если аккаунт существует, письмо отправлено`.

Пароль: 8–128 символов. Для паролей длиннее 72 байт UTF-8 используется bcrypt
от SHA-256-дайджеста (в БД хранится хеш с префиксом `sha256$`), чтобы символы
после 72-го байта не терялись; обычные пароли и seed-пользователи используют
стандартный bcrypt.

### Примеры запросов

```powershell
# Регистрация
curl.exe -X POST http://127.0.0.1:8000/api/users/register ^
  -H "Content-Type: application/json" ^
  -d "{\"name\":\"Анна\",\"email\":\"anna@example.com\",\"password\":\"Password123!\"}"

# Вход (form-urlencoded)
curl.exe -X POST http://127.0.0.1:8000/api/users/login ^
  -H "Content-Type: application/x-www-form-urlencoded" ^
  -d "username=anna@example.com&password=Password123!"

# Профиль (подставьте токен из ответа login)
curl.exe http://127.0.0.1:8000/api/users/me -H "Authorization: Bearer <JWT>"

# Обновление профиля
curl.exe -X PUT http://127.0.0.1:8000/api/users/me/profile ^
  -H "Authorization: Bearer <JWT>" -H "Content-Type: application/json" ^
  -d "{\"level\":\"Beginner\",\"equipment\":[\"Body Only\",\"Dumbbell\"],\"injuries\":[\"Spine (Позвоночник)\"]}"

# Справочники и каталог
curl.exe http://127.0.0.1:8000/api/workouts/form-data
curl.exe "http://127.0.0.1:8000/api/exercises?q=press&level=Beginner&skip=0&limit=10"
curl.exe http://127.0.0.1:8000/api/exercises/1
```

`Content-Range` для каталога имеет вид `exercises 0-49/2909`; если страница
пуста — `exercises */2909` (или `exercises */0`, если ничего не найдено).
CORS уже отдаёт этот заголовок браузеру через `expose_headers`.

### Ограничение частоты и сброс пароля

- `/api/users/*` защищён простым in-process лимитером (скользящее окно,
  ключ — IP клиента + путь). Настройки: `RATE_LIMIT_ENABLED` (по умолчанию
  `true`), `RATE_LIMIT_MAX_REQUESTS=20`, `RATE_LIMIT_WINDOW_SECONDS=60`.
- Доставка писем не входит в объём ЛР7. Для локального/dev-запуска сырой токен
  сброса пишется в лог сервера (`app.services.users`) и **не возвращается** в
  HTTP-ответе; при `APP_ENV=production` токен в лог не пишется.
- Административные маршруты `/api/admin/*` и остальные операции контракта —
  Спринт 2; зависимость `require_admin` уже реализована и покрыта тестами.

## Тесты

Тесты используют отдельную БД PostgreSQL (схема пересоздаётся через Alembic,
затем выполняются seed и импорт датасета):

```powershell
$env:TEST_DATABASE_URL = "postgresql+pg8000://ai_coach:ai_coach_dev@localhost:5432/ai_coach_test"
python -m pytest -q --cov=app --cov-report=term-missing --cov-fail-under=60
```

На Спринте 1: **86 passed**, покрытие `app` — **99,36 %** (порог 60 %);
`validate_contract.py` и `openapi-spec-validator` — OK, `alembic check` —
«No new upgrade operations detected». Отдельный тест
`tests/test_contract_routes.py` сверяет реализованные маршруты и
`operationId` с замороженным `openapi.yaml`.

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
quality gate блокирует сборку. **Если секреты Sonar не заданы, шаг
сканирования пропускается с warning — quality gate не считается
подтверждённым.**

## Деплой на Render

`render.yaml` описывает web-сервис (Docker, plan free, region frankfurt,
healthcheck `/health`, `autoDeploy: true`). Для реального облачного запуска
нужны действия пользователя (аккаунт Render и секреты — локально не
выполнялись, облачного URL пока нет):

1. В Render: **New → Blueprint**, выбрать репозиторий `AI-Coach-backend`
   (файл `render.yaml` в корне).
2. Создать PostgreSQL-инстанс Render и скопировать его **External Database
   URL** в переменную `DATABASE_URL` сервиса (формат
   `postgresql+pg8000://user:password@host:port/db`; при необходимости
   заменить префикс `postgresql://` на `postgresql+pg8000://`).
3. Задать секретные переменные (`sync: false`): `SEED_ADMIN_EMAIL`,
   `SEED_ADMIN_PASSWORD`, `SEED_USER_EMAIL`, `SEED_USER_PASSWORD`,
   `CORS_ORIGINS` (через запятую: локальные origin для проверки и продовый
   домен web после его деплоя). `SECRET_KEY` Render сгенерирует сам;
   `APP_ENV=production` и `RATE_LIMIT_*` уже заданы в `render.yaml`.
4. Задеплоить; при старте контейнер сам выполнит миграции, seed и импорт
   2909 упражнений. Проверить `https://<service>.onrender.com/health`,
   `/health/db`, `/api/workouts/form-data` и `/docs`.
5. После появления URL backend передать его роли B для `NEXT_PUBLIC_API_URL`
   web, а после деплоя web добавить домен web в `CORS_ORIGINS` backend.

Секреты в репозиторий не коммитятся.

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
Спринт 1 реализован строго по контракту, `openapi.yaml` не изменялся.

## Документация

- инфраструктура: [`docs/infra.md`](docs/infra.md);
- план работ по бэкенду: `../AI-Coach.wiki/План работ по бэкенду (ЛР4).md`;
- отчёты по ЛР: `../AI-Coach.wiki/`.
