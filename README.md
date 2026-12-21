# Task Queue System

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
- **Tests**: 418 unit and integration tests with pytest that run without Redis or PostgreSQL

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
│   ├── api/              # API endpoints
│   │   ├── health.py     # Health check endpoints
│   │   └── tasks.py      # Task CRUD endpoints
│   ├── core/             # Core configuration
│   │   ├── config.py     # Settings management
│   │   └── database.py   # Database configuration
│   ├── models/           # SQLAlchemy models
│   │   └── task.py       # Task model
│   ├── schemas/          # Pydantic schemas
│   │   └── task.py       # Request/response schemas
│   ├── services/         # Business logic
│   │   └── task_service.py  # Task operations
│   ├── workers/          # Celery workers
│   │   └── celery_app.py    # Celery configuration
│   └── main.py           # FastAPI application
├── tests/                # Test suite
│   ├── unit/            # Unit tests
│   └── integration/     # Integration tests
├── requirements.txt      # Python dependencies
├── docker-compose.yml   # Docker Compose configuration
├── Dockerfile           # Docker image
└── README.md           # This file
```

## Quick Start

### Prerequisites

- Python 3.12
- For the full system: PostgreSQL and Redis, or Docker & Docker Compose
- For tests and a local demo: nothing else (SQLite + Celery eager mode)

### Using Docker Compose

```bash
# Copy environment configuration
cp .env.example .env

# Start all services (the api service runs `alembic upgrade head` first)
docker-compose up -d

# Access API
curl http://localhost:8000/health
```

### Local Development

```bash
# Create virtual environment (Python 3.12)
python3.12 -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt

# Set up environment
cp .env.example .env

# Create the database schema
alembic upgrade head

# Start API server
uvicorn app.main:app --reload

# In another terminal, start Celery worker (add --pool=solo on Windows)
celery -A app.workers.celery_app worker --loglevel=info

# In a third terminal, start the dispatcher (sends pending tasks to Celery
# by priority, within rate limits). Run exactly one.
python -m app.scheduling.run_dispatcher
```

No Redis, PostgreSQL or Docker? Set `DATABASE_URL=sqlite:///./taskqueue.db`
and `CELERY_TASK_ALWAYS_EAGER=true` in `.env` to run tasks inside the API
process. See [docs/running-locally.md](docs/running-locally.md) for
step-by-step Windows instructions and what that mode does not show.

## API Endpoints

### Health Check
- `GET /health` - Check application health status

### Tasks
- `POST /api/v1/tasks` - Create a new task
- `GET /api/v1/tasks` - List tasks (with filtering)
- `GET /api/v1/tasks/{task_id}` - Get task details
- `POST /api/v1/tasks/{task_id}/cancel` - Cancel a task
- `DELETE /api/v1/tasks/{task_id}` - Delete a task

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

## Task Status

- `pending` - Task created, waiting to be processed
- `processing` - Task is being executed
- `completed` - Task finished successfully
- `failed` - Task execution failed
- `cancelled` - Task was cancelled

## Running Tests

```bash
# Run all tests
pytest

# Run with coverage
pytest --cov=app tests/

# Run specific test file
pytest tests/unit/test_task_service.py

# Run integration tests only
pytest tests/integration/
```

## Configuration

Edit `.env` file to customize:

- `DATABASE_URL` - PostgreSQL connection string
- `REDIS_URL` - Redis connection URL
- `API_HOST` / `API_PORT` - API server address
- `LOG_LEVEL` - Logging verbosity
- `DEBUG` - Development mode

## Architecture

See [ARCHITECTURE.md](ARCHITECTURE.md) for detailed architecture documentation.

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
