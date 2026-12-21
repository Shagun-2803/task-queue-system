"""Unit tests for app/cron/parser.py: tokens -> AST, values, and error messages."""
import pytest

from app.cron.errors import CronSyntaxError
from app.cron.nodes import Range, Step, Value, Wildcard
from app.cron.parser import parse

ALL_MINUTES = frozenset(range(60))


# --- AST shape --------------------------------------------------------------------

def test_ast_of_a_mixed_expression():
    expr = parse("*/15 9-17 * JAN,jul mon-FRI")
    assert expr.minute.items == (Step(Wildcard(), 15),)
    assert expr.hour.items == (Range(9, 17),)
    assert expr.day_of_month.items == (Wildcard(),)
    assert expr.month.items == (Value(1), Value(7))
    assert expr.day_of_week.items == (Range(1, 5),)


def test_list_of_every_item_kind():
    expr = parse("1,2-4,*/30,10-20/5,50/3 * * * *")
    assert expr.minute.items == (
        Value(1),
        Range(2, 4),
        Step(Wildcard(), 30),
        Step(Range(10, 20), 5),
        Step(Value(50), 3),
    )


# --- values -----------------------------------------------------------------------

@pytest.mark.parametrize("field,expected", [
    ("*", ALL_MINUTES),
    ("5", {5}),
    ("0,59", {0, 59}),
    ("10-13", {10, 11, 12, 13}),
    ("*/15", {0, 15, 30, 45}),
    ("10-30/10", {10, 20, 30}),
    ("10-31/10", {10, 20, 30}),
    ("5/20", {5, 25, 45}),              # "5/20" = from 5 to the end, every 20
    ("1,1,1-2", {1, 2}),                # duplicates are harmless
    ("*/100", {0}),                     # a step larger than the range is allowed
])
def test_minute_values(field, expected):
    assert parse(f"{field} * * * *").minute.values == frozenset(expected)


def test_full_ranges_of_every_field():
    expr = parse("* * * * *")
    assert expr.minute.values == ALL_MINUTES
    assert expr.hour.values == frozenset(range(24))
    assert expr.day_of_month.values == frozenset(range(1, 32))
    assert expr.month.values == frozenset(range(1, 13))
    assert expr.day_of_week.values == frozenset(range(7))


@pytest.mark.parametrize("field,expected", [
    ("7", {0}),             # 7 and 0 are both Sunday
    ("SUN", {0}),
    ("5-7", {5, 6, 0}),
])
def test_sunday_is_0_and_7(field, expected):
    assert parse(f"* * * * {field}").day_of_week.values == frozenset(expected)


def test_fri_sun_goes_backwards_because_sun_is_0():
    """As in Vixie cron. Friday to Sunday is written 5-7 (or FRI,SAT,SUN)."""
    with pytest.raises(CronSyntaxError, match="goes backwards"):
        parse("* * * * FRI-SUN")


@pytest.mark.parametrize("names,numbers", [
    ("JAN,FEB,MAR,APR,MAY,JUN,JUL,AUG,SEP,OCT,NOV,DEC", set(range(1, 13))),
    ("jan-mar", {1, 2, 3}),
    ("Jun-Aug/2", {6, 8}),
])
def test_month_names_any_case(names, numbers):
    assert parse(f"* * * {names} *").month.values == frozenset(numbers)


def test_all_day_names():
    expr = parse("* * * * SUN,MON,TUE,WED,THU,FRI,SAT")
    assert expr.day_of_week.values == frozenset(range(7))


@pytest.mark.parametrize("field,is_star", [
    ("*", True),
    ("*/2", True),       # Vixie cron: the field *starts* with '*'
    ("1-31", False),
    ("1,*", False),
    ("5", False),
])
def test_is_star_follows_vixie_cron(field, is_star):
    assert parse(f"* * {field} * *").day_of_month.is_star is is_star


# --- whitespace and macros ----------------------------------------------------------

def test_surrounding_whitespace_and_tabs_between_fields():
    assert parse("  0\t12  * *\t* ").hour.values == {12}


@pytest.mark.parametrize("macro,equivalent", [
    ("@yearly", "0 0 1 1 *"),
    ("@annually", "0 0 1 1 *"),
    ("@monthly", "0 0 1 * *"),
    ("@weekly", "0 0 * * 0"),
    ("@daily", "0 0 * * *"),
    ("@midnight", "0 0 * * *"),
    ("@hourly", "0 * * * *"),
    ("  @DAILY ", "0 0 * * *"),
])
def test_macros(macro, equivalent):
    a, b = parse(macro), parse(equivalent)
    assert a.fields_values() == b.fields_values()
    assert a.source == macro


