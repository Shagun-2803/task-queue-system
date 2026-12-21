# Task Queue System

[![CI](https://github.com/Shagun-2803/task-queue-system/actions/workflows/ci.yml/badge.svg?branch=feature/portfolio-extensions)](https://github.com/Shagun-2803/task-queue-system/actions/workflows/ci.yml)

## Based on VivekChowdry/task-queue-system

This repository is a fork of
[VivekChowdry/task-queue-system](https://github.com/VivekChowdry/task-queue-system),
used under its MIT license (see [LICENSE](LICENSE), which is unchanged).
The original design, API and code are theirs; the list below is what I
changed or added in this fork.

### What I added

- **Tests run without Redis or PostgreSQL:** they use SQLite and Celery eager
  mode, configured in `tests/conftest.py`. Before, every test that created a
  task failed after about 110 s trying to reach Redis.
- **Fixed a lost-update bug:** the API overwrote the worker's final status
  (`completed`/`failed`) with `processing`. As part of the fix, `started_at`
  is now set, where before it was always null. See
  [docs/task-lifecycle.md](docs/task-lifecycle.md).
- **Alembic migrations** replace the manual `create_all` step, with a test
  that fails if the models and migrations drift apart.
- **Deployment config fixes:** the Compose services were missing
  `CELERY_RESULT_BACKEND`; Python 3.12 in the Dockerfile; a complete
  `.env.example`.
- **No passwords in logs:** the database password is no longer written to
  the startup log.
- **Test suite (29 → 102 tests, branch coverage on):** validation,
  filtering, cancel, delete, failure and retry paths, health. These tests
  found 10 bugs, now fixed (one of them a regression of my own). See
  [docs/testing.md](docs/testing.md).
  - Status changes are now atomic compare-and-set updates, so a user's cancel
    can't be overwritten by a finishing worker, and vice versa.
  - Retries honour each task's `max_retries` and record `retry_count`.
  - Unknown status filters return 422, and cancelling a finished task
    returns 409.
  - Deleted tasks are no longer retried by the worker.
  - `/health` has timeouts and understands eager mode.
- **Retry policy written from scratch:** exponential backoff with full
  jitter and a delay cap, with a policy per task type (`task_type`). It's a
  pure, stdlib-only module (`app/retry/`) with property-style unit tests,
  plus a simulation (`scripts/backoff_demo.py`) showing the effect of
  jitter. See [docs/retry-backoff.md](docs/retry-backoff.md).
- **Priority scheduling and rate limiting written from scratch:** a binary
  heap, a priority queue with linear aging (so low-priority tasks can't
  starve), and a token-bucket rate limiter per task type. All three are pure
  modules with property tests. A dispatcher uses them to send tasks to
  Celery only while worker slots are free, because before this `priority`
  had no effect. A simulation (`scripts/starvation_demo.py`) shows
  starvation without aging and none with it. See
  [docs/priority-scheduling.md](docs/priority-scheduling.md).
- **Task dependencies (a DAG) written from scratch:** Kahn's algorithm with
  cycle detection that reports the actual cycle, plus a level-by-level
  descendant search. `depends_on` makes a task wait for its parents, and
  `POST /api/v1/workflows` creates dependent tasks together, rejecting
  cycles. When a task fails or is cancelled, everything downstream of it is
  cancelled, including when an unfinished task is deleted (otherwise the
  edge table's `ON DELETE CASCADE` would quietly free its children). See
  [docs/task-dependencies.md](docs/task-dependencies.md).
- **Cron parser written from scratch:** a lexer, a recursive-descent
  parser that builds a syntax tree, and next-run computation. It supports
  lists, ranges, steps, month and day names, and macros, with Vixie cron's
  day-of-month/day-of-week rule. Errors give the position, with a caret.
  The next-run calculation is checked against a brute-force scan.
  `GET /api/v1/cron/next` previews the runs. Recurring scheduled tasks are
  not built yet. See [docs/cron.md](docs/cron.md).
- **Metrics and CI:** `GET /metrics` gives task counts per status and
  p50/p95/max of queue wait, run time and end-to-end time. The percentiles
  are computed by hand with linear interpolation and checked against
  Python's `statistics` module. A script checks that `API.md` documents
  exactly the endpoints the app serves. GitHub Actions runs the tests with a
  95 % coverage minimum, and an end-to-end job runs migrations on
  PostgreSQL 16 and a smoke test with a real Celery worker and Redis 7.
  Checking all this found two bugs, now fixed: a fresh-clone run showed
  `created_at` losing its fractions of a second on SQLite, and the CI job
  showed that an unpinned `kombu` stopped a real worker from starting. See [docs/metrics-and-ci.md](docs/metrics-and-ci.md).
- **Documentation:** [docs/running-locally.md](docs/running-locally.md)
  (Windows, no Docker, and what eager mode does not show).

**AI assistance:** I made these changes with the help of an AI coding
assistant (Claude Code). Each change is a small commit with tests, and the
reasoning is written up in `docs/`.

---

A distributed task queue and job scheduler microservice built with Python, FastAPI, Celery, PostgreSQL, and Redis.

## Features

- **Async Task Processing**: Distribute heavy workloads to background workers
- **Job Persistence**: Store task history and results in PostgreSQL
- **Message Queue**: Redis-backed Celery for reliable task distribution
- **REST API**: Complete API for task management and monitoring
- **Health Checks**: Built-in health monitoring for database and Redis
- **Retry Logic**: Automatic task retries with exponential backoff (up to each task's `max_retries`; exponential backoff with full jitter and a cap, per task type)
- **Task Dependencies**: Tasks can wait for other tasks (`depends_on`); workflows of dependent tasks are created in one request, with cycle detection
- **Cron Expressions**: Validate a cron expression and preview its next run times (UTC)
- **Priority Scheduling**: A dispatcher sends tasks to Celery in priority order, with aging (so low priority cannot starve) and a per-task-type token-bucket rate limit
- **Docker Support**: Docker and Docker Compose (development setup)
- **Tests**: 452 unit and integration tests with pytest that run without Redis or PostgreSQL

## Tech Stack

- **Framework**: FastAPI
- **Task Queue**: Celery with Redis
- **Database**: PostgreSQL with SQLAlchemy ORM
- **Validation**: Pydantic
- **Testing**: Pytest
- **Containerization**: Docker & Docker Compose

## Project Structure

```
task-queue-system/
├── app/
│   ├── api/              # HTTP endpoints: tasks, workflows, cron, metrics, health
│   ├── core/             # settings (config.py) and database setup
│   ├── models/           # SQLAlchemy models: tasks, task_dependencies
│   ├── schemas/          # Pydantic request/response schemas
│   ├── services/         # TaskService: create, run, retry, cancel, cascade
│   ├── workers/          # Celery app and the process_task worker task
│   ├── scheduling/       # binary heap, aging priority queue, token bucket, dispatcher
│   ├── retry/            # backoff with full jitter, per-task-type policies
│   ├── dag/              # Kahn's algorithm, cycle detection, descendants
│   ├── cron/             # cron lexer, recursive-descent parser, next run
│   ├── metrics/          # percentiles (p50/p95)
│   └── main.py           # FastAPI application
├── alembic/              # database migrations (0001-0004)
├── scripts/              # demos, API docs check, end-to-end smoke test
├── tests/unit/           # pure logic, config files
├── tests/integration/    # API, worker, dispatcher, migrations (SQLite, eager Celery)
├── docs/                 # one document per feature (see "What I added")
└── .github/workflows/    # CI
```

## How to run

### Option A: Windows, no Docker, Redis or PostgreSQL (verified from a fresh clone)

Uses SQLite and runs tasks inside the API process (Celery eager mode). Good
for the tests and for trying the API. It does not show real queuing; see
option B for that. In PowerShell:

```powershell
git clone https://github.com/Shagun-2803/task-queue-system.git
cd task-queue-system
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt

# Settings: start from the example, switch to SQLite and eager mode
Copy-Item .env.example .env
(Get-Content .env) -replace '^DATABASE_URL=.*', 'DATABASE_URL=sqlite:///./taskqueue.db' -replace '^CELERY_TASK_ALWAYS_EAGER=.*', 'CELERY_TASK_ALWAYS_EAGER=true' | Set-Content .env

alembic upgrade head          # create the database schema
python -m pytest -q           # run the tests
uvicorn app.main:app --port 8000
```

Then, in a second terminal (or open http://127.0.0.1:8000/docs):

```powershell
curl.exe -X POST http://127.0.0.1:8000/api/v1/tasks -H "Content-Type: application/json" -d '{\"name\": \"hello\", \"priority\": \"high\"}'
curl.exe http://127.0.0.1:8000/metrics
python scripts/smoke_test.py http://127.0.0.1:8000
```

If `Activate.ps1` is blocked by the execution policy, run
`Set-ExecutionPolicy -Scope Process RemoteSigned` in that terminal first.
On macOS or Linux, use `python3.12 -m venv .venv`, `source .venv/bin/activate`
and `cp .env.example .env`.

### Option B: the full system (PostgreSQL, Redis, worker, dispatcher)

With Docker:

```bash
cp .env.example .env
docker-compose up -d          # postgres, redis, api (runs migrations first), worker, dispatcher
curl http://localhost:8000/health
```

Without Docker, start PostgreSQL and Redis yourself (on Windows: WSL,
Memurai or Docker; see [docs/running-locally.md](docs/running-locally.md)),
keep the defaults from `.env.example`, and run three processes:

```bash
alembic upgrade head
uvicorn app.main:app --port 8000
celery -A app.workers.celery_app worker --loglevel=info      # add --pool=solo on Windows
python -m app.scheduling.run_dispatcher                      # exactly one
```

Honest status: I could not run option B on my machine (no Docker or Redis).
The CI `end-to-end` job does the same thing without Docker on GitHub's
servers, with PostgreSQL 16 and Redis 7: migrations, a worker, the
dispatcher, the API and `scripts/smoke_test.py`. It passes (from run #6).
The Compose file itself is still not run anywhere.

## API Endpoints

Full reference: [API.md](API.md). `scripts/check_api_docs.py` (run in CI)
fails if it and the code disagree.

- `GET /` - name and version
- `GET /health` - database and Redis status
- `GET /metrics` - task counts per status, latency p50/p95
- `POST /api/v1/tasks` - create a task (`priority`, `task_type`, `depends_on`, ...)
- `GET /api/v1/tasks` - list tasks (filter by status, paginated)
- `GET /api/v1/tasks/{task_id}` - task details
- `POST /api/v1/tasks/{task_id}/cancel` - cancel (and its dependent tasks)
- `DELETE /api/v1/tasks/{task_id}` - delete
- `POST /api/v1/workflows` - several dependent tasks at once (cycles rejected)
- `GET /api/v1/cron/next` - check a cron expression, preview its next runs

## Task Creation Example

```bash
curl -X POST http://localhost:8000/api/v1/tasks \
  -H "Content-Type: application/json" \
  -d '{
    "name": "data_processing",
    "description": "Process user records",
    "payload": {
      "user_ids": [1, 2, 3],
      "operation": "export"
    },
    "priority": "high",
    "max_retries": 3
  }'
```

## Architecture

```mermaid
flowchart LR
    client([Client]) -->|HTTP| api[FastAPI API]
    api -->|"store task: pending"| db[(PostgreSQL)]
    api -->|"read status, metrics"| db
    dispatcher["Dispatcher: priority with aging,<br/>rate limits, dependencies"] -->|"load runnable tasks, claim"| db
    dispatcher -->|"send, only to free worker slots"| redis[(Redis broker)]
    redis --> worker[Celery worker]
    worker -->|"status, result, retries"| db
```

The API only stores a task. The dispatcher decides what runs next and sends
it to Redis only when a worker slot is free, so the order is decided in the
dispatcher's priority queue, not by Redis's first-in-first-out list. See
[docs/priority-scheduling.md](docs/priority-scheduling.md).
([ARCHITECTURE.md](ARCHITECTURE.md) is the original project's description,
from before the dispatcher.)

### Task lifecycle

```mermaid
stateDiagram-v2
    [*] --> pending: created
    pending --> processing: dispatched, worker starts it
    processing --> completed: success
    processing --> pending: failed, retries left
    processing --> failed: failed, no retries left
    pending --> cancelled: cancelled, or a dependency failed
    processing --> cancelled: cancelled
    completed --> [*]
    failed --> [*]
    cancelled --> [*]
```

- `pending` - waiting: for its parents, a free worker slot, a rate-limit
  token, or a retry delay
- `processing` - running on a worker
- `completed` - finished successfully
- `failed` - failed with no retries left; tasks that depend on it are cancelled
- `cancelled` - cancelled by a user, or because a task it depends on failed

## Running Tests

```bash
python -m pytest -q                                              # all tests
python -m pytest -q --cov=app --cov-report=term-missing          # with branch coverage
python -m pytest tests/unit                                      # pure logic only
python scripts/check_api_docs.py                                 # API.md matches the code
```

The tests use SQLite and Celery in eager mode, so they need no Redis,
PostgreSQL or Docker. CI ([.github/workflows/ci.yml](.github/workflows/ci.yml))
runs them with a 95 % coverage minimum, plus the end-to-end job described
above.

## Configuration

All settings, with comments, are in [.env.example](.env.example) (a test
checks it lists every setting). The main ones:

- `DATABASE_URL` - PostgreSQL (or SQLite) connection string
- `CELERY_BROKER_URL`, `CELERY_RESULT_BACKEND`, `REDIS_URL` - Redis
- `CELERY_TASK_ALWAYS_EAGER` - run tasks inside the API process (no Redis)
- `DISPATCH_MAX_IN_FLIGHT`, `DISPATCH_INTERVAL`, `SCHEDULER_AGING_INTERVAL` - dispatcher
- `API_HOST` / `API_PORT`, `LOG_LEVEL`, `DEBUG`

## Contributing

1. Fork the repository
2. Create a feature branch
3. Make your changes and add tests
4. Ensure tests pass: `pytest`
5. Format code: `black . && isort .`
6. Submit a pull request

## License

MIT License - see LICENSE file for details

## Support

For issues and questions, please open an issue on GitHub.
