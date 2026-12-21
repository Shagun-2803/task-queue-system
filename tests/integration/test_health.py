"""GET /health: database and Redis checks, without a real Redis.

`Redis.from_url` is replaced by a fake, so these tests are fast and do not
depend on whether a Redis server happens to be running.
"""
import pytest
from fastapi.testclient import TestClient

from app.api import health
from app.core.database import get_db
from app.main import app
from app.workers.celery_app import celery_app


class FakeRedis:
    def __init__(self, up: bool):
        self.up = up
        self.closed = False

    def ping(self):
        if not self.up:
            raise ConnectionError("connection refused")
        return True

    def close(self):
        self.closed = True


@pytest.fixture
def redis_calls(monkeypatch):
    """Use a broker (non-eager) and record how Redis clients are created."""
    monkeypatch.setattr(celery_app.conf, "task_always_eager", False)
    calls = {"kwargs": [], "clients": [], "up": True}

    def fake_from_url(url, **kwargs):
        calls["kwargs"].append(kwargs)
        client = FakeRedis(calls["up"])
        calls["clients"].append(client)
        return client

    monkeypatch.setattr(health.Redis, "from_url", staticmethod(fake_from_url))
    return calls


def test_all_dependencies_up(client: TestClient, redis_calls):
    body = client.get("/health").json()

    assert body["status"] == "healthy"
    assert body["database"] == "connected"
    assert body["redis"] == "connected"


def test_redis_down_is_degraded(client: TestClient, redis_calls):
    redis_calls["up"] = False

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json()["status"] == "degraded"
    assert response.json()["redis"] == "disconnected"
    assert response.json()["database"] == "connected"


def test_database_down_is_degraded(client: TestClient, redis_calls):
    class BrokenSession:
        def execute(self, *args, **kwargs):
            raise RuntimeError("database unreachable")

    app.dependency_overrides[get_db] = lambda: BrokenSession()
    try:
        body = client.get("/health").json()
    finally:
        app.dependency_overrides.pop(get_db)

    assert body["status"] == "degraded"
    assert body["database"] == "disconnected"


def test_redis_check_uses_a_short_timeout_and_closes_the_client(client: TestClient, redis_calls):
    client.get("/health")

    kwargs = redis_calls["kwargs"][0]
    assert 0 < kwargs["socket_connect_timeout"] <= 2
    assert 0 < kwargs["socket_timeout"] <= 2
    assert redis_calls["clients"][0].closed


def test_eager_mode_does_not_need_redis(client: TestClient, redis_calls, monkeypatch):
    monkeypatch.setattr(celery_app.conf, "task_always_eager", True)

    body = client.get("/health").json()

    assert body["status"] == "healthy"
    assert body["redis"] == "not used (eager mode)"
    assert redis_calls["kwargs"] == []  # Redis was not contacted
