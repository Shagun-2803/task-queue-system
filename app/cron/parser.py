"""Recursive-descent parser: tokens -> CronExpression (the AST in nodes.py).

Grammar (one method per rule):

    expression := SPACE? field (SPACE field){4} SPACE? END
    field      := item (',' item)*
    item       := ('*' | range) ('/' NUMBER)?
    range      := value ('-' value)?
    value      := NUMBER | NAME

Recursive descent: each rule is a function that looks at the next token
(one token of lookahead is enough for this grammar) and calls the
functions of the rules it is made of. The first unexpected token is
reported with its position.

Checks done while parsing: values in range per field, names valid for the
field, ranges not backwards, steps >= 1, and expressions whose
day-of-month can never occur (e.g. 30 February).
"""
from dataclasses import replace

from app.cron.errors import CronSyntaxError
from app.cron.lexer import Token, TokenKind as K, tokenize
from app.cron.nodes import (
    FIELDS,
    MONTH_NAMES,
    CronExpression,
    Field,
    FieldSpec,
    Range,
    Step,
    Value,
    Wildcard,
)

MACROS = {
    "@yearly": "0 0 1 1 *",
    "@annually": "0 0 1 1 *",
    "@monthly": "0 0 1 * *",
    "@weekly": "0 0 * * 0",
    "@daily": "0 0 * * *",
    "@midnight": "0 0 * * *",
    "@hourly": "0 * * * *",
}

# 29 for February: the day occurs in leap years.
MAX_DAYS = {1: 31, 2: 29, 3: 31, 4: 30, 5: 31, 6: 30, 7: 31, 8: 31, 9: 30, 10: 31, 11: 30, 12: 31}
FIELD_NAMES = " ".join(spec.name for spec in FIELDS)


def parse(expression: str) -> CronExpression:
    """Parse a 5-field cron expression or a macro such as @daily."""
    if expression.strip(" \t").startswith("@"):
        return _parse_macro(expression)
    return _Parser(expression).expression()


def _parse_macro(expression: str) -> CronExpression:
    start = len(expression) - len(expression.lstrip(" \t"))
    word = expression[start:].split()[0]
    if word.lower() == "@reboot":
        raise CronSyntaxError(
            "@reboot is not supported (it means 'at startup', not a time)",
            expression, start, len(word),
        )
    if word.lower() not in MACROS:
        raise CronSyntaxError(f"unknown macro {word!r}", expression, start, len(word))
    rest = expression[start + len(word):]
    if rest.strip(" \t"):
        position = start + len(word) + (len(rest) - len(rest.lstrip(" \t")))
        raise CronSyntaxError(f"nothing may follow {word}", expression, position)
    return replace(_Parser(MACROS[word.lower()]).expression(), source=expression)


class _Parser:
    def __init__(self, expression: str):
        self.text = expression
        self.tokens = tokenize(expression)
        self.index = 0

    # --- helpers ---------------------------------------------------------------
    def peek(self) -> Token:
        return self.tokens[self.index]

    def advance(self) -> Token:
        # Never called on END: every caller checks the token kind first.
        token = self.tokens[self.index]
        self.index += 1
        return token

    def fail(self, message: str, token: Token, length: int = 0):
        raise CronSyntaxError(message, self.text, token.position, length or len(token.text))

    # --- grammar rules ---------------------------------------------------------
    def expression(self) -> CronExpression:
        if self.peek().kind is K.SPACE:
            self.advance()
        if self.peek().kind is K.END:
            raise CronSyntaxError("empty cron expression", self.text, 0)
        fields = []
        for count, spec in enumerate(FIELDS):
            if count > 0:
                if self.peek().kind is K.SPACE:
                    self.advance()
                if self.peek().kind is K.END:
                    self.fail(f"expected 5 fields ({FIELD_NAMES}), found {count}", self.peek())
            fields.append(self.field(spec))
        if self.peek().kind is K.SPACE:
            self.advance()
        if self.peek().kind is not K.END:
            self.fail("too many fields: expected 5", self.peek())
        expression = CronExpression(*fields, source=self.text)
        self.check_possible(expression)
        return expression

    def field(self, spec: FieldSpec) -> Field:
        start = self.peek().position
        items = [self.item(spec)]
        while self.peek().kind is K.COMMA:
            self.advance()
            items.append(self.item(spec))
        after = self.peek()
        if after.kind not in (K.SPACE, K.END):
            self.fail(
                f"expected ',', a space or the end of the field, found {after.kind.value}", after
            )
        text = self.text[start:after.position]
        return Field(spec, tuple(items), text.startswith("*"), text, start)

    def item(self, spec: FieldSpec):
        token = self.peek()
        if token.kind is K.STAR:
            self.advance()
            base = Wildcard()
        elif token.kind in (K.NUMBER, K.NAME):
            base = self.range(spec)
        else:
            self.fail(f"expected a number, a name or '*', found {token.kind.value}", token)
        if self.peek().kind is not K.SLASH:
            return base
        self.advance()
        step = self.peek()
        if step.kind is not K.NUMBER:
            self.fail(f"expected a step number after '/', found {step.kind.value}", step)
        self.advance()
        if int(step.text) < 1:
            self.fail("step must be at least 1", step)
        return Step(base, int(step.text))

    def range(self, spec: FieldSpec):
        first = self.peek()
        start = self.value(spec)
        if self.peek().kind is not K.DASH:
            return Value(start)
        self.advance()
        second = self.peek()
        if second.kind not in (K.NUMBER, K.NAME):
            self.fail(f"expected a number or a name after '-', found {second.kind.value}", second)
        end = self.value(spec)
        if start > end:
            length = second.position + len(second.text) - first.position
            source = self.text[first.position:first.position + length]
            self.fail(f"range {source} goes backwards (start > end)", first, length)
        return Range(start, end)

    def value(self, spec: FieldSpec) -> int:
        token = self.advance()
        if token.kind is K.NUMBER:
            number = int(token.text)
            if not spec.low <= number <= spec.high:
                self.fail(
                    f"{spec.name} value {token.text} is out of range {spec.low}-{spec.high}", token
                )
            return number
        if spec.names is None:
            self.fail(f"{spec.name} does not accept names", token)
        number = spec.names.get(token.text.upper())
        if number is None:
            names = list(spec.names)
            self.fail(f"'{token.text}' is not a {spec.name} name ({names[0]}-{names[-1]})", token)
        return number

    # --- semantic check --------------------------------------------------------
    def check_possible(self, expression: CronExpression) -> None:
        """Reject day-of-month/month combinations that never occur.

        Only needed when day-of-month alone decides the day: it is
        restricted and day-of-week starts with '*' (then both must match;
        see schedule.py). A restricted day-of-week is ORed with
        day-of-month and always matches some day; a '*' day-of-month always
        includes day 1, which every month has.
        """
        dom, dow = expression.day_of_month, expression.day_of_week
        if dom.is_star or not dow.is_star:
            return
        months = sorted(expression.month.values)
        if any(day <= MAX_DAYS[month] for month in months for day in dom.values):
            return
        month_names = {number: name for name, number in MONTH_NAMES.items()}
        raise CronSyntaxError(
            f"never matches: day-of-month {dom.text} never occurs in "
            + ", ".join(month_names[m] for m in months),
            self.text, dom.position, len(dom.text),
        )
