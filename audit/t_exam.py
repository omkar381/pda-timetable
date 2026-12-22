"""EX: CIE / IA examination scheduling, halls, invigilators, changes, and interaction with leave."""
import datetime as dt

import pytest

import common as C
from common import H, World, retag, sql, store, L
from datasets import sub_data
from state import audit_exams, audit_subs, exam_rows, final_tt
from verify import expand, hm, period_spans, verify_exams
from app import cie
from app.models import Combined, Subject, TermData


def weekdays(start, n):
    out, x = [], start
    while len(out) < n:
        if x.weekday() < 5:
            out.append(x.isoformat())
        x += dt.timedelta(days=1)
    return out


def mkexam(w, dates, name="IA", exclude=(), per_day=2, times=None, sems=("3",)):
    body = {"name": name, "dates": dates, "semesters": list(sems), "exclude": list(exclude), "max_per_day": per_day}
    if times:
        body["times"] = times
    r = w.su.post(f"/api/terms/{w.tid}/tests", json=body, headers=H)
    assert r.status_code == 200, r.text
    return r.json()


def sw(**kw):
    return World(retag(sub_data(), C.tag()), time_limit=30, **kw)


def test_EX01_generated_exam_plan_is_valid_and_fully_staffed():
    w = sw()
    v = mkexam(w, weekdays(dt.date(2027, 4, 5), 6))
    probs = audit_exams(w.tid)
    assert not probs, probs[:6]
    assert v["counts"]["error"] == 0


def test_EX02_papers_that_do_not_fit_are_reported_not_hidden():
    w = sw()
    v = mkexam(w, weekdays(dt.date(2027, 4, 5), 1), per_day=1)
    assert any("do not fit" in m for m in v["messages"]) or v["counts"]["error"] > 0
    unplaced = [r for r in v["rows"] if not r.get("slot")]
    assert unplaced, "scenario must leave papers unplaced"
    flagged = {k for i in v["issues"] for k in i["rows"]}
    assert all(r["key"] in flagged for r in unplaced), "an unscheduled paper is not individually flagged"


def test_EX03_insufficient_invigilators_are_explicitly_identified():
    w = sw()
    tids = [t.id for t in w.term_data().teachers if t.cadre != "Lab staff"]
    v = mkexam(w, weekdays(dt.date(2027, 4, 5), 6), exclude=tids[:-3])  # only 3 usable teachers (+ subject teachers)
    short = []
    for r in v["rows"]:
        if r.get("slot"):
            have = (1 if r["staff"] else 0) + len(r["invig"])
            if have < len(r["rooms"]):
                short.append(r["key"])
    assert short, "scenario must be short of invigilators"
    flagged = {k for i in v["issues"] for k in i["rows"] if i["severity"] in ("warning", "error")}
    assert all(k in flagged for k in short), "rows lacking invigilators are not flagged"
    # excluded teachers are never assigned
    assigned = {t for d in v["duties"] for t in [d["teacher"]]}
    bad = [t for t in assigned if t in tids[:-3] and any(x["role"] == "Invigilator" for d in v["duties"] if d["teacher"] == t for x in d["items"])]
    assert not bad, f"excluded (away) teachers received invigilation duty: {bad}"


def test_EX04_manual_double_booking_of_an_invigilator_is_flagged():
    w = sw()
    v = mkexam(w, weekdays(dt.date(2027, 4, 5), 6))
    rows = [r for r in v["rows"] if r.get("slot")]
    a = rows[0]
    b = next(r for r in rows if r["slot"] == a["slot"] and r["key"] != a["key"] and r["section"] != a["section"])
    who = (a["invig"] or [a["staff"]])[0]
    tv = w.su.get(f"/api/tests/{v['test']['id']}").json()
    r = w.su.post(f"/api/tests/{v['test']['id']}/people", json={"revision": tv["test"]["revision"], "row": b["key"], "staff": b["staff"], "invig": list(dict.fromkeys(b["invig"] + [who]))}, headers=H)
    assert r.status_code == 200
    now = r.json()
    assert any(i["severity"] == "error" and a["key"] in i["rows"] and b["key"] in i["rows"] for i in now["issues"]), "double-booked invigilator accepted without an error"


