"""SIM1-SIM8: the eight academic disaster simulations. After EVERY step the world is re-audited by the independent
verifiers (state.audit_all). A simulation passes only if every step executes and the FINAL state has no violation;
transitional violations are recorded and reported separately."""
import datetime as dt
import json
import re
import threading

import common as C
from common import H, World, mk_user, retag, sql, store, L
from datasets import sub_data
from state import audit_all, audit_timetable
from verify import expand, verify_timetable, RefLedger
from t_substitute import next_date, sw
from t_exam import mkexam, weekdays
from t_account import FakeToday
from app.models import TermData

SIM_LOG = {}


def sig(p: str) -> str:
    p = p.split("|", 1)[-1]
    p = re.sub(r"\(.*?\)", "", p)
    p = re.sub(r"app \d+", "app N", p)
    p = re.sub(r"\d{4}-\d\d-\d\d", "DATE", p)
    p = re.sub(r"P\d+", "P", p)
    p = re.sub(r"T\d+[0-9a-f]{5}", "TEACHER", p)
    p = re.sub(r"[0-9]+", "N", p)
    return p.strip()[:110]


class Sim:
    def __init__(self, name, w, keys=None, auditor=None):
        self.name, self.w, self.keys, self.auditor = name, w, keys, auditor
        self.steps, self.blocked = [], []

    def step(self, label, fn=None):
        try:
            out = fn() if fn else None
        except AssertionError as e:
            self.blocked.append(f"{label}: assertion {str(e)[:200]}")
            out = None
        except Exception as e:  # noqa
            self.blocked.append(f"{label}: {type(e).__name__} {str(e)[:200]}")
            out = None
        self.steps.append((label, self.auditor(label) if self.auditor else audit_all(self.w.tid, self.keys, label)))
        return out

    @property
    def final(self):
        return self.steps[-1][1] if self.steps else []

    def summary(self):
        trans = sum(len(p) for _, p in self.steps[:-1])
        cats = {}
        for _, p in self.steps:
            for x in p:
                cats.setdefault(sig(x), []).append(x)
        fcats = {}
        for x in self.final:
            fcats.setdefault(sig(x), []).append(x)
        SIM_LOG[self.name] = {"steps": len(self.steps), "blocked": self.blocked, "final": len(self.final), "transitional": trans,
                              "categories": {k: len(v) for k, v in cats.items()}, "final_categories": {k: len(v) for k, v in fcats.items()}}
        return (f"{self.name}: {len(self.steps)} steps, blocked {len(self.blocked)}, transitional violations {trans}, FINAL violations {len(self.final)}; "
                f"FINAL categories {list(fcats)[:8]}; blocked {self.blocked[:3]}")

    def assert_ok(self):
        msg = self.summary()
        print(msg)
        with open(C.ROOT / "audit" / "sim_log.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps({"sim": self.name, **SIM_LOG[self.name], "step_detail": [(l, len(p)) for l, p in self.steps]}) + "\n")
        assert not self.blocked and not self.final, msg


def keys_of(w):
    return [w.key(t.id) for t in w.term_data().teachers]


def monday():
    d = next_date()
    while d.weekday() != 0:
        d = next_date()
    return d


def test_SIM1_monday_morning_departmental_crisis():
    w = sw()
    s = Sim("SIM1", w, keys_of(w))
    date = monday()
    tids = [t.id for t in w.term_data().teachers]
    s.step("publish valid timetable", lambda: w.su.post(f"/api/timetables/{w.ttid}/publish", json={"revision": w.tt()["timetable"]["revision"], "published": True}, headers=H))
    view = s.step("schedule examinations", lambda: mkexam(w, weekdays(date, 6), name="IA-SIM1"))
    ids = {}

    def leaves():
        for t in tids[:8]:
            ids[t] = w.apply(t, date, reason="emergency family matter")
        for t in tids[:8]:
            w.decide(ids[t], "approve")
    s.step("approve emergency leave for 8 faculty", leaves)

    def labs_down():
        d = w.term_data()
        from app.models import Room
        d.rooms = [r for r in d.rooms if r.id not in ("L1", "L2")] + [Room(id="L5", name="Lab5", type="lab", capacity=35), Room(id="L6", name="Lab6", type="lab", capacity=35)]
        for lb in d.labs:
            lb.rooms = [("L5" if r == "L1" else "L6" if r == "L2" else r) for r in lb.rooms]
        assert w.save_data(d).status_code == 200
    s.step("two laboratories unavailable (data updated)", labs_down)

    def repair():
        w.set_status("tentative")
        rr = w.su.post(f"/api/timetables/{w.ttid}/repair", json={"time_limit": 40}, headers=H)
        res = C.wait_job(w.su, rr.json()["job"])["result"]
        assert res and res.get("timetable_id") and res["status"] in ("optimal", "feasible"), f"repair result {res}"
        old = w.ttid
        w.ttid = res["timetable_id"]
        assert w.set_status("final").status_code == 200
        w.set_status("tentative", ttid=old)
    s.step("repair timetable after lab closure and approve", repair)

    def allot_all():
        for i in ids.values():
            w.su.post(f"/api/leave/apps/{i}/allot", headers=H)
    s.step("allocate substitutes (automatic re-allotment)", allot_all)

    def three_unavailable():
        d = w.term_data()
        di = next(k for k, n in enumerate(d.settings.days) if n[:3].lower() == date.strftime("%a").lower())
        teaching = {(w.key(t), q) for x in expand(d, w.entries())[0] if x["day"] == di for part in x["parts"] for t in part["teachers"] for q in range(x["p0"], x["p0"] + x["dur"])}
        chosen = {}
        for i in ids.values():
            for r in w.subs(i):
                # a substitute can be free only because the examination suspended the own class; making that period unavailable
                # would break the approved timetable itself (the system then rightly refuses to make it final again)
                if r["substitute_key"] and r["substitute_key"] not in chosen and r["period"] < 100 and (r["substitute_key"], r["period"]) not in teaching:
                    chosen[r["substitute_key"]] = r["period"]
        for t in d.teachers:
            k = (t.short or t.name)
            if k in list(chosen)[:3]:
                t.unavailable = [[di, chosen[k]]]
        assert w.save_data(d).status_code == 200
    s.step("three substitutes become unavailable", three_unavailable)
    s.step("re-run allotment after unavailability", allot_all)

    def manual():
        # the first of the absent teachers who has a class that day (examinations suspend some classes)
        i, r0 = next((i, r) for i in ids.values() for r in w.subs(i) if r["period"] < 100)
        w.su.post(f"/api/leave/apps/{i}/substitute", json={"date": r0["date"], "period": r0["period"], "key": None}, headers=H)
    s.step("manual modification of an arrangement", manual)
    s.step("cancel one approved leave", lambda: w.decide(ids[tids[1]], "cancel", comment="leave cancelled by the HOD"))

    def resched():
        tv = w.su.get(f"/api/tests/{view['test']['id']}").json()
        p = [x for x in tv["papers"] if x["slot"]][0]
        used = {tuple(x["slot"]) for x in tv["papers"] if x["slot"]}
        free = next((dd, ss) for dd in range(len(tv["dates"])) for ss in range(2) if (dd, ss) not in used)
        r = w.su.post(f"/api/tests/{view['test']['id']}/move", json={"revision": tv["test"]["revision"], "paper": p["key"], "slot": list(free)}, headers=H)
        assert r.status_code == 200
    s.step("reschedule an examination", resched)

    def modify_tt():
        w.set_status("tentative")
        tt = w.tt()
        opt = next(o for o in w.su.get(f"/api/timetables/{w.ttid}/entries/0/options").json()["options"] if o["new_errors"] == 0)
        r = w.ed.patch(f"/api/timetables/{w.ttid}/entries/0", json={"revision": tt["timetable"]["revision"], "day": opt["day"], "period": opt["period"]}, headers=H)
        assert r.status_code == 200
        r = w.set_status("final")
        assert r.status_code == 200, r.text
    s.step("modify the timetable", modify_tt)
    s.assert_ok()


def test_SIM2_cascading_faculty_absence():
    w = sw()
    s = Sim("SIM2", w, keys_of(w))
    date = next_date()
    view = mkexam(w, weekdays(date, 6), name="IA-SIM2")
    box = {}

    def a_leave():
        box["A"] = w.apply("T1", date)
        w.decide(box["A"], "approve")
    s.step("A leave approved, B assigned", a_leave)
    rows = [r for r in w.subs(box["A"]) if r["substitute_key"]]
    Bid = next((t.id for t in w.term_data().teachers if rows and (t.short or t.name) == rows[0]["substitute_key"]), None)

    def b_leave():
        box["B"] = w.apply(Bid, date)
        w.decide(box["B"], "approve")
    s.step("B leave approved, C assigned", b_leave)
    rowsA = [r for r in w.subs(box["A"]) if r["substitute_key"]]
    Cid = next((t.id for t in w.term_data().teachers if rowsA and (t.short or t.name) == rowsA[0]["substitute_key"]), None)

    def c_exam():
        tv = w.su.get(f"/api/tests/{view['test']['id']}").json()
        busy = {(x["date"], x["time_text"]) for d_ in tv["duties"] if d_["teacher"] == Cid for x in d_["items"]}
        row = next(r for r in tv["rows"] if r.get("date") == date.isoformat() and (r["date"], r["time_text"]) not in busy and Cid not in r["invig"])
        r = w.su.post(f"/api/tests/{view['test']['id']}/people", json={"revision": tv["test"]["revision"], "row": row["key"], "staff": None, "invig": list(dict.fromkeys(row["invig"] + [Cid]))}, headers=H)
        assert r.status_code == 200
    s.step("C receives an examination duty", c_exam)
    s.step("find another arrangement (re-allot A and B)", lambda: [w.su.post(f"/api/leave/apps/{box[k]}/allot", headers=H) for k in ("A", "B")])

    def modify_A():
        w.decide(box["A"], "cancel", comment="dates changed, cancel and re-apply")
        d2 = date + dt.timedelta(days=1)
        while d2.weekday() > 4:
            d2 += dt.timedelta(days=1)
        box["A2"] = w.apply("T1", d2)
        w.decide(box["A2"], "approve")
    s.step("modify A's leave (cancel + re-apply on a new date)", modify_A)
    s.step("cancel B's leave", lambda: w.decide(box["B"], "cancel", comment="B's leave cancelled"))

    def revise_tt():
        w.set_status("tentative")
        w.generate(time_limit=30, approve=True, name="Revised", seed=9)
    s.step("revise the timetable", revise_tt)
    s.assert_ok()


def test_SIM3_semester_transition_history_preserved():
    w = sw()
    box = {}
    old_ids = {}
    from state import audit_subs as _as, audit_ledger as _al, audit_exams as _ae

    def auditor(label):
        out = [f"{label} | {m}" for m in _as(w.tid, set(old_ids.values())) + _al(None) + audit_timetable(w.tid)]
        if box.get("tid") and box.get("span"):
            out += [f"{label} | {m}" for m in _as(box["tid"], {box["span"]}) + audit_timetable(box["tid"])]
        return out
    s = Sim("SIM3", w, keys_of(w), auditor)
    date = next_date()

    def sem1_leave():
        for t in ("T1", "T2"):
            old_ids[t] = w.apply(t, date)
            w.decide(old_ids[t], "approve")
    s.step("semester 1: approved leaves with arrangements", sem1_leave)
    snap = {i: (L.get_app(i)["department"], L.get_app(i)["days"], L.get_app(i)["status"]) for i in old_ids.values()}
    old_entries = store.get_timetable(w.ttid)["entries"]
    old_term, old_tt = w.tid, w.ttid

    def new_term():
        from app.models import Allotment, Section, Subject, Teacher
        box["tid"] = w.su.post("/api/terms", json={"name": "Next semester", "copy_from": w.tid}, headers=H).json()["id"]
        w.su.put(f"/api/terms/{w.tid}/effective", json={"start": None, "end": (date + dt.timedelta(days=9)).isoformat()}, headers=H)
        w.su.put(f"/api/terms/{box['tid']}/effective", json={"start": (date + dt.timedelta(days=10)).isoformat(), "end": None}, headers=H)
        d = TermData.model_validate(store.get_term(box["tid"])["data"])
        d.allotments = [a for a in d.allotments if a.subject != "S4"]
        d.subjects.append(Subject(id="S9", code="CS909", short="S9", L=3))
        d.teachers.append(Teacher(id="N1", name="New Faculty", short=f"N1{w.tag}", department="CSD", designation="Asst"))
        d.teachers = [t for t in d.teachers if t.id != "T4"]
        for a in d.allotments:
            a.teachers = [x for x in a.teachers if x != "T4"] or ["N1"]
        for t in d.teachers:
            if t.id == "T3":
                t.department = "CSD"
        d.sections.append(Section(id="D", name="3D", semester="3", strength=60, batches=2, test_rooms=["H1", "H2"]))
        d.allotments.append(Allotment(id="aD9", section="D", subject="S9", teachers=["N1"], sessions=3))
        t = store.get_term(box["tid"])
        r = w.su.put(f"/api/terms/{box['tid']}/data", json={"revision": t["revision"], "data": d.model_dump()}, headers=H)
        assert r.status_code == 200, r.text
    s.step("new semester term: new/removed subjects, faculty transfer/resignation, new section", new_term)

    def gen_new():
        j = w.su.post(f"/api/terms/{box['tid']}/generate", json={"name": "Sem2", "time_limit": 30}, headers=H)
        assert j.status_code == 200, j.text
        res = C.wait_job(w.su, j.json()["job"])["result"]
        assert res["timetable_id"], res
        box["tt"] = res["timetable_id"]
        tt = w.su.get(f"/api/timetables/{box['tt']}").json()
        assert w.su.patch(f"/api/timetables/{box['tt']}", json={"status": "final", "revision": tt["timetable"]["revision"]}, headers=H).status_code == 200
    s.step("generate and approve the new semester timetable", gen_new)

    def spanning():
        d2 = date + dt.timedelta(days=14)
        while d2.weekday() != 0:
            d2 += dt.timedelta(days=1)
        i = w.apply("T2", d2, d2 + dt.timedelta(days=2), reason="leave across the semester change")
        w.decide(i, "approve")
        box["span"] = i
    s.step("leave spanning both semesters", spanning)

    def resign_user():
        u = store.get_user(f"f_{w.key('T4')}")
        if u:
            w.su.delete(f"/api/users/{u['id']}", headers=H)
    s.step("deactivate resigned faculty account", resign_user)
    hist = {i: (L.get_app(i)["department"], L.get_app(i)["days"], L.get_app(i)["status"]) for i in old_ids.values()}
    problems = []
    if hist != snap:
        problems.append(f"historical leave records changed: {snap} -> {hist}")
    if store.get_timetable(old_tt)["entries"] != old_entries:
        problems.append("old semester timetable changed")
    if audit_timetable(old_term):
        problems.append(f"old term timetable no longer valid: {audit_timetable(old_term)[:2]}")
    rows = w.subs(old_ids["T1"])
    live = w.su.get(f"/api/leave/apps/{old_ids['T1']}").json().get("impact_live") or []
    stored = {(r["date"], r["period"]) for r in rows}
    shown = {(x["date"], x["period"]) for x in live}
    if stored != shown:
        problems.append(f"approved semester-1 leave now displays the NEW semester's classes ({len(shown ^ stored)} differ): history shown against the wrong timetable")
    s.blocked += problems
    s.assert_ok()


def test_SIM4_administrative_authority_crisis():
    w = sw()
    s = Sim("SIM4", w, keys_of(w))
    hodA = mk_user(f"hodA_{w.tag}", "admin")
    hodB = mk_user(f"hodB_{w.tag}", "admin")
    ids = {}
    d0 = next_date()

    def pend():
        for n, t in enumerate(["T1", "T2", "T3", "T4", "T5"]):
            dd = d0 + dt.timedelta(days=7 * n)
            while dd.weekday() > 4:
                dd += dt.timedelta(days=1)
            ids[t] = w.apply(t, dd, type_code="EL" if n % 2 == 0 else "CL")
        w.generate(time_limit=30, approve=False, name="awaiting", seed=4)
        w.set_status("tentative")
    s.step("pending leave (CL/EL) and a timetable awaiting approval", pend)
    aid = store.get_user(f"hodA_{w.tag}")["id"]
    s.step("replace the HOD (A demoted)", lambda: w.su.patch(f"/api/users/{aid}", json={"role": "editor"}, headers=H))
    old_try = []

    def attempts():
        for t, i in ids.items():
            rv = w.app(i)["revision"]
            old_try.append(hodA.post(f"/api/leave/apps/{i}/approve", json={"revision": rv, "comment": "old authority"}, headers=H).status_code)
        old_try.append(w.set_status("final", client=hodA).status_code)
    s.step("approval attempts with the OLD authority", attempts)
    if not all(c == 403 for c in old_try):
        s.blocked.append(f"old authority was able to act: {old_try}")

    def new_auth():
        for t in ("T1", "T2", "T3"):
            w.decide(ids[t], "approve", hodB)
        w.set_status("final", client=hodB)
    s.step("approvals by the NEW HOD (EL goes to principal)", new_auth)

    def principal():
        w.decide(ids["T1"], "approve", w.prin)
        w.decide(ids["T3"], "reject", w.prin, comment="refused by principal")
        w.decide(ids["T4"], "reject", hodB, comment="not possible that week")
    s.step("principal decisions, selected rejections", principal)
    s.step("cancel selected approved application", lambda: w.decide(ids["T2"], "cancel", hodB, comment="cancelled after approval"))
    s.step("repeat cancel attempts", lambda: [w.su.post(f"/api/leave/apps/{ids['T2']}/cancel", json={"revision": w.app(ids['T2'])['revision'], "comment": 'repeat cancel'}, headers=H) for _ in range(2)])
    exp = {"T1": "approved", "T2": "cancelled", "T3": "rejected", "T4": "rejected", "T5": "pending"}
    got = {t: w.app(i)["status"] for t, i in ids.items()}
    if got != exp:
        s.blocked.append(f"statuses {got} != expected {exp}")
    for t, i in ids.items():
        a = L.get_app(i)
        cfg = L.get_type(a["type_code"])["config"]
        st = L.get_settings()
        bal = L.account(w.key(t), "Assistant Professor", L.get_type(a["type_code"]), a["year_key"], st, upto=L.year_bounds(a["year_key"], st)[0])["balance"]
        expected = cfg["annual"] - (a["days"] if got[t] == "approved" else 0)
        if abs(bal - expected) > 1e-6:
            s.blocked.append(f"{t} {a['type_code']} balance {bal} != expected {expected}")
    s.assert_ok()


def test_SIM5_examination_week_disruption():
    d = retag(sub_data(), C.tag())
    d.sections[2].semester = "5"
    w = World(d, time_limit=40)
    s = Sim("SIM5", w, keys_of(w))
    start = next_date()
    box = {}

    def make():
        box["view"] = mkexam(w, weekdays(start, 8), name="IA-wk", sems=("3", "5"))
        assert box["view"]["counts"]["error"] == 0
    s.step("generate examinations for two semesters with halls and invigilators", make)
    view = box["view"]
    day = view["rows"][0]["date"]
    inv_ids = list(dict.fromkeys(d_["teacher"] for d_ in view["duties"] if any(x["date"] == day and x["role"] == "Invigilator" for x in d_["items"])))[:3]
    ids = {}

    def leaves():
        for t in inv_ids:
            ids[t] = w.apply(t, dt.date.fromisoformat(day))
            w.decide(ids[t], "approve")
    s.step("leave approved for several invigilators; replacements allotted", leaves)

    def postpone():
        tv = w.su.get(f"/api/tests/{view['test']['id']}").json()
        p = next(x for x in tv["papers"] if x["slot"] and tv["dates"][x["slot"][0]]["iso"] == day)
        r = w.su.post(f"/api/tests/{view['test']['id']}/move", json={"revision": tv["test"]["revision"], "paper": p["key"], "slot": [len(tv["dates"]) - 1, 0]}, headers=H)
        assert r.status_code == 200, r.text
    s.step("postpone an examination", postpone)

    def cancel_one():
        r = w.su.post(f"/api/terms/{w.tid}/tests", json={"name": "IA-second", "dates": weekdays(start, 8), "semesters": ["3"], "exclude": [], "max_per_day": 3}, headers=H)
        w.su.delete(f"/api/tests/{r.json()['test']['id']}", headers=H)
    s.step("create then cancel a second examination", cancel_one)
    hol = weekdays(start, 4)[2]
    s.step("declare an unexpected holiday inside the exam week", lambda: w.su.post("/api/leave/holidays", json={"date": hol, "name": "Unexpected holiday"}, headers=H))

    def class_arr():
        for i in ids.values():
            rows = [r for r in w.subs(i) if r["substitute_key"]]
            if rows:
                w.su.post(f"/api/leave/apps/{i}/substitute", json={"date": rows[0]["date"], "period": rows[0]["period"], "key": None}, headers=H)
                break
    s.step("modify class arrangements by hand", class_arr)

    def change_halls():
        dd = w.term_data()
        dd.sections[0].test_rooms = ["H5", "H6"]
        assert w.save_data(dd).status_code == 200
    s.step("change examination halls", change_halls)
    try:
        s.assert_ok()
    finally:
        for h in sql("SELECT id FROM holidays"):
            w.su.delete(f"/api/leave/holidays/{h['id']}", headers=H)


def _par_approve(w, app_id, ref, acct):
    rev = w.app(app_id)["revision"]
    out = []
    th = [threading.Thread(target=lambda c=C.login(f"su_{w.tag}"): out.append(c.post(f"/api/leave/apps/{app_id}/approve", json={"revision": rev, "comment": "parallel"}, headers=H).status_code)) for _ in range(4)]
    [t.start() for t in th]
    [t.join() for t in th]
    assert out.count(200) == 1, out
    ref.approve(app_id, acct, L.get_app(app_id)["days"])


def test_SIM6_leave_accounting_crisis_reconciled_mathematically():
    w = sw()
    s = Sim("SIM6", w, [w.key(t) for t in ("T1", "T2")])
    ref = RefLedger()
    acct = lambda t: (t, "CL", "CY2027")
    for t in ("T1", "T2"):
        ref.add_credit(acct(t), 15)
    base = dt.date(2027, 2, 1)
    A = {}

    def mk(label, t, off, n=0, half=""):
        a = base + dt.timedelta(days=off)
        while a.weekday() > 4:
            a += dt.timedelta(days=1)
        A[label] = (t, w.apply(t, a, a + dt.timedelta(days=n), half=half))

    def check_balances(label):
        for t in ("T1", "T2"):
            got, exp = w.balance(t)["balance"], ref.balance(acct(t))
            if abs(got - exp) > 1e-6:
                s.blocked.append(f"{label}: {t} balance {got} != reference {exp}")

    def appr(l):
        t, i = A[l]
        w.decide(i, "approve")
        ref.approve(i, acct(t), L.get_app(i)["days"])
    s.step("competing applications (7+6 days vs 15)", lambda: [mk("a1", "T1", 0, 6), mk("a2", "T1", 14, 5), mk("a3", "T2", 0, 6)])
    s.step("approve in a different order (a2 then a1)", lambda: (appr("a2"), appr("a1")))
    check_balances("after approvals")
    s.step("simultaneous approval of the same application", lambda: _par_approve(w, A["a3"][1], ref, acct("T2")))
    check_balances("after simultaneous approval")

    def reject_cancel():
        mk("a4", "T1", 40, 2)
        w.decide(A["a4"][1], "reject", comment="rejecting application a4")
        w.decide(A["a1"][1], "cancel", comment="cancel a1 approved")
        ref.cancel(A["a1"][1])
    s.step("reject one, cancel one approved", reject_cancel)
    check_balances("after reject + cancel")

    def repeats():
        i = A["a1"][1]
        for _ in range(3):
            w.su.post(f"/api/leave/apps/{i}/cancel", json={"revision": w.app(i)["revision"], "comment": "repeat cancel"}, headers=H)
            w.su.post(f"/api/leave/apps/{i}/approve", json={"revision": w.app(i)["revision"], "comment": "repeat approve"}, headers=H)
    s.step("repeat approval/cancellation attempts", repeats)
    check_balances("after repeats")

    def adjust():
        w.su.post(f"/api/leave/balances/{w.key('T1')}/adjust", json={"type_code": "CL", "year": "CY2027", "days": 2.5, "reason": "authorised credit"}, headers=H)
        ref.add_adjust(acct("T1"), 2.5)
        w.su.post(f"/api/leave/balances/{w.key('T2')}/adjust", json={"type_code": "CL", "year": "CY2027", "days": -1, "reason": "authorised debit"}, headers=H)
        ref.add_adjust(acct("T2"), -1)
    s.step("authorised adjustments", adjust)
    check_balances("after adjustments")

    def duration_change():
        w.decide(A["a3"][1], "cancel", comment="duration change: cancel")
        ref.cancel(A["a3"][1])
        mk("a5", "T2", 0, 2)
        appr("a5")
    s.step("modify duration (cancel + re-apply shorter)", duration_change)
    check_balances("after duration change")
    s.step("calendar exception inside an approved leave", lambda: w.su.post("/api/leave/holidays", json={"date": (dt.date.fromisoformat(L.get_app(A['a5'][1])['start']) + dt.timedelta(days=1)).isoformat(), "name": "calendar exception"}, headers=H))
    try:
        a = L.get_app(A["a5"][1])
        st = dt.date.fromisoformat(a["start"])
        hol = {h["date"] for h in L.list_holidays()}
        recount = sum(1 for k in range((dt.date.fromisoformat(a["end"]) - st).days + 1)
                      if (st + dt.timedelta(days=k)).weekday() != 6 and (st + dt.timedelta(days=k)).isoformat() not in hol)
        if recount != a["days"]:
            s.blocked.append(f"calendar exception: sanctioned {a['days']} day(s) but only {recount} are working days now; the charge was not reconciled")
    finally:
        for h in sql("SELECT id FROM holidays"):
            w.su.delete(f"/api/leave/holidays/{h['id']}", headers=H)
    s.assert_ok()


def test_SIM7_timetable_repair_crisis():
    w = sw()
    s = Sim("SIM7", w, keys_of(w))
    base_entries = store.get_timetable(w.ttid)["entries"]
    s.step("generate, approve and publish a complex timetable", lambda: w.su.post(f"/api/timetables/{w.ttid}/publish", json={"revision": w.tt()["timetable"]["revision"], "published": True}, headers=H))
    date = next_date()

    def changes():
        d = w.term_data()
        from app.models import Room
        d.rooms = [r for r in d.rooms if r.id not in ("H1", "L2")] + [Room(id="L5", name="Lab5", type="lab", capacity=35)]
        for sct in d.sections:
            sct.test_rooms = [("H2" if r == "H1" else r) for r in sct.test_rooms]
        for lb in d.labs:
            lb.rooms = [("L5" if r == "L2" else r) for r in lb.rooms]
        for t in d.teachers:
            if t.id == "T2":
                t.unavailable = [[0, p] for p in range(7)]
        d.allotments[0].teachers = ["T7"]
        assert w.save_data(d).status_code == 200
    s.step("classroom removed, lab closed, faculty availability and allocation changed", changes)
    s.step("approve leave and schedule exams meanwhile", lambda: (w.decide(w.apply("T3", date), "approve"), mkexam(w, weekdays(date, 6), name="IA-SIM7")))
    box = {}

    def repair():
        w.set_status("tentative")
        rr = w.su.post(f"/api/timetables/{w.ttid}/repair", json={"time_limit": 40}, headers=H)
        res = C.wait_job(w.su, rr.json()["job"])["result"]
        assert res and res["status"] in ("optimal", "feasible"), res
        box["new"], box["moved"] = res["timetable_id"], res.get("moved")
        new = store.get_timetable(box["new"])["entries"]
        d = w.term_data()
        inv = verify_timetable(d, base_entries)
        box["lb"] = len({v.msg.split()[0] for v in inv if v.code in ("room_unknown", "unavailable", "orphan", "capacity")})
        box["diff"] = len({(e["key"], e["day"], e["period"]) for e in base_entries} - {(e["key"], e["day"], e["period"]) for e in new})
        hard = [str(v) for v in verify_timetable(d, new) if v.sev == "hard"]
        assert not hard, hard[:4]
        w.ttid = box["new"]
        assert w.set_status("final").status_code == 200
    s.step("repair timetable and measure disruption", repair)
    print("SIM7 disruption: moved", box.get("diff"), "of", len(base_entries), "| independent lower bound", box.get("lb"), "| solver moved", box.get("moved"))

    def failed_repair():
        d = w.term_data()
        for t in d.teachers:
            if t.id == "T1":
                t.unavailable = [[dd, p] for dd in range(5) for p in range(7)]
        assert w.save_data(d).status_code == 200
        before = store.get_timetable(w.ttid)["entries"]
        rr = w.su.post(f"/api/timetables/{w.ttid}/repair", json={"time_limit": 15}, headers=H)
        if rr.status_code == 200:
            C.wait_job(w.su, rr.json()["job"])
        assert store.get_timetable(w.ttid)["entries"] == before and store.get_timetable(w.ttid)["status"] == "final"
        for t in d.teachers:
            if t.id == "T1":
                t.unavailable = []
        assert w.save_data(d).status_code == 200
    s.step("failed repair leaves the approved timetable intact", failed_repair)
    s.assert_ok()


def test_SIM8_complete_academic_year():
    w = sw()
    s = Sim("SIM8", w, keys_of(w))
    ids = []

    def month_leaves(year, month, who, n):
        out = []
        for k in range(n):
            dd = dt.date(year, month, 3 + 2 * k)
            while dd.weekday() > 4:
                dd += dt.timedelta(days=1)
            with FakeToday(dt.date(year, month, 1)):
                try:
                    i = w.apply(who[k % len(who)], dd, type_code="CL", reason=f"month {month} absence")
                    w.decide(i, "approve")
                    out.append(i)
                except AssertionError:
                    pass
        return out
    view = {}
    s.step("Aug: timetable generated, approved, published", lambda: w.su.post(f"/api/timetables/{w.ttid}/publish", json={"revision": w.tt()["timetable"]["revision"], "published": True}, headers=H))
    s.step("Jan: first-term leaves approved with arrangements", lambda: ids.extend(month_leaves(2027, 1, ["T1", "T2", "T3", "T4"], 6)))
    s.step("Jan: leave cancellations", lambda: [w.decide(i, "cancel", comment="cancelled in January") for i in ids[:2]])
    s.step("Feb: IA1 scheduled", lambda: view.setdefault("v", mkexam(w, weekdays(dt.date(2027, 2, 15), 6), name="IA1")))
    s.step("Feb: absences during IA1", lambda: ids.extend(month_leaves(2027, 2, ["T5", "T6", "T7", "T8"], 5)))

    def disrupt():
        tv = w.su.get(f"/api/tests/{view['v']['test']['id']}").json()
        p = [x for x in tv["papers"] if x["slot"]]
        w.su.post(f"/api/tests/{view['v']['test']['id']}/move", json={"revision": tv["test"]["revision"], "paper": p[0]["key"], "slot": [len(tv["dates"]) - 1, 0]}, headers=H)
    s.step("Feb: IA1 disruption (paper postponed)", disrupt)

    def transfer():
        d = w.term_data()
        d.teachers = [t for t in d.teachers if t.id != "T8"]
        for a in d.allotments:
            a.teachers = [x for x in a.teachers if x != "T8"] or ["T1"]
        for lb in d.labs:
            lb.teachers = [x for x in lb.teachers if x != "T8"]
        assert w.save_data(d).status_code == 200
    s.step("Mar: faculty transfer (T8 leaves the department)", transfer)

    def after_transfer():
        """The colleague who got T8's classes may now be in two places. Then the app must refuse to re-approve, and the HOD repairs."""
        clash = audit_timetable(w.tid)
        w.set_status("tentative")
        r = w.set_status("final")
        assert (r.status_code == 409) == bool(clash), f"independent verifier found {len(clash)} violation(s) but approval answered {r.status_code}"
        if clash:
            rr = w.su.post(f"/api/timetables/{w.ttid}/repair", json={"time_limit": 40}, headers=H)
            assert rr.status_code == 200, rr.text
            res = C.wait_job(w.su, rr.json()["job"])["result"]
            assert res["status"] in ("optimal", "feasible"), res
            w.ttid = res["timetable_id"]
            assert w.set_status("final").status_code == 200
    s.step("Mar: re-approve, or repair when the transfer made a clash", after_transfer)
    s.step("Mar: calendar exceptions", lambda: [w.su.post("/api/leave/holidays", json={"date": x, "name": "special"}, headers=H) for x in ("2027-03-17", "2027-03-20")])

    def modify():
        w.set_status("tentative")
        tt = w.tt()
        opt = next(o for o in w.su.get(f"/api/timetables/{w.ttid}/entries/1/options").json()["options"] if o["new_errors"] == 0)
        assert w.ed.patch(f"/api/timetables/{w.ttid}/entries/1", json={"revision": tt["timetable"]["revision"], "day": opt["day"], "period": opt["period"]}, headers=H).status_code == 200
        assert w.set_status("final").status_code == 200
    s.step("Apr: timetable modification", modify)
    s.step("May: second round of absences", lambda: ids.extend(month_leaves(2027, 5, ["T1", "T2", "T9", "T10"], 6)))
    s.step("Jun: end-semester exams scheduled", lambda: mkexam(w, weekdays(dt.date(2027, 6, 14), 8), name="SEE"))
    s.step("Jun: absences during exams", lambda: ids.extend(month_leaves(2027, 6, ["T3", "T4", "T5"], 5)))
    s.step("Jun: re-allot every approved leave", lambda: [w.su.post(f"/api/leave/apps/{i}/allot", headers=H) for i in ids if L.get_app(i)["status"] == "approved"])
    s.step("Jul: academic year closed, next term created", lambda: w.su.post("/api/terms", json={"name": "Next academic year", "copy_from": w.tid}, headers=H))
    tot = sql("SELECT COUNT(*) n FROM leave_apps")[0]["n"]
    if tot < len(ids):
        s.blocked.append(f"leave history lost: {len(ids)} created, {tot} stored")
    for h in sql("SELECT id FROM holidays"):
        w.su.delete(f"/api/leave/holidays/{h['id']}", headers=H)
    s.assert_ok()
