# Deliverables

This is a summary of the portfolio work on this fork of
[VivekChowdry/task-queue-system](https://github.com/VivekChowdry/task-queue-system).
All of it is on the branch `feature/portfolio-extensions`, which is 50+ small
commits ahead of `master`. Each change came with its test, written first.

- **Tests:** 29 at the start, 452 now. Branch coverage is about 98 %, and CI
  requires at least 95 %.
- **CI:** two GitHub Actions jobs, both green from run #6.
  - **Tests:** SQLite and Celery in eager mode.
  - **End-to-end:** PostgreSQL 16, Redis 7, a real worker, the dispatcher,
    and a smoke test.

## (a) Files changed or added

The list compares against the original project (`git diff --name-status
master...feature/portfolio-extensions`). **A** = added, **M** = modified.

### Application code (`app/`)

| File | | What |
|---|---|---|
| `app/api/tasks.py` | M | `task_type`, `depends_on`, status filter validation, 409 on cancelling a finished task, cascade on delete |
| `app/api/workflows.py` | A | `POST /api/v1/workflows`: dependent tasks created together, all or nothing |
| `app/api/cron.py` | A | `GET /api/v1/cron/next`: next runs of a cron expression |
| `app/api/metrics.py` | A | `GET /metrics`: counts per status, p50/p95/max latencies |
| `app/api/health.py` | M | timeouts; understands eager mode |
| `app/main.py` | M | registers the new routers |
| `app/core/config.py` | M | dispatcher, retry and eager-mode settings |
| `app/core/database.py` | M | no password in logs; SQLite foreign keys on |
| `app/models/task.py` | M | `task_type`, `dispatched_at`, `retry_count`, dependency table, `created_at` with microseconds |
| `app/schemas/task.py` | M | validation for the new fields |
| `app/services/task_service.py` | M | compare-and-set status changes, retries, dependency cascade |
| `app/workers/celery_app.py` | M | retry with full-jitter backoff per task type |
| `app/retry/backoff.py`, `app/retry/policies.py` | A | exponential backoff with full jitter; policy per task type |
| `app/scheduling/heap.py` | A | binary min-heap, written from scratch |
| `app/scheduling/priority_queue.py` | A | priority queue with linear aging |
| `app/scheduling/token_bucket.py`, `app/scheduling/rate_limits.py` | A | token-bucket rate limiter per task type |
| `app/scheduling/dispatcher.py`, `app/scheduling/run_dispatcher.py` | A | sends tasks to Celery in priority order, only while worker slots are free |
| `app/dag/graph.py` | A | Kahn's topological sort with cycle reporting; descendants by BFS |
| `app/cron/lexer.py`, `parser.py`, `nodes.py`, `schedule.py`, `errors.py` | A | cron lexer, recursive-descent parser, syntax tree, next-run search |
| `app/metrics/percentiles.py` | A | percentiles by linear interpolation |
| `app/*/__init__.py` (retry, scheduling, dag, cron, metrics) | A | package files |

### Database migrations

| File | | What |
|---|---|---|
| `alembic.ini`, `alembic/env.py`, `alembic/script.py.mako` | A | Alembic setup, replacing `create_all` |
| `alembic/versions/0001` to `0004` | A | tasks table, `task_type`, `dispatched_at`, `task_dependencies` |

### Scripts

| File | | What |
|---|---|---|
| `scripts/backoff_demo.py` | A | simulation: retries with and without jitter |
| `scripts/starvation_demo.py` | A | simulation: starvation with and without aging |
| `scripts/check_api_docs.py` | A | fails if `API.md` and the real routes differ |
| `scripts/smoke_test.py` | A | end-to-end check against a running server |

### Configuration and CI

| File | | What |
|---|---|---|
| `.github/workflows/ci.yml` | A | the two CI jobs |
| `requirements.txt` | M | Alembic, PyYAML; `kombu` pinned (see [metrics-and-ci.md](metrics-and-ci.md)) |
| `.env.example` | M | every setting, with comments, no secrets |
| `Dockerfile`, `docker-compose.yml` | M | Python 3.12; missing `CELERY_RESULT_BACKEND`; dispatcher service |
| `.gitignore`, `setup.cfg` | M | ignore `coverage.xml`; branch coverage settings |

### Documentation

| File | | What |
|---|---|---|
| `README.md` | M | "Based on" credit, "What I added", how to run, Mermaid diagrams, CI badge |
| `API.md` | M | the new endpoints |
| `ARCHITECTURE.md` | M | a note that it predates the dispatcher (otherwise the original author's text) |
| `docs/running-locally.md` | A | Windows without Docker; what eager mode doesn't show |
| `docs/task-lifecycle.md` | A | the lost-update bug and compare-and-set |
| `docs/testing.md` | A | the test suite and the bugs it found |
| `docs/retry-backoff.md` | A | backoff and jitter maths |
| `docs/priority-scheduling.md` | A | heap, aging, token bucket, dispatcher |
| `docs/task-dependencies.md` | A | DAG, Kahn's algorithm, cascade, workflow API |
| `docs/cron.md` | A | lexer, grammar, parser, next-run search |
| `docs/metrics-and-ci.md` | A | percentiles, `/metrics`, docs check, CI, the kombu bug |
| `docs/deliverables.md` | A | this file |

### Tests (`tests/`)

| File | | What |
|---|---|---|
| `tests/conftest.py` | A | SQLite temp database, Celery eager mode |
| `tests/unit/test_task_service.py`, `tests/integration/test_api.py` | M | updated for the fixes |
| `tests/unit/`: `test_heap`, `test_aging_queue`, `test_token_bucket`, `test_backoff`, `test_retry_policies`, `test_dag`, `test_cron_lexer`, `test_cron_parser`, `test_cron_schedule`, `test_percentiles`, `test_backoff_demo`, `test_starvation_demo`, `test_api_docs_check`, `test_config_files`, `test_dependency_versions`, `test_logging` | A | pure logic and config |
| `tests/integration/`: `test_api_filtering`, `test_api_validation`, `test_cancel`, `test_delete`, `test_health`, `test_failure_retry`, `test_retry_delays`, `test_task_types`, `test_task_lifecycle`, `test_migrations`, `test_dispatcher`, `test_dependency_storage`, `test_dependencies_api`, `test_dependency_failures`, `test_workflows_api`, `test_cron_api`, `test_metrics_api` | A | API, database and worker behaviour |

## (b) Interview questions with model answers

**1. Your tests don't use Redis. How do you know the real system works?**

The tests run Celery in eager mode, which runs a task inside the calling
process instead of sending it through Redis. That makes 452 tests run in
seconds on any machine, but it hides anything that involves the broker: real
queuing, real retry delays, and a worker in another process. So CI has a
second job that starts PostgreSQL 16 and Redis 7, runs the migrations, starts
a real worker, the dispatcher and the API, and runs a smoke test with a
four-task workflow. That job found a bug the 450 tests at the time could not
see: an unpinned `kombu` that stopped the worker from connecting to Redis
(question 10). What is still not verified: the Docker Compose file itself,
and real retry delays with a real worker.

**2. What was the lost-update bug and how did you fix it?**

The API set a task to `processing` after sending it to Celery. In eager
mode, and sometimes with a fast real worker, the task had already finished.
The API then overwrote `completed` with `processing`. It's a classic lost
update: read, then write, with someone else writing in between. The fix is a
compare-and-set: one conditional `UPDATE tasks SET status = :new WHERE id =
:id AND status IN (:allowed)`. The database applies it atomically. If the
row count is 0, someone else changed the status first, and the caller knows
it lost. The same idea stops a user's cancel and a finishing worker from
overwriting each other.

**3. Why exponential backoff with *full jitter*?**

If a dependency goes down, every failing task retries. With plain
exponential backoff, tasks that failed together retry together at 1 s, 2 s,
4 s, and so on, hitting the service in waves ("thundering herd"). Full
jitter picks the delay uniformly from `[0, min(cap, base · multiplier^(n-1)))`.
That spreads the retries out and still grows the average delay
exponentially. The cap keeps the wait bounded, and a policy per task type
lets, say, email retry differently from report generation.
`scripts/backoff_demo.py` simulates the difference.

**4. How do you stop low-priority tasks from starving?**

With strict priority, a steady stream of high-priority tasks means a
low-priority task never runs. With aging, a task gains one priority level
for every `aging_interval` seconds it waits. Because the aging is linear,
comparing effective levels at any moment gives the same order as comparing a
fixed key, `level · aging_interval + enqueued_at`. So the key never has to
be recomputed, and an ordinary binary heap works: O(log n) push and pop. The
heap is written from scratch. `scripts/starvation_demo.py` shows a
low-priority task waiting forever without aging and a bounded time with it.

**5. How does the token bucket rate limiter work?**

Each task type has a bucket holding at most `capacity` tokens, refilled at
`rate` tokens per second. Instead of a timer, the refill is computed lazily
when you ask: `tokens = min(capacity, tokens + elapsed · rate)`. Sending a
task takes one token. If none is left, the task waits, and the dispatcher
tries the next type. `capacity` allows short bursts, and `rate` caps the
long-run throughput. Time is passed in as a parameter, so the tests are
deterministic.

**6. Why add a dispatcher instead of sending tasks straight to Celery?**

Once a message is in Redis, the order is Redis's (FIFO), and `priority` had
no effect. The dispatcher keeps tasks in PostgreSQL until a worker slot is
free (`max_in_flight` minus the tasks currently in flight). It then sends
them in priority-with-aging order, within the rate limits, and only if all
their parent tasks have completed. It claims each task with a
compare-and-set on `dispatched_at`, so two dispatchers can't send the same
task twice. The trade-off is an extra process and a short polling delay.

**7. How do task dependencies work, and how do you detect cycles?**

The dependencies form a directed graph, stored as an edge table. When a
workflow is created, Kahn's algorithm sorts the tasks: repeatedly take a
task with no remaining parents and remove its edges. If tasks remain but none is free, there is
a cycle. I walk the remaining graph to report the actual cycle (for example
`a → b → c → a`) instead of just saying "cycle". The tasks are inserted in
topological order inside one transaction, so a bad workflow creates nothing.
When a task fails or is cancelled, a breadth-first search finds everything
downstream of it and cancels it, because those tasks could never run.

**8. Walk me through your cron parser.**

It has three stages, like a small compiler.
1. A **lexer** turns `*/15 9-17 * * MON-FRI` into tokens: numbers, names,
   `*`, `/`, `-` and `,`.
2. A **recursive-descent parser** follows a small LL(1) grammar and builds a
   syntax tree, a list of ranges with steps for each field. Errors report
   the position with a caret.
3. A **scheduler** finds the next run time field by field: if the month
   doesn't match, it jumps to the next matching month and resets the smaller
   fields, instead of trying every minute.

It follows Vixie cron's rule: if both day-of-month and day-of-week are
restricted, a day matches if *either* matches. The search stops after 400
years, because the Gregorian calendar repeats every 400 years, so an
impossible expression like 30 February ends. The result is checked against
a brute-force minute-by-minute scan.

**9. How did you compute p95 latency, and why not the average?**

An average hides the slow tail: if 5 % of tasks wait 30 s, users notice, but
the mean barely moves. p95 is the value that 95 % of samples are at or
below. I sort the samples and compute the rank `p/100 · (n − 1)`. If the
rank isn't a whole number, I interpolate linearly between the two
neighbouring values. That's the same method as NumPy's default (Hyndman and
Fan type 7), and a property test checks it against Python's
`statistics.quantiles`. `/metrics` reports it for the latest 1,000
completed tasks by default, for queue wait, run time and end-to-end time.
The fresh-clone check found that SQLite stored `created_at` in whole seconds,
which made queue waits up to 1 s too long. It's now set in Python with
microseconds.

**10. Tell me about a bug that was hard to find.**

The end-to-end CI job failed five times. The four tasks stayed `pending`,
yet `/health` said Redis was connected. The logs needed a GitHub login I
didn't have in that setup, so I made the workflow print the last lines of
each log as annotations on failure. The worker log said: kombu's Redis
transport requires redis-py 6.1 or later. The project pinned `celery` and
`redis`, but not `kombu`, the messaging library Celery uses, so a fresh
install got the newest kombu, which rejects redis-py 5. `/health` uses
redis-py directly, which is why it looked fine. I wrote a test that calls
kombu's own version check, saw it fail, pinned `kombu==5.3.4`, and the next
run passed. Lessons: pin transitive dependencies (a lock file), test with
the real broker, and make failure output visible.

## (c) Resume bullet

> Extended an open-source FastAPI/Celery/PostgreSQL task queue with a
> priority dispatcher (heap with aging, token-bucket rate limits), DAG
> workflows (Kahn's algorithm), a cron parser and p50/p95 metrics, all
> written from scratch in standard-library Python. Fixed 10+ bugs, including
> a lost-update race (compare-and-set) and a broker version mismatch found
> by an end-to-end CI job, and grew the tests from 29 to 452 at 98 % branch
> coverage.

**Be ready to say** that it's a fork, and that an AI coding assistant helped
(the README says both). The interview questions above are what to be able to
explain without notes.

## Merging into your fork's main branch

Your fork has both `main` and `master`. Both point at the same original
commit (`cb54cdd`), and `master` is the default branch. Your feature branch
starts from that commit, so the merge is a fast-forward: no merge commit,
and no conflicts.

**Option 1: a pull request inside your fork (shows the CI checks).** On
GitHub, open *Pull requests → New pull request*. **Check the "base
repository" dropdown:** for a fork, GitHub often preselects the upstream
`VivekChowdry/task-queue-system`. Change it to `Shagun-2803/task-queue-system`,
then set base `master` and compare `feature/portfolio-extensions`. With the
GitHub CLI you can name the repository explicitly:

```powershell
gh pr create --repo Shagun-2803/task-queue-system --base master --head feature/portfolio-extensions --title "Portfolio extensions" --body "Tasks 0-6: see docs/deliverables.md"
```

Merge it on GitHub once CI is green.

**Option 2: locally, without a pull request.**

```powershell
git switch master
```

```powershell
git pull --ff-only origin master
```

```powershell
git merge --ff-only feature/portfolio-extensions
```

```powershell
git push origin master
```

**Then the extra `main` branch.** Either bring it up to date too:

```powershell
git push origin master:main
```

Or delete it on GitHub (*Branches → delete*) so there is only one main
branch. If you'd rather make `main` the default, change it under *Settings →
General → Default branch* after pushing it.

**After merging**, the README's CI badge still points at the feature branch.
Change `branch=feature/portfolio-extensions` to `branch=master` (or `main`) in
the first lines of `README.md`.

Never push to, or open a pull request against, `VivekChowdry/task-queue-system`.
