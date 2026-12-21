"""Task types: chosen at creation, validated, and supplying default retries."""
import pytest
from fastapi.testclient import TestClient

from app.retry.policies import RETRY_POLICIES

TASKS = "/api/v1/tasks"


def test_task_type_defaults_to_default(client: TestClient):
    task = client.post(TASKS, json={"name": "t"}).json()

    assert task["task_type"] == "default"
    assert task["max_retries"] == RETRY_POLICIES["default"].max_retries


@pytest.mark.parametrize("task_type", sorted(RETRY_POLICIES))
def test_max_retries_defaults_to_the_type_policy(client: TestClient, task_type):
    task = client.post(TASKS, json={"name": "t", "task_type": task_type}).json()

    assert task["task_type"] == task_type
    assert task["max_retries"] == RETRY_POLICIES[task_type].max_retries


def test_explicit_max_retries_overrides_the_policy(client: TestClient):
    task = client.post(TASKS, json={"name": "t", "task_type": "http_request", "max_retries": 1}).json()

    assert task["max_retries"] == 1


def test_explicit_zero_retries_is_kept(client: TestClient):
    """0 is a real choice, not 'missing' (a classic falsy-value bug)."""
    task = client.post(TASKS, json={"name": "t", "task_type": "email", "max_retries": 0}).json()

    assert task["max_retries"] == 0


def test_unknown_task_type_is_rejected_with_the_choices(client: TestClient):
    response = client.post(TASKS, json={"name": "t", "task_type": "emial"})

    assert response.status_code == 422
    message = str(response.json()["detail"])
    assert "emial" in message
    assert "http_request" in message
    assert client.get(TASKS).json()["total"] == 0
