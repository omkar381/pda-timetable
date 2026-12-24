"""Teacher leave management: counting rules, ledger, approval workflow, scope, documents, reports."""
import datetime as dt
import json
import os
import tempfile
import time
import uuid

os.environ.setdefault("TT_DATA_DIR", tempfile.mkdtemp(prefix="tt_leave_"))
os.environ.setdefault("TT_SOLVER_WORKERS", "4")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import auth, leave as L, store  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Teacher  # noqa: E402

from conftest import small_data  # noqa: E402

H = {"X-TT": "1"}
TAG = uuid.uuid4().hex[:5]
PW = "leave-pass-123"
TODAY = dt.date.today()


def nxt(weekday: int, after_days: int = 10) -> dt.date:
    """The first date with this weekday at least `after_days` from today."""
    d = TODAY + dt.timedelta(days=after_days)
    while d.weekday() != weekday:
        d += dt.timedelta(days=1)
    return d


def mk_user(name, role, teacher=None, departments=None):
    uid = store.create_user(name, auth.hash_password(PW), role, teacher=teacher)
    if departments is not None:
        store.set_departments(uid, departments)
    c = TestClient(app)
    r = c.post("/api/login", json={"username": name, "password": PW}, headers=H)
    assert r.status_code == 200, r.text
    return c


def build_env(TAG):
    """One department-sized world: a term with a Final timetable, accounts for the HODs, principal and two teachers. ``TAG`` keeps names apart."""
    su = mk_user(f"su_{TAG}", "superadmin")
    # a small term: T1..T3 in CSE, T4..T6 in ECE; an approved (Final) timetable
    data = small_data()
    for t in data.teachers:
        t.short = f"{t.short}{TAG}"
        t.department = "CSE" if t.id in ("T1", "T2", "T3") else "ECE"
        t.emp_id = f"EMP{t.id}"
        t.designation = "Assistant Professor"
    tid = store.create_term(f"Leave term {TAG}", data.model_dump())
    j = su.post(f"/api/terms/{tid}/generate", json={"name": "G", "time_limit": 20}, headers=H).json()
    t0 = time.time()
    while True:
        st = su.get(f"/api/jobs/{j['job']}").json()
        if st["state"] not in ("queued", "running"):
            break
        assert time.time() - t0 < 200
        time.sleep(0.5)
    ttid = st["result"]["timetable_id"]
    tt = su.get(f"/api/timetables/{ttid}").json()
    r = su.patch(f"/api/timetables/{ttid}", json={"status": "final", "revision": tt["timetable"]["revision"]}, headers=H)
    assert r.status_code == 200, r.text
    # all default leave types verified and enabled; no weekly off except Sunday; no holidays from other tests
    for t in L.list_types():
        assert su.post(f"/api/leave/types/{t['code']}/verify", headers=H).status_code == 200
    # these tests are about the rest of the leave process; asking colleagues first has its own tests (test_cover.py)
    L.save_settings(L.get_settings().model_copy(update={"cover_consent": False}))
    hod_cse = mk_user(f"hodcse_{TAG}", "admin", departments=["CSE"])
    hod_ece = mk_user(f"hodece_{TAG}", "admin", departments=["ECE"])
    prin = mk_user(f"prin_{TAG}", "principal")
    t1 = mk_user(f"t1_{TAG}", "faculty", teacher=f"T1{TAG}")
    t4 = mk_user(f"t4_{TAG}", "faculty", teacher=f"T4{TAG}")
    return dict(tag=TAG, su=su, hod_cse=hod_cse, hod_ece=hod_ece, prin=prin, t1=t1, t4=t4, data=data, term=tid)


@pytest.fixture(scope="module")
def env():
    return build_env(TAG)


def apply(c, **kw):
    body = {"type_code": "CL", "start": "", "end": "", "half": "", "reason": "Family function", "contact": "", "substitutes": {}}
    body.update(kw)
    files = kw.pop("files", None)
    body.pop("files", None)
    return c.post("/api/leave/me/apply", data={"data": json.dumps(body)}, files=files or [], headers=H)


# ---------------------------------------------------------------- pure rules


