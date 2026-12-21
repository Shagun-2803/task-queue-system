"""GET /metrics: task counts per status and latency percentiles."""
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.models.task import Task, TaskStatus

T0 = datetime(2026, 12, 21, 12, 0, 0)


def _done(db, wait, run, finished_offset=0.0, status=TaskStatus.COMPLETED):
    """A finished task that waited `wait` s in the queue and ran `run` s."""
    created = T0 + timedelta(seconds=finished_offset)
    task = Task(
        name="t", status=status, created_at=created,
        started_at=created + timedelta(seconds=wait),
        completed_at=created + timedelta(seconds=wait + run),
    )
    db.add(task)
    db.commit()
    return task


def test_counts_include_every_status_even_when_zero(client: TestClient, db_session):
    for status, n in [(TaskStatus.PENDING, 3), (TaskStatus.FAILED, 1)]:
        for _ in range(n):
            db_session.add(Task(name="t", status=status))
    db_session.commit()

    counts = client.get("/metrics").json()["tasks_by_status"]

    assert counts == {"pending": 3, "processing": 0, "completed": 0, "failed": 1, "cancelled": 0}


def test_latency_percentiles_of_completed_tasks(client: TestClient, db_session):
    # run times 1..20 s, queue waits 0.5 s each
    for i in range(1, 21):
        _done(db_session, wait=0.5, run=i, finished_offset=i)

    latency = client.get("/metrics").json()["latency_seconds"]

    assert latency["sample_size"] == 20
    assert latency["run_time"] == {"count": 20, "p50": 10.5, "p95": pytest.approx(19.05), "max": 20}
    assert latency["queue_wait"]["p50"] == pytest.approx(0.5)
    assert latency["end_to_end"]["p95"] == pytest.approx(19.55)


def test_only_completed_tasks_count_towards_latency(client: TestClient, db_session):
    _done(db_session, wait=1, run=1)
    _done(db_session, wait=100, run=100, status=TaskStatus.FAILED)
    _done(db_session, wait=100, run=100, status=TaskStatus.CANCELLED)

    latency = client.get("/metrics").json()["latency_seconds"]

    assert latency["sample_size"] == 1
    assert latency["run_time"]["max"] == 1


def test_window_uses_the_most_recently_completed_tasks(client: TestClient, db_session):
    _done(db_session, wait=0, run=999, finished_offset=-10_000)   # old and slow
    for i in range(5):
        _done(db_session, wait=0, run=1, finished_offset=i)

    latency = client.get("/metrics", params={"window": 5}).json()["latency_seconds"]

    assert latency["window"] == 5
    assert latency["sample_size"] == 5
    assert latency["run_time"]["max"] == 1


def test_no_completed_tasks_gives_empty_summaries(client: TestClient):
    latency = client.get("/metrics").json()["latency_seconds"]

    assert latency["sample_size"] == 0
    assert latency["run_time"] == {"count": 0, "p50": None, "p95": None, "max": None}


@pytest.mark.parametrize("window", [0, 10_001])
def test_window_limits(client: TestClient, window):
    assert client.get("/metrics", params={"window": window}).status_code == 422


def test_metrics_reflect_tasks_run_through_the_api(client: TestClient):
    for _ in range(3):
        client.post("/api/v1/tasks", json={"name": "real"})

    body = client.get("/metrics").json()

    assert body["tasks_by_status"]["completed"] == 3
    assert body["latency_seconds"]["sample_size"] == 3
    assert body["latency_seconds"]["run_time"]["p95"] >= 0


def test_latencies_are_rounded_to_microseconds(client: TestClient, db_session):
    """Timestamps have microsecond resolution; more digits are float noise."""
    for run in (0.005569, 0.013817, 0.020992):
        _done(db_session, wait=0, run=run)

    run_time = client.get("/metrics").json()["latency_seconds"]["run_time"]

    for value in (run_time["p50"], run_time["p95"], run_time["max"]):
        assert value == round(value, 6)


def test_created_at_is_not_truncated_to_whole_seconds(client: TestClient, db_session):
    """SQLite's CURRENT_TIMESTAMP has whole seconds only, which made every
    queue_wait 0-1 s too long (seen on a fresh clone: 0.83 s for a task that
    ran at once). created_at is now set in Python, with microseconds.
    (False alarm only if the clock is exactly on a whole second: 1 in 10^6.)"""
    task_id = client.post("/api/v1/tasks", json={"name": "t"}).json()["id"]

    task = db_session.get(Task, task_id)
    assert task.created_at.microsecond != 0
    assert task.created_at <= task.started_at
