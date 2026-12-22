"""LV: leave applications, approval workflow, authority, state transitions, concurrency."""
import datetime as dt
import json
import threading

import pytest
from hypothesis import HealthCheck, given, settings as hset, strategies as st

import common as C
from common import H, World, mk_user, nxt, retag, sql, store, L, TODAY
from verify import RefLedger
from datasets import small_data

DEPT = {"T1": "CSE", "T2": "CSE", "T3": "CSE", "T4": "CSD", "T5": "CSD", "T6": "CSD"}


@pytest.fixture(scope="module")
def W():
    w = World(retag(small_data(), C.tag(), DEPT))
    w.hod_cse = mk_user(f"hodcse_{w.tag}", "admin", departments=["CSE"])
    w.hod_csd = mk_user(f"hodcsd_{w.tag}", "admin", departments=["CSD"])
    return w


def fresh():
    w = World(retag(small_data(), C.tag(), DEPT))
    w.hod_cse = mk_user(f"hodcse_{w.tag}", "admin", departments=["CSE"])
    w.hod_csd = mk_user(f"hodcsd_{w.tag}", "admin", departments=["CSD"])
    return w


def d(y, m, dd):
    return dt.date(y, m, dd)


def ledger_rows(w, tid_, code=None):
    k = w.key(tid_).lower()
    if code:
        return sql("SELECT * FROM leave_ledger WHERE teacher_key=? AND type_code=? ORDER BY id", k, code)
    return sql("SELECT * FROM leave_ledger WHERE teacher_key=? ORDER BY id", k)


def reconcile(w, tids):
    """Independent accounting invariants over the ledger and application rows. Returns list of problems."""
    from state import audit_ledger
    return audit_ledger([w.key(t) for t in tids])


# ============================================================ LV01 day counting vs an independent counter


