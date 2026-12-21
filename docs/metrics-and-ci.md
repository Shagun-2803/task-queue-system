# Metrics, CI and the docs check

## `/metrics`: what and why

`GET /metrics` answers two operational questions:

1. **Is work piling up or failing?** Task counts per status (every status
   is shown, including those at 0, so a dashboard doesn't have to guess).
2. **How fast is it?** p50 and p95 of three durations, over the most
   recently completed tasks (`window`, default 1,000):

| Measure | From → to | What it shows |
|---|---|---|
| `queue_wait` | created → first started | waiting for parents, a worker slot, a rate-limit token |
| `run_time` | first started → completed | the work itself, *plus* waits between retries |
| `end_to_end` | created → completed | what the client experiences |

**Why percentiles, not the average?** Latency is skewed: most tasks are
fast and a few are very slow. A single 60-second task among 99 one-second
tasks moves the average from 1 s to 1.6 s, which describes no actual task.
- **p50 (the median)** is the typical task.
- **p95** is the slow tail: 1 task in 20 is slower than this.

Alerts and service-level objectives are usually set on p95 or p99 for this
reason.

## Computing a percentile by hand

`app/metrics/percentiles.py` uses linear interpolation, the most common
definition. It's NumPy's default, Excel's `PERCENTILE.INC`, and Python's
`statistics.quantiles(method="inclusive")`.

```
sort the n values           v[0] <= v[1] <= ... <= v[n-1]
rank = p/100 * (n - 1)       a position between 0 and n-1
lo   = floor(rank)
frac = rank - lo
percentile = v[lo] + frac * (v[lo+1] - v[lo])
```

**Worked example:** p95 of the run times 1, 2, …, 20 s.
- rank = 0.95 × 19 = 18.05
- v[18] = 19 and v[19] = 20
- 19 + 0.05 × (20 − 19) = **19.05 s**

The API test uses exactly these numbers. p0 is the minimum, p100 the
maximum, and p50 of an even count is the mean of the two middle values.

**Other definitions exist.** For example, "nearest rank" always returns one
of the actual values. They give slightly different answers for small
samples, so the docs say which definition is used. A property test checks
it against `statistics.quantiles` over 200 random data sets. That module is
only the reference in the test; the app doesn't use it.

**Cost:** one sort, O(n log n), over at most `window` (≤ 10,000) values per
request. That's fine for this size. Systems with millions of events use
*streaming* estimators that never store all values, such as t-digest or
HDR histograms. Prometheus computes them from histogram buckets.

### A bug found by checking on a fresh clone

The first `/metrics` call on a freshly cloned copy showed `queue_wait`
0.83 s for a task that ran immediately.

- `created_at` came from the database default, SQLite's
  `CURRENT_TIMESTAMP`, which stores **whole seconds**.
- `started_at` comes from Python, with microseconds.
- So every queue wait on SQLite was 0 to 1 s too long.

Now `created_at` is set in Python too. A test checks it keeps
microseconds; it failed before the fix. Output is rounded to microseconds
anyway, because further digits are floating-point noise (one value in a
live response was `0.013817199999999983`).

### Limitations

- **The response is JSON, not Prometheus's text format.** A Prometheus
  scraper would need a different format, with histograms instead of
  precomputed percentiles. Percentiles can't be averaged across servers;
  histogram buckets can.
- **Computed on every request:** fine for a demo dashboard, but too slow
  for high-frequency scraping with a large window.
- **Retries:** `run_time` starts at the *first* start, so the wait between
  retries counts as run time.
- **Deprecated `utcnow`:** timestamps are naive UTC from
  `datetime.utcnow()`, which is deprecated in Python 3.12 (the warnings in
  the test output). Moving everything to timezone-aware UTC is a separate
  cleanup.

## The API docs check

`scripts/check_api_docs.py` compares two things, in both directions:
- **what the app serves:** the routes in FastAPI's OpenAPI schema;
- **what `API.md` documents:** its `#### METHOD /path` headings, ignoring
  headings inside code blocks.

It fails on an **undocumented** route, and on **stale** documentation for
a route that no longer exists. It runs as a test and as a CI step.

**Its first run found two real gaps:**
- `GET /`, which the original project never documented;
- my own new `GET /metrics`.

Both are documented now. This doesn't check that the *content* of each
section is right, only that every endpoint has one. The request and
response examples are kept honest by hand, and checked with `curl` while
writing.

## CI (`.github/workflows/ci.yml`)

Two jobs run on every push and pull request, with read-only permissions.

**`tests`** (SQLite, Celery in eager mode):
- the whole pytest suite with branch coverage. The job fails under 95 %;
  coverage is currently 98 %.
- the coverage table in the job summary, and `coverage.xml` as a
  downloadable artifact;
- the API docs check.

**`end-to-end`** covers what the test suite can't:
- **PostgreSQL 16 and Redis 7** as service containers;
- **migrations up, down and up again, then `alembic check`,** which fails
  if the SQLAlchemy models and the migrations disagree. On my machine the
  PostgreSQL DDL was only ever inspected offline.
- **a Celery worker, the dispatcher and the API** as three separate
  processes, as in production;
- **`scripts/smoke_test.py --expect-redis`:**
  - a diamond workflow must complete;
  - every child must start only after its parents completed;
  - every task must have gone through the dispatcher;
  - `/metrics` must count them;
  - the cron preview must answer.
- the logs of every process, printed to the job summary (visible when
  signed in) and, if the job fails, the last 25 lines of each as
  annotations, which anyone can read on the run page.

**Still not covered by CI:**
- **The Docker Compose file itself:** CI runs the same processes without
  Docker.
- **Real retries with backoff delays:** the API can't make a task fail on
  purpose, since the handler is still the original echo placeholder. Retries
  are covered by the eager-mode tests, which record the countdowns.

**What the first runs found.** The `tests` job passed from the start. The
`end-to-end` job failed on runs #1 to #5: the smoke test timed out with all
four workflow tasks still `pending`. I couldn't see why, because step logs
need a signed-in account, so I made the workflow print log tails as
annotations on failure. Run #5 then showed the cause in `worker.log` and
`dispatcher.log`:

```
kombu.exceptions.VersionMismatch: Redis transport requires redis-py
versions 6.1.0 or later. You have 5.0.1
```

`requirements.txt` pinned `celery==5.3.4` and `redis==5.0.1`, but not
`kombu`, the library Celery uses to talk to the broker. Celery 5.3.4 only
asks for `kombu>=5.3.2,<6.0`, so a fresh install got the newest kombu
(5.7.0), which rejects redis-py 5. `/health` still said Redis was
connected, because it uses redis-py directly, not kombu. And the 450 local
tests couldn't catch it, because eager mode never opens a broker
connection.

The fix pins `kombu==5.3.4`, the release that goes with Celery 5.3.4. I wrote
the test first: `tests/unit/test_dependency_versions.py` calls kombu's own
version check (`Channel._get_client`), which needs no Redis server. It
failed with the same `VersionMismatch`, and it passes after the pin.
**Run #6 passed both jobs.** This bug was in the setup inherited from the
original project. It shows why unpinned transitive dependencies are risky
(a lock file, for example from `pip-compile`, would pin all of them) and
why eager-mode tests alone aren't enough.

## Tests

| File | Tests | What |
|---|---|---|
| `unit/test_percentiles.py` | 14 | worked examples, edge cases, monotonic in p, property test against `statistics.quantiles` |
| `integration/test_metrics_api.py` | 10 | counts including zero statuses, exact p50/p95, only completed tasks, window, limits, rounding, `created_at` precision |
| `unit/test_api_docs_check.py` | 5 | heading and OpenAPI parsing, both directions, the real `API.md` against the real app |
| `unit/test_dependency_versions.py` | 2 | kombu's Redis transport accepts the pinned redis-py; kombu is pinned |
| `unit/test_config_files.py` | +3 | the CI workflow's structure (Python 3.12, coverage minimum, docs check, services, smoke test) |
