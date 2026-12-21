"""Deleting tasks, and what the worker does when its task was deleted."""
import pytest
from fastapi.testclient import TestClient

from app.core.database import SessionLocal
from app.models.task import Task, TaskStatus
from app.services.task_service import TaskService
from app.workers.celery_app import celery_app, process_task

TASKS = "/api/v1/tasks"


@pytest.mark.parametrize("status", list(TaskStatus))
def test_delete_in_any_status(client: TestClient, db_session, status):
    task = Task(name="t", status=status)
    db_session.add(task)
    db_session.commit()

    assert client.delete(f"{TASKS}/{task.id}").status_code == 204
    assert client.get(f"{TASKS}/{task.id}").status_code == 404


def test_delete_twice_returns_404(client: TestClient):
    task_id = client.post(TASKS, json={"name": "t"}).json()["id"]

    assert client.delete(f"{TASKS}/{task_id}").status_code == 204
    assert client.delete(f"{TASKS}/{task_id}").status_code == 404


def test_delete_only_removes_that_task(client: TestClient):
    keep = client.post(TASKS, json={"name": "keep"}).json()["id"]
    drop = client.post(TASKS, json={"name": "drop"}).json()["id"]

    client.delete(f"{TASKS}/{drop}")

    assert client.get(TASKS).json()["total"] == 1
    assert client.get(f"{TASKS}/{keep}").status_code == 200


def test_delete_revokes_queued_message_when_using_a_broker(client: TestClient, db_session, monkeypatch):
    calls = []
    monkeypatch.setattr(celery_app.control, "revoke", lambda task_id, **k: calls.append(task_id))
    monkeypatch.setattr(celery_app.conf, "task_always_eager", False)
    task = Task(name="queued", status=TaskStatus.PENDING, celery_task_id="cid-queued")
    db_session.add(task)
    db_session.commit()

    client.delete(f"{TASKS}/{task.id}")

    assert calls == ["cid-queued"]


def test_worker_ignores_a_deleted_task_without_retrying(monkeypatch):
    """The message outlived its row: nothing to do, and retrying cannot help."""
    attempts = []
    original = TaskService.execute_task
    monkeypatch.setattr(
        TaskService, "execute_task",
        lambda self, tid, p: attempts.append(tid) or original(self, tid, p),
    )

    outcome = process_task.apply(args=(12345, {}))

    assert outcome.successful()
    assert outcome.result is None
    assert attempts == [12345]  # exactly one attempt, no retries


def test_task_deleted_while_running_is_not_recreated(client: TestClient, monkeypatch):
    def run_and_get_deleted_meanwhile(self, task, payload):
        other = SessionLocal()
        try:
            TaskService(other).delete_task(task.id)
        finally:
            other.close()
        return {"late": True}

    monkeypatch.setattr(TaskService, "_run", run_and_get_deleted_meanwhile)

    response = client.post(TASKS, json={"name": "doomed"})

    assert response.status_code == 201
    assert client.get(TASKS).json()["total"] == 0
