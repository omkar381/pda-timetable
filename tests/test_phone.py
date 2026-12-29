"""What the teachers' phone app reads: each day as it really is, and the requests a teacher has already answered."""
import datetime as dt
import uuid

import pytest

from app import leave as L
from app import store
from app.models import Room
from test_cover import answer, ask, inbox, state
from test_leave import H, apply, build_env, mk_user
from test_substitute import day_with_classes, engine

TAG = uuid.uuid4().hex[:5]


@pytest.fixture(scope="module")
def env():
    e = build_env(TAG)
    L.save_settings(L.get_settings().model_copy(update={"cover_consent": True}))
    e["people"] = {f"T1{TAG}": e["t1"], f"T4{TAG}": e["t4"]}
    yield e
    L.save_settings(L.get_settings().model_copy(update={"cover_consent": False}))
    for u in store.list_users():  # the teachers of this file are not counted by the tests that come after it
        if u["username"].endswith(f"_{TAG}") or str(u.get("teacher") or "").endswith(TAG):
            store.delete_user(u["id"])


def who(env, key):
    if key not in env["people"]:
        env["people"][key] = mk_user(f"{key[:2].lower()}_{TAG}", "faculty", teacher=key)
    return env["people"][key]


def days(c, a, b=None, expect=200):
    r = c.get(f"/api/leave/me/days?start={a}&end={b or a}")
    assert r.status_code == expect, r.text
    return r.json()


def test_a_normal_day_a_holiday_and_a_sunday(env):
    d = day_with_classes(engine(env), "T1", 2, after=20)
    r = days(env["t1"], d)
    want = engine(env).slots("T1", [d])
    [day] = r["days"]
    assert day["date"] == d.isoformat() and not day["off"] and not day["leave"]
    assert [(x["start"], x["label"], x["rooms"]) for x in day["items"]] == [(s.start, s.label, s.rooms_text) for s in want]
    assert day["items"][0]["name"] and r["subjects"]
    h = env["su"].post("/api/leave/holidays", json={"date": d.isoformat(), "name": f"Festival {TAG}"}, headers=H)
    assert h.status_code == 200, h.text
    try:
        [day] = days(env["t1"], d)["days"]
        assert day["off"] == f"Festival {TAG}" and day["items"] == []
    finally:
        hid = next(x["id"] for x in L.list_holidays() if x["date"] == d.isoformat())
        env["su"].delete(f"/api/leave/holidays/{hid}", headers=H)
    sun = d + dt.timedelta(days=6 - d.weekday())
    assert days(env["t1"], sun)["days"][0]["off"] == "Sunday"


def test_a_week_is_whole_and_long_ranges_are_refused(env):
    a = dt.date.today()
    assert [x["date"] for x in days(env["t1"], a, a + dt.timedelta(days=6))["days"]] == [(a + dt.timedelta(days=i)).isoformat() for i in range(7)]
    days(env["t1"], a, a + dt.timedelta(days=90), expect=400)
    days(env["t1"], a, a - dt.timedelta(days=1), expect=400)
    days(env["t1"], "tomorrow", a, expect=400)


def test_leave_gives_the_classes_away_and_the_colleague_sees_them(env):
    c = env["t1"]
    d = day_with_classes(engine(env), "T1", 1, after=30).isoformat()
    for x in state(c, d)["slots"]:
        k = x["free"][0]["key"]
        ask(c, d, [(x, k)])
        answer(who(env, k), [r["id"] for r in inbox(who(env, k)) if r["status"] == "asked"])
    taken = state(c, d)["slots"]
    r = apply(c, start=d, end=d)
    assert r.status_code == 200, r.text
    # waiting for the HOD: nothing has changed yet
    [day] = days(c, d)["days"]
    assert not day["leave"] and len(day["items"]) == len(taken)
    a = env["hod_cse"].get(f"/api/leave/apps/{r.json()['id']}").json()
    assert env["hod_cse"].post(f"/api/leave/apps/{a['id']}/approve", json={"revision": a["revision"], "comment": ""}, headers=H).status_code == 200
    [day] = days(c, d)["days"]
    assert day["leave"]["code"] == "CL" and day["items"] == []
    x = taken[0]
    k = next(q["colleague_key"] for q in x["requests"] if q["status"] == "accepted")
    got = [i for i in days(who(env, k), d)["days"][0]["items"] if i["kind"] == "cover"]
    assert (x["start"], x["label"]) in [(i["start"], i["label"]) for i in got]
    assert got[0]["for"] and got[0]["name"]
    done = who(env, k).get("/api/leave/me/requests/answered").json()
    assert any(q["date"] == d and q["status"] == "accepted" for q in done)


