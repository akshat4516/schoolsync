"""Bonus: choose which version readers see by default, without downtime.

Readers follow datasets.active_activation_id, so a switch is one UPDATE. Each read looks the pointer up once and
then reads one build's table, so it can't mix versions.
"""
import time
from collections.abc import Callable
from typing import Any

from psycopg_pool import ConnectionPool

from app.db import clean_tables, jobs
from app.db.scope import Build, TenantScope, Version
from app.domain.activation import refusal_reasons
from app.errors import ActivationRefused, Conflict, Unavailable

POLL_SECONDS = 0.1


class Activator:
    """Waits for builds without holding a database connection."""

    def __init__(self, pool: ConnectionPool, tenant_id: str, wake_worker: Callable[[], None], timeout: float):
        self.pool = pool
        self.tenant_id = tenant_id
        self.wake_worker = wake_worker
        self.timeout = timeout

    def activate(self, dataset: str, number: int) -> dict[str, Any]:
        with self.pool.connection() as conn:
            scope = TenantScope(conn, self.tenant_id)
            version = scope.get_version(dataset, number)
            active = scope.active_version(dataset)
            if active and active.id == version.id:
                return _active(dataset, number)
            fresh = _is_up_to_date(scope, version)
            job_id = None if fresh else jobs.enqueue(conn, version.id)
        if job_id:
            self._wait_for(str(job_id))
        with self.pool.connection() as conn:
            _switch(TenantScope(conn, self.tenant_id), version)
        return _active(dataset, number)

    def _wait_for(self, job_id: str) -> None:
        self.wake_worker()
        deadline = time.monotonic() + self.timeout
        while time.monotonic() < deadline:
            with self.pool.connection() as conn:
                job = TenantScope(conn, self.tenant_id).get_job(job_id)
            if job["status"] == "succeeded":
                return
            if job["status"] == "failed":
                raise ActivationRefused(f"The build failed, so readers were not switched. {job['error']}")
            time.sleep(POLL_SECONDS)
        raise Unavailable(f"The build is still running as job {job_id}. Activate again when it has finished.")


def _active(dataset: str, number: int) -> dict[str, Any]:
    return {"dataset": dataset, "active_version": number}


def _is_up_to_date(scope: TenantScope, version: Version) -> bool:
    """A build from before the latest rows arrived would hide those rows from readers."""
    build = scope.find_build(version)
    return build is not None and (build.rows_received, build.raw_max_id) == scope.raw_state(version.dataset)


def _switch(scope: TenantScope, version: Version) -> None:
    """Compare and switch in one transaction. The dataset lock keeps out other switches and newly finished builds."""
    dataset = version.dataset
    with scope.conn.transaction():
        previous_id = scope.lock_dataset(dataset)
        active = scope.active_version(dataset)
        if active and active.id == version.id:
            return  # someone else switched to it while we were building
        if active:
            old, new = _build_of(scope, active), _build_of(scope, version)
            reasons = refusal_reasons(*clean_tables.compare_builds(scope.conn, old, new))
            if reasons:
                raise ActivationRefused(f"Readers stay on version {active.number}: {'; '.join(reasons)}.")
        activation = scope.conn.execute(
            "INSERT INTO registry.activations (version_id, previous_id) VALUES (%s, %s) RETURNING id",
            (version.id, previous_id)).fetchone()
        scope.set_activation(dataset, activation["id"])


def _build_of(scope: TenantScope, version: Version) -> Build:
    return scope.resolve_build(version.dataset, version.number)


def rollback(scope: TenantScope, dataset: str, number: int) -> dict[str, Any]:
    """Undo the latest activation. The previous version's table was kept, so this is one pointer update."""
    version = scope.get_version(dataset, number)
    with scope.conn.transaction():
        current_id = scope.lock_dataset(dataset)
        active = scope.active_version(dataset)
        if not active or active.id != version.id:
            raise Conflict(f"Version {number} is not the active version, so it can't be rolled back.")
        previous_id = scope.conn.execute("SELECT previous_id FROM registry.activations WHERE id = %s",
                                         (current_id,)).fetchone()["previous_id"]
        if previous_id is None:
            raise Conflict(f"No version was active before version {number}.")
        scope.set_activation(dataset, previous_id)
        return _active(dataset, scope.active_version(dataset).number)
