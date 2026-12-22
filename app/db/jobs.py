"""The build queue: a PostgreSQL table, claimed with SKIP LOCKED.

A worker holds an advisory lock on its own key for as long as its connection lives. If the process dies, PostgreSQL
releases the lock, and any job still marked running under that key goes back in the queue.
"""
from typing import Any
from uuid import UUID, uuid4

from psycopg import Connection

MAX_ATTEMPTS = 3


def enqueue(conn: Connection, version_id: int) -> UUID:
    job_id = uuid4()
    conn.execute("INSERT INTO registry.jobs (id, version_id) VALUES (%s, %s)", (job_id, version_id))
    return job_id


def register_worker(conn: Connection, key: int) -> None:
    conn.execute("SELECT pg_advisory_lock(%s::bigint)", (key,))


def claim(conn: Connection, key: int) -> dict[str, Any] | None:
    """Take the oldest queued job and mark it running."""
    return conn.execute(
        "UPDATE registry.jobs j SET status = 'running', claimed_by = %s, attempts = attempts + 1, started_at = now() "
        "FROM registry.dataset_versions v WHERE v.id = j.version_id AND j.id = ("
        " SELECT id FROM registry.jobs WHERE status = 'queued' ORDER BY created_at LIMIT 1 FOR UPDATE SKIP LOCKED) "
        "RETURNING j.id, v.tenant_id, v.dataset, v.version", (key,)).fetchone()


def succeed(conn: Connection, job_id: UUID, counts: dict[str, int]) -> None:
    conn.execute("UPDATE registry.jobs SET status = 'succeeded', rows_received = %(rows_received)s, "
                 "rows_loaded = %(rows_loaded)s, rows_rejected = %(rows_rejected)s, finished_at = now() "
                 "WHERE id = %(id)s", {"id": job_id, **counts})


def fail(conn: Connection, job_id: UUID, error: str) -> None:
    conn.execute("UPDATE registry.jobs SET status = 'failed', error = %s, finished_at = now() WHERE id = %s",
                 (error, job_id))


def recover_abandoned(conn: Connection) -> int:
    """Requeue jobs whose worker has gone. After a few tries the job fails instead of looping for ever."""
    return conn.execute(
        "UPDATE registry.jobs SET "
        " status = CASE WHEN attempts >= %(max)s THEN 'failed' ELSE 'queued' END,"
        " error = CASE WHEN attempts >= %(max)s THEN 'The build was interrupted too many times.' END,"
        " finished_at = CASE WHEN attempts >= %(max)s THEN now() END "
        "WHERE status = 'running' AND NOT EXISTS (SELECT 1 FROM pg_locks l WHERE l.locktype = 'advisory' AND l.granted"
        " AND l.objsubid = 1 AND l.database = (SELECT oid FROM pg_database WHERE datname = current_database())"
        " AND ((l.classid::bigint << 32) | l.objid::bigint) = claimed_by)", {"max": MAX_ATTEMPTS}).rowcount
