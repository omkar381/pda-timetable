"""Problem reports and short permission (app/desk.py), and work that was deleted and can be brought back (app/trash.py)."""
import datetime as dt
import time
import uuid

import pytest

from app import desk, store, trash
from app import leave as L
from app.main import _inbox_router as R
from test_leave import H, build_env, mk_user
from test_substitute import engine

TAG = uuid.uuid4().hex[:5]


@pytest.fixture(scope="module")
def env():
    for t in store.list_terms():  # terms and teachers of earlier test files must not be counted here
        store.delete_term(t["id"])
    for u in store.list_users():
        if u["role"] == "faculty":
            store.delete_user(u["id"])
    e = build_env(TAG)
    e["t2"] = mk_user(f"t2_{TAG}", "faculty", teacher=f"T2{TAG}")
    e["ed"] = mk_user(f"ed_{TAG}", "editor")
    return e


def class_day(env, tid="T1", after=20):
    """A working day on which this teacher has a class: (date, slot)."""
    eng, d = engine(env), dt.date.today() + dt.timedelta(days=after)
    while True:
        s = eng.slots(tid, [d]) if d.weekday() != 6 else []
        if s:
            return d.isoformat(), s[0]
        d += dt.timedelta(days=1)


hm = lambda m: f"{m // 60:02d}:{m % 60:02d}"
notes = lambda c: [x["title"] for x in c.get("/api/notifications").json()["items"]]
box = lambda c, kind: [x for x in c.get("/api/inbox").json()["items"] if x["kind"] == kind]


def test_a_problem_goes_to_the_own_hod_and_back(env):
    t1, hod, other = env["t1"], env["hod_cse"], env["hod_ece"]
    r = t1.post("/api/requests/mine/problem", json={"about": "room", "place": "LH21", "text": "The projector does not start."}, headers=H)
    assert r.status_code == 200, r.text
    rid = r.json()["id"]
    x = box(hod, "problem")[0]
    assert x["title"] == "Problem in LH21" and x["request"]["text"] == "The projector does not start." and not x["bulk"]
    assert not box(other, "problem") and any("LH21" in n for n in notes(hod))
    # a message keeps it open, the solution closes it
    rev = x["request"]["revision"]
    assert hod.post(f"/api/requests/{rid}/answer", json={"revision": rev, "action": "message", "text": "The technician comes today."}, headers=H).status_code == 200
    assert hod.post(f"/api/requests/{rid}/answer", json={"revision": rev, "action": "solve", "text": ""}, headers=H).status_code == 409  # an old page
    assert hod.post(f"/api/requests/{rid}/answer", json={"revision": rev + 1, "action": "solve", "text": ""}, headers=H).status_code == 200
    assert not box(hod, "problem")
    mine = t1.get("/api/requests/mine").json()["items"][0]
    assert mine["status"] == "solved" and [h["what"] for h in mine["log"]] == ["sent", "message", "solve"]
    assert any("solved" in n.lower() for n in notes(t1))
    assert hod.post(f"/api/requests/{rid}/answer", json={"revision": rev + 2, "action": "solve", "text": ""}, headers=H).status_code == 409  # decided once


def test_problem_rules(env):
    t1, hod = env["t1"], env["hod_cse"]
    post = lambda **k: t1.post("/api/requests/mine/problem", json={"about": "room", "place": "LH1", "text": "The fan is broken.", **k}, headers=H).status_code
    assert post(text="  x ") in (400, 422) and post(about="money") == 422 and post(place="") == 400
    assert t1.post("/api/requests/mine/problem", json={"about": "timetable", "place": "", "text": "My Tuesday class is missing."}, headers=H).status_code == 200
    assert hod.post("/api/requests/mine/problem", json={"about": "room", "place": "LH1", "text": "The fan is broken."}, headers=H).status_code == 400  # teachers only
    rid = t1.get("/api/requests/mine").json()["items"][0]["id"]
    assert env["t2"].post(f"/api/requests/mine/{rid}/withdraw", headers=H).status_code == 404  # not hers
    assert not any(x["id"] == rid for x in env["t2"].get("/api/requests/mine").json()["items"])
    assert env["t2"].get("/api/requests").status_code == 403 and env["ed"].get("/api/requests").status_code == 403
    assert env["hod_ece"].post(f"/api/requests/{rid}/answer", json={"revision": 1, "action": "solve", "text": ""}, headers=H).status_code == 404
    assert hod.post(f"/api/requests/{rid}/answer", json={"revision": 1, "action": "approve", "text": ""}, headers=H).status_code == 400  # a problem is not approved
    assert t1.post(f"/api/requests/mine/{rid}/withdraw", headers=H).status_code == 200
    assert not box(hod, "problem")
    # a teacher cannot flood the HOD
    codes = [post(place=f"R{i}") for i in range(desk.MAX_OPEN + 1)]
    assert codes[-1] == 409 and codes[0] == 200
    for x in t1.get("/api/requests/mine").json()["items"]:
        if x["status"] == "open":
            t1.post(f"/api/requests/mine/{x['id']}/withdraw", headers=H)


