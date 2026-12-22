"""The SQL must give the same answers as app/domain/casting.py."""
from psycopg.sql import SQL, Literal

from app.db import casting_sql
from app.domain import casting
from tests.casting_examples import EXAMPLES


def test_sql_agrees_with_python(conn):
    for type_, format_, value, expected in EXAMPLES:
        query = SQL("SELECT {} AS ok, {} AS zero").format(casting_sql.converts(Literal(value), type_, format_),
                                                          casting_sql.has_leading_zero(Literal(value)))
        row = conn.execute(query).fetchone()
        assert row["ok"] is expected, (type_, format_, value)
        assert row["zero"] is casting.has_leading_zero(value), value


def test_every_convertible_example_converts(conn):
    for type_, format_, value, expected in EXAMPLES:
        if expected:
            conn.execute(SQL("SELECT {}").format(casting_sql.convert(Literal(value), type_, format_)))


def test_numbers_too_long_for_postgres_are_refused_not_an_error(conn):
    value = Literal("9" * 140_000)
    assert conn.execute(SQL("SELECT {} AS ok").format(casting_sql.converts(value, "integer"))).fetchone()["ok"] is False


def test_whitespace_is_trimmed_the_same_way(conn):
    raw = f"{casting.WHITESPACE}x y{casting.WHITESPACE}"
    assert conn.execute("SELECT btrim(%s, %s) AS v", (raw, casting.WHITESPACE)).fetchone()["v"] == raw.strip() == "x y"
