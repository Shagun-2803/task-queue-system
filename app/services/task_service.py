"""Task business logic and database operations."""
import logging
import uuid
from typing import Iterable
from datetime import datetime
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, aliased, selectinload

from app.dag.graph import descendants, topological_order
from app.models.task import Task, TaskStatus, task_dependencies
from app.retry.policies import DEFAULT_TASK_TYPE, get_policy

logger = logging.getLogger(__name__)


class TaskNotFound(Exception):
    """The task's row does not exist (never did, or was deleted)."""


class DependencyError(ValueError):
    """A dependency is unknown, or can never complete."""


class TaskWillRetry(Exception):
    """The attempt failed and the task has been put back to PENDING for another try.

    `retry_count` is the number of retries recorded so far (1 after the first
    failure). The original error is available as ``__cause__``.
    """

    def __init__(self, task_id: int, retry_count: int, task_type: str):
        super().__init__(f"Task {task_id} will be retried (retry {retry_count})")
        self.retry_count = retry_count
        self.task_type = task_type


class TaskStateConflict(Exception):
    """The requested change is not allowed in the task's current status."""


class TaskService:
    """Service for managing tasks."""

    def __init__(self, db: Session):
        """Initialize service with database session."""
        self.db = db

    def create_task(
        self,
        name: str,
        description: str,
        payload: dict,
        priority: str,
        max_retries: int | None = None,
        task_type: str = DEFAULT_TASK_TYPE,
        depends_on: Iterable[int] = (),
    ) -> Task:
        """Create a task and save it as PENDING; the dispatcher sends it to Celery.

        The API writes the row exactly once. From then on only the dispatcher
        (dispatched_at) and the worker (status) change it. Writing after
        enqueueing (as the original code did) loses the worker's update
        whenever the worker finishes first.

        In eager mode there is no separate dispatcher process, so a dispatch
        tick runs right here; with a real broker the dispatcher process
        (python -m app.scheduling.run_dispatcher) picks the task up.
        """
        task = self._new_task(
            name=name,
            description=description,
            payload=payload,
            priority=priority,
            max_retries=max_retries,
            task_type=task_type,
            dependencies=self._load_dependencies(depends_on),
        )
        self.db.add(task)
        self.db.commit()
        # Keep a detached snapshot of the row as created, for the response in
        # case the task is deleted before we can re-read it.
        self.db.refresh(task)
        task.depends_on  # load the dependency ids while still attached
        self.db.expunge(task)

        self._dispatch_now_if_eager()

        # Re-read: the worker may already have changed (or someone deleted) the row.
        return self.get_task(task.id) or task

    def create_workflow(self, specs: list) -> list[tuple[str, Task]]:
        """Create several tasks with dependencies between them, all or nothing.

        `specs` are WorkflowTaskCreate objects: each has a `key`, `after`
        (keys in this workflow) and `depends_on` (existing task ids).

        1. topological_order (Kahn's algorithm) over the keys: raises
           UnknownDependency for an unknown key and CycleError for a cycle,
           before anything is written.
        2. Tasks are built and flushed (INSERTed) one by one in that order, so
           every parent exists before its children refer to it, and the ids
           follow the dependency order. (Adding them all at once lets
           SQLAlchemy choose the INSERT order; the ids then need not.)
        3. One commit. Any error rolls back, so nothing is half-created.

        Returns [(key, task)] in topological order.
        """
        order = topological_order({spec.key: spec.after for spec in specs})
        spec_by_key = {spec.key: spec for spec in specs}
        created: dict[str, Task] = {}
        try:
            for key in order:
                spec = spec_by_key[key]
                in_workflow = [created[k] for k in dict.fromkeys(spec.after)]
                created[key] = self._new_task(
                    name=spec.name,
                    description=spec.description,
                    payload=spec.payload,
                    priority=spec.priority,
                    max_retries=spec.max_retries,
                    task_type=spec.task_type,
                    dependencies=self._load_dependencies(spec.depends_on) + in_workflow,
                )
                self.db.add(created[key])
                self.db.flush()  # INSERT now: ids in topological order
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        ids = {key: task.id for key, task in created.items()}

        self._dispatch_now_if_eager()

        self.db.expire_all()
        result = []
        for key in order:
            task = self.get_task(ids[key])
            if task is not None:  # could have been deleted meanwhile
                result.append((key, task))
        return result

    def _new_task(self, *, max_retries, task_type, dependencies, **fields) -> Task:
        """A new PENDING task row (not yet added to the session)."""
        if max_retries is None:  # not "if not max_retries": 0 is a valid choice
            max_retries = get_policy(task_type).max_retries
        return Task(
            task_type=task_type,
            max_retries=max_retries,
            status=TaskStatus.PENDING,
            # Chosen up front so it is stored in the same write as the row.
            celery_task_id=str(uuid.uuid4()),
            dependencies=dependencies,
            **fields,
        )

    def _load_dependencies(self, ids: Iterable[int]) -> list[Task]:
        """The parent tasks for `ids`, checked: all exist, none can never complete.

        A new task only gets edges to tasks that already exist, and nothing
        points to the new task yet, so a single create can never close a
        cycle. Cycles are only possible when several tasks are created
        together (create_batch).
        """
        ids = list(dict.fromkeys(ids))  # drop duplicates, keep order
        if not ids:
            return []
        parents = self.db.query(Task).filter(Task.id.in_(ids)).all()
        missing = sorted(set(ids) - {p.id for p in parents})
        if missing:
            raise DependencyError(f"Unknown dependency task id(s): {missing}")
        for parent in parents:
            if parent.status in (TaskStatus.FAILED, TaskStatus.CANCELLED):
                raise DependencyError(
                    f"Dependency task {parent.id} is {parent.status.value}; "
                    "a task depending on it could never run"
                )
        return parents

    def _dispatch_now_if_eager(self) -> None:
        """In eager mode there is no dispatcher process: dispatch here.

        Each tick runs the tasks it sends (eagerly), which can make their
        children runnable, so tick until a tick sends nothing.
        """
        from app.workers.celery_app import celery_app

        if not celery_app.conf.task_always_eager:
            return
        from app.scheduling.dispatcher import get_dispatcher

        for _ in range(10_000):  # a safety bound; each round finishes >= 1 task
            if not get_dispatcher().tick().dispatched:
                break

    def get_task(self, task_id: int) -> Task:
        """Get task by ID."""
        return self.db.query(Task).filter(Task.id == task_id).first()

    def get_tasks(self, skip: int = 0, limit: int = 100, status: str = None) -> tuple[int, list[Task]]:
        """Get all tasks with optional filtering."""
        query = self.db.query(Task)
        
        if status:
            query = query.filter(Task.status == status)
        
        total = query.count()
        # Without ORDER BY, SQL does not guarantee any row order, so OFFSET/LIMIT
        # pages could overlap or skip rows. id order = creation order.
        tasks = (
            query.options(selectinload(Task.dependencies))  # one query, not one per task
            .order_by(Task.id)
            .offset(skip)
            .limit(limit)
            .all()
        )
        
        return total, tasks

    def _transition(self, task_id: int, allowed_from: tuple, to: TaskStatus, **fields) -> bool:
        """Atomically move a task to `to`, but only if its status is in `allowed_from`.

        This is a single conditional UPDATE (compare-and-set):
            UPDATE tasks SET status=:to, ... WHERE id=:id AND status IN (:allowed_from)
        The database applies it atomically, so if another process (the API
        cancelling, or another worker) changed the status first, nothing is
        written and this returns False. A read-then-write in Python could not
        guarantee that.
        """
        changed = (
            self.db.query(Task)
            .filter(Task.id == task_id, Task.status.in_(allowed_from))
            .update({Task.status: to, **fields}, synchronize_session=False)
        )
        self.db.commit()
        self.db.expire_all()  # objects loaded earlier may now be stale
        return changed == 1

    def execute_task(self, task_id: int, payload: dict):
        """Run a task in the worker. Returns the result, or None if skipped.

        The worker owns PENDING -> PROCESSING -> COMPLETED/FAILED. Every step is
        a compare-and-set, so a cancel by the user is never overwritten.
        """
        task = self.get_task(task_id)
        if not task:
            raise TaskNotFound(f"Task {task_id} not found")

        started = self._transition(
            task_id,
            (TaskStatus.PENDING,),
            TaskStatus.PROCESSING,
            # keep the first start time if this is a retry
            started_at=func.coalesce(Task.started_at, datetime.utcnow()),
        )
        if not started:
            return None  # cancelled (or otherwise no longer pending): do not run

        task = self.get_task(task_id)
        try:
            result = self._run(task, payload)
        except Exception as e:
            if self.record_failure(task_id, f"Task execution failed: {e}"):
                task = self.get_task(task_id)
                raise TaskWillRetry(task_id, task.retry_count, task.task_type) from e
            raise

        # If the user cancelled while _run was working, this matches no row
        # and the late result is discarded.
        self._transition(
            task_id,
            (TaskStatus.PROCESSING,),
            TaskStatus.COMPLETED,
            result=result,
            error_message=None,  # clear the error of an earlier failed attempt
            completed_at=datetime.utcnow(),
        )
        return result

    def record_failure(self, task_id: int, error: str) -> bool:
        """Record a failed attempt and decide whether to retry. Returns True to retry.

        The task's own `max_retries` decides: with retries left the task goes
        back to PENDING (so the next attempt may start it again) with
        retry_count + 1; otherwise it becomes FAILED. Both are compare-and-set
        from PROCESSING, so a task cancelled during the attempt stays cancelled
        and is not retried.
        """
        task = self.get_task(task_id)
        if task is None:
            return False
        if task.retry_count < task.max_retries:
            return self._transition(
                task_id,
                (TaskStatus.PROCESSING,),
                TaskStatus.PENDING,
                retry_count=Task.retry_count + 1,  # computed by the database
                error_message=error,
            )
        if self._transition(
            task_id,
            (TaskStatus.PROCESSING,),
            TaskStatus.FAILED,
            error_message=error,
            completed_at=datetime.utcnow(),
        ):
            self._cancel_descendants(task_id, "failed")
        return False

    def _run(self, task: Task, payload: dict) -> dict:
        """Do the actual work for a task and return its result.

        Still a placeholder that echoes the payload back (as in the original
        project); kept as its own method so per-task-type handlers can be added
        here and so tests can make it fail.
        """
        return {
            "status": "completed",
            "message": f"Task {task.name} completed successfully",
            "data": payload,
        }

    def cancel_task(self, task_id: int) -> Task:
        """Cancel a pending or running task.

        - already cancelled: returned unchanged (idempotent)
        - completed / failed: TaskStateConflict (the API answers 409)
        A running task's code is not interrupted, but its result will be
        discarded (see execute_task).
        """
        task = self.get_task(task_id)
        if task is None:
            return None
        if task.status == TaskStatus.CANCELLED:
            return task

        active = (TaskStatus.PENDING, TaskStatus.PROCESSING)
        if not self._transition(task_id, active, TaskStatus.CANCELLED, completed_at=datetime.utcnow()):
            # Not active any more: either it was already finished, or the
            # worker finished it between our read and our update.
            task = self.get_task(task_id)
            if task.status == TaskStatus.CANCELLED:
                return task
            raise TaskStateConflict(
                f"Task {task_id} is already {task.status.value} and cannot be cancelled"
            )

        self._cancel_descendants(task_id, "cancelled")
        task = self.get_task(task_id)
        self._revoke(task)
        return task

    def _cancel_descendants(self, task_id: int, reason: str) -> list[int]:
        """Cancel every task that (directly or transitively) waits for `task_id`.

        Called when `task_id` can never complete (failed, cancelled, deleted
        unfinished): its descendants could otherwise wait forever. They are
        cancelled, not failed, because they never ran; error_message says why.

        Only PENDING descendants change (one compare-and-set UPDATE). They
        cannot have been sent to a worker: a child is dispatched only after
        all its parents completed, and `task_id` never did. Returns the ids
        actually changed (UPDATE ... RETURNING: SQLite >= 3.35, PostgreSQL).
        """
        def children_of(ids: set) -> set:
            rows = self.db.execute(
                select(task_dependencies.c.task_id).where(
                    task_dependencies.c.depends_on_id.in_(ids)
                )
            )
            return {row[0] for row in rows}

        downstream = descendants({task_id}, children_of)
        if not downstream:
            return []
        changed = self.db.execute(
            update(Task)
            .where(Task.id.in_(downstream), Task.status == TaskStatus.PENDING)
            .values(
                status=TaskStatus.CANCELLED,
                error_message=f"Cancelled: dependency task {task_id} {reason}",
                completed_at=datetime.utcnow(),
            )
            .returning(Task.id)
            .execution_options(synchronize_session=False)
        ).scalars().all()
        self.db.commit()
        self.db.expire_all()
        if changed:
            logger.info("Task %s %s: cancelled dependent task(s) %s", task_id, reason, sorted(changed))
        return sorted(changed)

    def cancel_orphaned_tasks(self) -> list[int]:
        """Repair: cancel PENDING tasks below a failed or cancelled parent.

        Normally _cancel_descendants does this when the parent fails. Two
        things can make a child miss it:
          - a race: the API checks the parent (still pending), the parent
            fails and cascades, then the API commits the new child;
          - a crash between marking the parent failed and the cascade.
        Run regularly (the dispatcher does, every tick), this makes both
        self-healing. The query is cheap when there is nothing to repair.
        """
        child, parent = aliased(Task), aliased(Task)
        dead_parents = self.db.execute(
            select(parent.id, parent.status)
            .distinct()
            .join(task_dependencies, task_dependencies.c.depends_on_id == parent.id)
            .join(child, child.id == task_dependencies.c.task_id)
            .where(
                child.status == TaskStatus.PENDING,
                parent.status.in_((TaskStatus.FAILED, TaskStatus.CANCELLED)),
            )
            .order_by(parent.id)
        ).all()
        cancelled = []
        for parent_id, status in dead_parents:
            cancelled += self._cancel_descendants(parent_id, status.value)
        if cancelled:
            logger.warning("Repaired %d task(s) that missed a dependency cascade", len(cancelled))
        return sorted(cancelled)

    def _revoke(self, task: Task) -> None:
        """Ask workers not to start this task's queued message.

        In eager mode nothing is ever queued, and contacting the broker would
        only hang if Redis is not running, so it is skipped.
        """
        from app.workers.celery_app import celery_app

        if task.celery_task_id and not celery_app.conf.task_always_eager:
            celery_app.control.revoke(task.celery_task_id)

    def delete_task(self, task_id: int) -> bool:
        """Delete a task from database."""
        task = self.get_task(task_id)
        if task:
            if task.status in (TaskStatus.PENDING, TaskStatus.PROCESSING):
                self._revoke(task)
                # Deleting removes the edges (ON DELETE CASCADE); without this
                # the children would become runnable although this never ran.
                self._cancel_descendants(task_id, "was deleted")
                task = self.get_task(task_id)
            self.db.delete(task)
            self.db.commit()
            return True
        return False
