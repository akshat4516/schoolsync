import uuid

import pytest

from app import worker
from app.db import clean_tables, jobs
from app.db.scope import TenantScope
from tests.db.conftest import ID, col

MARKS = col("N", "marks", "integer", empty=True)


def rejected(api, ds, version):
    items = api.get(f"/datasets/{ds}/rejected", version=version, limit=1000).json()["items"]
    return [(i["source_file"], i["source_row"], i["column"], i["value"], i["reason"]) for i in items]


def test_every_row_is_loaded_or_rejected_with_a_reason(gv, make, add_rows):
    ds = make([{"Code": "1", "N": "5", "Need": "x"}])
    v = gv.save(ds, ID, MARKS, col("Need", "remarks"))
    add_rows(ds, [{"Code": "2", "N": "five", "Need": " "},     # two bad values, one rejected row
                  {"Code": "1", "N": "6", "Need": "x"},        # repeats an ID
                  {"N": "7", "Need": "x"},                     # no ID
                  {"Code": "3", "N": "x", "Need": "x"},        # bad, so it doesn't hold on to ID 3 ...
                  {"Code": "3", "N": "", "Need": "x"}], "b.csv")  # ... and this row can have it
    job = gv.build(ds, v)
    assert (job["rows_received"], job["rows_loaded"], job["rows_rejected"]) == (6, 2, 4)
    assert rejected(gv, ds, v) == [
        ("b.csv", 1, "N", "five", "cannot_convert"), ("b.csv", 1, "Need", " ", "empty_not_allowed"),
        ("b.csv", 2, None, None, "duplicate_id"), ("b.csv", 3, "Code", None, "empty_not_allowed"),
        ("b.csv", 4, "N", "x", "cannot_convert")]
    assert [(r["student_id"], r["marks"]) for r in gv.rows(ds, version=v)] == [("1", 5), ("3", None)]


def test_rebuilding_replaces_rows_and_rejects(gv, make, add_rows):
    ds = make([{"Code": "1", "N": "5"}])
    v = gv.save(ds, ID, MARKS)
    add_rows(ds, [{"Code": "2", "N": "x"}], "b.csv")
    assert gv.build(ds, v) | {"job_id": 0} == gv.build(ds, v) | {"job_id": 0}
    assert len(gv.rows(ds, version=v)) == len(rejected(gv, ds, v)) == 1


def test_values_are_typed_and_numbers_keep_every_digit(gv, make):
    ds = make([{"Code": "\t1 ", "I": "-" + "9" * 30, "Dec": "0.12345678901234567890", "B": "Yes", "D": "07-05-2026"},
               {"Code": "2", "I": "1", "Dec": "1", "B": "n", "D": "07-31-2026"}])
    v = gv.save(ds, ID, col("I", "marks", "integer"), col("Dec", "max_marks", "decimal"),
                col("B", "attendance_status", "boolean"), col("D", "date", "date", format="MM-DD-YYYY"))
    gv.build(ds, v)
    text = gv.get(f"/datasets/{ds}/rows").text
    assert '"marks" : -' + "9" * 30 in text and '"max_marks" : 0.12345678901234567890' in text
    row = gv.rows(ds)[0]
    assert (row["student_id"], row["attendance_status"], row["date"]) == ("1", True, "2026-07-05")


def test_hostile_names_are_only_data(gv, make, conn):
    names = ['marks"; DROP TABLE raw_records; --', "x'y; DROP SCHEMA registry CASCADE; --", "%s %(name0)s {0}", "é \\ \" 名"]
    meanings = ["house", "room", "remarks", "subject"]
    ds = make([{"Code": "1", **dict.fromkeys(names, "ok'; DROP TABLE raw_records; --")}])
    v = gv.save(ds, ID, *[col(n, m, empty_values=["'; --"]) for n, m in zip(names, meanings, strict=True)])
    assert gv.build(ds, v)["rows_loaded"] == 1
    assert {gv.rows(ds)[0][m] for m in meanings} == {"ok'; DROP TABLE raw_records; --"}
    assert conn.execute("SELECT count(*) AS n FROM raw_records WHERE dataset = %s", (ds,)).fetchone()["n"] == 1


