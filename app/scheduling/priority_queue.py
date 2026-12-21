"""Priority queue with aging, built on the from-scratch MinHeap.

Problem: with strict priorities, a steady stream of high-priority work can
keep a low-priority task waiting forever ("starvation").

Aging: the longer a task waits, the more urgent it becomes. Here a task
gains one priority level per `aging_interval` seconds of waiting:

    effective_level(now) = level - (now - enqueued_at) / aging_interval

(lower level = more urgent). The task with the lowest effective level runs
first.

Why the heap does not go stale as time passes: for a fixed `now`,

    effective_level(now) * aging_interval
        = level * aging_interval + enqueued_at - now

and `- now` is the same for every task, so comparing effective levels at
ANY time gives the same order as comparing

    key = level * aging_interval + enqueued_at

which does not depend on `now`. So each task's key is computed once, on
push, and an ordinary min-heap gives the aged order forever. (This only
works because aging is linear in waiting time; a capped or non-linear aging
rule would need re-keying.)

Without aging (aging_interval=None) the key is (level, enqueued_at): strict
priority, first-in-first-out within a level.
"""
import itertools
import math
from typing import Any, Optional

from app.scheduling.heap import MinHeap

PRIORITY_LEVELS = {"critical": 0, "high": 1, "normal": 2, "low": 3}


def effective_level(level: int, enqueued_at: float, now: float, aging_interval: Optional[float]) -> float:
    """The aged priority level of a task at time `now` (lower = more urgent)."""
    if aging_interval is None:
        return level
    return level - (now - enqueued_at) / aging_interval


class AgingPriorityQueue:
    def __init__(self, aging_interval: Optional[float]):
        if aging_interval is not None and not (math.isfinite(aging_interval) and aging_interval > 0):
            raise ValueError(f"aging_interval must be a positive number or None, got {aging_interval}")
        self.aging_interval = aging_interval
        self._heap: MinHeap = MinHeap()
        # Increasing counter: breaks ties between equal keys in insertion order,
        # and guarantees the items themselves are never compared.
        self._counter = itertools.count()

    def __len__(self) -> int:
        return len(self._heap)

    def __bool__(self) -> bool:
        return bool(self._heap)

    def push(self, item: Any, level: int, enqueued_at: float) -> None:
        if isinstance(level, bool) or not isinstance(level, int) or level < 0:
            raise ValueError(f"level must be a non-negative int, got {level!r}")
        if not math.isfinite(enqueued_at):
            raise ValueError(f"enqueued_at must be a finite number, got {enqueued_at}")
        if self.aging_interval is None:
            key = (level, enqueued_at)
        else:
            key = (level * self.aging_interval + enqueued_at,)
        self._heap.push((key, next(self._counter), item))

    def pop(self) -> Any:
        if not self._heap:
            raise IndexError("pop from an empty queue")
        return self._heap.pop()[2]

    def peek(self) -> Any:
        if not self._heap:
            raise IndexError("peek from an empty queue")
        return self._heap.peek()[2]
