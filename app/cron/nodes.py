"""The cron AST (abstract syntax tree) and the field definitions.

    "*/15 9-17 * JAN,JUL MON-FRI"  parses to

    CronExpression
      minute       Field(items=(Step(Wildcard(), 15),))
      hour         Field(items=(Range(9, 17),))
      day_of_month Field(items=(Wildcard(),))
      month        Field(items=(Value(1), Value(7)))
      day_of_week  Field(items=(Range(1, 5),))

Names are resolved to numbers by the parser, so the tree holds numbers only.
Each Field can expand itself into the set of values it allows.
"""
from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping, Optional, Union


@dataclass(frozen=True)
class Wildcard:
    """'*': every value of the field."""


@dataclass(frozen=True)
class Value:
    number: int


@dataclass(frozen=True)
class Range:
    """'start-end', both included."""
    start: int
    end: int


@dataclass(frozen=True)
class Step:
    """'base/step': every step-th value of base, starting at its first value.

    A single value as the base ('5/20') means from that value to the end of
    the field, as in Vixie cron: 5/20 in minutes = 5, 25, 45.
    """
    base: Union[Wildcard, Value, Range]
    step: int


Item = Union[Wildcard, Value, Range, Step]


@dataclass(frozen=True)
class FieldSpec:
    name: str
    low: int
    high: int
    names: Optional[Mapping[str, int]] = None


def _names(*names: str, first: int) -> Mapping[str, int]:
    return MappingProxyType({name: first + i for i, name in enumerate(names)})


MONTH_NAMES = _names("JAN", "FEB", "MAR", "APR", "MAY", "JUN",
                     "JUL", "AUG", "SEP", "OCT", "NOV", "DEC", first=1)
DAY_NAMES = _names("SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT", first=0)

MINUTE = FieldSpec("minute", 0, 59)
HOUR = FieldSpec("hour", 0, 23)
DAY_OF_MONTH = FieldSpec("day-of-month", 1, 31)
MONTH = FieldSpec("month", 1, 12, MONTH_NAMES)
DAY_OF_WEEK = FieldSpec("day-of-week", 0, 7, DAY_NAMES)  # 0 and 7 are Sunday
FIELDS = (MINUTE, HOUR, DAY_OF_MONTH, MONTH, DAY_OF_WEEK)


def expand(item: Item, spec: FieldSpec) -> range:
    """The values one item allows (before Sunday 7 -> 0)."""
    if isinstance(item, Wildcard):
        return range(spec.low, spec.high + 1)
    if isinstance(item, Value):
        return range(item.number, item.number + 1)
    if isinstance(item, Range):
        return range(item.start, item.end + 1)
    base = item.base
    if isinstance(base, Value):  # '5/20': from 5 to the end of the field
        base = Range(base.number, spec.high)
    whole = expand(base, spec)
    return range(whole.start, whole.stop, item.step)


@dataclass(frozen=True)
class Field:
    spec: FieldSpec
    items: tuple
    # Vixie cron: a field whose text starts with '*' counts as unrestricted
    # when combining day-of-month and day-of-week (see schedule.py).
    is_star: bool
    text: str
    position: int

    @property
    def values(self) -> frozenset:
        allowed = set()
        for item in self.items:
            allowed.update(expand(item, self.spec))
        if self.spec is DAY_OF_WEEK and 7 in allowed:
            allowed.discard(7)
            allowed.add(0)
        return frozenset(allowed)


@dataclass(frozen=True)
class CronExpression:
    minute: Field
    hour: Field
    day_of_month: Field
    month: Field
    day_of_week: Field
    source: str

    def fields(self) -> tuple:
        return (self.minute, self.hour, self.day_of_month, self.month, self.day_of_week)

    def fields_values(self) -> tuple:
        return tuple(field.values for field in self.fields())
