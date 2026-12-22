"""Whole-world invariant auditor: re-derives, from the database and the independent verifier, whether every approved
leave arrangement, ledger row and timetable is still valid RIGHT NOW. Used after every significant step of the
disaster simulations and the cross-module tests."""
from __future__ import annotations

import datetime as dt
import json
from collections import defaultdict

import common as C
from common import L, sql, store
from app import cie
from app.models import TermData
from verify import expand, hm, oracle_eligible, overlap, period_spans, verify_timetable, verify_exams, V


def final_tt(term_id):
    """Same rule as the application: first 'final' timetable (newest first), else first published."""
    tts = store.list_timetables(term_id)
    ids = {t["id"] for t in tts}
    pick = next((t for t in tts if t["status"] == "final"), None) or next((t for t in tts if t["published"] and t["meta"].get("superseded_by") not in ids), None)
    return store.get_timetable(pick["id"]) if pick else None


def exam_rows(term_id, data):
    rows, excl = [], set()
    for t in store.list_tests(term_id):
        try:
            plan = cie.TestPlan.model_validate(t["plan"])
            view = cie.build(data, plan)
        except Exception:
            continue
        rows += [{**r, "_test": t["name"], "_sems": frozenset(str(x) for x in plan.semesters)} for r in view["rows"]]
        excl |= set(plan.exclude)
    return rows, excl


def suspensions(rows):
    out = defaultdict(list)
    for r in rows:
        if r.get("date") and r.get("start"):
            out[r["date"]].append((hm(r["start"]), hm(r["end"]), r["_sems"]))
    return out


def leave_map(include_pending=False):
    """{(teacher key lower, iso date): [half,...]} for approved leave."""
    m = defaultdict(list)
    st = ("approved",) if not include_pending else ("approved", "pending", "clarification")
    for a in sql("SELECT teacher_key, start, end, half FROM leave_apps WHERE status IN (%s)" % ",".join("?" * len(st)), *st):
        x = dt.date.fromisoformat(a["start"])
        e = dt.date.fromisoformat(a["end"])
        while x <= e:
            m[(a["teacher_key"].lower(), x.isoformat())].append(a["half"] or "")
            x += dt.timedelta(days=1)
    return m


def work_day(date: dt.date) -> bool:
    st = L.get_settings()
    hol = L.holidays_between(date, date)
    return not L.is_off_day(date, st, hol)


