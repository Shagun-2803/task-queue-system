"""Health check and monitoring endpoints."""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from sqlalchemy import text
from redis import Redis
from datetime import datetime

from app.core.config import settings
from app.core.database import get_db
from app.schemas.task import HealthResponse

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
    
    # Check Redis
    try:
        redis_client = Redis.from_url(settings.redis_url, decode_responses=True)
        redis_client.ping()
        health_status.redis = "connected"
    except Exception:
        health_status.redis = "disconnected"
        health_status.status = "degraded"
    
    return health_status
