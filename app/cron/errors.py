"""The one error type of the cron package, with a pointer to the problem."""


class CronSyntaxError(ValueError):
    """An invalid cron expression.

    `position` is the 0-based index in `expression` where the problem is and
    `length` how many characters it covers. str() shows a caret under it:

        minute value 60 is out of range 0-59 at position 0
          60 * * * *
          ^^
    """

    def __init__(self, message: str, expression: str, position: int, length: int = 1):
        self.message = message
        self.expression = expression
        self.position = position
        self.length = max(1, length)
        # Show tabs/newlines as one character each so the caret lines up.
        shown = "".join(c if c.isprintable() else " " for c in expression)
        super().__init__(
            f"{message} at position {position}\n"
            f"  {shown}\n"
            f"  {' ' * position}{'^' * self.length}"
        )
