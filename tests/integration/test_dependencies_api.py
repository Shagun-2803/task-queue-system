"""depends_on: validation at creation, and children wait for their parents."""
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from app.core.database import SessionLocal
from app.models.task import Task, TaskStatus
from app.scheduling.dispatcher import Dispatcher, get_dispatcher
from app.scheduling.rate_limits import RateLimit, RateLimiter
from app.services.task_service import TaskService
from app.workers.celery_app import process_task

TASKS = "/api/v1/tasks"


def _row(db, name, status, **fields):
    task = Task(name=name, status=status, **fields)
    db.add(task)
    db.commit()
    return task


@pytest.fixture
def ran(monkeypatch):
    """Record the order in which tasks actually execute."""
    order = []
    original = TaskService._run

    def recording(self, task, payload):
        order.append(task.name)
        return original(self, task, payload)

    monkeypatch.setattr(TaskService, "_run", recording)
    return order


# --- validation --------------------------------------------------------------------

def test_depending_on_a_completed_task_runs_at_once(client: TestClient, db_session):
    parent = _row(db_session, "parent", TaskStatus.COMPLETED)

    child = client.post(TASKS, json={"name": "child", "depends_on": [parent.id]}).json()

    assert child["depends_on"] == [parent.id]
    assert child["status"] == "completed"


def test_unknown_dependency_is_rejected(client: TestClient):
    response = client.post(TASKS, json={"name": "child", "depends_on": [404]})

    assert response.status_code == 422
    assert "404" in response.json()["detail"]
    assert client.get(TASKS).json()["total"] == 0


@pytest.mark.parametrize("status", [TaskStatus.FAILED, TaskStatus.CANCELLED])
def test_depending_on_a_task_that_can_never_complete_is_rejected(client: TestClient, db_session, status):
    parent = _row(db_session, "parent", status)

    response = client.post(TASKS, json={"name": "child", "depends_on": [parent.id]})

    assert response.status_code == 422
    assert status.value in response.json()["detail"]


def test_duplicate_dependencies_are_stored_once(client: TestClient, db_session):
    parent = _row(db_session, "parent", TaskStatus.COMPLETED)

    child = client.post(TASKS, json={"name": "child", "depends_on": [parent.id, parent.id]}).json()

    assert child["depends_on"] == [parent.id]


def test_too_many_dependencies_is_rejected(client: TestClient):
    response = client.post(TASKS, json={"name": "child", "depends_on": list(range(1, 52))})
    assert response.status_code == 422


def test_tasks_without_dependencies_report_an_empty_list(client: TestClient):
    task = client.post(TASKS, json={"name": "t"}).json()
    assert task["depends_on"] == []
    assert client.get(TASKS).json()["items"][0]["depends_on"] == []


# --- children wait --------------------------------------------------------------------

def test_child_waits_until_its_parent_completes(client: TestClient, db_session, ran):
    # The parent was already sent to a worker but has not run yet.
    parent = _row(db_session, "parent", TaskStatus.PENDING, dispatched_at=datetime.utcnow())

    child = client.post(TASKS, json={"name": "child", "depends_on": [parent.id]}).json()
    assert child["status"] == "pending"
    assert child["dispatched_at"] is None
    assert ran == []

    process_task.apply(args=(parent.id, {}))   # the worker runs the parent
    get_dispatcher().tick()                    # the next dispatcher tick

    assert ran == ["parent", "child"]
    assert client.get(f"{TASKS}/{child['id']}").json()["status"] == "completed"


def test_child_of_two_parents_waits_for_both(db_session):
    sent = []
    a = _row(db_session, "a", TaskStatus.COMPLETED)
    b = _row(db_session, "b", TaskStatus.PROCESSING, dispatched_at=datetime.utcnow())
    _row(db_session, "child", TaskStatus.PENDING, dependencies=[a, b])
    dispatcher = Dispatcher(send=lambda t: sent.append(t.name), max_in_flight=10)

    dispatcher.tick()
    assert sent == []

    b.status = TaskStatus.COMPLETED
    db_session.commit()
    dispatcher.tick()
    assert sent == ["child"]


def test_blocked_tasks_use_no_slots_and_no_rate_limit_tokens(db_session):
    sent = []
    parent = _row(db_session, "parent", TaskStatus.PROCESSING, dispatched_at=datetime.utcnow())
    _row(db_session, "blocked-email", TaskStatus.PENDING, task_type="email",
         priority="critical", dependencies=[parent])
    _row(db_session, "free-email", TaskStatus.PENDING, task_type="email", priority="low")
    dispatcher = Dispatcher(
        send=lambda t: sent.append(t.name),
        max_in_flight=2,                     # parent uses 1, one slot left
        limiter=RateLimiter(now=0.0, limits={"email": RateLimit(rate=1, capacity=1)}),
        clock=lambda: 0.0,
    )

    result = dispatcher.tick()

    assert sent == ["free-email"]           # the single token went to a runnable task
    assert result.rate_limited == []
