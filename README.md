# AI Coach Backend

Бэкенд AI-фитнес-ассистента (FastAPI + PostgreSQL 16 + SQLAlchemy 2 + Alembic + MCP).
Текущее состояние (ЛР8): реализованы все 44 операции замороженного контракта
OpenAPI (31 путь) — аккаунты/JWT/профиль/сброс пароля, справочники и каталог,
безопасная генерация плана (SafetyFilter + k-NN/веса + TemplateEngine + XAI),
обратная связь, замена упражнения, история, статистика, полная админка
(`/api/admin/*`) с аудитом, а также MCP-сервер на PostgreSQL проекта
(4 tool, 3 resource, 3 prompt).

## Структура

| Путь | Назначение |
| ---- | ---------- |
| `app/main.py` | создание FastAPI-приложения, CORS, подключение роутеров |
| `app/api/health.py` | `GET /health` (живость) и `GET /health/db` (доступность PostgreSQL) |
| `app/api/users.py` | регистрация, вход, `me`, профиль, сброс пароля |
| `app/api/workouts.py` | `form-data`, генерация, feedback, замена, детали, история, статистика |
| `app/api/exercises.py` | каталог упражнений: поиск, фильтры, пагинация, карточка |
| `app/api/admin.py` | CRUD справочников, профили весов, пользователи, упражнения, аудит, статистика |
| `app/api/deps.py` | `get_current_user` (JWT Bearer), `require_admin` (403 для не-admin) |
| `app/core/config.py` | настройки `pydantic-settings` из `.env` / переменных окружения |
| `app/core/security.py` | bcrypt-хеширование паролей, JWT HS256, токены сброса |
| `app/core/rate_limit.py` | in-process лимитер запросов (429) без Redis |
| `app/schemas/` | Pydantic-схемы запросов/ответов (`users`, `catalog`, `workouts`, `admin`) |
| `app/services/users.py` | пользователи, профиль, сброс пароля |
| `app/services/catalog.py` | справочники и каталог упражнений |
| `app/services/recommender.py` | `SafetyFilter`, `RecommenderSystem` (k-NN/веса/слова сложности), `TemplateEngine`, XAI |
| `app/services/workouts.py` | генерация и сохранение плана, feedback, замена, история, статистика |
| `app/services/admin.py` | CRUD справочников/настроек/пользователей, аудит, статистика админки |
| `app/services/audit.py` | запись в `agent_audit_log` с маскированием секретов |
| `app/db/` | декларативная база SQLAlchemy, engine, `SessionLocal`, `get_db` |
| `app/models/models.py` | ORM-модели 14 таблиц |
| `mcp_server/core.py` | бизнес-ядро MCP поверх PostgreSQL и сервисов backend |
| `mcp_server/server.py` | FastMCP-адаптер: 4 tool, 3 resource, 3 prompt (stdio / streamable-http) |
| `alembic/` | миграции Alembic (baseline `0001_initial_schema`) |
| `scripts/import_csv.py` | импорт и нормализация `data/Dataset_features.csv` (идемпотентно) |
| `scripts/seed_db.py` | seed справочников, администратора и тестового пользователя |
| `scripts/docker_entrypoint.py` | старт контейнера: миграции → seed → импорт → Uvicorn |
| `data/Dataset_features.csv` | датасет: 2909 упражнений, 41 колонка (34 признака в `features`) |
| `openapi/openapi.yaml` | замороженный контракт API (31 путь, 44 операции; в ЛР8 не изменялся) |
| `api-tests/validate_contract.py` | проверка структуры OpenAPI и замороженных договорённостей |
| `tests/` | pytest: auth, каталог, тренировки, ядро подбора, админка, MCP, контракт, миграции, импорт, seed |
| `.github/workflows/ci.yml` | CI: контракт → тесты на PostgreSQL → SonarQube → Docker |
| `docker-compose.yml`, `Dockerfile` | локальный запуск `api` + `db` + `mcp` |
| `render.yaml` | описание сервиса для Render.com |

## Локальный запуск

Требуется Python 3.11+ и PostgreSQL 16+ (или Docker).

```powershell
cd AI-Coach-backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
# отредактируйте .env: DATABASE_URL, TEST_DATABASE_URL, SECRET_KEY, SEED_*_PASSWORD
```

Если PostgreSQL ещё не запущен, можно поднять стек через Docker Compose
(`db`, `api`, `mcp`). Примените схему и заполните справочники/каталог:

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

