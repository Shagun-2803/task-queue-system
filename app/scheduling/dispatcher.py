"""The dispatcher: decides which pending task goes to Celery next.

Why it exists: Redis (Celery's broker) serves messages first-in-first-out.
If the API sent every task straight to Celery, a new critical task would
wait behind everything already queued, and priority would mean nothing.

So the API only stores new tasks (status PENDING, dispatched_at NULL), and
on each `tick` the dispatcher:

1. counts tasks in flight (sent and not finished) and computes the free
   worker slots: max_in_flight - in_flight. Keeping the broker queue this
   short is what lets priority matter;
2. puts all undispatched PENDING tasks into the AgingPriorityQueue
   (priority level + aging by waiting time since created_at);
3. pops them in order; for each, asks the task type's token bucket for a
   token. A rate-limited task is skipped for this tick, and the next task
   (of another type) may still go: one throttled type never blocks the others;
4. claims the task with a compare-and-set
   (UPDATE ... SET dispatched_at=now WHERE dispatched_at IS NULL AND
   status='PENDING'), so two ticks can never send it twice, then sends it.

Known limitations (see docs/priority-scheduling.md):
- Claim-then-send: if the process dies between the claim and the send, the
  task stays "dispatched" but was never sent (at-most-once). A transactional
  outbox would fix this.
- Celery's own retries (with their backoff countdown) do not pass through the
  dispatcher, so they bypass priority and rate limits.
- Token buckets live in this process's memory: run ONE dispatcher process.
- Each tick loads all undispatched tasks; fine for thousands, not millions.
"""
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable, Optional

from sqlalchemy import and_, exists, func, or_
from sqlalchemy.orm import aliased

from app.core.config import settings
from app.core.database import SessionLocal
from app.models.task import Task, TaskStatus, task_dependencies
from app.services.task_service import TaskService
from app.scheduling.priority_queue import PRIORITY_LEVELS, AgingPriorityQueue
from app.scheduling.rate_limits import RateLimiter

logger = logging.getLogger(__name__)


@dataclass
class TickResult:
    free_slots: int
    dispatched: list[int] = field(default_factory=list)
    rate_limited: list[int] = field(default_factory=list)
    cancelled: list[int] = field(default_factory=list)  # by the orphan sweep


def _send_to_celery(task: Task) -> None:
    from app.workers.celery_app import process_task

    process_task.apply_async(args=(task.id, task.payload or {}), task_id=task.celery_task_id)


class Dispatcher:
    def __init__(
        self,
        session_factory=SessionLocal,
        aging_interval: Optional[float] = None,
        max_in_flight: int = 8,
        limiter: Optional[RateLimiter] = None,
        clock: Callable[[], float] = time.monotonic,
        send: Callable[[Task], None] = _send_to_celery,
    ):
        if max_in_flight < 1:
            raise ValueError(f"max_in_flight must be >= 1, got {max_in_flight}")
        self.session_factory = session_factory
        self.aging_interval = aging_interval
        self.max_in_flight = max_in_flight
        self.clock = clock
        self.limiter = limiter if limiter is not None else RateLimiter(now=clock())
        self.send = send

    def _in_flight(self, db) -> int:
        """Tasks occupying a worker slot: running, or sent and not yet started.

        A task waiting for a retry countdown (PENDING with retry_count > 0)
        sits in Celery as a delayed message, not in a worker slot, so it is
        not counted. (An approximation: once its countdown ends it does run.)
        """
        return db.query(func.count(Task.id)).filter(
            or_(
                Task.status == TaskStatus.PROCESSING,
                and_(
                    Task.status == TaskStatus.PENDING,
                    Task.dispatched_at.isnot(None),
                    Task.retry_count == 0,
                ),
            )
        ).scalar()

    def tick(self) -> TickResult:
        db = self.session_factory()
        try:
            # Repair first, even when no slot is free: tasks whose parent
            # failed or was cancelled but which missed the cascade.
            cancelled = TaskService(db).cancel_orphaned_tasks()

            free = max(0, self.max_in_flight - self._in_flight(db))
            result = TickResult(free_slots=free, cancelled=cancelled)
            if free == 0:
                return result

            # A task is runnable only if none of its parents is unfinished.
            parent = aliased(Task)
            has_unfinished_parent = exists().where(
                task_dependencies.c.task_id == Task.id,
                task_dependencies.c.depends_on_id == parent.id,
                parent.status != TaskStatus.COMPLETED,
            )
            candidates = (
                db.query(Task)
                .filter(
                    Task.status == TaskStatus.PENDING,
                    Task.dispatched_at.is_(None),
                    ~has_unfinished_parent,
                )
                .order_by(Task.id)  # equal keys then keep creation order
                .all()
            )
            queue = AgingPriorityQueue(aging_interval=self.aging_interval)
            for task in candidates:
                queue.push(
                    task,
                    level=PRIORITY_LEVELS[task.priority.value],
                    enqueued_at=task.created_at.timestamp(),
                )

            while queue and free > 0:
                task = queue.pop()
                if not self.limiter.try_acquire(task.task_type, self.clock()):
                    result.rate_limited.append(task.id)
                    continue
                claimed = (
                    db.query(Task)
                    .filter(
                        Task.id == task.id,
                        Task.status == TaskStatus.PENDING,
                        Task.dispatched_at.is_(None),
                    )
                    .update({Task.dispatched_at: datetime.utcnow()}, synchronize_session=False)
                )
                db.commit()
                if claimed != 1:
                    continue  # cancelled or claimed by someone else meanwhile
                self.send(task)
                result.dispatched.append(task.id)
                free -= 1

            if result.dispatched or result.rate_limited:
                logger.info(
                    "Dispatched %s, rate-limited %s, free slots left %s",
                    result.dispatched, result.rate_limited, free,
                )
            return result
        finally:
            db.close()


_dispatcher: Optional[Dispatcher] = None


def get_dispatcher() -> Dispatcher:
    """The process-wide dispatcher (its token buckets must persist between ticks)."""
    global _dispatcher
    if _dispatcher is None:
        interval = settings.scheduler_aging_interval
        _dispatcher = Dispatcher(
            aging_interval=interval if interval > 0 else None,
            max_in_flight=settings.dispatch_max_in_flight,
        )
    return _dispatcher


def run_dispatcher(
    dispatcher: Dispatcher,
    interval: float,
    max_ticks: Optional[int] = None,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    """Tick forever (or `max_ticks` times), sleeping `interval` s between ticks."""
    ticks = 0
    while max_ticks is None or ticks < max_ticks:
        dispatcher.tick()
        ticks += 1
        if max_ticks is None or ticks < max_ticks:
            sleep(interval)
    return ticks
