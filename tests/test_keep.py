"""Prepared timetables are kept between requests, and every change of a term, a timetable or an examination is seen at once."""
import datetime as dt

import pytest

from app import keep, store
from test_leave import H, build_env, mk_user, nxt

TAG = "kp"


@pytest.fixture(scope="module")
def env():
    e = build_env(TAG)
    yield e
    for u in store.list_users():
        if u["username"].endswith(f"_{TAG}") or str(u.get("teacher") or "").endswith(TAG):
            store.delete_user(u["id"])


def test_changes_are_seen_at_once(env):
    t1, su, tid = env["t1"], env["su"], env["term"]
    a = t1.get("/api/my").json()
    assert a == t1.get("/api/my").json() and a["flats"]
    kept = keep.current()
    assert kept is keep.current() and ("term", tid) in kept
    # a new name of the term and of a hall
    store.rename_term(tid, "Renamed term")
    assert keep.current() is not kept and t1.get("/api/my").json()["term"]["name"] == "Renamed term"
    t = store.get_term(tid)
    t["data"]["rooms"][0]["name"] = "New hall"
    store.save_term_data(tid, t["data"], t["revision"])
    assert "New hall" in t1.get("/api/my").json()["names"]["room"].values()
    # a class taken away from the timetable is gone from the page and from the leave form
    tt = store.get_timetable(store.in_force(store.list_timetables(tid))["id"])
    monday = nxt(0)
    week = f"/api/leave/me/days?start={monday}&end={monday + dt.timedelta(days=5)}"
    n = lambda: sum(len(d["items"]) for d in t1.get(week).json()["days"])
    before = n()
    assert before > 0
    mine = [f for f in a["flats"]]
    ids = {f["entry"] for f in mine[:1]}
    left = [e for i, e in enumerate(tt["entries"]) if e.get("id", i) not in ids and i not in ids]
    assert len(left) == len(tt["entries"]) - 1
    store.update_timetable(tt["id"], tt["revision"], entries=left)
    assert len(t1.get("/api/my").json()["flats"]) < len(mine) and n() < before
    # dates of the term: over since yesterday, so there are no classes
    store.set_term_dates(tid, "2020-01-01", (dt.date.today() - dt.timedelta(days=1)).isoformat())
    assert n() == 0
    store.set_term_dates(tid, None, None)
    assert n() > 0
    # taken back to a draft: no timetable in force
    r = store.get_timetable(tt["id"])
    store.update_timetable(r["id"], r["revision"], status="draft")
    assert t1.get("/api/my").json()["timetable"] is None and n() == 0
    assert su.get("/api/terms").status_code == 200


def test_two_teachers_do_not_get_each_others_page(env):
    t4 = env["t4"]
    a, b = env["t1"].get("/api/my").json(), t4.get("/api/my").json()
    assert a["teacher"]["id"] != b["teacher"]["id"]


def test_a_changed_password_ends_the_other_browsers(env):
    from fastapi.testclient import TestClient

    from app.main import app
    c = mk_user(f"pw_{TAG}", "viewer")
    other = TestClient(app)
    assert other.post("/api/login", json={"username": f"pw_{TAG}", "password": "leave-pass-123"}, headers=H).status_code == 200
    assert other.get("/api/me").status_code == 200
    assert c.post("/api/me/password", json={"old": "leave-pass-123", "new": "another-pass-9"}, headers=H).status_code == 200
    assert c.get("/api/me").status_code == 200 and other.get("/api/me").status_code == 401
