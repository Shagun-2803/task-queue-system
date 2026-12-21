"""The worker asks Celery to wait the policy's jittered delay before a retry.

Eager mode ignores the countdown (it retries at once), so instead of timing
anything we record the countdown the worker passes to Celery's retry().
With the random source fixed at 0.5, each delay is exactly ceiling / 2.
"""
import pytest
from fastapi.testclient import TestClient

from app.retry.backoff import backoff_ceiling
from app.retry.policies import get_policy
from app.services.task_service import TaskService
from app.workers import celery_app as worker_module
from app.workers.celery_app import process_task

TASKS = "/api/v1/tasks"


@pytest.fixture
def countdowns(monkeypatch):
    recorded = []
    original_retry = process_task.retry

    def recording_retry(*args, **kwargs):
        recorded.append(kwargs.get("countdown"))
        return original_retry(*args, **kwargs)

    monkeypatch.setattr(process_task, "retry", recording_retry)

    def always_fail(self, task, payload):
        raise RuntimeError("down")

    monkeypatch.setattr(TaskService, "_run", always_fail)
    return recorded


@pytest.mark.parametrize(
    "task_type, max_retries, expected",
    [
        ("default", 3, [0.5, 1.0, 2.0]),          # ceilings 1, 2, 4
        ("http_request", 4, [1.0, 2.0, 4.0, 8.0]),  # ceilings 2, 4, 8, 16
        ("report", 1, [2.5]),                       # constant 5 s ceiling
    ],
)
def test_countdown_is_half_the_ceiling_when_random_is_half(
    client: TestClient, countdowns, monkeypatch, task_type, max_retries, expected
):
    monkeypatch.setattr(worker_module, "_random", lambda: 0.5)

    client.post(TASKS, json={"name": "t", "task_type": task_type, "max_retries": max_retries})

    assert countdowns == expected


def test_countdowns_stay_within_the_policy_ceiling(client: TestClient, countdowns):
    """With the real random source: every delay lies in [0, ceiling(n))."""
    policy = get_policy("http_request")

    client.post(TASKS, json={"name": "t", "task_type": "http_request", "max_retries": 10})

    assert len(countdowns) == 10
    for n, delay in enumerate(countdowns, start=1):
        assert 0 <= delay < backoff_ceiling(n, policy)


def test_no_countdown_when_there_are_no_retries(client: TestClient, countdowns):
    client.post(TASKS, json={"name": "t", "max_retries": 0})

    assert countdowns == []


def test_task_type_without_policy_falls_back_to_default(db_session, countdowns, monkeypatch):
    """A row whose type lost its policy (e.g. removed in a later release)
    must still be retried and finish, not get stuck in 'pending'."""
    from app.models.task import Task, TaskStatus

    monkeypatch.setattr(worker_module, "_random", lambda: 0.5)
    task = Task(name="old", task_type="removed_type", status=TaskStatus.PENDING, max_retries=2)
    db_session.add(task)
    db_session.commit()

    process_task.apply(args=(task.id, {}))

    db_session.refresh(task)
    assert task.status == TaskStatus.FAILED
    assert task.retry_count == 2
    assert countdowns == [0.5, 1.0]  # the default policy's delays
