"""Registry tables: suggestions, versions, jobs, builds and rejected values."""
from alembic import op

revision = "0001"
down_revision = None

UPGRADE = """
-- Owned by seed/load_seed.py. Created here too, with the same definition, so the service works before any
-- data is loaded. A downgrade leaves it alone.
CREATE TABLE IF NOT EXISTS raw_records (
    id           BIGSERIAL PRIMARY KEY,
    tenant_id    TEXT        NOT NULL,
    dataset      TEXT        NOT NULL,
    source_file  TEXT        NOT NULL,
    source_row   INTEGER     NOT NULL,
    row_data     JSONB       NOT NULL,
    received_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS raw_records_tenant_dataset_idx
    ON raw_records (tenant_id, dataset, source_file, source_row);

CREATE SCHEMA registry;
CREATE SCHEMA clean;  -- one table per build, named clean.b_<build id>

-- One row per dataset. Locking it puts version saves, publishes and switches for that dataset in single file.
CREATE TABLE registry.datasets (
    tenant_id  TEXT NOT NULL,
    dataset    TEXT NOT NULL,
    active_activation_id BIGINT,
    PRIMARY KEY (tenant_id, dataset)
);

CREATE TABLE registry.suggestions (
    id          UUID PRIMARY KEY,
    tenant_id   TEXT NOT NULL,
    dataset     TEXT NOT NULL,
    columns     JSONB NOT NULL,
    decision    TEXT NOT NULL CHECK (decision IN ('approved', 'needs_review', 'rejected')),
    change_type TEXT,
    version     INTEGER,
    checks      JSONB NOT NULL,
    approved_by TEXT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    approved_at TIMESTAMPTZ,
    CHECK ((decision = 'approved') = (version IS NOT NULL))
);

CREATE TABLE registry.dataset_versions (
    id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tenant_id     TEXT NOT NULL,
    dataset       TEXT NOT NULL,
    version       INTEGER NOT NULL CHECK (version > 0),
    change_type   TEXT NOT NULL,
    columns       JSONB NOT NULL,
    suggestion_id UUID NOT NULL REFERENCES registry.suggestions,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, dataset, version)
);

CREATE FUNCTION registry.refuse_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'saved versions can never be changed';
END $$;
CREATE TRIGGER versions_are_immutable BEFORE UPDATE OR DELETE OR TRUNCATE ON registry.dataset_versions
    FOR EACH STATEMENT EXECUTE FUNCTION registry.refuse_change();

-- Build jobs. This table is also the queue.
CREATE TABLE registry.jobs (
    id            UUID PRIMARY KEY,
    version_id    BIGINT NOT NULL REFERENCES registry.dataset_versions,
    status        TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'running', 'succeeded', 'failed')),
    attempts      INTEGER NOT NULL DEFAULT 0,
    claimed_by    BIGINT,  -- advisory lock key held by the worker while it lives
    rows_received BIGINT,
    rows_loaded   BIGINT,
    rows_rejected BIGINT,
    error         TEXT,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    started_at    TIMESTAMPTZ,
    finished_at   TIMESTAMPTZ,
    CHECK (status <> 'succeeded' OR rows_received = rows_loaded + rows_rejected)
);
CREATE INDEX jobs_unfinished_idx ON registry.jobs (created_at) WHERE status IN ('queued', 'running');

CREATE TABLE registry.builds (
    id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    version_id    BIGINT NOT NULL REFERENCES registry.dataset_versions,
    rows_received BIGINT,
    raw_max_id    BIGINT,  -- with rows_received, tells whether raw rows have changed since
    built_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    replaced_at   TIMESTAMPTZ
);
CREATE INDEX builds_replaced_idx ON registry.builds (replaced_at) WHERE replaced_at IS NOT NULL;

-- The pointer readers follow. Moving it is what publishes a build.
CREATE TABLE registry.current_builds (
    version_id BIGINT PRIMARY KEY REFERENCES registry.dataset_versions,
    build_id   BIGINT NOT NULL UNIQUE REFERENCES registry.builds
);

CREATE TABLE registry.rejected_values (
    id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    build_id    BIGINT NOT NULL REFERENCES registry.builds ON DELETE CASCADE,
    source_file TEXT COLLATE "C" NOT NULL,
    source_row  INTEGER NOT NULL,
    column_name TEXT COLLATE "C",
    value       TEXT,
    reason      TEXT NOT NULL CHECK (reason IN ('cannot_convert', 'empty_not_allowed', 'duplicate_id'))
);
CREATE INDEX rejected_values_page_idx
    ON registry.rejected_values (build_id, source_file, source_row, (coalesce(column_name, '')), id);

CREATE TABLE registry.activations (
    id           BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    version_id   BIGINT NOT NULL REFERENCES registry.dataset_versions,
    previous_id  BIGINT REFERENCES registry.activations,
    activated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
ALTER TABLE registry.datasets ADD FOREIGN KEY (active_activation_id) REFERENCES registry.activations;
"""


def upgrade() -> None:
    op.get_bind().exec_driver_sql(UPGRADE)


def downgrade() -> None:
    op.execute("DROP SCHEMA clean CASCADE")
    op.execute("DROP SCHEMA registry CASCADE")
