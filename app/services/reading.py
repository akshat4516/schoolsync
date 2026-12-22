"""Pages of clean rows and rejected values, and join checks."""
import base64
import json
from typing import Any

from app.db import clean_tables
from app.db.scope import Build, TenantScope
from app.domain import joins
from app.errors import Invalid


def encode_cursor(version: int, position: tuple) -> str:
    return base64.urlsafe_b64encode(json.dumps([version, *position]).encode()).decode()


def decode_cursor(cursor: str | None, shape: tuple[type, ...], version: int | None) -> tuple[int | None, tuple | None]:
    """Returns (version, position). The version is part of the cursor, so someone paging through the default version
    stays on the one they started with even if the default changes."""
    if cursor is None:
        return version, None
    try:
        found, *position = json.loads(base64.b64decode(cursor.encode(), altchars=b"-_", validate=True))
        valid = (type(found) is int and tuple(type(p) for p in position) == shape
                 and not any("\x00" in p for p in position if isinstance(p, str)))
    except (ValueError, TypeError):
        valid = False
    if not valid:
        raise Invalid("The cursor is not valid. Use next_cursor from the previous page unchanged.")
    if version is not None and version != found:
        raise Invalid(f"The cursor belongs to version {found}, not {version}. Start again without a cursor.")
    return found, tuple(position)


def _split(rows: list[dict], limit: int) -> tuple[list[dict], bool]:
    """One extra row is always asked for, to know whether there is another page."""
    return rows[:limit], len(rows) > limit


def rows(scope: TenantScope, dataset: str, version: int | None, limit: int, cursor: str | None) -> str:
    """A page of clean rows, as JSON text."""
    version, after = decode_cursor(cursor, (str, int, int), version)
    with scope.conn.transaction():
        build = scope.resolve_build(dataset, version)
        page, more = _split(clean_tables.page_of_rows(scope.conn, build, after, limit + 1), limit)
    number = build.version.number
    last = page[-1] if more else None
    next_cursor = encode_cursor(number, (last["source_file"], last["source_row"], last["raw_id"])) if last else None
    return (f'{{"dataset":{json.dumps(dataset)},"version":{number},'
            f'"rows":[{",".join(r["json"] for r in page)}],"next_cursor":{json.dumps(next_cursor)}}}')


def rejected(scope: TenantScope, dataset: str, version: int, limit: int, cursor: str | None) -> dict[str, Any]:
    _, after = decode_cursor(cursor, (str, int, str, int), version)
    with scope.conn.transaction():
        build = scope.resolve_build(dataset, version)
        page, more = _split(clean_tables.page_of_rejected(scope.conn, build, after, limit + 1), limit)
    last = page[-1] if more else None
    next_cursor = encode_cursor(version, (last["source_file"], last["source_row"], last["column_name"] or "",
                                          last["id"])) if last else None
    items = [{"source_file": r["source_file"], "source_row": r["source_row"], "column": r["column_name"],
              "value": r["value"], "reason": r["reason"]} for r in page]
    return {"dataset": dataset, "version": version, "items": items, "next_cursor": next_cursor}


def check_join(scope: TenantScope, left: dict[str, Any], right: dict[str, Any]) -> dict[str, Any]:
    with scope.conn.transaction():
        builds: list[Build] = []
        types = []
        for side in (left, right):
            build = scope.resolve_build(side["dataset"], side.get("version"))
            column = build.version.design.by_meaning(side["column"])
            if not column:
                raise Invalid(f"Version {build.version.number} of '{side['dataset']}' has no column "
                              f"with the meaning '{side['column']}'.")
            builds.append(build)
            types.append(column.type)
        if types[0] != types[1]:
            raise Invalid(f"The two columns have different types ({types[0]} and {types[1]}), so they can't be joined.")
        counts = clean_tables.count_join(scope.conn, builds[0], left["column"], builds[1], right["column"])
    return joins.assess(counts)
