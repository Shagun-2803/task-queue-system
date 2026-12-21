"""Celery configuration and task definitions."""
import logging

from celery import Celery
from app.core.config import settings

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


@celery_app.task(bind=True, max_retries=3)
def process_task(self, task_id: int, payload: dict):
    """
    Process a task asynchronously.

    Args:
        task_id: Task ID in database
        payload: Task payload/data

    Returns:
        Task result
    """
    from app.services.task_service import TaskNotFound, TaskService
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
    except Exception as exc:
        # Retry task with exponential backoff
        raise self.retry(exc=exc, countdown=2 ** self.request.retries)
    finally:
        db.close()