Swagger UI доступен по адресу <http://127.0.0.1:8000/docs> и теперь показывает
все операции контракта.

### Seed пользователей

`scripts/seed_db.py` создаёт справочники (12 единиц инвентаря, 3 ограничения,
12 слов сложности, активный профиль весов) и, если заданы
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
Флаги: `--if-empty`, `--skip-invalid`, `--csv <path>`, `--database-url <url>`.

## Реализованные эндпоинты

Все ответы/ошибки — в формате FastAPI `{ "detail": ... }`. Подробные схемы —
в [`openapi/openapi.yaml`](openapi/openapi.yaml).

### Аккаунты, справочники и каталог

| Метод и путь | Доступ | Что делает | Основные статусы |
| --- | --- | --- | --- |
| `POST /api/users/register` | публичный | JSON `{name, email, password}` → `UserOut` (роль `user`, bcrypt, пустые списки профиля) | `201`, `400` дубликат email, `422`, `429` |
| `POST /api/users/login` | публичный | `application/x-www-form-urlencoded` `username` (email) + `password` → `{access_token, token_type: "bearer"}` | `200`, `401`, `422`, `429` |
| `GET /api/users/me` | Bearer | `UserOut` с `level`, `equipment[]`, `injuries[]` (без `password_hash`) | `200`, `401` |
| `PUT /api/users/me/profile` | Bearer | Частичное обновление `level`/`equipment`/`injuries`; отсутствующее или `null` поле не меняется, `[]` очищает | `200`, `400`, `401`, `422` |
| `POST /api/users/password-reset` | публичный | Всегда `202`; для существующего email создаёт одноразовый токен TTL 30 мин (в БД — только SHA-256-хеш) | `202`, `422`, `429` |
| `POST /api/users/password-reset/confirm` | публичный | `{token, new_password}`; токен одноразовый, проверяются срок и использование | `200`, `400`, `422`, `429` |
| `GET /api/workouts/form-data` | публичный | `muscles` (17), `equipment` (12), `injuries` (3), `levels`, `types` (7) | `200`, `500` «База пуста» |
| `GET /api/exercises` | публичный | `q`, `body_part`, `equipment`, `level`, `type`, `sort` (`title_asc`/`title_desc`/`id_asc`/`id_desc`), `skip`, `limit`; заголовок `Content-Range` | `200`, `422` |
| `GET /api/exercises/{exerciseId}` | публичный | Карточка `Exercise` | `200`, `404`, `422` |
| `GET /health`, `GET /health/db` | публичный | Живость сервиса и проверка PostgreSQL | `200` (у `/health/db` ещё `503`) |

### Тренировки (`/api/workouts/*`, Bearer)

| Метод и путь | Что делает | Основные статусы |
| --- | --- | --- |
| `POST /api/workouts/generate` | SafetyFilter (100 % исключение активных флагов травм) → фильтр инвентаря → k-NN/веса/слова сложности → слоты TemplateEngine → XAI; сохраняет `workout_history` и `workout_items` в одной транзакции; возвращает `workout_id`, `plan[]`, `cooldown[]`, `safety` | `200`, `401`, `422`, `500` |
| `POST /api/workouts/feedback` | Upsert оценки по `workout_item_id`: `rating` 1–10 или `-1` (0 запрещено), `difficulty`, `comment`; `-1` → `is_skipped=true` | `200`, `401`, `403` чужой элемент, `404`, `422` |
| `POST /api/workouts/items/{workoutItemId}/replace` | Подбирает безопасный аналог для той же мышцы/слота, обновляет упражнение, сбрасывает `is_skipped=false`, сохраняет новое `xai`, пишет `feedback.rating=-1`; тело `{}` или `{equipment?, injuries?}` (необязательное) | `200`, `401`, `403`, `404`, `409` нет альтернативы, `422` |
| `GET /api/workouts/{workoutId}` | Детали плана: `items[]` с `workout_item_id`, `order`, `slot_type`, `is_skipped`, `rating`, `xai`, `exercise`; `safety`; `plan_data` | `200`, `401`, `403`, `404`, `422` |
| `GET /api/workouts/history` | История пользователя новые → старые, `skip`/`limit`, `Content-Range` (`workouts 0-9/25`), упражнения с `workout_item_id`, `exercise_id`, `title`, `rating`, `skipped` | `200`, `401`, `422` |
| `GET /api/workouts/stats?period_days=30` | Агрегаты за 1–365 дней: `total_workouts`, `total_minutes`, `avg_rating` (без пропусков), `by_muscle`, `by_level`, `skipped_count`, `replaced_count`, `feedback_count` | `200`, `401`, `422` |

