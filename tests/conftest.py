"""Shared test configuration.

The environment variables below are set *before* any ``app`` module is
imported, so ``app.core.config.settings`` (and therefore the SQLAlchemy engine
and the Celery app) are built for testing:

* ``DATABASE_URL`` points at a throw-away SQLite file, so no PostgreSQL is needed.
* ``CELERY_TASK_ALWAYS_EAGER`` makes ``.delay()`` run the task in-process,
  so no Redis broker or worker is needed.

The API and the "worker" (the eager Celery task) share the same engine, which
is what happens in production too: both talk to the same database.
"""
import os
import tempfile
from pathlib import Path

_TMP_DIR = Path(tempfile.mkdtemp(prefix="taskqueue-tests-"))
os.environ["DATABASE_URL"] = f"sqlite:///{(_TMP_DIR / 'test.db').as_posix()}"
os.environ["CELERY_TASK_ALWAYS_EAGER"] = "true"
# Never fall back to a real Redis by accident.
os.environ["CELERY_BROKER_URL"] = "memory://"
os.environ["CELERY_RESULT_BACKEND"] = "cache+memory://"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.core.database import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import task as _task_model  # noqa: E402,F401  (registers the table)


@pytest.fixture(autouse=True)
def _fresh_schema():
    """Give every test an empty database."""
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    yield


@pytest.fixture(autouse=True)
def _fresh_dispatcher():
    """The dispatcher keeps token buckets in memory; start each test with new ones."""
    from app.scheduling import dispatcher

    dispatcher._dispatcher = None
    yield
    dispatcher._dispatcher = None


@pytest.fixture
def db_session():
    """A session on the same engine the worker uses."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture
def client():
    """HTTP client for the FastAPI app (no server process needed)."""
    return TestClient(app)
