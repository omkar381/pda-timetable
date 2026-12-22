"""AC: leave accounting reconciled against an independent reference model."""
import datetime as dt
import random

import pytest

import common as C
from common import H, World, mk_user, retag, sql, store, L
from datasets import small_data
from verify import RefLedger
import t_leave as TL
from t_leave import fresh, d, reconcile, ref_days


class FakeToday:
    """Patch app.leave's idea of 'today' (the module only uses dt.date.today())."""

    def __init__(self, day):
        self.day = day

    def __enter__(self):
        real = L.dt.date
        day = self.day

        class D(real):
            @classmethod
            def today(cls):
                return day
        self.real, L.dt = L.dt, type("M", (), {**{k: getattr(L.dt, k) for k in dir(L.dt) if not k.startswith("__")}, "date": D})
        return self

    def __exit__(self, *a):
        L.dt = self.real


def acct(w, tid_, code, ykey, today):
    t = L.get_type(code)
    staff = next(x for x in w.term_data().teachers if x.id == tid_)
    st = L.get_settings()
    with FakeToday(today):
        return L.account(w.key(tid_), staff.cadre, t, ykey, st, today, upto=today)


def test_AC01_property_random_operation_sequences_match_reference():
    """Seeded random sequences of apply/approve/reject/cancel/withdraw/adjust; after EVERY operation the system balance
    must equal the independent reference: annual + adjustments - approved(not cancelled) days."""
    w = fresh()
    rng = random.Random(20261221)
    keys = ["T1", "T2", "T3"]
    ref = {k: RefLedger() for k in keys}
    acct_id = lambda k: (k, "CL", "CY2027")
    for k in keys:
        ref[k].add_credit(acct_id(k), 15)
    apps = {k: [] for k in keys}   # (id, days, status)
    used_dates = {k: set() for k in keys}
    checks = 0
    day0 = d(2027, 1, 4)
    for step in range(120):
        k = rng.choice(keys)
        op = rng.choice(["apply", "apply", "approve", "approve", "reject", "cancel", "withdraw", "adjust", "replay"])
        if op == "apply":
            off = rng.randrange(0, 330)
            n = rng.choice([0, 0, 1, 2])
            a = day0 + dt.timedelta(days=off)
            b = a + dt.timedelta(days=n)
            span = {a + dt.timedelta(days=i) for i in range((b - a).days + 1)}
            half = rng.choice(["", "", "", "FN"]) if n == 0 else ""
            r = w.apply(k, a, b, half=half, expect=None) if False else w.fac(k).post("/api/leave/me/apply", data={"data": __import__("json").dumps({"type_code": "CL", "start": a.isoformat(), "end": b.isoformat(), "half": half, "reason": "random audit", "contact": "", "substitutes": {}})}, files=[], headers=H)
            if r.status_code == 200:
                app = r.json()["app"]
                apps[k].append([app["id"], app["days"], "pending"])
        else:
            pool = [x for x in apps[k]]
            if not pool:
                continue
            x = rng.choice(pool)
            aid = x[0]
            if op == "approve" and x[2] == "pending":
                r = w.su.post(f"/api/leave/apps/{aid}/approve", json={"revision": w.app(aid)["revision"], "comment": "ok"}, headers=H)
                if r.status_code == 200:
                    x[2] = "approved"
                    ref[k].approve(aid, acct_id(k), x[1])
            elif op == "reject" and x[2] == "pending":
                r = w.su.post(f"/api/leave/apps/{aid}/reject", json={"revision": w.app(aid)["revision"], "comment": "random reject"}, headers=H)
                if r.status_code == 200:
                    x[2] = "rejected"
            elif op == "cancel" and x[2] == "approved":
                r = w.su.post(f"/api/leave/apps/{aid}/cancel", json={"revision": w.app(aid)["revision"], "comment": "random cancel"}, headers=H)
                if r.status_code == 200:
                    x[2] = "cancelled"
                    ref[k].cancel(aid)
            elif op == "withdraw" and x[2] == "pending":
                r = w.fac(k).post(f"/api/leave/me/apps/{aid}/withdraw", headers=H)
                if r.status_code == 200:
                    x[2] = "withdrawn"
            elif op == "replay":  # replay any decision on a closed record; must change nothing
                before = w.balance(k)["balance"]
                w.su.post(f"/api/leave/apps/{aid}/approve", json={"revision": w.app(aid)["revision"], "comment": "replay"}, headers=H) if x[2] != "pending" else None
                w.su.post(f"/api/leave/apps/{aid}/cancel", json={"revision": w.app(aid)["revision"], "comment": "replay cancel"}, headers=H) if x[2] != "approved" else None
            elif op == "adjust":
                days = rng.choice([-1, -0.5, 0.5, 1, 2])
                r = w.su.post(f"/api/leave/balances/{w.key(k)}/adjust", json={"type_code": "CL", "year": "CY2027", "days": days, "reason": "random audit adjust"}, headers=H)
                if r.status_code == 200:
                    ref[k].add_adjust(acct_id(k), days)
        for kk in keys:
            got = w.balance(kk)["balance"]
            exp = ref[kk].balance(acct_id(kk))
            checks += 1
            assert abs(got - exp) < 1e-6, f"step {step} op {op}: {kk} system balance {got} != reference {exp}"
            assert reconcile(w, [kk]) == []
            assert w.balance(kk)["pending"] == round(sum(x[1] for x in apps[kk] if x[2] == "pending"), 2)
    assert checks >= 300


