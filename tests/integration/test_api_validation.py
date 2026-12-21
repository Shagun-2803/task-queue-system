"""Invalid input is rejected with 422 and never reaches the database."""
import pytest
from fastapi.testclient import TestClient

TASKS = "/api/v1/tasks"


@pytest.mark.parametrize(
    "body, bad_field",
    [
        ({}, "name"),                                         # name is required
        ({"name": ""}, "name"),                               # min_length=1
        ({"name": "x" * 256}, "name"),                        # max_length=255
        ({"name": "t", "priority": "urgent"}, "priority"),    # not an enum value
        ({"name": "t", "max_retries": -1}, "max_retries"),    # ge=0
        ({"name": "t", "max_retries": 11}, "max_retries"),    # le=10
        ({"name": "t", "max_retries": "many"}, "max_retries"),
        ({"name": "t", "payload": [1, 2, 3]}, "payload"),     # must be a JSON object
        ({"name": "t", "payload": "text"}, "payload"),
    ],
)
def test_create_rejects_invalid_body(client: TestClient, body, bad_field):
    response = client.post(TASKS, json=body)

    assert response.status_code == 422
    assert any(bad_field in err["loc"] for err in response.json()["detail"])
    assert client.get(TASKS).json()["total"] == 0


def test_create_rejects_non_json_body(client: TestClient):
    response = client.post(
        TASKS, content="not json", headers={"Content-Type": "application/json"}
    )
    assert response.status_code == 422


def test_create_accepts_boundary_values(client: TestClient):
    response = client.post(TASKS, json={"name": "x" * 255, "max_retries": 10})
    assert response.status_code == 201
    response = client.post(TASKS, json={"name": "y", "max_retries": 0})
    assert response.status_code == 201


def test_create_applies_defaults(client: TestClient):
    task = client.post(TASKS, json={"name": "defaults"}).json()

    assert task["priority"] == "normal"
    assert task["max_retries"] == 3
    assert task["retry_count"] == 0
    assert task["payload"] is None


@pytest.mark.parametrize("method, suffix", [("get", ""), ("delete", ""), ("post", "/cancel")])
def test_non_integer_task_id_is_rejected(client: TestClient, method, suffix):
    response = getattr(client, method)(f"{TASKS}/abc{suffix}")
    assert response.status_code == 422


@pytest.mark.parametrize("method, suffix", [("get", ""), ("delete", ""), ("post", "/cancel")])
def test_unknown_task_id_returns_404(client: TestClient, method, suffix):
    response = getattr(client, method)(f"{TASKS}/999{suffix}")
    assert response.status_code == 404
    assert response.json()["detail"] == "Task 999 not found"


@pytest.mark.parametrize("query", ["skip=-1", "limit=0", "limit=1001", "limit=abc"])
def test_list_rejects_bad_pagination(client: TestClient, query):
    assert client.get(f"{TASKS}?{query}").status_code == 422
