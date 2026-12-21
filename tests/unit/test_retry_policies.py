"""The per-task-type policy registry in app/retry/policies.py."""
import re

import pytest

from app.retry.backoff import RetryPolicy, backoff_ceiling, worst_case_total_delay
from app.retry.policies import (
    DEFAULT_TASK_TYPE,
    RETRY_POLICIES,
    UnknownTaskType,
    get_policy,
    known_task_types,
)


def test_default_type_exists_and_matches_original_behaviour():
    # The original project retried 3 times, waiting 1, 2, 4 s; the default
    # policy keeps those numbers as the *ceilings* (jitter picks below them).
    policy = get_policy(DEFAULT_TASK_TYPE)
    assert policy.max_retries == 3
    assert [backoff_ceiling(n, policy) for n in (1, 2, 3)] == [1.0, 2.0, 4.0]


def test_every_type_has_a_valid_policy():
    assert RETRY_POLICIES  # not empty
    for name, policy in RETRY_POLICIES.items():
        assert isinstance(policy, RetryPolicy)
        assert re.fullmatch(r"[a-z][a-z0-9_]{0,49}", name), name


def test_known_task_types_is_sorted_and_complete():
    assert known_task_types() == sorted(RETRY_POLICIES)


def test_unknown_type_raises_with_the_valid_choices():
    with pytest.raises(UnknownTaskType) as excinfo:
        get_policy("emial")
    message = str(excinfo.value)
    assert "emial" in message
    assert DEFAULT_TASK_TYPE in message


def test_registry_cannot_be_changed_at_runtime():
    with pytest.raises(TypeError):
        RETRY_POLICIES["default"] = RetryPolicy(base_delay=1, max_delay=1)


# --- worst-case total waiting time -------------------------------------------

def test_worst_case_total_delay_sums_the_ceilings():
    policy = RetryPolicy(base_delay=1, max_delay=5, multiplier=2, max_retries=4)
    # ceilings 1, 2, 4, 5 (capped)
    assert worst_case_total_delay(policy) == 12.0


def test_worst_case_total_delay_with_zero_retries():
    policy = RetryPolicy(base_delay=1, max_delay=5, max_retries=0)
    assert worst_case_total_delay(policy) == 0.0


def test_every_policy_gives_up_within_an_hour():
    """A sanity bound: no example policy keeps a task waiting for more than
    an hour in total before it is marked failed."""
    for name, policy in RETRY_POLICIES.items():
        assert worst_case_total_delay(policy) <= 3600, name