Особенности генерации:

- `equipment`/`injuries` не переданы или `null` — берутся из профиля; `equipment: []` —
  только `Body Only`; `injuries: []` — без ограничений. Неизвестные названия → `422`.
- `SafetyFilter` блокирует упражнение, если у него активен (равен 1) хотя бы один
  флаг из `injuries.word` (например, `Spine_Load` для «Spine (Позвоночник)»).
  `safety.excluded_count` — число упражнений каталога, отсеянных по этим флагам.
- Ранжирование (`RecommenderSystem`) использует активный профиль `system_settings`
  (веса `weight_body`, `weight_equip`, `weight_level`), косинусную близость
  признаков (k-NN), соответствие уровня/слота и слова сложности из
  `difficulty_level_words`; изменения из админки применяются без перезапуска.
- `TemplateEngine`: разминка (если есть подходящее упражнение) → базовые/изолирующие
  слоты по длительности (30–120 мин, 3–10 основных слотов) → заминка (1–3 растяжки).
- Каждое упражнение содержит `xai` («почему рекомендовано»), `safety_verified: true`.
- Если для части целевых мышц нет безопасных упражнений, план строится из
  доступных, а `message` сообщает о пропущенных мышцах; если нет ни одного
  безопасного упражнения → `422`.

### Администрирование (`/api/admin/*`, только `admin`)

| Ресурс | Операции |
| --- | --- |
| `/api/admin/injuries` | `GET` (пагинация, `Content-Range`), `POST` `201`, `GET/{id}`, `PUT/{id}`, `DELETE/{id}` |
| `/api/admin/difficulty-words` | `GET`, `POST` `201`, `GET/{id}`, `PUT/{id}`, `DELETE/{id}` |
| `/api/admin/equipment` | `GET`, `POST` `201`, `GET/{id}`, `PUT/{id}`, `DELETE/{id}` |
| `/api/admin/settings` | `GET`, `POST` `201`, `GET/{id}`, `PUT/{id}` (активация деактивирует остальные), `DELETE/{id}` |
| `/api/admin/users` | `GET` (пагинация), `GET/{id}`, `PUT/{id}` (`{role}`) |
| `/api/admin/exercises` | `GET` (пагинация), `GET/{id}` |
| `/api/admin/audit-log` | `GET` с фильтрами `action`, `user_id`, `status`, пагинацией и `Content-Range` |
| `/api/admin/stats` | `GET`: `users_total`, `workouts_total`, `exercises_total`, `feedback_total`, `active_settings` |

Правила:

- без токена — `401`, не-admin — `403 "Доступ запрещён"`;
- повторный `DELETE` несуществующего id → `404 "Ресурс не найден"`;
- дубликат названия/слова, удаление активного профиля весов, деактивация
  активного профиля, создание неактивного профиля при отсутствии активного,
  удаление инвентаря из каталога/профилей → `409` с понятным `detail`;
- у `/api/admin/settings` всегда ровно один активный профиль (частичный
  уникальный индекс + транзакционная деактивация остальных);
- каждое успешное изменение администратора пишется в `agent_audit_log`
  (`actor = "admin:<email>"`, действия `create_*`, `update_*`, `delete_*`,
  `update_user_role`); секретные поля маскируются `***`;
- изменения справочников и весов читаются из БД на каждый запрос и применяются
  без перезапуска сервера.

### Точные тексты `detail`

- дубликат email при регистрации (`400`): `Пользователь с таким email уже существует`;
- неверный вход (`401`): `Неверный email или пароль`;
- отсутствующий/невалидный/просроченный JWT (`401`): `Не удалось проверить учетные данные (Токен недействителен)`;
- не администратор на admin-маршруте (`403`): `Доступ запрещён`;
- чужой элемент/тренировка (`403`): `Доступ запрещён`;
- несуществующий ресурс (`404`): `Ресурс не найден`;
- неизвестные значения в генерации/замене (`422`): `Неизвестные значения мышц: ...`,
  `Неизвестные значения инвентаря: ...`, `Неизвестные значения ограничений: ...`;
- нет безопасных упражнений (`422`): `Не найдено безопасных упражнений для выбранных мышц с учётом ограничений и инвентаря`;
- нет аналога замены (`409`): `Нет безопасной альтернативы для замены упражнения`;
- неизвестный инвентарь/ограничение при обновлении профиля (`400`):
  `Неизвестные значения инвентаря: ...` / `Неизвестные значения ограничений: ...`;
