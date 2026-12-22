"""Counts what the checks need, in SQL over the staged rows."""
from psycopg import Connection
from psycopg.sql import SQL, Composable, Identifier

from app.db import casting_sql, stage
from app.db.scope import TenantScope
from app.domain.casting import DATE_FORMATS
from app.domain.checks import ColumnCounts, Measurements, RowRef, Tally, can_be_ambiguous
from app.domain.design import NUMERIC_TYPES, Design

MAX_SAMPLES = 10


def measure(scope: TenantScope, dataset: str, design: Design) -> Measurements:
    """Must run inside a transaction (see stage.load)."""
    stage.load(scope, dataset, design)
    conn = scope.conn

    # Each thing to count is a condition on a staged row, keyed by (column number, ColumnCounts field).
    conditions: dict[tuple[int, str], Composable] = {}
    for n, col in enumerate(design.columns):
        value, bad = stage.ident("v", n), stage.ident("x", n)
        conditions[n, "empty"] = stage.is_null(value)
        conditions[n, "cannot_convert"] = bad
        if col.type in NUMERIC_TYPES:
            conditions[n, "leading_zeros"] = casting_sql.has_leading_zero(value)
        if can_be_ambiguous(col):
            swapped = casting_sql.converts(value, "date", DATE_FORMATS[col.format].swapped)
            conditions[n, "ambiguous_dates"] = SQL("(NOT {} AND {})").format(bad, swapped)
    id_values = stage.id_values(design)
    empty_id = stage.any_of([stage.is_null(v) for v in id_values])

    counts = [SQL("count(*) AS rows"), SQL("count(*) FILTER (WHERE {}) AS empty_ids").format(empty_id)]
    counts += [SQL("coalesce(bool_or({}), false) AS {}").format(stage.ident("k", n), stage.ident("exists", n))
               for n in range(len(design.columns))]
    counts += [SQL("count(*) FILTER (WHERE {}) AS {}").format(cond, Identifier(f"{field}{n}"))
               for (n, field), cond in conditions.items()]
    totals = conn.execute(SQL("SELECT {} FROM stage").format(SQL(", ").join(counts))).fetchone()

    def tally(failed: int, condition: Composable) -> Tally:
        return Tally(failed, _samples(conn, SQL("stage"), condition) if failed else ())

    columns = {}
    for n, col in enumerate(design.columns):
        tallies = {field: tally(totals[f"{field}{n}"], cond) for (m, field), cond in conditions.items() if m == n}
        columns[col.source_name] = ColumnCounts(
            exists=totals[f"exists{n}"], non_empty=totals["rows"] - tallies["empty"].failed, **tallies)
    return Measurements(totals["rows"], columns, tally(totals["empty_ids"], empty_id),
                        _repeated_ids(conn, id_values, empty_id))


def _samples(conn: Connection, source: Composable, condition: Composable) -> tuple[RowRef, ...]:
    rows = conn.execute(SQL("SELECT source_file, source_row FROM {} WHERE {} "
                            "ORDER BY source_file, source_row, raw_id LIMIT {}").format(
        source, condition, SQL(str(MAX_SAMPLES)))).fetchall()
    return tuple(RowRef(**r) for r in rows)


def _repeated_ids(conn: Connection, id_values: list[Identifier], empty_id: Composable) -> Tally:
    if not id_values:
        return Tally()
    conn.execute(SQL(
        "CREATE TEMP TABLE repeats ON COMMIT DROP AS SELECT raw_id, source_file, source_row FROM ("
        " SELECT raw_id, source_file, source_row, row_number() OVER ("
        "  PARTITION BY {} ORDER BY source_file, source_row, raw_id) AS seen FROM stage WHERE NOT {}) s WHERE seen > 1"
    ).format(SQL(", ").join(id_values), empty_id))
    failed = conn.execute("SELECT count(*) AS n FROM repeats").fetchone()["n"]
    return Tally(failed, _samples(conn, SQL("repeats"), SQL("true")) if failed else ())
