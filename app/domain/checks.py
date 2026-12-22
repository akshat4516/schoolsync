"""Turns counts measured from the raw rows into check results. No database here."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from app.domain.casting import DATE_FORMATS
from app.domain.design import NUMERIC_TYPES, Column, Design

# At most 1 value in 1,000 may fail to convert.
MAX_FAILURES, PER_VALUES = 1, 1000

DATA_CHECKS = frozenset({"column_exists", "type_cast", "not_empty", "id_present", "id_not_empty", "id_unique"})
JUDGEMENT_CHECKS = frozenset({"leading_zeros", "date_ambiguous"})


@dataclass(frozen=True)
class RowRef:
    source_file: str
    source_row: int


@dataclass(frozen=True)
class Tally:
    """How many things failed, and the first few rows where they did."""
    failed: int = 0
    samples: tuple[RowRef, ...] = ()


@dataclass(frozen=True)
class ColumnCounts:
    exists: bool
    non_empty: int
    empty: Tally = Tally()
    cannot_convert: Tally = Tally()
    leading_zeros: Tally = Tally()
    ambiguous_dates: Tally = Tally()


@dataclass(frozen=True)
class Measurements:
    rows: int
    columns: dict[str, ColumnCounts]  # by source_name
    empty_ids: Tally = Tally()
    repeated_ids: Tally = Tally()


@dataclass(frozen=True)
class CheckResult:
    check: str
    column: str | None
    passed: bool
    checked: int
    failed: int
    failure_rate: float
    sample_rows: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _result(check: str, column: str | None, passed: bool, checked: int, tally: Tally) -> CheckResult:
    rate = tally.failed / checked if checked else 0.0
    return CheckResult(check, column, passed, checked, tally.failed, rate, [asdict(r) for r in tally.samples])


def _must_be_zero(check: str, column: str | None, checked: int, tally: Tally) -> CheckResult:
    return _result(check, column, tally.failed == 0, checked, tally)


def within_cast_limit(failed: int, checked: int) -> bool:
    """Whole-number comparison, so exactly 1 in 1,000 passes without rounding trouble."""
    return failed * PER_VALUES <= checked * MAX_FAILURES


def can_be_ambiguous(col: Column) -> bool:
    return col.type == "date" and DATE_FORMATS[col.format].swapped is not None


def _column_checks(col: Column, counts: ColumnCounts, rows: int) -> list[CheckResult]:
    name = col.source_name
    results = [_must_be_zero("column_exists", name, 1, Tally(0 if counts.exists else 1))]
    if col.type != "text":
        bad = counts.cannot_convert
        results.append(_result("type_cast", name, within_cast_limit(bad.failed, counts.non_empty), counts.non_empty, bad))
    if col.type in NUMERIC_TYPES:
        results.append(_must_be_zero("leading_zeros", name, counts.non_empty, counts.leading_zeros))
    if can_be_ambiguous(col):
        # One date that fits only one order settles it, so this fails only when every date is ambiguous.
        valid = counts.non_empty - counts.cannot_convert.failed
        settled = valid == 0 or counts.ambiguous_dates.failed < valid
        results.append(_result("date_ambiguous", name, settled, valid, counts.ambiguous_dates))
    if not col.can_be_empty:
        results.append(_must_be_zero("not_empty", name, rows, counts.empty))
    return results


def evaluate(design: Design, m: Measurements) -> list[CheckResult]:
    """Every check, in the order the API promises: by column, then for the whole table."""
    results = [r for c in design.columns for r in _column_checks(c, m.columns[c.source_name], m.rows)]
    has_id = bool(design.id_columns)
    results.append(_must_be_zero("id_present", None, 1, Tally(0 if has_id else 1)))
    if has_id:
        results.append(_must_be_zero("id_not_empty", None, m.rows, m.empty_ids))
        results.append(_must_be_zero("id_unique", None, m.rows - m.empty_ids.failed, m.repeated_ids))
    return results
