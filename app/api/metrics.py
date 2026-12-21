"""GET /metrics: how many tasks are in each status, and how long they take."""
from fastapi import APIRouter, Depends, Query
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.metrics.percentiles import summarize
from app.models.task import Task, TaskStatus

router = APIRouter(tags=["metrics"])


@router.get("/metrics")
def metrics(
    window: int = Query(1000, ge=1, le=10_000, description="Latest completed tasks to use"),
    db: Session = Depends(get_db),
) -> dict:
    """Task counts per status, and latency percentiles (seconds).

    Latency is over the `window` most recently completed tasks:
    - queue_wait: created -> first started (time spent waiting for a worker)
    - run_time:   first started -> completed (includes waits between retries)
    - end_to_end: created -> completed (what the client experiences)
    p50 is the typical task, p95 the slow tail: 1 in 20 tasks is slower.
    """
    counts = dict(db.query(Task.status, func.count(Task.id)).group_by(Task.status).all())
    rows = (
        db.query(Task.created_at, Task.started_at, Task.completed_at)
        .filter(
            Task.status == TaskStatus.COMPLETED,
            Task.started_at.isnot(None),
            Task.completed_at.isnot(None),
        )
        .order_by(Task.completed_at.desc(), Task.id.desc())
        .limit(window)
        .all()
    )
    def seconds(values: list) -> dict:
        # Timestamps have microsecond resolution; further digits are float noise.
        return {k: round(v, 6) if isinstance(v, float) else v for k, v in summarize(values).items()}

    queue_wait = [(started - created).total_seconds() for created, started, _ in rows]
    run_time = [(done - started).total_seconds() for _, started, done in rows]
    end_to_end = [(done - created).total_seconds() for created, _, done in rows]
    return {
        "tasks_by_status": {status.value: counts.get(status, 0) for status in TaskStatus},
        "latency_seconds": {
            "window": window,
            "sample_size": len(rows),
            "queue_wait": seconds(queue_wait),
            "run_time": seconds(run_time),
            "end_to_end": seconds(end_to_end),
        },
    }
