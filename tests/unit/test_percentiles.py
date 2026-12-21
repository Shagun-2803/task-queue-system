"""Unit tests for app/metrics/percentiles.py (written by hand, no numpy/statistics)."""
import random
import statistics

import pytest

from app.metrics.percentiles import percentile, summarize


def test_median_of_an_odd_count_is_the_middle_value():
    assert percentile([3, 1, 2], 50) == 2


def test_median_of_an_even_count_is_halfway_between_the_middle_two():
    assert percentile([1, 2, 3, 4], 50) == 2.5


def test_worked_example_p95_of_1_to_20():
    # rank = 0.95 * (20 - 1) = 18.05 -> between the 19th (19) and 20th (20) value
    assert percentile(list(range(1, 21)), 95) == pytest.approx(19.05)


def test_ends_are_min_and_max():
    data = [7, 3, 9, 1]
    assert percentile(data, 0) == 1
    assert percentile(data, 100) == 9


def test_single_value():
    assert percentile([42.0], 95) == 42.0


def test_input_is_not_modified():
    data = [3, 1, 2]
    percentile(data, 50)
    assert data == [3, 1, 2]


def test_empty_input_has_no_percentile():
    assert percentile([], 50) is None


@pytest.mark.parametrize("p", [-1, 100.5, float("nan")])
def test_p_must_be_between_0_and_100(p):
    with pytest.raises(ValueError):
        percentile([1, 2, 3], p)


def test_property_agrees_with_the_standard_library_definition():
    """statistics.quantiles(method='inclusive') uses the same linear
    interpolation; it is only the reference here, not used by the app."""
    rng = random.Random(6)
    for _ in range(200):
        data = [rng.uniform(0, 100) for _ in range(rng.randint(2, 300))]
        reference = statistics.quantiles(data, n=100, method="inclusive")
        for p in range(1, 100):
            assert percentile(data, p) == pytest.approx(reference[p - 1])


def test_property_percentiles_never_decrease_with_p():
    rng = random.Random(7)
    data = [rng.expovariate(1) for _ in range(500)]
    values = [percentile(data, p) for p in range(101)]
    assert values == sorted(values)


def test_summarize():
    assert summarize([4, 1, 3, 2]) == {"count": 4, "p50": 2.5, "p95": pytest.approx(3.85), "max": 4}


def test_summarize_empty():
    assert summarize([]) == {"count": 0, "p50": None, "p95": None, "max": None}
