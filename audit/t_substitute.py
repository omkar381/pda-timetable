"""SB: substitute allocation, verified independently (eligibility oracle, coverage accounting, maximum-coverage model)."""
import datetime as dt
import itertools
import json
import random

import pytest

import common as C
from common import H, World, mk_user, retag, sql, store, L
from datasets import sub_data
from state import audit_subs, expected_class_slots, final_tt, exam_rows, leave_map, audit_all
from verify import (expand, hm, max_cov_cpsat, max_coverage, oracle_eligible, overlap, period_spans, quality, verify_timetable)
from app.models import TermData

_dates = iter(d for d in (dt.date(2027, 2, 1) + dt.timedelta(days=i) for i in range(400)) if d.weekday() < 5)


def next_date():
    return next(_dates)


def sw(n_theory=8, **kw):
    w = World(retag(sub_data(n_theory), C.tag()), time_limit=30, **kw)
    w.hod_x = w.hod
    assert w.ttid, w.last_job
    return w


@pytest.fixture(scope="module")
def BASE():
    return sw()


def absent(w, tids, date, approve_order=None, type_code="CL", half=""):
    ids = {}
    for t in tids:
        ids[t] = w.apply(t, date, half=half, type_code=type_code)
    for t in (approve_order or tids):
        w.decide(ids[t], "approve")
    return ids


def cover_count(w, ids):
    rows = [r for i in ids.values() for r in w.subs(i)]
    return sum(1 for r in rows if r["substitute_key"] and r["status"] == "confirmed"), len(rows)


def oracle_slots(w, tids, date):
    data = w.term_data()
    tt = final_tt(w.tid)
    spans = period_spans(data.settings)
    rows_ex, excl = exam_rows(w.tid, data)
    lv = leave_map()
    slots, options = [], {}
    acts, _ = expand(data, tt["entries"])
    n = 0
    for t in tids:
        for (iso, p0) in sorted(expected_class_slots(data, tt["entries"], t, date, "")):
            a = next(x for x in acts if x["p0"] == p0 and any(t in pt["teachers"] for pt in x["parts"]) and
                     data.settings.days[x["day"]].lower()[:3] == date.strftime("%a").lower())
            s, e = spans[p0][0], spans[min(len(spans) - 1, p0 + a["dur"] - 1)][1]
            lab = a["kind"] == "lab"
            sid = f"{t}@{p0}"
            slots.append((sid, s, e, iso))
            el = oracle_eligible(data, tt["entries"], rows_ex, lv, [], t, iso, s, e, "class", lab, excl)
            options[sid] = [k for k, v in el.items() if v is None]
    return slots, options


# ---------------------------------------------------------------- SB01 independent verification of many random multi-absence days


def test_SB01_random_multi_absence_days_invariants_and_coverage(BASE):
    w = BASE
    rng = random.Random(7)
    tids = [t.id for t in w.term_data().teachers]
    gaps = []
    problems = []
    for trial in range(14):
        k = rng.choice([1, 2, 3, 5, 6, 8, 10])
        absent_ids = rng.sample(tids, k)
        date = next_date()
        order = absent_ids[:]
        rng.shuffle(order)
        ids = absent(w, absent_ids, date, order)
        problems += [f"trial {trial} (k={k}) {p}" for p in audit_subs(w.tid, set(ids.values()))]
        got, total = cover_count(w, ids)
        slots, opts = oracle_slots(w, absent_ids, date)
        best = max_cov_cpsat(slots, opts)
        assert total == len(slots), f"trial {trial}: {len(slots)} affected classes but {total} arrangement rows"
        gaps.append((trial, k, got, best, total))
    assert not problems, "\n".join(problems[:15])
    short = [g for g in gaps if g[2] < g[3]]
    assert not short, f"OPTIMIZATION: avoidable uncovered classes (trial,k,covered,maximum,total): {short}"


# ---------------------------------------------------------------- SB02 adversarial structures through the engine (pure, deterministic)