# --- errors -------------------------------------------------------------------------

ERRORS = [
    # (expression, part of the message, position, length)
    ("", "empty cron expression", 0, 1),
    ("   ", "empty cron expression", 0, 1),
    ("* * * *", "expected 5 fields (minute hour day-of-month month day-of-week), found 4", 7, 1),
    ("* * * * * *", "too many fields: expected 5", 10, 1),
    ("60 * * * *", "minute value 60 is out of range 0-59", 0, 2),
    ("* 24 * * *", "hour value 24 is out of range 0-23", 2, 2),
    ("* * 0 * *", "day-of-month value 0 is out of range 1-31", 4, 1),
    ("* * 32 * *", "day-of-month value 32 is out of range 1-31", 4, 2),
    ("* * * 13 *", "month value 13 is out of range 1-12", 6, 2),
    ("* * * * 8", "day-of-week value 8 is out of range 0-7", 8, 1),
    ("99999999999999999999 * * * *", "out of range 0-59", 0, 20),
    ("5-3 * * * *", "range 5-3 goes backwards", 0, 3),
    ("* * * * FRI-MON", "range FRI-MON goes backwards", 8, 7),
    ("*/0 * * * *", "step must be at least 1", 2, 1),
    ("*/ * * * *", "expected a step number after '/', found space", 2, 1),
    ("*/MON * * * *", "expected a step number after '/', found name", 2, 3),
    ("1, * * * *", "expected a number, a name or '*', found space", 2, 1),
    (",1 * * * *", "expected a number, a name or '*', found ','", 0, 1),
    ("1-* * * * *", "expected a number or a name after '-', found '*'", 2, 1),
    ("*-5 * * * *", "expected ',', a space or the end of the field, found '-'", 1, 1),
    ("1/2/3 * * * *", "expected ',', a space or the end of the field, found '/'", 3, 1),
    ("* * * MON *", "'MON' is not a month name (JAN-DEC)", 6, 3),
    ("* * * * FOO", "'FOO' is not a day-of-week name (SUN-SAT)", 8, 3),
    ("MON * * * *", "minute does not accept names", 0, 3),
    ("@reboot", "@reboot is not supported", 0, 7),
    ("@often", "unknown macro '@often'", 0, 6),
    ("@daily 5", "nothing may follow @daily", 7, 1),
    ("* * ? * *", "unexpected character '?'", 4, 1),
]


@pytest.mark.parametrize("expression,message,position,length", ERRORS)
def test_errors_say_what_and_where(expression, message, position, length):
    with pytest.raises(CronSyntaxError) as excinfo:
        parse(expression)
    error = excinfo.value
    assert message in error.message
    assert (error.position, error.length) == (position, length)


def test_error_shows_a_caret_under_the_problem():
    with pytest.raises(CronSyntaxError) as excinfo:
        parse("* * * * 8")
    assert str(excinfo.value).splitlines() == [
        "day-of-week value 8 is out of range 0-7 at position 8",
        "  * * * * 8",
        "          ^",
    ]


# --- expressions that can never match -----------------------------------------------

@pytest.mark.parametrize("expression,message", [
    ("* * 31 2 *", "day-of-month 31 never occurs in FEB"),
    ("* * 30,31 2 *", "day-of-month 30,31 never occurs in FEB"),
    ("* * 31 4,6,9,11 *", "day-of-month 31 never occurs in APR, JUN, SEP, NOV"),
    ("* * 30 2 */1", "never occurs in FEB"),     # '*'-day-of-week: AND, still never
])
def test_impossible_dates_are_rejected(expression, message):
    with pytest.raises(CronSyntaxError) as excinfo:
        parse(expression)
    assert message in excinfo.value.message
    assert excinfo.value.position == expression.index(expression.split()[2])


@pytest.mark.parametrize("expression", [
    "* * 29 2 *",        # leap years
    "* * 31 2,3 *",      # March has a 31st
    "* * 31 2 MON",      # restricted day-of-week: day-of-month OR day-of-week
])
def test_possible_dates_are_accepted(expression):
    parse(expression)
