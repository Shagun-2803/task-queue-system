"""Task business logic and database operations."""
from datetime import datetime
from sqlalchemy.orm import Session

from app.models.task import Task, TaskStatus
from app.workers.celery_app import process_task


class TaskService:
    """Service for managing tasks."""

    def __init__(self, db: Session):
        """Initialize service with database session."""
        self.db = db

    def create_task(self, name: str, description: str, payload: dict, priority: str, max_retries: int) -> Task:
        """Create a new task."""
        task = Task(
            name=name,
            description=description,
            payload=payload,
            priority=priority,
            max_retries=max_retries,
        )
        self.db.add(task)
        self.db.commit()
        self.db.refresh(task)
        
        # Submit task to Celery
        celery_task = process_task.delay(task.id, payload or {})
        task.celery_task_id = celery_task.id
        task.status = TaskStatus.PROCESSING
        self.db.commit()
        self.db.refresh(task)
        
        return task

    def get_task(self, task_id: int) -> Task:
        """Get task by ID."""
        return self.db.query(Task).filter(Task.id == task_id).first()

    def get_tasks(self, skip: int = 0, limit: int = 100, status: str = None) -> tuple[int, list[Task]]:
        """Get all tasks with optional filtering."""
        query = self.db.query(Task)
        
        if status:
            query = query.filter(Task.status == status)
        
        total = query.count()
        tasks = query.offset(skip).limit(limit).all()
        
        return total, tasks

    def update_task_status(self, task_id: int, status: TaskStatus, result: dict = None, error: str = None) -> Task:
        """Update task status."""
        task = self.get_task(task_id)
        if task:
            task.status = status
            if result:
                task.result = result
            if error:
                task.error_message = error
            
            if status == TaskStatus.PROCESSING and not task.started_at:
                task.started_at = datetime.utcnow()
            elif status in (TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED):
                task.completed_at = datetime.utcnow()
            
            self.db.commit()
            self.db.refresh(task)
        
        return task

    def execute_task(self, task_id: int, payload: dict) -> dict:
        """Execute task logic (can be extended for different task types)."""
        task = self.get_task(task_id)
        if not task:
            raise ValueError(f"Task {task_id} not found")
        
        try:
            # Simulate task execution - in real scenario, dispatch to different handlers
            result = {
                "status": "completed",
                "message": f"Task {task.name} completed successfully",
                "data": payload,
            }
            
            self.update_task_status(task_id, TaskStatus.COMPLETED, result=result)
            return result
        except Exception as e:
            error_msg = f"Task execution failed: {str(e)}"
            self.update_task_status(task_id, TaskStatus.FAILED, error=error_msg)
            raise

    def cancel_task(self, task_id: int) -> Task:
        """Cancel a task."""
        task = self.get_task(task_id)
        if task and task.status in (TaskStatus.PENDING, TaskStatus.PROCESSING):
            if task.celery_task_id:
                from app.workers.celery_app import celery_app
                celery_app.control.revoke(task.celery_task_id)
            
            task.status = TaskStatus.CANCELLED
            task.completed_at = datetime.utcnow()
            self.db.commit()
            self.db.refresh(task)
        
        return task

    def delete_task(self, task_id: int) -> bool:
        """Delete a task from database."""
        task = self.get_task(task_id)
        if task:
            self.db.delete(task)
            self.db.commit()
            return True
        return False
