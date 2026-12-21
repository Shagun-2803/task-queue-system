# Retry backoff: exponential, capped, with full jitter

## What

When a task fails and has retries left, the worker waits before trying
again. The wait for retry number *n* (n = 1, 2, 3, ...) is:

```
ceiling(n) = min(max_delay, base_delay × multiplier^(n−1))
delay(n)   = a uniformly random number in [0, ceiling(n))
```

Each task's **type** (`task_type`) chooses the numbers (a *policy*), and the
task's `max_retries` says how many retries it gets.

| File | Role |
|---|---|
| `app/retry/backoff.py` | the math: `RetryPolicy`, `backoff_ceiling`, `full_jitter_delay`, `worst_case_total_delay`. Pure, stdlib only. |
| `app/retry/policies.py` | the policy for each task type |
| `app/workers/celery_app.py` | on a retry, computes the delay and passes it to Celery as `countdown` |
| `scripts/backoff_demo.py` | the simulation below |

## Why each part exists

### Why wait at all, and why exponentially?

Most failures worth retrying are temporary: a timeout, a restarting database,
a rate limit. Retrying immediately mostly hits the same problem again and
adds load to a system that is already struggling. Doubling the wait each
time means a short glitch is retried quickly, while a long outage is retried
less and less often.

### Why a cap (`max_delay`)?

Without a cap the delay explodes: with base 1 s and multiplier 2, retry 20
would wait 2^19 s, about six days. The cap bounds the wait. In the code it
also prevents a crash: for a large *n*, `multiplier ** (n − 1)` does not fit in
a float and Python raises `OverflowError`. `backoff_ceiling` catches that and
returns the cap, because a number too big for a float is certainly above it.

### Why jitter?

Picture 1,000 tasks that all fail at the same moment because the database
restarted. With plain exponential backoff they all wait exactly 1 s, then all
retry at exactly the same moment, then all wait 2 s, and so on. Each retry
wave hits the recovering database as one spike. This is the *thundering herd*
problem. Randomising the delay spreads the wave out.

`python scripts/backoff_demo.py` (1,000 clients, 5 retries each, seed 0):

```
strategy      requests  peak per 1 s  peak per 100 ms  last retry at
fixed             5000          1000             1000          5.0 s
exponential       5000          1000             1000         31.0 s
full jitter       5000          1241              173         29.6 s
```

- Without jitter, all 1,000 clients arrive in the same 100 ms window on every
  retry. With full jitter, the busiest 100 ms window has 173.
- **Per second, jitter doesn't help here: 1,241 against 1,000.** I didn't
  expect that until I ran it. With a 1 s base delay, every client's *first*
  retry is uniform in [0, 1 s), so all of them still fall into the first
  second, together with some second retries. The spreading is real, but
  only visible on a time scale shorter than the base delay. A server feels
  load per request (milliseconds), so the 100 ms column is the relevant one.
  To spread the first wave over seconds you would need a larger
  `base_delay`.
- The simulation shows only *when* retries arrive. It does not model the
  server recovering or requests succeeding.

## The math

### Full jitter

`delay = r × ceiling`, where `r` comes from `random.random()` and is uniform on
[0, 1). So `delay` is uniform on [0, ceiling):

- **Never negative and never above the cap:** `0 ≤ r < 1` and
  `ceiling ≤ max_delay`.
- **Mean** = ceiling / 2. On average you wait half of plain exponential
  backoff.
- **Variance** = ceiling² / 12, so the standard deviation is
  ceiling / √12 ≈ 0.29 × ceiling.

The variance is also how the "grows on average" test sets its tolerance.
The mean of N samples has a standard error of ceiling / √(12N). For
N = 20,000 that is about 0.002 × ceiling. The test allows 0.01 × ceiling,
about 5 standard errors, so it doesn't flake. The random generator is also
seeded, so the test is deterministic.

### Expected and worst-case total wait

Over all retries, the worst case is the sum of the ceilings
(`worst_case_total_delay`), and the expected total is half of that.

| Type | max_retries (default) | Ceilings (s) | Worst-case total | Expected total |
|---|---|---|---|---|
| `default` | 3 | 1, 2, 4 | 7 s | 3.5 s |
| `http_request` | 6 | 2, 4, 8, 16, 32, 64 | 126 s | 63 s |
| `email` | 5 | 30, 60, 120, 240, 480 | 930 s | 465 s |
| `report` | 1 | 5 | 5 s | 2.5 s |

