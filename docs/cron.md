# Cron expressions: lexer, parser, next run

## What

`app/cron/` reads cron expressions such as `30 9 * * MON-FRI` and computes
when they fire. It's written from scratch with the standard library, in
three stages, like a small compiler:

```
"*/15 9-17 * JAN,JUL MON-FRI"
      │  lexer.py      characters → tokens (each with its position)
      ▼
STAR SLASH NUMBER SPACE NUMBER DASH NUMBER SPACE STAR SPACE NAME COMMA NAME SPACE NAME DASH NAME END
      │  parser.py     tokens → syntax tree (recursive descent), checks
      ▼
CronExpression(minute=Field(Step(Wildcard(), 15)), hour=Field(Range(9, 17)), ...)
      │  schedule.py   tree → sets of allowed values → next run times
      ▼
2027-01-01 09:00, 09:15, ...
```

`GET /api/v1/cron/next?expression=...` previews the next runs (see API.md).
This task is the parser and the calculation. Recurring scheduled tasks
that use them are not built yet.

## The format

`minute hour day-of-month month day-of-week`

| Field | Values | Names |
|---|---|---|
| minute | 0-59 | |
| hour | 0-23 | |
| day-of-month | 1-31 | |
| month | 1-12 | JAN-DEC |
| day-of-week | 0-7 (0 and 7 = Sunday) | SUN-SAT |

| Syntax | Meaning | Example (minutes) |
|---|---|---|
| `*` | every value | 0, 1, …, 59 |
| `5` | one value | 5 |
| `10-13` | range, both ends included | 10, 11, 12, 13 |
| `*/15` | every 15th value | 0, 15, 30, 45 |
| `10-30/10` | every 10th value in the range | 10, 20, 30 |
| `5/20` | from 5 to the end, every 20th (as in Vixie cron) | 5, 25, 45 |
| `1,2-4,*/30` | a list of any of these | 0, 1, 2, 3, 4, 30 |

- Names are case-insensitive.
- Macros: `@yearly` and `@annually` (`0 0 1 1 *`), `@monthly`
  (`0 0 1 * *`), `@weekly` (`0 0 * * 0`), `@daily` and `@midnight`
  (`0 0 * * *`), `@hourly` (`0 * * * *`).
- `@reboot` is rejected with an explanation: it means "at startup", not a
  time.

This is the classic 5-field format of Vixie cron, the cron on most Linux
systems. Extensions from other crons are **not** supported: seconds
fields, `L`, `W`, `#` and `?` (from Quartz).

## Stage 1: the lexer

The lexer reads the text left to right and groups characters into tokens:
- `NUMBER` (a run of digits)
- `NAME` (a run of letters)
- `* , - /`
- `SPACE` (a run of spaces or tabs)
- `END`

Each token keeps the position where it starts. That position is what lets
every later error point at the exact character.

- **Maximal munch:** a token takes as many characters as it can, so `120`
  is one NUMBER, not three.
- **ASCII only:** Python's `str.isdigit()` also accepts characters like
  `٣` (Arabic-Indic three) and `５` (full width), and `int()` would convert
  them. The lexer uses explicit `0-9` and `a-zA-Z` sets instead. A test
  checks this.

## Stage 2: the recursive-descent parser

The grammar, written as rules:

```
expression := SPACE? field (SPACE field){4} SPACE? END
field      := item (',' item)*
item       := ('*' | range) ('/' NUMBER)?
range      := value ('-' value)?
value      := NUMBER | NAME
```

**Recursive descent** means each rule becomes one method, which calls the
methods of the rules it contains. `field()` calls `item()`, which calls
`range()`, which calls `value()`. The code has the same shape as the
grammar, so it can be read rule by rule.

- **One token of lookahead is enough:**
  - After a value, a `-` means a range.
  - After an item, a `/` means a step and a `,` means another item.
  - Anything else ends the item.
- **No backtracking:** the grammar is LL(1), so the parser never has to
  undo a decision.
- **Why not a regular expression?** A regex can say *whether* a string is
  valid, but not *what* is wrong or *where*. It also can't produce the
  tree, and it can't check rules that need meaning: per-field ranges, names
  only in their own field, or ranges that run backwards.

### The syntax tree (AST)

`nodes.py` defines four item types: `Wildcard()`, `Value(n)`, `Range(a, b)`
and `Step(base, n)`. Each `Field` holds a tuple of items, and a
`CronExpression` holds five fields.

Names are resolved while parsing, so the tree contains only numbers.
`Field.values` expands the items into the set of allowed values. Sunday as
7 becomes 0 at this point.

### Errors: what, where, and a caret

```
day-of-week value 8 is out of range 0-7 at position 8
  * * * * 8
          ^
```

Every error has a message, a position and a length. The API returns them
as JSON, with the caret drawing in `pointer`. The parser checks:

- empty input, and the wrong number of fields
- values out of range for their field (each field has its own limits)
- names used in a field that doesn't accept them, and unknown names
- ranges that go backwards, such as `5-3`
  - `FRI-SUN` counts as backwards too, because SUN is 0, as in Vixie cron.
    Write `5-7` instead.
