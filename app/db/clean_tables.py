"""Creates, fills, publishes, reads and drops clean tables.

A build's table is clean.b_<build id> and its columns are named by meaning, which comes from a fixed list. No name
from a school's file is ever used as an SQL name.
"""
from decimal import Decimal
from typing import Any

from psycopg import Connection
from psycopg.sql import SQL, Composable, Identifier, Literal

from app.db import casting_sql, stage
from app.db.scope import Build, TenantScope, Version
from app.domain.activation import ColumnTotals
from app.domain.design import NUMERIC_TYPES
from app.domain.joins import JoinCounts


def table(build_id: int) -> Identifier:
    return Identifier("clean", f"b_{int(build_id)}")


# --------------------------------------------------------------------------- building

def build(scope: TenantScope, version: Version) -> dict[str, int]:
    """Build and publish a version's clean table. Must run inside one transaction, so nothing shows until the end."""
    conn, design = scope.conn, version.design
    # Two builds of the same version take turns.
    conn.execute("SELECT pg_advisory_xact_lock(1, %s::int)", (version.id,))
    stage.load(scope, version.dataset, design)
    received, raw_max_id = stage.measure_rows(conn)
    build_id = conn.execute("INSERT INTO registry.builds (version_id, rows_received, raw_max_id) VALUES (%s, %s, %s) "
                            "RETURNING id", (version.id, received, raw_max_id)).fetchone()["id"]

    unusable = _reject_values(conn, build_id, version)
    # Among the rows left, number the rows sharing an ID. The first one keeps it.
    order = SQL("row_number() OVER (PARTITION BY {} ORDER BY source_file, source_row, raw_id)").format(
        SQL(", ").join(stage.id_values(design)))
    conn.execute(SQL("CREATE TEMP TABLE usable ON COMMIT DROP AS SELECT raw_id, {} AS seen FROM stage WHERE NOT {}")
                 .format(order, unusable))
    rejected = conn.execute(SQL("SELECT count(*) AS n FROM stage WHERE {}").format(unusable)).fetchone()["n"]
    rejected += conn.execute(
        "INSERT INTO registry.rejected_values (build_id, source_file, source_row, reason) "
        "SELECT %s, source_file, source_row, 'duplicate_id' FROM stage JOIN usable USING (raw_id) WHERE seen > 1",
        (build_id,)).rowcount
    loaded = _load(conn, build_id, version)
    if received != loaded + rejected:
        raise RuntimeError(f"row counts don't add up: {received} received, {loaded} loaded, {rejected} rejected")

    scope.lock_dataset(version.dataset)  # an activation that is comparing builds finishes first
    _publish(conn, build_id, version)
    return {"rows_received": received, "rows_loaded": loaded, "rows_rejected": rejected}


def _reject_values(conn: Connection, build_id: int, version: Version) -> Composable:
    """Record every bad value. Returns the condition that marks a staged row as unusable."""
    reasons: list[Composable] = []
    for n, col in enumerate(version.design.columns):
        found = [(stage.ident("x", n), "cannot_convert")]
        if col.required:
            found.append((stage.is_null(stage.ident("v", n)), "empty_not_allowed"))
        for condition, reason in found:
            reasons.append(condition)
            conn.execute(SQL("INSERT INTO registry.rejected_values "
                             "(build_id, source_file, source_row, column_name, value, reason) "
                             "SELECT %s, source_file, source_row, %s, {}, %s FROM stage WHERE {}").format(
                stage.ident("r", n), condition), (build_id, col.source_name, reason))
    return stage.any_of(reasons)


def _load(conn: Connection, build_id: int, version: Version) -> int:
    cols = version.design.columns
    definitions = SQL(", ").join(SQL("{} {}").format(Identifier(c.meaning), casting_sql.SQL_TYPES[c.type]) for c in cols)
    values = SQL(", ").join(casting_sql.convert(stage.ident("v", n), c.type, c.format) for n, c in enumerate(cols))
    conn.execute(SQL('CREATE TABLE {} (source_file text COLLATE "C" NOT NULL, source_row integer NOT NULL, '
                     "raw_id bigint NOT NULL, {})").format(table(build_id), definitions))
    loaded = conn.execute(SQL("INSERT INTO {} SELECT source_file, source_row, raw_id, {} "
                              "FROM stage JOIN usable USING (raw_id) WHERE seen = 1").format(table(build_id), values)).rowcount
    conn.execute(SQL("CREATE UNIQUE INDEX ON {} (source_file, source_row, raw_id)").format(table(build_id)))
    conn.execute(SQL("ANALYZE {}").format(table(build_id)))
    return loaded


def _publish(conn: Connection, build_id: int, version: Version) -> None:
    conn.execute("UPDATE registry.builds SET replaced_at = now() "
                 "WHERE id = (SELECT build_id FROM registry.current_builds WHERE version_id = %s)", (version.id,))
    conn.execute("INSERT INTO registry.current_builds (version_id, build_id) VALUES (%s, %s) "
                 "ON CONFLICT (version_id) DO UPDATE SET build_id = excluded.build_id", (version.id, build_id))


