"""Task and Job database models."""
from datetime import datetime
from enum import Enum

from sqlalchemy import (
    JSON,
    Column,
    DateTime,
    Enum as SQLEnum,
    ForeignKey,
    Integer,
    String,
    Table,
    Text,
)
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from app.core.database import Base


class TaskStatus(str, Enum):
    """Task status enumeration."""

    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class TaskPriority(str, Enum):
    """Task priority enumeration."""

    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"
    CRITICAL = "critical"


# Edge table of the dependency graph: row (task_id, depends_on_id) means
# "task_id may only run after depends_on_id has completed".
# ON DELETE CASCADE: deleting either task removes the edge.
task_dependencies = Table(
    "task_dependencies",
    Base.metadata,
    Column("task_id", Integer, ForeignKey("tasks.id", ondelete="CASCADE"), primary_key=True),
    Column(
        "depends_on_id",
        Integer,
        ForeignKey("tasks.id", ondelete="CASCADE"),
        primary_key=True,
        index=True,  # "who depends on X?" is looked up when X fails or finishes
    ),
)


class Task(Base):
    """Task model representing a job to be executed."""

    __tablename__ = "tasks"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(255), index=True, nullable=False)
    # Selects the retry policy (app/retry/policies.py); validated by the API.
    task_type = Column(
        String(50), nullable=False, default="default", server_default="default", index=True
    )
    description = Column(Text, nullable=True)
    status = Column(SQLEnum(TaskStatus), default=TaskStatus.PENDING, index=True)
    priority = Column(SQLEnum(TaskPriority), default=TaskPriority.NORMAL)
    
    # Task payload
    payload = Column(JSON, nullable=True)
    result = Column(JSON, nullable=True)
    
    # Error handling
    error_message = Column(Text, nullable=True)
    retry_count = Column(Integer, default=0)
    max_retries = Column(Integer, default=3)
    
    # Timestamps
    created_at = Column(
        DateTime(timezone=True),
        # Set in Python (UTC, with microseconds, like started_at and
        # completed_at): SQLite's CURRENT_TIMESTAMP has whole seconds only,
        # which skewed queue-wait metrics. The server default remains for
        # rows inserted outside the app.
        default=datetime.utcnow,
        server_default=func.now(),
        nullable=False,
    )
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
    started_at = Column(DateTime(timezone=True), nullable=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    
    # Set when the dispatcher hands the task to Celery (NULL = not yet sent).
    dispatched_at = Column(DateTime(timezone=True), nullable=True)

    # Task execution
    celery_task_id = Column(String(255), nullable=True, unique=True)
    
    # Tasks this task waits for, and tasks waiting for this one.
    dependencies = relationship(
        "Task",
        secondary=task_dependencies,
        primaryjoin=lambda: Task.id == task_dependencies.c.task_id,
        secondaryjoin=lambda: Task.id == task_dependencies.c.depends_on_id,
        backref="dependents",
    )

    @property
    def depends_on(self) -> list[int]:
        """Ids of the tasks this one depends on (for API responses)."""
        return sorted(t.id for t in self.dependencies)

    def __repr__(self) -> str:
        return f"<Task(id={self.id}, name={self.name}, status={self.status})>"
