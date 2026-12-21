"""GET /api/v1/cron/next: check a cron expression and preview its next runs."""
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

URL = "/api/v1/cron/next"


def test_next_runs_after_a_given_time(client: TestClient):
    response = client.get(URL, params={
        "expression": "30 9 * * MON-FRI",
        "after": "2026-12-18T10:00:00Z",      # a Friday
        "count": 3,
    })

    assert response.status_code == 200
    assert response.json() == {
        "expression": "30 9 * * MON-FRI",
        "next_runs": [
            "2026-12-21T09:30:00Z",
            "2026-12-22T09:30:00Z",
            "2026-12-23T09:30:00Z",
        ],
    }


def test_after_with_an_offset_is_converted_to_utc(client: TestClient):
    response = client.get(URL, params={
        "expression": "0 4 * * *", "after": "2026-12-21T09:00:00+05:30", "count": 1,
    })
    assert response.json()["next_runs"] == ["2026-12-21T04:00:00Z"]


def test_after_without_an_offset_is_taken_as_utc(client: TestClient):
    response = client.get(URL, params={
        "expression": "0 4 * * *", "after": "2026-12-21T03:00:00", "count": 1,
    })
    assert response.json()["next_runs"] == ["2026-12-21T04:00:00Z"]


def test_defaults_to_five_runs_after_now(client: TestClient):
    before = datetime.now(timezone.utc)
    runs = client.get(URL, params={"expression": "@hourly"}).json()["next_runs"]

    assert len(runs) == 5
    times = [datetime.fromisoformat(r.replace("Z", "+00:00")) for r in runs]
    assert before < times[0] <= before + timedelta(hours=1)
    assert all(t.minute == 0 for t in times)
    assert all(b - a == timedelta(hours=1) for a, b in zip(times, times[1:]))


def test_invalid_expression_explains_what_and_where(client: TestClient):
    response = client.get(URL, params={"expression": "* * * * 8"})

    assert response.status_code == 422
    assert response.json()["detail"] == {
        "message": "day-of-week value 8 is out of range 0-7",
        "expression": "* * * * 8",
        "position": 8,
        "length": 1,
        "pointer": "* * * * 8\n        ^",
    }


@pytest.mark.parametrize("count", [0, 101])
def test_count_limits(client: TestClient, count):
    response = client.get(URL, params={"expression": "* * * * *", "count": count})
    assert response.status_code == 422


def test_expression_is_required(client: TestClient):
    assert client.get(URL).status_code == 422


def test_no_run_before_the_end_of_the_calendar_is_a_422(client: TestClient):
    response = client.get(URL, params={
        "expression": "* * * * *", "after": "9999-12-31T23:59:00Z", "count": 1,
    })
    assert response.status_code == 422
    assert "no run" in response.json()["detail"]["message"]
