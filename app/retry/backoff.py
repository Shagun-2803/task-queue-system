"""Exponential backoff with "full jitter".

Pure functions: they take numbers and a random source and return numbers.
They know nothing about Celery or the database, which keeps them easy to
test and to reason about. See docs/retry-backoff.md for the math.

For the n-th retry (n = 1, 2, 3, ...):

    ceiling(n) = min(max_delay, base_delay * multiplier ** (n - 1))
    delay(n)   = uniform random number in [0, ceiling(n))

Exponential growth backs off from a struggling dependency; the cap stops
delays from becoming absurd; the jitter spreads clients that failed at the
same moment over time, so they do not all retry at the same moment again.
"""
import math
import random
from dataclasses import dataclass
from typing import Callable

# The API accepts max_retries in 0..10 (app/schemas/task.py); policies may not
# exceed that either.
MAX_RETRIES_LIMIT = 10


@dataclass(frozen=True)
class RetryPolicy:
    """How long to wait between attempts, and how many retries by default.

    base_delay  -- ceiling for the first retry, in seconds (> 0)
    max_delay   -- no delay is ever longer than this, in seconds (>= base_delay)
    multiplier  -- growth factor per retry (>= 1; 1 means constant backoff)
    max_retries -- default number of retries for tasks of this type (0..10)
    """

    base_delay: float
    max_delay: float
    multiplier: float = 2.0
    max_retries: int = 3

    def __post_init__(self):
        for name in ("base_delay", "max_delay", "multiplier"):
            value = getattr(self, name)
            if not math.isfinite(value):
                raise ValueError(f"{name} must be a finite number, got {value}")
        if self.base_delay <= 0:
            raise ValueError(f"base_delay must be > 0, got {self.base_delay}")
        if self.max_delay < self.base_delay:
            raise ValueError(
                f"max_delay ({self.max_delay}) must be >= base_delay ({self.base_delay})"
            )
        if self.multiplier < 1:
            raise ValueError(f"multiplier must be >= 1, got {self.multiplier}")
        if not 0 <= self.max_retries <= MAX_RETRIES_LIMIT:
            raise ValueError(
                f"max_retries must be between 0 and {MAX_RETRIES_LIMIT}, got {self.max_retries}"
            )


def backoff_ceiling(retry_number: int, policy: RetryPolicy) -> float:
    """Upper bound of the delay before retry number `retry_number` (1-based)."""
    if retry_number < 1:
        raise ValueError(f"retry_number starts at 1, got {retry_number}")
    try:
        uncapped = policy.base_delay * policy.multiplier ** (retry_number - 1)
    except OverflowError:
        # multiplier ** (n - 1) is too big for a float: certainly above the cap.
        return policy.max_delay
    return min(policy.max_delay, uncapped)


def full_jitter_delay(
    retry_number: int,
    policy: RetryPolicy,
    rand: Callable[[], float] = random.random,
) -> float:
    """Delay in seconds before retry `retry_number`: uniform in [0, ceiling).

    `rand` must return a float in [0, 1) like random.random. It is a
    parameter so tests (and simulations) can pass a seeded generator or a
    fixed value.
    """
    r = rand()
    if not 0.0 <= r < 1.0:
        raise ValueError(f"rand() must return a value in [0, 1), got {r}")
    return r * backoff_ceiling(retry_number, policy)


def worst_case_total_delay(policy: RetryPolicy) -> float:
    """Longest possible total waiting time over all `policy.max_retries` retries.

    That is the sum of the ceilings; with full jitter the *expected* total is
    half of it.
    """
    return sum(backoff_ceiling(n, policy) for n in range(1, policy.max_retries + 1))
