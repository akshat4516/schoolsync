from dataclasses import replace

import pytest

from app.domain.changes import Change, compare
from tests.unit.builders import ID, col, design

MARKS = col()
HOUSE = col("House", "house", "text")
REQUIRED = replace(HOUSE, can_be_empty=False)
BASE = design(ID, MARKS)


@pytest.mark.parametrize("old,new,expected", [
    (None, BASE, Change("first_version")),
    (BASE, BASE, Change(None)),
    (BASE, design(replace(MARKS, confidence=0.1), ID), Change(None)),
    (BASE, design(ID, MARKS, HOUSE), Change("column_added")),
    (design(ID, HOUSE), design(ID), Change("column_removed")),
    (design(ID, REQUIRED), design(ID), Change("column_removed", True)),
    (BASE, design(ID, replace(MARKS, type="decimal")), Change("type_widened")),
    (design(ID, replace(MARKS, type="decimal")), BASE, Change("other", True)),
    (BASE, design(ID, replace(MARKS, source_name="Score")), Change("column_renamed")),
    (design(ID, REQUIRED), design(ID, replace(REQUIRED, source_name="Team")), Change("column_renamed")),
    (BASE, design(ID, replace(MARKS, source_name="Score", type="decimal")), Change("other", True)),
    (BASE, design(ID, replace(MARKS, type="decimal"), HOUSE), Change("other", True)),
    (BASE, design(ID, replace(MARKS, type="decimal", empty_values=("AB",))), Change("other", True)),
    (BASE, design(ID, replace(MARKS, can_be_empty=False)), Change("other", True)),
], ids=["first", "same", "order and confidence", "added", "optional removed", "required removed", "widened", "narrowed",
        "renamed", "required renamed", "renamed and retyped", "widened and added", "widened and new empties", "stricter"])
def test_compare(old, new, expected):
    assert compare(old, new) == expected


def test_order_of_empty_values_does_not_matter():
    a, b = replace(MARKS, empty_values=("AB", "-")), replace(MARKS, empty_values=("-", "AB"))
    assert compare(design(ID, a), design(ID, b)) == Change(None)


def test_id_changes_need_a_person():
    subject = col("Subject", "subject", "text", empty=False, id_=True)
    assert compare(design(ID), design(ID, subject)) == Change("column_added", True)
    assert compare(design(ID, subject), design(replace(ID, part_of_id=False), subject)).needs_person


def test_renaming_an_id_column_keeps_the_id():
    renamed = replace(ID, source_name="Admission")
    assert compare(BASE, design(renamed, MARKS)) == Change("column_renamed")
    assert compare(BASE, design(replace(renamed, part_of_id=False), MARKS)) == Change("column_renamed", True)
