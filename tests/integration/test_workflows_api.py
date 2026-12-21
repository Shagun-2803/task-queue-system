"""POST /api/v1/workflows: several tasks with dependencies between them, at once.

Inside a workflow, tasks refer to each other by `key`; `after` lists the keys
that must complete first. This is the only way to create a cycle, so it is
where cycles are detected (Kahn's algorithm) and rejected.
"""
import pytest
from fastapi.testclient import TestClient

from app.models.task import Task, TaskStatus
from app.services.task_service import TaskService

WORKFLOWS = "/api/v1/workflows"
TASKS = "/api/v1/tasks"


@pytest.fixture
def ran(monkeypatch):
    order = []
    original = TaskService._run

    def recording(self, task, payload):
        order.append(task.name)
        return original(self, task, payload)

    monkeypatch.setattr(TaskService, "_run", recording)
    return order


def _wf(*tasks):
    return {"tasks": [dict(t) for t in tasks]}


def _t(key, after=(), **fields):
    return {"key": key, "name": fields.pop("name", key), "after": list(after), **fields}


def _count(client):
    return client.get(TASKS).json()["total"]


# --- success ----------------------------------------------------------------------

def test_diamond_runs_in_dependency_order(client: TestClient, ran):
    response = client.post(WORKFLOWS, json=_wf(
        _t("join", after=["left", "right"]),     # listed first on purpose
        _t("left", after=["fetch"]),
        _t("right", after=["fetch"]),
        _t("fetch"),
    ))

    assert response.status_code == 201
    body = response.json()
    by_key = {t["key"]: t for t in body["tasks"]}
    assert [t["key"] for t in body["tasks"]] == ["fetch", "left", "right", "join"]
    assert by_key["join"]["depends_on"] == sorted([by_key["left"]["id"], by_key["right"]["id"]])
    assert by_key["fetch"]["depends_on"] == []
    # ids follow the dependency order too, so a parent's id is always smaller
    ids = [t["id"] for t in body["tasks"]]
    assert ids == sorted(ids)
    assert all(t["status"] == "completed" for t in body["tasks"])
    assert ran == ["fetch", "left", "right", "join"]


def test_workflow_task_may_also_depend_on_an_existing_task(client: TestClient, db_session):
    existing = Task(name="existing", status=TaskStatus.COMPLETED)
    db_session.add(existing)
    db_session.commit()

    body = client.post(WORKFLOWS, json=_wf(
        _t("a", depends_on=[existing.id]),
        _t("b", after=["a"]),
    )).json()

    by_key = {t["key"]: t for t in body["tasks"]}
    assert by_key["a"]["depends_on"] == [existing.id]
    assert by_key["b"]["status"] == "completed"


def test_fields_of_each_task_are_kept(client: TestClient):
    body = client.post(WORKFLOWS, json=_wf(
        _t("mail", name="send mail", task_type="email", priority="high",
           payload={"to": "x"}, max_retries=1),
    )).json()

    task = body["tasks"][0]
    assert (task["name"], task["task_type"], task["priority"]) == ("send mail", "email", "high")
    assert task["payload"] == {"to": "x"}
    assert task["max_retries"] == 1


# --- rejected, and nothing is created ---------------------------------------------

def test_a_cycle_is_rejected_with_the_cycle_path(client: TestClient):
    response = client.post(WORKFLOWS, json=_wf(
        _t("start"),
        _t("a", after=["start", "c"]),
        _t("b", after=["a"]),
        _t("c", after=["b"]),
    ))

    assert response.status_code == 422
    detail = response.json()["detail"]
    cycle = detail["cycle"]
    assert cycle[0] == cycle[-1]
    assert set(cycle) == {"a", "b", "c"}
    assert "cycle" in detail["message"]
    assert _count(client) == 0


def test_a_task_depending_on_itself_is_rejected(client: TestClient):
    response = client.post(WORKFLOWS, json=_wf(_t("a", after=["a"])))

    assert response.status_code == 422
    assert response.json()["detail"]["cycle"] == ["a", "a"]


def test_unknown_key_is_rejected(client: TestClient):
    response = client.post(WORKFLOWS, json=_wf(_t("a", after=["ghost"])))

    assert response.status_code == 422
    assert "ghost" in response.json()["detail"]["message"]
    assert _count(client) == 0


def test_duplicate_keys_are_rejected(client: TestClient):
    response = client.post(WORKFLOWS, json=_wf(_t("a"), _t("a")))

    assert response.status_code == 422
    assert _count(client) == 0


def test_an_invalid_existing_dependency_creates_nothing(client: TestClient, db_session):
    """Validation of a later task must not leave earlier ones half-created."""
    failed = Task(name="failed", status=TaskStatus.FAILED)
    db_session.add(failed)
    db_session.commit()

    response = client.post(WORKFLOWS, json=_wf(
        _t("ok"),
        _t("bad", after=["ok"], depends_on=[failed.id]),
    ))

    assert response.status_code == 422
    assert _count(client) == 1   # only the pre-existing failed task


@pytest.mark.parametrize("tasks", [[], [_t(f"t{i}") for i in range(101)]])
def test_size_limits(client: TestClient, tasks):
    assert client.post(WORKFLOWS, json={"tasks": tasks}).status_code == 422


@pytest.mark.parametrize("key", ["", "has space", "x" * 51])
def test_invalid_keys(client: TestClient, key):
    assert client.post(WORKFLOWS, json=_wf(_t(key))).status_code == 422


# --- failure inside a workflow ----------------------------------------------------

def test_a_failing_step_cancels_the_rest_of_its_branch(client: TestClient, monkeypatch):
    original = TaskService._run

    def run(self, task, payload):
        if task.name == "left":
            raise RuntimeError("boom")
        return original(self, task, payload)

    monkeypatch.setattr(TaskService, "_run", run)

    body = client.post(WORKFLOWS, json=_wf(
        _t("fetch"),
        _t("left", after=["fetch"], max_retries=0),
        _t("right", after=["fetch"]),
        _t("join", after=["left", "right"]),
        _t("after_right", after=["right"]),
    )).json()

    status = {t["key"]: t["status"] for t in body["tasks"]}
    assert status == {
        "fetch": "completed",
        "left": "failed",
        "right": "completed",
        "join": "cancelled",
        "after_right": "completed",
    }


def test_service_rolls_back_so_a_later_commit_cannot_save_half_a_workflow(db_session):
    """The API test above would pass even without the rollback, because the
    request's session is closed afterwards. A caller that keeps using the
    session must not be able to commit the tasks flushed before the error."""
    from app.schemas.task import WorkflowTaskCreate
    from app.services.task_service import DependencyError

    failed = Task(name="failed", status=TaskStatus.FAILED)
    db_session.add(failed)
    db_session.commit()
    specs = [
        WorkflowTaskCreate(key="ok", name="ok"),
        WorkflowTaskCreate(key="bad", name="bad", after=["ok"], depends_on=[failed.id]),
    ]

    with pytest.raises(DependencyError):
        TaskService(db_session).create_workflow(specs)
    db_session.commit()   # the caller carries on

    assert db_session.query(Task).filter(Task.name == "ok").count() == 0