def _flat(fid, day, period, dur, teachers, sections, subject="S0", label="Subj", rooms=("H1",)):
    from app.checker import Flat
    return Flat(id=fid, entry=None, row=None, day=day, period=period, duration=dur, sections=list(sections), batch=None, teachers=list(teachers),
                rooms=list(rooms), needs=[60], subject=subject, subject_key=f"sub:{subject}", label=label)


def _engine(flats, nteach=("A", "B", "X", "Y")):
    from app.models import Settings, Teacher, Section, Subject, Room
    from app.substitute import Engine
    data = TermData(settings=Settings(days=["Mon", "Tue", "Wed", "Thu", "Fri"]), rooms=[Room(id="H1", name="H1", capacity=70)],
                    teachers=[Teacher(id=t, name=t, short=t) for t in nteach],
                    sections=[Section(id="s1", name="3A", semester="3"), Section(id="s2", name="3B", semester="3")],
                    subjects=[Subject(id="S0", code="S0", short="S0", L=3)])
    return Engine(data, flats, [])


def test_SB02_one_teacher_two_slots_greedy_must_reach_maximum():
    """A absent, classes at P2(single) and P1-P2(lab). X free P1-2, Y busy P1 but free P2. Max coverage = 2 (A@P2<-Y, A@P1-2<-X)."""
    flats = [_flat("f1", 0, 1, 1, ["A"], ["s1"]), _flat("f2", 0, 0, 2, ["A"], ["s1"], label="Lab"),  # f2 overlaps f1 (P1)
             _flat("g1", 0, 0, 1, ["Y"], ["s2"]),                                                      # Y busy at P1 -> can only take f1 if at P2 ... f1 is P2
             _flat("g2", 0, 3, 1, ["X"], ["s1"])]                                                      # X teaches section s1 (tier 0) elsewhere
    eng = _engine(flats)
    from app.substitute import Taken
    d0 = dt.date(2027, 3, 1)  # Monday
    slots = eng.slots("A", [d0])
    away = {d0.isoformat(): {"a": [""]}}
    res = eng.allot(slots, "A", away, Taken(), {})
    got = sum(1 for r in res.values() if r["key"])
    opts = {}
    spans = {s.key: s for s in slots}
    cand = {s.key: [c["id"] for c in eng.candidates(s, "A", away, Taken())] for s in slots}
    best = max_cov_cpsat([(s.key, s.start, s.end, s.date) for s in slots], cand)
    assert got == best, f"covered {got} of max {best}: {res}"


def test_SB03_cross_leave_joint_allotment_reaches_maximum():
    """The avoidable-loss example from the brief: leaves A and B approved one after the other. Decided together they must cover both."""
    flats = [_flat("a1", 0, 1, 1, ["A"], ["s1"]), _flat("b1", 0, 0, 2, ["B"], ["s2"], label="BLab"),
             _flat("y0", 0, 0, 1, ["Y"], ["s2"]), _flat("x0", 0, 4, 1, ["X"], ["s1"])]
    eng = _engine(flats)
    from app.substitute import Taken
    d0 = dt.date(2027, 3, 1)
    away = {d0.isoformat(): {"a": [""], "b": [""]}}
    sa, sb = eng.slots("A", [d0]), eng.slots("B", [d0])
    for sl in sa:
        sl.app, sl.absent = 1, "A"
    for sl in sb:
        sl.app, sl.absent = 2, "B"
    res = eng.allot(sa + sb, "", away, Taken(), {})
    got = sum(1 for r in res.values() if r["key"])
    cand = {s.uid: [c["id"] for c in eng.candidates(s, s.absent, away, Taken())] for s in sa + sb}
    best = max_cov_cpsat([(s.uid, s.start, s.end, s.date) for s in sa + sb], cand)
    assert got == best == 2, f"joint allotment covers {got} of a possible {best}: {res}"


