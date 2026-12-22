"""TT: timetable generation, validation, editing, approval, publication, repair, versions - judged by the independent verifier."""
import copy
import datetime as dt
import threading
import time

import pytest

import common as C
from common import H, World, mk_user, retag, sql, store, L
from datasets import small_data, sub_data, complex_data
from state import final_tt
from verify import expand, hours_by_section_subject, quality, required_hours, verify_timetable
from app.models import TermData, Allotment, LabItem, Combined


def hard(vs):
    return [v for v in vs if v.sev == "hard"]


def gen(data, limit=30, approve=False):
    w = World(retag(data, C.tag()), time_limit=limit, approve=approve)
    return w


# ------------------------------------------------------------- feasible datasets


def test_TT01_small_feasible_is_independently_valid_and_complete():
    w = gen(small_data(), 20, approve=True)
    res = w.last_job["result"]
    assert res["status"] in ("optimal", "feasible"), res
    data, ents = w.term_data(), w.entries()
    assert hard(verify_timetable(data, ents)) == []
    got, req = hours_by_section_subject(data, ents), required_hours(data)
    assert {k: v for k, v in got.items()} == {k: v for k, v in req.items()}, "placed hours differ from the required weekly hours"
    prod = [i for i in w.tt()["issues"] if i["severity"] == "error"]
    assert prod == []


def test_TT02_normal_department_dataset_valid_and_quality_recorded():
    w = gen(sub_data(), 40, approve=True)
    assert w.last_job["result"]["status"] in ("optimal", "feasible")
    data, ents = w.term_data(), w.entries()
    assert hard(verify_timetable(data, ents)) == []
    q = quality(data, ents)
    print("QUALITY normal", q)
    assert q["section_gaps"] == 0, f"quality: {q['section_gaps']} section gap period(s)"


def test_TT03_complex_dataset_54_faculty_14_sections_shared_resources():
    data = retag(complex_data(), C.tag())
    w = World(data, time_limit=150, approve=False)
    st = w.last_job
    assert st["state"] in ("done", "failed", "cancelled", "refused"), st
    if st["state"] == "refused":
        pytest.skip(f"data refused: {st['detail']}")
    res = st["result"]
    print("COMPLEX", res["status"], res.get("seconds"), "unplaced", len(res.get("unplaced") or []))
    assert res["status"] in ("optimal", "feasible", "partial", "infeasible", "timeout")
    if w.ttid:
        d, ents = w.term_data(), w.entries()
        vs = verify_timetable(d, ents, expect_complete=(res["status"] in ("optimal", "feasible")))
        print("COMPLEX quality", quality(d, ents))
        assert hard(vs) == [], [str(v) for v in hard(vs)[:8]]
        assert res["status"] in ("optimal", "feasible"), f"complex dataset not fully solved: {res['status']}, unplaced {len(res.get('unplaced') or [])}"


def test_TT04_saturday_half_day_period_vii_and_lab_rules():
    d = retag(sub_data(days=("Mon", "Tue", "Wed", "Thu", "Fri", "Sat")), C.tag())
    d.settings.closed = [[5, 4], [5, 5], [5, 6]]
    d.settings.last_period_labs_only = True
    d.combined = [Combined(id="coe", name="COE", sections=["A", "B", "C"], teachers=["T1"], halls=3, sessions=1, allow_closed=True, fixed=[[5, 4]])]
    w = World(d, time_limit=40, approve=False)
    assert w.ttid, w.last_job
    data, ents = w.term_data(), w.entries()
    vs = hard(verify_timetable(data, ents))
    assert vs == [], [str(v) for v in vs[:8]]
    acts, _ = expand(data, ents)
    sat_after = [a for a in acts if a["day"] == 5 and a["p0"] >= 4 and a["kind"] != "cb"]
    assert not sat_after, "regular class placed after lunch on Saturday"
    last = [a for a in acts if a["kind"] == "al" and a["dur"] == 1 and a["p0"] == len(data.settings.periods) - 1]
    assert not last, "single-period lecture in period VII although last_period_labs_only is set"


