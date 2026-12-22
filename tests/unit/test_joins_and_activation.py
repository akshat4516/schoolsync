from decimal import Decimal

import pytest

from app.domain.activation import ColumnTotals, refusal_reasons
from app.domain.joins import JoinCounts, assess


def counts(matched=100, non_empty=100, left_unique=True, right_unique=True, double=False):
    return JoinCounts(100, 100, non_empty, matched, left_unique, right_unique, double)


@pytest.mark.parametrize("left,right,kind", [
    (True, True, "one_to_one"), (False, True, "many_to_one"), (True, False, "one_to_many"), (False, False, "many_to_many")])
def test_kind(left, right, kind):
    assert assess(counts(left_unique=left, right_unique=right))["kind"] == kind


@pytest.mark.parametrize("matched,decision", [(100, "safe"), (95, "safe"), (94, "unsafe"), (0, "unsafe")])
def test_match_rate_limit(matched, decision):
    result = assess(counts(matched))
    assert result["decision"] == decision and result["match_rate"] == matched / 100


def test_double_counting_is_never_safe():
    assert assess(counts(right_unique=False, double=True))["decision"] == "unsafe"


def test_repeats_that_nothing_matches_do_not_double_count():
    assert assess(counts(right_unique=False, double=False))["decision"] == "safe"


def test_nothing_to_match_is_unsafe():
    result = assess(counts(0, 0))
    assert result["match_rate"] == 0 and result["decision"] == "unsafe"


def test_activation_refusals():
    same = ColumnTotals("marks", Decimal(10), Decimal("10.0"), 0)
    swapped_between_students = ColumnTotals("marks", Decimal(10), Decimal(10), 2)
    assert refusal_reasons(0, [same]) == []
    assert len(refusal_reasons(3, [same])) == 1
    assert "2 row(s)" in refusal_reasons(0, [swapped_between_students])[0]
