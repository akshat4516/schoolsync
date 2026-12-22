"""Copies a dataset's raw rows into a temporary table, trimmed and tested against a design.

Checks and builds both start here, so they can't disagree about what is empty or what converts, and every later
query sees the same rows even if new ones arrive meanwhile. Column n of the design becomes:
    r<n> the value as received, v<n> trimmed and NULL when empty, x<n> true when it can't be converted, k<n> true
    when the row has the key at all.
A school's column name is only ever a query parameter (row_data ->> name), never part of the SQL.
"""
from psycopg import Connection
from psycopg.sql import SQL, Composable, Identifier

from app.db import casting_sql
from app.db.scope import TenantScope
from app.domain.casting import WHITESPACE
from app.domain.design import Design


def ident(prefix: str, n: int) -> Identifier:
    return Identifier(f"{prefix}{n}")


def load(scope: TenantScope, dataset: str, design: Design) -> None:
    """Must run inside a transaction: the table is dropped when it ends."""
    conn = scope.conn
    conn.execute("SET LOCAL work_mem = '64MB'")
    definitions = [SQL("raw_id bigint, source_file text COLLATE \"C\", source_row integer")]
    names: list[Composable] = [SQL("raw_id, source_file, source_row")]
    outputs: list[Composable] = [SQL("id, source_file, source_row")]
    trims: list[Composable] = []
    params: dict[str, object] = {"tenant": scope.tenant_id, "dataset": dataset, "space": WHITESPACE}
    for n, col in enumerate(design.columns):
        params[f"name{n}"] = col.source_name
        params[f"empties{n}"] = [e.strip(WHITESPACE) for e in col.empty_values]
        value, raw = ident("v", n), ident("r", n)
        definitions.append(SQL("{} text, {} text, {} boolean, {} boolean").format(raw, value, ident("x", n), ident("k", n)))
        names.append(SQL("{}, {}, {}, {}").format(raw, value, ident("x", n), ident("k", n)))
        outputs.append(SQL("{raw}, {v}, {v} IS NOT NULL AND NOT {ok}, has_key{n}").format(
            raw=raw, v=value, ok=casting_sql.converts(value, col.type, col.format), n=SQL(str(n))))
        trims.append(SQL(
            "CROSS JOIN LATERAL (SELECT row_data ->> %(name{n})s::text AS {raw}, row_data ? %(name{n})s::text AS has_key{n},"
            " btrim(row_data ->> %(name{n})s::text, %(space)s) AS trimmed{n}) a{n}"
            " CROSS JOIN LATERAL (SELECT CASE WHEN trimmed{n} <> '' AND trimmed{n} <> ALL (%(empties{n})s::text[])"
            " THEN trimmed{n} END AS {v}) b{n}").format(n=SQL(str(n)), raw=raw, v=value))
    conn.execute(SQL("CREATE TEMP TABLE stage ({}) ON COMMIT DROP").format(SQL(", ").join(definitions)))
    conn.execute(SQL("INSERT INTO stage ({}) SELECT {} FROM raw_records {} "
                     "WHERE tenant_id = %(tenant)s AND dataset = %(dataset)s").format(
        SQL(", ").join(names), SQL(", ").join(outputs), SQL(" ").join(trims)), params)
    conn.execute("ANALYZE stage")


def id_values(design: Design) -> list[Identifier]:
    return [ident("v", n) for n, c in enumerate(design.columns) if c.part_of_id]


def any_of(conditions: list[Composable]) -> Composable:
    return SQL("({})").format(SQL(" OR ").join(conditions)) if conditions else SQL("false")


def is_null(column: Composable) -> Composable:
    return SQL("{} IS NULL").format(column)


def measure_rows(conn: Connection) -> tuple[int, int | None]:
    row = conn.execute("SELECT count(*) AS n, max(raw_id) AS top FROM stage").fetchone()
    return row["n"], row["top"]
