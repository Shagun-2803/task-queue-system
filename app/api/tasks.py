"""API endpoints for task management."""
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models.task import TaskStatus
from app.schemas.task import TaskCreate, TaskResponse, TaskListResponse
from app.services.task_service import DependencyError, TaskService, TaskStateConflict

router = APIRouter(prefix="/api/v1/tasks", tags=["tasks"])


@router.post("", response_model=TaskResponse, status_code=201)
def create_task(
    task_data: TaskCreate,
    db: Session = Depends(get_db),
) -> TaskResponse:
    """Create a new task."""
    service = TaskService(db)
    try:
        return service.create_task(
            name=task_data.name,
            description=task_data.description,
            payload=task_data.payload,
            priority=task_data.priority,
            max_retries=task_data.max_retries,
            task_type=task_data.task_type,
            depends_on=task_data.depends_on,
        )
    except DependencyError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.get("/{task_id}", response_model=TaskResponse)
def get_task(task_id: int, db: Session = Depends(get_db)) -> TaskResponse:
    """Get a specific task by ID."""
    service = TaskService(db)
    task = service.get_task(task_id)
    
    if not task:
        raise HTTPException(status_code=404, detail=f"Task {task_id} not found")
    
    return task


@router.get("", response_model=TaskListResponse)
def list_tasks(
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000),
    # Typed as the enum so FastAPI rejects unknown values with 422 instead of
    # silently returning an empty list.
    status: Optional[TaskStatus] = None,
    db: Session = Depends(get_db),
) -> TaskListResponse:
    """List all tasks with optional filtering."""
    service = TaskService(db)
    total, tasks = service.get_tasks(skip=skip, limit=limit, status=status)
    
    return TaskListResponse(
        total=total,
        skip=skip,
        limit=limit,
        items=tasks,
    )


@router.post("/{task_id}/cancel", response_model=TaskResponse)
def cancel_task(task_id: int, db: Session = Depends(get_db)) -> TaskResponse:
    """Cancel a task."""
    service = TaskService(db)
    task = service.get_task(task_id)
    
    if not task:
        raise HTTPException(status_code=404, detail=f"Task {task_id} not found")
    
    try:
        return service.cancel_task(task_id)
    except TaskStateConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@router.delete("/{task_id}", status_code=204)
def delete_task(task_id: int, db: Session = Depends(get_db)) -> None:
    """Delete a task."""
    service = TaskService(db)
    task = service.get_task(task_id)
    
    if not task:
        raise HTTPException(status_code=404, detail=f"Task {task_id} not found")
    
    service.delete_task(task_id)
