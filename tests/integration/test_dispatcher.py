"""The dispatcher: priority order with aging, in-flight cap, rate limits.

`send` is replaced by a recorder, so nothing runs: we only see what the
dispatcher hands to Celery and in which order. The rate limiter gets a fake
clock.
"""
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.core.database import SessionLocal
from app.models.task import Task, TaskPriority, TaskStatus
from app.scheduling.dispatcher import Dispatcher, run_dispatcher
from app.scheduling.rate_limits import RateLimit, RateLimiter
from app.workers.celery_app import celery_app

T0 = datetime(2026, 1, 1, 12, 0, 0)


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


@pytest.fixture
def sent():
    return []


@pytest.fixture
def clock():
    return FakeClock()


def make_dispatcher(sent, clock, *, max_in_flight=100, aging_interval=None, limits=None):
    return Dispatcher(
        session_factory=SessionLocal,
        aging_interval=aging_interval,
        max_in_flight=max_in_flight,
        limiter=RateLimiter(now=clock(), limits=limits or {}),
        clock=clock,
        send=lambda task: sent.append(task.name),
    )


def add(db, name, priority="normal", age_s=0, task_type="default", **fields):
    task = Task(
        name=name,
        priority=TaskPriority(priority),
        task_type=task_type,
        status=fields.pop("status", TaskStatus.PENDING),
        created_at=T0 - timedelta(seconds=age_s),
        **fields,
    )
    db.add(task)
    db.commit()
    return task


# --- order ------------------------------------------------------------------------

def test_dispatches_in_priority_order(db_session, sent, clock):
    for p in ["low", "normal", "critical", "high"]:
        add(db_session, p, priority=p)

    make_dispatcher(sent, clock).tick()

    assert sent == ["critical", "high", "normal", "low"]


def test_same_priority_is_oldest_first(db_session, sent, clock):
    add(db_session, "newer", age_s=1)
    add(db_session, "oldest", age_s=50)
    add(db_session, "older", age_s=10)

    make_dispatcher(sent, clock).tick()

    assert sent == ["oldest", "older", "newer"]


def test_aging_lets_an_old_low_task_overtake_a_fresh_critical_one(db_session, sent, clock):
    add(db_session, "fresh-critical", priority="critical", age_s=0)
    add(db_session, "old-low", priority="low", age_s=100)   # 3 levels * 30 s = 90 s < 100 s

    make_dispatcher(sent, clock, aging_interval=30.0, max_in_flight=1).tick()

    assert sent == ["old-low"]


def test_without_aging_the_fresh_critical_task_wins(db_session, sent, clock):
    add(db_session, "fresh-critical", priority="critical", age_s=0)
    add(db_session, "old-low", priority="low", age_s=100)

    make_dispatcher(sent, clock, aging_interval=None, max_in_flight=1).tick()

    assert sent == ["fresh-critical"]


# --- in-flight cap ----------------------------------------------------------------

def test_only_free_worker_slots_are_filled(db_session, sent, clock):
    add(db_session, "running", status=TaskStatus.PROCESSING, dispatched_at=T0)
    add(db_session, "queued-in-broker", dispatched_at=T0)  # sent, not started yet
    for p in ["low", "critical", "high"]:
        add(db_session, p, priority=p)

    result = make_dispatcher(sent, clock, max_in_flight=3).tick()

    assert sent == ["critical"]  # 3 slots - 2 in flight = 1
    assert result.free_slots == 1


def test_tasks_waiting_for_a_retry_do_not_occupy_a_slot(db_session, sent, clock):
    add(db_session, "retry-wait", dispatched_at=T0, retry_count=1, error_message="boom")
    add(db_session, "new")

    make_dispatcher(sent, clock, max_in_flight=1).tick()

    assert sent == ["new"]


def test_nothing_is_sent_twice(db_session, sent, clock):
    add(db_session, "a")
    dispatcher = make_dispatcher(sent, clock)

    dispatcher.tick()
    dispatcher.tick()

    assert sent == ["a"]
    db_session.expire_all()
    assert db_session.query(Task).one().dispatched_at is not None


@pytest.mark.parametrize("status", [TaskStatus.CANCELLED, TaskStatus.COMPLETED, TaskStatus.FAILED])
def test_only_pending_tasks_are_dispatched(db_session, sent, clock, status):
    add(db_session, "x", status=status)

    make_dispatcher(sent, clock).tick()

    assert sent == []


# --- rate limits ------------------------------------------------------------------

LIMITS = {"email": RateLimit(rate=1.0, capacity=2)}


def test_rate_limited_type_waits_for_tokens(db_session, sent, clock):
    for i in range(5):
        add(db_session, f"email-{i}", task_type="email", age_s=10 - i)
    dispatcher = make_dispatcher(sent, clock, limits=LIMITS)

    first = dispatcher.tick()
    assert sent == ["email-0", "email-1"]          # burst = capacity
    assert len(first.rate_limited) == 3

    dispatcher.tick()
    assert len(sent) == 2                          # no time passed, no tokens

    clock.now = 1.0
    dispatcher.tick()
    assert sent == ["email-0", "email-1", "email-2"]  # 1 token per second


def test_a_rate_limited_type_does_not_block_other_types(db_session, sent, clock):
    for i in range(4):
        add(db_session, f"email-{i}", task_type="email", priority="critical", age_s=10 - i)
    add(db_session, "report", task_type="report", priority="low")

    make_dispatcher(sent, clock, limits=LIMITS).tick()

    assert sent == ["email-0", "email-1", "report"]


def test_rate_limited_tasks_do_not_use_up_slots(db_session, sent, clock):
    for i in range(3):
        add(db_session, f"email-{i}", task_type="email", age_s=10 - i)
    add(db_session, "other", age_s=0)

    make_dispatcher(sent, clock, max_in_flight=3, limits=LIMITS).tick()

    assert sent == ["email-0", "email-1", "other"]


# --- integration with the API and the loop -----------------------------------------

def test_api_dispatches_inline_in_eager_mode(client: TestClient):
    task = client.post("/api/v1/tasks", json={"name": "t"}).json()

    assert task["status"] == "completed"
    assert task["dispatched_at"] is not None


def test_api_leaves_dispatch_to_the_dispatcher_process_with_a_broker(client: TestClient, monkeypatch):
    sent_ids = []
    monkeypatch.setattr(celery_app.conf, "task_always_eager", False)
    monkeypatch.setattr(
        "app.workers.celery_app.process_task.apply_async",
        lambda *a, **k: sent_ids.append(k.get("task_id")),
    )

    task = client.post("/api/v1/tasks", json={"name": "t"}).json()

    assert sent_ids == []
    assert task["status"] == "pending"
    assert task["dispatched_at"] is None


def test_run_dispatcher_loop_ticks_and_stops(db_session, sent, clock):
    add(db_session, "a")
    dispatcher = make_dispatcher(sent, clock)
    sleeps = []

    ticks = run_dispatcher(dispatcher, interval=0.5, max_ticks=3, sleep=sleeps.append)

    assert ticks == 3
    assert sleeps == [0.5, 0.5]
    assert sent == ["a"]
