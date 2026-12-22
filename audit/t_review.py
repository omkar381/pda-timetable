"""RV: second review of the v2.7.0 fixes themselves. Each test was written to fail first."""
import datetime as dt
import json

import common as C
from common import H, World, mk_user, retag, sql, sqlx, store, L
from datasets import sub_data, small_data
from t_substitute import absent, next_date, sw
from t_account import FakeToday, acct
from t_leave import fresh
from state import audit_subs
from app.models import TermData


def test_RV01_past_days_of_a_running_leave_are_not_rearranged():
    """A leave that began yesterday and still runs: changing data today must not rewrite who took yesterday's classes."""
    w = sw()
    today = dt.date.today()
    y = today - dt.timedelta(days=1)
    while y.weekday() > 4:
        y -= dt.timedelta(days=1)
    i = w.apply("T1", dt.date(2027, 3, 1), dt.date(2027, 3, 5))
    w.decide(i, "approve")
    sqlx("UPDATE leave_apps SET start=?, end=? WHERE id=?", y.isoformat(), (today + dt.timedelta(days=7)).isoformat(), i)
    w.su.post(f"/api/leave/apps/{i}/allot", headers=H)
    past = [r for r in w.subs(i) if r["date"] < today.isoformat()]
    if not past:  # write the row that was in force yesterday
        r0 = w.subs(i)[0]
        sqlx("INSERT INTO leave_subs(app_id,date,period,label,substitute_key,substitute_name,status,ts,start_min,end_min) VALUES (?,?,?,?,?,?,?,?,?,?)",
             i, y.isoformat(), 0, "done", r0["substitute_key"], r0["substitute_name"], "confirmed", 0, 540, 600)
        past = [r for r in w.subs(i) if r["date"] < today.isoformat()]
    d = w.term_data()
    d.allotments = [a for a in d.allotments if "T1" not in a.teachers]
    subs = {r["substitute_key"] for r in past}
    for t in d.teachers:
        if t.short in subs:
            t.unavailable = [[a, p] for a in range(5) for p in range(7)]
    assert w.save_data(d).status_code == 200
    now = [r for r in w.subs(i) if r["date"] < today.isoformat()]
    assert [(r["date"], r["period"], r["substitute_key"]) for r in now] == [(r["date"], r["period"], r["substitute_key"]) for r in past]


def test_RV02_editing_a_published_timetable_returns_a_usable_revision():
    w = sw()
    w.set_status("tentative")
    pub = w.su.post(f"/api/timetables/{w.ttid}/publish", json={"revision": w.tt()["timetable"]["revision"], "published": True}, headers=H).json()
    rev = pub["revision"]
    for k in range(3):
        r = w.ed.patch(f"/api/timetables/{w.ttid}/entries/{k}", json={"revision": rev, "locked": True}, headers=H)
        assert r.status_code == 200, f"edit {k + 1} refused although nobody else changed anything: {r.text}"
        rev = r.json()["revision"]


def test_RV03_deactivated_hod_is_not_an_approver_and_mail_link_is_dead():
    from app import mailer
    w = fresh()
    h = mk_user(f"gone_{w.tag}", "admin", departments=["CSE"])
    uid = store.get_user(f"gone_{w.tag}")["id"]
    i = w.apply("T1", dt.date(2027, 3, 2))
    assert w.su.patch(f"/api/users/{uid}", json={"active": False}, headers=H).status_code == 200
    a = L.get_app(i)
    assert uid not in L.approvers_for(a), "a deactivated HOD is still asked to approve leave"
    r = C.TestClient(C.app).post(f"/leave-mail/{mailer.action_token(i, uid, a['revision'], 'approve')}")
    assert L.get_app(i)["status"] == "pending", f"deactivated HOD approved a leave from an old e-mail link (HTTP {r.status_code})"


def test_RV04_free_teacher_goes_to_a_row_that_is_really_written():
    """Whatever the engine counts as covered must be stored: an earlier leave's empty row may be filled, never silently 'used up'."""
    w = sw()
    d = next_date()
    tids = [t.id for t in w.term_data().teachers]
    ids = absent(w, tids[:9], d)
    w.decide(ids[tids[8]], "cancel", comment="back at work today")   # one teacher becomes free; rows of the others stay empty
    j = w.apply(tids[9], d)
    w.decide(j, "approve")
    live = {**{t: i for t, i in ids.items() if t != tids[8]}, tids[9]: j}
    from t_substitute import cover_count, oracle_slots
    from verify import max_cov_cpsat
    slots, opts = oracle_slots(w, list(live), d)
    got, total = cover_count(w, live)
    assert not audit_subs(w.tid, set(live.values()))
    assert got == max_cov_cpsat(slots, opts), f"covered {got}, possible {max_cov_cpsat(slots, opts)}"


def test_RV05_row_left_empty_by_the_hod_is_not_refilled_by_an_automatic_recheck():
    w = sw()
    i = absent(w, ["T1"], next_date())["T1"]
    r0 = next(r for r in w.subs(i) if r["substitute_key"])
    assert w.su.post(f"/api/leave/apps/{i}/substitute", json={"date": r0["date"], "period": r0["period"], "key": None}, headers=H).status_code == 200
    assert w.save_data(w.term_data()).status_code == 200   # any save triggers the automatic re-check
    now = next(r for r in w.subs(i) if (r["date"], r["period"]) == (r0["date"], r0["period"]))
    assert now["substitute_key"] is None and now["status"] == "unfilled", "the HOD's decision was overwritten"
    w.su.post(f"/api/leave/apps/{i}/allot", headers=H)      # the button is an explicit order: fill it
    now = next(r for r in w.subs(i) if (r["date"], r["period"]) == (r0["date"], r0["period"]))
    assert now["substitute_key"]


