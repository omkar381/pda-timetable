"""RC: simultaneous operations (threads, separate sessions) - the final records must be valid and consistent."""
import threading

import common as C
from common import H, sql
from state import audit_subs, audit_ledger
from t_substitute import absent, cover_count, next_date, sw
from t_exam import mkexam, weekdays


def par(fns):
    out = [None] * len(fns)

    def run(i, f):
        try:
            out[i] = f()
        except Exception as e:  # noqa
            out[i] = e
    th = [threading.Thread(target=run, args=(i, f)) for i, f in enumerate(fns)]
    [t.start() for t in th]
    [t.join() for t in th]
    return out


def test_RC01_simultaneous_approvals_competing_for_the_only_free_substitute():
    w = sw()
    tids = [t.id for t in w.term_data().teachers]
    keep = "T5"
    date = next_date()
    ids = {t: w.apply(t, date) for t in tids if t != keep}
    clients = {t: C.login(f"su_{w.tag}") for t in ids}
    res = par([lambda t=t: clients[t].post(f"/api/leave/apps/{ids[t]}/approve", json={"revision": w.app(ids[t])["revision"], "comment": "parallel"}, headers=H).status_code for t in ids])
    assert all(r == 200 for r in res), res
    probs = audit_subs(w.tid)
    assert not probs, f"double booking / ineligible substitute after simultaneous approvals: {probs[:4]}"


def test_RC02_manual_substitution_during_automatic_allocation():
    w = sw()
    date = next_date()
    i = absent(w, ["T1"], date)["T1"]
    rows = [r for r in w.subs(i) if r["period"] < 100]
    r0 = rows[0]
    other_leave = w.apply("T2", date)
    c1, c2 = C.login(f"su_{w.tag}"), C.login(f"su_{w.tag}")
    free = [r["substitute_key"] for r in w.subs(i) if r["substitute_key"]]
    res = par([
        lambda: c1.post(f"/api/leave/apps/{i}/allot", headers=H).status_code,
        lambda: c2.post(f"/api/leave/apps/{i}/substitute", json={"date": r0["date"], "period": r0["period"], "key": free[-1] if free else None}, headers=H).status_code,
        lambda: w.su.post(f"/api/leave/apps/{other_leave}/approve", json={"revision": w.app(other_leave)["revision"], "comment": "parallel"}, headers=H).status_code,
    ])
    assert all(isinstance(r, int) and r in (200, 409) for r in res), res
    probs = audit_subs(w.tid)
    assert not probs, f"inconsistent arrangement after simultaneous manual + automatic allocation: {probs[:4]}"
    keys = [(r["app_id"], r["date"], r["period"]) for r in sql("SELECT app_id, date, period FROM leave_subs")]
    assert len(keys) == len(set(keys))


def test_RC03_exam_rescheduled_while_substitutes_are_allocated():
    w = sw()
    date = next_date()
    v = mkexam(w, weekdays(date, 6), name="IA-race")
    duty = next(d for d in v["duties"] if any(x["date"] == date.isoformat() for x in d["items"]))
    t0 = duty["teacher"]
    i = w.apply(t0, date)
    tv = w.su.get(f"/api/tests/{v['test']['id']}").json()
    used = {tuple(x["slot"]) for x in tv["papers"] if x["slot"]}
    free = next((d, s) for d in range(len(tv["dates"])) for s in range(2) if (d, s) not in used)
    p = next(x for x in tv["papers"] if x["slot"] and tv["dates"][x["slot"][0]]["iso"] == date.isoformat())
    c1, c2 = C.login(f"su_{w.tag}"), C.login(f"su_{w.tag}")
    res = par([
        lambda: c1.post(f"/api/leave/apps/{i}/approve", json={"revision": w.app(i)["revision"], "comment": "parallel"}, headers=H).status_code,
        lambda: c2.post(f"/api/tests/{v['test']['id']}/move", json={"revision": tv["test"]["revision"], "paper": p["key"], "slot": list(free)}, headers=H).status_code,
    ])
    assert all(isinstance(r, int) and r in (200, 409) for r in res), res
    probs = audit_subs(w.tid)
    assert not probs, f"stale exam-duty arrangement after the exam moved during allocation: {probs[:3]}"