`http_request` has a 300 s cap that its default 6 retries never reach. The
cap matters only when a task asks for more retries (up to 10: …, 128, 256,
300, 300 s).

### The alternatives I considered

These come from Marc Brooker's AWS Architecture Blog post *Exponential
Backoff And Jitter* (2015), which compares them by simulation:

- **Equal jitter:** `ceiling/2 + uniform(0, ceiling/2)`. This always waits
  at least half the ceiling, so it never retries almost immediately, but it
  spreads the load only half as widely.
- **Decorrelated jitter:** `min(cap, uniform(base, previous_delay × 3))`.
  Each delay depends on the previous one, so you would have to store the
  previous delay per task.
- **Full jitter (chosen):** the post found it does about the least total
  work. It is also the simplest to state, test and explain. Its one
  weakness is that a delay can be close to 0. That's acceptable here,
  because the next retry's ceiling is larger again.

## Per-task-type policies

Different work fails differently. The example policies, with their reasoning,
are in `app/retry/policies.py`:

- **`default`:** the original project's numbers (3 retries, 1/2/4 s), now
  as ceilings with jitter.
- **`http_request`:** external APIs (timeouts, 429/503 rate limits). These
  failures last longer, so it waits longer and retries more often.
- **`email`:** mail servers are briefly unavailable or *greylist* new
  senders (a temporary rejection that clears after minutes), so it starts
  slowly.
- **`report`:** CPU-heavy. A failure is more likely a bug or bad input than
  a glitch, so it retries once, then gives up.

### Design decisions

- **The type is validated at the API:** an unknown `task_type` gets a 422
  listing the valid types, the same strictness as the status filter. A typo
  shouldn't silently get the default policy.
- **`max_retries` is optional:** if omitted it comes from the policy. An
  explicit value wins, including `0` (the code checks `is None`, not
  falsiness, and a test covers it).
- **The worker is defensive anyway:** if a stored task's type no longer has
  a policy (a type removed in a later release), the worker logs a warning and
  uses `default`. Raising there would leave the task stuck in `pending`
  forever.
- **The registry is read-only** (`MappingProxyType`), so no code can change
  policies at runtime by accident.
- **`RetryPolicy` is frozen and validated:** a policy with `base_delay ≤ 0`,
  a cap below the base, a multiplier below 1, `max_retries` outside 0..10,
  or a NaN or infinite value can't be constructed.
- **The random source is a parameter** (`rand=random.random`). Tests pass
  `lambda: 0.5` to get exact delays, or a seeded `random.Random` to get
  repeatable sequences. The worker reads it from a module attribute
  (`_random`) that tests replace.
- **New column, new migration:** `task_type` was added by migration 0002,
  which fills existing rows with `'default'` (tested).

## Why not use Celery's built-in backoff?

Celery already supports this: `autoretry_for=..., retry_backoff=True,
retry_jitter=True`. Its implementation (`celery.utils.time.
get_exponential_backoff_interval`, version 5.3.4) is full jitter too, citing
the same AWS post. I wrote my own because:

1. **The point of this fork is to understand and explain it.** Twenty lines
   I can test exhaustively beat a flag I can't explain.
2. **The policy depends on data in the row** (`task_type`, `max_retries`).
   Celery configures backoff per task *function*, and all tasks here run
   through one function, `process_task`.
3. **Precision:** Celery's version uses whole seconds (`random.randrange`)
   and a fixed base of 2. Mine uses float seconds and a configurable
   multiplier.

## How it is tested

| Test file | What |
|---|---|
| `tests/unit/test_backoff.py` (29) | exact ceilings, overflow, deterministic jitter, validation; property checks over 20,000 random policies (never negative, never above cap, ceilings non-decreasing, means ≈ ceiling/2 and growing, uniform spread) |
| `tests/unit/test_retry_policies.py` (8) | registry rules, unknown types, worst-case totals within an hour |
| `tests/integration/test_task_types.py` (8) | API: default type, defaults from the policy, explicit 0 kept, unknown type → 422 |
| `tests/integration/test_retry_delays.py` (6) | the countdown the worker passes to Celery for each type; fallback to the default policy |
| `tests/unit/test_backoff_demo.py` (2) | the simulation's conclusions hold |

**Not tested:** that Celery actually *waits* the countdown. Eager mode retries
immediately, so the tests record the countdown handed to `retry()` instead.
Seeing real delays needs Redis and a worker (see
[running-locally.md](running-locally.md)). The worker logs
`retry N in X.XXs` for each retry.