def test_SB04_engine_vs_exhaustive_enumeration_random_small_instances():
    """Compare the engine with exhaustive search on 300 random tiny instances (one leave at a time, all slots of one teacher)."""
    from app.substitute import Taken
    rng = random.Random(11)
    teachers = ["A", "X", "Y", "Z", "W"]
    worse = 0
    lines = []
    for n in range(300):
        flats = []
        fid = 0
        for t in teachers:
            for p in range(7):
                if rng.random() < (0.35 if t != "A" else 0.4):
                    dur = 2 if (p < 6 and rng.random() < 0.25) else 1
                    flats.append(_flat(f"f{fid}", 0, p, dur, [t], [rng.choice(["s1", "s2"])]))
                    fid += 1
        # discard overlapping own classes
        seen, clean = {}, []
        for f in flats:
            cells = {(tt, q) for tt in f.teachers for q in range(f.period, f.period + f.duration)}
            if any(c in seen for c in cells):
                continue
            seen.update({c: 1 for c in cells})
            clean.append(f)
        eng = _engine(clean, teachers)
        d0 = dt.date(2027, 3, 1)
        slots = eng.slots("A", [d0])
        if not slots:
            continue
        away = {d0.isoformat(): {"a": [""]}}
        res = eng.allot(slots, "A", away, Taken(), {})
        got = sum(1 for r in res.values() if r["key"])
        cand = {s.key: [c["id"] for c in eng.candidates(s, "A", away, Taken())] for s in slots}
        ex = max_coverage([(s.key, s.start, s.end, s.date) for s in slots], cand)
        assert ex == max_cov_cpsat([(s.key, s.start, s.end, s.date) for s in slots], cand), "the two independent oracles disagree (oracle bug)"
        # every chosen candidate must be in the candidate set and non-clashing (hard correctness)
        used = {}
        for s in slots:
            k = res[s.key]["key"]
            if k:
                assert k in cand[s.key], f"instance {n}: {k} chosen but not eligible"
                for s2, k2 in used.items():
                    if k2 == k:
                        o = next(x for x in slots if x.key == s2)
                        assert not overlap(o.start, o.end, s.start, s.end), f"instance {n}: {k} double-booked"
                used[s.key] = k
        if got < ex:
            worse += 1
            lines.append((n, got, ex))
    assert worse == 0, f"OPTIMIZATION: engine under-covered in {worse}/300 random instances (instance, covered, maximum): {lines[:8]}"


# ---------------------------------------------------------------- SB05..: scenario behaviours


def test_SB05_everyone_absent_every_class_flagged_uncovered():
    w = sw()
    tids = [t.id for t in w.term_data().teachers]
    date = next_date()
    ids = absent(w, tids, date)
    probs = audit_subs(w.tid, set(ids.values()))
    assert not probs, probs[:10]
    covered, total = cover_count(w, ids)
    assert total > 0 and covered == 0
    assert all(r["status"] == "unfilled" and r["reason"] for i in ids.values() for r in w.subs(i))


def test_SB06_exactly_one_free_teacher_is_used_without_double_booking():
    w = sw()
    tids = [t.id for t in w.term_data().teachers]
    date = next_date()
    keep = "T5"
    ids = absent(w, [t for t in tids if t != keep], date)
    assert not audit_subs(w.tid, set(ids.values()))
    slots, opts = oracle_slots(w, [t for t in tids if t != keep], date)
    got, total = cover_count(w, ids)
    assert got == max_cov_cpsat(slots, opts), f"covered {got}, maximum {max_cov_cpsat(slots, opts)}"
    mine = [r for i in ids.values() for r in w.subs(i) if (r["substitute_key"] or "").lower() == w.key(keep).lower()]
    spans = [(r["date"], r["start_min"] or period_spans(w.term_data().settings)[r["period"]][0]) for r in mine]
    assert len(spans) == len(set(spans))


def test_SB07_half_the_department_absent_fully_audited():
    w = sw()
    tids = [t.id for t in w.term_data().teachers]
    date = next_date()
    six = tids[:6]
    ids = absent(w, six, date)
    assert not audit_subs(w.tid, set(ids.values()))
    slots, opts = oracle_slots(w, six, date)
    got, total = cover_count(w, ids)
    best = max_cov_cpsat(slots, opts)
    assert got == best, f"OPTIMIZATION: covered {got}/{total}, maximum possible {best}"


