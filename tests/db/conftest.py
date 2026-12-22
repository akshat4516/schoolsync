"""Runs the real app against TEST_DATABASE_URL. Each test uses its own dataset, so nothing needs wiping."""
import json
import os
import time
import uuid

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb

from app.config import ROOT, Settings
from app.db.pool import CONNECT_ARGS
from app.main import create_app

URL = os.environ.get("TEST_DATABASE_URL", "")
KEYS = {tenant: key for key, tenant in json.loads((ROOT / "seed" / "tenants.json").read_text()).items()}


class Api:
    def __init__(self, client: TestClient, tenant: str):
        self.client, self.tenant = client, tenant

    def call(self, method, path, body=None, tenant=None, key=None, **kw):
        return self.client.request(method, f"/v1/tenants/{tenant or self.tenant}{path}", json=body,
                                   headers={"X-Api-Key": key or KEYS[self.tenant]}, **kw)

    def get(self, path, **params):
        return self.call("GET", path, params=params)

    def post(self, path, body=None):
        return self.call("POST", path, body)

    def suggest(self, dataset, *columns):
        r = self.post("/suggestions", {"dataset": dataset, "columns": list(columns)})
        assert r.status_code == 201, r.text
        return r.json()

    def save(self, dataset, *columns) -> int:
        """Suggest, approve if needed, and return the version."""
        result = self.suggest(dataset, *columns)
        if result["decision"] == "needs_review":
            r = self.post(f"/suggestions/{result['suggestion_id']}/approve", {})
            assert r.status_code == 200, r.text
            result = r.json()
        return result["version"]

    def wait(self, job_id) -> dict:
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            job = self.get(f"/jobs/{job_id}").json()
            if job["status"] in ("succeeded", "failed"):
                return job
            time.sleep(0.02)
        raise AssertionError(f"job {job_id} did not finish: {job}")

    def build(self, dataset, version) -> dict:
        r = self.post(f"/datasets/{dataset}/builds", {"version": version})
        assert r.status_code == 202, r.text
        return self.wait(r.json()["job_id"])

    def rows(self, dataset, **params) -> list[dict]:
        r = self.get(f"/datasets/{dataset}/rows", limit=1000, **params)
        assert r.status_code == 200, r.text
        return r.json()["rows"]


def col(source, meaning, type_="text", empty=False, id_=False, **extra):
    return {"source_name": source, "meaning": meaning, "type": type_, "can_be_empty": empty, "part_of_id": id_, **extra}


ID = col("Code", "student_id", id_=True)


@pytest.fixture(scope="session", autouse=True)
def migrated():
    if not URL:
        pytest.exit("Set TEST_DATABASE_URL to run the database tests.", returncode=1)
    if URL == os.environ.get("DATABASE_URL"):
        pytest.exit("TEST_DATABASE_URL must not be the service's own database.", returncode=1)
    config = Config(str(ROOT / "alembic.ini"))
    config.cmd_opts = type("Options", (), {"x": [f"url={URL}"]})()
    command.upgrade(config, "head")


@pytest.fixture(scope="session")
def client(migrated):
    with TestClient(create_app(Settings(database_url=URL, log_level="ERROR"))) as c:
        yield c


@pytest.fixture(scope="session")
def gv(client):
    return Api(client, "green_valley")


@pytest.fixture(scope="session")
def sr(client):
    return Api(client, "sunrise")


@pytest.fixture
def conn(migrated):
    with psycopg.connect(URL, **CONNECT_ARGS) as c:
        yield c


@pytest.fixture
def add_rows(conn):
    def add(dataset, rows, file="a.csv", start=1, tenant="green_valley"):
        with conn.cursor() as cur:
            cur.executemany("INSERT INTO raw_records (tenant_id, dataset, source_file, source_row, row_data) "
                            "VALUES (%s, %s, %s, %s, %s)",
                            [(tenant, dataset, file, n, Jsonb(r)) for n, r in enumerate(rows, start)])
        return dataset
    return add


@pytest.fixture
def make(add_rows):
    def make_dataset(rows, tenant="green_valley"):
        return add_rows(f"t_{uuid.uuid4().hex[:12]}", rows, tenant=tenant)
    return make_dataset
