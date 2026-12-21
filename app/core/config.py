"""Configuration management using Pydantic Settings."""
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    # API
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    debug: bool = True

    # Database
    database_url: str = "postgresql://postgres:postgres@localhost:5432/taskqueue"
    database_echo: bool = False

    # Redis
    redis_url: str = "redis://localhost:6379/0"

    # Celery
    celery_broker_url: str = "redis://localhost:6379/0"
    celery_result_backend: str = "redis://localhost:6379/0"
    # When true, .delay() runs the task immediately in the calling process
    # instead of sending it to Redis. Used by the test suite and for local
    # demos without Redis. Retry countdowns are NOT honoured in this mode.
    celery_task_always_eager: bool = False

    # Dispatcher (app/scheduling/dispatcher.py)
    # Seconds of waiting that raise a task by one priority level; 0 = no aging.
    scheduler_aging_interval: float = 30.0
    # Tasks sent to Celery but not finished; match the workers' total concurrency.
    dispatch_max_in_flight: int = 8
    # Seconds between dispatcher ticks (run_dispatcher loop).
    dispatch_interval: float = 0.5

    # Logging
    log_level: str = "INFO"

    class Config:
        """Pydantic config."""

        env_file = ".env"
        case_sensitive = False


settings = Settings()
