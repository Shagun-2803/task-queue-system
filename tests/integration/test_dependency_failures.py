"""When a parent can never complete, everything downstream of it is cancelled.

Graphs are built directly in the database; the parent is then run by the
worker task (process_task) with a failing handler, cancelled through the
API, or deleted through the API.
"""
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from app.models.task import Task, TaskStatus
from app.scheduling.dispatcher import Dispatcher
from app.services.task_service import TaskService, TaskWillRetry
from app.workers.celery_app import process_task

TASKS = "/api/v1/tasks"


def _row(db, name, status=TaskStatus.PENDING, parents=(), **fields):
    task = Task(name=name, status=status, dependencies=list(parents), **fields)
    db.add(task)
    db.commit()
    return task


def _sent(db, name, **fields):
    """A task already handed to a worker (so its children are waiting)."""
    return _row(db, name, dispatched_at=datetime.utcnow(), **fields)


@pytest.fixture
def failing(monkeypatch):
    """Make tasks whose name starts with 'bad' raise in the worker."""
    original = TaskService._run

    def run(self, task, payload):
        if task.name.startswith("bad"):
            raise RuntimeError("boom")
        return original(self, task, payload)

    monkeypatch.setattr(TaskService, "_run", run)


def _status(db, task):
    db.expire_all()
    return db.get(Task, task.id).status


def _error(db, task):
    db.expire_all()
    return db.get(Task, task.id).error_message


# --- failure ------------------------------------------------------------------------

def test_final_failure_cancels_the_whole_chain(db_session, failing):
    a = _sent(db_session, "bad-a", max_retries=0)
    b = _row(db_session, "b", parents=[a])
    c = _row(db_session, "c", parents=[b])

    process_task.apply(args=(a.id, {}))

    assert _status(db_session, a) == TaskStatus.FAILED
    assert _status(db_session, b) == TaskStatus.CANCELLED
    assert _status(db_session, c) == TaskStatus.CANCELLED
    assert f"dependency task {a.id} failed" in _error(db_session, b)
    assert f"dependency task {a.id} failed" in _error(db_session, c)


def test_diamond_failure_of_one_branch(db_session, failing):
    #     a
    #    / \
    #  bad   c
    #    \  /
    #     d
    a = _row(db_session, "a", status=TaskStatus.COMPLETED)
    bad = _sent(db_session, "bad-b", parents=[a], max_retries=0)
    c = _row(db_session, "c", parents=[a])
    d = _row(db_session, "d", parents=[bad, c])

    process_task.apply(args=(bad.id, {}))

    assert _status(db_session, d) == TaskStatus.CANCELLED   # needs bad, which failed
    assert _status(db_session, c) == TaskStatus.PENDING     # does not depend on bad
    assert _status(db_session, a) == TaskStatus.COMPLETED   # ancestors are untouched


def test_a_failure_with_retries_left_does_not_cancel_children(db_session, failing):
    a = _sent(db_session, "bad-a", max_retries=2)
    b = _row(db_session, "b", parents=[a])

    # Call the service, not Celery: in eager mode Celery runs every retry
    # immediately inside apply(), so the task would end FAILED in one call.
    with pytest.raises(TaskWillRetry):
        TaskService(db_session).execute_task(a.id, {})

    assert _status(db_session, a) == TaskStatus.PENDING     # waiting for its retry
    assert _status(db_session, b) == TaskStatus.PENDING


def test_unrelated_tasks_are_untouched(db_session, failing):
    a = _sent(db_session, "bad-a", max_retries=0)
    _row(db_session, "child", parents=[a])
    other_parent = _sent(db_session, "other-parent")
    other_child = _row(db_session, "other-child", parents=[other_parent])
    loner = _row(db_session, "loner")

    process_task.apply(args=(a.id, {}))

    assert _status(db_session, other_child) == TaskStatus.PENDING
    assert _status(db_session, loner) == TaskStatus.PENDING


def test_an_already_cancelled_descendant_keeps_its_own_reason(db_session, failing):
    a = _sent(db_session, "bad-a", max_retries=0)
    b = _row(db_session, "b", parents=[a], status=TaskStatus.CANCELLED,
             error_message="cancelled by user")

    process_task.apply(args=(a.id, {}))

    assert _error(db_session, b) == "cancelled by user"


def test_cancelled_descendants_are_never_dispatched(db_session, failing):
    sent = []
    a = _sent(db_session, "bad-a", max_retries=0)
    _row(db_session, "b", parents=[a])

    process_task.apply(args=(a.id, {}))
    Dispatcher(send=lambda t: sent.append(t.name)).tick()

    assert sent == []


