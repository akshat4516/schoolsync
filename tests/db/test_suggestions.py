from concurrent.futures import ThreadPoolExecutor

import psycopg
import pytest

from tests.db.conftest import ID, col


def failing(result):
    return {(c["check"], c["column"]) for c in result["checks"] if not c["passed"]}


def test_every_kind_of_wrong_suggestion_is_caught(gv, make):
    ds = make([{"Code": f"{i:04}", "Marks": "AB" if i == 1 else "5", "D": f"0{i}/07/2026", "S": "" if i == 2 else "x",
                "Same": "1"} for i in range(1, 6)])
    result = gv.suggest(ds, col("Code", "student_id", "integer"), col("Marks", "marks", "integer"),
                        col("D", "date", "date", format="DD/MM/YYYY"), col("S", "subject"),
                        col("Same", "class", id_=True))
    assert result["decision"] == "needs_review" and result["version"] is None
    assert failing(result) == {("leading_zeros", "Code"), ("type_cast", "Marks"), ("date_ambiguous", "D"),
                               ("not_empty", "S"), ("id_unique", None)}
    by_name = {c["check"]: c for c in result["checks"] if not c["passed"]}
    assert by_name["type_cast"]["sample_rows"] == [{"source_file": "a.csv", "source_row": 1}]
    assert by_name["id_unique"]["failed"] == 4


def test_unknown_column_is_rejected_and_cannot_be_approved(gv, make):
    result = gv.suggest(make([{"Code": "1"}]), ID, col("Nope", "marks", "integer", empty=True))
    assert result["decision"] == "rejected"
    assert gv.post(f"/suggestions/{result['suggestion_id']}/approve", {}).status_code == 409


def test_failed_approval_saves_nothing_and_shows_the_checks(gv, make):
    ds = make([{"Code": "1", "Sub": "a"}, {"Code": "1", "Sub": "b"}])
    result = gv.suggest(ds, ID, col("Sub", "subject"))
    path = f"/suggestions/{result['suggestion_id']}"
    r = gv.post(f"{path}/approve", {"columns": [{"source_name": "Sub", "can_be_empty": True}]})
    assert r.status_code == 409 and ("id_unique", None) in failing(r.json()["result"])
    assert gv.get(path).json() == result
    assert gv.get(f"/datasets/{ds}/versions").json()["versions"] == []
    done = gv.post(f"{path}/approve", {"columns": [{"source_name": "Sub", "part_of_id": True}]}).json()
    assert (done["decision"], done["version"]) == ("approved", 1)
    assert gv.post(f"{path}/approve", {}).status_code == 409


def test_two_people_approving_at_once(gv, make):
    result = gv.suggest(make([{"Code": "007"}]), col("Code", "student_id", "integer", id_=True))
    with ThreadPoolExecutor(2) as pool:
        codes = pool.map(lambda _: gv.post(f"/suggestions/{result['suggestion_id']}/approve", {}).status_code, range(2))
    assert sorted(codes) == [200, 409]


def test_versions_saved_at_once_get_different_numbers(gv, make):
    meanings = ["house", "room", "remarks", "subject", "exam"]
    ds = make([{"Code": "1", **dict.fromkeys(meanings, "x")}])
    gv.save(ds, ID)
    with ThreadPoolExecutor(5) as pool:
        list(pool.map(lambda m: gv.suggest(ds, ID, col(m, m, empty=True)), meanings))
    versions = gv.get(f"/datasets/{ds}/versions").json()["versions"]
    assert [v["version"] for v in versions] == list(range(1, len(versions) + 1))


def test_same_design_at_once_makes_one_version(gv, make):
    ds = make([{"Code": "1"}])
    with ThreadPoolExecutor(5) as pool:
        assert set(pool.map(lambda _: gv.suggest(ds, ID)["version"], range(5))) == {1}


@pytest.mark.parametrize("change", ["UPDATE registry.dataset_versions SET version = version",
                                    "DELETE FROM registry.dataset_versions"])
def test_the_database_refuses_to_change_a_version(conn, change):
    with pytest.raises(psycopg.errors.RaiseException, match="never be changed"):
        conn.execute(change)
