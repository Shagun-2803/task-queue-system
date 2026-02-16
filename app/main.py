"""Main FastAPI application."""
import logging
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import tasks, health
from app.core.config import settings
from app.core.database import Base, engine

# Configure logging
logging.basicConfig(level=settings.log_level)
logger = logging.getLogger(__name__)

# Create database tables
def create_tables():
    """Create all database tables."""
    Base.metadata.create_all(bind=engine)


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
    logger.info("Starting up Task Queue System")
    create_tables()
    logger.info(f"Database: {settings.database_url}")
    logger.info(f"Redis: {settings.redis_url}")


@app.on_event("shutdown")
async def shutdown_event():
    """Clean up on shutdown."""
    logger.info("Shutting down Task Queue System")


# Include routers
app.include_router(health.router)
app.include_router(tasks.router)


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