# --- cancel ---------------------------------------------------------------------------

def test_cancelling_a_parent_cancels_its_descendants(client: TestClient, db_session):
    a = _sent(db_session, "a")
    b = _row(db_session, "b", parents=[a])
    c = _row(db_session, "c", parents=[b])

    response = client.post(f"{TASKS}/{a.id}/cancel")

    assert response.status_code == 200
    assert _status(db_session, b) == TaskStatus.CANCELLED
    assert _status(db_session, c) == TaskStatus.CANCELLED
    assert f"dependency task {a.id} cancelled" in _error(db_session, c)


def test_cancelling_a_child_leaves_its_parent_alone(client: TestClient, db_session):
    a = _sent(db_session, "a")
    b = _row(db_session, "b", parents=[a])

    client.post(f"{TASKS}/{b.id}/cancel")

    assert _status(db_session, a) == TaskStatus.PENDING


# --- delete ---------------------------------------------------------------------------

def test_deleting_an_unfinished_parent_cancels_children_instead_of_freeing_them(
    client: TestClient, db_session
):
    """Without this, ON DELETE CASCADE removes the edge and the child would run
    although its parent never did."""
    sent = []
    a = _sent(db_session, "a")
    a_id = a.id   # `a` cannot be read after it is deleted
    b = _row(db_session, "b", parents=[a])

    assert client.delete(f"{TASKS}/{a_id}").status_code == 204
    Dispatcher(send=lambda t: sent.append(t.name)).tick()

    assert sent == []
    assert _status(db_session, b) == TaskStatus.CANCELLED
    assert f"dependency task {a_id} was deleted" in _error(db_session, b)


def test_deleting_a_completed_parent_does_not_affect_children(client: TestClient, db_session):
    a = _row(db_session, "a", status=TaskStatus.COMPLETED)
    b = _row(db_session, "b", parents=[a])

    client.delete(f"{TASKS}/{a.id}")

    assert _status(db_session, b) == TaskStatus.PENDING


# --- the dispatcher's sweep: repairs children that missed the cascade -------------
#
# Two ways a pending child can end up below a failed/cancelled parent without
# being cancelled: (1) a race - the API validated the parent while it was still
# pending, the parent failed and cascaded, then the API committed the child;
# (2) a crash between marking the parent failed and cancelling its descendants.
# Both leave exactly this state, built directly here.

@pytest.mark.parametrize("parent_status,reason", [
    (TaskStatus.FAILED, "failed"),
    (TaskStatus.CANCELLED, "cancelled"),
])
def test_tick_cancels_children_that_missed_the_cascade(db_session, parent_status, reason):
    sent = []
    parent = _row(db_session, "parent", status=parent_status)
    child = _row(db_session, "late-child", parents=[parent])
    grandchild = _row(db_session, "grandchild", parents=[child])

    result = Dispatcher(send=lambda t: sent.append(t.name)).tick()

    assert sent == []
    assert _status(db_session, child) == TaskStatus.CANCELLED
    assert _status(db_session, grandchild) == TaskStatus.CANCELLED
    assert f"dependency task {parent.id} {reason}" in _error(db_session, child)
    assert sorted(result.cancelled) == sorted([child.id, grandchild.id])


def test_sweep_runs_even_when_no_worker_slot_is_free(db_session):
    _sent(db_session, "busy")                       # fills the only slot
    parent = _row(db_session, "parent", status=TaskStatus.FAILED)
    child = _row(db_session, "late-child", parents=[parent])

    result = Dispatcher(send=lambda t: None, max_in_flight=1).tick()

    assert result.free_slots == 0
    assert _status(db_session, child) == TaskStatus.CANCELLED


def test_sweep_leaves_healthy_waiting_children_alone(db_session):
    running = _sent(db_session, "running")
    waiting = _row(db_session, "waiting", parents=[running])
    done = _row(db_session, "done", status=TaskStatus.COMPLETED)
    ready = _row(db_session, "ready", parents=[done])

    result = Dispatcher(send=lambda t: None).tick()

    assert result.cancelled == []
    assert _status(db_session, waiting) == TaskStatus.PENDING
    assert ready.id in result.dispatched


def test_sweep_does_nothing_when_all_children_are_already_cancelled(db_session):
    parent = _row(db_session, "parent", status=TaskStatus.FAILED)
    _row(db_session, "child", parents=[parent], status=TaskStatus.CANCELLED,
         error_message="Cancelled: dependency task 1 failed")

    assert Dispatcher(send=lambda t: None).tick().cancelled == []