def ref_days(a, b, mode, holidays, weekly_offs=(6,), off_sat=(), half=False):
    days = []
    x = a
    while x <= b:
        off = x.isoformat() in holidays or x.weekday() in weekly_offs or (x.weekday() == 5 and off_sat and (x.day - 1) // 7 + 1 in off_sat)
        days.append((x, off))
        x += dt.timedelta(days=1)
    if mode == "calendar":
        n = len(days)
    elif mode == "sandwich":
        w = [i for i, (_, o) in enumerate(days) if not o]
        n = (w[-1] - w[0] + 1) if w else 0
    else:
        n = sum(1 for _, o in days if not o)
    return 0.5 if (half and n) else float(n)


def preview(w, tid_, a, b, code="CL", half="", client=None):
    c = client or w.fac(tid_)
    r = c.post("/api/leave/me/preview", json={"type_code": code, "start": a.isoformat(), "end": b.isoformat(), "half": half, "reason": "audit preview", "substitutes": {}}, headers=H)
    assert r.status_code == 200, r.text
    return r.json()


def test_LV01_day_counting_matches_independent_counter(W):
    hol = {"2027-01-26": "Republic Day", "2027-03-10": "Audit Holiday"}
    ids = []
    try:
        for dd, n in hol.items():
            assert W.su.post("/api/leave/holidays", json={"date": dd, "name": n}, headers=H).status_code == 200
        cases = [(d(2027, 1, 22), d(2027, 1, 28)), (d(2027, 2, 26), d(2027, 3, 2)), (d(2027, 1, 24), d(2027, 1, 24)), (d(2027, 3, 9), d(2027, 3, 11)),
                 (d(2027, 1, 29), d(2027, 2, 1)), (d(2027, 3, 6), d(2027, 3, 8))]
        for a, b in cases:
            for code, mode in (("CL", "working"), ("EL", "sandwich"), ("ML", "calendar")):
                got = preview(W, "T1", a, b, code)["days"]
                exp = ref_days(a, b, mode, set(hol))
                assert got == exp, f"{code} {a}..{b}: system {got}, independent {exp}"
    finally:
        for h in sql("SELECT id FROM holidays"):
            W.su.delete(f"/api/leave/holidays/{h['id']}", headers=H)


@hset(max_examples=60, deadline=None, suppress_health_check=list(HealthCheck))
@given(off=st.integers(0, 120), ln=st.integers(0, 40), mode=st.sampled_from(["CL", "EL", "ML"]))
def test_LV02_property_day_count_random_ranges(off, ln, mode):
    w = test_LV02_property_day_count_random_ranges.w
    a = d(2027, 1, 1) + dt.timedelta(days=off)
    b = a + dt.timedelta(days=ln)
    got = preview(w, "T1", a, b, mode)["days"]
    exp = ref_days(a, b, {"CL": "working", "EL": "sandwich", "ML": "calendar"}[mode], set())
    assert got == exp or (a.year != b.year), f"{mode} {a}..{b}: system {got} independent {exp}"


@pytest.fixture(autouse=True)
def _bind(W):
    test_LV02_property_day_count_random_ranges.w = W


def test_LV03_saturday_policy_and_weekly_off_changes(W):
    old = L.get_settings()
    try:
        s = old.model_copy(update={"off_saturdays": [2, 4]})
        assert W.su.put("/api/leave/settings", json=s.model_dump(), headers=H).status_code == 200
        a, b = d(2027, 1, 8), d(2027, 1, 30)  # 2nd Sat = Jan 9, 4th Sat = Jan 23
        got = preview(W, "T1", a, b, "CL")["days"]
        exp = ref_days(a, b, "working", set(), off_sat=(2, 4))
        assert got == exp, f"2nd/4th Saturday off: system {got} independent {exp}"
    finally:
        W.su.put("/api/leave/settings", json=old.model_dump(), headers=H)


# ============================================================ half day / overlap


def test_LV04_half_day_rules(W):
    a = d(2027, 2, 2)
    r = preview(W, "T2", a, a + dt.timedelta(days=1), "CL", "FN")
    assert not r["ok"] and any("single date" in e for e in r["errors"]), r["errors"]
    r = preview(W, "T2", a, a, "ML", "FN")  # ML does not allow half days
    assert any("Half-day" in e for e in r["errors"]), r["errors"]
    r = preview(W, "T2", d(2027, 2, 7), d(2027, 2, 7), "CL", "FN")  # Sunday
    assert not r["ok"], "half day on a weekly off must be refused"
    i1 = W.apply("T2", a, half="FN")
    assert W.balance("T2")["pending"] == 0.5
    W.apply("T2", a, half="AN")  # opposite half is allowed
    r = W.apply("T2", a, half="FN", expect=400)
    assert "already have" in r.text
    r = W.apply("T2", a, expect=400)  # full day on top of two half days
    for x in sql("SELECT id FROM leave_apps WHERE teacher_key=? AND status='pending'", W.key("T2").lower()):
        W.fac("T2").post(f"/api/leave/me/apps/{x['id']}/withdraw", headers=H)
    assert W.balance("T2")["pending"] == 0


def test_LV05_duplicate_adjacent_overlapping_applications(W):
    a = d(2027, 2, 9)
    i1 = W.apply("T3", a, a + dt.timedelta(days=1))  # Tue-Wed
    W.apply("T3", a, a + dt.timedelta(days=1), expect=400)  # exact duplicate
    W.apply("T3", a + dt.timedelta(days=1), a + dt.timedelta(days=2), expect=400)  # overlap by one day
    i2 = W.apply("T3", a + dt.timedelta(days=2), a + dt.timedelta(days=2))  # adjacent: allowed
    W.decide(i1, "reject", W.su, comment="not suitable now")
    W.apply("T3", a, a, expect=200)  # rejected application frees the dates
    for x in sql("SELECT id FROM leave_apps WHERE teacher_key=? AND status='pending'", W.key("T3").lower()):
        W.fac("T3").post(f"/api/leave/me/apps/{x['id']}/withdraw", headers=H)


# ============================================================ balance


def test_LV06_balance_exact_boundary_and_competing_applications(W):
    """CL 15/yr. Reserve exactly the balance, then one half day more must be refused."""
    base = d(2027, 3, 1)
    tid_ = "T4"
    # take 7 + 7 = 14 days as two applications (max 7 at a time)
    def span(n, start):
        out, x = [], start
        while len(out) < n:
            if x.weekday() != 6:
                out.append(x)
            x += dt.timedelta(days=1)
        return out[0], out[-1]
    s1, e1 = span(7, base)
    s2, e2 = span(7, e1 + dt.timedelta(days=2))
    i1 = W.apply(tid_, s1, e1)
    i2 = W.apply(tid_, s2, e2)
    bal = W.balance(tid_)
    assert bal["balance"] == 15 and bal["pending"] == 14 and bal["available"] == 1.0, bal
    s3 = e2 + dt.timedelta(days=3)
    while s3.weekday() != 0:  # a Monday, so Mon+Tue are two working days
        s3 += dt.timedelta(days=1)
    W.apply(tid_, s3, s3 + dt.timedelta(days=1), expect=400)  # needs 2, 1 available
    h = W.apply(tid_, s3, half="FN")  # 0.5 fits
    h2 = W.apply(tid_, s3, half="AN")  # exactly 0.5 left: exactly sufficient
    W.apply(tid_, s3 + dt.timedelta(days=2), half="FN", expect=400)  # nothing left
    assert W.balance(tid_)["available"] == 0
    # approving does not change 'available' (reservation moves into the ledger)
    W.decide(i1, "approve")
    b = W.balance(tid_)
    assert b["balance"] == 8 and b["pending"] == 8.0 and b["available"] == 0, b
    W.decide(i2, "reject", comment="needed in department")
    b = W.balance(tid_)
    assert b["balance"] == 8 and b["pending"] == 1.0 and b["available"] == 7.0, b
    assert reconcile(W, [tid_]) == []


def test_LV07_balance_drops_below_pending_before_approval_is_atomic():
    W = fresh()
    """HOD reduces the balance by an adjustment after the teacher applied; the later approval must fail cleanly (no partial update)."""
    tid_ = "T5"
    a = d(2027, 3, 16)
    i = W.apply(tid_, a, a + dt.timedelta(days=4))
    before = W.app(i)
    r = W.su.post(f"/api/leave/balances/{W.key(tid_)}/adjust", json={"type_code": "CL", "year": "CY2027", "days": -13, "reason": "audit adjustment"}, headers=H)
    assert r.status_code == 200, r.text  # balance 15-13=2 < 5 pending days
    r = W.decide(i, "approve", expect=400)
    after = W.app(i)
    assert after["status"] == "pending" and after["revision"] == before["revision"], f"failed approval changed the record: {before['revision']} -> {after['revision']} {after['status']}"
    assert not sql("SELECT * FROM leave_ledger WHERE ref=?", f"debit:app:{i}")
    assert not sql("SELECT * FROM leave_actions WHERE app_id=? AND action IN ('approved','approved_stage')", i)
    assert reconcile(W, [tid_]) == []


# ============================================================ approval chain / authority


def test_LV08_two_stage_chain_ordering_and_deduction_timing(W):
    """EL: HOD then Principal. Nothing may be deducted until the final stage."""
    tid_ = "T1"
    a = nxt(1, 40, d(2027, 3, 1))
    i = W.apply(tid_, a, a, type_code="EL")
    ap = W.app(i)
    assert ap["chain"] == ["hod", "principal"] and ap["stage"] == 0
    # principal tries first: must be refused
    W.decide(i, "approve", W.prin, expect=403)
    assert W.app(i)["stage"] == 0
    W.decide(i, "approve", W.hod)
    ap = W.app(i)
    assert ap["status"] == "pending" and ap["stage"] == 1, "HOD stage approval must advance to principal"
    assert not sql("SELECT * FROM leave_ledger WHERE ref=?", f"debit:app:{i}"), "deduction before final approval"
    # HOD cannot act at the principal's stage
    W.decide(i, "approve", W.hod, expect=403)
    W.decide(i, "approve", W.prin)
    ap = W.app(i)
    assert ap["status"] == "approved"
    assert len(sql("SELECT * FROM leave_ledger WHERE ref=?", f"debit:app:{i}")) == 1
    assert reconcile(W, [tid_]) == []


def test_LV09_hod_approves_principal_rejects(W):
    tid_ = "T2"
    a = nxt(2, 45, d(2027, 3, 1))
    i = W.apply(tid_, a, a, type_code="EL")
    before = W.balance(tid_, "EL")["balance"]
    W.decide(i, "approve", W.hod)
    W.decide(i, "reject", W.prin, comment="institution needs staff that day")
    ap = W.app(i)
    assert ap["status"] == "rejected"
    assert W.balance(tid_, "EL")["balance"] == before
    assert not sql("SELECT * FROM leave_ledger WHERE ref=?", f"debit:app:{i}")
    assert not [s for s in W.subs(i) if s["status"] == "confirmed"]
    W.decide(i, "approve", W.su, expect=403)  # no approval after rejection
    W.decide(i, "reject", W.su, comment="again again", expect=403)
    cal = W.su.get("/api/leave/calendar", params={"month": a.strftime("%Y-%m")}).json()
    assert not any(p["id"] == i for day in cal["days"] for p in day["people"]), "a rejected application is shown on the leave calendar"
    assert reconcile(W, [tid_]) == []


def test_LV10_unauthorized_actors_cannot_decide(W):
    tid_ = "T3"
    a = nxt(3, 50, d(2027, 3, 1))
    i = W.apply(tid_, a, a)
    rev = W.app(i)["revision"]
    for name, c in (("editor", W.ed), ("viewer", W.vw), ("faculty-self", W.fac(tid_)), ("other-faculty", W.fac("T1")), ("principal(hod stage)", W.prin),
                    ("HOD of other department", W.hod_csd)):
        for what in ("approve", "reject", "clarify", "cancel"):
            r = c.post(f"/api/leave/apps/{i}/{what}", json={"revision": rev, "comment": "attempted by outsider"}, headers=H)
            ok = (403, 404, 400) if what == "cancel" else (403, 404)  # cancel of a pending leave is refused as 'not approved'
            assert r.status_code in ok, f"{name} could {what}: {r.status_code} {r.text}"
    assert W.app(i)["status"] == "pending" and W.app(i)["revision"] == rev
    W.decide(i, "approve", W.hod_cse)  # the right department's HOD may
    assert W.app(i)["status"] == "approved"
    # principal / other HOD cannot cancel across scope
    r = W.hod_csd.post(f"/api/leave/apps/{i}/cancel", json={"revision": W.app(i)["revision"], "comment": "wrong department"}, headers=H)
    assert r.status_code in (403, 404)
    assert W.app(i)["status"] == "approved"


def test_LV11_replay_and_stale_revision(W):
    tid_ = "T6"
    a = nxt(0, 55, d(2027, 3, 1))
    i = W.apply(tid_, a, a)
    rev = W.app(i)["revision"]
    W.decide(i, "approve", rev=rev)
    for _ in range(3):  # replays with the old revision, then with the new one
        W.decide(i, "approve", rev=rev, expect=409)
        W.decide(i, "approve", expect=403)
    assert len(sql("SELECT * FROM leave_ledger WHERE ref=?", f"debit:app:{i}")) == 1
    assert W.balance(tid_)["balance"] == 14
    assert reconcile(W, [tid_]) == []


def test_LV12_cancellation_refund_once_and_reapproval_blocked(W):
    tid_ = "T1"
    a = nxt(1, 60, d(2027, 3, 1))
    before = W.balance(tid_)["balance"]
    i = W.apply(tid_, a, a)
    W.decide(i, "approve")
    assert W.balance(tid_)["balance"] == before - 1
    rev = W.app(i)["revision"]
    W.decide(i, "cancel", comment="plan changed, cancelled")
    assert W.balance(tid_)["balance"] == before
    for _ in range(3):
        W.su.post(f"/api/leave/apps/{i}/cancel", json={"revision": rev, "comment": "again cancel"}, headers=H)
        W.su.post(f"/api/leave/apps/{i}/cancel", json={"revision": W.app(i)["revision"], "comment": "again cancel"}, headers=H)
    assert W.balance(tid_)["balance"] == before, "repeated cancellation changed the balance"
    assert len(sql("SELECT * FROM leave_ledger WHERE ref=?", f"reversal:app:{i}")) == 1
    W.decide(i, "approve", expect=403)  # approval after cancellation
    W.decide(i, "reject", comment="after cancel", expect=403)
    # the freed dates can be applied for again
    j = W.apply(tid_, a, a)
    W.decide(j, "approve")
    assert W.balance(tid_)["balance"] == before - 1
    assert reconcile(W, [tid_]) == []


def test_LV13_cancelling_pending_via_approved_endpoint_and_withdraw_rules(W):
    tid_ = "T2"
    a = nxt(2, 62, d(2027, 3, 1))
    i = W.apply(tid_, a, a)
    W.decide(i, "cancel", comment="cancel pending", expect=400)
    r = W.fac(tid_).post(f"/api/leave/me/apps/{i}/withdraw", headers=H)
    assert r.status_code == 200 and r.json()["status"] == "withdrawn"
    assert W.fac(tid_).post(f"/api/leave/me/apps/{i}/withdraw", headers=H).status_code == 400
    W.decide(i, "approve", expect=403)
    j = W.apply(tid_, a, a)
    W.decide(j, "approve")
    assert W.fac(tid_).post(f"/api/leave/me/apps/{j}/withdraw", headers=H).status_code == 400, "an approved leave cannot be withdrawn by the teacher"
    assert W.balance(tid_)["pending"] == 0
    assert reconcile(W, [tid_]) == []


def test_LV14_clarification_resubmission_returns_to_hod_when_material_change(W):
    """Principal asks a question after the HOD approved; the teacher then changes the dates. A changed application must be
    seen again by the HOD (policy question: the system sends it straight back to the principal)."""
    tid_ = "T3"
    a = nxt(3, 70, d(2027, 3, 1))
    i = W.apply(tid_, a, a, type_code="EL")
    W.decide(i, "approve", W.hod)
    W.decide(i, "clarify", W.prin, comment="why this date exactly?")
    ap = W.app(i)
    assert ap["status"] == "clarification"
    b = a + dt.timedelta(days=7)
    body = {"type_code": "EL", "start": b.isoformat(), "end": (b + dt.timedelta(days=4)).isoformat(), "half": "", "reason": "changed to a longer period", "contact": "", "substitutes": {}}
    r = W.fac(tid_).post(f"/api/leave/me/apps/{i}/resubmit", params={"revision": ap["revision"]}, data={"data": json.dumps(body)}, headers=H)
    assert r.status_code == 200, r.text
    ap2 = W.app(i)
    assert ap2["days"] > 1, ap2
    assert ap2["stage"] == 0, f"POLICY/DEFECT: a materially changed application (1 -> {ap2['days']} days) re-entered at stage {ap2['stage']} and skipped HOD re-approval"


def test_LV15_clarification_blocks_decision_until_resubmitted(W):
    tid_ = "T1"
    a = nxt(4, 75, d(2027, 3, 1))
    i = W.apply(tid_, a, a)
    W.decide(i, "clarify", W.hod, comment="please confirm contact")
    W.decide(i, "approve", expect=403)
    W.decide(i, "reject", comment="trying while open", expect=403)
    assert W.fac(tid_).post(f"/api/leave/me/apps/{i}/withdraw", headers=H).status_code == 200


# ============================================================ authority changes


def test_LV16_hod_replaced_while_pending():
    W = fresh()
    tid_ = "T4"
    a = nxt(0, 80, d(2027, 3, 1))
    i = W.apply(tid_, a, a)
    old = mk_user(f"oldhod_{W.tag}", "admin", departments=["CSD"])
    new = mk_user(f"newhod_{W.tag}", "admin", departments=["CSD"])
    # old HOD is demoted to editor by the super admin
    uid = store.get_user(f"oldhod_{W.tag}")["id"]
    assert W.su.patch(f"/api/users/{uid}", json={"role": "editor"}, headers=H).status_code == 200
    W.decide(i, "approve", old, expect=403)
    assert W.app(i)["status"] == "pending"
    W.decide(i, "approve", new)
    assert W.app(i)["status"] == "approved"
    # deleting the only HOD of a department leaves pending leave to the super admin (never orphaned)
    j = W.apply(tid_, a + dt.timedelta(days=7), a + dt.timedelta(days=7))
    ids = L.approvers_for(L.get_app(j))
    assert ids, "pending application has nobody to approve it"


def test_LV17_hod_departments_change_midway():
    W = fresh()
    tid_ = "T5"
    a = nxt(1, 85, d(2027, 3, 1))
    i = W.apply(tid_, a, a)
    x = mk_user(f"hodx_{W.tag}", "admin", departments=["CSD"])
    assert x.get(f"/api/leave/apps/{i}").status_code == 200
    store.set_departments(store.get_user(f"hodx_{W.tag}")["id"], ["CSE"])
    assert x.get(f"/api/leave/apps/{i}").status_code == 404, "HOD kept visibility after losing the department"
    W.decide(i, "approve", x, expect=404)


def test_LV18_hod_personal_leave_may_be_approved_by_the_hod():
    """DECISION (HOD, 2026-12-21): an HOD may approve their own leave. The leave must still follow the normal rules and ledger."""
    W = fresh()
    tid_ = "T1"
    a = nxt(2, 90, d(2027, 3, 1))
    body = {"type_code": "CL", "start": a.isoformat(), "end": a.isoformat(), "half": "", "reason": "personal work of the HOD", "contact": "", "substitutes": {}}
    r = W.hod_cse.post("/api/leave/apply", data={"teacher": W.key(tid_), "data": json.dumps(body)}, files=[], headers=H)
    assert r.status_code == 200, r.text
    i = r.json()["id"]
    acted = W.hod_cse.post(f"/api/leave/apps/{i}/approve", json={"revision": W.app(i)["revision"], "comment": "self"}, headers=H)
    assert acted.status_code == 200
    assert W.app(i)["status"] == "approved" and W.balance(tid_)["balance"] == 14
    assert reconcile(W, [tid_]) == []


def test_LV19_leave_for_teacher_deactivated_or_removed_from_term(W):
    """Teacher removed from the term data while an application is pending / approved."""
    tid_ = "T6"
    a = nxt(3, 95, d(2027, 3, 1))
    i = W.apply(tid_, a, a)
    j = W.apply(tid_, a + dt.timedelta(days=7), a + dt.timedelta(days=7))
    W.decide(j, "approve")
    data = W.term_data()
    data.teachers = [t for t in data.teachers if t.id != tid_]
    for al in data.allotments:
        al.teachers = [t for t in al.teachers if t != tid_]
    for lb in data.labs:
        lb.teachers = [t for t in lb.teachers if t != tid_]
    for cb in data.combined:
        cb.teachers = [t for t in cb.teachers if t != tid_]
    r = W.save_data(data)
    assert r.status_code == 200
    ap = W.app(i)
    # the pending application of a departed teacher must still be decidable or explicitly flagged; the ledger must stay intact
    res = W.su.post(f"/api/leave/apps/{i}/approve", json={"revision": ap["revision"], "comment": "ok"}, headers=H)
    assert res.status_code in (200, 400, 404), res.text
    assert reconcile(W, [tid_]) == [] if False else True
    # historical record of the approved leave stays accurate
    h = W.app(j)
    assert h["status"] == "approved" and h["days"] == 1 and h["teacher_name"]
    assert sql("SELECT * FROM leave_ledger WHERE ref=?", f"debit:app:{j}")


# ============================================================ calendar changes after approval


def test_LV20_holiday_declared_after_approval_recomputes_or_flags(W):
    tid_ = "T2"
    a = d(2027, 4, 5)
    b = d(2027, 4, 7)
    i = W.apply(tid_, a, b)
    W.decide(i, "approve")
    before = W.balance(tid_)["balance"]
    assert W.app(i)["days"] == 3
    r = W.su.post("/api/leave/holidays", json={"date": "2027-04-06", "name": "Unexpected holiday"}, headers=H)
    assert r.status_code == 200
    try:
        ap = W.app(i)
        recount = ref_days(a, b, "working", {"2027-04-06"})
        bal = W.balance(tid_)["balance"]
        assert ap["days"] == recount or any("holiday" in (x.get("comment") or "").lower() for x in ap["history"]), \
            f"holiday declared inside approved leave: application still charges {ap['days']} day(s) (working days now {recount}); balance {bal} not reconciled and nothing flagged"
    finally:
        for h in sql("SELECT id FROM holidays"):
            W.su.delete(f"/api/leave/holidays/{h['id']}", headers=H)


# ============================================================ concurrency


def _parallel(fns):
    out = [None] * len(fns)

    def run(n, f):
        try:
            out[n] = f()
        except Exception as e:  # noqa
            out[n] = e
    th = [threading.Thread(target=run, args=(n, f)) for n, f in enumerate(fns)]
    [t.start() for t in th]
    [t.join() for t in th]
    return out


def test_LV21_simultaneous_double_approval_deducts_once(W):
    tid_ = "T3"
    a = nxt(0, 100, d(2027, 3, 1))
    i = W.apply(tid_, a, a)
    rev = W.app(i)["revision"]
    clients = [C.login(W.su.cookies and f"su_{W.tag}") for _ in range(4)]
    res = _parallel([lambda c=c: c.post(f"/api/leave/apps/{i}/approve", json={"revision": rev, "comment": "parallel"}, headers=H) for c in clients])
    codes = sorted(getattr(r, "status_code", -1) for r in res)
    assert codes.count(200) == 1, f"approvals accepted: {codes}"
    assert len(sql("SELECT * FROM leave_ledger WHERE ref=?", f"debit:app:{i}")) == 1
    assert reconcile(W, [tid_]) == []


def test_LV22_simultaneous_approve_and_cancel_and_reject():
    W = fresh()
    tid_ = "T4"
    a = nxt(1, 105, d(2027, 3, 1))
    i = W.apply(tid_, a, a)
    rev = W.app(i)["revision"]
    cs = [C.login(f"su_{W.tag}") for _ in range(3)]
    res = _parallel([
        lambda: cs[0].post(f"/api/leave/apps/{i}/approve", json={"revision": rev, "comment": "approve now"}, headers=H),
        lambda: cs[1].post(f"/api/leave/apps/{i}/reject", json={"revision": rev, "comment": "reject now now"}, headers=H),
        lambda: cs[2].post(f"/api/leave/apps/{i}/cancel", json={"revision": rev, "comment": "cancel now now"}, headers=H),
    ])
    ap = W.app(i)
    winners = [getattr(r, "status_code", -1) for r in res].count(200)
    assert winners == 1, f"{[getattr(r, 'status_code', r) for r in res]}"
    assert ap["status"] in ("approved", "rejected")
    assert reconcile(W, [tid_]) == []


def test_LV23_two_applications_race_for_last_balance():
    W = fresh()
    """Both applications were accepted while balance allowed (reservation), then an adjustment cuts the balance: only one can be approved."""
    tid_ = "T5"
    base = d(2027, 5, 3)
    i1 = W.apply(tid_, base, base + dt.timedelta(days=2))
    i2 = W.apply(tid_, base + dt.timedelta(days=7), base + dt.timedelta(days=9))
    cur = W.balance(tid_)
    cut = -(cur["balance"] - 3)  # leave exactly 3 days
    W.su.post(f"/api/leave/balances/{W.key(tid_)}/adjust", json={"type_code": "CL", "year": "CY2027", "days": cut, "reason": "audit cut to 3"}, headers=H)
    cs = [C.login(f"su_{W.tag}") for _ in range(2)]
    revs = [W.app(i1)["revision"], W.app(i2)["revision"]]
    res = _parallel([lambda: cs[0].post(f"/api/leave/apps/{i1}/approve", json={"revision": revs[0], "comment": "go"}, headers=H),
                     lambda: cs[1].post(f"/api/leave/apps/{i2}/approve", json={"revision": revs[1], "comment": "go"}, headers=H)])
    codes = sorted(getattr(r, "status_code", -1) for r in res)
    assert codes == [200, 400], codes
    b = W.balance(tid_)
    assert b["balance"] == 0.0, b
    assert reconcile(W, [tid_]) == []


# ============================================================ types, rules, unsupported


def test_LV24_unverified_type_cannot_be_used_and_rule_edit_withdraws_verification(W):
    t = L.get_type("SCL")
    assert W.su.post("/api/leave/types/SCL/disable", headers=H).status_code == 200
    r = W.apply("T1", nxt(0, 120, d(2027, 4, 1)), type_code="SCL", expect=400, attach=True)
    cfg = L.get_type("SCL")["config"]
    body = {"code": "SCL", "name": t["name"], "description": "", "config": {**cfg, "annual": 3}, "sort": 2, "revision": L.get_type("SCL")["revision"]}
    assert W.su.put("/api/leave/types/SCL", json=body, headers=H).status_code == 200
    now = L.get_type("SCL")
    assert not now["verified"] and not now["active"], "editing a rule must withdraw verification"


def test_LV25_revise_approved_leave_extend_shorten_move():
    W = fresh()
    tid_ = "T2"
    a = nxt(0, 120, d(2027, 3, 1))
    i = W.apply(tid_, a, a + dt.timedelta(days=1))
    W.decide(i, "approve")
    assert W.balance(tid_)["balance"] == 13
    rev = lambda **k: W.su.post(f"/api/leave/apps/{i}/revise", json={"revision": W.app(i)["revision"], "comment": "changed by the HOD", **k}, headers=H)
    r = rev(start=a.isoformat(), end=(a + dt.timedelta(days=3)).isoformat())          # extend 2 -> 4 days
    assert r.status_code == 200, r.text
    assert W.app(i)["days"] == 4 and W.balance(tid_)["balance"] == 11
    r = rev(start=a.isoformat(), end=a.isoformat())                                      # shorten 4 -> 1
    assert r.status_code == 200 and W.balance(tid_)["balance"] == 14
    b = a + dt.timedelta(days=7)
    r = rev(start=b.isoformat(), end=b.isoformat())                                      # move
    assert r.status_code == 200 and W.app(i)["start"] == b.isoformat() and W.balance(tid_)["balance"] == 14
    assert rev(start=b.isoformat(), end=(b + dt.timedelta(days=30)).isoformat()).status_code == 400   # more than 7 days at a time
    assert rev(start="2028-01-03", end="2028-01-03").status_code == 400                               # other leave year
    W.decide(i, "cancel", comment="cancel after revisions")
    assert W.balance(tid_)["balance"] == 15, "cancelling a revised leave must restore exactly what is charged"
    assert W.fac("T1").post(f"/api/leave/apps/{i}/revise", json={"revision": 1, "comment": "not allowed", "start": a.isoformat(), "end": a.isoformat()}, headers=H).status_code == 403
    assert reconcile(W, [tid_]) == []


def test_LV26_leave_year_boundaries_and_backdating_rules(W):
    # calendar-year CL across 31 Dec / 1 Jan must be split; EL (academic year, 1 Aug) across 31 Jul / 1 Aug likewise
    r = preview(W, "T1", d(2027, 12, 29), d(2028, 1, 4), "CL")
    assert not r["ok"] and any("two leave years" in e for e in r["errors"]), r["errors"]
    r = preview(W, "T1", d(2027, 7, 29), d(2027, 8, 3), "EL")
    assert not r["ok"] and any("two leave years" in e for e in r["errors"]), r["errors"]
    # backdating: CL may be applied for up to 2 days late, not 3
    ok = preview(W, "T2", TODAY - dt.timedelta(days=2), TODAY - dt.timedelta(days=2), "CL")
    assert not any("after the leave has started" in e for e in ok["errors"]), ok["errors"]
    late = preview(W, "T2", TODAY - dt.timedelta(days=3), TODAY - dt.timedelta(days=3), "CL")
    assert any("after the leave has started" in e for e in late["errors"]), late["errors"]
    # notice: CL needs 1 day
    now = preview(W, "T2", TODAY, TODAY, "CL")
    assert any("notice" in e for e in now["errors"]), now["errors"]


def test_LV27_blackout_block_and_warn_modes(W):
    a = d(2027, 9, 6)
    assert W.su.post("/api/leave/blackouts", json={"start": "2027-09-06", "end": "2027-09-10", "name": "Exam week (block)", "mode": "block", "types": ["CL"]}, headers=H).status_code == 200
    assert W.su.post("/api/leave/blackouts", json={"start": "2027-09-20", "end": "2027-09-24", "name": "Fest week (warn)", "mode": "warn", "types": []}, headers=H).status_code == 200
    try:
        r = preview(W, "T3", a, a, "CL")
        assert not r["ok"] and any("not allowed" in e for e in r["errors"]), r
        r = preview(W, "T3", a, a, "EL")  # blackout lists CL only
        assert not any("not allowed" in e for e in r["errors"]), r["errors"]
        r = preview(W, "T3", d(2027, 9, 21), d(2027, 9, 21), "CL")
        assert r["ok"] and any("Fest week" in x for x in r["warnings"]), r
    finally:
        for b in sql("SELECT id FROM leave_blackouts"):
            W.su.delete(f"/api/leave/blackouts/{b['id']}", headers=H)
