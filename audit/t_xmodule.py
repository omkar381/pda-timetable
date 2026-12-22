"""XM: interactions between three or more modules (timetable, leave, substitutes, examinations, calendar, authority)."""
import datetime as dt
import json

import pytest

import common as C
from common import H, World, mk_user, retag, sql, store, L
from datasets import sub_data, small_data
from state import audit_all, audit_exams, audit_subs, exam_rows, final_tt
from verify import verify_timetable
from t_substitute import absent, cover_count, next_date, sw
from t_exam import mkexam, weekdays
from app.models import TermData


def test_XM01_replacing_the_final_timetable_reconciles_existing_arrangements():
    w = sw()
    date = next_date()
    ids = absent(w, ["T1", "T2", "T3"], date)
    assert not audit_subs(w.tid)
    first = w.ttid
    # HOD withdraws approval, a different timetable is generated and approved
    assert w.set_status("tentative", ttid=first).status_code == 200
    w.generate(time_limit=30, approve=True, name="Second", seed=17)
    assert w.ttid != first
    probs = audit_subs(w.tid)
    assert not probs, f"{len(probs)} stale arrangement problem(s) after the Final timetable was replaced, e.g. {probs[:3]}"


def test_XM02_laboratory_closure_repair_and_substitutes():
    w = sw()
    date = next_date()
    ids = absent(w, ["T9", "T10"], date)  # lab teachers
    assert not audit_subs(w.tid)
    base = store.get_timetable(w.ttid)
    data = w.term_data()
    data.rooms = [r for r in data.rooms if r.id != "L1"]
    for lb in data.labs:
        lb.rooms = [r for r in lb.rooms if r != "L1"] or ["L2"]
    assert w.save_data(data).status_code == 200
    errs = [i for i in w.tt()["issues"] if i["severity"] == "error"]
    assert errs, "closed laboratory still referenced by the FINAL timetable: no error shown"
    w.set_status("tentative")
    rr = w.su.post(f"/api/timetables/{w.ttid}/repair", json={"time_limit": 30}, headers=H)
    assert rr.status_code == 200, rr.text
    st = C.wait_job(w.su, rr.json()["job"])
    assert st["result"]["status"] in ("optimal", "feasible"), st["result"]
    old = w.ttid
    w.ttid = st["result"]["timetable_id"]
    assert w.set_status("final").status_code == 200
    w.set_status("tentative", ttid=old)
    probs = audit_all(w.tid, label="after lab closure + repair")
    assert not probs, f"{len(probs)} problem(s): {probs[:4]}"


def test_XM03_holiday_declared_on_a_leave_and_exam_date():
    w = sw()
    date = next_date()
    ids = absent(w, ["T1"], date)
    v = mkexam(w, weekdays(date, 6), name="IA-hol")
    assert w.su.post("/api/leave/holidays", json={"date": date.isoformat(), "name": "Unexpected holiday"}, headers=H).status_code == 200
    try:
        live = [r for r in L.day_arrangements(date.isoformat()) if r["status"] == "confirmed"]
        assert not live, f"{len(live)} class arrangement(s) remain confirmed on a declared holiday"
        tv = w.su.get(f"/api/tests/{v['test']['id']}").json()
        on_hol = [r for r in tv["rows"] if r.get("date") == date.isoformat()]
        flagged = any(date.isoformat() in i["message"] or "holiday" in i["message"].lower() for i in tv["issues"])
        assert not on_hol or flagged, f"{len(on_hol)} exam paper(s) fixed on the declared holiday; no warning"
    finally:
        for h in sql("SELECT id FROM holidays"):
            w.su.delete(f"/api/leave/holidays/{h['id']}", headers=H)


def test_XM04_hod_replacement_with_pending_leave_and_timetable_awaiting_approval():
    w = sw()
    hod1 = mk_user(f"h1_{w.tag}", "admin")
    hod2 = mk_user(f"h2_{w.tag}", "admin")
    h1 = store.get_user(f"h1_{w.tag}")["id"]
    w.generate(time_limit=30, approve=False, name="Pending approval", seed=2)
    tt = w.ttid
    assert w.set_status("tentative").status_code == 200
    i = w.apply("T1", next_date())
    # HOD1 approves the timetable, then is replaced (demoted) by the super admin
    assert w.set_status("final", client=hod1).status_code == 200
    assert w.su.patch(f"/api/users/{h1}", json={"role": "editor"}, headers=H).status_code == 200
    assert w.set_status("tentative", client=hod1).status_code == 403, "demoted HOD can still withdraw an approval"
    w.decide(i, "approve", hod1, expect=403)
    w.decide(i, "approve", hod2)
    meta = store.get_timetable(tt)["meta"]
    assert meta.get("approved_by") == f"h1_{w.tag}", "the timetable's approval record must keep naming the authority that approved it"
    assert w.app(i)["status"] == "approved"
    # the new HOD takes over the timetable
    assert w.set_status("tentative", client=hod2).status_code == 200
    assert w.set_status("final", client=hod2).status_code == 200
    assert store.get_timetable(tt)["meta"].get("approved_by") == f"h2_{w.tag}"
    assert audit_all(w.tid) == []