- неверный/просроченный/использованный reset-токен (`400`): `Недействительный или просроченный токен`;
- превышение лимита запросов (`429`): `Слишком много запросов. Повторите позже.`;
- успешный сброс пароля (`200`): `Пароль обновлён`;
- запрос сброса (`202`): `Если аккаунт существует, письмо отправлено`.

Пароль: 8–128 символов. Для паролей длиннее 72 байт UTF-8 используется bcrypt
от SHA-256-дайджеста (в БД хранится хеш с префиксом `sha256$`).

### Примеры запросов

```powershell
# Регистрация и вход
curl.exe -X POST http://127.0.0.1:8000/api/users/register ^
  -H "Content-Type: application/json" ^
  -d "{\"name\":\"Анна\",\"email\":\"anna@example.com\",\"password\":\"Password123!\"}"
curl.exe -X POST http://127.0.0.1:8000/api/users/login ^
  -H "Content-Type: application/x-www-form-urlencoded" ^
  -d "username=anna@example.com&password=Password123!"

# Профиль
curl.exe -X PUT http://127.0.0.1:8000/api/users/me/profile ^
  -H "Authorization: Bearer <JWT>" -H "Content-Type: application/json" ^
  -d "{\"level\":\"Beginner\",\"equipment\":[\"Body Only\",\"Dumbbell\"],\"injuries\":[\"Spine (Позвоночник)\"]}"

# Генерация плана (equipment/injuries не переданы — берутся из профиля)
curl.exe -X POST http://127.0.0.1:8000/api/workouts/generate ^
  -H "Authorization: Bearer <JWT>" -H "Content-Type: application/json" ^
  -d "{\"target_muscles\":[\"Quadriceps\",\"Glutes\"],\"duration\":45,\"user_level_str\":\"Beginner\"}"

# Оценка, пропуск, замена
curl.exe -X POST http://127.0.0.1:8000/api/workouts/feedback ^
  -H "Authorization: Bearer <JWT>" -H "Content-Type: application/json" ^
  -d "{\"workout_item_id\":501,\"rating\":8,\"difficulty\":\"normal\",\"comment\":\"Комфортно\"}"
curl.exe -X POST http://127.0.0.1:8000/api/workouts/items/501/replace ^
  -H "Authorization: Bearer <JWT>" -H "Content-Type: application/json" -d "{}"

# Детали, история, статистика
curl.exe http://127.0.0.1:8000/api/workouts/12 -H "Authorization: Bearer <JWT>"
curl.exe "http://127.0.0.1:8000/api/workouts/history?skip=0&limit=10" -H "Authorization: Bearer <JWT>"
curl.exe "http://127.0.0.1:8000/api/workouts/stats?period_days=30" -H "Authorization: Bearer <JWT>"

# Админка (токен администратора)
curl.exe http://127.0.0.1:8000/api/admin/injuries -H "Authorization: Bearer <ADMIN_JWT>"
curl.exe -X POST http://127.0.0.1:8000/api/admin/equipment ^
  -H "Authorization: Bearer <ADMIN_JWT>" -H "Content-Type: application/json" ^
  -d "{\"name\":\"TRX\",\"word\":\"TRX\"}"
curl.exe "http://127.0.0.1:8000/api/admin/audit-log?action=create_equipment" -H "Authorization: Bearer <ADMIN_JWT>"
```

`Content-Range` для списков имеет вид `{resource} {start}-{end}/{total}`; если
страница пуста — `{resource} */{total}`. CORS отдаёт этот заголовок браузеру.

### Ограничение частоты и сброс пароля

- `/api/users/*` защищён простым in-process лимитером (скользящее окно,
  ключ — IP клиента + путь). Настройки: `RATE_LIMIT_ENABLED` (по умолчанию
  `true`), `RATE_LIMIT_MAX_REQUESTS=20`, `RATE_LIMIT_WINDOW_SECONDS=60`.
- Доставка писем не входит в объём ЛР7: для локального/dev-запуска сырой токен
  сброса пишется в лог сервера (`app.services.users`) и **не возвращается** в
  HTTP-ответе; при `APP_ENV=production` токен в лог не пишется.

## MCP-сервер на PostgreSQL

