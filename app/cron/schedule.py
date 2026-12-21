"""When does a cron expression fire? matches() and next_after().

Times are minutes in UTC. Aware datetimes are converted to UTC and the
result is aware UTC; naive datetimes are taken as UTC and stay naive.
(Cron in a local time zone has to decide what happens to 02:30 on the
night clocks skip it, or run twice when they repeat it. Working in UTC
avoids both; see docs/cron.md.)
"""
from datetime import MAXYEAR, date, datetime, timedelta, timezone
from typing import Union

from app.cron.nodes import CronExpression
from app.cron.parser import parse

ONE_MINUTE = timedelta(minutes=1)
ONE_HOUR = timedelta(hours=1)
ONE_DAY = timedelta(days=1)
# The Gregorian calendar repeats every 400 years (146097 days, an exact
# number of weeks), so a pattern that does not occur in 400 years never does.
SEARCH_YEARS = 400


class CronSchedule:
    def __init__(self, expression: Union[str, CronExpression]):
        if isinstance(expression, str):
            expression = parse(expression)
        self.expression = expression
        self.minutes = expression.minute.values
        self.hours = expression.hour.values
        self.days = expression.day_of_month.values
        self.months = expression.month.values
        self.weekdays = expression.day_of_week.values
        # Vixie cron's rule: if either day field starts with '*', a day must
        # match both; if both are restricted, either is enough.
        self.day_needs_both = expression.day_of_month.is_star or expression.day_of_week.is_star

    def day_matches(self, day: date) -> bool:
        dom = day.day in self.days
        dow = day.isoweekday() % 7 in self.weekdays  # isoweekday: Mon=1..Sun=7 -> Sun=0
        return (dom and dow) if self.day_needs_both else (dom or dow)

    def matches(self, moment: datetime) -> bool:
        """Does the expression fire in this minute? (Seconds are ignored.)"""
        return (
            moment.minute in self.minutes
            and moment.hour in self.hours
            and moment.month in self.months
            and self.day_matches(moment.date())
        )

    def next_after(self, after: datetime) -> datetime:
        """The first minute strictly after `after` at which the expression fires.

        Field by field, largest first: if the month is wrong, jump to the
        first minute of the next month; if the day is wrong, to the next
        day; if the hour is wrong, to the next hour; then minute by minute.
        Each jump skips only minutes that cannot match, and a jump always
        lands on the first minute of a unit, so nothing is missed. At most
        12 month jumps, 31 day jumps, 24 hour jumps and 60 minute steps
        happen between two matching days.
        """
        aware = after.tzinfo is not None
        moment = after.astimezone(timezone.utc).replace(tzinfo=None) if aware else after
        last_year = moment.year + SEARCH_YEARS
        try:
            moment = moment.replace(second=0, microsecond=0) + ONE_MINUTE
            while moment.year <= last_year:
                if moment.month not in self.months:
                    if (moment.year, moment.month) == (MAXYEAR, 12):
                        break  # datetime cannot go past December 9999
                    moment = _first_of_next_month(moment)
                elif not self.day_matches(moment.date()):
                    moment = datetime.combine(moment.date() + ONE_DAY, datetime.min.time())
                elif moment.hour not in self.hours:
                    moment = moment.replace(minute=0) + ONE_HOUR
                elif moment.minute not in self.minutes:
                    moment += ONE_MINUTE
                else:
                    return moment.replace(tzinfo=timezone.utc) if aware else moment
        except OverflowError:  # a day/hour/minute step past datetime.max
            pass
        # The parser rejects day/month combinations that never occur, so
        # reaching this means the calendar (year 9999) ran out.
        raise ValueError(f"no run of {self.expression.source!r} after {after.isoformat()}")

    def next_runs(self, after: datetime, count: int) -> list[datetime]:
        if count < 1:
            raise ValueError(f"count must be at least 1, got {count}")
        runs = []
        for _ in range(count):
            after = self.next_after(after)
            runs.append(after)
        return runs


def _first_of_next_month(moment: datetime) -> datetime:
    if moment.month == 12:
        return datetime(moment.year + 1, 1, 1)
    return datetime(moment.year, moment.month + 1, 1)
