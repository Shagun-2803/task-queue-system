"""Check a cron expression and preview when it would run."""
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from app.cron.errors import CronSyntaxError
from app.cron.schedule import CronSchedule

router = APIRouter(prefix="/api/v1/cron", tags=["cron"])


class CronPreview(BaseModel):
    expression: str
    next_runs: list[str]  # ISO 8601 in UTC, e.g. "2026-12-21T09:30:00Z"


@router.get("/next", response_model=CronPreview)
def next_runs(
    expression: str = Query(..., max_length=200, description='e.g. "30 9 * * MON-FRI" or "@daily"'),
    after: Optional[datetime] = Query(
        None, description="Start time (default: now). Without an offset it is taken as UTC."
    ),
    count: int = Query(5, ge=1, le=100),
) -> CronPreview:
    """The next `count` times (UTC) the expression fires after `after`.

    An invalid expression is a 422 whose detail says what is wrong, where
    (position, length) and shows a caret under it (pointer).
    """
    try:
        schedule = CronSchedule(expression)
    except CronSyntaxError as error:
        raise HTTPException(status_code=422, detail={
            "message": error.message,
            "expression": error.expression,
            "position": error.position,
            "length": error.length,
            "pointer": error.pointer,
        })
    if after is None:
        after = datetime.now(timezone.utc)
    elif after.tzinfo is None:
        after = after.replace(tzinfo=timezone.utc)
    try:
        runs = schedule.next_runs(after, count)
    except ValueError as error:  # past year 9999
        raise HTTPException(status_code=422, detail={"message": str(error)})
    return CronPreview(
        expression=expression,
        next_runs=[run.strftime("%Y-%m-%dT%H:%M:%SZ") for run in runs],
    )
