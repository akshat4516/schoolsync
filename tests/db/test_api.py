import json

import pytest

from tests.db.conftest import ID, KEYS, col

PROBLEM = "application/problem+json"


def assert_problem(r, status):
    assert r.status_code == status, r.text
    assert r.headers["content-type"].startswith(PROBLEM)
    body = r.json()
    assert {"type", "title", "status", "detail"} <= body.keys() and body["status"] == status and body["detail"]
    assert "Traceback" not in r.text


@pytest.fixture(scope="module")
def paths(gv, sr, request):
    """Every endpoint, pointing at real Sunrise data."""
    import uuid

    import psycopg
    from psycopg.types.json import Jsonb

    from tests.db.conftest import URL
    ds = f"t_{uuid.uuid4().hex[:12]}"
    with psycopg.connect(URL, autocommit=True) as c:
        c.execute("INSERT INTO raw_records (tenant_id, dataset, source_file, source_row, row_data) "
                  "VALUES ('sunrise', %s, 'a.csv', 1, %s)", (ds, Jsonb({"Code": "SECRET"})))
    s = sr.suggest(ds, ID)
    job = sr.post(f"/datasets/{ds}/builds", {"version": 1}).json()["job_id"]
    assert sr.wait(job)["status"] == "succeeded"
    side = {"dataset": ds, "column": "student_id"}
    return [("POST", "/suggestions", {"dataset": ds, "columns": [ID]}),
            ("GET", f"/suggestions/{s['suggestion_id']}", None),
            ("POST", f"/suggestions/{s['suggestion_id']}/approve", {}),
            ("GET", f"/datasets/{ds}/versions", None), ("GET", f"/datasets/{ds}/versions/1", None),
            ("POST", f"/datasets/{ds}/builds", {"version": 1}), ("GET", f"/jobs/{job}", None),
            ("GET", f"/datasets/{ds}/rows", None), ("GET", f"/datasets/{ds}/rejected?version=1", None),
            ("POST", "/joins/check", {"left": side, "right": side}),
            ("POST", f"/datasets/{ds}/versions/1/activate", None),
            ("POST", f"/datasets/{ds}/versions/1/rollback", None)]


def test_another_groups_data_is_404_on_every_endpoint(gv, paths):
    for method, path, body in paths:
        for tenant in ("sunrise", "green_valley"):  # their path, and our path with their names and IDs
            r = gv.call(method, path, body, tenant=tenant)
            assert_problem(r, 404)
            assert "SECRET" not in r.text


def test_a_group_that_does_not_exist_looks_the_same(gv):
    a, b = (gv.call("GET", "/datasets/students/versions", tenant=t) for t in ("sunrise", "no_such_group"))
    assert (a.status_code, a.json()) == (b.status_code, b.json())


@pytest.mark.parametrize("key", ["wrong", KEYS["sunrise"] + "x", "gv_live"])
def test_bad_keys_are_401(gv, key):
    assert_problem(gv.call("GET", "/datasets/students/versions", key=key), 401)


def test_the_key_is_checked_before_the_body(client):
    r = client.post("/v1/tenants/green_valley/suggestions", content=b"{broken", headers={"Content-Type": "application/json"})
    assert_problem(r, 401)


@pytest.mark.parametrize("change", [
    {"can_be_empty": "true"}, {"part_of_id": 1}, {"type": "number"}, {"meaning": "colour"}, {"type": "date"},
    {"source_name": ""}, {"source_name": "a\x00b"}, {"empty_values": "AB"}, {"empty_values": ["\x00"]}, {"confidence": 2}])
def test_bad_columns_are_422(gv, make, change):
    ds = make([{"Code": "1"}])
    assert_problem(gv.post("/suggestions", {"dataset": ds, "columns": [{**ID, **change}]}), 422)


@pytest.mark.parametrize("name", ["Marks", "x; DROP TABLE raw_records", "", "a" * 64, "a\n"])
def test_bad_dataset_names_are_422(gv, name):
    assert_problem(gv.post("/suggestions", {"dataset": name, "columns": [ID]}), 422)


def test_null_is_not_a_change(gv, make):
    s = gv.suggest(make([{"Code": "007"}]), col("Code", "student_id", "integer", id_=True))
    r = gv.post(f"/suggestions/{s['suggestion_id']}/approve", {"columns": [{"source_name": "Code", "type": None}]})
    assert_problem(r, 422)


def test_odd_paths_and_numbers_are_never_a_500(gv, make):
    ds = make([{"Code": "1"}])
    gv.save(ds, ID)
    for path in ("/suggestions/%00", "/suggestions/not-a-uuid", "/jobs/1", "/datasets/%00/versions", "/nothing",
                 f"/datasets/{ds}/versions/{10**30}", f"/datasets/{ds}/versions/-1", f"/datasets/{ds}/rows?version={10**30}"):
        assert_problem(gv.call("GET", path), 404)
    assert_problem(gv.post(f"/datasets/{ds}/builds", {"version": 10**30}), 404)
    assert_problem(gv.call("DELETE", f"/datasets/{ds}/versions"), 405)
    for bad in ("limit=0", "limit=1001", "version=x"):
        assert_problem(gv.call("GET", f"/datasets/{ds}/rows?{bad}"), 422)


def test_unexpected_errors_are_clean_500s_with_a_request_id(gv, make, monkeypatch, caplog):
    from app.services import suggestions

    def explode(*_):
        raise RuntimeError("password=hunter2")
    monkeypatch.setattr(suggestions, "get", explode)
    r = gv.get("/suggestions/x")
    assert_problem(r, 500)
    assert "hunter2" not in r.text and r.headers["x-request-id"]


def test_logs_are_json_with_request_id_and_school_group(gv, capsys):
    import logging
    import sys

    from app.logs import JsonFormatter
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    log = logging.getLogger("schoolsync.request")
    log.addHandler(handler)
    log.setLevel("INFO")
    try:
        r = gv.get("/datasets/nope/versions")
    finally:
        log.removeHandler(handler)
        log.setLevel("NOTSET")
    line = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert (line["request_id"], line["tenant"], line["status"]) == (r.headers["x-request-id"], "green_valley", 404)


def test_joins(gv, make):
    students = make([{"Code": str(i), "Class": "" if i == 0 else "A"} for i in range(20)])
    marks = make([{"Code": str(i), "Sub": s, "N": "1"} for i in range(20) for s in "ab"])
    gv.build(students, gv.save(students, ID, col("Class", "class", empty=True)))
    body = {"left": {"dataset": marks, "column": "student_id"}, "right": {"dataset": students, "column": "student_id"}}
    v = gv.save(marks, ID, col("Sub", "subject", id_=True), col("N", "marks", "integer"))
    assert_problem(gv.post("/joins/check", body), 409)
    gv.build(marks, v)
    good = gv.post("/joins/check", body).json()
    assert good == {"left_rows": 40, "right_rows": 20, "left_unique": False, "right_unique": True, "match_rate": 1.0,
                    "kind": "many_to_one", "double_counts": False, "decision": "safe"}
    flipped = gv.post("/joins/check", {"left": body["right"], "right": body["left"]}).json()
    assert (flipped["kind"], flipped["double_counts"], flipped["decision"]) == ("one_to_many", True, "unsafe")
    for column in ("marks", "house"):  # different type, and not in the version
        assert_problem(gv.post("/joins/check", {**body, "left": {"dataset": marks, "column": column}}), 422)
