"""Lexer: turns a cron expression into a list of tokens.

Each token remembers where it starts, so the parser can point at the exact
character of a mistake. Only ASCII is accepted: str.isdigit() would also
accept e.g. Arabic-Indic or full-width digits, which int() then converts.
"""
from dataclasses import dataclass
from enum import Enum

from app.cron.errors import CronSyntaxError

DIGITS = frozenset("0123456789")
LETTERS = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ")
BLANKS = frozenset(" \t")
SINGLE = {"*": "STAR", ",": "COMMA", "-": "DASH", "/": "SLASH"}


class TokenKind(Enum):
    NUMBER = "number"
    NAME = "name"
    STAR = "'*'"
    COMMA = "','"
    DASH = "'-'"
    SLASH = "'/'"
    SPACE = "space"
    END = "end of expression"


@dataclass(frozen=True)
class Token:
    kind: TokenKind
    text: str
    position: int


def tokenize(expression: str) -> list[Token]:
    """Tokens of `expression`, always ending with an END token."""
    tokens = []
    i, n = 0, len(expression)
    while i < n:
        char = expression[i]
        if char in BLANKS or char in DIGITS or char in LETTERS:
            group = BLANKS if char in BLANKS else DIGITS if char in DIGITS else LETTERS
            kind = (TokenKind.SPACE if char in BLANKS
                    else TokenKind.NUMBER if char in DIGITS else TokenKind.NAME)
            start = i
            while i < n and expression[i] in group:  # maximal munch
                i += 1
            tokens.append(Token(kind, expression[start:i], start))
        elif char in SINGLE:
            tokens.append(Token(TokenKind[SINGLE[char]], char, i))
            i += 1
        else:
            raise CronSyntaxError(f"unexpected character {char!r}", expression, i)
    tokens.append(Token(TokenKind.END, "", n))
    return tokens
