"""Celery configuration and task definitions."""
import logging
import random

from celery import Celery
from app.core.config import settings
from app.retry.backoff import full_jitter_delay
from app.retry.policies import DEFAULT_TASK_TYPE, UnknownTaskType, get_policy

# Initialize Celery app
celery_app = Celery(
    "task_queue",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    task_always_eager=settings.celery_task_always_eager,
)

logger = logging.getLogger(__name__)

# Random source for retry jitter, a module attribute so tests can fix it.
_random = random.random


# max_retries=None: Celery does not limit retries itself; each task's own
# `max_retries` column decides (see TaskService.record_failure).
@celery_app.task(bind=True, max_retries=None)
def process_task(self, task_id: int, payload: dict):
    """
    Process a task asynchronously.

    Args:
        task_id: Task ID in database
        payload: Task payload/data

    Returns:
        Task result
    """
    from app.services.task_service import TaskNotFound, TaskService, TaskWillRetry
    from app.core.database import SessionLocal

    db = SessionLocal()
    try:
        service = TaskService(db)
        result = service.execute_task(task_id, payload)
        return result
    except TaskNotFound:
        # The row was deleted after the message was sent. Retrying cannot
        # bring it back, so acknowledge the message and move on.
        logger.warning("Task %s no longer exists; skipping", task_id)
        return None
    except TaskWillRetry as retry:
        # Exponential backoff with full jitter, from the task type's policy.
        try:
            policy = get_policy(retry.task_type)
        except UnknownTaskType:
            # The API validates task_type, so this only happens if a policy
            # was removed while tasks of that type still existed. Failing here
            # would leave the task stuck in PENDING; use the default instead.
            logger.warning("No retry policy for type %r; using default", retry.task_type)
            policy = get_policy(DEFAULT_TASK_TYPE)
        countdown = full_jitter_delay(retry.retry_count, policy, rand=_random)
        logger.info(
            "Task %s failed; retry %s in %.2fs (%s policy)",
            task_id, retry.retry_count, countdown, retry.task_type,
        )
        raise self.retry(exc=retry.__cause__, countdown=countdown)
    # Any other exception is a final failure (already recorded as FAILED):
    # it propagates and Celery marks the Celery task as failed.
    finally:
        db.close()
