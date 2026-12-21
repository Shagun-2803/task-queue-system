"""Pydantic schemas for request/response validation."""
from datetime import datetime
from typing import Optional, Any

from pydantic import BaseModel, Field, field_validator

from app.models.task import TaskStatus, TaskPriority
from app.retry.policies import DEFAULT_TASK_TYPE, get_policy


class TaskCreate(BaseModel):
    """Schema for creating a new task."""

    name: str = Field(..., min_length=1, max_length=255)
    description: Optional[str] = None
    payload: Optional[dict] = None
    priority: TaskPriority = TaskPriority.NORMAL
    task_type: str = DEFAULT_TASK_TYPE
    # None = use the task type's policy default.
    max_retries: Optional[int] = Field(default=None, ge=0, le=10)
    # Ids of existing tasks that must complete before this one may run.
    depends_on: list[int] = Field(default_factory=list, max_length=50)

    @field_validator("task_type")
    @classmethod
    def task_type_must_have_a_policy(cls, value: str) -> str:
        get_policy(value)  # raises UnknownTaskType (a ValueError) -> 422
        return value


class WorkflowTaskCreate(TaskCreate):
    """One task of a workflow. `key` names it inside the request only."""

    key: str = Field(..., min_length=1, max_length=50, pattern=r"^[A-Za-z0-9_.-]+$")
    # Keys of other tasks in the same workflow that must complete first.
    after: list[str] = Field(default_factory=list, max_length=50)


class WorkflowCreate(BaseModel):
    """Several tasks, created together (all or nothing)."""

    tasks: list[WorkflowTaskCreate] = Field(..., min_length=1, max_length=100)

    @field_validator("tasks")
    @classmethod
    def keys_must_be_unique(cls, tasks):
        seen = set()
        for task in tasks:
            if task.key in seen:
                raise ValueError(f"duplicate key {task.key!r}")
            seen.add(task.key)
        return tasks


class TaskUpdate(BaseModel):
    """Schema for updating a task."""

    status: Optional[TaskStatus] = None
    result: Optional[dict] = None
    error_message: Optional[str] = None
    retry_count: Optional[int] = None


class TaskResponse(BaseModel):
    """Schema for task response."""

    id: int
    name: str
    task_type: str
    description: Optional[str]
    status: TaskStatus
    priority: TaskPriority
    payload: Optional[dict]
    result: Optional[dict]
    error_message: Optional[str]
    retry_count: int
    max_retries: int
    created_at: datetime
    updated_at: datetime
    depends_on: list[int] = []
    dispatched_at: Optional[datetime]
    started_at: Optional[datetime]
    completed_at: Optional[datetime]
    celery_task_id: Optional[str]

    class Config:
        from_attributes = True


class WorkflowTaskResponse(TaskResponse):
    key: str


class WorkflowResponse(BaseModel):
    """The created tasks, parents before children (a topological order)."""

    tasks: list[WorkflowTaskResponse]


class TaskListResponse(BaseModel):
    """Schema for task list response."""

    total: int
    skip: int
    limit: int
    items: list[TaskResponse]


class HealthResponse(BaseModel):
    """Schema for health check response."""

    status: str = "healthy"
    database: str = "connected"
    redis: str = "connected"
    timestamp: datetime = Field(default_factory=datetime.utcnow)
