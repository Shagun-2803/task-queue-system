"""Unit tests for app/cron/lexer.py: characters -> tokens, each with its position."""
import pytest

from app.cron.errors import CronSyntaxError
from app.cron.lexer import Token, TokenKind as K, tokenize


def kinds(text):
    return [t.kind for t in tokenize(text)]


def test_every_token_kind_with_text_and_position():
    assert tokenize("*/5 1-3,MON") == [
        Token(K.STAR, "*", 0),
        Token(K.SLASH, "/", 1),
        Token(K.NUMBER, "5", 2),
        Token(K.SPACE, " ", 3),
        Token(K.NUMBER, "1", 4),
        Token(K.DASH, "-", 5),
        Token(K.NUMBER, "3", 6),
        Token(K.COMMA, ",", 7),
        Token(K.NAME, "MON", 8),
        Token(K.END, "", 11),
    ]


def test_a_run_of_spaces_and_tabs_is_one_space_token():
    assert tokenize("1 \t  2") == [
        Token(K.NUMBER, "1", 0),
        Token(K.SPACE, " \t  ", 1),
        Token(K.NUMBER, "2", 5),
        Token(K.END, "", 6),
    ]


def test_multi_digit_numbers_and_names_are_single_tokens():
    assert tokenize("120jan") == [
        Token(K.NUMBER, "120", 0),
        Token(K.NAME, "jan", 3),
        Token(K.END, "", 6),
    ]


def test_empty_input_is_just_end():
    assert tokenize("") == [Token(K.END, "", 0)]


@pytest.mark.parametrize("text,pos,char", [
    ("#", 0, "#"),
    ("1 ? 3", 2, "?"),
    ("*/5 1;2", 5, ";"),
    ("1\n2", 1, "\n"),
])
def test_unexpected_characters_are_reported_with_their_position(text, pos, char):
    with pytest.raises(CronSyntaxError) as excinfo:
        tokenize(text)
    assert excinfo.value.position == pos
    assert repr(char) in excinfo.value.message


@pytest.mark.parametrize("text", ["\u0663", "\uff15", "é"])
def test_only_ascii_digits_and_letters_are_accepted(text):
    """str.isdigit()/isalpha() accept Arabic-Indic and full-width digits, é..."""
    with pytest.raises(CronSyntaxError):
        tokenize(text)


def test_error_message_points_at_the_character():
    with pytest.raises(CronSyntaxError) as excinfo:
        tokenize("1 2 ? 4 5")
    assert str(excinfo.value).splitlines()[1:] == [
        "  1 2 ? 4 5",
        "      ^",
    ]
