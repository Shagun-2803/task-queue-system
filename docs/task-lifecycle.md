# Task lifecycle and the lost-update bug

## What a task goes through

```
          API                              worker
POST ──► INSERT status=PENDING ──► enqueue ──► PROCESSING (started_at)
                                                │
                                   ┌────────────┴────────────┐
                                   ▼                         ▼
                           COMPLETED (result,          FAILED (error_message,
                             completed_at)               completed_at)

cancel (API): PENDING/PROCESSING ──► CANCELLED
```

**Rule:** after the API's first write, only the worker changes `status`. The
one exception is the user's explicit `cancel`.

## The bug in the original code

`TaskService.create_task` did this:

1. INSERT the task (status `PENDING`) and commit.
2. `process_task.delay(...)`, which puts a message on the queue.
3. Set `status = PROCESSING` and `celery_task_id`, then commit **again**.

Between steps 2 and 3, a worker can pick the message up and finish it. It
writes `COMPLETED` (or `FAILED`) through its own database session. Step 3
then runs. The API's in-memory object still says `PENDING`, so changing it to
`PROCESSING` counts as a change, and SQLAlchemy writes `status='PROCESSING'`
over the worker's `COMPLETED`.

That is a **lost update**: two writers each read a row, change it, and write it
back, and the later write silently erases the earlier one. The result in the
database was a task with a finished `result` but status `processing` forever.
In my check, a task whose handler failed also ended up as `processing`
instead of `failed`.

A fast worker, a slow API, or a pause in the API process (for example
garbage collection or a slow database round-trip) is enough to trigger it, so
it would happen at random under load. That makes it hard to find without a
test that forces the ordering.

## How the test forces the bad ordering

In Celery's eager mode, `.delay()` runs the task immediately, *inside* the
call. So by the time step 3 runs, the worker has **always** already finished.
That is the worst case, turned from "sometimes" into "every time". The four
tests in `tests/integration/test_task_lifecycle.py` failed on the original
code for exactly this reason.

## The fix

- The API generates the Celery task id itself (`uuid4()`) and stores it,
  with status `PENDING`, in the **single** write it makes before enqueueing.
  It then calls `apply_async(..., task_id=that_id)`. There is no second write
  that could overwrite anything.
- The worker moves the task to `PROCESSING` (which now also sets
  `started_at`; before, it was always `null`), runs the work, and writes
  `COMPLETED` or `FAILED`.
- After enqueueing, the API re-reads the row (`db.refresh`), so its response
  shows whatever the worker has written so far.

### Why not a lock or a version column?

Optimistic locking (a `version` column with
`UPDATE ... WHERE version = n`) or `SELECT ... FOR UPDATE` would *detect* or
*block* the conflict. But here the second write was not needed at all.
Removing it is simpler than coordinating it, and that comes from giving each
field one clear owner. Locking becomes relevant once two parties genuinely
need to change the same field, for example `cancel` (API) racing a worker
that is finishing. That is part of the later cancel work.

## Side effects on existing tests

The original `create` tests asserted `status == "processing"`, which was the
overwritten (wrong) value. The original `cancel` tests "cancelled" a task that
had in fact already finished, and only passed because the row wrongly said
`processing`. Now the create tests expect `completed` (eager mode), and the
cancel tests cancel a task that is genuinely still queued (`PENDING`).

## Follow-up (Task 1)

The same "who may overwrite whom" question came back for cancel, where two
writers *legitimately* change the status. There, the fix is a
compare-and-set: every status change is one conditional
`UPDATE ... WHERE status IN (...)`. See [testing.md](testing.md).

Still open: `priority` is stored but not used for scheduling (Task 3), and
the retry delay is still a plain 1, 2, 4 s doubling (Task 2).
