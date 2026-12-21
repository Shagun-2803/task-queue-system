"""API endpoint for creating several dependent tasks at once."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.dag.graph import CycleError, UnknownDependency
from app.schemas.task import TaskResponse, WorkflowCreate, WorkflowResponse, WorkflowTaskResponse
from app.services.task_service import DependencyError, TaskService

router = APIRouter(prefix="/api/v1/workflows", tags=["workflows"])


@router.post("", response_model=WorkflowResponse, status_code=201)
def create_workflow(workflow: WorkflowCreate, db: Session = Depends(get_db)) -> WorkflowResponse:
    """Create several tasks; `after` lists keys (in this request) that must complete first.

    422 with `detail.cycle` (for example ["a", "b", "a"]) if the dependencies
    form a cycle. Nothing is created if anything is invalid.
    """
    try:
        created = TaskService(db).create_workflow(workflow.tasks)
    except CycleError as exc:
        raise HTTPException(status_code=422, detail={"message": str(exc), "cycle": exc.cycle})
    except (UnknownDependency, DependencyError) as exc:
        raise HTTPException(status_code=422, detail={"message": str(exc)})
    return WorkflowResponse(
        tasks=[
            WorkflowTaskResponse(key=key, **TaskResponse.model_validate(task).model_dump())
            for key, task in created
        ]
    )
