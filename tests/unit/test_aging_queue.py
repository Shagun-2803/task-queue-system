"""Unit tests for the aging priority queue in app/scheduling/priority_queue.py."""
import math
import random

import pytest

from app.scheduling.priority_queue import PRIORITY_LEVELS, AgingPriorityQueue, effective_level

A = 10.0  # aging interval: a waiting task gains one priority level per 10 s


def test_levels_lower_is_more_urgent():
    assert PRIORITY_LEVELS == {"critical": 0, "high": 1, "normal": 2, "low": 3}


# --- without aging: strict priority, FIFO within a level -------------------------

def test_without_aging_higher_priority_always_first():
    q = AgingPriorityQueue(aging_interval=None)
    q.push("old-low", level=3, enqueued_at=0)
    q.push("new-critical", level=0, enqueued_at=1_000_000)

    assert q.pop() == "new-critical"
    assert q.pop() == "old-low"


def test_same_level_is_first_in_first_out():
    q = AgingPriorityQueue(aging_interval=None)
    for i, t in enumerate([5, 1, 3]):
        q.push(f"t{t}", level=2, enqueued_at=t)
    assert [q.pop() for _ in range(3)] == ["t1", "t3", "t5"]


def test_identical_keys_keep_insertion_order():
    q = AgingPriorityQueue(aging_interval=A)
    for name in "abc":
        q.push(name, level=1, enqueued_at=7)
    assert [q.pop() for _ in range(3)] == ["a", "b", "c"]


def test_items_are_never_compared_to_each_other():
    """Items may be any object (dicts are not orderable)."""
    q = AgingPriorityQueue(aging_interval=A)
    q.push({"id": 1}, level=1, enqueued_at=0)
    q.push({"id": 2}, level=1, enqueued_at=0)
    assert q.pop() == {"id": 1}


# --- with aging -------------------------------------------------------------------

def test_effective_level_drops_one_per_interval():
    assert effective_level(level=3, enqueued_at=0, now=0, aging_interval=A) == 3
    assert effective_level(level=3, enqueued_at=0, now=10, aging_interval=A) == 2
    assert effective_level(level=3, enqueued_at=0, now=25, aging_interval=A) == 0.5
    assert effective_level(level=3, enqueued_at=0, now=10, aging_interval=None) == 3


def test_low_task_that_waited_long_enough_beats_a_fresh_critical_task():
    # low (3) enqueued at 0 ties with critical (0) enqueued at 3 * A = 30.
    q = AgingPriorityQueue(aging_interval=A)
    q.push("low", level=3, enqueued_at=0)
    q.push("critical-later", level=0, enqueued_at=31)
    assert q.pop() == "low"


def test_fresh_critical_still_wins_against_a_not_yet_aged_low_task():
    q = AgingPriorityQueue(aging_interval=A)
    q.push("low", level=3, enqueued_at=0)
    q.push("critical-sooner", level=0, enqueued_at=29)
    assert q.pop() == "critical-sooner"


def test_property_heap_order_equals_sorting_by_effective_level_at_any_time():
    """The queue never looks at the clock when popping. This checks that its
    order is nevertheless exactly "lowest effective level now first", for
    any `now` after the items were enqueued."""
    rng = random.Random(21)
    for _ in range(300):
        items = [
            (i, rng.randint(0, 3), rng.uniform(0, 100))  # (id, level, enqueued_at)
            for i in range(rng.randint(1, 40))
        ]
        q = AgingPriorityQueue(aging_interval=A)
        for item_id, level, t in items:
            q.push(item_id, level=level, enqueued_at=t)
        popped = [q.pop() for _ in items]

        now = 100 + rng.uniform(0, 1_000)
        expected = [
            item_id
            for item_id, level, t in sorted(
                items, key=lambda x: (effective_level(x[1], x[2], now, A), x[0])
            )
        ]
        # Equal effective levels can only come from equal keys; break those ties by
        # insertion order (= id here), exactly as the queue does.
        assert popped == expected


def test_interleaved_pushes_and_pops_over_time():
    q = AgingPriorityQueue(aging_interval=A)
    q.push("low@0", level=3, enqueued_at=0)
    q.push("high@0", level=1, enqueued_at=0)
    assert q.pop() == "high@0"
    q.push("normal@15", level=2, enqueued_at=15)   # key 35 vs low's 30
    assert q.pop() == "low@0"
    assert q.pop() == "normal@15"
    assert len(q) == 0


# --- validation ----------------------------------------------------------------

@pytest.mark.parametrize("interval", [0, -1, math.inf, math.nan])
def test_invalid_aging_interval(interval):
    with pytest.raises(ValueError):
        AgingPriorityQueue(aging_interval=interval)


@pytest.mark.parametrize("level", [-1, 1.5, "high"])
def test_invalid_level(level):
    with pytest.raises(ValueError):
        AgingPriorityQueue(aging_interval=A).push("x", level=level, enqueued_at=0)


@pytest.mark.parametrize("t", [math.nan, math.inf])
def test_invalid_enqueue_time(t):
    with pytest.raises(ValueError):
        AgingPriorityQueue(aging_interval=A).push("x", level=1, enqueued_at=t)


def test_pop_and_peek_on_empty_queue():
    q = AgingPriorityQueue(aging_interval=A)
    with pytest.raises(IndexError):
        q.pop()
    with pytest.raises(IndexError):
        q.peek()


def test_peek_does_not_remove():
    q = AgingPriorityQueue(aging_interval=A)
    q.push("x", level=1, enqueued_at=0)
    assert q.peek() == "x"
    assert len(q) == 1