def test_SB08_substitute_who_later_takes_leave_is_replaced_not_kept():
    w = sw()
    date = next_date()
    i = absent(w, ["T1"], date)["T1"]
    rows = [r for r in w.subs(i) if r["substitute_key"]]
    assert rows, "need a covered class for this scenario"
    sub = rows[0]["substitute_key"]
    sub_id = next(t.id for t in w.term_data().teachers if (t.short or t.name).lower() == sub.lower())
    j = w.apply(sub_id, date)
    w.decide(j, "approve")
    probs = audit_subs(w.tid)
    assert not probs, probs
    now = [r for r in w.subs(i) if r["date"] == rows[0]["date"] and r["period"] == rows[0]["period"]][0]
    assert (now["substitute_key"] or "").lower() != sub.lower(), "absent substitute still holds the arrangement"


def test_SB09_manual_substitute_validation_and_lock():
    w = sw()
    data = w.term_data()
    tt = final_tt(w.tid)
    spans = period_spans(data.settings)
    me = next(t.id for t in data.teachers if t.short == w.key("T1"))
    # a generated timetable can leave a teacher without any class on a weekday
    date = next(d for d in (next_date() for _ in range(5)) if expected_class_slots(data, tt["entries"], me, d, ""))
    i = absent(w, ["T1"], date)["T1"]
    rows = [r for r in w.subs(i)]
    assert rows, "classes on the day of the leave, but no arrangement"
    busy = []
    # an hour of the absence in which a colleague has a class of their own (not every hour of a generated timetable has one)
    for r0 in rows:
        s0, e0 = spans[r0["period"]][0], spans[min(len(spans) - 1, r0["period"] + (r0["duration"] or 1) - 1)][1]
        el = oracle_eligible(data, tt["entries"], [], leave_map(), [], me, r0["date"], s0, e0, "class", False, set())
        busy = [tid_ for tid_, why in el.items() if why == "own class/lab"]
        if busy and any(why is None for why in el.values()):
            break
    assert busy, "scenario needs a busy colleague"
    r = w.su.post(f"/api/leave/apps/{i}/substitute", json={"date": r0["date"], "period": r0["period"], "key": w.key(busy[0])}, headers=H)
    assert r.status_code == 409, f"a colleague with a class at that hour was accepted ({r.status_code})"
    r = w.su.post(f"/api/leave/apps/{i}/substitute", json={"date": r0["date"], "period": r0["period"], "key": w.key("T1")}, headers=H)
    assert r.status_code == 409, "the absent teacher chosen as own substitute"
    free = [tid_ for tid_, why in el.items() if why is None]
    pick = free[-1]
    assert w.su.post(f"/api/leave/apps/{i}/substitute", json={"date": r0["date"], "period": r0["period"], "key": w.key(pick)}, headers=H).status_code == 200
    w.su.post(f"/api/leave/apps/{i}/allot", headers=H)  # re-run automatic allotment: manual choice (locked) must survive
    now = [r for r in w.subs(i) if r["date"] == r0["date"] and r["period"] == r0["period"]][0]
    assert now["substitute_key"].lower() == w.key(pick).lower() and now["locked"] == 1
    assert not audit_subs(w.tid)


def test_SB10_repeated_allocation_is_idempotent():
    w = sw()
    date = next_date()
    i = absent(w, ["T2", "T3"], date)["T2"]
    n0 = len(w.subs(i))
    snaps = []
    for _ in range(3):
        assert w.su.post(f"/api/leave/apps/{i}/allot", headers=H).status_code == 200
        snaps.append(len(w.subs(i)))
    assert set(snaps) == {n0}, snaps
    keys = [(r["date"], r["period"]) for r in w.subs(i)]
    assert len(keys) == len(set(keys))
    assert not audit_subs(w.tid)