# ------------------------------------------------------------- impossible configurations


def _classify(w):
    j = w.last_job
    if j.get("state") == "refused":
        return "refused", None
    res = j.get("result") or {}
    return res.get("status"), res


def _assert_honest(w, label):
    """Whatever the outcome, no stored timetable may be an invalid timetable presented as success."""
    kind, res = _classify(w)
    assert kind in ("refused", "infeasible", "partial", "timeout", "optimal", "feasible", "invalid", None), (label, kind)
    if w.ttid:
        data, ents = w.term_data(), w.entries()
        vs = verify_timetable(data, ents, expect_complete=True)
        missing = [v for v in vs if v.code == "missing"]
        other = [v for v in hard(vs) if v.code != "missing"]
        assert other == [], f"{label}: stored timetable breaks mandatory rules ({kind}): {[str(v) for v in other[:5]]}"
        if kind in ("optimal", "feasible"):
            assert not missing, f"{label}: status '{kind}' but classes missing: {[str(v) for v in missing[:3]]}"
        if kind == "partial":
            assert missing and (res.get("unplaced")), f"{label}: partial status without a list of unplaced classes"
    return kind


def test_TT05_impossible_teacher_overload():
    d = small_data()
    d.allotments.append(Allotment(id="x1", section="A", subject="S2", teachers=["T1"], sessions=20, max_per_day=5))
    d.allotments.append(Allotment(id="x2", section="B", subject="S2", teachers=["T1"], sessions=20, max_per_day=5))
    w = gen(d, 15)
    kind = _assert_honest(w, "teacher needs >40 periods")
    assert kind in ("refused", "infeasible", "partial", "timeout"), f"impossible workload reported as '{kind}'"


def test_TT06_impossible_single_hall_for_three_full_sections():
    d = small_data()
    d.rooms = [r for r in d.rooms if r.id not in ("H2",)]
    d.sections.append(__import__("app.models", fromlist=["Section"]).Section(id="C", name="3C", strength=60, batches=2))
    for j in range(3):
        d.allotments.append(Allotment(id=f"c{j}", section="C", subject="S1", teachers=["T3"], sessions=4))
    w = gen(d, 15)
    kind = _assert_honest(w, "one lecture hall")
    print("single hall ->", kind)


def test_TT07_impossible_conflicting_fixed_periods():
    d = small_data()
    d.allotments[0].fixed = [[0, 0]]
    d.allotments[1].fixed = [[0, 0]]  # same section A, same slot, different teachers
    w = gen(d, 15)
    kind = _assert_honest(w, "conflicting fixed periods")
    assert kind in ("refused", "infeasible", "partial", "timeout"), f"two fixed classes of one section at the same slot reported as '{kind}'"


def test_TT08_impossible_restricted_availability():
    d = small_data()
    d.teachers[0].unavailable = [[dd, p] for dd in range(5) for p in range(7)]  # T1 never available but teaches 8 periods
    w = gen(d, 15)
    kind = _assert_honest(w, "teacher never available")
    assert kind in ("refused", "infeasible", "partial", "timeout"), kind


def test_TT09_impossible_excess_hours_for_a_section():
    d = small_data()
    for j in range(4):
        d.allotments.append(Allotment(id=f"e{j}", section="A", subject="S3", teachers=["T5"], sessions=6, max_per_day=2))
    w = gen(d, 15)
    kind = _assert_honest(w, "section needs more periods than exist")
    assert kind in ("refused", "infeasible", "partial", "timeout"), kind