MCP-сервер перенесён из прототипа ЛР4 (SQLite) на PostgreSQL проекта и
использует общий сервисный слой backend (`app.services.workouts`, `audit`).

- **Tools (4):** `request_safe_workout_plan`, `find_exercise_replacement`,
  `log_coaching_feedback`, `register_injury_constraint`.
- **Resources (3):** `profile://user/{user_id}`,
  `guidelines://safety-rules`, `history://user/{user_id}/recent-sessions`.
- **Prompts (3):** `workout_consultation`, `exercise_troubleshooting`,
  `post_workout_debrief`.
- Все вызовы (включая чтение ресурсов) пишутся в `agent_audit_log` с
  `actor="mcp-agent"` и маскированием секретов; ошибки/отказы — со статусами
  `error`/`denied`.
- Порт HTTP-транспорта по умолчанию **8001** (не конфликтует с REST API 8000).

Запуск (из корня `AI-Coach-backend`, с настроенным `.env`):

```powershell
# stdio (MCP Inspector / Claude Desktop / локальный клиент)
.\.venv\Scripts\python.exe -m mcp_server.server

# streamable-http на http://127.0.0.1:8001/mcp
$env:MCP_TRANSPORT = "http"; $env:MCP_PORT = "8001"
.\.venv\Scripts\python.exe -m mcp_server.server

# MCP Inspector (веб-интерфейс)
npx @modelcontextprotocol/inspector .\.venv\Scripts\python.exe -m mcp_server.server
# MCP Inspector CLI
npx @modelcontextprotocol/inspector --cli ".\.venv\Scripts\python.exe -m mcp_server.server" --method tools/list
```

В Docker Compose добавлен сервис `mcp` (тот же образ, `MCP_TRANSPORT=http`,
порт `8001:8001`, зависит от здорового `api`). Переменные: `MCP_TRANSPORT`
(`stdio`/`http`), `MCP_HOST` (по умолчанию `127.0.0.1`), `MCP_PORT` (`8001`),
`MCP_ACTOR` (`mcp-agent`).

## Тесты

Тесты используют отдельную БД PostgreSQL (схема пересоздаётся через Alembic,
затем выполняются seed и импорт датасета):

```powershell
$env:TEST_DATABASE_URL = "postgresql+pg8000://ai_coach:ai_coach_dev@localhost:5432/ai_coach_test"
python -m pytest -q --cov=app --cov-report=term-missing --cov-fail-under=60
python api-tests/validate_contract.py
python -m openapi_spec_validator openapi/openapi.yaml
python -m alembic check
```

Фактические результаты после ЛР8: **169 passed**, покрытие `app` — **97,24 %**
(порог 60 %); `validate_contract.py` — `paths=31 operations=44`, OK;
`openapi-spec-validator` — OK; `alembic check` — «No new upgrade operations
detected». Тест `tests/test_contract_routes.py` сверяет все 44 реализованные
операции и их `operationId` с замороженным `openapi.yaml`.

Покрытие тестами:

- `tests/test_workout_engine.py` — unit-тесты SafetyFilter, RecommenderSystem
  (k-NN/веса/слова сложности), TemplateEngine, XAI, маскирования аудита;
- `tests/test_workouts.py` — API генерации (профиль/явные `[]`, безопасность
  всех трёх флагов, длительность, частичное отсутствие мышц), детали, feedback
  upsert/валидация/владелец, replace (успех, переопределения, 409, владелец),
  история/пагинация/`Content-Range`, статистика/периоды;
- `tests/test_admin.py` — 401/403/404/409/422, CRUD всех справочников,
  повторный DELETE → 404, инвариант активного профиля весов, смена ролей,
  аудит и маскирование секретов, статистика;
- `tests/test_mcp.py` — 4 tool, 3 resource, 3 prompt, безопасность, владелец,
  аудит, FastMCP-адаптеры;
- существующие тесты ЛР7 (auth, каталог, контракт, миграции, импорт, seed).

## Docker

```powershell
Copy-Item .env.example .env
docker compose up --build
```

Compose поднимает `api` (8000), `db` (PostgreSQL 16) и `mcp` (8001). При старте
API-контейнер выполняет `alembic upgrade head`, `scripts/seed_db.py` и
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
4. `docker` — `docker compose config`, сборка и запуск стека (`api`, `db`, `mcp`),
   проверка `/health`, `/health/db`, наличия 2909 упражнений и администратора.

