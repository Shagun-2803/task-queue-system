"""Unit tests for app/cron/schedule.py: matching and computing the next run."""
import random
from datetime import datetime, timedelta, timezone

import pytest

from app.cron.parser import parse
from app.cron.schedule import CronSchedule


def nxt(expression, after):
    return CronSchedule(expression).next_after(after)


D = datetime


# --- basic -------------------------------------------------------------------------

def test_every_minute_rounds_up_to_the_next_whole_minute():
    assert nxt("* * * * *", D(2026, 12, 21, 10, 0, 30)) == D(2026, 12, 21, 10, 1)


def test_the_result_is_strictly_after_the_start():
    assert nxt("0 * * * *", D(2026, 12, 21, 10, 0)) == D(2026, 12, 21, 11, 0)


def test_seconds_and_microseconds_of_the_start_are_ignored():
    assert nxt("5 * * * *", D(2026, 12, 21, 10, 4, 59, 999999)) == D(2026, 12, 21, 10, 5)


@pytest.mark.parametrize("expression,after,expected", [
    ("59 23 31 12 *", D(2026, 1, 1), D(2026, 12, 31, 23, 59)),       # far in the year
    ("0 0 1 1 *", D(2026, 12, 21, 12, 0), D(2027, 1, 1)),            # year rollover
    ("0 0 * * *", D(2026, 12, 31, 23, 59), D(2027, 1, 1)),
    ("30 * * * *", D(2026, 12, 21, 23, 45), D(2026, 12, 22, 0, 30)),  # day rollover
    ("0 0 31 * *", D(2026, 4, 1), D(2026, 5, 31)),                   # skips April 31
    ("0 0 29 2 *", D(2026, 3, 1), D(2028, 2, 29)),                   # next leap year
    ("0 0 29 2 *", D(2096, 3, 1), D(2104, 2, 29)),                   # 2100 is no leap year
    ("*/15 9-17 * * *", D(2026, 12, 21, 17, 50), D(2026, 12, 22, 9, 0)),
    ("0 12 * JUN-AUG *", D(2026, 9, 1), D(2027, 6, 1, 12, 0)),
])
def test_rollovers(expression, after, expected):
    assert nxt(expression, after) == expected


def test_weekdays_only():
    # 2026-12-18 is a Friday, 2026-12-21 a Monday
    assert nxt("30 9 * * MON-FRI", D(2026, 12, 18, 10, 0)) == D(2026, 12, 21, 9, 30)


def test_sunday_as_7():
    # 2026-12-20 is a Sunday
    assert nxt("0 0 * * 7", D(2026, 12, 18)) == D(2026, 12, 20)


# --- day-of-month and day-of-week -------------------------------------------------

def test_both_restricted_means_either_one():
    """Vixie cron: '13 * 5' is the 13th OR any Friday (not Friday the 13th)."""
    schedule = CronSchedule("0 0 13 * FRI")
    runs = schedule.next_runs(D(2026, 11, 1), 6)
    assert [r.date().isoformat() for r in runs] == [
        "2026-11-06", "2026-11-13", "2026-11-20", "2026-11-27", "2026-12-04", "2026-12-11",
    ]
    assert schedule.matches(D(2026, 12, 13))      # a Sunday, but the 13th


def test_a_star_field_means_both_must_match():
    """'*/2' starts with '*', so day-of-month AND day-of-week must match."""
    runs = CronSchedule("0 0 */2 * MON").next_runs(D(2026, 11, 1), 3)
    assert [r.date().isoformat() for r in runs] == ["2026-11-09", "2026-11-23", "2026-12-07"]


def test_rare_but_possible_combination():
    """Feb 29 on a Sunday ('*/7' day-of-week = Sunday, and both must match)."""
    assert nxt("0 0 29 2 */7", D(2026, 1, 1)) == D(2032, 2, 29)


# --- several runs, time zones, limits --------------------------------------------

def test_next_runs():
    runs = CronSchedule("*/20 * * * *").next_runs(D(2026, 12, 21, 10, 5), 4)
    assert runs == [D(2026, 12, 21, 10, 20), D(2026, 12, 21, 10, 40),
                    D(2026, 12, 21, 11, 0), D(2026, 12, 21, 11, 20)]


