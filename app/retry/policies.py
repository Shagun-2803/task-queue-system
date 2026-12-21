"""Retry policies per task type.

A task's `task_type` selects one of these policies. The policies are
examples chosen to show *why* different work needs different retries; tune
them for real workloads. The reasoning for each:

default       Same numbers as the original project (3 retries, 1/2/4 s
              ceilings), now with jitter and a cap.
http_request  Calls to external services. Their failures (timeouts, 429/503
              rate limits, short outages) usually last seconds to minutes,
              so wait longer and try more often.
email         Mail servers are often briefly unavailable or greylist new
              senders (a temporary rejection that resolves after a few
              minutes), so start slower.
report        CPU-heavy work. A failure is more likely a bug or bad input
              than a passing glitch, so retry once, quickly, then give up.
"""
from types import MappingProxyType

from app.retry.backoff import RetryPolicy

DEFAULT_TASK_TYPE = "default"

# MappingProxyType makes the registry read-only at runtime.
RETRY_POLICIES = MappingProxyType(
    {
        "default": RetryPolicy(base_delay=1.0, max_delay=60.0, multiplier=2.0, max_retries=3),
        "http_request": RetryPolicy(base_delay=2.0, max_delay=300.0, multiplier=2.0, max_retries=6),
        "email": RetryPolicy(base_delay=30.0, max_delay=600.0, multiplier=2.0, max_retries=5),
        "report": RetryPolicy(base_delay=5.0, max_delay=5.0, multiplier=1.0, max_retries=1),
    }
)


class UnknownTaskType(ValueError):
    """The task type has no retry policy."""


def known_task_types() -> list[str]:
    return sorted(RETRY_POLICIES)


def get_policy(task_type: str) -> RetryPolicy:
    try:
        return RETRY_POLICIES[task_type]
    except KeyError:
        raise UnknownTaskType(
            f"Unknown task type {task_type!r}; expected one of: {', '.join(known_task_types())}"
        ) from None