def test_TT10_impossible_insufficient_labs_shared_elective_synchronisation():
    d = small_data()
    d.rooms = [r for r in d.rooms if r.id != "L2"]  # labs for LY point to L2 which no longer exists
    w = gen(d, 15)
    kind = _assert_honest(w, "missing laboratory")
    assert kind in ("refused", "infeasible", "partial", "timeout"), kind
    d2 = small_data()
    d2.combined[0].teachers = ["T1"]   # elective teacher also teaches S1 in both sections; elective needs both sections free at once
    d2.teachers[0].unavailable = [[dd, p] for dd in range(5) for p in range(1, 7)]
    w2 = gen(d2, 15)
    _assert_honest(w2, "shared elective sync")


# ------------------------------------------------------------- approval / publication gates


def test_TT11_incomplete_or_invalid_timetable_cannot_be_approved_or_published():
    d = small_data()
    d.teachers[0].unavailable = [[dd, p] for dd in (0, 1, 2) for p in range(7)]  # T1 has 4 sessions/week at one per day but only 2 days left
    w = gen(d, 15)
    assert w.ttid, w.last_job
    res = w.last_job["result"]
    assert res["status"] == "partial" and res["unplaced"], res
    miss = [v for v in verify_timetable(w.term_data(), w.entries()) if v.code == "missing"]
    assert miss, "independent verifier must also see the missing sessions"
    r = w.set_status("final")
    rev = w.tt()["timetable"]["revision"]
    pub = w.su.post(f"/api/timetables/{w.ttid}/publish", json={"revision": rev, "published": True}, headers=H)
    assert not (r.status_code == 200), f"a PARTIAL timetable with {len(miss)} class(es) missing ({[str(m) for m in miss]}) was approved as Final (HTTP {r.status_code}); publish returned {pub.status_code}"


def test_TT12_manual_edit_creating_conflict_is_flagged_and_blocks_approval():
    w = gen(sub_data(), 30)
    tt = w.tt()
    ents = tt["entries"]
    data = w.term_data()
    # find two entries of the same teacher (different slots) and move one onto the other's slot
    acts, _ = expand(data, ents)
    byt = {}
    for a in acts:
        for t in a["parts"][0]["teachers"]:
            byt.setdefault(t, []).append(a)
    t, lst = next((t, l) for t, l in byt.items() if len(l) >= 2 and l[0]["kind"] == "al" and l[1]["kind"] == "al" and l[0]["day"] != l[1]["day"])
    src, dst = lst[0], lst[1]
    r = w.ed.patch(f"/api/timetables/{w.ttid}/entries/{src['id']}", json={"revision": tt["timetable"]["revision"], "day": dst["day"], "period": dst["p0"], "auto_room": True}, headers=H)
    assert r.status_code == 200, r.text
    now = w.entries()
    vs = hard(verify_timetable(data, now))
    assert any(v.code == "teacher_clash" for v in vs), "scenario failed to create a clash"
    body = r.json()
    flagged = bool(body.get("issues") or body.get("warnings") or body.get("errors") or body.get("counts"))
    prod_errors = [i for i in w.tt()["issues"] if i["severity"] == "error"]
    assert prod_errors, "production checker also misses the clash"
    ap = w.set_status("final")
    assert ap.status_code != 200, f"timetable with {len(prod_errors)} mandatory-constraint error(s) approved as Final; edit response flagged={flagged}"


def test_TT13_final_timetable_is_locked_and_withdrawal_is_hod_only():
    w = gen(sub_data(), 30, approve=True)
    tt = w.tt()
    r = w.ed.patch(f"/api/timetables/{w.ttid}/entries/0", json={"revision": tt["timetable"]["revision"], "day": 1, "period": 1}, headers=H)
    assert r.status_code == 409
    r = w.ed.patch(f"/api/timetables/{w.ttid}", json={"revision": tt["timetable"]["revision"], "status": "tentative"}, headers=H)
    assert r.status_code == 403
    r = w.ed.patch(f"/api/timetables/{w.ttid}", json={"revision": tt["timetable"]["revision"], "status": "final"}, headers=H)
    assert r.status_code == 403
    r = w.ed.delete(f"/api/timetables/{w.ttid}", headers=H)
    assert r.status_code in (403, 409), f"an editor deleted the approved FINAL timetable (HTTP {r.status_code}); leave arrangements depend on it"


