# Priority scheduling with aging, and rate limiting

## What

- **`app/scheduling/heap.py`** is a binary min-heap written from scratch.
- **`app/scheduling/priority_queue.py`** is a priority queue on that heap,
  with **aging**: a task gains priority the longer it waits, so low-priority
  work can't starve.
- **`app/scheduling/token_bucket.py` + `rate_limits.py`** form a
  **token-bucket** rate limiter, one bucket per task type.
- **`app/scheduling/dispatcher.py`** uses all three to decide which pending
  task goes to Celery next.
- **`scripts/starvation_demo.py`** is a simulation showing starvation
  without aging and none with it.

The first three are pure: no database, no Celery, and the clock is passed
in. That's why they can be tested exhaustively.

## Why a dispatcher was needed at all

In the original project `priority` was stored and did nothing. Every task
went straight to Celery, and Redis hands out messages first-in-first-out.
Even with a perfect priority queue in the API, a new critical task would
sit behind everything already in Redis.

So the API now only **stores** a new task (`pending`, `dispatched_at` NULL).
The dispatcher sends tasks to Celery only while worker slots are free
(`DISPATCH_MAX_IN_FLIGHT`). This keeps the broker's FIFO queue short, so
ordering happens in *our* queue, where priority and aging apply. This is
**backpressure**: don't push work further down the pipeline than it can
absorb.

```
POST /tasks ──► DB (pending, not dispatched)
                      │   every tick (0.5 s)
                      ▼
   dispatcher: cancel tasks whose parent failed (repair, see task-dependencies.md)
               free slots = max_in_flight − in flight
               order by aged priority (heap)
               token for this task type?  no → skip, try the next task
               claim (compare-and-set on dispatched_at) → send to Celery
                      ▼
               Redis (short FIFO) ──► worker
```

In eager mode (tests, local demo) `create_task` runs a tick inline. With a
real broker, one process runs the loop: `python -m app.scheduling.run_dispatcher`.

## The binary heap

A complete binary tree stored in a list: the children of index *i* are at
*2i+1* and *2i+2*, and its parent is at *(i−1)//2*. The invariant is
**parent ≤ children**, so the minimum is always at index 0.

| Operation | How | Cost |
|---|---|---|
| push | append at the end, *sift up* while smaller than the parent | O(log n) |
| pop | take index 0, move the last item there, *sift down* towards the smaller child | O(log n) |
| peek | index 0 | O(1) |
| build from n items | sift down every parent, last parent first | **O(n)** |

The tree has height log₂ n, and sifting moves one level per step. Building
is O(n), not O(n log n), because half the nodes are leaves (no work), a
quarter sift at most one level, and so on: n·Σ k/2^(k+1) ≤ n.

**Tests:** heapsort equals `sorted()` on 300 random lists, and 5,000 random
push/pop operations are compared against Python's `heapq` as a reference,
checking the invariant after every step.

## Aging, and why the heap never goes stale

Levels: critical 0, high 1, normal 2, low 3 (lower runs first). With aging
interval **A**, a task waiting since time *t* has, at time *now*:

```
effective_level(now) = level − (now − t) / A
```

That is one level per A seconds of waiting.

**The problem:** the effective level changes every second. Re-sorting the
heap every time you pop would cost O(n).

**The trick:** multiply by A (a positive constant, so the order is kept):

```
A · effective_level(now) = level·A + t − now
```

The `− now` term is the **same for every task**, so it can't change which
task is smallest. Comparing effective levels at *any* moment gives the same
order as comparing the fixed key

```
key = level · A + t
```

which is computed once, on push. An ordinary min-heap on that key always
yields the correctly aged order. A property test checks this: for 300
random queues, the pop order equals sorting by `effective_level` at a random
later `now`.

The trick needs aging to be **linear**. Aging that stops at "critical", or
grows faster with time, would change the relative order over time and need
re-keying.

**What A means:** a low task (3) enqueued at time *t* ties with a critical
task (0) enqueued at *t + 3A*. So no task can be overtaken by tasks that
arrive more than `level × A` seconds after it. That's why it can't starve:
only a finite window of later arrivals can go ahead of it.

### The simulation

`python scripts/starvation_demo.py`: one worker, one task per second, 600 s,
A = 10 s.

```
Scenario A: high arrivals = capacity (overload), 600 s
aging     class  served  avg wait  max wait  still waiting  oldest (s)
none      high      600       0.0       0.0              0           0
none      low         0         -         -             60         600
10 s      high      547      25.9      53.0             53          53
10 s      low        53      46.0      72.0              7          70

Scenario B: random, 95 % busy, 600 s
aging     class  served  avg wait  max wait  still waiting  oldest (s)
none      high      516       0.0       0.0              0           0
none      low        66      29.5      89.0              7          31
10 s      high      514       1.6       9.0              2           2
10 s      low        68      17.5      28.0              5          21
```

- **Starvation without aging (A):** high-priority tasks arrive exactly as
  fast as the worker finishes them. Not one low-priority task ran; the
  oldest waited the entire 600 s.
- **With aging, low tasks are served,** but aging can't create capacity.
  Demand (1.1/s) exceeds capacity (1/s), so aging *shares* the shortage:
  high-priority waits rise from 0 to an average of 26 s. Low tasks wait
  about 20 s longer than high ones (46 vs 26). That's exactly the
  2 levels × A = 20 s handicap the key formula predicts. Real overload needs
  more workers or admitting less work (for example rate limits), not a
  smarter queue.
