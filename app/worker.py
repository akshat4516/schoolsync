"""Background threads that run queued builds and tidy up replaced tables."""
import logging
import secrets
import threading

import psycopg

from app import logs
from app.db import clean_tables, jobs
from app.db.pool import CONNECT_ARGS
from app.db.scope import TenantScope

log = logging.getLogger("schoolsync.worker")

IDLE_SECONDS = 1.0  # how often to look for work queued by another process
RETRY_SECONDS = 2.0


class Worker:
    def __init__(self, database_url: str, threads: int, grace_seconds: int):
        self.database_url = database_url
        self.grace_seconds = grace_seconds
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._threads = [threading.Thread(target=self._run, name=f"worker-{i}", daemon=True) for i in range(threads)]

    def start(self) -> None:
        for t in self._threads:
            t.start()

    def wake(self) -> None:
        self._wake.set()

    def stop(self) -> None:
        """A build still running after this is rolled back by PostgreSQL and requeued at the next start."""
        self._stop.set()
        self._wake.set()
        for t in self._threads:
            t.join(timeout=5)

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                with psycopg.connect(self.database_url, **CONNECT_ARGS) as conn:
                    self._work(conn)
            except psycopg.Error:
                log.exception("worker lost its database connection; retrying")
                self._stop.wait(RETRY_SECONDS)

    def _work(self, conn: psycopg.Connection) -> None:
        key = secrets.randbits(62)
        jobs.register_worker(conn, key)
        while not self._stop.is_set():
            self._wake.clear()
            if run_next(conn, key):
                continue
            jobs.recover_abandoned(conn)
            try:
                clean_tables.drop_replaced(conn, self.grace_seconds)
            except psycopg.errors.LockNotAvailable:
                log.info("a replaced table is still being read; will drop it later")
            self._wake.wait(IDLE_SECONDS)


def run_next(conn: psycopg.Connection, key: int) -> bool:
    """Run one queued build. Returns False when there is nothing to do."""
    job = jobs.claim(conn, key)
    if not job:
        return False
    logs.tenant_id.set(job["tenant_id"])
    fields = {"job_id": job["id"], "dataset": job["dataset"], "version": job["version"]}
    try:
        with conn.transaction():
            scope = TenantScope(conn, job["tenant_id"])
            counts = clean_tables.build(scope, scope.get_version(job["dataset"], job["version"]))
            jobs.succeed(conn, job["id"], counts)
        log.info("build succeeded", extra={"fields": {**fields, **counts}})
    except Exception:
        if conn.broken:
            raise  # the job is requeued once our advisory lock is gone
        log.exception("build failed", extra={"fields": fields})
        jobs.fail(conn, job["id"], "The build failed because of an internal error. The logs have the details.")
    finally:
        logs.tenant_id.set(None)
    return True