def test_short_permission(env):
    t1, hod = env["t1"], env["hod_cse"]
    day, s = class_day(env)
    info = t1.get("/api/requests/mine/time", params={"date": day, "start": hm(s.start), "end": hm(s.end)}).json()
    assert info["ok"] and len(info["classes"]) == 1 and info["month"] == 0
    r = t1.post("/api/requests/mine/permission", json={"date": day, "start": hm(s.start), "end": hm(s.end), "text": "Bank work"}, headers=H)
    assert r.status_code == 200, r.text
    rid = r.json()["id"]
    x = box(hod, "permission")[0]
    assert x["date"] == day and x["problems"] and x["request"]["classes"][0]["label"] == s.label
    # a second one at the same time is refused
    assert t1.post("/api/requests/mine/permission", json={"date": day, "start": hm(s.start + 10), "end": hm(s.end + 30), "text": "Bank work"}, headers=H).status_code == 409
    assert hod.post(f"/api/requests/{rid}/answer", json={"revision": 1, "action": "reject", "text": ""}, headers=H).status_code == 400  # a no needs a reason
    assert hod.post(f"/api/requests/{rid}/answer", json={"revision": 1, "action": "approve", "text": ""}, headers=H).status_code == 200
    assert t1.get("/api/requests/mine").json()["items"][0]["status"] == "approved" and any("permission" in n.lower() for n in notes(t1))
    # T1 is away at that time: nobody can give a class of T2 to T1 then
    assert desk.away_rows() == [(f"T1{TAG}", day, s.start, s.end)]
    # an approved one can still be given back by the teacher
    assert t1.post(f"/api/requests/mine/{rid}/withdraw", headers=H).status_code == 200
    assert not desk.away_rows() and any("not needed" in n.lower() for n in notes(hod))


def test_a_teacher_with_permission_is_not_free(env):
    eng, d = engine(env), dt.date.today() + dt.timedelta(days=21)
    t1, hod, t2 = env["t1"], env["hod_cse"], env["t2"]
    free = lambda day, start: {f["key"] for x in t2.get("/api/leave/me/cover", params={"start": day, "end": day, "half": ""}).json()["slots"] if x["start"] == start for f in x["free"]}
    for _ in range(60):
        day = d.isoformat()
        s = next((s for s in (eng.slots("T2", [d]) if d.weekday() != 6 else []) if f"T1{TAG}" in free(day, s.start)), None)
        if s:
            break
        d += dt.timedelta(days=1)
    else:
        pytest.skip("T1 is never free when T2 teaches in this timetable")
    rid = t1.post("/api/requests/mine/permission", json={"date": day, "start": hm(s.start), "end": hm(s.end), "text": "Bank work"}, headers=H).json()["id"]
    assert f"T1{TAG}" in free(day, s.start)  # only asked for
    hod.post(f"/api/requests/{rid}/answer", json={"revision": 1, "action": "approve", "text": ""}, headers=H)
    assert f"T1{TAG}" not in free(day, s.start)


def test_permission_times(env):
    t1 = env["t1"]
    day, s = class_day(env, after=30)
    post = lambda **k: t1.post("/api/requests/mine/permission", json={"date": day, "start": "10:00", "end": "11:00", "text": "Bank work", **k}, headers=H).status_code
    assert post(end="10:00") == 400 and post(end="09:00") == 400 and post(start="25:00") in (400, 422) and post(start="7") in (400, 422)
    assert post(date="2020-01-06") == 400 and post(date=(dt.date.today() + dt.timedelta(days=200)).isoformat()) == 400 and post(date="2027-02-30") == 400
    sunday = dt.date.today() + dt.timedelta(days=(6 - dt.date.today().weekday()) % 7 + 7)
    assert post(date=sunday.isoformat()) == 400 and post(text="") in (400, 422)
    # the day has gone by without an answer: it no longer waits for the HOD
    rid = t1.post("/api/requests/mine/permission", json={"date": day, "start": "10:00", "end": "11:00", "text": "Bank work"}, headers=H).json()["id"]
    assert box(env["hod_cse"], "permission")
    with store.conn() as c:
        c.execute("UPDATE office_requests SET date='2020-01-06' WHERE id=?", (rid,))
    assert not box(env["hod_cse"], "permission")
    assert next(x for x in t1.get("/api/requests/mine").json()["items"] if x["id"] == rid)["over"]