def test_TT14_only_one_final_timetable_per_term():
    w = gen(sub_data(), 30, approve=True)
    first = w.ttid
    st = w.generate(time_limit=30, approve=False, name="Second", seed=3)
    second = st["result"]["timetable_id"]
    r = w.set_status("final", ttid=second)
    finals = [t for t in store.list_timetables(w.tid) if t["status"] == "final"]
    assert len(finals) == 1, f"{len(finals)} timetables are 'final' in the same term ({[t['name'] for t in finals]}); nothing is superseded, readers pick one by creation order"


def test_TT15_publication_snapshot_is_historical_but_live_views_diverge():
    w = gen(sub_data(), 30)
    tt = w.tt()
    r = w.su.post(f"/api/timetables/{w.ttid}/publish", json={"revision": tt["timetable"]["revision"], "published": True}, headers=H)
    assert r.status_code == 200
    token = r.json()["token"]
    snap1 = w.su.get(f"/api/public/{token}").json()
    tt = w.tt()
    e0 = tt["entries"][0]
    new_day = (e0["day"] + 1) % 5
    r = w.ed.patch(f"/api/timetables/{w.ttid}/entries/0", json={"revision": tt["timetable"]["revision"], "day": new_day, "period": e0["period"]}, headers=H)
    # published (tentative) timetables may be edited; the public page must not silently diverge from the edited one without a re-publish flag
    snap2 = w.su.get(f"/api/public/{token}").json()
    live = w.entries()[0]
    changed = live["day"] != e0["day"]
    same_snapshot = snap1["flats"] == snap2["flats"]
    assert not (changed and same_snapshot and r.status_code == 200), "published timetable edited after publication: public snapshot stays on the old version with no 'outdated' marker, while faculty (/api/my) read the live entries"


def test_TT16_concurrent_edits_by_two_administrators_no_lost_update():
    w = gen(sub_data(), 30)
    tt = w.tt()
    rev = tt["timetable"]["revision"]
    ed2 = mk_user(f"ed2_{w.tag}", "editor")
    out = [None, None]

    def go(n, c, idx, day):
        out[n] = c.patch(f"/api/timetables/{w.ttid}/entries/{idx}", json={"revision": rev, "day": day, "period": 0}, headers=H).status_code
    t1 = threading.Thread(target=go, args=(0, w.ed, 0, 1))
    t2 = threading.Thread(target=go, args=(1, ed2, 1, 2))
    t1.start(); t2.start(); t1.join(); t2.join()
    assert sorted(out) == [200, 409], out


def test_TT17_term_data_edit_race_second_save_rejected():
    w = gen(sub_data(), 20)
    t = w.su.get(f"/api/terms/{w.tid}").json()
    a = w.su.put(f"/api/terms/{w.tid}/data", json={"revision": t["revision"], "data": t["data"]}, headers=H)
    b = w.ed.put(f"/api/terms/{w.tid}/data", json={"revision": t["revision"], "data": t["data"]}, headers=H)
    assert (a.status_code, b.status_code) == (200, 409)


# ------------------------------------------------------------- repair


def _moved(old, new):
    o = {(e["key"], e["day"], e["period"]) for e in old}
    n = {(e["key"], e["day"], e["period"]) for e in new}
    return len(o - n)