def test_AC02_monthly_accrual_sums_to_annual_entitlement():
    """A type that accrues monthly must credit exactly the annual entitlement over the year."""
    w = fresh()
    code = "MACC"
    body = {"code": code, "name": "Monthly accrual audit", "description": "", "config": {"annual": 10, "accrual": "monthly", "year_basis": "calendar", "count": "working", "chain": ["hod"]}, "sort": 20}
    assert w.su.post("/api/leave/types", json=body, headers=H).status_code == 200
    w.su.post(f"/api/leave/types/{code}/verify", headers=H)
    t = L.get_type(code)
    st = L.get_settings()
    staff = next(x for x in w.term_data().teachers if x.id == "T1")
    acc = acct(w, "T1", code, "CY2026", dt.date(2026, 12, 31))
    assert acc["allocated"] == 10.0, f"monthly accrual 10/yr credited {acc['allocated']} by 31 Dec (12 x {round(10/12, 2)}): {10 - acc['allocated']} day(s) of entitlement silently lost"


def test_AC03_carry_forward_and_lapse_at_year_end():
    w = fresh()
    # ML: 10/yr, carry forward max 180, calendar year
    a26 = acct(w, "T1", "ML", "CY2026", dt.date(2026, 6, 1))
    assert a26["allocated"] == 10
    # use 3 days in 2026 through an adjustment-free path: apply+approve (dates in the past are refused), so adjust to model usage
    w.su.post(f"/api/leave/balances/{w.key('T1')}/adjust", json={"type_code": "ML", "year": "CY2026", "days": -3, "reason": "usage in 2026"}, headers=w.su.headers if False else H)
    a27 = acct(w, "T1", "ML", "CY2027", dt.date(2027, 1, 10))
    assert a27["carried"] == 7 and a27["balance"] == 17, a27
    old = acct(w, "T1", "ML", "CY2026", dt.date(2027, 1, 10))
    assert old["balance"] == 0, f"2026 account must be closed (carry-out) but shows {old['balance']}"
    # CL has no carry forward: lapses
    w.su.post(f"/api/leave/balances/{w.key('T2')}/adjust", json={"type_code": "CL", "year": "CY2026", "days": -2, "reason": "usage in 2026"}, headers=H)
    c27 = acct(w, "T2", "CL", "CY2027", dt.date(2027, 1, 10))
    assert c27["carried"] == 0 and c27["balance"] == 15
    c26 = acct(w, "T2", "CL", "CY2026", dt.date(2027, 1, 10))
    assert c26["balance"] == 0 and c26["lapsed"] > 0


def test_AC04_carry_forward_is_idempotent_under_repeated_reads():
    w = fresh()
    acct(w, "T3", "ML", "CY2026", dt.date(2026, 6, 1))
    vals = {acct(w, "T3", "ML", "CY2027", dt.date(2027, 3, 1))["balance"] for _ in range(6)}
    assert len(vals) == 1, vals
    rows = sql("SELECT ref, COUNT(*) n FROM leave_ledger WHERE teacher_key=? GROUP BY ref HAVING n>1", w.key("T3").lower())
    assert not rows