def test_counting_modes_differ_per_type():
    st = L.LeaveSettings(weekly_offs=[6])
    fri = nxt(4, 400)  # far future, no holidays there
    mon = fri + dt.timedelta(days=3)
    assert L.count_days(fri, mon, "working", "", st)[0] == 3  # Fri, Sat, Mon
    assert L.count_days(fri, mon, "calendar", "", st)[0] == 4
    assert L.count_days(fri, mon, "sandwich", "", st)[0] == 4  # Sunday is between two leave days
    sat = fri + dt.timedelta(days=1)
    assert L.count_days(sat, sat + dt.timedelta(days=1), "sandwich", "", st)[0] == 1  # Sunday at the end is not counted
    assert L.count_days(fri, fri, "working", "AN", st)[0] == 0.5
    second_sat = dt.date(fri.year + 1, 3, 1)
    while second_sat.weekday() != 5:
        second_sat += dt.timedelta(days=1)
    second_sat += dt.timedelta(days=7)
    assert L.count_days(second_sat, second_sat, "working", "", L.LeaveSettings(off_saturdays=[2]))[0] == 0


def test_leave_year_keys():
    st = L.LeaveSettings(academic_start_month=8)
    assert L.year_key(dt.date(2026, 7, 31), "academic", st) == "AY2025-26"
    assert L.year_key(dt.date(2026, 8, 1), "academic", st) == "AY2026-27"
    assert L.year_key(dt.date(2027, 3, 31), "financial", st) == "FY2026-27"
    assert L.year_key(dt.date(2026, 3, 31), "calendar", st) == "CY2026"
    assert L.prev_year_key("AY2026-27", st) == "AY2025-26"


def test_credits_are_idempotent_and_carry_forward_is_capped():
    st = L.LeaveSettings()
    t = {"code": f"X{TAG}"[:8], "name": "Test", "config": L.TypeConfig(annual=12, accrual="monthly", year_basis="calendar", carry_forward=True,
                                                                         max_carry_forward=5).model_dump()}
    key = f"acct_{TAG}"
    y0 = f"CY{TODAY.year - 1}"
    with store.conn() as c:
        L.ensure_credits(c, key, "", t, y0, st, dt.date(TODAY.year - 1, 12, 31))
        L.ensure_credits(c, key, "", t, y0, st, dt.date(TODAY.year - 1, 12, 31))
        assert L._ledger_sum(c, key, t["code"], y0) == pytest.approx(12)
        L.ensure_credits(c, key, "", t, f"CY{TODAY.year}", st, dt.date(TODAY.year, 1, 15))
        L.ensure_credits(c, key, "", t, f"CY{TODAY.year}", st, dt.date(TODAY.year, 1, 15))
        assert L._ledger_sum(c, key, t["code"], f"CY{TODAY.year}") == pytest.approx(5 + 1)  # carried 5 (cap) + January accrual
        assert L._ledger_sum(c, key, t["code"], y0) == pytest.approx(0)  # 5 carried out, 7 lapsed


# ---------------------------------------------------------------- application flow


def test_types_start_unverified_and_disabled():
    fresh = L.DEFAULT_TYPES
    assert all("UNVERIFIED" in t["config"]["source"] for t in fresh)


def test_teacher_sees_balance_and_preview(env):
    me = env["t1"].get("/api/leave/me").json()
    cl = next(a for a in me["accounts"] if a["code"] == "CL")
    assert cl["available"] == 15 and cl["used"] == 0
    d = nxt(0)
    pv = env["t1"].post("/api/leave/me/preview", json={"type_code": "CL", "start": d.isoformat(), "end": d.isoformat(), "reason": "Personal work"}, headers=H).json()
    assert pv["ok"], pv["errors"]
    assert pv["days"] == 1 and pv["after"] == 14
    assert pv["impact"], "T1 teaches every day in the small timetable"
    assert all("free" in i for i in pv["impact"])


def test_policy_violations_block(env):
    d = nxt(0)
    r = env["t1"].post("/api/leave/me/preview", json={"type_code": "CL", "start": d.isoformat(), "end": (d + dt.timedelta(days=10)).isoformat(), "reason": "Long trip"}, headers=H).json()
    assert not r["ok"] and any("at a time" in e for e in r["errors"])
    r = env["t1"].post("/api/leave/me/preview", json={"type_code": "CL", "start": TODAY.isoformat(), "end": TODAY.isoformat(), "reason": "Sudden work"}, headers=H).json()
    assert any("notice" in e for e in r["errors"])
    r = env["t1"].post("/api/leave/me/preview", json={"type_code": "ML", "start": d.isoformat(), "end": (d + dt.timedelta(days=4)).isoformat(), "reason": "Fever"}, headers=H).json()
    assert any("medical certificate" in e.lower() for e in r["errors"])


