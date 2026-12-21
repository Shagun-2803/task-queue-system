"""Task lifecycle: who writes the status, and in which order.

In eager mode the "worker" runs *inside* ``.delay()``, i.e. it finishes before
the API code that enqueued it continues. That is the worst-case ordering of
the real system (a fast worker), so these tests catch lost updates where the
API overwrites what the worker wrote.
"""
from fastapi.testclient import TestClient

from app.services.task_service import TaskService


def _create(client: TestClient, **overrides) -> dict:
    body = {"name": "lifecycle", "payload": {"n": 1}, **overrides}
    response = client.post("/api/v1/tasks", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def test_worker_result_is_not_overwritten_by_api(client: TestClient):
    task = _create(client)

    stored = client.get(f"/api/v1/tasks/{task['id']}").json()
    assert stored["status"] == "completed"
    assert stored["result"]["data"] == {"n": 1}


def test_completed_task_has_start_and_end_times(client: TestClient):
    task = _create(client)

    stored = client.get(f"/api/v1/tasks/{task['id']}").json()
    assert stored["started_at"] is not None
    assert stored["completed_at"] is not None
    assert stored["started_at"] <= stored["completed_at"]


def test_create_response_reflects_worker_outcome(client: TestClient):
    task = _create(client)

    assert task["status"] == "completed"
    assert task["celery_task_id"]


def test_failing_task_ends_failed_not_processing(client: TestClient, monkeypatch):
    def boom(self, task, payload):
        raise RuntimeError("handler exploded")

    monkeypatch.setattr(TaskService, "_run", boom)

    task = _create(client, max_retries=0)

    stored = client.get(f"/api/v1/tasks/{task['id']}").json()
    assert stored["status"] == "failed"
    assert "handler exploded" in stored["error_message"]
    assert stored["result"] is None
