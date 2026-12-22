import threading

from tests.db.conftest import ID, col

INT, DEC = col("N", "marks", "integer", empty=True), col("N", "marks", "decimal", empty=True)


def switch(api, ds, version, action="activate"):
    return api.post(f"/datasets/{ds}/versions/{version}/{action}")


def current(api, ds):
    return api.get(f"/datasets/{ds}/rows").json()["version"]


def test_activate_builds_switches_and_rolls_back(gv, make):
    ds = make([{"Code": "1", "N": "5"}])
    v1, v2 = gv.save(ds, ID, INT), gv.save(ds, ID, DEC)
    assert switch(gv, ds, v1).json() == {"dataset": ds, "active_version": v1}
    gv.build(ds, v2)
    assert current(gv, ds) == v1  # building alone doesn't move readers off the active version
    for _ in range(2):
        assert switch(gv, ds, v2).json()["active_version"] == v2
    assert switch(gv, ds, v1, "rollback").status_code == 409
    assert switch(gv, ds, v2, "rollback").json()["active_version"] == v1 == current(gv, ds)
    assert switch(gv, ds, v1, "rollback").status_code == 409
    assert switch(gv, ds, 9).status_code == 404


def test_refused_when_rows_would_disappear(gv, make):
    ds = make([{"Code": "1", "N": "5"}, {"Code": "2", "N": "7.5"}] + [{"Code": f"x{i}", "N": "1"} for i in range(1000)])
    v1, v2 = gv.save(ds, ID, DEC), gv.save(ds, ID, INT)
    switch(gv, ds, v1)
    r = switch(gv, ds, v2)
    assert r.status_code == 409 and "1 row(s)" in r.json()["detail"] and current(gv, ds) == v1


def test_refused_when_numbers_change_even_if_the_grand_total_does_not(gv, make):
    ds = make([{"Code": "1", "A": "5", "B": "6"}, {"Code": "2", "A": "6", "B": "5"}])
    v1, v2 = gv.save(ds, ID, col("A", "marks", "integer")), gv.save(ds, ID, col("B", "marks", "integer"))
    switch(gv, ds, v1)
    assert switch(gv, ds, v2).status_code == 409


def test_a_build_from_before_new_rows_arrived_is_rebuilt(gv, make, add_rows):
    ds = make([{"Code": "1", "N": "5"}])
    v1, v2 = gv.save(ds, ID, INT), gv.save(ds, ID, DEC)
    switch(gv, ds, v1)
    gv.build(ds, v2)
    add_rows(ds, [{"Code": "2", "N": "7.5"}], "term2.csv")
    assert switch(gv, ds, v2).status_code == 200
    assert [r["marks"] for r in gv.rows(ds)] == [5, 7.5]


def test_readers_never_fail_or_see_a_mix(gv, make):
    ds = make([{"Code": str(i), "N": "1", "H": "Red"} for i in range(3000)])
    v1, v2 = gv.save(ds, ID, INT), gv.save(ds, ID, INT, col("H", "house", empty=True))
    switch(gv, ds, v1)
    stop, problems, versions = threading.Event(), [], set()

    def read():
        while not stop.is_set():
            r = gv.get(f"/datasets/{ds}/rows", limit=200)
            body = r.json()
            versions.add(body.get("version"))
            if r.status_code != 200 or {"house" in row for row in body["rows"]} != {body["version"] == v2}:
                problems.append(r.text[:200])
    threads = [threading.Thread(target=read) for _ in range(3)]
    for t in threads:
        t.start()
    codes = [switch(gv, ds, v2, action).status_code for action in ("activate", "rollback", "activate")]
    stop.set()
    for t in threads:
        t.join()
    assert codes == [200, 200, 200] and problems == [] and versions >= {v1}
