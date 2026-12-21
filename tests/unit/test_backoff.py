"""Unit tests for the pure backoff math in app/retry/backoff.py.

No database, no Celery: the functions only take numbers (and a random
source) and return numbers, so they can be tested exhaustively and fast.

"Property-style" tests below draw many random policies and retry numbers
from a *seeded* random generator, so a failure is reproducible. (A library
such as Hypothesis would also shrink a failing case to a minimal one; here
the stdlib is enough because the properties are simple.)
"""
import math
import random

import pytest

from app.retry.backoff import RetryPolicy, backoff_ceiling, full_jitter_delay

POLICY = RetryPolicy(base_delay=1.0, max_delay=60.0, multiplier=2.0)


# --- the ceiling: plain capped exponential growth ---------------------------

@pytest.mark.parametrize(
    "retry_number, expected",
    [(1, 1.0), (2, 2.0), (3, 4.0), (4, 8.0), (5, 16.0), (6, 32.0), (7, 60.0), (8, 60.0)],
)
def test_ceiling_doubles_until_the_cap(retry_number, expected):
    assert backoff_ceiling(retry_number, POLICY) == expected


def test_ceiling_with_other_multiplier():
    policy = RetryPolicy(base_delay=0.5, max_delay=100.0, multiplier=3.0)
    assert [backoff_ceiling(n, policy) for n in (1, 2, 3, 4)] == [0.5, 1.5, 4.5, 13.5]


def test_multiplier_one_is_constant_backoff():
    policy = RetryPolicy(base_delay=5.0, max_delay=5.0, multiplier=1.0)
    assert {backoff_ceiling(n, policy) for n in range(1, 50)} == {5.0}


def test_huge_retry_number_hits_the_cap_without_overflow():
    # 2.0 ** 100_000 does not fit in a float; must not raise OverflowError.
    assert backoff_ceiling(100_000, POLICY) == 60.0


@pytest.mark.parametrize("bad", [0, -1])
def test_retry_number_starts_at_one(bad):
    with pytest.raises(ValueError):
        backoff_ceiling(bad, POLICY)


# --- full jitter: uniform between 0 and the ceiling --------------------------

def test_jitter_uses_the_random_source():
    assert full_jitter_delay(3, POLICY, rand=lambda: 0.0) == 0.0
    assert full_jitter_delay(3, POLICY, rand=lambda: 0.5) == 2.0
    assert full_jitter_delay(3, POLICY, rand=lambda: 0.75) == 3.0


def test_jitter_is_reproducible_with_a_seed():
    a = random.Random(42)
    b = random.Random(42)
    assert [full_jitter_delay(n, POLICY, a.random) for n in range(1, 10)] == \
           [full_jitter_delay(n, POLICY, b.random) for n in range(1, 10)]


def test_jitter_rejects_a_random_source_outside_unit_interval():
    with pytest.raises(ValueError):
        full_jitter_delay(1, POLICY, rand=lambda: 1.0)
    with pytest.raises(ValueError):
        full_jitter_delay(1, POLICY, rand=lambda: -0.1)


# --- properties over many random policies ------------------------------------

def _random_policy(rng: random.Random) -> RetryPolicy:
    base = rng.uniform(0.001, 10.0)
    return RetryPolicy(
        base_delay=base,
        max_delay=base * rng.uniform(1.0, 1000.0),
        multiplier=rng.uniform(1.0, 4.0),
        max_retries=rng.randint(0, 10),
    )


def test_property_delay_is_never_negative_and_never_above_the_cap():
    rng = random.Random(1234)
    for _ in range(20_000):
        policy = _random_policy(rng)
        n = rng.randint(1, 2_000)
        delay = full_jitter_delay(n, policy, rng.random)
        assert 0.0 <= delay <= policy.max_delay
        assert delay <= backoff_ceiling(n, policy)


def test_property_ceiling_never_decreases():
    rng = random.Random(99)
    for _ in range(500):
        policy = _random_policy(rng)
        ceilings = [backoff_ceiling(n, policy) for n in range(1, 60)]
        assert ceilings == sorted(ceilings)
        assert ceilings[-1] <= policy.max_delay


def test_property_delays_grow_on_average_until_the_cap():
    """The mean of U(0, c) is c/2, so average delay should double per retry
    (multiplier 2) until the cap, then stay at max_delay/2.

    Tolerance: the standard deviation of U(0, c) is c/sqrt(12), so the mean
    of N samples has standard error c/sqrt(12 N). With N = 20 000 that is
    about 0.002 c; we allow 0.01 c, i.e. about 5 standard errors, so this
    test does not flake (and the seed makes it deterministic anyway).
    """
    rng = random.Random(7)
    samples = 20_000
    means = []
    for n in range(1, 10):
        total = sum(full_jitter_delay(n, POLICY, rng.random) for _ in range(samples))
        means.append(total / samples)

    for n, mean in enumerate(means, start=1):
        ceiling = backoff_ceiling(n, POLICY)
        assert math.isclose(mean, ceiling / 2, abs_tol=0.01 * ceiling)

    growing = means[:6]   # retries 1..6: ceilings 1, 2, 4, 8, 16, 32
    assert all(later > earlier for earlier, later in zip(growing, growing[1:]))


def test_property_jitter_is_spread_over_the_whole_range():
    """Roughly uniform: each tenth of [0, ceiling) gets about 10 % of samples."""
    rng = random.Random(3)
    ceiling = backoff_ceiling(5, POLICY)
    buckets = [0] * 10
    for _ in range(50_000):
        buckets[int(full_jitter_delay(5, POLICY, rng.random) / ceiling * 10)] += 1
    assert all(4_500 <= count <= 5_500 for count in buckets)


# --- policy validation -------------------------------------------------------

@pytest.mark.parametrize(
    "kwargs",
    [
        dict(base_delay=0, max_delay=10),           # base must be > 0
        dict(base_delay=-1, max_delay=10),
        dict(base_delay=10, max_delay=5),           # cap below base
        dict(base_delay=1, max_delay=10, multiplier=0.5),  # would shrink
        dict(base_delay=1, max_delay=10, max_retries=-1),
        dict(base_delay=1, max_delay=10, max_retries=11),  # API allows 0..10
        dict(base_delay=float("inf"), max_delay=float("inf")),
        dict(base_delay=float("nan"), max_delay=10),
    ],
)
def test_invalid_policies_are_rejected(kwargs):
    with pytest.raises(ValueError):
        RetryPolicy(**kwargs)


def test_policy_is_immutable():
    with pytest.raises(AttributeError):
        POLICY.max_delay = 1.0
