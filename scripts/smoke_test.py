"""End-to-end smoke test against a running API (standard library only).

    python scripts/smoke_test.py [base_url] [--expect-redis]

Used in CI with PostgreSQL, Redis, a Celery worker and the dispatcher
running as separate processes, which the unit/integration tests (SQLite,
eager Celery) cannot cover. Also works against a local eager-mode server.

Checks: health; a diamond workflow completes with every child starting
only after its parents completed and every task dispatched; /metrics
counts it; the cron preview answers. Exits 1 on the first failure.
"""
import json
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime

TIMEOUT = 60  # seconds to wait for tasks to finish


def call(base, method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(
        base + path, data=data, method=method, headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, json.loads(response.read() or b"null")
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read() or b"null")


def check(condition, message):
    if not condition:
        print(f"FAIL: {message}")
        sys.exit(1)
    print(f"ok    {message}")


def parse_time(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def wait_for_health(base, expect_redis):
    deadline = time.time() + 30
    while True:
        try:
            status, body = call(base, "GET", "/health")
            if status == 200:
                break
        except OSError:
            pass
        if time.time() > deadline:
            check(False, "API answers /health within 30 s")
        time.sleep(0.5)
    check(body["database"] == "connected", f"database connected ({body['database']})")
    if expect_redis:
        check(body["redis"] == "connected", f"redis connected ({body['redis']})")


def run_diamond(base):
    status, body = call(base, "POST", "/api/v1/workflows", {"tasks": [
        {"key": "fetch", "name": "smoke fetch", "priority": "high"},
        {"key": "left", "name": "smoke left", "after": ["fetch"]},
        {"key": "right", "name": "smoke right", "after": ["fetch"], "task_type": "email"},
        {"key": "join", "name": "smoke join", "after": ["left", "right"]},
    ]})
    check(status == 201, f"workflow created (HTTP {status})")
    ids = {t["key"]: t["id"] for t in body["tasks"]}

    deadline = time.time() + TIMEOUT
    while True:
        tasks = {key: call(base, "GET", f"/api/v1/tasks/{tid}")[1] for key, tid in ids.items()}
        statuses = {key: t["status"] for key, t in tasks.items()}
        if all(s in ("completed", "failed", "cancelled") for s in statuses.values()):
            break
        if time.time() > deadline:
            check(False, f"workflow finished within {TIMEOUT} s, statuses: {statuses}")
        time.sleep(0.5)

    check(all(s == "completed" for s in statuses.values()), f"all completed: {statuses}")
    check(all(t["dispatched_at"] for t in tasks.values()), "every task was dispatched")
    for child, parents in {"left": ["fetch"], "right": ["fetch"], "join": ["left", "right"]}.items():
        for parent in parents:
            check(
                parse_time(tasks[parent]["completed_at"]) <= parse_time(tasks[child]["started_at"]),
                f"{child} started after {parent} completed",
            )
    return len(ids)


def main(argv):
    args = [a for a in argv if not a.startswith("--")]
    base = (args[0] if args else "http://127.0.0.1:8000").rstrip("/")
    expect_redis = "--expect-redis" in argv

    wait_for_health(base, expect_redis)
    before = call(base, "GET", "/metrics")[1]["tasks_by_status"]["completed"]
    created = run_diamond(base)

    metrics = call(base, "GET", "/metrics")[1]
    check(
        metrics["tasks_by_status"]["completed"] == before + created,
        f"/metrics counts the {created} new completed tasks",
    )
    check(metrics["latency_seconds"]["end_to_end"]["p95"] is not None, "/metrics has latency p95")

    status, body = call(base, "GET", "/api/v1/cron/next?expression=%40daily&count=2")
    check(status == 200 and len(body["next_runs"]) == 2, "cron preview answers")
    print("smoke test passed")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