def test_half_a_day_of_leave_keeps_the_other_half(env):
    eng = engine(env)  # (the generated timetable may leave all afternoons free, so the half with classes is the one that is kept)
    for i, (gone, kept) in enumerate((("AN", "FN"), ("FN", "AN"))):
        d = dt.date.today() + dt.timedelta(days=40 + 20 * i)
        while not (d.weekday() < 6 and eng.slots("T1", [d], "FN")):
            d += dt.timedelta(days=1)
        L.save_settings(L.get_settings().model_copy(update={"cover_consent": False}))
        try:
            r = apply(env["t1"], start=d.isoformat(), end=d.isoformat(), half=gone)
            assert r.status_code == 200, r.text
            assert env["hod_cse"].post(f"/api/leave/apps/{r.json()['id']}/approve", json={"revision": r.json()["app"]["revision"], "comment": ""}, headers=H).status_code == 200
        finally:
            L.save_settings(L.get_settings().model_copy(update={"cover_consent": True}))
        [day] = days(env["t1"], d)["days"]
        assert day["leave"]["half"] == gone
        assert [x["start"] for x in day["items"]] == [s.start for s in eng.slots("T1", [d], kept)]


def test_answered_requests_are_private_and_newest_first(env):
    c = env["t1"]
    d = day_with_classes(engine(env), "T1", 1, after=85).isoformat()
    x = state(c, d)["slots"][0]
    k = x["free"][0]["key"]
    ask(c, d, [(x, k)])
    me = who(env, k)
    assert not any(q["date"] == d for q in me.get("/api/leave/me/requests/answered").json())  # still open
    answer(me, [q["id"] for q in inbox(me) if q["status"] == "asked" and q["date"] == d], accept=False)
    rows = me.get("/api/leave/me/requests/answered").json()
    assert rows[0]["date"] == d and rows[0]["status"] == "declined" and rows[0]["asker_name"]
    assert not any(q["date"] == d for q in c.get("/api/leave/me/requests/answered").json())
    assert env["hod_cse"].get("/api/leave/me/requests/answered").status_code == 400
    assert env["hod_cse"].get(f"/api/leave/me/days?start={d}&end={d}").status_code == 400


def test_an_examination_replaces_the_classes_of_that_time(env):
    """Last in this file: it adds an examination to the term."""
    d = day_with_classes(engine(env), "T1", 1, after=100)
    t = store.get_term(env["term"])
    data = env["data"].model_copy(deep=True)
    data.rooms += [Room(id=f"H{i}", name=f"H{i}", capacity=70) for i in (3, 4)]  # a hall for each half section
    for i, x in enumerate(data.sections):
        x.semester, x.test_rooms = "3", [f"H{2 * i + 1}", f"H{2 * i + 2}"]
    store.save_term_data(env["term"], data.model_dump(), t["revision"])
    r = env["su"].post(f"/api/terms/{env['term']}/tests", json={"name": "IA 1: first", "dates": [(d + dt.timedelta(days=i)).isoformat() for i in range(4)], "semesters": ["3"]}, headers=H)
    assert r.status_code == 200, r.text
    placed = [x for x in r.json()["rows"] if x.get("date")]
    assert placed, r.json()["messages"]
    hm = lambda t: int(t.split(":")[0]) * 60 + int(t.split(":")[1])
    seen = 0
    for i in range(1, 7):
        for day in days(who(env, f"T{i}{TAG}"), d, d + dt.timedelta(days=3))["days"]:
            rows = [x for x in placed if x["date"] == day["date"]]
            duties = [x for x in day["items"] if x["kind"] == "exam"]
            assert sorted(x["start"] for x in duties) == sorted(hm(x["start"]) for x in rows if x["staff"] == f"T{i}" or f"T{i}" in x["invig"])
            for x in duties:
                seen += 1
                assert x["role"] in ("Invigilator", "Concerned staff") and x["test"] == "IA 1: first" and x["label"] in {y["subject"] for y in rows} and "(" not in x["label"]
            for x in day["items"]:
                if x["kind"] == "class":
                    assert not any(hm(y["start"]) < x["end"] and x["start"] < hm(y["end"]) for y in rows), "a class is shown during the examination"
    assert seen, "nobody has a duty"