- **Under stable but busy load (B),** aging cuts the worst low-priority
  wait from 89 s to 28 s, at the cost of high-priority waits of up to 9 s.

The default `SCHEDULER_AGING_INTERVAL` is 30 s: a low task ties with a fresh
critical one after 90 s.

## Token bucket

A bucket holds up to `capacity` tokens and refills at `rate` tokens per
second. Each dispatch takes one token, and an empty bucket means wait.

- `capacity` is the largest burst; `rate` is the long-run average.
- **The guarantee:** in any window of length T, at most
  `capacity + rate × T` requests pass. The bucket can start full and then
  refill rate × T. A property test checks this over 200 random buckets with
  50 random windows each.
- **Lazy refill:** there's no timer. On each call, the bucket adds
  `(now − last) × rate`, capped at `capacity`. That's O(1) per call.
- **Clock:** passed in, as `time.monotonic` in the dispatcher. Wall-clock
  time can jump (NTP adjustments, daylight saving). If `now` goes backwards
  anyway, the bucket simply doesn't refill.
- **Float rounding:** 0.1 s × 10/s can come out as 0.99999…, which would
  deny a token that should be there. A 1e-9 epsilon fixes this. The test for
  it fails if the epsilon is set to 0; I checked.

**Example limits:** `http_request` 5/s with bursts of 10, `email` 2/s with
bursts of 5. Other types are unlimited.

**Why a token bucket?** A fixed window ("100 per minute") allows 200
requests around a window boundary. A sliding log is exact, but stores every
timestamp. A token bucket uses O(1) memory per type, allows controlled
bursts, and is what many API gateways use.

### Rate limits inside the dispatcher

- **No head-of-line blocking:** if the most urgent task's type has no token,
  the dispatcher skips it **for this tick** and tries the next one. A
  throttled `email` backlog never blocks other types. The test
  `test_a_rate_limited_type_does_not_block_other_types` covers it.
- **Throttled tasks don't use up slots,** and they keep their place in the
  aged order for the next tick.
- **Checked with real processes:** 8 quick `email` POSTs → 6 sent at once
  (the burst of 5, plus 1 token refilled at 2/s during the requests) and 2
  left `pending`. The separate dispatcher process then sent the remaining 2
  on its first tick.

## Dispatcher design decisions and honest limitations

- **Claiming is compare-and-set:**
  `UPDATE … SET dispatched_at = now WHERE id = ? AND status = 'PENDING' AND dispatched_at IS NULL`.
  Two overlapping ticks can't both send a task, and a task cancelled
  between loading and claiming isn't sent.
- **What counts as in flight:** running tasks, plus tasks sent but not
  started. Tasks waiting out a retry countdown sit in Celery as delayed
  messages, not in a worker slot, so they aren't counted. That's an
  approximation: once the countdown ends they do run.
- **Claim, then send (at-most-once):** if the process dies between the two,
  the task is marked dispatched but never sent, and it stays `pending`. The
  standard fix is a *transactional outbox*, or a sweeper that re-sends
  tasks dispatched long ago and never started. Not built yet.
- **Retries bypass the dispatcher:** a failed task is retried by Celery
  itself, with the backoff countdown from Task 2. Retries therefore skip
  priority and rate limits. A retried `http_request` can exceed 5/s in a
  burst of failures. Routing retries through the dispatcher (with a
  `not_before` time) would fix this.
- **One dispatcher only:** the token buckets live in its memory. Two
  dispatchers would each allow the full rate, doubling it. A shared limit
  needs the bucket state in Redis (an atomic Lua script) or in the
  database. `docker-compose.yml` runs exactly one, and a test checks that.
- **Every tick loads all undispatched tasks:** fine for thousands, not for
  millions. Because the aged key is linear (`level·A + t`), the same order
  could come from SQL with an index (`ORDER BY level*A + epoch(created_at)`)
  and a `LIMIT`. Doing it in Python with the heap is the point of this
  exercise, but a production version would push it into the database.
- **Migration 0003:** existing rows get `dispatched_at = NULL`. Pending tasks
  the old code had already sent could therefore be sent once more. The
  worker's compare-and-set (`pending → processing`) lets only one copy run.

## Tests

| File | Tests | What |
|---|---|---|
| `unit/test_heap.py` | 9 | heap operations, heapsort, random operations against `heapq` |
| `unit/test_aging_queue.py` | 21 | strict priority, FIFO, exact aging crossover, key = aged order (property) |
| `unit/test_token_bucket.py` | 22 | burst, refill, float boundary, clock going backwards, window guarantee (property), per-type limiter |
| `unit/test_starvation_demo.py` | 4 | the simulation's conclusions, including the 2A handicap |
| `integration/test_dispatcher.py` | 16 | order, aging, slot cap, no double send, rate limits with a fake clock, no head-of-line blocking, eager vs broker |
| `unit/test_config_files.py` | +1 | Compose runs exactly one dispatcher |

**Not tested:** the dispatcher together with a real Redis and worker, and
Compose itself (no Docker here). The eager-mode check with real processes
above is the closest I could get.
