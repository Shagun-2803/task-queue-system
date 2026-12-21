# Running locally (Windows, no Docker)

This explains how to run the API and the tests on a Windows machine that has
Python 3.12 but no Docker, Redis or PostgreSQL, and what you lose by doing so.

## 1. Set up

```powershell
py -3.12 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
```

Edit `.env` for the "no servers" setup:

```ini
DATABASE_URL=sqlite:///./taskqueue.db
CELERY_TASK_ALWAYS_EAGER=true
```

## 2. Create the database schema

```powershell
alembic upgrade head
```

The schema is created **only** by Alembic migrations (see "Why migrations"
below). The app no longer creates tables when it starts.

## 3. Start the API

```powershell
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000/docs for the interactive Swagger UI.

## 4. Try a task

```powershell
curl.exe -X POST http://127.0.0.1:8000/api/v1/tasks -H "Content-Type: application/json" -d '{\"name\": \"data_processing\", \"payload\": {\"user_ids\": [1, 2, 3]}, \"priority\": \"high\"}'
curl.exe http://127.0.0.1:8000/api/v1/tasks/1
curl.exe "http://127.0.0.1:8000/api/v1/tasks?status=completed"
```

(Use `curl.exe`, not `curl`: in Windows PowerShell 5.1, `curl` is an alias for
`Invoke-WebRequest`.)

With eager mode the POST already returns `"status": "completed"`, with
`started_at`, `completed_at` and the echoed `result` filled in.

## 5. Run the tests

```powershell
pytest
pytest --cov=app --cov-report=term-missing
```

The tests need no `.env`. `tests/conftest.py` sets its own environment
before the app is imported: a temporary SQLite file, eager mode and an
in-memory Celery broker. That means a test can never reach a real Redis or
PostgreSQL by accident.

## What "eager mode" is, and what it does not show

`CELERY_TASK_ALWAYS_EAGER=true` makes `process_task.apply_async(...)` call the
task function directly, inside the API process, before the HTTP response is
sent. There is no broker, no queue and no worker process.

That is good enough to test the logic: status changes, results, failures and
the database writes of both the API and the "worker". It is **not** a queue:

| Real system (Redis + worker)                     | Eager mode                                  |
|--------------------------------------------------|---------------------------------------------|
| POST returns immediately with `pending`          | POST waits for the task and returns `completed` |
| Work runs in a separate worker process           | Work runs inside the API request             |
| Retries wait `countdown` seconds                 | Retries happen immediately (countdown ignored) |
| `cancel` can revoke a task that is still queued  | Nothing is ever queued, so there is nothing to revoke |
| `/health` shows Redis `connected`                | `/health` shows Redis `disconnected` / `degraded` (and takes about 4 s, because it still tries to ping Redis) |

So these need a real Redis and a worker: real queuing, real retry delays,
revoking queued tasks, and running several workers.

## Running with a real Redis and worker

Set `CELERY_TASK_ALWAYS_EAGER=false` in `.env`, start Redis with one of the
options below, then run the API and, in a second terminal, the worker:

```powershell
celery -A app.workers.celery_app worker --loglevel=info --pool=solo
```

`--pool=solo` matters on Windows. Celery's default "prefork" pool is not
supported on Windows, so the worker runs tasks one at a time in its own
process instead.

and, in a third terminal, the dispatcher. Without it, new tasks stay
`pending` (see [priority-scheduling.md](priority-scheduling.md)):

```powershell
python -m app.scheduling.run_dispatcher
```

With `--pool=solo` the worker runs one task at a time, so set
`DISPATCH_MAX_IN_FLIGHT=1` for priority ordering to work best.

Ways to get Redis on Windows:

1. **WSL 2 (Ubuntu):** `sudo apt install redis-server`, then
   `sudo service redis-server start`. WSL 2 forwards `localhost:6379` to
   Windows, so the default URLs in `.env.example` work.
2. **Memurai:** a Redis-compatible server that runs natively on Windows
   (its Developer edition is free for development). It listens on port 6379.
3. **Docker Desktop:** `docker run -p 6379:6379 redis:7-alpine`, or the whole
   stack with `docker compose up` (that also starts PostgreSQL and runs
   `alembic upgrade head` before the API starts).

> **Not verified here.** None of these three options, and neither the real
> worker nor `docker compose`, was run while preparing this fork, because the
> development machine had no Redis or Docker. Only the eager-mode setup above
> and the test suite were actually run on it. Later, the CI `end-to-end` job
> ran a real worker and the dispatcher with Redis 7 and PostgreSQL 16 on
> GitHub's servers (see [metrics-and-ci.md](metrics-and-ci.md)). Docker
> Compose and real retry delays are still not verified.

## Why migrations (Alembic) instead of `create_all`

The original project created tables with `Base.metadata.create_all()`, both at
startup and as a manual README step. `create_all` only creates tables that are
missing. It never adds a column to an existing table or changes a type, so
the first model change would leave existing databases out of date with no
record of what changed.

An Alembic migration is a versioned, reviewable script with an `upgrade()`
and a `downgrade()`, and the database records which version it is at (in the
`alembic_version` table). Design decisions:

- **One source for the database URL:** `alembic/env.py` reads
  `DATABASE_URL` through the app's own settings, so the app and its
  migrations can never point at different databases.
- **Batch mode:** SQLite cannot `ALTER` most columns. Alembic's batch mode
  works around that by copying the table, which keeps later migrations
  working on SQLite too.
- **Portable defaults:** autogenerate wrote a SQLite-specific default
  (`(CURRENT_TIMESTAMP)`). I changed it to `sa.func.now()`, which becomes
  `now()` on PostgreSQL.
- **PostgreSQL ENUM types:** on PostgreSQL, `taskstatus` and `taskpriority`
  are separate database types that survive `DROP TABLE`. The downgrade drops
  them, so downgrade then upgrade works. I checked this only offline, with
  `alembic upgrade head --sql`, not against a running PostgreSQL.
- **Guarding against drift:** `tests/integration/test_migrations.py` runs the
  migrations on an empty database and asks Alembic to compare the result
  with the models. If someone changes a model without writing a migration,
  that test fails.
- **Speed:** the rest of the tests build the schema with `create_all`
  (faster per test). That is safe because the drift test proves the two
  produce the same schema.
