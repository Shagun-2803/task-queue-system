"""Unit tests for task service."""
import pytest
from datetime import datetime
from sqlalchemy.orm import Session

from app.models.task import Task, TaskStatus, TaskPriority
from app.core.database import SessionLocal
from app.services.task_service import TaskService


def test_create_task(db_session: Session):
    """Test creating a task."""
    service = TaskService(db_session)
    
    task = service.create_task(
        name="Test Task",
        description="Test Description",
        payload={"key": "value"},
        priority=TaskPriority.HIGH,
        max_retries=3,
    )
    
    assert task.id is not None
    assert task.name == "Test Task"
    # Eager mode: the worker has already run by the time create_task returns.
    assert task.status == TaskStatus.COMPLETED
    assert task.priority == TaskPriority.HIGH


def test_get_task(db_session: Session):
    """Test retrieving a task."""
    service = TaskService(db_session)
    
    task = service.create_task(
        name="Test Task",
        description="Test Description",
        payload=None,
        priority=TaskPriority.NORMAL,
        max_retries=3,
    )
    
    retrieved = service.get_task(task.id)
    
    assert retrieved is not None
    assert retrieved.id == task.id
    assert retrieved.name == "Test Task"


def test_get_tasks(db_session: Session):
    """Test retrieving all tasks."""
    service = TaskService(db_session)
    
    # Create multiple tasks
    for i in range(3):
        service.create_task(
            name=f"Task {i}",
            description=None,
            payload=None,
            priority=TaskPriority.NORMAL,
            max_retries=3,
        )
    
    total, tasks = service.get_tasks()
    
    assert total == 3
    assert len(tasks) == 3


def test_cancel_task(db_session: Session):
    """Test cancelling a task that is still waiting for a worker."""
    service = TaskService(db_session)

    # Insert a queued task directly (no worker runs), so there is something to cancel.
    task = Task(name="Queued Task", status=TaskStatus.PENDING)
    db_session.add(task)
    db_session.commit()

    cancelled = service.cancel_task(task.id)
    
    assert cancelled.status == TaskStatus.CANCELLED
    assert cancelled.completed_at is not None


def test_delete_task(db_session: Session):
    """Test deleting a task."""
    service = TaskService(db_session)
    
    task = service.create_task(
        name="Test Task",
        description=None,
        payload=None,
        priority=TaskPriority.NORMAL,
        max_retries=3,
    )
    
    task_id = task.id
    result = service.delete_task(task_id)
    
    assert result is True
    assert service.get_task(task_id) is None


# --- edge cases of the service, not reachable through the happy path --------

def test_service_operations_on_unknown_id(db_session: Session):
    service = TaskService(db_session)

    assert service.get_task(999) is None
    assert service.cancel_task(999) is None
    assert service.delete_task(999) is False
    assert service.record_failure(999, "oops") is False


def test_concurrent_cancels_both_succeed(db_session: Session, monkeypatch):
    """Two cancel requests race: the second one loses the compare-and-set,
    re-reads the row, sees CANCELLED and still answers success."""
    task = Task(name="t", status=TaskStatus.PENDING)
    db_session.add(task)
    db_session.commit()

    original = TaskService._transition

    def other_request_cancels_first(self, task_id, allowed_from, to, **fields):
        other = SessionLocal()
        try:
            original(TaskService(other), task_id, allowed_from, to, **fields)
        finally:
            other.close()
        return original(self, task_id, allowed_from, to, **fields)

    monkeypatch.setattr(TaskService, "_transition", other_request_cancels_first)

    result = TaskService(db_session).cancel_task(task.id)

    assert result.status == TaskStatus.CANCELLED


def test_task_repr():
    task = Task(id=7, name="report", status=TaskStatus.PENDING)
    assert repr(task) == "<Task(id=7, name=report, status=TaskStatus.PENDING)>"
