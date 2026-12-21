"""Rate limits per task type, enforced with one token bucket per type.

Example limits (tune for real workloads):

http_request  5 per second, bursts of 10: be polite to external APIs,
              which rate-limit us otherwise (HTTP 429).
email         2 per second, bursts of 5: mail providers throttle senders
              that send too fast.

Types not listed here are not limited.

The buckets live in the memory of one process. With several dispatcher
processes each would have its own buckets and the real limit would be
multiplied; a shared limit would need the bucket state in Redis or the
database (see docs/priority-scheduling.md).
"""
from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping

from app.scheduling.token_bucket import TokenBucket


@dataclass(frozen=True)
class RateLimit:
    rate: float      # tokens per second
    capacity: float  # burst size

    def __post_init__(self):
        TokenBucket(self.rate, self.capacity, now=0.0)  # reuse its validation


RATE_LIMITS: Mapping[str, RateLimit] = MappingProxyType(
    {
        "http_request": RateLimit(rate=5.0, capacity=10),
        "email": RateLimit(rate=2.0, capacity=5),
    }
)


class RateLimiter:
    """One token bucket per limited task type."""

    def __init__(self, now: float, limits: Mapping[str, RateLimit] = RATE_LIMITS):
        self._buckets = {
            task_type: TokenBucket(limit.rate, limit.capacity, now)
            for task_type, limit in limits.items()
        }

    def try_acquire(self, task_type: str, now: float) -> bool:
        bucket = self._buckets.get(task_type)
        return True if bucket is None else bucket.try_acquire(now)

    def wait_time(self, task_type: str, now: float) -> float:
        bucket = self._buckets.get(task_type)
        return 0.0 if bucket is None else bucket.wait_time(now)
