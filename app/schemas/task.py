"""Pydantic schemas for request/response validation."""
from datetime import datetime
from typing import Optional, Any

from pydantic import BaseModel, Field

from app.models.task import TaskStatus, TaskPriority


class TaskCreate(BaseModel):
    """Schema for creating a new task."""

    name: str = Field(..., min_length=1, max_length=255)
    description: Optional[str] = None
    payload: Optional[dict] = None
    priority: TaskPriority = TaskPriority.NORMAL
    max_retries: int = Field(default=3, ge=0, le=10)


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
    started_at: Optional[datetime]
    completed_at: Optional[datetime]
    celery_task_id: Optional[str]

    class Config:
        from_attributes = True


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
