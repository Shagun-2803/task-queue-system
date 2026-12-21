"""Listing tasks: status filter and pagination."""
import pytest
from fastapi.testclient import TestClient

from app.models.task import Task, TaskStatus

TASKS = "/api/v1/tasks"


@pytest.fixture
def mixed_tasks(db_session):
    """Two tasks in each status, inserted directly (no worker runs)."""
    for status in TaskStatus:
        for i in range(2):
            db_session.add(Task(name=f"{status.value}-{i}", status=status))
    db_session.commit()


@pytest.mark.parametrize("status", [s.value for s in TaskStatus])
def test_filter_by_each_status(client: TestClient, mixed_tasks, status):
    body = client.get(f"{TASKS}?status={status}").json()

    assert body["total"] == 2
    assert {item["status"] for item in body["items"]} == {status}


def test_no_filter_returns_everything(client: TestClient, mixed_tasks):
    assert client.get(TASKS).json()["total"] == 2 * len(TaskStatus)


def test_unknown_status_is_rejected(client: TestClient, mixed_tasks):
    """A typo must not look like 'no tasks with that status'."""
    response = client.get(f"{TASKS}?status=complete")

    assert response.status_code == 422


def test_status_filter_is_case_sensitive_lowercase(client: TestClient, mixed_tasks):
    # The API speaks the lowercase values it returns; the DB stores NAMES.
    assert client.get(f"{TASKS}?status=COMPLETED").status_code == 422


def test_pages_are_disjoint_and_cover_everything(client: TestClient, mixed_tasks):
    seen = []
    for skip in range(0, 10, 3):
        page = client.get(f"{TASKS}?skip={skip}&limit=3").json()
        assert page["total"] == 10
        seen.extend(item["id"] for item in page["items"])

    assert len(seen) == 10
    assert len(set(seen)) == 10


def test_list_is_ordered_oldest_first(client: TestClient, mixed_tasks):
    ids = [item["id"] for item in client.get(TASKS).json()["items"]]
    assert ids == sorted(ids)


def test_skip_beyond_end_returns_empty_page(client: TestClient, mixed_tasks):
    page = client.get(f"{TASKS}?skip=100").json()
    assert page["items"] == []
    assert page["total"] == 10


def test_filter_and_pagination_combine(client: TestClient, mixed_tasks):
    page = client.get(f"{TASKS}?status=failed&limit=1").json()
    assert page["total"] == 2
    assert len(page["items"]) == 1
    assert page["items"][0]["status"] == "failed"