def test_AC05_refund_after_year_end_is_not_stranded():
    """Cancel an approved ML (calendar year) AFTER the year closed: the refunded days must be usable (carried) not stranded."""
    w = fresh()
    a = d(2026, 12, 28)
    # approve a leave dated in Dec 2026 while 'today' is 21 Dec 2026 (ML allows backdating; here it is future)
    i = w.apply("T1", a, a + dt.timedelta(days=1), type_code="ML", attach=True)
    w.decide(i, "approve", w.hod)
    w.decide(i, "approve", w.prin)
    assert w.app(i)["status"] == "approved"
    acct(w, "T1", "ML", "CY2027", dt.date(2027, 1, 15))  # year rolls: carry computed
    carry_before = acct(w, "T1", "ML", "CY2027", dt.date(2027, 1, 15))["carried"]
    with FakeToday(dt.date(2027, 1, 20)):
        r = w.su.post(f"/api/leave/apps/{i}/cancel", json={"revision": w.app(i)["revision"], "comment": "cancelled in January"}, headers=H)
    assert r.status_code == 200, r.text
    total_2026 = acct(w, "T1", "ML", "CY2026", dt.date(2027, 1, 21))["balance"]
    carry_after = acct(w, "T1", "ML", "CY2027", dt.date(2027, 1, 21))["carried"]
    assert total_2026 == 0 or carry_after > carry_before, f"refund of cancelled leave stranded in closed year: CY2026 balance {total_2026}, carry {carry_before}->{carry_after}"


def test_AC06_carry_forward_not_lost_when_nobody_opened_the_old_year():
    """Entitlement of a year that no one queried must still carry forward (accounts are created lazily)."""
    w = fresh()
    # T2 never touched in 2026. In 2027 the ML account should include the unused 2026 entitlement (carry_forward = true).
    a27 = acct(w, "T2", "ML", "CY2027", dt.date(2027, 2, 1))
    assert a27["carried"] > 0, f"ML carry-forward lost: 2026 entitlement never carried because the 2026 account was never opened (carried={a27['carried']})"


def test_AC07_fractional_and_adjust_rounding():
    w = fresh()
    for dd in (0.5, 0.25, 1 / 3):
        w.su.post(f"/api/leave/balances/{w.key('T1')}/adjust", json={"type_code": "CL", "year": "CY2027", "days": dd, "reason": "fractional audit"}, headers=H)
    bal = w.balance("T1")["balance"]
    assert abs(bal - (15 + 0.5 + 0.25 + 1 / 3)) < 0.005, f"balance {bal}"
    rows = sql("SELECT days FROM leave_ledger WHERE teacher_key=? AND kind='adjust'", w.key("T1").lower())
    assert all(abs(r["days"] * 100 - round(r["days"] * 100)) < 1e-9 for r in rows)


def test_AC08_negative_adjustment_cannot_go_below_zero_and_zero_rejected():
    w = fresh()
    r = w.su.post(f"/api/leave/balances/{w.key('T1')}/adjust", json={"type_code": "CL", "year": "CY2027", "days": -16, "reason": "too big a cut"}, headers=H)
    assert r.status_code == 400
    r = w.su.post(f"/api/leave/balances/{w.key('T1')}/adjust", json={"type_code": "CL", "year": "CY2027", "days": 0, "reason": "zero change"}, headers=H)
    assert r.status_code == 400
    r = w.su.post(f"/api/leave/balances/{w.key('T1')}/adjust", json={"type_code": "CL", "year": "CY2027", "days": 1, "reason": "x"}, headers=H)
    assert r.status_code == 422


def test_AC09_no_balance_types_do_not_touch_ledger():
    w = fresh()
    a = d(2027, 2, 16)
    i = w.apply("T1", a, a, type_code="OD", attach=True)
    w.decide(i, "approve")
    assert not sql("SELECT * FROM leave_ledger WHERE ref=?", f"debit:app:{i}")
    w.decide(i, "cancel", comment="od cancelled")
    assert not sql("SELECT * FROM leave_ledger WHERE ref=?", f"reversal:app:{i}")


def test_AC10_max_accumulation_cap_respected_with_carry():
    w = fresh()
    code = "CAPT"
    body = {"code": code, "name": "Cap audit", "description": "", "config": {"annual": 10, "accrual": "yearly", "year_basis": "calendar", "count": "working", "carry_forward": True, "max_carry_forward": 50, "max_accumulation": 12, "chain": ["hod"]}, "sort": 21}
    assert w.su.post("/api/leave/types", json=body, headers=H).status_code == 200
    w.su.post(f"/api/leave/types/{code}/verify", headers=H)
    acct(w, "T1", code, "CY2026", dt.date(2026, 6, 1))
    a27 = acct(w, "T1", code, "CY2027", dt.date(2027, 2, 1))
    assert a27["balance"] <= 12 + 1e-9, f"accumulation cap 12 exceeded: {a27}"
