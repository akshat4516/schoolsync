import pytest

from app.domain import casting
from tests.casting_examples import EXAMPLES


@pytest.mark.parametrize("type_,format_,value,expected", EXAMPLES)
def test_converts(type_, format_, value, expected):
    assert casting.converts(value, type_, format_) is expected


@pytest.mark.parametrize("raw,empties,expected", [
    (None, (), None), ("", (), None), (" \t\n\u00a0", (), None), (" 42 ", (), "42"),
    ("AB", ("AB",), None), (" AB ", ("AB",), None), ("AB", (" AB ",), None), ("ab", ("AB",), "ab"), ("0", ("AB",), "0"),
])
def test_clean(raw, empties, expected):
    assert casting.clean(raw, empties) == expected


@pytest.mark.parametrize("value,expected", [
    ("000123", True), ("07.5", True), ("-07", True), ("00", True),
    ("0", False), ("0.5", False), ("-5", False), ("10", False), (".05", False),
])
def test_leading_zero(value, expected):
    assert casting.has_leading_zero(value) is expected