def drop_replaced(conn: Connection, grace_seconds: int) -> int:
    """Drop tables replaced long enough ago that no read can still be using them."""
    with conn.transaction():
        conn.execute("SET LOCAL lock_timeout = '2s'")
        old = conn.execute("SELECT id FROM registry.builds WHERE replaced_at < now() - make_interval(secs => %s) "
                           "ORDER BY id LIMIT 20 FOR UPDATE SKIP LOCKED", (grace_seconds,)).fetchall()
        for row in old:
            conn.execute(SQL("DROP TABLE IF EXISTS {}").format(table(row["id"])))
            conn.execute("DELETE FROM registry.builds WHERE id = %s", (row["id"],))
    return len(old)


# --------------------------------------------------------------------------- reading

def page_of_rows(conn: Connection, build: Build, after: tuple[str, int, int] | None, limit: int) -> list[dict[str, Any]]:
    """Each row's position, and its JSON text. PostgreSQL writes the JSON, so numbers keep every digit."""
    names = ["source_file", "source_row"] + [c.meaning for c in build.version.design.columns]
    pairs = SQL(", ").join(SQL("{}, {}").format(Literal(n), Identifier(n)) for n in names)
    where = SQL("WHERE (source_file, source_row, raw_id) > (%s, %s, %s)") if after else SQL("")
    return conn.execute(SQL("SELECT source_file, source_row, raw_id, json_build_object({})::text AS json FROM {} {} "
                            "ORDER BY source_file, source_row, raw_id LIMIT %s").format(pairs, table(build.id), where),
                        (*(after or ()), limit)).fetchall()


def page_of_rejected(conn: Connection, build: Build, after: tuple[str, int, str, int] | None,
                     limit: int) -> list[dict[str, Any]]:
    where = "AND (source_file, source_row, coalesce(column_name, ''), id) > (%s, %s, %s, %s)" if after else ""
    return conn.execute(
        "SELECT id, source_file, source_row, column_name, value, reason FROM registry.rejected_values "
        f"WHERE build_id = %s {where} ORDER BY source_file, source_row, coalesce(column_name, ''), id LIMIT %s",
        (build.id, *(after or ()), limit)).fetchall()


# --------------------------------------------------------------------------- comparing

def count_join(conn: Connection, left: Build, left_column: str, right: Build, right_column: str) -> JoinCounts:
    row = conn.execute(SQL("""
        WITH l AS (SELECT {lc} AS v, count(*) AS n FROM {left} WHERE {lc} IS NOT NULL GROUP BY 1),
             r AS (SELECT {rc} AS v, count(*) AS n FROM {right} WHERE {rc} IS NOT NULL GROUP BY 1)
        SELECT (SELECT count(*) FROM {left}) AS left_rows,
               (SELECT count(*) FROM {right}) AS right_rows,
               coalesce(sum(l.n), 0)::bigint AS left_non_empty,
               coalesce(sum(l.n) FILTER (WHERE r.v IS NOT NULL), 0)::bigint AS left_matched,
               coalesce(max(l.n), 0) <= 1 AS left_unique,
               coalesce((SELECT max(n) FROM r), 0) <= 1 AS right_unique,
               coalesce(bool_or(r.n > 1), false) AS double_counts
        FROM l LEFT JOIN r ON r.v = l.v
    """).format(lc=Identifier(left_column), rc=Identifier(right_column),
                left=table(left.id), right=table(right.id))).fetchone()
    return JoinCounts(**row)


def compare_builds(conn: Connection, old: Build, new: Build) -> tuple[int, list[ColumnTotals]]:
    """Rows only the old build has, and the totals of every number column the two share.

    Rows are matched by file and row number: reloading a file gives its rows new raw IDs.
    """
    lost = conn.execute(SQL("SELECT count(*) AS n FROM {} o WHERE NOT EXISTS (SELECT 1 FROM {} n WHERE "
                            "(n.source_file, n.source_row) = (o.source_file, o.source_row))").format(
        table(old.id), table(new.id))).fetchone()["n"]
    shared = []
    for col in old.version.design.columns:
        other = new.version.design.by_meaning(col.meaning)
        if other and col.type in NUMERIC_TYPES and other.type in NUMERIC_TYPES:
            shared.append(col.meaning)
    totals = []
    for meaning in shared:
        row = conn.execute(SQL(
            "SELECT coalesce(sum(o.{c}), 0) AS old, coalesce(sum(n.{c}), 0) AS new, "
            "count(*) FILTER (WHERE coalesce(o.{c}, 0) <> coalesce(n.{c}, 0)) AS changed_rows "
            "FROM {o} o JOIN {n} n USING (source_file, source_row)").format(
            c=Identifier(meaning), o=table(old.id), n=table(new.id))).fetchone()
        totals.append(ColumnTotals(meaning, Decimal(row["old"]), Decimal(row["new"]), row["changed_rows"]))
    return lost, totals
