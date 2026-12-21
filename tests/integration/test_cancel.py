"""Cancelling tasks, including cancel racing a running worker."""
import pytest
from fastapi.testclient import TestClient

from app.core.database import SessionLocal
from app.models.task import Task, TaskStatus
from app.services.task_service import TaskService
from app.workers.celery_app import celery_app, process_task

TASKS = "/api/v1/tasks"


def _insert(db_session, status: TaskStatus, **fields) -> Task:
    task = Task(name=f"t-{status.value}", status=status, celery_task_id=f"cid-{status.value}", **fields)
    db_session.add(task)
    db_session.commit()
    return task


@pytest.mark.parametrize("status", [TaskStatus.PENDING, TaskStatus.PROCESSING])
def test_cancel_active_task(client: TestClient, db_session, status):
    task = _insert(db_session, status)

    response = client.post(f"{TASKS}/{task.id}/cancel")

    assert response.status_code == 200
    assert response.json()["status"] == "cancelled"
    assert response.json()["completed_at"] is not None


@pytest.mark.parametrize("status", [TaskStatus.COMPLETED, TaskStatus.FAILED])
def test_cancel_finished_task_is_a_conflict(client: TestClient, db_session, status):
    task = _insert(db_session, status)

    response = client.post(f"{TASKS}/{task.id}/cancel")

    assert response.status_code == 409
    assert status.value in response.json()["detail"]
    assert client.get(f"{TASKS}/{task.id}").json()["status"] == status.value


def test_cancel_is_idempotent(client: TestClient, db_session):
    task = _insert(db_session, TaskStatus.PENDING)
    first = client.post(f"{TASKS}/{task.id}/cancel").json()

    second = client.post(f"{TASKS}/{task.id}/cancel")

    assert second.status_code == 200
    assert second.json()["status"] == "cancelled"
    assert second.json()["completed_at"] == first["completed_at"]


def test_worker_skips_task_cancelled_before_it_started(db_session, monkeypatch):
    """E.g. the revoke message was missed: the worker must still not run it."""
    task = _insert(db_session, TaskStatus.CANCELLED)
    ran = []
    monkeypatch.setattr(TaskService, "_run", lambda self, t, p: ran.append(t.id) or {})

    process_task.apply(args=(task.id, {}))

    db_session.refresh(task)
    assert ran == []
    assert task.status == TaskStatus.CANCELLED
    assert task.started_at is None


def test_cancel_while_running_wins_over_worker_result(client: TestClient, monkeypatch):
    """The user cancels while the handler runs; the worker then finishes.
    The task must stay cancelled and the late result must be discarded."""

    def run_and_get_cancelled_meanwhile(self, task, payload):
        other = SessionLocal()  # the API's own session, as in a real request
        try:
            TaskService(other).cancel_task(task.id)
        finally:
            other.close()
        return {"late": True}

    monkeypatch.setattr(TaskService, "_run", run_and_get_cancelled_meanwhile)

    task = client.post(TASKS, json={"name": "slow"}).json()

    stored = client.get(f"{TASKS}/{task['id']}").json()
    assert stored["status"] == "cancelled"
    assert stored["result"] is None


def test_cancel_does_not_contact_broker_in_eager_mode(client: TestClient, db_session, monkeypatch):
    calls = []
    monkeypatch.setattr(celery_app.control, "revoke", lambda *a, **k: calls.append(a))
    task = _insert(db_session, TaskStatus.PENDING)

    client.post(f"{TASKS}/{task.id}/cancel")

    assert calls == []


def test_cancel_revokes_queued_task_when_using_a_broker(client: TestClient, db_session, monkeypatch):
    calls = []
    monkeypatch.setattr(celery_app.control, "revoke", lambda task_id, **k: calls.append(task_id))
    monkeypatch.setattr(celery_app.conf, "task_always_eager", False)
    task = _insert(db_session, TaskStatus.PENDING)

    client.post(f"{TASKS}/{task.id}/cancel")

    assert calls == ["cid-pending"]
