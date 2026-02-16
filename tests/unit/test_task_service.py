"""Unit tests for task service."""
import pytest
from datetime import datetime
from sqlalchemy.orm import Session

from app.models.task import Task, TaskStatus, TaskPriority
from app.services.task_service import TaskService


@pytest.fixture
def db_session(tmp_path):
    """Create a test database session."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.core.database import Base

    database_url = f"sqlite:///{tmp_path}/test.db"
    engine = create_engine(database_url, connect_args={"check_same_thread": False})
    
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(bind=engine)
    
    db = SessionLocal()
    yield db
    db.close()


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
    assert task.status == TaskStatus.PROCESSING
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


def test_update_task_status(db_session: Session):
    """Test updating task status."""
    service = TaskService(db_session)
    
    task = service.create_task(
        name="Test Task",
        description=None,
        payload=None,
        priority=TaskPriority.NORMAL,
        max_retries=3,
    )
    
    updated = service.update_task_status(
        task.id,
        TaskStatus.COMPLETED,
        result={"status": "success"},
    )
    
    assert updated.status == TaskStatus.COMPLETED
    assert updated.result == {"status": "success"}
    assert updated.completed_at is not None


def test_cancel_task(db_session: Session):
    """Test cancelling a task."""
    service = TaskService(db_session)
    
    task = service.create_task(
        name="Test Task",
        description=None,
        payload=None,
        priority=TaskPriority.NORMAL,
        max_retries=3,
    )
    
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