def test_SB11_cancel_leave_reconciles_arrangements_and_frees_substitute():
    w = sw()
    date = next_date()
    tids = ["T1", "T2"]
    ids = absent(w, tids, date)
    i = ids["T1"]
    w.decide(i, "cancel", comment="cancel for audit")
    assert all(r["status"] == "cancelled" for r in w.subs(i))
    assert not audit_subs(w.tid)
    # the freed substitute can now be used by the other leave: re-run its allocation and verify optimality against the oracle
    w.su.post(f"/api/leave/apps/{ids['T2']}/allot", headers=H)
    slots, opts = oracle_slots(w, ["T2"], date)
    got, total = cover_count(w, {"T2": ids["T2"]})
    assert got == max_cov_cpsat(slots, opts)


def test_SB12_substitute_unavailable_after_allocation_is_revalidated():
    w = sw()
    date = next_date()
    i = absent(w, ["T1"], date)["T1"]
    row = next(r for r in w.subs(i) if r["substitute_key"])
    sub = row["substitute_key"]
    data = w.term_data()
    t = next(x for x in data.teachers if (x.short or x.name).lower() == sub.lower())
    di = next(k for k, n in enumerate(data.settings.days) if n[:3].lower() == dt.date.fromisoformat(row["date"]).strftime("%a").lower())
    t.unavailable = [[di, row["period"]]]
    assert w.save_data(data).status_code == 200
    probs = audit_subs(w.tid)
    assert not probs, "substitute became unavailable but the arrangement was not revalidated: " + "; ".join(probs[:3])


def _exam_plan(w, date, hh_mm=None, name="IA audit"):
    """CIE plan with one paper per day over 5 consecutive weekdays starting at ``date`` (so every date carries papers)."""
    days, x = [], date
    while len(days) < 5:
        if x.weekday() < 5:
            days.append(x.isoformat())
        x += dt.timedelta(days=1)
    body = {"name": name, "dates": days, "semesters": ["3"], "exclude": [], "max_per_day": 6}
    if hh_mm:
        body["times"] = {"3": [{"start": hh_mm[0], "end": hh_mm[1]}]}
    r = w.su.post(f"/api/terms/{w.tid}/tests", json=body, headers=H)
    assert r.status_code == 200, r.text
    return r.json()


def test_SB13_exam_duty_given_to_a_substitute_after_allocation():
    w = sw()
    date = next_date()
    i = absent(w, ["T1"], date)["T1"]
    row = next(r for r in w.subs(i) if r["substitute_key"] and r["period"] < 100)
    sub = row["substitute_key"]
    sub_id = next(t.id for t in w.term_data().teachers if (t.short or t.name).lower() == sub.lower())
    spans = period_spans(w.term_data().settings)
    s0 = spans[row["period"]][0]
    hh, mm = divmod(s0, 60)
    view = _exam_plan(w, dt.date.fromisoformat(row["date"]), (f"{hh:02d}:{mm:02d}", f"{hh + 1:02d}:{mm:02d}"))
    cand = [x for x in view["rows"] if x.get("date") == row["date"]]
    assert cand, "the exam plan placed no paper on the leave date"
    rowkey = cand[0]["key"]
    tv = w.su.get(f"/api/tests/{view['test']['id']}").json()
    r2 = w.su.post(f"/api/tests/{view['test']['id']}/people", json={"revision": tv["test"]["revision"], "row": rowkey, "staff": None, "invig": [sub_id]}, headers=H)
    assert r2.status_code == 200, r2.text
    probs = audit_subs(w.tid)
    assert not any("exam duty" in p for p in probs), "substitute now has an exam duty at the same hour; arrangement not reconciled: " + "; ".join(probs[:2])


def test_SB14_exam_cancelled_or_rescheduled_leaves_no_stale_exam_arrangement():
    w = sw()
    date = next_date()
    view = _exam_plan(w, date, name="IA2 audit")
    duty = next((d for d in view["duties"] if any(x["date"] == date.isoformat() for x in d["items"])), None)
    assert duty, "no teacher has an exam duty on the leave date"
    tid_ = duty["teacher"]
    i = absent(w, [tid_], date)[tid_]
    exam_rows_ = [x for x in w.subs(i) if x["period"] >= 100]
    assert exam_rows_, "exam duty of the absent teacher must appear in the arrangement"
    assert w.su.delete(f"/api/tests/{view['test']['id']}", headers=H).status_code == 200
    now = [x for x in w.subs(i) if x["period"] >= 100 and x["status"] == "confirmed"]
    assert not now, f"cancelled examination still has {len(now)} active duty arrangement(s)"