- a step of 0, or a step that isn't a number
- a token where it can't appear (`*-5`, `1/2/3`, `1,`)
- `@reboot`, unknown macros, and anything after a macro
- **dates that never occur,** such as `0 0 30 2 *` (30 February), which
  would otherwise wait forever

  This check only applies when day-of-month alone decides the day. The
  next section explains why.

## Stage 3: matching, and finding the next run

### The day-of-month / day-of-week rule

This is the classic cron surprise. In Vixie cron:
- **If either day field starts with `*`,** a day must match **both**.
- **If both are restricted,** matching **either** is enough.

So `0 0 13 * FRI` runs on the 13th **and** on every Friday, not only on
Friday the 13th. The implementation copies this rule exactly, including the
detail that `*/2` counts as "starts with `*`". Tests cover both cases.

This is also why the "never occurs" check only applies when day-of-week
starts with `*`. A restricted day-of-week is ORed in and always matches
some day.

### `next_after(t)`: a field-by-field search

Start at the next whole minute after *t*. Then repeat:

1. **Month not allowed:** jump to the first minute of the next month.
2. **Day not allowed:** jump to the next midnight.
3. **Hour not allowed:** jump to the next whole hour.
4. **Minute not allowed:** step one minute.
5. **Otherwise:** this is the answer.

**Why it never skips a valid time:** each jump moves past minutes that
share the wrong value. A wrong month means every minute until the next
month is wrong. Each jump also lands on the *first* minute of the next
unit, so the first valid minute can't be skipped.

**Cost:** between two matching days the loop makes at most about 12 month
jumps, 31 day jumps, 24 hour jumps and 60 minute steps. That's around a
hundred iterations, not the 525,600 minutes of a year.

**Two safety nets:**
- **A 400-year search limit.** The Gregorian calendar repeats exactly every
  400 years (146,097 days, a whole number of weeks). A pattern that doesn't
  occur within 400 years never occurs. The parser already rejects such
  expressions, so this only catches hand-built ones; a test builds one.
- **A clear `ValueError` past 31 December 9999,** the last date Python's
  `datetime` can represent. This test found a bug: the very first
  "+1 minute" was outside the overflow guard.

**Rare dates still work.** `0 0 29 2 */7` (29 February on a Sunday) first
happens in 2032. `0 0 29 2 *` skips 2100, which isn't a leap year, and goes
from 2096 to 2104.

### How it's checked

A **property test** generates 250 random expressions and start times. For
each, it checks that the result:
1. matches the expression,
2. is after the start, and
3. has no matching minute before it, verified minute by minute for up to
   two days.

That brute-force scan is slow, but it is obviously correct, which is what
makes it a good reference for the fast algorithm.

As a one-off check I also ran it with 5,000 cases and a 7-day window. That
covered 34 million minutes, with no failure.

`matches()` itself is the definition, and it's tested separately:
- each field on its own,
- the OR rule,
- the AND rule with `*/2`.

## Time zones: UTC only

All calculations are in UTC:
- **Aware datetimes** are converted to UTC, and the result is aware UTC.
- **Naive datetimes** are taken as UTC and stay naive.

The API returns `...Z` strings.

**Why not local time?** With daylight-saving time, some local times don't
exist (02:30 on the night the clocks skip ahead), and some happen twice
(when the clocks go back). A local-time cron has to choose a policy for
both. Real crons differ here, and getting it wrong means jobs that silently
don't run or run twice. Supporting a time zone (with `zoneinfo`) is a
possible extension. For now, "every day at 09:00" means 09:00 UTC.

## Honest limitations

- **No recurring tasks yet.** Nothing creates tasks on a schedule; this
  task only previews runs. A scheduler would:
  - store `(expression, task template, next_run_at)`,
  - have a loop (for example in the dispatcher) create due tasks, and
  - set `next_run_at = next_after(now)`.

  It would also need a policy for runs missed while it was down (skip, or
  catch up).
- **5-field Vixie syntax only:** no seconds field, and none of Quartz's
  `L`, `W`, `#` or `?`.
- **UTC only,** as explained above.
- **Not cross-checked against another cron implementation.** The
  reference is the brute-force scan, plus hand-checked dates. Weekdays and
  leap years were computed with Python's `datetime`.

## Tests

| File | Tests | What |
|---|---|---|
| `unit/test_cron_lexer.py` | 12 | each token kind with positions, runs of blanks, bad characters, non-ASCII digits, caret |
| `unit/test_cron_parser.py` | 71 | tree shape, values per syntax, names, Sunday as 0 and 7, `is_star`, macros, 28 error cases (message, position, length), impossible vs possible dates |
| `unit/test_cron_schedule.py` | 28 | rollovers (year, 31st, leap years, 2100), weekdays, OR vs AND day rule, time zones, limits, property test against a brute-force scan |
| `integration/test_cron_api.py` | 9 | preview, `after` with and without an offset, default "now", error detail, limits |

All of `app/cron/` and `app/api/cron.py` are at 100% branch coverage.
