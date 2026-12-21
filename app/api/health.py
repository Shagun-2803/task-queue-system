"""Health check and monitoring endpoints."""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from sqlalchemy import text
from redis import Redis
from datetime import datetime

from app.core.config import settings
from app.core.database import get_db
from app.schemas.task import HealthResponse
from app.workers.celery_app import celery_app

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse)
def health_check(db: Session = Depends(get_db)) -> HealthResponse:
    """Check application health status."""
    health_status = HealthResponse(timestamp=datetime.utcnow())
    
    # Check database
    try:
        db.execute(text("SELECT 1"))
        health_status.database = "connected"
    except Exception:
        health_status.database = "disconnected"
        health_status.status = "degraded"
    
    # Check Redis. In eager mode tasks run in-process and Redis is not used,
    # so its absence is not a problem.
    if celery_app.conf.task_always_eager:
        health_status.redis = "not used (eager mode)"
        return health_status

    redis_client = None
    try:
        # Short timeouts: a health check must answer quickly even when Redis
        # is down (without them, a refused connection took ~4 s on Windows).
        redis_client = Redis.from_url(
            settings.redis_url,
            decode_responses=True,
            socket_connect_timeout=1,
            socket_timeout=1,
        )
        redis_client.ping()
        health_status.redis = "connected"
    except Exception:
        health_status.redis = "disconnected"
        health_status.status = "degraded"
    finally:
        if redis_client is not None:
            redis_client.close()

    return health_status