def test_SB15_exam_leave_conflict_leave_applied_after_duty_and_exam_before_leave():
    w = sw()
    date = next_date()
    view = _exam_plan(w, date, name="IA3 audit")
    duty = next((d for d in view["duties"] if any(x["date"] == date.isoformat() for x in d["items"])), None)
    t0 = duty["teacher"]
    i = absent(w, [t0], date)[t0]
    tv = w.su.get(f"/api/tests/{view['test']['id']}").json()
    body = {"name": "IA3 audit", "dates": view["plan"]["dates"], "semesters": ["3"], "exclude": [], "max_per_day": 6, "revision": tv["test"]["revision"], "regenerate": True}
    r = w.su.put(f"/api/tests/{view['test']['id']}", json=body, headers=H)
    assert r.status_code == 200
    ex = [x for d in r.json()["duties"] if d["teacher"] == t0 for x in d["items"] if x["date"] == date.isoformat()]
    assert not ex, f"exam planner (re)assigned {len(ex)} duty(ies) on {date} to a teacher on approved leave"


def test_SB16_daily_workload_limit_for_substitutes():
    """A substitute must not be pushed past the daily teaching limit (policy: limit is 'max_teacher_periods_per_day')."""
    data = retag(sub_data(), C.tag())
    data.settings.max_teacher_periods_per_day = 6
    w = World(data, time_limit=30)
    tids = [t.id for t in w.term_data().teachers]
    date = next_date()
    ids = absent(w, tids[:7], date)
    over = []
    tt = final_tt(w.tid)
    acts, _ = expand(w.term_data(), tt["entries"])
    di = next(k for k, n in enumerate(data.settings.days) if n[:3].lower() == date.strftime("%a").lower())
    load = {}
    for a in acts:
        if a["day"] == di:
            for pt in a["parts"]:
                for t in pt["teachers"]:
                    load[t] = load.get(t, 0) + a["dur"]
    extra = {}
    for r in (r for i in ids.values() for r in w.subs(i)):
        if r["substitute_key"]:
            tid_ = next(t.id for t in w.term_data().teachers if (t.short or t.name).lower() == r["substitute_key"].lower())
            extra[tid_] = extra.get(tid_, 0) + (r["duration"] or 1)
    for t, x in extra.items():
        if load.get(t, 0) + x > data.settings.max_teacher_periods_per_day:
            over.append((t, load.get(t, 0), x))
    assert not over, f"substitutes pushed beyond the {data.settings.max_teacher_periods_per_day}-period daily limit (teacher, own, substitution): {over}"


def test_SB17_priority_same_section_teacher_preferred_single_absence():
    w = sw()
    data = w.term_data()
    tt = final_tt(w.tid)
    spans = period_spans(data.settings)
    acts, _ = expand(data, tt["entries"])
    sec_of = {}
    for a in acts:
        for pt in a["parts"]:
            for t in pt["teachers"]:
                sec_of.setdefault(t, set()).add(pt["sec"])
    viol = []
    tids = [t.id for t in data.teachers if t.cadre != "Lab staff"]
    for t in tids[:8]:
        date = next_date()
        i = absent(w, [t], date)[t]
        rows = [r for r in w.subs(i) if r["substitute_key"] and r["period"] < 100]
        classes = expected_class_slots(data, tt["entries"], t, date, "")
        if len(classes) != 1:
            continue  # with several classes the global interplay may legitimately override a local preference
        r = rows[0]
        a = next(x for x in acts if x["p0"] == r["period"] and any(t in pt["teachers"] for pt in x["parts"]) and data.settings.days[x["day"]][:3].lower() == date.strftime("%a").lower())
        secs = {pt["sec"] for pt in a["parts"]}
        s, e = spans[a["p0"]][0], spans[min(len(spans) - 1, a["p0"] + a["dur"] - 1)][1]
        el = oracle_eligible(data, tt["entries"], [], leave_map(), [], t, r["date"], s, e, "class", a["kind"] == "lab", set())
        free = [k for k, why in el.items() if why is None]
        # the doc says: same-section teachers first (unless over the daily limit)
        same = [k for k in free if sec_of.get(k, set()) & secs]
        chosen = next(x.id for x in data.teachers if (x.short or x.name).lower() == r["substitute_key"].lower())
        if same and chosen not in same:
            viol.append((t, r["date"], r["period"], chosen, same))
    assert not viol, f"same-section teacher available but not chosen: {viol}"