def test_apply_approve_deducts_once_and_makes_order(env):
    d = nxt(1)
    r = apply(env["t1"], start=d.isoformat(), end=d.isoformat())
    assert r.status_code == 200, r.text
    app_id = r.json()["id"]
    # no deduction at application time
    # late in December the leave falls in the next calendar year: look at the account of the leave's own year
    cl = next(a for a in env["t1"].get("/api/leave/me").json()["accounts"] if a["code"] == "CL" and a["year"] == f"CY{d.year}")
    assert cl["balance"] == 15 and cl["pending"] == 1 and cl["available"] == 14
    # overlapping second application is refused
    assert apply(env["t1"], start=d.isoformat(), end=d.isoformat()).status_code == 400
    # the CSE HOD was notified; the ECE HOD cannot see it
    assert any(f"#/leave/app/{app_id}" == n["link"] for n in env["hod_cse"].get("/api/notifications").json()["items"])
    assert env["hod_ece"].get(f"/api/leave/apps/{app_id}").status_code == 404
    assert app_id not in [a["id"] for a in env["hod_ece"].get("/api/leave/apps").json()]
    a = env["hod_cse"].get(f"/api/leave/apps/{app_id}").json()
    assert a["can_act"] and a["account"]["available"] == 14
    # the principal cannot act on the HOD stage
    assert env["prin"].post(f"/api/leave/apps/{app_id}/approve", json={"revision": a["revision"]}, headers=H).status_code == 403
    ok = env["hod_cse"].post(f"/api/leave/apps/{app_id}/approve", json={"revision": a["revision"], "comment": "OK"}, headers=H)
    assert ok.status_code == 200, ok.text
    assert ok.json()["final"] and ok.json()["pdf_error"] is None
    # a repeated approval (stale revision / closed) changes nothing
    again = env["hod_cse"].post(f"/api/leave/apps/{app_id}/approve", json={"revision": a["revision"]}, headers=H)
    assert again.status_code in (400, 403, 409)
    with store.conn() as c:
        assert c.execute("SELECT COUNT(*) FROM leave_ledger WHERE app_id=? AND kind='debit'", (app_id,)).fetchone()[0] == 1
    cl = next(x for x in env["t1"].get("/api/leave/me").json()["accounts"] if x["code"] == "CL" and x["year"] == f"CY{d.year}")
    assert cl["balance"] == 14 and cl["pending"] == 0 and cl["used"] == 1
    # sanction order: stored, with a reference number, downloadable by the teacher
    mine = env["t1"].get(f"/api/leave/me/apps/{app_id}").json()
    assert mine["ref_no"].startswith("PDACE/LV/")
    order = [f for f in mine["files"] if f["kind"] == "sanction"]
    assert len(order) == 1
    pdf = env["t1"].get(f"/api/leave/me/files/{order[0]['id']}")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    from pypdfium2 import PdfDocument
    text = PdfDocument(pdf.content)[0].get_textpage().get_text_range()
    assert "LEAVE SANCTION ORDER" in text and mine["ref_no"] in text and "EMPT1" in text
    # another teacher cannot download it
    assert env["t4"].get(f"/api/leave/me/files/{order[0]['id']}").status_code == 404
    # cancellation gives the day back exactly once and keeps the old order as a superseded version
    a = env["hod_cse"].get(f"/api/leave/apps/{app_id}").json()
    r = env["hod_cse"].post(f"/api/leave/apps/{app_id}/cancel", json={"revision": a["revision"], "comment": "Function postponed"}, headers=H)
    assert r.status_code == 200, r.text
    a2 = env["hod_cse"].get(f"/api/leave/apps/{app_id}").json()
    assert env["hod_cse"].post(f"/api/leave/apps/{app_id}/cancel", json={"revision": a2["revision"], "comment": "again please"}, headers=H).status_code == 400
    cl = env["hod_cse"].get(f"/api/leave/apps/{app_id}").json()["account"]  # the account this leave was charged to
    assert cl["balance"] == 15
    files = env["hod_cse"].get(f"/api/leave/apps/{app_id}").json()["files"]
    orders = [f for f in files if f["kind"] == "sanction"]
    assert [f["version"] for f in orders] == [2, 1] and orders[1]["superseded"] == 1