def test_TT18_repair_preserves_unaffected_and_fixes_new_constraint():
    w = gen(sub_data(), 30, approve=False)
    base = w.entries()
    data = w.term_data()
    acts, _ = expand(data, base)
    victim = "T1"
    day = next(a["day"] for a in acts if any(victim in pt["teachers"] for pt in a["parts"]))
    t = next(x for x in data.teachers if x.id == victim)
    t.unavailable = [[day, p] for p in range(7)]
    assert w.save_data(data).status_code == 200
    broken = [a for a in acts if a["day"] == day and any(victim in pt["teachers"] for pt in a["parts"])]
    # at least the entries on that day must move (lower bound)
    rr = w.su.post(f"/api/timetables/{w.ttid}/repair", json={"time_limit": 30}, headers=H)
    assert rr.status_code == 200, rr.text
    st = C.wait_job(w.su, rr.json()["job"])
    res = st["result"]
    assert res["status"] in ("optimal", "feasible"), res
    new = store.get_timetable(res["timetable_id"])["entries"]
    vs = hard(verify_timetable(w.term_data(), new))
    assert vs == [], [str(v) for v in vs[:5]]
    moved = _moved(base, new)
    lb = len(broken)
    print(f"REPAIR moved {moved}, independent lower bound {lb}, solver says {res.get('moved')}")
    assert moved <= lb + 6, f"repair moved {moved} sessions; at least {lb} had to move (excess {moved - lb})"
    # original timetable untouched
    assert store.get_timetable(w.ttid)["entries"] == base


def test_TT19_failed_repair_does_not_corrupt_existing_valid_timetable():
    w = gen(sub_data(), 30, approve=True)
    base = store.get_timetable(w.ttid)
    data = w.term_data()
    for t in data.teachers:
        if t.id == "T1":
            t.unavailable = [[dd, p] for dd in range(5) for p in range(7)]  # T1 teaches 3+ sections but is never available
    assert w.save_data(data).status_code == 200
    rr = w.su.post(f"/api/timetables/{w.ttid}/repair", json={"time_limit": 15}, headers=H)
    if rr.status_code != 200:
        assert rr.status_code == 422
        outcome = "refused"
    else:
        st = C.wait_job(w.su, rr.json()["job"])
        outcome = st["result"]["status"] if st.get("result") else st["state"]
        assert outcome in ("infeasible", "partial", "timeout", "failed", "invalid"), f"impossible repair reported as {outcome}"
    after = store.get_timetable(w.ttid)
    assert after["entries"] == base["entries"] and after["status"] == "final", "failed repair altered the approved timetable"
    # HOD approval stays on a timetable that no longer satisfies the data: it must be flagged
    errs = [i for i in w.tt()["issues"] if i["severity"] == "error"]
    assert errs, "approved timetable violates teacher availability after the data change but the checker reports nothing"


def test_TT20_data_change_after_approval_is_flagged_on_final_timetable():
    w = gen(sub_data(), 30, approve=True)
    data = w.term_data()
    data.allotments = [a for a in data.allotments if a.id != "aA0"]
    assert w.save_data(data).status_code == 200
    tt = w.tt()
    assert tt["timetable"]["status"] == "final"
    assert any(i["severity"] == "error" for i in tt["issues"]), "removing an allotment leaves orphan sessions on the FINAL timetable without any error"
    vs = hard(verify_timetable(w.term_data(), w.entries()))
    assert any(v.code == "orphan" for v in vs), "independent verifier did not see the orphan sessions"


def test_TT21_faculty_personal_schedule_matches_independent_expansion():
    w = gen(sub_data(), 30, approve=True)
    data, ents = w.term_data(), w.entries()
    acts, _ = expand(data, ents)
    for t in data.teachers:
        c = w.fac(t.id)
        r = c.get("/api/my")
        assert r.status_code == 200, r.text
        mine = {(f["day"], f["period"], f["duration"]) for f in r.json()["flats"]}
        exp = set()
        for a in acts:
            if any(t.id in pt["teachers"] for pt in a["parts"]):
                exp.add((a["day"], a["p0"], a["dur"]))
        assert mine == exp, f"{t.name}: personal schedule differs from the timetable ({sorted(mine ^ exp)[:4]})"
