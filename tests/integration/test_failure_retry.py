"""Failing tasks: how many attempts, what is recorded, and the final state.

In eager mode Celery runs each retry immediately (no countdown wait), so
these tests check *how many* attempts happen and what is stored, not timing.
"""
import pytest
from fastapi.testclient import TestClient

from app.core.database import SessionLocal
from app.models.task import Task, TaskStatus
from app.services.task_service import TaskService

TASKS = "/api/v1/tasks"


class FlakyHandler:
    """Stand-in for TaskService._run that fails the first `failures` calls."""

    def __init__(self, failures: int):
        self.failures = failures
        self.calls = 0
        self.seen = []  # (retry_count, error_message) visible at each attempt

    def __call__(self, service, task, payload):
        self.calls += 1
        self.seen.append((task.retry_count, task.error_message))
        if self.calls <= self.failures:
            raise RuntimeError(f"boom #{self.calls}")
        return {"ok": True, "attempt": self.calls}


def _run_task(client, monkeypatch, handler, max_retries):
    # Wrap in a function so it is bound like a method (a callable object is not).
    monkeypatch.setattr(TaskService, "_run", lambda self, t, p: handler(self, t, p))
    task = client.post(TASKS, json={"name": "flaky", "max_retries": max_retries}).json()
    return client.get(f"{TASKS}/{task['id']}").json()


@pytest.mark.parametrize("max_retries", [0, 1, 2, 5, 10])
def test_always_failing_task_gets_one_plus_max_retries_attempts(client, monkeypatch, max_retries):
    handler = FlakyHandler(failures=100)

    stored = _run_task(client, monkeypatch, handler, max_retries)

    assert handler.calls == 1 + max_retries
    assert stored["status"] == "failed"
    assert stored["retry_count"] == max_retries
    assert stored["error_message"] == f"Task execution failed: boom #{max_retries + 1}"
    assert stored["result"] is None
    assert stored["completed_at"] is not None


def test_task_that_recovers_ends_completed_with_error_cleared(client, monkeypatch):
    handler = FlakyHandler(failures=2)

    stored = _run_task(client, monkeypatch, handler, max_retries=3)

    assert handler.calls == 3
    assert stored["status"] == "completed"
    assert stored["retry_count"] == 2
    assert stored["result"] == {"ok": True, "attempt": 3}
    assert stored["error_message"] is None


def test_each_retry_sees_count_and_previous_error(client, monkeypatch):
    handler = FlakyHandler(failures=2)

    _run_task(client, monkeypatch, handler, max_retries=3)

    assert handler.seen == [
        (0, None),
        (1, "Task execution failed: boom #1"),
        (2, "Task execution failed: boom #2"),
    ]


def test_started_at_is_the_first_attempt(client, monkeypatch):
    handler = FlakyHandler(failures=1)

    stored = _run_task(client, monkeypatch, handler, max_retries=1)

    assert stored["started_at"] <= stored["completed_at"]


def test_cancel_during_failing_attempt_stops_retries(client, monkeypatch):
    calls = []

    def cancel_then_fail(self, task, payload):
        calls.append(task.id)
        other = SessionLocal()
        try:
            TaskService(other).cancel_task(task.id)
        finally:
            other.close()
        raise RuntimeError("failed after cancel")

    stored = _run_task(client, monkeypatch, cancel_then_fail, max_retries=5)

    assert len(calls) == 1
    assert stored["status"] == "cancelled"


def test_empty_result_is_stored_as_empty_object(client, monkeypatch):
    stored = _run_task(client, monkeypatch, lambda self, t, p: {}, max_retries=0)

    assert stored["status"] == "completed"
    assert stored["result"] == {}


# --- the decision itself, on the service ------------------------------------

def _processing_task(db_session, retry_count, max_retries) -> Task:
    task = Task(name="t", status=TaskStatus.PROCESSING,
                retry_count=retry_count, max_retries=max_retries)
    db_session.add(task)
    db_session.commit()
    return task


def test_record_failure_with_retries_left_goes_back_to_pending(db_session):
    task = _processing_task(db_session, retry_count=0, max_retries=2)

    will_retry = TaskService(db_session).record_failure(task.id, "oops")

    db_session.refresh(task)
    assert will_retry is True
    assert task.status == TaskStatus.PENDING
    assert task.retry_count == 1
    assert task.error_message == "oops"
    assert task.completed_at is None


def test_record_failure_without_retries_left_is_final(db_session):
    task = _processing_task(db_session, retry_count=2, max_retries=2)

    will_retry = TaskService(db_session).record_failure(task.id, "oops")

    db_session.refresh(task)
    assert will_retry is False
    assert task.status == TaskStatus.FAILED
    assert task.retry_count == 2
    assert task.completed_at is not None


def test_record_failure_on_cancelled_task_changes_nothing(db_session):
    task = Task(name="t", status=TaskStatus.CANCELLED, max_retries=3)
    db_session.add(task)
    db_session.commit()

    will_retry = TaskService(db_session).record_failure(task.id, "oops")

    db_session.refresh(task)
    assert will_retry is False
    assert task.status == TaskStatus.CANCELLED
    assert task.error_message is None