def test_XM05_substitute_resigns_after_allocation():
    w = sw()
    date = next_date()
    i = absent(w, ["T1", "T2"], date)["T1"]
    row = next(r for r in w.subs(i) if r["substitute_key"])
    sub = row["substitute_key"]
    data = w.term_data()
    gone = next(t for t in data.teachers if (t.short or t.name).lower() == sub.lower())
    data.teachers = [t for t in data.teachers if t.id != gone.id]
    for al in data.allotments:
        al.teachers = [x for x in al.teachers if x != gone.id]
    for lb in data.labs:
        lb.teachers = [x for x in lb.teachers if x != gone.id]
    assert w.save_data(data).status_code == 200
    probs = [p for p in audit_subs(w.tid) if sub.lower() in p.lower() or "not in the term" in p]
    assert not probs, f"arrangement still names a teacher who has left the term: {probs[:2]}"


def test_XM06_editing_an_old_term_must_not_change_which_timetable_drives_leave():
    d1 = retag(sub_data(), C.tag())
    w = World(d1, time_limit=30)
    # second (newer) term with the same people
    d2 = TermData.model_validate(w.term_data().model_dump())
    tid2 = store.create_term("Newer term", d2.model_dump())
    tt2 = store.create_timetable(tid2, "g2", "generated", store.get_timetable(w.ttid)["entries"], [], {})
    store.update_timetable(tt2, 1, status="final")
    key = w.key("T1")
    staff = {s["key"]: s for s in w.su.get("/api/leave/staff").json()}
    before = staff[key]["term_id"]
    assert before == tid2
    w.su.post(f"/api/terms/{w.tid}/rename", json={"name": "Old term - typo fixed"}, headers=H)
    staff = {s["key"]: s for s in w.su.get("/api/leave/staff").json()}
    assert staff[key]["term_id"] == before, f"renaming the OLD term made term {staff[key]['term_id']} drive leave arrangements instead of {before}"


def test_XM07_terms_have_effective_dates():
    """Historical / future-effective timetable versions: a term can carry the dates it is in force."""
    w = sw()
    r = w.su.put(f"/api/terms/{w.tid}/effective", json={"start": "2027-01-04", "end": "2027-05-28"}, headers=H)
    assert r.status_code == 200, r.text
    t = next(x for x in w.su.get("/api/terms").json()["terms"] if x["id"] == w.tid)
    assert t["effective_from"] == "2027-01-04" and t["effective_to"] == "2027-05-28"
    assert w.su.put(f"/api/terms/{w.tid}/effective", json={"start": "2027-06-01", "end": "2027-05-01"}, headers=H).status_code == 400
    assert w.ed.put(f"/api/terms/{w.tid}/effective", json={"start": None, "end": None}, headers=H).status_code == 403


def test_XM08_leave_for_old_semester_date_uses_the_timetable_of_that_semester():
    w = sw()
    entries1 = store.get_timetable(w.ttid)["entries"]
    d2 = TermData.model_validate(w.term_data().model_dump())
    tid2 = store.create_term("Next semester term", d2.model_dump())
    w.generate(time_limit=30, approve=False, name="x", seed=5)
    other = w.entries()
    assert other != entries1
    tt2 = store.create_timetable(tid2, "next", "generated", other, [], {})
    store.update_timetable(tt2, 1, status="final")
    # old term in force until 2027-03-31, the new term from 2027-04-01
    assert w.su.put(f"/api/terms/{w.tid}/effective", json={"start": None, "end": "2027-03-31"}, headers=H).status_code == 200
    assert w.su.put(f"/api/terms/{tid2}/effective", json={"start": "2027-04-01", "end": None}, headers=H).status_code == 200
    from state import expected_class_slots
    data = w.term_data()
    for date, ents in ((dt.date(2027, 3, 29), entries1), (dt.date(2027, 4, 5), other)):
        i = w.apply("T1", date)
        got = {(x["date"], x["period"]) for x in w.app(i)["impact"] if x["kind"] == "class"}
        exp = expected_class_slots(data, ents, "T1", date, "")
        assert got == exp, f"{date}: classes {sorted(got)} != timetable in force {sorted(exp)}"