def test_two_stage_chain_reject_and_clarify(env):
    d = nxt(2, 20)
    # EL needs HOD then principal
    r = apply(env["t1"], type_code="EL", start=d.isoformat(), end=d.isoformat(), reason="Native place visit")
    assert r.status_code == 200, r.text
    app_id = r.json()["id"]
    a = env["hod_cse"].get(f"/api/leave/apps/{app_id}").json()
    # clarification goes back to the teacher, who corrects and resubmits
    assert env["hod_cse"].post(f"/api/leave/apps/{app_id}/clarify", json={"revision": a["revision"], "comment": "Which date do you return?"}, headers=H).status_code == 200
    me = env["t1"].get(f"/api/leave/me/apps/{app_id}").json()
    assert me["status"] == "clarification"
    body = {"type_code": "EL", "start": d.isoformat(), "end": d.isoformat(), "half": "", "reason": "Native place visit, back the next day", "contact": "", "substitutes": {}}
    r = env["t1"].post(f"/api/leave/me/apps/{app_id}/resubmit?revision={me['revision']}", data={"data": json.dumps(body)}, headers=H)
    assert r.status_code == 200, r.text
    a = env["hod_cse"].get(f"/api/leave/apps/{app_id}").json()
    r = env["hod_cse"].post(f"/api/leave/apps/{app_id}/approve", json={"revision": a["revision"]}, headers=H).json()
    assert r["final"] is False and r["app"]["stage_name"] == "principal"
    with store.conn() as c:
        assert c.execute("SELECT COUNT(*) FROM leave_ledger WHERE app_id=?", (app_id,)).fetchone()[0] == 0
    a = env["prin"].get(f"/api/leave/apps/{app_id}").json()
    assert env["prin"].post(f"/api/leave/apps/{app_id}/reject", json={"revision": a["revision"], "comment": ""}, headers=H).status_code == 400  # reason needed
    r = env["prin"].post(f"/api/leave/apps/{app_id}/reject", json={"revision": a["revision"], "comment": "Exam week, please reschedule"}, headers=H)
    assert r.status_code == 200 and r.json()["status"] == "rejected"
    hist = [h["action"] for h in env["t1"].get(f"/api/leave/me/apps/{app_id}").json()["history"]]
    assert hist == ["submitted", "clarification", "resubmitted", "approved_stage", "rejected"]
    with store.conn() as c:
        assert c.execute("SELECT COUNT(*) FROM leave_ledger WHERE app_id=?", (app_id,)).fetchone()[0] == 0


def test_withdraw_and_negative_balance_guard(env):
    d = nxt(3, 30)
    r = apply(env["t4"], start=d.isoformat(), end=d.isoformat())
    assert r.status_code == 200, r.text
    app_id = r.json()["id"]
    assert env["t4"].post(f"/api/leave/me/apps/{app_id}/withdraw", headers=H).status_code == 200
    assert env["t4"].post(f"/api/leave/me/apps/{app_id}/withdraw", headers=H).status_code == 400
    # take the CL balance down to 0.5 by an audited adjustment, then a full day is refused
    assert env["su"].post(f"/api/leave/balances/T4{TAG}/adjust", json={"type_code": "CL", "days": -14.5, "reason": "x"}, headers=H).status_code == 422
    r = env["su"].post(f"/api/leave/balances/T4{TAG}/adjust", json={"type_code": "CL", "year": f"CY{d.year}", "days": -14.5,
                                                                     "reason": "Leave taken before the system"}, headers=H)
    assert r.status_code == 200, r.text
    assert any(x["kind"] == "adjust" and x["actor"] == f"su_{TAG}" for x in r.json()["ledger"])
    r = apply(env["t4"], start=d.isoformat(), end=d.isoformat())
    assert r.status_code == 400 and "balance" in r.json()["detail"]
    r = apply(env["t4"], start=d.isoformat(), end=d.isoformat(), half="FN")
    assert r.status_code == 200, r.text


