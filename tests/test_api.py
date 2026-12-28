import io
import os
import tempfile
import time

import pytest

_tmp = tempfile.mkdtemp(prefix="tt_test_")
os.environ["TT_DATA_DIR"] = _tmp
os.environ["TT_ADMIN_USER"] = "admin"
os.environ["TT_ADMIN_PASSWORD"] = "admin-pass-123"
os.environ.setdefault("TT_SOLVER_WORKERS", "4")

from fastapi.testclient import TestClient  # noqa: E402
from openpyxl import load_workbook  # noqa: E402

from app.main import app  # noqa: E402

H = {"X-TT": "1"}


@pytest.fixture(scope="module")
def c():
    client = TestClient(app)
    r = client.post("/api/login", json={"username": "admin", "password": "admin-pass-123"}, headers=H)
    assert r.status_code == 200, r.text
    return client


def wait(c, jid, timeout=240):
    t0 = time.time()
    while time.time() - t0 < timeout:
        j = c.get(f"/api/jobs/{jid}").json()
        if j["state"] not in ("queued", "running"):
            return j
        time.sleep(0.5)
    raise AssertionError("job timeout")


def test_auth_required():
    anon = TestClient(app)
    assert anon.get("/api/terms").status_code == 401
    assert anon.post("/api/login", json={"username": "admin", "password": "wrong"}, headers=H).status_code == 401


def test_csrf_header_required(c):
    assert c.post("/api/terms", json={"name": "x"}).status_code == 400


