import pytest

from app.domain.changes import Change
from app.domain.checks import ColumnCounts, RowRef, Tally, within_cast_limit
from app.domain.decisions import blocks_approval, decide
from tests.unit.builders import ID, col, failing, run_checks

SAFE = Change("column_added")


@pytest.mark.parametrize("failed,checked,ok", [
    (0, 0, True), (1, 1000, True), (2, 1000, False), (1, 999, False), (125, 250_000, True), (251, 250_000, False)])
def test_cast_limit_is_one_in_a_thousand(failed, checked, ok):
    assert within_cast_limit(failed, checked) is ok


def test_clean_design_is_approved():
    results = run_checks([ID, col()])
    assert failing(results) == set() and decide(results, SAFE) == "approved"


def test_too_many_bad_values_needs_a_person_and_reports_numbers():
    rows = tuple(RowRef("a.csv", n) for n in (3, 9))
    results = run_checks([ID, col()], {"Marks": ColumnCounts(True, 1000, cannot_convert=Tally(8, rows))})
    cast = next(r for r in results if (r.check, r.column) == ("type_cast", "Marks"))
    assert (cast.passed, cast.checked, cast.failed, cast.failure_rate) == (False, 1000, 8, 0.008)
    assert cast.sample_rows == [{"source_file": "a.csv", "source_row": 3}, {"source_file": "a.csv", "source_row": 9}]
    assert decide(results, SAFE) == "needs_review"


def test_failures_under_the_limit_are_still_reported():
    results = run_checks([ID, col()], {"Marks": ColumnCounts(True, 1000, cannot_convert=Tally(1))})
    cast = next(r for r in results if (r.check, r.column) == ("type_cast", "Marks"))
    assert cast.passed and cast.failed == 1


def test_leading_zeros_fail_numbers_but_are_not_checked_on_text():
    zeros = ColumnCounts(True, 1000, leading_zeros=Tally(1))
    assert failing(run_checks([ID, col()], {"Marks": zeros})) == {("leading_zeros", "Marks")}
    assert "leading_zeros" not in {r.check for r in run_checks([ID]) if r.column == "Roll"}


@pytest.mark.parametrize("bad,ambiguous,passes", [
    (0, 1000, False),   # nothing settles the order
    (0, 999, True),     # one date does
    (100, 900, False),  # values that don't convert are left out
    (1000, 0, True),    # nothing converts, so type_cast is the check that fails
])
def test_ambiguous_dates(bad, ambiguous, passes):
    c = col("D", "date", "date", format="DD/MM/YYYY")
    counts = ColumnCounts(True, 1000, cannot_convert=Tally(bad), ambiguous_dates=Tally(ambiguous))
    results = run_checks([ID, c], {"D": counts})
    amb = next(r for r in results if r.check == "date_ambiguous")
    assert amb.passed is passes and amb.checked == 1000 - bad


@pytest.mark.parametrize("fmt", ["YYYY-MM-DD", "DD-Mon-YYYY"])
def test_formats_with_one_reading_have_no_ambiguity_check(fmt):
    assert "date_ambiguous" not in {r.check for r in run_checks([ID, col("D", "date", "date", format=fmt)])}


def test_empty_values_only_matter_when_not_allowed():
    counts = {"Marks": ColumnCounts(True, 990, empty=Tally(10))}
    assert failing(run_checks([ID, col(empty=False)], counts)) == {("not_empty", "Marks")}
    assert failing(run_checks([ID, col(empty=True)], counts)) == set()


def test_id_checks():
    assert failing(run_checks([ID], repeated_ids=Tally(1))) == {("id_unique", None)}
    results = run_checks([ID], empty_ids=Tally(4))
    assert failing(results) == {("id_not_empty", None)}
    assert next(r for r in results if r.check == "id_unique").checked == 996


def test_no_id_reports_only_id_present():
    results = run_checks([col()])
    assert failing(results) == {("id_present", None)}
    assert not {"id_unique", "id_not_empty"} & {r.check for r in results}


def test_no_values_is_not_a_division_error():
    results = run_checks([ID, col()], {"Marks": ColumnCounts(True, 0, empty=Tally(1000))})
    assert next(r for r in results if r.check == "type_cast").failure_rate == 0


def test_missing_column_is_rejected_even_with_other_failures():
    results = run_checks([ID, col()], {"Marks": ColumnCounts(False, 0)}, repeated_ids=Tally(1))
    assert decide(results, SAFE) == "rejected"


def test_order_is_columns_then_table():
    order = [(r.check, r.column) for r in run_checks([col(empty=False), ID])]
    assert order == [("column_exists", "Marks"), ("type_cast", "Marks"), ("leading_zeros", "Marks"),
                     ("not_empty", "Marks"), ("column_exists", "Roll"), ("not_empty", "Roll"),
                     ("id_present", None), ("id_not_empty", None), ("id_unique", None)]


def test_risky_change_needs_a_person_even_when_checks_pass():
    assert decide(run_checks([ID]), Change("column_removed", needs_person=True)) == "needs_review"


def test_a_person_can_accept_judgement_checks_but_not_data_checks():
    judgement = run_checks([ID, col()], {"Marks": ColumnCounts(True, 1000, leading_zeros=Tally(5))})
    assert blocks_approval(judgement) == []
    data = run_checks([ID, col()], repeated_ids=Tally(5))
    assert [c.check for c in blocks_approval(data)] == ["id_unique"]