@pytest.mark.parametrize("count", [0, -1])
def test_next_runs_needs_a_positive_count(count):
    with pytest.raises(ValueError):
        CronSchedule("* * * * *").next_runs(D(2026, 1, 1), count)


def test_aware_datetimes_are_computed_in_utc():
    india = timezone(timedelta(hours=5, minutes=30))
    after = datetime(2026, 12, 21, 9, 0, tzinfo=india)          # = 03:30 UTC
    result = nxt("0 4 * * *", after)
    assert result == datetime(2026, 12, 21, 4, 0, tzinfo=timezone.utc)
    assert result.tzinfo is timezone.utc


def test_naive_datetimes_stay_naive():
    assert nxt("* * * * *", D(2026, 1, 1)).tzinfo is None


def test_no_run_before_the_end_of_the_calendar():
    with pytest.raises(ValueError, match="no run"):
        nxt("0 0 1 1 *", D(9999, 6, 1))


def test_accepts_a_parsed_expression():
    assert CronSchedule(parse("@hourly")).next_after(D(2026, 1, 1, 0, 30)) == D(2026, 1, 1, 1, 0)


# --- property: agrees with a brute-force minute-by-minute search ------------------

def _random_field(rng, low, high, names=()):
    kind = rng.choice(["star", "value", "range", "step", "list", "star"])
    if kind == "star":
        return "*"
    if kind == "value":
        return str(rng.randint(low, high))
    if kind == "range":
        a = rng.randint(low, high)
        return f"{a}-{rng.randint(a, high)}"
    if kind == "step":
        return f"*/{rng.randint(1, max(1, (high - low) // 2))}"
    return ",".join(str(rng.randint(low, high)) for _ in range(rng.randint(2, 4)))


def _random_expression(rng):
    return " ".join([
        _random_field(rng, 0, 59),
        _random_field(rng, 0, 23),
        _random_field(rng, 1, 28),   # every month has day 28: always possible
        _random_field(rng, 1, 12),
        _random_field(rng, 0, 7),
    ])


def test_property_next_run_matches_and_nothing_earlier_does():
    """For random expressions and start times, next_after(t) must:
    - match the expression,
    - be after t,
    - have no matching minute between t and it (checked minute by minute
      for up to two days after t, using the schedule's own matches()).
    """
    rng = random.Random(5)
    for _ in range(250):
        expression = _random_expression(rng)
        schedule = CronSchedule(expression)
        start = D(2026, 1, 1) + timedelta(minutes=rng.randint(0, 3 * 365 * 24 * 60),
                                          seconds=rng.randint(0, 59))
        result = schedule.next_after(start)

        assert result > start, expression
        assert schedule.matches(result), expression
        minute = start.replace(second=0, microsecond=0) + timedelta(minutes=1)
        limit = min(result, minute + timedelta(days=2))
        while minute < limit:
            assert not schedule.matches(minute), (expression, start, minute, result)
            minute += timedelta(minutes=1)


def test_matches_uses_every_field():
    schedule = CronSchedule("30 9 15 6 *")
    assert schedule.matches(D(2026, 6, 15, 9, 30))
    for wrong in [D(2026, 6, 15, 9, 31), D(2026, 6, 15, 10, 30),
                  D(2026, 6, 16, 9, 30), D(2026, 7, 15, 9, 30)]:
        assert not schedule.matches(wrong)


def test_no_run_when_a_minute_step_would_pass_the_end_of_the_calendar():
    with pytest.raises(ValueError, match="no run"):
        nxt("59 23 31 12 *", D(9999, 12, 31, 23, 59))


def test_impossible_expressions_built_without_the_parser_stop_after_400_years():
    """The parser rejects 31 February; a hand-built expression is caught by the
    search limit (the calendar repeats every 400 years) instead of looping."""
    from dataclasses import replace

    impossible = replace(parse("0 0 31 1 *"), month=parse("* * * 2 *").month)
    with pytest.raises(ValueError, match="no run"):
        CronSchedule(impossible).next_after(D(2026, 1, 1))
