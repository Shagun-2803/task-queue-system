"""Main FastAPI application."""
import logging
from urllib.parse import urlsplit, urlunsplit

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import cron, health, metrics, tasks, workflows
from app.core.config import settings

# Configure logging
logging.basicConfig(level=settings.log_level)
logger = logging.getLogger(__name__)


def redact_url(url: str) -> str:
    """Hide the password in a connection URL before it goes into a log."""
    parts = urlsplit(url)
    if parts.password is None:
        return url
    netloc = parts.netloc.replace(f":{parts.password}@", ":***@", 1)
    return urlunsplit(parts._replace(netloc=netloc))

# Initialize FastAPI app
app = FastAPI(
    title="Task Queue System",
    description="Distributed task queue and job scheduler microservice",
    version="1.0.0",
)

# Add CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
async def startup_event():
    """Initialize application on startup."""
    # The schema is managed by Alembic: run `alembic upgrade head` before starting.
    logger.info("Starting up Task Queue System")
    logger.info("Database: %s", redact_url(settings.database_url))
    logger.info("Redis: %s", redact_url(settings.redis_url))


@app.on_event("shutdown")
async def shutdown_event():
    """Clean up on shutdown."""
    logger.info("Shutting down Task Queue System")


# Include routers
app.include_router(health.router)
app.include_router(tasks.router)
app.include_router(workflows.router)
app.include_router(cron.router)
app.include_router(metrics.router)


@app.get("/")
async def root():
    """Root endpoint."""
    return {
        "message": "Task Queue System API",
        "version": "1.0.0",
        "docs": "/docs",
    }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "app.main:app",
        host=settings.api_host,
        port=settings.api_port,
        reload=settings.debug,
    )
