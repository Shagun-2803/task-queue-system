"""Percentiles by linear interpolation, written by hand.

Definition (the common one: numpy's default, Excel's PERCENTILE.INC,
Python's statistics.quantiles(method="inclusive")):

    sort the n values: v[0] <= v[1] <= ... <= v[n-1]
    rank = p/100 * (n - 1)              (a position between 0 and n-1)
    lo = floor(rank), frac = rank - lo
    percentile = v[lo] + frac * (v[lo+1] - v[lo])

So p0 is the minimum, p100 the maximum, p50 the median; between two
values the result is on the straight line between them. Example: p95 of
1..20 has rank 0.95 * 19 = 18.05, so 5 % of the way from v[18]=19 to
v[19]=20: 19.05.

Cost: one sort, O(n log n). Fine for the metrics window (a few thousand
values); a streaming estimator (e.g. a t-digest) would be needed for
unbounded data.
"""
import math
from typing import Optional, Sequence


def percentile(values: Sequence[float], p: float) -> Optional[float]:
    """The p-th percentile (0 <= p <= 100) of `values`, or None if empty."""
    if not 0 <= p <= 100:  # also rejects NaN: every comparison with NaN is False
        raise ValueError(f"p must be between 0 and 100, got {p}")
    if not values:
        return None
    ordered = sorted(values)  # a copy: the caller's list is not changed
    rank = p / 100 * (len(ordered) - 1)
    lo = math.floor(rank)
    if lo == len(ordered) - 1:  # p == 100 (or a single value)
        return ordered[lo]
    frac = rank - lo
    return ordered[lo] + frac * (ordered[lo + 1] - ordered[lo])


def summarize(values: Sequence[float]) -> dict:
    """count, p50, p95 and max of `values` (None for an empty list)."""
    return {
        "count": len(values),
        "p50": percentile(values, 50),
        "p95": percentile(values, 95),
        "max": max(values) if values else None,
    }