def test_blackout_and_holiday(env):
    d = nxt(0, 60)
    env["su"].post("/api/leave/holidays", json={"date": d.isoformat(), "name": "Test holiday"}, headers=H)
    pv = env["t1"].post("/api/leave/me/preview", json={"type_code": "CL", "start": d.isoformat(), "end": d.isoformat(), "reason": "Personal"}, headers=H).json()
    assert pv["days"] == 0 and not pv["ok"]
    e = d + dt.timedelta(days=7)
    env["su"].post("/api/leave/blackouts", json={"start": e.isoformat(), "end": e.isoformat(), "name": "SEE exams", "mode": "block", "types": ["CL"]}, headers=H)
    pv = env["t1"].post("/api/leave/me/preview", json={"type_code": "CL", "start": e.isoformat(), "end": e.isoformat(), "reason": "Personal"}, headers=H).json()
    assert any("SEE exams" in x for x in pv["errors"])
    pv = env["t1"].post("/api/leave/me/preview", json={"type_code": "OD", "start": e.isoformat(), "end": e.isoformat(), "reason": "Exam duty at VTU"}, headers=H).json()
    assert not any("SEE exams" in x for x in pv["errors"])
    hid = next(x["id"] for x in L.list_holidays() if x["date"] == d.isoformat())
    assert env["su"].delete(f"/api/leave/holidays/{hid}", headers=H).status_code == 200  # other tests of the same run use this date


def test_attachment_required_and_checked(env):
    d = nxt(1, 70)
    body = dict(type_code="OD", start=d.isoformat(), end=d.isoformat(), reason="FDP at VTU Belagavi")
    assert apply(env["t1"], **body).status_code == 400  # OD needs the order / invitation
    bad = apply(env["t1"], **body, files=[("files", ("order.pdf", b"not a pdf", "application/pdf"))])
    assert bad.status_code == 400
    ok = apply(env["t1"], **body, files=[("files", ("order.pdf", b"%PDF-1.4 test", "application/pdf"))])
    assert ok.status_code == 200, ok.text
    det = env["t1"].get(f"/api/leave/me/apps/{ok.json()['id']}").json()
    assert [f["kind"] for f in det["files"]] == ["attachment"]


def test_faculty_cannot_use_office_endpoints(env):
    assert env["t1"].get("/api/leave/apps").status_code == 403
    assert env["t1"].get("/api/leave/balances").status_code == 403
    assert env["hod_cse"].post("/api/leave/types/CL/disable", headers=H).status_code == 200
    assert env["prin"].post("/api/leave/types/CL/enable", headers=H).status_code == 403
    assert env["hod_cse"].post("/api/leave/types/CL/enable", headers=H).status_code == 200


def test_editing_a_rule_withdraws_verification(env):
    t = env["su"].get("/api/leave/types").json()
    pat = next(x for x in t if x["code"] == "PAT")
    body = {**{k: pat[k] for k in ("code", "name", "description", "sort")}, "config": {**pat["config"], "annual": 10}, "revision": pat["revision"]}
    r = env["su"].put("/api/leave/types/PAT", json=body, headers=H).json()
    assert r["verified"] is False and r["active"] is False


def test_reports_and_exports(env):
    for kind in ("applications", "department", "type", "monthly", "annual", "pending", "rejected", "lwp", "low_balance"):
        r = env["su"].get(f"/api/leave/reports/{kind}")
        assert r.status_code == 200, (kind, r.text)
    rng = f"start={TODAY.isoformat()}&end={(TODAY + dt.timedelta(days=400)).isoformat()}"
    rows = env["hod_ece"].get(f"/api/leave/reports/applications?{rng}").json()["rows"]
    assert rows and all(x[2] == "ECE" for x in rows)
    assert env["su"].get("/api/leave/reports/annual?format=xlsx").content[:2] == b"PK"
    assert env["su"].get("/api/leave/reports/applications?format=pdf").content.startswith(b"%PDF")
    env["su"].post(f"/api/leave/balances/T5{TAG}/adjust", json={"type_code": "CL", "days": -14, "reason": "Opening balance correction"}, headers=H)
    low = env["su"].get("/api/leave/reports/low_balance").json()["rows"]
    assert any(r[0] == "Teacher 5" and r[2] == "CL" and r[-1] == 1 for r in low)


def test_calendar(env):
    d = nxt(1)
    cal = env["su"].get(f"/api/leave/calendar?month={d.strftime('%Y-%m')}").json()
    assert len(cal["days"]) >= 28
    assert any(day["off"] == "Sunday" for day in cal["days"])
