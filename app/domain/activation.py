"""May readers be switched from one version to another?"""
from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class ColumnTotals:
    meaning: str
    old: Decimal
    new: Decimal
    changed_rows: int  # rows whose number differs, counting empty as 0


def refusal_reasons(lost_rows: int, totals: list[ColumnTotals]) -> list[str]:
    """Equal grand totals can hide changes that cancel out between students, so any changed row counts."""
    reasons = [f"{lost_rows} row(s) readers see now would disappear"] if lost_rows else []
    reasons += [f"'{t.meaning}' would change in {t.changed_rows} row(s) (total {t.old} -> {t.new})"
                for t in totals if t.changed_rows or t.old != t.new]
    return reasons