def test_the_list_of_the_office_and_the_principal(env):
    env["t1"].post("/api/requests/mine/problem", json={"about": "lab", "place": "L1", "text": "Six computers do not start."}, headers=H)
    rows = env["hod_cse"].get("/api/requests").json()["items"]
    assert rows and all(x["teacher_name"] for x in rows)
    assert not env["hod_ece"].get("/api/requests").json()["items"]
    p = env["prin"]
    assert p.get("/api/requests").json()["items"] and not box(p, "problem")  # may look, is not asked
    x = rows[0]
    assert p.post(f"/api/requests/{x['id']}/answer", json={"revision": x["revision"], "action": "solve", "text": ""}, headers=H).status_code == 403


# ------------------------------------------------------------------ deleted work


def test_a_deleted_term_comes_back_whole(env):
    su, tid = env["su"], env["term"]
    before = {k: su.get(f"/api/terms/{tid}{k}").json() for k in ("", "/timetables")}
    assert env["ed"].delete(f"/api/terms/{tid}", headers=H).status_code == 403
    assert env["hod_cse"].delete(f"/api/terms/{tid}", headers=H).status_code == 200
    assert su.get(f"/api/terms/{tid}").status_code == 404
    x = next(x for x in su.get("/api/trash").json()["items"] if x["kind"] == "term")
    assert x["name"] == f"Leave term {TAG}" and x["deleted_by"] == f"hodcse_{TAG}" and x["days_left"] == trash.KEEP_DAYS and "rows" not in x
    assert env["ed"].post(f"/api/trash/{x['id']}/restore", headers=H).status_code == 403  # a term: the HOD
    assert env["t1"].get("/api/trash").status_code == 403
    r = env["hod_cse"].post(f"/api/trash/{x['id']}/restore", headers=H)
    assert r.status_code == 200, r.text
    after = {k: su.get(f"/api/terms/{tid}{k}").json() for k in ("", "/timetables")}
    assert after == before
    assert not any(y["id"] == x["id"] for y in su.get("/api/trash").json()["items"])
    assert su.post(f"/api/trash/{x['id']}/restore", headers=H).status_code == 404


def test_timetable_examination_and_seating_come_back(env):
    su, tid = env["su"], env["term"]
    tt = su.get(f"/api/terms/{tid}/timetables").json()
    tt = (tt["timetables"] if isinstance(tt, dict) else tt)[0]["id"]
    cid = su.post(f"/api/timetables/{tt}/copy", json={"name": "Second try"}, headers=H).json()["id"]
    assert env["ed"].delete(f"/api/timetables/{cid}", headers=H).status_code == 200
    x = su.get("/api/trash").json()["items"][0]
    assert (x["kind"], x["name"]) == ("timetable", "Second try")
    # its term is gone as well: first the term
    su.delete(f"/api/terms/{tid}", headers=H)
    assert su.post(f"/api/trash/{x['id']}/restore", headers=H).status_code == 409
    term = next(y for y in su.get("/api/trash").json()["items"] if y["kind"] == "term")
    assert su.post(f"/api/trash/{term['id']}/restore", headers=H).status_code == 200
    assert env["ed"].post(f"/api/trash/{x['id']}/restore", headers=H).status_code == 200
    assert su.get(f"/api/timetables/{cid}").json()["timetable"]["name"] == "Second try"


def test_final_must_be_approved_again_when_another_was_approved_meanwhile(env):
    su, tid = env["su"], env["term"]
    su.delete(f"/api/terms/{tid}", headers=H)
    x = next(y for y in su.get("/api/trash").json()["items"] if y["kind"] == "term")
    new = store.create_term("New term", {})
    ttid = store.create_timetable(new, "New", "generated", [], [], {"approved_at": time.time() + 1})
    with store.conn() as c:
        c.execute("UPDATE timetables SET status='final' WHERE id=?", (ttid,))
    r = su.post(f"/api/trash/{x['id']}/restore", headers=H).json()
    assert r["note"]
    with store.conn() as c:
        assert {s for (s,) in map(tuple, c.execute("SELECT status FROM timetables WHERE term_id=?", (tid,)))} <= {"tentative", "draft"}
    store.delete_term(new)


def test_after_thirty_days_it_is_gone(env):
    su = env["su"]
    with store.conn() as c:
        c.execute("INSERT INTO trash(kind, name, term_id, rows, deleted_at, deleted_by) VALUES ('timetable','Old',NULL,'{}',?, 'x')", (time.time() - (trash.KEEP_DAYS + 1) * 86400,))
    assert not any(x["name"] == "Old" for x in su.get("/api/trash").json()["items"])


def test_the_office_page_is_not_public(env):
    from fastapi.testclient import TestClient

    from app.main import app
    c = TestClient(app)
    assert c.get("/api/trash").status_code == 401 and c.get("/api/requests").status_code == 401 and c.get("/openapi.json").status_code == 404
    # numbers that no database can hold are a wrong request, not a server error
    assert env["su"].post("/api/notifications/read", json={"id": 10 ** 30}, headers=H).status_code == 400