def test_SB18_cascade_A_to_B_to_C():
    w = sw()
    date = next_date()
    iA = absent(w, ["T1"], date)["T1"]
    rowsA = [r for r in w.subs(iA) if r["substitute_key"]]
    assert rowsA
    B = rowsA[0]["substitute_key"]
    B_id = next(t.id for t in w.term_data().teachers if (t.short or t.name).lower() == B.lower())
    iB = w.apply(B_id, date)
    w.decide(iB, "approve")
    assert not audit_subs(w.tid), audit_subs(w.tid)[:5]
    nowA = [r for r in w.subs(iA) if (r["date"], r["period"]) == (rowsA[0]["date"], rowsA[0]["period"])][0]
    C_key = nowA["substitute_key"]
    if C_key:
        C_id = next(t.id for t in w.term_data().teachers if (t.short or t.name).lower() == C_key.lower())
        iC = w.apply(C_id, date)
        w.decide(iC, "approve")
        w.decide(iB, "cancel", comment="B leave cancelled")
        w.su.post(f"/api/leave/apps/{iA}/allot", headers=H)
        assert not audit_subs(w.tid), audit_subs(w.tid)[:5]
        for r in w.subs(iB):
            assert r["status"] == "cancelled"


def test_SB19_two_term_shared_faculty_conflicts_across_departments():
    """CSE term and CSD term share one teacher (same short key). Substitution in one term must respect classes in the other."""
    from app.models import Allotment, Room, Section, Settings, Subject, Teacher
    tg = C.tag()
    S = f"SH{tg}"

    def mk(secid, teachers, allot):
        return TermData(settings=Settings(days=["Mon", "Tue", "Wed", "Thu", "Fri"], department=("CSE" if secid == "Z1" else "CSD")),
                        rooms=[Room(id="H1", name="H1", capacity=70), Room(id="H2", name="H2", capacity=70)],
                        teachers=teachers, sections=[Section(id=secid, name=secid, semester="3", strength=60)],
                        subjects=[Subject(id="S0", code="S0", short="S0", L=5)], allotments=allot)
    A = Teacher(id="A", name="Alpha", short=f"AL{tg}", department="CSE", designation="Asst")
    Sx1 = Teacher(id="S", name="Shared", short=S, department="CSE", designation="Asst")
    Sx2 = Teacher(id="S", name="Shared", short=S, department="CSD", designation="Asst")
    # CSE: A teaches Z1 every day P1 (period index 0); S has no class in CSE. CSD: S teaches Z2 every day P1.
    d1 = mk("Z1", [A, Sx1], [Allotment(id="a1", section="Z1", subject="S0", teachers=["A"], sessions=5, max_per_day=1)])
    d2 = mk("Z2", [Sx2], [Allotment(id="a2", section="Z2", subject="S0", teachers=["S"], sessions=5, max_per_day=1)])
    w1 = World(d1, generate=False)
    ents1 = [{"key": "al:a1", "day": i, "period": 0, "rooms": ["H1"], "locked": False} for i in range(5)]
    w1.ttid = store.create_timetable(w1.tid, "hand", "generated", ents1, [], {})
    assert w1.set_status("final").status_code == 200
    tid2 = store.create_term("CSD term", d2.model_dump())
    ents2 = [{"key": "al:a2", "day": i, "period": 0, "rooms": ["H1"], "locked": False} for i in range(5)]
    tt2 = store.create_timetable(tid2, "hand2", "generated", ents2, [], {})
    store.update_timetable(tt2, 1, status="final")
    date = next_date()
    # A (CSE) takes leave Monday-like date; the only free CSE colleague is S, who teaches in the CSD term at the same hour
    c = mk_user(f"fa_{tg}", "faculty", teacher=A.short)
    body = {"type_code": "CL", "start": date.isoformat(), "end": date.isoformat(), "half": "", "reason": "audit shared", "contact": "", "substitutes": {}}
    r = c.post("/api/leave/me/apply", data={"data": json.dumps(body)}, files=[], headers=H)
    assert r.status_code == 200, r.text
    i = r.json()["id"]
    w1.decide(i, "approve")
    rows = [x for x in w1.subs(i) if x["substitute_key"]]
    assert not rows, f"Shared teacher {S} was made substitute for CSE class while teaching a CSD class at the same hour: {[(x['date'], x['period'], x['substitute_key']) for x in rows]}"


