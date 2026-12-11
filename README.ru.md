# Flask Weather Archive

[English](README.md) | **Русский**

Самостоятельно разворачиваемый архив истории погоды по городам. Приложение периодически запрашивает текущие условия у [Open-Meteo](https://open-meteo.com/), сохраняет их в PostgreSQL и позволяет просматривать таблицы и графики через веб-интерфейс на Flask-Admin.

## Как это работает

1. Вы добавляете **города** — по названию и стране или по широте/долготе.
2. **Фоновый планировщик** (или ручные действия) запрашивает погоду с настраиваемым интервалом.
3. Каждый запрос добавляет **запись о погоде** (температура, влажность, ветер, давление и др.).
4. **Панель администратора** показывает историю по городам, графики, карту последних показаний и диагностические логи.

Публичной регистрации нет: пользователей создают только через CLI или инструменты админки.

## Возможности

| Раздел | Описание |
|--------|----------|
| **Аутентификация** | Страница входа; самостоятельная регистрация отсутствует |
| **Города** | Добавление по названию + стране (геокодирование через Open-Meteo) или по координатам (обратное геокодирование через Nominatim) |
| **Данные о погоде** | Температура, точка росы, влажность, давление (мм рт. ст.), ветер, УФ-индекс, осадки, глубина снега, код погоды WMO |
| **Планирование** | Интервал для каждого города или общий (по умолчанию 5 минут); фоновая задача запускается каждую минуту и обрабатывает города, для которых наступило время проверки |
| **Админ-интерфейс** | CRUD для городов и пользователей, настройки, инструменты, статус планировщика, карта погоды, логи API и ошибок |
| **CLI** | Управление пользователями и городами, ручной запрос погоды |
| **Тестирование** | Модульные тесты pytest, e2e-тесты Playwright, CI в GitHub Actions |
| **Мониторинг** | Опциональная интеграция [AppSignal](https://appsignal.com) (ошибки, производительность, метрики хоста) |

## Стек технологий

- **Бэкенд:** Python 3.12, Flask, SQLAlchemy, Alembic, Flask-Login, Flask-Admin, APScheduler, Gunicorn
- **База данных:** PostgreSQL 16
- **Внешние API:** Open-Meteo (прогноз + геокодирование), Nominatim (обратное геокодирование)
- **Мониторинг (опционально):** AppSignal с OpenTelemetry-инструментацией (Flask, SQLAlchemy, Redis, Requests)
- **Инструменты:** ruff, mypy, pytest, Docker Compose
- **E2E:** Playwright (TypeScript)

## Требования

- Python 3.12+
- Docker и Docker Compose (рекомендуется) или локальный экземпляр PostgreSQL
- Node.js 20+ (только для e2e-тестов)

## Быстрый старт (Docker)

Файл Compose для разработки запускает приложение, worker, PostgreSQL и Redis. Production-файл `docker-compose.yml` использует PostgreSQL и Docker-сеть `infra`, предоставляемые сервером.

```bash
task dev:docker
```

Или запустите Compose напрямую:

```bash
docker compose --env-file .env.example -f docker-compose.dev.yml up --build
```

После запуска сервисов примените миграции и создайте локального администратора:

```bash
task dev:docker:db:migrate
task dev:docker:cli -- users-seed
```

Веб-сервис запускает Flask в режиме разработки и монтирует исходный код из рабочей папки. Worker работает отдельно, встроенный планировщик отключён. Откройте [http://localhost:5000](http://localhost:5000), войдите и перейдите в **Tools → Seed test cities**, чтобы заполнить базу примерами.

## Локальная разработка

Используйте Docker только для PostgreSQL, а Flask-приложение запускайте на хосте — так удобнее итеративно разрабатывать.

### 1. Окружение Python

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
pip install -e .
```

### 2. База данных

```bash
docker compose --env-file .env.example -f docker-compose.dev.yml up -d --wait db
```

Строка подключения по умолчанию (совпадает с `docker-compose.yml`):

```
postgresql+psycopg2://postgres:postgres@localhost:5432/weather
```

### 3. Конфигурация

Скопируйте пример файла окружения и при необходимости отредактируйте:

```bash
cp .env.example .env
```

| Переменная | Значение по умолчанию | Описание |
|------------|----------------------|----------|
| `DATABASE_URL` | `postgresql+psycopg2://postgres:postgres@localhost:5432/weather` | Строка подключения к PostgreSQL с установленным драйвером psycopg2 |
| `SECRET_KEY` | `dev-secret-key` | Ключ подписи сессий Flask — **обязательно смените в production** |
| `INTERNAL_SCHEDULER_ENABLED` | `false` | Установите `true`, чтобы запускать APScheduler внутри web-процесса (локальная разработка). В Docker остаётся `false`, сбор погоды выполняет сервис `worker` |
| `FLASK_DEBUG` | `1` | Установите `1` для режима отладки Flask (только локально) |
| `FLASK_APP` | `wsgi:app` | Обязательна для команд Flask CLI |
| `APPSIGNAL_PUSH_API_KEY` | — | Опционально. Push API key AppSignal — мониторинг включается только если заданы **и** этот ключ, **и** `APPSIGNAL_APP_NAME` |
| `APPSIGNAL_APP_NAME` | — | Опционально. Имя приложения в дашборде AppSignal |
| `APPSIGNAL_APP_ENV` | `development` (по умолчанию в AppSignal) | Опционально. Метка окружения в AppSignal (например `production`, `staging`) |
| `APPSIGNAL_RUNNING_IN_CONTAINER` | `false` (`true` в Docker Compose) | Опционально. Подсказка для метрик хоста AppSignal при запуске в контейнере |

Для production скопируйте `deploy.env.example` в `.env`, укажите URL общей базы PostgreSQL и задайте надёжный `SECRET_KEY`. В `.env.example` находятся только локальные настройки разработки.

Экспортируйте переменные или загрузите `.env` перед запуском команд:

```bash
export DATABASE_URL=postgresql+psycopg2://postgres:postgres@localhost:5432/weather
export FLASK_APP=wsgi:app
```

В URL базы явно указан драйвер `psycopg2`: он устанавливается из `psycopg2-binary`. Не используйте здесь схему `postgresql://` без суффикса драйвера: SQLAlchemy может выбрать Psycopg 3 (`psycopg`), которого в зависимостях проекта нет. Если на сервере уже создан `.env` со старым URL, обновите `DATABASE_URL` в этом файле и пересоздайте контейнеры `web` и `worker`.

### 4. Инициализация и запуск

```bash
flask db upgrade
flask users-seed          # опционально: admin / admin
flask cities-seed         # опционально: 10 тестовых городов
flask run                 # http://localhost:5000
```

Для локального запуска в production-подобном режиме (один процесс со встроенным планировщиком):

```bash
gunicorn --bind 0.0.0.0:5000 --workers 1 wsgi:app
```

Чтобы повторить Docker-разделение локально, запустите worker во втором терминале:

```bash
export INTERNAL_SCHEDULER_ENABLED=false
gunicorn --bind 0.0.0.0:5000 --workers 2 wsgi:app

# терминал 2
flask run-worker
```

> **Фоновый сбор погоды.** Docker Compose выполняет опрос погоды в отдельном контейнере **worker** (`flask run-worker`). Для локальной разработки запустите `flask run-worker` во втором терминале (как в production) или установите `INTERNAL_SCHEDULER_ENABLED=true`, чтобы использовать встроенный APScheduler в web-процессе.

## Мониторинг AppSignal (опционально)

В приложении есть опциональная интеграция с [AppSignal](https://appsignal.com) для отслеживания ошибок и производительности. **Данные в AppSignal не отправляются, пока в `.env` не заданы оба параметра:** `APPSIGNAL_PUSH_API_KEY` и `APPSIGNAL_APP_NAME` (или они не переданы через переменные окружения).

### Настройка

1. Создайте приложение в [дашборде AppSignal](https://appsignal.com) и скопируйте Push API key.
2. Добавьте в `.env`:

```bash
APPSIGNAL_PUSH_API_KEY=ваш-push-api-key
APPSIGNAL_APP_NAME=flask-weather
APPSIGNAL_APP_ENV=production
```

3. Перезапустите приложение (или снова выполните `docker compose up`). Переменные подхватывают и **web**, и **worker** — Docker Compose пробрасывает их в оба сервиса.

`wsgi.py` загружает `.env`, запускает AppSignal и только затем импортирует Flask (это требование AppSignal). Конфигурация клиента — в `__appsignal__.py` в корне проекта.

### Что отслеживается

| Процесс | Автоматическая инструментация |
|---------|-------------------------------|
| **web** (Gunicorn) | HTTP-эндпоинты, Flask, Jinja2, SQLAlchemy/PostgreSQL, Redis, исходящий HTTP (API погоды) |
| **worker** (`flask run-worker`) | SQLAlchemy/PostgreSQL, Redis, исходящий HTTP, необработанные исключения |

Worker не обслуживает HTTP, поэтому цикл опроса погоды не появляется как Flask action. Запросы к БД, внешним API и падения процесса всё равно попадают в AppSignal.

### Заметки

- **Тесты:** pytest импортирует `create_app` напрямую и не загружает `wsgi.py`, поэтому AppSignal не стартует в unit-тестах и CI.
- **Секреты:** не коммитьте `APPSIGNAL_PUSH_API_KEY` в git; храните в `.env` или секретах деплоя.
- **Документация:** [установка AppSignal для Python](https://docs.appsignal.com/python/installation), [инструментация Flask](https://docs.appsignal.com/python/instrumentations/flask.html).

## OpenTelemetry и Jaeger (опционально)

В `.env` установите `OTEL_ENABLED=true`, затем перезапустите Compose. Web и worker отправляют трейсы через OTLP/HTTP в `http://jaeger:4318` и отображаются в Jaeger под сервисами `flask-weather` и `flask-weather-worker`. Убедитесь, что приложение подключено к внешней Docker-сети `infra`, используемой Jaeger.

Jaeger хранит трейсы, но не метрики. Поэтому `OTEL_METRICS_ENABLED` по умолчанию выключен; его можно включить, только указав `OTEL_EXPORTER_OTLP_METRICS_ENDPOINT` совместимого OTLP metrics collector. Для приложений вне Docker укажите `OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4318`.

## Панель администратора

После входа вы попадаете в список **Cities**. Все разделы доступны по адресу `/admin`:

| Раздел | Назначение |
|--------|------------|
| **Tools** | Заполнение/очистка тестовых данных, запрос погоды для всех «просроченных» городов, счётчики записей в таблицах |
| **Users** | Управление учётными записями (смена пароля при редактировании) |
| **Cities** | Добавление и редактирование городов; **Details** — таблица истории, графики и кнопка **Fetch now** |
| **Weather** | Только чтение: список всех сохранённых записей о погоде |
| **Settings** | Глобальный интервал проверки (по умолчанию 5 минут) |
| **Background Tasks** | Список задач планировщика и их статус |
| **Map** | Карта Leaflet с последней температурой по каждому городу |
| **API Requests** | Лог исходящих HTTP-запросов к API погоды и геокодирования (последние 100, в Redis при его настройке) |
| **Error Log** | Лог ошибок приложения (последние 100, в Redis при его настройке) |

### Добавление города

Укажите **один из вариантов**:

- **Название + страна** — координаты определяются при первом запросе погоды, или
- **Широта + долгота** — отображаемое имя определяется через обратное геокодирование

Не смешивайте оба способа в одной записи. Пустой интервал для города означает использование глобального значения из **Settings**.

### Сбор погоды

- **Docker / production:** сервис `worker` запускает `flask run-worker` каждые 60 секунд и вызывает `fetch_due_cities()`.
- **Локальная разработка:** запустите `flask run-worker` во втором терминале или установите `INTERNAL_SCHEDULER_ENABLED=true` для встроенного планировщика с интервалом **1 минута**.
- Город считается «просроченным», если `last_checked_at` старше его эффективного интервала.
- Фоновая загрузка координируется асинхронно: Open-Meteo получает до 50 локаций за запрос, а обращения к обоим провайдерам выполняются параллельно с ограничением в 6 одновременных запросов. Синхронные вызовы `requests` выполняются в рабочих потоках. Повторы для каждого провайдера используют растущую задержку и учитывают `Retry-After`.
- **Fetch now** на странице города запрашивает погоду немедленно, вне расписания.
- **Tools → Fetch weather** запрашивает погоду для всех просроченных городов сразу.

## Команды CLI

Все команды требуют `FLASK_APP=wsgi:app` и корректный `DATABASE_URL`.

### Пользователи

```bash
flask users-create    # интерактивно: логин, пароль, подтверждение
flask users-show      # список пользователей
flask users-seed      # создать admin / admin, если пользователей нет
flask users-clear     # удалить всех пользователей (-y без подтверждения)
```

### Города

```bash
flask cities-seed     # добавить 10 тестовых городов, если таблица пуста
flask cities-show     # список городов с координатами и интервалами
```

### Погода

Найдите подряд идущие записи с одинаковыми метеопоказателями в пределах 5 минут:

```bash
flask weather-dedupe                         # только показать число кандидатов
flask weather-dedupe --provider open-meteo   # проверить одного провайдера
flask weather-dedupe --apply                 # запросить подтверждение и удалить
flask weather-dedupe --apply --yes            # удалить без интерактивного подтверждения
```

Команда сравнивает все поля погодных измерений отдельно для каждого города и провайдера, показывая ход сканирования каждые 2 секунды или 10 000 записей. Она объединяет только соседние одинаковые записи с разницей не больше `--max-gap-minutes` (по умолчанию 5), оставляя первую и последнюю запись серии для сохранения временных границ. Записи с большим разрывом не затрагиваются. Без `--apply` база не меняется. При удалении записи фиксируются батчами по 1000. `Ctrl+C` останавливает поиск без изменений; при прерывании удаления текущий батч откатывается, ранее зафиксированные батчи остаются удалёнными.

```bash
flask fetch-weather        # запросить погоду для всех городов, для которых наступило время
flask om-weather-clear     # удалить все записи Open-Meteo (-y без подтверждения)
flask owm-weather-clear    # удалить все записи OpenWeatherMap (-y без подтверждения)
flask run-worker           # отдельный процесс: опрос каждые 60 с (Docker worker)
flask run-worker --once    # один цикл опроса и выход
```

## Разработка

Частые задачи доступны через [Task](https://taskfile.dev/) (полный список: `task --list`):

```bash
task dev:docker:up              # запустить приложение, PostgreSQL и Redis
task dev:docker:db:migrate      # применить миграции локальной базы
task dev:docker:cli -- users-seed
task lint
task types
task test
task test:e2e                   # приложение должно быть запущено отдельно
task ci:act:compose             # локально запустить только Compose-задачу CI
task ci:act                     # локально запустить весь workflow GitHub Actions
```

Для задач `act` нужны установленный [act](https://github.com/nektos/act) и запущенный Docker. `task ci:act:compose` запускает Compose-стеки и проверки healthcheck так же, как в CI.

Задачи production-стека используют `.env` и внешнюю Docker-сеть `infra`:

```bash
task prod:docker:up
task prod:docker:db:migrate
task prod:docker:logs
task prod:docker:down
```

`task checks` запускает линтер, проверку типов и pytest. Тестовую базу он не запускает.

### Линтинг и проверка типов

```bash
ruff check .
mypy app wsgi.py __appsignal__.py
```

### Модульные тесты

Тесты используют PostgreSQL (как в CI):

```bash
export DATABASE_URL=postgresql+psycopg2://postgres:postgres@localhost:5432/weather_test
docker compose exec db psql -U postgres -c "CREATE DATABASE weather_test;" 2>/dev/null || true
pytest -v
pytest -v --cov=app --cov-report=term-missing
```

### E2E-тесты (Playwright)

Запустите приложение локально, затем выполните тесты из каталога `e2e/`:

```bash
# Терминал 1 — приложение
export DATABASE_URL=postgresql+psycopg2://postgres:postgres@localhost:5432/weather_e2e
flask db upgrade
printf 'e2euser\ne2epass\ne2epass\n' | flask users-create
flask run --port 5000

# Терминал 2 — тесты
cd e2e
npm ci
npx playwright install chromium
BASE_URL=http://localhost:5000 E2E_USERNAME=e2euser E2E_PASSWORD=e2epass npm test
```

E2E-наборы покрывают аутентификацию, города, настройки, планировщик, инструменты, логи и навигацию по админке.

## Структура проекта

```
app/
  admin.py, admin_views.py   # настройка Flask-Admin и кастомные представления
  blueprints/auth.py         # вход / выход
  cli.py                     # команды Flask CLI
  factory.py                 # фабрика приложения
  models.py                  # User, City, OmWeatherRecord, AppSettings
  scheduler.py               # фоновые задачи APScheduler
  services/                  # запрос погоды, геокодирование, seed-хелперы
  templates/                 # шаблоны Jinja2 (админ-интерфейс)
e2e/                         # тесты Playwright (TypeScript)
migrations/                  # миграции базы данных Alembic
tests/                       # модульные тесты pytest
__appsignal__.py             # конфигурация клиента AppSignal (опционально, из env)
wsgi.py                      # точка входа WSGI (загрузка .env, запуск AppSignal)
docker-compose.yml           # сервисы web + worker (внешний PostgreSQL в сети infra)
docker-compose.dev.yml       # локальные web + worker + PostgreSQL + Redis
docker-compose.with-infra.yml   # автономный web + worker + PostgreSQL + Redis
deploy.env.example           # шаблон production-переменных окружения
Dockerfile                   # production-образ (Gunicorn)
```

## CI

GitHub Actions (`.github/workflows/ci.yml`) запускается при каждом push и pull request:

1. **docker-compose** — проверка всех Compose-конфигураций, запуск каждого стека, проверка healthcheck веб-сервиса и `/health`, затем применение миграций
2. **lint-and-test** — ruff, mypy, pytest с покрытием (сервис PostgreSQL)
3. **e2e** — запуск приложения, создание пользователя, Playwright с кэшированными ответами API через VCR

## Заметки для production

- Указывайте `DATABASE_URL` со схемой `postgresql+psycopg2://`. Уже существующий `.env` на сервере не меняется при обновлении кода.
- Для production с общей инфраструктурой создайте `.env` из `deploy.env.example`; `.env.example` предназначен для локальной разработки.

- Задайте надёжный `SECRET_KEY`.
- Используйте управляемый экземпляр PostgreSQL и соответствующий `DATABASE_URL`. Для общего экземпляра PostgreSQL 16 на VPS (один сервер, несколько Docker-приложений) см. [docs/example-postgresql-docker-compose/README.md](docs/example-postgresql-docker-compose/README.md).
- Перед использованием новой базы примените миграции командой `flask db upgrade`; Docker-образ не запускает миграции автоматически.
- Логи API и ошибок хранятся в **Redis** (последние 100 записей каждого типа), если задан `REDIS_URL`. Без Redis журналирование отключено. Overlay локальной инфраструктуры настраивает Redis для web- и worker-процессов.
- Для опционального мониторинга задайте `APPSIGNAL_PUSH_API_KEY` и `APPSIGNAL_APP_NAME` (см. [Мониторинг AppSignal](#мониторинг-appsignal-опционально)).
