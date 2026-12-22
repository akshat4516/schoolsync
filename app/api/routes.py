"""HTTP in, service call, HTTP out. The rules live in app/domain and the SQL in app/db.

The `tenant` in the path is checked by TenantGate; handlers get the school group from the request state it sets.
"""
from collections.abc import Iterator
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, Response

from app.api.models import ApprovalIn, BuildIn, JoinIn, SuggestionIn
from app.db import jobs
from app.db.scope import TenantScope, Version
from app.domain.design import Design
from app.errors import InvalidSuggestion
from app.services import activation, reading, suggestions

router = APIRouter(prefix="/v1/tenants/{tenant}")


def tenant_scope(request: Request) -> Iterator[TenantScope]:
    with request.app.state.pool.connection() as conn:
        yield TenantScope(conn, request.state.tenant_id)


Scope = Annotated[TenantScope, Depends(tenant_scope, scope="function")]
Limit = Annotated[int, Query(ge=1, le=1000)]


@router.post("/suggestions", status_code=201)
def submit_suggestion(body: SuggestionIn, scope: Scope) -> dict[str, Any]:
    if body.tenant_id is not None and body.tenant_id != scope.tenant_id:
        raise InvalidSuggestion("tenant_id doesn't match the school group in the path.")
    design = Design.from_dicts([c.model_dump() for c in body.columns])
    return suggestions.submit(scope, body.dataset, design)


@router.get("/suggestions/{suggestion_id}")
def get_suggestion(suggestion_id: str, scope: Scope) -> dict[str, Any]:
    return suggestions.get(scope, suggestion_id)


@router.post("/suggestions/{suggestion_id}/approve")
def approve_suggestion(suggestion_id: str, body: ApprovalIn, scope: Scope) -> dict[str, Any]:
    return suggestions.approve(scope, suggestion_id, body.overrides(), body.approved_by)


def _summary(v: Version) -> dict[str, Any]:
    return {"version": v.number, "change_type": v.change_type, "created_at": v.created_at}


@router.get("/datasets/{dataset}/versions")
def list_versions(dataset: str, scope: Scope) -> dict[str, Any]:
    scope.require_dataset(dataset)
    return {"dataset": dataset, "versions": [_summary(v) for v in scope.list_versions(dataset)]}


@router.get("/datasets/{dataset}/versions/{version}")
def get_version(dataset: str, version: int, scope: Scope) -> dict[str, Any]:
    v = scope.get_version(dataset, version)
    return {"dataset": dataset, **_summary(v), "columns": v.design.to_dicts()}


@router.post("/datasets/{dataset}/builds", status_code=202)
def start_build(dataset: str, body: BuildIn, scope: Scope, request: Request) -> dict[str, str]:
    job_id = jobs.enqueue(scope.conn, scope.get_version(dataset, body.version).id)
    request.app.state.worker.wake()
    return {"job_id": str(job_id)}


@router.get("/jobs/{job_id}")
def get_job(job_id: str, scope: Scope) -> dict[str, Any]:
    job = scope.get_job(job_id)
    fields = ("dataset", "version", "status", "rows_received", "rows_loaded", "rows_rejected", "error")
    return {"job_id": str(job["id"]), **{f: job[f] for f in fields}}


@router.get("/datasets/{dataset}/rows")
def get_rows(dataset: str, scope: Scope, version: int | None = None, limit: Limit = 100,
             cursor: str | None = None) -> Response:
    return Response(reading.rows(scope, dataset, version, limit, cursor), media_type="application/json")


@router.get("/datasets/{dataset}/rejected")
def get_rejected(dataset: str, version: int, scope: Scope, limit: Limit = 100,
                 cursor: str | None = None) -> dict[str, Any]:
    return reading.rejected(scope, dataset, version, limit, cursor)


@router.post("/joins/check")
def check_join(body: JoinIn, scope: Scope) -> dict[str, Any]:
    return reading.check_join(scope, body.left.model_dump(), body.right.model_dump())


@router.post("/datasets/{dataset}/versions/{version}/activate")
def activate(dataset: str, version: int, request: Request) -> dict[str, Any]:
    # No Scope here: activation can wait for a build, and must not hold a connection while it does.
    state = request.app.state
    activator = activation.Activator(state.pool, request.state.tenant_id, state.worker.wake,
                                     state.settings.activation_timeout_seconds)
    return activator.activate(dataset, version)


@router.post("/datasets/{dataset}/versions/{version}/rollback")
def rollback(dataset: str, version: int, scope: Scope) -> dict[str, Any]:
    return activation.rollback(scope, dataset, version)