**SonarQube:** `SONAR_TOKEN`/`SONAR_HOST_URL` не заданы, поэтому шаг
сканирования пропускается с warning, а quality gate **не считается
подтверждённым**. Job `docker` зависит от `contract` и `test`, чтобы Docker
smoke не блокировался при отсутствии секретов; job `sonar` остаётся в пайплайне
и станет блокирующим после настройки секретов и строгого gate.

## Деплой на Render

`render.yaml` описывает web-сервис (Docker, plan free, region frankfurt,
healthcheck `/health`, `autoDeploy: true`).

Бэкенд задеплоен на Render: <https://ai-coach-backend-8im3.onrender.com>.
Health-check'и `/health` и `/health/db` работают:

- <https://ai-coach-backend-8im3.onrender.com/health>
- <https://ai-coach-backend-8im3.onrender.com/health/db>

MCP-сервер на Render не задеплоен: `render.yaml` содержит только web-сервис
backend, а `mcp_server/` описан в документации как локальный сервис/Docker
Compose (`mcp`, streamable-http на порту 8001).

На бесплатном тарифе Render сервис может засыпать при простое, поэтому первый
запрос после паузы может открываться дольше (холодный старт).

При старте контейнер сам выполняет миграции, seed и импорт датасета
(2909 упражнений). Переменные `DATABASE_URL`, `SEED_ADMIN_EMAIL`,
`SEED_ADMIN_PASSWORD`, `SEED_USER_EMAIL`, `SEED_USER_PASSWORD`, `CORS_ORIGINS`
задаются в панели Render (`sync: false`), `SECRET_KEY` Render генерирует сам;
`APP_ENV=production` и `RATE_LIMIT_*` уже заданы в `render.yaml`.

Для web-фронтенда используется
`NEXT_PUBLIC_API_URL=https://ai-coach-backend-8im3.onrender.com`; после деплоя
web его домен нужно добавить в `CORS_ORIGINS` backend.

### Первичная настройка Render (если сервис пересоздаётся)

1. В Render: **New → Blueprint**, выбрать репозиторий `AI-Coach-backend`
   (файл `render.yaml` в корне).
2. Создать PostgreSQL-инстанс Render и скопировать его **External Database
   URL** в переменную `DATABASE_URL` сервиса (формат
   `postgresql+pg8000://user:password@host:port/db`; при необходимости
   заменить префикс `postgresql://` на `postgresql+pg8000://`).
3. Задать секретные переменные (`sync: false`): `SEED_ADMIN_EMAIL`,
   `SEED_ADMIN_PASSWORD`, `SEED_USER_EMAIL`, `SEED_USER_PASSWORD`,
   `CORS_ORIGINS` (через запятую: локальные origin для проверки и домен web).
   `SECRET_KEY` Render сгенерирует сам; `APP_ENV=production` и
   `RATE_LIMIT_*` уже заданы в `render.yaml`.
4. Задеплоить; при старте контейнер сам выполнит миграции, seed и импорт
   2909 упражнений. Проверить
   `https://ai-coach-backend-8im3.onrender.com/health`,
   `https://ai-coach-backend-8im3.onrender.com/health/db`,
   `https://ai-coach-backend-8im3.onrender.com/api/workouts/form-data` и
   `https://ai-coach-backend-8im3.onrender.com/docs`.

Секреты в репозиторий не коммитятся.

## Контракт API

- все прикладные маршруты — под `/api`; служебные — `/health`, `/health/db`;
- `POST /api/workouts/generate` возвращает `workout_id`, элементы с
  `workout_item_id`, `xai`, `safety_verified` и сводку `safety`;
- `POST /api/workouts/feedback` принимает `rating` 1–10 или `-1` (0 запрещён);
- `POST /api/workouts/items/{workoutItemId}/replace` — безопасная замена упражнения;
- `GET/PUT /api/users/me`, `PUT /api/users/me/profile` — уровень, инвентарь, ограничения;
- `GET /api/workouts/form-data` отдаёт `muscles`, `equipment`, `injuries`, `levels`, `types`;
- CRUD `/api/admin/equipment` добавлен для админки;
- пароль — от 8 до 128 символов.

В ЛР8 `openapi/openapi.yaml` **не изменялся** (31 путь / 44 операции);
реализация выполнена строго по замороженному контракту.

## Документация

- инфраструктура: [`docs/infra.md`](docs/infra.md);
- план работ по бэкенду: `../AI-Coach.wiki/План работ по бэкенду (ЛР4).md`;
- отчёты по ЛР: `../AI-Coach.wiki/`.
