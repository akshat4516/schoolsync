from app.domain.checks import ColumnCounts, Measurements, evaluate
from app.domain.design import Column, Design


def col(source="Marks", meaning="marks", type_="integer", empty=True, id_=False, **extra) -> Column:
    return Column(source, meaning, type_, empty, id_, **extra)


ID = col("Roll", "student_id", "text", empty=False, id_=True)


def design(*columns: Column) -> Design:
    return Design(columns)


def run_checks(columns, counts: dict | None = None, rows=1000, **table):
    """Evaluate a design where every column is clean unless `counts` says otherwise."""
    clean = {c.source_name: ColumnCounts(exists=True, non_empty=rows) for c in columns}
    return evaluate(design(*columns), Measurements(rows, {**clean, **(counts or {})}, **table))


def failing(results) -> set:
    return {(r.check, r.column) for r in results if not r.passed}
