# Flask Weather Archive

**English** | [Русский](README.ru.md)

A self-hosted weather history archive for cities. The app periodically fetches current conditions from [Open-Meteo](https://open-meteo.com/), stores them in PostgreSQL, and lets you browse history tables and charts through a Flask-Admin web UI.

## What it does

1. You add **cities** — by name and country, or by latitude/longitude.
2. A **background scheduler** (or manual actions) fetches weather on a configurable interval.
3. Each fetch appends a **weather record** (temperature, humidity, wind, pressure, and more).
4. The **admin panel** shows per-city history, charts, a map of latest readings, and diagnostic logs.

There is no public sign-up: users are created only via the CLI or admin tools.

## Features

| Area | Details |
|------|---------|
| **Authentication** | Login page; no self-registration |
| **Cities** | Add by name + country (geocoded via Open-Meteo) or by coordinates (reverse-geocoded via Nominatim) |
| **Weather data** | Temperature, dew point, humidity, pressure (mmHg), wind, UV, precipitation, snow depth, WMO weather code |
| **Scheduling** | Per-city interval or global default (5 minutes by default); background job runs every minute and fetches cities that are due |
| **Admin UI** | CRUD for cities and users, settings, tools, scheduler status, weather map, API/error logs |
| **CLI** | User and city management, manual weather fetch |
| **Testing** | pytest unit tests, Playwright e2e tests, GitHub Actions CI |
| **Monitoring** | Optional [AppSignal](https://appsignal.com) integration (errors, performance, host metrics) |

## Tech stack

- **Backend:** Python 3.12, Flask, SQLAlchemy, Alembic, Flask-Login, Flask-Admin, APScheduler, Gunicorn
- **Database:** PostgreSQL 16
- **External APIs:** Open-Meteo (forecast + geocoding), Nominatim (reverse geocoding)
- **Monitoring (optional):** AppSignal with OpenTelemetry instrumentations (Flask, SQLAlchemy, Redis, Requests)
- **Tooling:** ruff, mypy, pytest, Docker Compose
- **E2E:** Playwright (TypeScript)

## Requirements

- Python 3.12+
- Docker and Docker Compose (recommended), or a local PostgreSQL instance
- Node.js 20+ (only for e2e tests)

## Quick start (Docker)

The development Compose file starts the app, worker, PostgreSQL, and Redis. The production `docker-compose.yml` uses PostgreSQL and the `infra` network supplied by the host.

```bash
task dev:docker
```

Or run Compose directly:

```bash
docker compose --env-file .env.example -f docker-compose.dev.yml up --build
```

After the services start, apply migrations and create a local admin:

```bash
task dev:docker:db:migrate
task dev:docker:cli -- users-seed
```

The web service runs Flask's development server with source code mounted from the workspace. The worker runs separately with the in-process scheduler disabled. Open [http://localhost:5000](http://localhost:5000), sign in, and go to **Tools → Seed test cities** to populate sample data.

## Local development

Use Docker only for PostgreSQL and run the Flask app on the host for faster iteration.

### 1. Python environment

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
pip install -e .
```

### 2. Database

```bash
docker compose --env-file .env.example -f docker-compose.dev.yml up -d --wait db
```

Default connection (matches `docker-compose.yml`):

```
postgresql+psycopg2://postgres:postgres@localhost:5432/weather
```

### 3. Configuration

Copy the example env file and adjust if needed:

```bash
cp .env.example .env
```

| Variable | Default | Description |
|----------|---------|-------------|
| `DATABASE_URL` | `postgresql+psycopg2://postgres:postgres@localhost:5432/weather` | PostgreSQL connection string using the installed psycopg2 driver |
| `SECRET_KEY` | `dev-secret-key` | Flask session signing key — **change in production** |
| `INTERNAL_SCHEDULER_ENABLED` | `false` | Set to `true` to run APScheduler inside the web process (local dev). Docker leaves it `false` and uses the `worker` service |
| `FLASK_DEBUG` | `1` | Set to `1` for Flask debug mode (local dev only) |
| `FLASK_APP` | `wsgi:app` | Required for Flask CLI commands |
| `APPSIGNAL_PUSH_API_KEY` | — | Optional. AppSignal Push API key — monitoring is enabled only when this **and** `APPSIGNAL_APP_NAME` are set |
| `APPSIGNAL_APP_NAME` | — | Optional. Application name as shown in the AppSignal dashboard |
| `APPSIGNAL_APP_ENV` | `development` (AppSignal default) | Optional. Environment label in AppSignal (e.g. `production`, `staging`) |
| `APPSIGNAL_RUNNING_IN_CONTAINER` | `false` (`true` in Docker Compose) | Optional. Hint for AppSignal host metrics when running in a container |

For production, copy `deploy.env.example` to `.env` and set the shared PostgreSQL URL and a strong `SECRET_KEY`. The dev `.env.example` contains local-only database credentials.

Export variables or load `.env` before running commands:

```bash
export DATABASE_URL=postgresql+psycopg2://postgres:postgres@localhost:5432/weather
export FLASK_APP=wsgi:app
```

The URL names the `psycopg2` driver explicitly; the project installs it through `psycopg2-binary`. Avoid a bare `postgresql://` URL here because SQLAlchemy may select Psycopg 3 (`psycopg`), which is not among the project dependencies. If a server already has an `.env` with the old URL, update `DATABASE_URL` there and recreate the `web` and `worker` containers.

### 4. Initialize and run

```bash
flask db upgrade
flask users-seed          # optional: admin / admin
flask cities-seed         # optional: 10 test cities
flask run                 # http://localhost:5000
```

For production-like serving locally (single process with in-process scheduler):

```bash
gunicorn --bind 0.0.0.0:5000 --workers 1 wsgi:app
```

To mirror the Docker split locally, run the worker in a second terminal:

```bash
export INTERNAL_SCHEDULER_ENABLED=false
gunicorn --bind 0.0.0.0:5000 --workers 2 wsgi:app

# terminal 2
flask run-worker
```

> **Background fetching.** Docker Compose runs weather polling in a separate **worker** container (`flask run-worker`). For local development, run `flask run-worker` in a second terminal (same as production), or set `INTERNAL_SCHEDULER_ENABLED=true` to use the in-process APScheduler in the web process.

## AppSignal monitoring (optional)

The app includes an optional [AppSignal](https://appsignal.com) integration for error tracking and performance monitoring. **Nothing is sent to AppSignal unless both `APPSIGNAL_PUSH_API_KEY` and `APPSIGNAL_APP_NAME` are set** in `.env` (or passed as environment variables).

### Setup

1. Create an application in the [AppSignal dashboard](https://appsignal.com) and copy the Push API key.
2. Add to `.env`:

```bash
APPSIGNAL_PUSH_API_KEY=your-push-api-key
APPSIGNAL_APP_NAME=flask-weather
APPSIGNAL_APP_ENV=production
```

3. Restart the app (or `docker compose up` again). Both **web** and **worker** pick up the variables — Docker Compose forwards them to both services.

`wsgi.py` loads `.env`, starts AppSignal, then imports Flask (required by AppSignal). Configuration lives in `__appsignal__.py` at the project root.

### What is monitored

| Process | Automatic instrumentation |
|---------|---------------------------|
| **web** (Gunicorn) | HTTP endpoints, Flask, Jinja2, SQLAlchemy/PostgreSQL, Redis, outbound HTTP (weather APIs) |
| **worker** (`flask run-worker`) | SQLAlchemy/PostgreSQL, Redis, outbound HTTP, unhandled exceptions |

The worker does not serve HTTP, so there are no Flask route actions for the fetch loop. Database queries, API calls, and crashes are still reported.

### Notes

- **Tests:** pytest imports `create_app` directly and does not load `wsgi.py`, so AppSignal stays off during unit tests and CI.
- **Secrets:** do not commit `APPSIGNAL_PUSH_API_KEY` to git; keep it in `.env` or your deployment secrets.
- **Docs:** [AppSignal Python installation](https://docs.appsignal.com/python/installation), [Flask instrumentation](https://docs.appsignal.com/python/instrumentations/flask.html).

## Admin panel

After login you land on the **Cities** list. All sections live under `/admin`:

| Section | Purpose |
|---------|---------|
| **Tools** | Seed/clear test data, fetch weather for all due cities, view table counts |
| **Users** | Manage accounts (password change on edit) |
| **Cities** | Add/edit cities; open **Details** for history table, charts, and **Fetch now** |
| **Weather** | Read-only list of all stored weather records |
| **Settings** | Global default check interval (5 minutes by default) |
| **Background Tasks** | Scheduler job list and status |
| **Map** | Leaflet map with latest temperature per city |
| **API Requests** | Log of outbound weather/geocoding HTTP calls (last 100, in Redis when configured) |
| **Error Log** | Log of application errors (last 100, in Redis when configured) |

### Adding a city

Provide **either**:

- **Name + country** — coordinates are resolved on first fetch, or
- **Latitude + longitude** — a display name is resolved via reverse geocoding

Do not mix both in one record. An empty per-city interval uses the global default from **Settings**.

### Weather fetching

- **Docker / production:** the `worker` service runs `flask run-worker` every 60 seconds and calls `fetch_due_cities()`.
- **Local dev:** run `flask run-worker` in a second terminal, or set `INTERNAL_SCHEDULER_ENABLED=true` for an in-process scheduler that wakes every **1 minute**.
- A city is due when `last_checked_at` is older than its effective interval.
- Background weather collection uses async orchestration: Open-Meteo batches up to 50 locations per request, and calls to both providers run concurrently with a six-request limit. The synchronous `requests` calls are offloaded to worker threads. Failed providers are retried with increasing delays and honor `Retry-After` when provided.
- **Fetch now** on a city detail page fetches immediately, regardless of schedule.
- **Tools → Fetch weather** fetches all due cities at once.

## CLI commands

All commands require `FLASK_APP=wsgi:app` and a valid `DATABASE_URL`.

### Users

```bash
flask users-create    # interactive: login, password, confirmation
flask users-show      # list users
flask users-seed      # create admin / admin if no users exist
flask users-clear     # delete all users (-y to skip confirmation)
```

### Cities

```bash
flask cities-seed     # add 10 test cities if the table is empty
flask cities-show     # list cities with coordinates and intervals
```

### Weather

Find neighboring records with identical measurements within five minutes:

```bash
flask weather-dedupe                         # report candidates only
flask weather-dedupe --provider open-meteo   # inspect one provider
flask weather-dedupe --apply                 # ask for confirmation, then delete
flask weather-dedupe --apply --yes            # delete without interactive confirmation
```

The command compares every weather measurement field separately for each city and provider, reporting scan progress every two seconds or 10,000 records. It compresses only neighboring identical records no more than `--max-gap-minutes` apart (5 by default), retaining the first and last record in each run to preserve its time boundaries. Larger gaps are left alone. Without `--apply`, the database is unchanged. Deletions are committed in batches of 1,000. `Ctrl+C` stops scanning without changes; interrupting deletion rolls back the current batch while previously committed batches remain deleted.

```bash
flask fetch-weather        # fetch for all cities that are currently due
flask om-weather-clear     # delete all Open-Meteo records (-y to skip confirmation)
flask owm-weather-clear    # delete all OpenWeatherMap records (-y to skip confirmation)
flask run-worker           # dedicated process: fetch due cities every 60s (Docker worker)
flask run-worker --once    # single fetch cycle, then exit
```

## Development

Common workflows are available through [Task](https://taskfile.dev/) (`task --list` shows all tasks):

```bash
task dev:docker:up              # start local app, PostgreSQL, and Redis
task dev:docker:db:migrate      # apply local database migrations
task dev:docker:cli -- users-seed
task lint
task types
task test
task test:e2e                   # app must already be running
task ci:act:compose             # run only the Docker Compose CI job locally
task ci:act                     # run the full GitHub Actions workflow locally
```

The `act` tasks require [act](https://github.com/nektos/act) and a running Docker daemon. `task ci:act:compose` is the quick way to reproduce the Compose stack and web health checks from CI.

Production stack tasks use `.env` and the external `infra` Docker network:

```bash
task prod:docker:up
task prod:docker:db:migrate
task prod:docker:logs
task prod:docker:down
```

`task checks` runs lint, type checks, and pytest. It does not start a test database.

### Linting and type checking

```bash
ruff check .
mypy app wsgi.py __appsignal__.py
```

### Unit tests

Tests use a PostgreSQL database (same as CI):

```bash
export DATABASE_URL=postgresql+psycopg2://postgres:postgres@localhost:5432/weather_test
docker compose exec db psql -U postgres -c "CREATE DATABASE weather_test;" 2>/dev/null || true
pytest -v
pytest -v --cov=app --cov-report=term-missing
```

### E2E tests (Playwright)

Start the app locally, then run tests from the `e2e/` directory:

```bash
# Terminal 1 — app
export DATABASE_URL=postgresql+psycopg2://postgres:postgres@localhost:5432/weather_e2e
flask db upgrade
printf 'e2euser\ne2epass\ne2epass\n' | flask users-create
flask run --port 5000

# Terminal 2 — tests
cd e2e
npm ci
npx playwright install chromium
BASE_URL=http://localhost:5000 E2E_USERNAME=e2euser E2E_PASSWORD=e2epass npm test
```

E2E suites cover auth, cities, settings, scheduler, tools, logs, and admin navigation.

## Project layout

```
app/
  admin.py, admin_views.py   # Flask-Admin setup and custom views
  blueprints/auth.py         # Login / logout
  cli.py                     # Flask CLI commands
  factory.py                 # Application factory
  models.py                  # User, City, OmWeatherRecord, AppSettings
  scheduler.py               # APScheduler background jobs
  services/                  # Weather fetch, geocoding, seed helpers
  templates/                 # Jinja2 templates (admin UI)
e2e/                         # Playwright tests (TypeScript)
migrations/                  # Alembic database migrations
tests/                       # pytest unit tests
__appsignal__.py             # AppSignal client config (optional, env-driven)
wsgi.py                      # WSGI entry point (loads .env, starts AppSignal)
docker-compose.yml           # web + worker services (external PostgreSQL on infra)
docker-compose.dev.yml       # local web + worker + PostgreSQL + Redis
docker-compose.with-infra.yml   # self-contained web + worker + PostgreSQL + Redis stack
deploy.env.example           # production environment template
Dockerfile                   # Production image (Gunicorn)
```

## CI

GitHub Actions (`.github/workflows/ci.yml`) runs on every push and pull request:

1. **docker-compose** — validate all Compose configurations, start each stack, check the web health status and `/health` endpoint, then apply migrations
2. **lint-and-test** — ruff, mypy, pytest with coverage (PostgreSQL service)
3. **e2e** — starts the app, seeds a user, runs Playwright with VCR-cached API responses

## Production notes

- Set `DATABASE_URL` with the `postgresql+psycopg2://` scheme. Updating the application code does not change an existing server `.env` file.
- For the shared-infrastructure deployment, create `.env` from `deploy.env.example`; keep `.env.example` for local development.

- Set a strong `SECRET_KEY`.
- Use a managed PostgreSQL instance and set `DATABASE_URL` accordingly. For a shared PostgreSQL 16 setup on a VPS (one instance, multiple Docker apps), see [docs/example-postgresql-docker-compose/README.md](docs/example-postgresql-docker-compose/README.md).
- Apply migrations with `flask db upgrade` before using a new database; the Docker image does not run migrations automatically.
- API and error logs are stored in **Redis** (last 100 entries per log) when `REDIS_URL` is configured. Without Redis, these logs are disabled. The bundled infrastructure overlay configures Redis for both web and worker processes.
- For optional monitoring, set `APPSIGNAL_PUSH_API_KEY` and `APPSIGNAL_APP_NAME` (see [AppSignal monitoring](#appsignal-monitoring-optional)).
