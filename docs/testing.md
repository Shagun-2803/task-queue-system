# Testing: what is covered, how, and what is not

## The numbers, honestly

| | Before Task 1 | After Task 1 |
|---|---|---|
| Tests | 29 | 102 |
| Line + branch coverage of `app/` | 90 % | 99 % |
| Real bugs found by the new tests | – | 9 (plus one regression I had introduced myself) |

Read the coverage number carefully. Before Task 1 the service was already
88 % covered, and yet the new tests found bugs in exactly that code. Coverage
says a line *ran*. It does not say anything *checked* the result. Most of the
bugs below were in "covered" code. The useful question is not "is this line
covered?" but "which situation would break this, and is there a test for
that situation?".

Run it yourself:

```powershell
pytest --cov
```

Branch coverage is on by default (`setup.cfg`). Two branches are still
uncovered: the `if __name__ == "__main__"` block in `app/main.py`, and the
case in `/health` where creating the Redis client itself raises.

## How the test setup works

`tests/conftest.py` sets environment variables *before* the app is imported:

- `DATABASE_URL`: a temporary SQLite file. The tables are recreated before
  every test, so tests cannot affect each other.
- `CELERY_TASK_ALWAYS_EAGER=true`: `.delay()` / `apply_async()` run the task
  immediately, in the test process.
- An in-memory broker, so no test can reach a real Redis by accident.

The API and the eager "worker" use the **same** engine, so they really share
one database, just as the real API and worker do.

### Simulating concurrency without threads

The interesting bugs are races: two writers (the API and a worker) changing
the same row. Threads would make such tests slow and flaky. Instead the tests
force the bad ordering deterministically:

1. **Eager mode is the "fast worker" ordering.** The worker finishes *inside*
   `apply_async()`, before the API code continues. That is how the
   lost-update bug in `create_task` was caught (see
   [task-lifecycle.md](task-lifecycle.md)).
2. **A handler that acts in the middle of a run.** Tests replace
   `TaskService._run` (the place where the real work happens) with a function
   that opens a *second* database session, like a separate API request, and
   cancels or deletes the task before returning. This places "the user
   cancels while the task is running" at an exact point.
3. **A wrapped `_transition`.** For two cancels racing each other, the test
   lets "another request" make the change just before our conditional
   update runs.

### Faking only what is outside the process

`/health` tests replace `Redis.from_url` with a small fake, and broker tests
replace `celery_app.control.revoke`. Everything else (database, Celery task
code, FastAPI routing) is real. Faking less means testing more of the real
code.

## What each test file covers

| File | Tests | Covers |
|---|---|---|
| `integration/test_api.py` | 6 | the original happy-path API tests (fixed where they encoded the bug) |
| `integration/test_api_validation.py` | 22 | invalid bodies, ids, pagination → 422/404; defaults; boundary values |
| `integration/test_api_filtering.py` | 12 | status filter for every status, unknown status, paging, ordering |
| `integration/test_task_lifecycle.py` | 4 | status order and timestamps; the worker's result is not overwritten |
| `integration/test_cancel.py` | 9 | cancel in each status, idempotency, 409, cancel during a run, revoke |
| `integration/test_delete.py` | 10 | delete in each status, twice, during a run; worker and deleted task |
| `integration/test_failure_retry.py` | 13 | number of attempts for 0-10 retries, recovery, recorded errors, cancel during retry |
| `integration/test_health.py` | 5 | each dependency up/down, timeouts, eager mode |
| `integration/test_migrations.py` | 4 | upgrade, downgrade, models and migrations in sync, no `create_all` at startup |
| `unit/test_task_service.py` | 8 | service edge cases (unknown ids, racing cancels) |
| `unit/test_config_files.py` | 4 | `.env.example`, Compose and Dockerfile settings |
| `unit/test_logging.py` | 5 | passwords are masked in logs |

## Bugs the new tests found

Each one has its own commit: first a failing test, then the fix.

| # | Bug | Fix |
|---|---|---|
| 1 | `?status=complete` (typo) → 200 with an empty list | Parameter typed as the enum → 422 |
| 2 | List had no `ORDER BY`, so pages could overlap on PostgreSQL | `ORDER BY id` |
| 3 | Cancel during a run was overwritten by the worker's `completed` | Compare-and-set (below) |
| 4 | Worker ran a task that was already cancelled | Worker only starts `pending` tasks |
| 5 | Cancelling a finished task → 200, nothing changed | 409 Conflict |
| 6 | Cancel in eager mode contacted the broker (hangs without Redis) | No revoke in eager mode |
| 7 | Deleted task → worker raised, and Celery retried it 3 times | `TaskNotFound` is acknowledged, not retried |
| 8 | Task deleted before the API re-read it → POST answered 500 | Return a snapshot of the row as created |
| 9 | `max_retries` per task ignored (Celery hard-coded 3); `retry_count` never set; old error kept after success | Retry decision from the task's own row |
| – | **My regression:** after fix 3, retries silently did nothing | Same commit as 9 |
| 10 | `/health`: no timeouts (~4 s with Redis down), client never closed, "degraded" in eager mode | 1 s timeouts, close, eager-aware |

### The regression, and what it taught

Fix 3 made the worker start only `pending` tasks. But a failed attempt left
the task `failed`, so the retry was refused. Retries simply stopped
happening. All tests stayed green, because **no test exercised a retry**.
That is the strongest argument for this task: the retry tests written next
failed immediately and exposed it.

## Design decision: compare-and-set for status changes

Every status change is a single conditional statement:

```sql
UPDATE tasks SET status = :new, ...
WHERE id = :id AND status IN (:allowed_old_statuses)
```

The database runs it atomically, and the number of changed rows (0 or 1) says
whether we won. In code this is `TaskService._transition`. The rules:

| Who | From | To |
|---|---|---|
| worker starts | pending | processing |
| worker succeeds | processing | completed |
| worker fails, retries left | processing | pending (`retry_count + 1`) |
| worker fails, no retries left | processing | failed |
| user cancels | pending, processing | cancelled |

So when the user cancels during a run, the worker's later
`processing → completed` matches no row, and the late result is dropped.

**Why not read, check in Python, then write?** Between the read and the
write, another process can change the row. That is the race itself.
`SELECT ... FOR UPDATE` (a row lock) would also work, but it holds a lock
across a round-trip, and SQLite does not support it. One conditional UPDATE
needs no lock and works on both databases.

`retry_count = retry_count + 1` is likewise computed **by the database**
(`Task.retry_count + 1` in SQLAlchemy), not read into Python, incremented and
written back. That avoids a second, smaller lost update.

## What these tests do NOT show

- **Real timing.** Eager mode ignores retry countdowns, so the delay between
  attempts is untested here. Task 2 moves the delay calculation into a pure
  function that can be tested without waiting.
- **A real broker.** Revoking a queued message in Redis, worker restarts and
  message redelivery need Redis and a worker process (see
  [running-locally.md](running-locally.md)).
- **True parallelism.** The races are forced into a fixed order. Two workers
  running genuinely in parallel against PostgreSQL were not tested.
- **PostgreSQL itself.** All tests use SQLite. Differences such as ENUM
  types, `ORDER BY` without a key, and isolation levels are reasoned about
  above, not tested.
- **Deprecation warnings** (116 in a run): `datetime.utcnow()`, Pydantic
  class-based `Config`, and SQLAlchemy's old `declarative_base` import. They
  are harmless today and are left for the polish task.