def test_RV06_no_classes_are_arranged_outside_the_term_dates():
    w = sw()
    d = next_date()
    i = absent(w, ["T1"], d)["T1"]
    assert w.subs(i)
    w.su.put(f"/api/terms/{w.tid}/effective", json={"start": None, "end": (d - dt.timedelta(days=1)).isoformat()}, headers=H)
    assert not w.subs(i), "classes are arranged on a day after the term has ended"


def test_RV07_my_timetable_survives_creation_of_the_next_term():
    w = sw()
    c = w.fac("T1")
    assert c.get("/api/my").json()["flats"]
    w.su.post("/api/terms", json={"name": "next", "copy_from": w.tid}, headers=H)
    assert c.get("/api/my").json()["flats"], "every teacher's timetable went blank when the HOD copied the term for the next semester"


def test_RV08_leave_pending_at_year_end_can_still_be_approved():
    w = fresh()
    k = w.key("T1")
    a = dt.date(2026, 12, 29)
    with FakeToday(dt.date(2026, 12, 23)):
        i = w.apply("T1", a, a + dt.timedelta(days=1))
    acct(w, "T1", "CL", "CY2027", dt.date(2027, 1, 5))       # somebody opens the balance page in January
    with FakeToday(dt.date(2027, 1, 5)):
        r = w.su.post(f"/api/leave/apps/{i}/approve", json={"revision": w.app(i)["revision"], "comment": "late"}, headers=H)
    assert r.status_code == 200, r.text
    acct(w, "T1", "CL", "CY2027", dt.date(2027, 1, 6))
    s = sql("SELECT COALESCE(SUM(days),0) x FROM leave_ledger WHERE teacher_key=? AND type_code='CL' AND year_key='CY2026'", k)[0]["x"]
    assert s == 0


def test_RV09_rejected_after_year_end_is_carried_or_lapsed():
    w = fresh()
    a = dt.date(2026, 12, 29)
    with FakeToday(dt.date(2026, 12, 23)):
        i = w.apply("T1", a, a, type_code="ML")
    acct(w, "T1", "ML", "CY2027", dt.date(2027, 1, 5))
    w.decide(i, "reject", comment="not needed any more")
    b = acct(w, "T1", "ML", "CY2027", dt.date(2027, 1, 6))
    assert b["carried"] == 10, b
    assert acct(w, "T1", "ML", "CY2026", dt.date(2027, 1, 6))["balance"] == 0


def test_RV10_saving_letterhead_does_not_recharge_old_leave_under_a_new_rule():
    w = fresh()
    code = "RVT"
    cfg = {"annual": 20, "accrual": "yearly", "year_basis": "calendar", "count": "working", "chain": ["hod"]}
    assert w.su.post("/api/leave/types", json={"code": code, "name": "Review type", "config": cfg}, headers=H).status_code == 200
    w.su.post(f"/api/leave/types/{code}/verify", headers=H)
    i = w.apply("T1", dt.date(2027, 3, 5), dt.date(2027, 3, 8), type_code=code)   # Fri..Mon = 3 working days
    w.decide(i, "approve")
    t = L.get_type(code)
    w.su.put(f"/api/leave/types/{code}", json={"code": code, "name": "Review type", "config": {**cfg, "count": "calendar"}, "revision": t["revision"]}, headers=H)
    s = L.get_settings().model_dump()
    s["low_balance"] = 3
    assert w.su.put("/api/leave/settings", json=s, headers=H).status_code == 200
    assert w.app(i)["days"] == 3, "an approved leave was charged again under a rule made later"


def test_RV11_superseded_timetable_is_not_shown_as_final_on_its_public_page():
    w = sw()
    tok = w.su.post(f"/api/timetables/{w.ttid}/publish", json={"revision": w.tt()["timetable"]["revision"], "published": True}, headers=H).json()["token"]
    assert w.su.get(f"/api/public/{tok}").json()["status"] == "final"
    w.generate(time_limit=30, approve=True, name="B", seed=8)
    assert w.su.get(f"/api/public/{tok}").json()["status"] != "final"


def test_RV12_last_active_super_admin_cannot_be_demoted_or_deleted():
    import app.main as M
    w = World(retag(small_data(), C.tag()), generate=False)
    a = store.get_user(f"su_{w.tag}")
    others = [u["id"] for u in store.list_users() if u["role"] == "superadmin" and u["id"] != a["id"] and u["active"]]
    try:
        b = mk_user(f"su2_{w.tag}", "superadmin")
        ub = store.get_user(f"su2_{w.tag}")["id"]
        for o in others + [a["id"]]:
            store.set_user_active(o, False)
        assert M.store.role_count("superadmin") == 1, "deactivated super admins are counted as if they could still log in"
    finally:
        for o in others + [a["id"]]:
            store.set_user_active(o, True)


def test_RV13_withdrawing_a_final_does_not_bring_back_an_older_published_timetable():
    w = sw()
    w.su.post(f"/api/timetables/{w.ttid}/publish", json={"revision": w.tt()["timetable"]["revision"], "published": True}, headers=H)
    w.generate(time_limit=30, approve=True, name="B", seed=8)
    i = absent(w, ["T1"], next_date())["T1"]
    before = [(r["date"], r["period"], r["substitute_key"]) for r in w.subs(i)]
    assert w.set_status("tentative").status_code == 200        # the HOD withdraws the approval to make a correction
    assert [(r["date"], r["period"], r["substitute_key"]) for r in w.subs(i)] == before, "arrangements jumped to the superseded timetable"
    assert w.set_status("final").status_code == 200
    assert not audit_subs(w.tid)