def test_EX05_moving_a_paper_onto_the_same_session_as_another_paper_of_the_section():
    w = sw()
    v = mkexam(w, weekdays(dt.date(2027, 4, 5), 6))
    p1 = next(p for p in v["papers"] if p["slot"])
    others = [p for p in v["papers"] if p["slot"] and p["key"] != p1["key"]]
    tv = w.su.get(f"/api/tests/{v['test']['id']}").json()
    r = w.su.post(f"/api/tests/{v['test']['id']}/move", json={"revision": tv["test"]["revision"], "paper": others[0]["key"], "slot": p1["slot"]}, headers=H)
    assert r.status_code == 200
    assert r.json()["counts"]["error"] > 0, "two papers of one section in the same session produced no error"
    probs = [p for p in audit_exams(w.tid) if "section_clash" in p]
    assert probs, "independent verifier did not see the clash"


def test_EX06_shared_elective_paper_is_synchronised_across_sections():
    d = retag(sub_data(), C.tag())
    d.subjects.append(Subject(id="EL", code="CSE301", short="EL", L=3))
    d.combined = [Combined(id="cel", name="Elective", subject="EL", sections=["A", "B", "C"], teachers=["T1", "T2", "T3"], halls=3, sessions=2)]
    w = World(d, time_limit=40)
    assert w.ttid
    v = mkexam(w, weekdays(dt.date(2027, 4, 5), 8))
    el = [r for r in v["rows"] if r["subject"] == "EL"]
    assert len(el) == 3 and len({tuple(r["slot"]) for r in el}) == 1, "shared elective written in different sessions"
    assert not audit_exams(w.tid)


def test_EX07_exam_duty_vs_regular_class_overlap_policy():
    """DECISION (HOD, 2026-12-21): examinations suspend the regular classes of the semesters that write them. A duty may therefore overlap
    a suspended class, but never a class that is still running (another semester)."""
    d = retag(sub_data(), C.tag())
    d.sections[2].semester = "5"          # section C is in another semester and keeps its classes
    w = World(d, time_limit=40)
    v = mkexam(w, weekdays(dt.date(2027, 4, 5), 8), sems=("3",))
    data, tt = w.term_data(), final_tt(w.tid)
    acts, _ = expand(data, tt["entries"])
    spans = period_spans(data.settings)
    secsem = {s.id: str(s.semester) for s in data.sections}
    clashes = 0
    for dty in v["duties"]:
        for it in dty["items"]:
            d0 = dt.date.fromisoformat(it["date"])
            row = next(r for r in v["rows"] if r["key"] == it["key"])
            s, e = hm(row["start"]), hm(row["end"])
            di = next((k for k, n in enumerate(data.settings.days) if n[:3].lower() == d0.strftime("%a").lower()), None)
            for a in acts:
                if a["day"] == di and any(dty["teacher"] in pt["teachers"] for pt in a["parts"]):
                    sems = {secsem[pt["sec"]] for pt in a["parts"]}
                    if sems <= {"3"}:
                        continue  # suspended by the examination
                    if spans[a["p0"]][0] < e and s < spans[min(len(spans) - 1, a["p0"] + a["dur"] - 1)][1]:
                        clashes += 1
    assert clashes == 0, f"{clashes} exam duties overlap a class that is NOT suspended"


def test_EX08_hall_capacity_shortfall_is_flagged():
    w = sw()
    d = w.term_data()
    for r in d.rooms:
        if r.id == "H1":
            r.capacity = 10   # section A's examination hall now seats 10 although 30 students sit there
    assert w.save_data(d).status_code == 200
    v = mkexam(w, weekdays(dt.date(2027, 4, 5), 8))
    assert any("seats" in i["message"] for i in v["issues"]), "capacity shortfall not reported"
    assert any("exam_capacity" in p for p in audit_exams(w.tid)), "independent verifier did not see it"


def test_EX09_replacement_invigilator_becomes_unavailable():
    """Exam duty of A covered by B (leave engine); B then takes leave: duty must be re-covered or flagged uncovered."""
    w = sw()
    date = dt.date(2027, 4, 6)
    v = mkexam(w, weekdays(dt.date(2027, 4, 5), 6))
    duty = next(d for d in v["duties"] if any(x["date"] == "2027-04-06" for x in d["items"]))
    a_id = duty["teacher"]
    i = w.apply(a_id, date)
    w.decide(i, "approve")
    rows = [r for r in w.subs(i) if r["period"] >= 100 and r["substitute_key"]]
    if not rows:
        pytest.skip("no exam duty row covered")
    b_key = rows[0]["substitute_key"]
    b_id = next(t.id for t in w.term_data().teachers if (t.short or t.name).lower() == b_key.lower())
    j = w.apply(b_id, date)
    w.decide(j, "approve")
    probs = audit_subs(w.tid)
    assert not probs, probs[:5]