def expected_class_slots(data, entries, teacher_id, date, half, susp=None):
    """(date, start period) of every activity of this teacher on that date, derived independently."""
    st = data.settings
    di = None
    for i, nme in enumerate(st.days):
        if nme.strip().lower()[:3] == date.strftime("%a").lower():
            di = i
    if di is None:
        return set()
    acts, _ = expand(data, entries)
    long_idx = next((i for i, p in enumerate(st.periods) if p.break_after == "long"), len(st.periods) // 2 - 1)
    out = set()
    for a in acts:
        if a["day"] != di:
            continue
        if not any(teacher_id in pt["teachers"] for pt in a["parts"]):
            continue
        if half == "FN" and a["p0"] > long_idx or half == "AN" and a["p0"] <= long_idx:
            continue
        if susp:
            from verify import is_suspended
            spans = period_spans(data.settings)
            secsem = {s.id: str(s.semester) for s in data.sections}
            sems = frozenset(secsem.get(pt["sec"], "") for pt in a["parts"])
            if is_suspended(susp, date.isoformat(), spans[a["p0"]][0], spans[min(len(spans) - 1, a["p0"] + a["dur"] - 1)][1], sems):
                continue
        out.add((date.isoformat(), a["p0"]))
    return out


def audit_subs(term_id, only_apps=None) -> list[str]:
    """Problems with the arrangements of every approved leave, against the CURRENT timetable / exams / leaves."""
    bad: list[str] = []
    tm = store.get_term(term_id)
    data = TermData.model_validate(tm["data"])
    tt = final_tt(term_id)
    if tt is None or tt["kind"] != "generated":
        return ["no generated final/published timetable to audit against"]
    entries = tt["entries"]
    rows_ex, excl = exam_rows(term_id, data)
    susp = suspensions(rows_ex)
    leaves = leave_map()
    by_key = {(t.short or t.name).strip().lower(): t for t in data.teachers}
    spans = period_spans(data.settings)
    apps = sql("SELECT * FROM leave_apps WHERE status='approved'")
    if only_apps is not None:
        apps = [a for a in apps if a["id"] in only_apps]
    all_rows = sql("SELECT s.*, a.teacher_key AS absent_key FROM leave_subs s JOIN leave_apps a ON a.id=s.app_id WHERE a.status='approved' AND s.status!='cancelled'")
    for a in apps:
        t = by_key.get(a["teacher_key"].lower())
        if not t:
            continue  # teacher not in this term
        rows = [r for r in all_rows if r["app_id"] == a["id"]]
        rowkeys = {(r["date"], r["period"]) for r in rows}
        # (1) every affected class / exam duty accounted for
        x, e = dt.date.fromisoformat(a["start"]), dt.date.fromisoformat(a["end"])
        exp = set()
        while x <= e:
            if work_day(x):
                exp |= expected_class_slots(data, entries, t.id, x, a["half"], susp)
            x += dt.timedelta(days=1)
        have_cls = {(r["date"], r["period"]) for r in rows if r["period"] < 100}
        for k in sorted(exp - have_cls):
            bad.append(f"app {a['id']} ({a['teacher_key']}): class {k} has NO arrangement row (silently disappeared)")
        for k in sorted(have_cls - exp):
            bad.append(f"app {a['id']}: arrangement row {k} for a class that no longer exists in the current timetable")
        # (2) every row: eligibility of the chosen substitute, independently
        for r in rows:
            if not r["substitute_key"]:
                if r["status"] != "unfilled":
                    bad.append(f"app {a['id']} {r['date']} P{r['period']}: uncovered but not explicitly marked unfilled (status={r['status']})")
                continue
            if r["status"] != "confirmed":
                bad.append(f"app {a['id']} {r['date']} P{r['period']}: approved leave but arrangement status is {r['status']}")
            date = dt.date.fromisoformat(r["date"])
            if r["period"] < 100:
                sp = spans[min(r["period"], len(spans) - 1)]
                last = min(len(spans) - 1, r["period"] + max(1, r["duration"]) - 1)
                start, end = spans[r["period"]][0], spans[last][1]
                info = json.loads(r.get("info") or "{}")
                kind = "class"
                lab_slot = bool(info.get("lab"))
            else:
                start, end = r["start_min"], r["end_min"]
                kind = "exam"
                lab_slot = False
            others = [(rr["substitute_key"].lower(), rr["date"], *( (spans[min(rr["period"], len(spans) - 1)][0], spans[min(len(spans) - 1, rr["period"] + max(1, rr["duration"]) - 1)][1]) if rr["period"] < 100 else (rr["start_min"], rr["end_min"]))) for rr in all_rows
                      if rr["substitute_key"] and rr["id"] != r["id"]]
            ok = oracle_eligible(data, entries, rows_ex, leaves, others, t.id, r["date"], start, end, kind, lab_slot, excl, susp)
            sub = by_key.get(r["substitute_key"].lower())
            if sub is None:
                bad.append(f"app {a['id']} {r['date']} P{r['period']}: substitute {r['substitute_key']} is not in the term")
                continue
            why = ok.get(sub.id)
            if why:
                bad.append(f"app {a['id']} {r['date']} P{r['period']}: substitute {sub.name} is NOT eligible: {why}")
    # (3) cancelled leave must keep no active arrangement
    for r in sql("SELECT s.*, a.status AS astatus FROM leave_subs s JOIN leave_apps a ON a.id=s.app_id WHERE a.status IN ('cancelled','rejected','withdrawn') AND s.status IN ('confirmed')"):
        bad.append(f"leave {r['app_id']} is closed but arrangement {r['date']} P{r['period']} is still confirmed")
    return bad


def audit_exams(term_id) -> list[str]:
    tm = store.get_term(term_id)
    data = TermData.model_validate(tm["data"])
    bad = []
    lv = [(k, d, h[0] if h else "") for (k, d), h in leave_map().items()]
    for t in store.list_tests(term_id):
        plan = cie.TestPlan.model_validate(t["plan"])
        view = cie.build(data, plan)
        cov = {(r["teacher_key"].lower(), r["date"]) for r in sql("SELECT a.teacher_key, s.date FROM leave_subs s JOIN leave_apps a ON a.id=s.app_id WHERE a.status='approved' AND s.period>=100 AND s.status!='cancelled'")}
        for v in verify_exams(data, view, set(plan.exclude), lv, cov):
            bad.append(f"test '{t['name']}': {v}")
    return bad


def audit_timetable(term_id) -> list[str]:
    tm = store.get_term(term_id)
    data = TermData.model_validate(tm["data"])
    tt = final_tt(term_id)
    if not tt or tt["kind"] != "generated":
        return []
    return [str(v) for v in verify_timetable(data, tt["entries"]) if v.sev == "hard"]


def audit_ledger(keys=None) -> list[str]:
    """Every application's ledger rows must add up: charged rows (debit, recount, revise) equal the days of an approved leave;
    a cancelled leave is charged and refunded to exactly zero; nothing else is ever charged."""
    bad = []
    types = {t["code"]: t for t in L.list_types()}
    q = "SELECT * FROM leave_apps" + (" WHERE lower(teacher_key) IN (%s)" % ",".join("?" * len(keys)) if keys else "")
    for a in sql(q, *([k.lower() for k in keys] if keys else [])):
        if not types[a["type_code"]]["config"]["uses_balance"]:
            continue
        rows = sql("SELECT kind, days, ref FROM leave_ledger WHERE app_id=?", a["id"])
        charged = round(sum(r["days"] for r in rows if r["kind"] in ("debit", "recount", "revise")), 2)
        refunds = [r for r in rows if r["kind"] == "reversal"]
        debits = [r for r in rows if r["kind"] == "debit"]
        if a["status"] == "approved":
            if len(debits) != 1 or refunds or abs(charged + a["days"]) > 1e-9:
                bad.append(f"app {a['id']} approved for {a['days']} day(s): ledger charges {charged}, debits {len(debits)}, refunds {len(refunds)}")
        elif a["status"] == "cancelled":
            if len(debits) != 1 or len(refunds) != 1 or abs(charged + refunds[0]["days"]) > 1e-9:
                bad.append(f"app {a['id']} cancelled: charged {charged}, refunds {[r['days'] for r in refunds]}")
        elif rows:
            bad.append(f"app {a['id']} is {a['status']} but has ledger rows {rows}")
    return bad


def audit_all(term_id, keys=None, label="") -> list[str]:
    return [f"{label} | {m}" for m in audit_timetable(term_id) + audit_subs(term_id) + audit_exams(term_id) + audit_ledger(keys)]
