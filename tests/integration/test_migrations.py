"""Alembic migrations own the database schema.

Each test runs the migrations against its own empty SQLite file, separate
from the database the rest of the suite uses.
"""
from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text

from app.core.database import Base, engine as app_engine
from app.main import app

ROOT = Path(__file__).resolve().parents[2]
INITIAL_REVISION = "41c14d9e4b19"  # alembic/versions/0001_create_tasks_table.py


@pytest.fixture
def migration_db(tmp_path):
    url = f"sqlite:///{(tmp_path / 'migrations.db').as_posix()}"
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", url)
    engine = create_engine(url)
    yield cfg, engine
    engine.dispose()


def test_upgrade_head_creates_tasks_table(migration_db):
    cfg, engine = migration_db

    command.upgrade(cfg, "head")

    tables = inspect(engine).get_table_names()
    assert "tasks" in tables
    columns = {c["name"] for c in inspect(engine).get_columns("tasks")}
    assert {"id", "name", "status", "priority", "payload", "result",
            "retry_count", "max_retries", "celery_task_id",
            "created_at", "started_at", "completed_at"} <= columns


def test_migrations_match_models(migration_db):
    """If a model changes without a new migration, this test fails."""
    cfg, engine = migration_db
    command.upgrade(cfg, "head")

    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)

    assert diff == []


def test_downgrade_to_base_removes_tables(migration_db):
    cfg, engine = migration_db
    command.upgrade(cfg, "head")

    command.downgrade(cfg, "base")

    assert "tasks" not in inspect(engine).get_table_names()


def test_app_startup_does_not_create_tables():
    """The schema comes from `alembic upgrade head`, not from app startup."""
    Base.metadata.drop_all(bind=app_engine)

    with TestClient(app):  # the context manager runs startup/shutdown events
        pass

    assert "tasks" not in inspect(app_engine).get_table_names()


def test_task_type_migration_fills_existing_rows(migration_db):
    """Rows created before task_type existed get the 'default' type."""
    cfg, engine = migration_db
    command.upgrade(cfg, INITIAL_REVISION)
    with engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO tasks (name, status, priority, retry_count, max_retries) "
            "VALUES ('old', 'COMPLETED', 'NORMAL', 0, 3)"
        ))

    command.upgrade(cfg, "head")

    with engine.connect() as conn:
        assert conn.execute(text("SELECT task_type FROM tasks")).scalar_one() == "default"


def test_task_type_migration_downgrades(migration_db):
    cfg, engine = migration_db
    command.upgrade(cfg, "head")

    command.downgrade(cfg, INITIAL_REVISION)

    columns = {c["name"] for c in inspect(engine).get_columns("tasks")}
    assert "task_type" not in columns
