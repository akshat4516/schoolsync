"""The only door to a school group's data.

Every lookup by name or public ID goes through a TenantScope, which adds the school group itself. Code further in
works with row IDs that a scope has already returned, so it never has to remember a tenant filter.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from psycopg import Connection
from psycopg.types.json import Jsonb

from app.domain.design import Design
from app.errors import NotBuilt, NotFound


@dataclass(frozen=True)
class Version:
    id: int
    dataset: str
    number: int
    change_type: str
    design: Design
    created_at: datetime


@dataclass(frozen=True)
class Build:
    id: int
    version: Version
    rows_received: int
    raw_max_id: int | None


VERSION_COLUMNS = "v.id, v.dataset, v.version, v.change_type, v.columns, v.created_at"


def _version(row: dict[str, Any]) -> Version:
    return Version(row["id"], row["dataset"], row["version"], row["change_type"],
                   Design.from_dicts(row["columns"]), row["created_at"])


def _uuid(text: str, what: str) -> UUID:
    try:
        return UUID(text)
    except ValueError:
        raise NotFound(f"There is no {what} '{text}'.") from None


class TenantScope:
    def __init__(self, conn: Connection, tenant_id: str):
        self.conn = conn
        self.tenant_id = tenant_id

    def _one(self, query: str, **params) -> dict[str, Any] | None:
        return self.conn.execute(query, {"tenant": self.tenant_id, **params}).fetchone()

    # -- datasets

    def require_dataset(self, dataset: str) -> None:
        found = "\x00" not in dataset and self._one(
            "SELECT 1 FROM raw_records WHERE tenant_id = %(tenant)s AND dataset = %(dataset)s LIMIT 1", dataset=dataset)
        if not found:
            raise NotFound(f"There is no dataset '{dataset}'. A dataset exists once it has raw rows.")

    def lock_dataset(self, dataset: str) -> int | None:
        """Hold the dataset until the transaction ends. Returns the current activation's ID."""
        self._one("INSERT INTO registry.datasets (tenant_id, dataset) VALUES (%(tenant)s, %(dataset)s) "
                  "ON CONFLICT DO NOTHING RETURNING 1", dataset=dataset)
        return self._one("SELECT active_activation_id FROM registry.datasets "
                         "WHERE tenant_id = %(tenant)s AND dataset = %(dataset)s FOR UPDATE",
                         dataset=dataset)["active_activation_id"]

    def set_activation(self, dataset: str, activation_id: int) -> None:
        self.conn.execute("UPDATE registry.datasets SET active_activation_id = %s WHERE tenant_id = %s AND dataset = %s",
                          (activation_id, self.tenant_id, dataset))

    def raw_state(self, dataset: str) -> tuple[int, int | None]:
        """Row count and highest ID: changes whenever rows arrive or a file is reloaded."""
        row = self._one("SELECT count(*) AS n, max(id) AS top FROM raw_records "
                        "WHERE tenant_id = %(tenant)s AND dataset = %(dataset)s", dataset=dataset)
        return row["n"], row["top"]

    # -- suggestions

    def add_suggestion(self, dataset: str, design: Design, decision: str, change_type: str | None,
                       version: int | None, checks: list[dict]) -> UUID:
        suggestion_id = uuid4()
        self.conn.execute(
            "INSERT INTO registry.suggestions (id, tenant_id, dataset, columns, decision, change_type, version, checks) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
            (suggestion_id, self.tenant_id, dataset, Jsonb(design.to_dicts()), decision, change_type, version,
             Jsonb(checks)))
        return suggestion_id

    def get_suggestion(self, suggestion_id: str, lock: bool = False) -> dict[str, Any]:
        row = self._one("SELECT * FROM registry.suggestions WHERE tenant_id = %(tenant)s AND id = %(id)s"
                        + (" FOR UPDATE" if lock else ""), id=_uuid(suggestion_id, "suggestion"))
        if not row:
            raise NotFound(f"There is no suggestion '{suggestion_id}'.")
        return row

    def mark_approved(self, suggestion_id: UUID, design: Design, change_type: str | None, version: int,
                      checks: list[dict], approved_by: str | None) -> None:
        self.conn.execute(
            "UPDATE registry.suggestions SET decision = 'approved', columns = %s, change_type = %s, version = %s, "
            "checks = %s, approved_by = %s, approved_at = now() WHERE id = %s AND tenant_id = %s",
            (Jsonb(design.to_dicts()), change_type, version, Jsonb(checks), approved_by, suggestion_id, self.tenant_id))

    # -- versions

    def list_versions(self, dataset: str) -> list[Version]:
        rows = self.conn.execute(
            f"SELECT {VERSION_COLUMNS} FROM registry.dataset_versions v WHERE tenant_id = %s AND dataset = %s "
            "ORDER BY version", (self.tenant_id, dataset)).fetchall()
        return [_version(r) for r in rows]

    def latest_version(self, dataset: str) -> Version | None:
        row = self._one(f"SELECT {VERSION_COLUMNS} FROM registry.dataset_versions v WHERE tenant_id = %(tenant)s "
                        "AND dataset = %(dataset)s ORDER BY version DESC LIMIT 1", dataset=dataset)
        return _version(row) if row else None

    def get_version(self, dataset: str, number: int) -> Version:
        self.require_dataset(dataset)
        row = self._one(f"SELECT {VERSION_COLUMNS} FROM registry.dataset_versions v WHERE tenant_id = %(tenant)s "
                        "AND dataset = %(dataset)s AND version = %(number)s", dataset=dataset, number=number)
        if not row:
            raise NotFound(f"Dataset '{dataset}' has no version {number}.")
        return _version(row)

    def add_version(self, dataset: str, number: int, change_type: str, design: Design, suggestion_id: UUID) -> None:
        self.conn.execute(
            "INSERT INTO registry.dataset_versions (tenant_id, dataset, version, change_type, columns, suggestion_id) "
            "VALUES (%s, %s, %s, %s, %s, %s)",
            (self.tenant_id, dataset, number, change_type, Jsonb(design.to_dicts()), suggestion_id))

    # -- jobs

    def get_job(self, job_id: str) -> dict[str, Any]:
        row = self._one("SELECT j.*, v.dataset, v.version FROM registry.jobs j "
                        "JOIN registry.dataset_versions v ON v.id = j.version_id "
                        "WHERE v.tenant_id = %(tenant)s AND j.id = %(id)s", id=_uuid(job_id, "job"))
        if not row:
            raise NotFound(f"There is no job '{job_id}'.")
        return row

    # -- finished builds

    def find_build(self, version: Version) -> Build | None:
        row = self._one("SELECT b.* FROM registry.current_builds c JOIN registry.builds b ON b.id = c.build_id "
                        "WHERE c.version_id = %(id)s", id=version.id)
        return Build(row["id"], version, row["rows_received"], row["raw_max_id"]) if row else None

    def active_version(self, dataset: str) -> Version | None:
        row = self._one(f"SELECT {VERSION_COLUMNS} FROM registry.datasets d "
                        "JOIN registry.activations a ON a.id = d.active_activation_id "
                        "JOIN registry.dataset_versions v ON v.id = a.version_id "
                        "WHERE d.tenant_id = %(tenant)s AND d.dataset = %(dataset)s", dataset=dataset)
        return _version(row) if row else None

    def resolve_build(self, dataset: str, number: int | None) -> Build:
        """The build to read: the version asked for, else the active one, else the highest one built."""
        self.require_dataset(dataset)
        if number is not None:
            version = self.get_version(dataset, number)
        else:
            version = self.active_version(dataset) or self._highest_built(dataset)
        build = self.find_build(version) if version else None
        if not build:
            which = f"Version {number} of" if number is not None else "Dataset"
            raise NotBuilt(f"{which} '{dataset}' has no completed build yet. "
                           f"Start one with POST /datasets/{dataset}/builds.")
        return build

    def _highest_built(self, dataset: str) -> Version | None:
        row = self._one(f"SELECT {VERSION_COLUMNS} FROM registry.dataset_versions v "
                        "JOIN registry.current_builds c ON c.version_id = v.id WHERE v.tenant_id = %(tenant)s "
                        "AND v.dataset = %(dataset)s ORDER BY v.version DESC LIMIT 1", dataset=dataset)
        return _version(row) if row else None