def test_SB20_shared_teacher_own_leave_covers_classes_of_both_terms():
    from app.models import Allotment, Room, Section, Settings, Subject, Teacher
    tg = C.tag()
    S = f"SH{tg}"

    def mk(secid, dept):
        return TermData(settings=Settings(days=["Mon", "Tue", "Wed", "Thu", "Fri"], department=dept), rooms=[Room(id="H1", name="H1", capacity=70)],
                        teachers=[Teacher(id="S", name="Shared", short=S, department=dept, designation="Asst"), Teacher(id="Q", name="Other", short=f"Q{secid}{tg}", department=dept, designation="Asst")],
                        sections=[Section(id=secid, name=secid, semester="3", strength=60)], subjects=[Subject(id="S0", code="S0", short="S0", L=5)],
                        allotments=[Allotment(id=f"a{secid}", section=secid, subject="S0", teachers=["S"], sessions=5, max_per_day=1)])
    w = World(mk("Y1", "CSE"), generate=False)
    w.ttid = store.create_timetable(w.tid, "hand", "generated", [{"key": "al:aY1", "day": i, "period": 0, "rooms": ["H1"], "locked": False} for i in range(5)], [], {})
    w.set_status("final")
    tid2 = store.create_term("CSD term", mk("Y2", "CSD").model_dump())
    tt2 = store.create_timetable(tid2, "hand2", "generated", [{"key": "al:aY2", "day": i, "period": 1, "rooms": ["H1"], "locked": False} for i in range(5)], [], {})
    store.update_timetable(tt2, 1, status="final")
    date = next_date()
    c = mk_user(f"fs_{tg}", "faculty", teacher=S)
    body = {"type_code": "CL", "start": date.isoformat(), "end": date.isoformat(), "half": "", "reason": "audit shared leave", "contact": "", "substitutes": {}}
    i = c.post("/api/leave/me/apply", data={"data": json.dumps(body)}, files=[], headers=H).json()["id"]
    w.decide(i, "approve")
    n = len(w.subs(i))
    assert n == 2, f"shared teacher teaches in two departments that day (2 classes) but only {n} affected class(es) were accounted for"


# ---------------------------------------------------------------- SB21 every class of an absence gets its arrangement, no more and no less
def test_SB21_every_teacher_every_weekday_has_exactly_its_classes_arranged():
    w = sw()
    data, tt = w.term_data(), final_tt(w.tid)
    keys = {w.key(f"T{n}"): f"T{n}" for n in range(1, len(data.teachers) + 1)}
    checked = 0
    for t in data.teachers:
        for d in (next_date() for _ in range(5)):
            want = sorted((iso, p) for iso, p in expected_class_slots(data, tt["entries"], t.id, d, ""))
            app = absent(w, [keys[t.short]], d)[keys[t.short]]
            assert sorted((r["date"], r["period"]) for r in w.subs(app)) == want, (t.short, d)
            checked += len(want)
    assert checked > 20
