"""Starvation without aging, and none with it.

One worker finishes one task per second. Tasks are queued in the
AgingPriorityQueue (app/scheduling/priority_queue.py); each run is done
twice, without aging and with aging_interval = 10 s.

Scenario A: one "high" task arrives every second, exactly the worker's
            capacity, and a "low" task every 10 s. Demand (1.1/s) exceeds
            capacity (1/s), so something must wait.
Scenario B: random arrivals, 0.85 high/s and 0.10 low/s: busy (95 %) but
            the worker can keep up on average.

For each class: tasks served, average and longest wait of served tasks,
and how many are still waiting at the end (with the oldest one's age).

Run:  python scripts/starvation_demo.py
"""
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.scheduling.priority_queue import PRIORITY_LEVELS, AgingPriorityQueue  # noqa: E402

DURATION = 600  # seconds simulated


def scenario_a(t: int, rng: random.Random) -> list[str]:
    return ["high"] + (["low"] if t % 10 == 0 else [])


def scenario_b(t: int, rng: random.Random) -> list[str]:
    arrivals = []
    if rng.random() < 0.85:
        arrivals.append("high")
    if rng.random() < 0.10:
        arrivals.append("low")
    return arrivals


def simulate(arrivals_at, aging_interval, duration=DURATION, seed=0) -> dict:
    rng = random.Random(seed)
    queue = AgingPriorityQueue(aging_interval=aging_interval)
    waits = {"high": [], "low": []}
    waiting_since = {"high": [], "low": []}  # arrival times of tasks still queued

    for t in range(duration):
        for kind in arrivals_at(t, rng):
            queue.push((kind, t), level=PRIORITY_LEVELS[kind], enqueued_at=t)
            waiting_since[kind].append(t)
        if queue:  # the worker takes one task per second
            kind, arrived = queue.pop()
            waits[kind].append(t - arrived)
            waiting_since[kind].remove(arrived)

    stats = {}
    for kind in ("high", "low"):
        served = waits[kind]
        left = waiting_since[kind]
        stats[kind] = {
            "served": len(served),
            "avg_wait": sum(served) / len(served) if served else None,
            "max_wait": max(served) if served else None,
            "still_waiting": len(left),
            "oldest_waiting": duration - min(left) if left else 0,
        }
    return stats


def _fmt(value) -> str:
    return "-" if value is None else f"{value:.1f}"


def main() -> None:
    for title, scenario in (
        ("A: high arrivals = capacity (overload)", scenario_a),
        ("B: random, 95 % busy", scenario_b),
    ):
        print(f"\nScenario {title}, {DURATION} s")
        print(f"{'aging':<10}{'class':<6}{'served':>7}{'avg wait':>10}{'max wait':>10}"
              f"{'still waiting':>15}{'oldest (s)':>12}")
        for label, interval in (("none", None), ("10 s", 10.0)):
            stats = simulate(scenario, interval)
            for kind in ("high", "low"):
                s = stats[kind]
                print(f"{label:<10}{kind:<6}{s['served']:>7}{_fmt(s['avg_wait']):>10}"
                      f"{_fmt(s['max_wait']):>10}{s['still_waiting']:>15}{s['oldest_waiting']:>12}")


if __name__ == "__main__":
    main()
