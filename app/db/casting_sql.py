"""The rules in app/domain/casting.py, as SQL over a trimmed text expression.

Patterns are our own constants, so they go in as literals. Nothing from a school's file appears here.
"""
from psycopg.sql import SQL, Composable, Literal

from app.domain.casting import DATE_FORMATS, DECIMAL, FALSE_WORDS, INTEGER, LEADING_ZERO, TRUE_WORDS

SQL_TYPES = {"text": SQL("text"), "integer": SQL("numeric"), "decimal": SQL("numeric"),
             "date": SQL("date"), "boolean": SQL("boolean")}


def matches(value: Composable, pattern: str) -> Composable:
    return SQL("({} ~ {})").format(value, Literal(f"^({pattern})$"))


def _iso_date(value: Composable, format_: str) -> Composable:
    f = DATE_FORMATS[format_]
    if f.named_month:
        return value  # 05-Jul-2026 has only one reading, whatever the server's DateStyle
    return SQL("(substr({v}, {y}, 4) || '-' || substr({v}, {m}, 2) || '-' || substr({v}, {d}, 2))").format(
        v=value, y=Literal(f.year), m=Literal(f.month), d=Literal(f.day))


def _words(words: tuple[str, ...]) -> Composable:
    return SQL(", ").join(Literal(w) for w in words)


def converts(value: Composable, type_: str, format_: str | None = None) -> Composable:
    """True when the value can be converted. pg_input_is_valid (PostgreSQL 16) tests without raising."""
    if type_ in ("integer", "decimal"):
        # The second test refuses numbers too long for PostgreSQL to hold.
        return SQL("CASE WHEN {} THEN pg_input_is_valid({}, 'numeric') ELSE false END").format(
            matches(value, INTEGER if type_ == "integer" else DECIMAL), value)
    if type_ == "boolean":
        return SQL("(lower({}) IN ({}))").format(value, _words(TRUE_WORDS + FALSE_WORDS))
    if type_ == "date":
        return SQL("CASE WHEN {} THEN pg_input_is_valid({}, 'date') ELSE false END").format(
            matches(value, DATE_FORMATS[format_].pattern), _iso_date(value, format_))
    return SQL("true")


def convert(value: Composable, type_: str, format_: str | None = None) -> Composable:
    """The typed value. Only for values that pass `converts`."""
    if type_ == "boolean":
        return SQL("(lower({}) IN ({}))").format(value, _words(TRUE_WORDS))
    if type_ == "date":
        value = _iso_date(value, format_)
    return SQL("({})::{}").format(value, SQL_TYPES[type_])


def has_leading_zero(value: Composable) -> Composable:
    return matches(value, LEADING_ZERO)