def test_a_failed_build_leaves_the_old_one_in_place(gv, make, conn, monkeypatch):
    ds = make([{"Code": "1"}])
    v = gv.save(ds, ID)
    gv.build(ds, v)
    before = conn.execute("SELECT count(*) AS n FROM pg_tables WHERE schemaname = 'clean'").fetchone()["n"]

    def fail(*_):
        raise RuntimeError("secret detail")
    monkeypatch.setattr(clean_tables, "_publish", fail)
    job = gv.build(ds, v)
    assert job["status"] == "failed" and job["rows_loaded"] is None and "secret" not in job["error"]
    assert len(gv.rows(ds)) == 1
    assert conn.execute("SELECT count(*) AS n FROM pg_tables WHERE schemaname = 'clean'").fetchone()["n"] == before


def test_a_job_whose_worker_died_runs_again(gv, make, conn):
    ds = make([{"Code": "1"}])
    gv.save(ds, ID)
    version_id = TenantScope(conn, "green_valley").get_version(ds, 1).id
    job_id = uuid.uuid4()
    conn.execute("INSERT INTO registry.jobs (id, version_id, status, claimed_by, attempts) "
                 "VALUES (%s, %s, 'running', 12345, 1)", (job_id, version_id))
    jobs.recover_abandoned(conn)
    assert gv.wait(job_id)["status"] == "succeeded"


def test_recovery_leaves_live_workers_alone_and_gives_up_in_the_end(gv, make, conn):
    ds = make([{"Code": "1"}])
    gv.save(ds, ID)
    version_id = TenantScope(conn, "green_valley").get_version(ds, 1).id
    live, hopeless = uuid.uuid4(), uuid.uuid4()
    key = 2**61 + 7  # uses both halves of the lock key
    jobs.register_worker(conn, key)
    for job_id, claimed_by, attempts in ((live, key, 1), (hopeless, 12345, jobs.MAX_ATTEMPTS)):
        conn.execute("INSERT INTO registry.jobs (id, version_id, status, claimed_by, attempts) "
                     "VALUES (%s, %s, 'running', %s, %s)", (job_id, version_id, claimed_by, attempts))
    jobs.recover_abandoned(conn)
    assert gv.get(f"/jobs/{live}").json()["status"] == "running"
    assert gv.get(f"/jobs/{hopeless}").json()["status"] == "failed"
    conn.execute("UPDATE registry.jobs SET status = 'failed' WHERE id = %s", (live,))


def test_replaced_tables_are_dropped_after_the_grace_period(gv, make, conn):
    ds = make([{"Code": "1"}])
    v = gv.save(ds, ID)
    scope = TenantScope(conn, "green_valley")
    gv.build(ds, v)
    old = scope.resolve_build(ds, v).id
    gv.build(ds, v)

    def exists():
        return conn.execute("SELECT to_regclass(%s) IS NOT NULL AS yes", (f"clean.b_{old}",)).fetchone()["yes"]
    clean_tables.drop_replaced(conn, 600)
    assert exists()
    conn.execute("UPDATE registry.builds SET replaced_at = now() - interval '1 hour' WHERE id = %s", (old,))
    clean_tables.drop_replaced(conn, 600)
    assert not exists() and len(gv.rows(ds)) == 1


def test_nothing_to_do_returns_at_once(conn, monkeypatch):
    monkeypatch.setattr(jobs, "claim", lambda *_: None)
    assert worker.run_next(conn, 1) is False


def test_paging_survives_a_new_version(gv, make, add_rows):
    ds = make([{"Code": str(i), "N": "1"} for i in range(5)])
    add_rows(ds, [{"Code": f"b{i}", "N": "1"} for i in range(5)], "B.csv")
    gv.build(ds, gv.save(ds, ID))
    page = gv.get(f"/datasets/{ds}/rows", limit=4).json()
    gv.build(ds, gv.save(ds, ID, MARKS))
    seen = page["rows"]
    while page["next_cursor"]:
        page = gv.get(f"/datasets/{ds}/rows", limit=4, cursor=page["next_cursor"]).json()
        assert page["version"] == 1
        seen += page["rows"]
    keys = [(r["source_file"], r["source_row"]) for r in seen]
    assert len(keys) == 10 and keys == sorted(keys) and keys[0][0] == "B.csv"  # byte order, on any server


@pytest.mark.parametrize("cursor", ["nonsense", "W10=", "WzEsICJhIl0=", "é"])
def test_bad_cursors_are_422(gv, make, cursor):
    ds = make([{"Code": "1"}])
    gv.build(ds, gv.save(ds, ID))
    assert gv.get(f"/datasets/{ds}/rows", cursor=cursor).status_code == 422