def test_full_flow(c):
    tid = c.post("/api/terms/demo", headers=H).json()["id"]
    term = c.get(f"/api/terms/{tid}").json()
    assert len(term["data"]["sections"]) == 19

    chk = c.get(f"/api/terms/{tid}/check").json()
    assert chk["counts"]["error"] == 0

    # the hand-made demo timetable is checked and shows the known problems
    tts = c.get(f"/api/terms/{tid}/timetables").json()["timetables"]
    hand = c.get(f"/api/timetables/{tts[0]['id']}").json()
    codes = {i["code"] for i in hand["issues"] if i["severity"] == "error"}
    assert {"room_clash", "teacher_clash", "no_room", "hours"} <= codes

    # generate
    j = c.post(f"/api/terms/{tid}/generate", json={"name": "G1", "time_limit": 60}, headers=H).json()
    job = wait(c, j["job"])
    assert job["state"] == "done", job
    res = job["result"]
    assert res["status"] in ("optimal", "feasible"), res
    ttid = res["timetable_id"]
    tt = c.get(f"/api/timetables/{ttid}").json()
    assert tt["counts"]["error"] == 0, [i["message"] for i in tt["issues"] if i["severity"] == "error"]

    # move options and a move
    opts = c.get(f"/api/timetables/{ttid}/entries/0/options").json()["options"]
    assert opts
    best = opts[0]
    rev = tt["timetable"]["revision"]
    r = c.patch(f"/api/timetables/{ttid}/entries/0", json={"revision": rev, "day": best["day"], "period": best["period"]}, headers=H)
    assert r.status_code == 200, r.text
    # stale revision is refused
    r2 = c.patch(f"/api/timetables/{ttid}/entries/0", json={"revision": rev, "locked": True}, headers=H)
    assert r2.status_code == 409
    tt2 = c.get(f"/api/timetables/{ttid}").json()
    if best["new_errors"] == 0:
        assert tt2["counts"]["error"] == 0
    # undo
    assert c.post(f"/api/timetables/{ttid}/undo", json={"revision": tt2["timetable"]["revision"]}, headers=H).status_code == 200

    # re-allot a teacher in the data so it clashes, then fix with minimal changes
    data = c.get(f"/api/terms/{tid}").json()
    d = data["data"]
    a = next(x for x in d["allotments"] if x["id"] == "a_5b_set")
    # the timetable differs from run to run, so take a teacher who really has another class at that time (the usual one when possible)
    now = c.get(f"/api/timetables/{ttid}").json()
    hours = lambda f: {(f["day"], q) for q in range(f["period"], f["period"] + f["duration"])}
    own = [i for i, e in enumerate(now["entries"]) if a["id"] in e["key"].replace("+", ":").split(":")]
    taken = set().union(*(hours(f) for f in now["flats"] if f["entry"] in own))
    busy = {t for f in now["flats"] if f["entry"] not in own and hours(f) & taken for t in f["teachers"]} - set(a["teachers"])
    usual = next(t["id"] for t in d["teachers"] if t["short"] == "Rameshwari")
    load = lambda t: sum(f["duration"] for f in now["flats"] if t in f["teachers"])
    assert taken and busy
    a["teachers"] = [usual if usual in busy else min(sorted(busy), key=load)]
    r = c.put(f"/api/terms/{tid}/data", json={"revision": data["revision"], "data": d}, headers=H)
    assert r.status_code == 200, r.text
    after = c.get(f"/api/timetables/{ttid}").json()
    assert after["counts"]["error"] > 0  # the re-allotment really caused a clash
    j = c.post(f"/api/timetables/{ttid}/repair", json={"time_limit": 60}, headers=H).json()
    job = wait(c, j["job"])
    assert job["state"] == "done", job
    fixed = c.get(f"/api/timetables/{job['result']['timetable_id']}").json()
    assert fixed["counts"]["error"] == 0
    total = len(fixed["entries"])
    assert job["result"]["moved"] is not None and job["result"]["moved"] < total // 4

    # diff endpoint
    diff = c.get(f"/api/timetables/{job['result']['timetable_id']}/diff/{ttid}").json()
    assert "changes" in diff

    # exports
    x = c.get(f"/api/timetables/{ttid}/export.xlsx")
    assert x.status_code == 200
    wb = load_workbook(io.BytesIO(x.content))
    assert "Master" in wb.sheetnames and "Workload" in wb.sheetnames
    assert c.get(f"/api/timetables/{ttid}/export.csv").status_code == 200
    assert c.get(f"/api/timetables/{tts[0]['id']}/export.xlsx").status_code == 200

    # free teachers
    assert c.get(f"/api/timetables/{ttid}/free-teachers?day=0&period=0").json()["free"]

    # publish + public page: the old timetable now breaks a mandatory rule (the data changed), so only the repaired one may be published
    cur = c.get(f"/api/timetables/{ttid}").json()["timetable"]
    refused = c.post(f"/api/timetables/{ttid}/publish", json={"revision": cur["revision"], "published": True}, headers=H)
    assert refused.status_code == 409 and "mandatory" in refused.json()["detail"]
    fixed_id = job["result"]["timetable_id"]
    cur = c.get(f"/api/timetables/{fixed_id}").json()["timetable"]
    p = c.post(f"/api/timetables/{fixed_id}/publish", json={"revision": cur["revision"], "published": True}, headers=H).json()
    anon = TestClient(app)
    pub = anon.get(f"/api/public/{p['token']}")
    assert pub.status_code == 200 and pub.json()["flats"]
    assert anon.get(f"/p/{p['token']}").status_code == 200

    # data excel round trip keeps ids
    xd = c.get(f"/api/terms/{tid}/data.xlsx").content
    term = c.get(f"/api/terms/{tid}").json()
    r = c.post(f"/api/terms/{tid}/import?revision={term['revision']}", files={"file": ("d.xlsx", xd)}, headers=H)
    assert r.status_code == 200, r.text
    term2 = c.get(f"/api/terms/{tid}").json()
    assert {a["id"] for a in term2["data"]["allotments"]} == {a["id"] for a in term["data"]["allotments"]}
    assert {t["id"] for t in term2["data"]["teachers"]} == {t["id"] for t in term["data"]["teachers"]}
    # same data -> the old timetable is checked exactly as before the round trip
    assert c.get(f"/api/timetables/{ttid}").json()["counts"] == after["counts"]
    assert after["counts"]["error"] > 0  # the re-allotment really caused clashes in G1

    # bad excel gives readable errors
    r = c.post(f"/api/terms/{tid}/import?revision={term2['revision']}", files={"file": ("d.xlsx", b"not excel")}, headers=H)
    assert r.status_code == 422 and r.json()["errors"]

    # handmade template upload
    tpl = c.get(f"/api/terms/{tid}/handmade-template.xlsx").content
    r = c.post(f"/api/terms/{tid}/check-handmade", files={"file": ("t.xlsx", tpl)}, headers=H)
    assert r.status_code == 200, r.text
    assert c.get(f"/api/timetables/{r.json()['id']}").status_code == 200

    # backup + restore
    b = c.get(f"/api/terms/{tid}/backup.json").content
    r = c.post("/api/terms/restore", files={"file": ("b.json", b)}, headers=H)
    assert r.status_code == 200, r.text
    new_tid = r.json()["id"]
    assert len(c.get(f"/api/terms/{new_tid}/timetables").json()["timetables"]) == len(c.get(f"/api/terms/{tid}/timetables").json()["timetables"])


def test_invalid_data_is_rejected(c):
    tid = c.post("/api/terms", json={"name": "Bad"}, headers=H).json()["id"]
    term = c.get(f"/api/terms/{tid}").json()
    d = term["data"]
    d["rooms"].append({"id": "x", "name": "", "type": "lecture", "capacity": 0})
    r = c.put(f"/api/terms/{tid}/data", json={"revision": term["revision"], "data": d}, headers=H)
    assert r.status_code == 422
    # generating with no data is refused cleanly
    j = c.post(f"/api/terms/{tid}/generate", json={"time_limit": 5}, headers=H).json()
    job = wait(c, j["job"])
    assert job["result"]["status"] == "invalid"


def test_users(c):
    r = c.post("/api/users", json={"username": "viewer1", "password": "viewer-pass", "role": "viewer"}, headers=H)
    assert r.status_code == 200
    v = TestClient(app)
    assert v.post("/api/login", json={"username": "viewer1", "password": "viewer-pass"}, headers=H).status_code == 200
    assert v.post("/api/terms", json={"name": "no"}, headers=H).status_code == 403
    assert v.get("/api/terms").status_code == 200
    users = c.get("/api/users").json()
    admin = next(u for u in users if u["username"] == "admin")
    assert c.delete(f"/api/users/{admin['id']}", headers=H).status_code == 400
