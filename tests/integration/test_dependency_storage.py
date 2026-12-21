"""Storage of dependencies: the task_dependencies table and its constraints."""
import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from app.core.database import engine
from app.models.task import Task, TaskStatus, task_dependencies


def _task(db, name, **fields):
    task = Task(name=name, status=fields.pop("status", TaskStatus.COMPLETED), **fields)
    db.add(task)
    db.commit()
    return task


def test_table_has_both_columns_as_primary_key():
    columns = {c["name"] for c in inspect(engine).get_columns("task_dependencies")}
    assert columns == {"task_id", "depends_on_id"}
    pk = inspect(engine).get_pk_constraint("task_dependencies")["constrained_columns"]
    assert set(pk) == {"task_id", "depends_on_id"}


def test_model_exposes_dependencies_and_sorted_ids(db_session):
    a = _task(db_session, "a")
    b = _task(db_session, "b")
    child = Task(name="child", dependencies=[b, a])
    db_session.add(child)
    db_session.commit()

    assert child.depends_on == sorted([a.id, b.id])
    assert {t.name for t in child.dependencies} == {"a", "b"}


def test_sqlite_enforces_foreign_keys(db_session):
    """SQLite ignores FOREIGN KEY constraints unless PRAGMA foreign_keys=ON."""
    with engine.connect() as conn:
        assert conn.execute(text("PRAGMA foreign_keys")).scalar() == 1

    # session.execute() runs the INSERT immediately, so it raises right here.
    with pytest.raises(IntegrityError, match="FOREIGN KEY"):
        db_session.execute(task_dependencies.insert().values(task_id=999, depends_on_id=998))
    db_session.rollback()


@pytest.mark.parametrize("delete", ["parent", "child"])
def test_deleting_a_task_removes_its_edges(db_session, delete):
    parent = _task(db_session, "parent")
    child = Task(name="child", dependencies=[parent])
    db_session.add(child)
    db_session.commit()

    db_session.delete(parent if delete == "parent" else child)
    db_session.commit()

    count = db_session.execute(text("SELECT COUNT(*) FROM task_dependencies")).scalar()
    assert count == 0


def test_the_same_edge_cannot_be_stored_twice(db_session):
    a = _task(db_session, "a")
    b = _task(db_session, "b")
    db_session.execute(task_dependencies.insert().values(task_id=b.id, depends_on_id=a.id))
    db_session.commit()

    with pytest.raises(IntegrityError, match="UNIQUE"):
        db_session.execute(task_dependencies.insert().values(task_id=b.id, depends_on_id=a.id))
    db_session.rollback()
