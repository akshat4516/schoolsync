import pytest

from app.domain.design import Design
from app.errors import InvalidSuggestion


def raw(source="A", meaning="other", type_="text", **extra):
    return {"source_name": source, "meaning": meaning, "type": type_, "can_be_empty": True, "part_of_id": False, **extra}


@pytest.mark.parametrize("columns,message", [
    ([raw("A"), raw("A", "house")], "source_name"),
    ([raw("A"), raw("B")], "meaning"),
    ([raw(type_="date")], "format"),
    ([raw(type_="date", format="YYYY/DD/MM")], "format"),
])
def test_invalid_designs(columns, message):
    with pytest.raises(InvalidSuggestion, match=message):
        Design.from_dicts(columns)


def test_format_is_dropped_when_the_column_is_not_a_date():
    assert Design.from_dicts([raw(format="DD/MM/YYYY")]).columns[0].format is None


def test_overrides_change_only_the_fields_given():
    before = Design.from_dicts([raw("A", confidence=0.9), raw("B", "marks", "integer")])
    after = before.with_overrides([{"source_name": "B", "empty_values": ["AB"]}])
    assert after.columns[0] == before.columns[0]
    assert after.columns[1].empty_values == ("AB",) and after.columns[1].type == "integer"


def test_overrides_are_validated():
    d = Design.from_dicts([raw("A"), raw("B", "marks", "integer")])
    for bad in ({"source_name": "Nope"}, {"source_name": "B", "meaning": "other"}, {"source_name": "B", "type": "date"}):
        with pytest.raises(InvalidSuggestion):
            d.with_overrides([bad])
