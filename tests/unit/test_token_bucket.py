"""Unit tests for app/scheduling/token_bucket.py and app/scheduling/rate_limits.py.

Time is passed in explicitly (`now`), so tests control the clock exactly.
"""
import math
import random

import pytest

from app.scheduling.rate_limits import RATE_LIMITS, RateLimiter
from app.scheduling.token_bucket import TokenBucket


def test_starts_full_and_allows_a_burst_up_to_capacity():
    bucket = TokenBucket(rate=1.0, capacity=3, now=0.0)

    assert [bucket.try_acquire(now=0.0) for _ in range(4)] == [True, True, True, False]


def test_refills_at_the_rate():
    bucket = TokenBucket(rate=2.0, capacity=2, now=0.0)
    bucket.try_acquire(0.0)
    bucket.try_acquire(0.0)

    assert not bucket.try_acquire(0.25)   # 0.5 token
    assert bucket.try_acquire(0.5)        # 1 token (0.5 s * 2/s)
    assert not bucket.try_acquire(0.5)


def test_exact_refill_boundary_is_not_lost_to_float_rounding():
    # 0.1 s at 10/s is 1 token, though 0.1 * 10 in floating point may be 0.9999...
    bucket = TokenBucket(rate=10.0, capacity=1, now=0.0)
    bucket.try_acquire(0.0)
    t = 0.0
    for _ in range(100):
        t += 0.1
        assert bucket.try_acquire(t), t


def test_never_fills_above_capacity():
    bucket = TokenBucket(rate=100.0, capacity=5, now=0.0)
    assert bucket.available(now=1_000.0) == 5


def test_wait_time_says_when_a_token_will_be_available():
    bucket = TokenBucket(rate=4.0, capacity=1, now=0.0)
    assert bucket.wait_time(now=0.0) == 0.0
    bucket.try_acquire(0.0)
    assert math.isclose(bucket.wait_time(now=0.0), 0.25)
    assert math.isclose(bucket.wait_time(now=0.1), 0.15)


def test_multiple_tokens_per_request():
    bucket = TokenBucket(rate=1.0, capacity=5, now=0.0)
    assert bucket.try_acquire(0.0, tokens=3)
    assert not bucket.try_acquire(0.0, tokens=3)  # only 2 left; nothing taken
    assert bucket.try_acquire(0.0, tokens=2)


def test_clock_going_backwards_does_not_remove_or_add_tokens():
    bucket = TokenBucket(rate=1.0, capacity=2, now=10.0)
    bucket.try_acquire(10.0)
    assert bucket.available(now=5.0) == 1   # earlier timestamp: no refill
    assert bucket.available(now=10.5) == 1.5


@pytest.mark.parametrize(
    "kwargs",
    [
        dict(rate=0, capacity=1),
        dict(rate=-1, capacity=1),
        dict(rate=math.inf, capacity=1),
        dict(rate=1, capacity=0.5),     # could never grant a single token
        dict(rate=1, capacity=math.nan),
    ],
)
def test_invalid_buckets(kwargs):
    with pytest.raises(ValueError):
        TokenBucket(now=0.0, **kwargs)


@pytest.mark.parametrize("tokens", [0, -1, 6])
def test_invalid_token_requests(tokens):
    bucket = TokenBucket(rate=1.0, capacity=5, now=0.0)
    with pytest.raises(ValueError):
        bucket.try_acquire(0.0, tokens=tokens)


# --- properties ------------------------------------------------------------------

def test_property_any_window_allows_at_most_capacity_plus_rate_times_length():
    """The defining guarantee of a token bucket."""
    rng = random.Random(8)
    for _ in range(200):
        rate = rng.uniform(0.5, 20)
        capacity = rng.randint(1, 20)
        bucket = TokenBucket(rate=rate, capacity=capacity, now=0.0)
        times = sorted(rng.uniform(0, 10) for _ in range(rng.randint(1, 300)))
        granted = [t for t in times if bucket.try_acquire(t)]

        for _ in range(50):
            a, b = sorted(rng.uniform(0, 10) for _ in range(2))
            in_window = sum(1 for t in granted if a <= t <= b)
            assert in_window <= capacity + rate * (b - a) + 1e-9


def test_property_tokens_stay_between_zero_and_capacity():
    rng = random.Random(9)
    bucket = TokenBucket(rate=3.0, capacity=4, now=0.0)
    t = 0.0
    for _ in range(5_000):
        t += rng.expovariate(5.0)
        bucket.try_acquire(t, tokens=rng.choice([1, 2]))
        assert 0.0 <= bucket.available(t) <= 4.0


def test_property_saturated_bucket_grants_about_the_rate():
    """Requests far faster than the rate: over T seconds about capacity + rate*T pass."""
    bucket = TokenBucket(rate=5.0, capacity=10, now=0.0)
    granted = sum(bucket.try_acquire(i * 0.01) for i in range(10_001))  # 100 s, 100 req/s
    assert 10 + 5 * 100 - 1 <= granted <= 10 + 5 * 100 + 1


# --- per-task-type limits --------------------------------------------------------

def test_types_without_a_limit_are_never_limited():
    limiter = RateLimiter(now=0.0)
    assert "default" not in RATE_LIMITS
    assert all(limiter.try_acquire("default", now=0.0) for _ in range(10_000))


def test_each_limited_type_has_its_own_bucket():
    limiter = RateLimiter(now=0.0)
    email = RATE_LIMITS["email"]

    granted = sum(limiter.try_acquire("email", now=0.0) for _ in range(100))

    assert granted == email.capacity
    assert limiter.try_acquire("http_request", now=0.0)  # unaffected by email's bucket


def test_limiter_wait_time():
    limiter = RateLimiter(now=0.0)
    assert limiter.wait_time("default", now=0.0) == 0.0
    while limiter.try_acquire("email", now=0.0):
        pass
    assert math.isclose(limiter.wait_time("email", now=0.0), 1 / RATE_LIMITS["email"].rate)


def test_limiter_accepts_custom_limits():
    from app.scheduling.rate_limits import RateLimit

    limiter = RateLimiter(now=0.0, limits={"x": RateLimit(rate=1, capacity=1)})
    assert limiter.try_acquire("x", 0.0)
    assert not limiter.try_acquire("x", 0.0)
    assert limiter.try_acquire("email", 0.0)  # not in the custom limits: unlimited
