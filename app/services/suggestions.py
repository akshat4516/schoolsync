"""Check a suggestion, decide, and save approved designs as versions."""
from typing import Any
from uuid import UUID

from app.db.measure import measure
from app.db.scope import TenantScope
from app.domain import changes, checks, decisions
from app.domain.design import Design
from app.errors import AlreadyApproved, ChecksFailed


def _result(suggestion_id: UUID, dataset: str, decision: str, version: int | None, change_type: str | None,
            results: list[dict]) -> dict[str, Any]:
    return {"suggestion_id": str(suggestion_id), "dataset": dataset, "decision": decision, "version": version,
            "change_type": change_type, "checks": results}


def _compare_with_latest(scope: TenantScope, dataset: str, design: Design) -> tuple[changes.Change, int]:
    """Lock the dataset, then compare, so two saves can't both build on the same version.

    Returns the change and the number this design has, or would get.
    """
    scope.lock_dataset(dataset)
    latest = scope.latest_version(dataset)
    change = changes.compare(latest.design if latest else None, design)
    number = latest.number if latest else 0
    return change, number if change.type is None else number + 1


def submit(scope: TenantScope, dataset: str, design: Design) -> dict[str, Any]:
    scope.require_dataset(dataset)
    with scope.conn.transaction():
        results = checks.evaluate(design, measure(scope, dataset, design))
        change, number = _compare_with_latest(scope, dataset, design)
        decision = decisions.decide(results, change)
        version = number if decision == decisions.APPROVED else None
        as_dicts = [r.to_dict() for r in results]
        suggestion_id = scope.add_suggestion(dataset, design, decision, change.type, version, as_dicts)
        if version and change.type:
            scope.add_version(dataset, version, change.type, design, suggestion_id)
    return _result(suggestion_id, dataset, decision, version, change.type, as_dicts)


def get(scope: TenantScope, suggestion_id: str) -> dict[str, Any]:
    s = scope.get_suggestion(suggestion_id)
    return _result(s["id"], s["dataset"], s["decision"], s["version"], s["change_type"], s["checks"])


def approve(scope: TenantScope, suggestion_id: str, overrides: list[dict[str, Any]],
            approved_by: str | None) -> dict[str, Any]:
    with scope.conn.transaction():
        # The lock makes a second person approving at the same moment wait, then see it's already done.
        s = scope.get_suggestion(suggestion_id, lock=True)
        if s["decision"] == decisions.APPROVED:
            raise AlreadyApproved(f"This suggestion was already approved as version {s['version']}.")
        dataset = s["dataset"]
        scope.require_dataset(dataset)
        design = Design.from_dicts(s["columns"]).with_overrides(overrides)
        results = checks.evaluate(design, measure(scope, dataset, design))
        as_dicts = [r.to_dict() for r in results]
        change, version = _compare_with_latest(scope, dataset, design)
        blocking = decisions.blocks_approval(results)
        if blocking:
            what = ", ".join(f"{c.check} on {c.column}" if c.column else c.check for c in blocking)
            raise ChecksFailed(
                f"Nothing was saved. Still failing: {what}. Change those columns and approve again.",
                result=_result(s["id"], dataset, decisions.decide(results, change), None, change.type, as_dicts))
        if change.type:
            scope.add_version(dataset, version, change.type, design, s["id"])
        scope.mark_approved(s["id"], design, change.type, version, as_dicts, approved_by)
    return _result(s["id"], dataset, decisions.APPROVED, version, change.type, as_dicts)
