"""Shared harness for the institutional functional audit.

Everything runs against an ISOLATED database (a fresh temporary TT_DATA_DIR created before the app is
imported). The production folder ``timetable-app/data`` is never opened.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys
import tempfile
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if "TT_DATA_DIR" not in os.environ or "tt_audit_" not in os.environ["TT_DATA_DIR"]:
    os.environ["TT_DATA_DIR"] = tempfile.mkdtemp(prefix="tt_audit_")
os.environ.setdefault("TT_SOLVER_WORKERS", "4")
os.environ["TT_MOCK_DATA"] = "0"
os.environ["TT_ADMIN_USER"] = "hod_audit"
os.environ["TT_ADMIN_PASSWORD"] = "hod-audit-pass-1"
os.environ["TT_SUPERADMIN_USER"] = "su_audit"
os.environ["TT_SUPERADMIN_PASSWORD"] = "su-audit-pass-1"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from fastapi.testclient import TestClient  # noqa: E402

from app import auth, leave as L, store  # noqa: E402
from app.main import app  # noqa: E402
from app.models import TermData  # noqa: E402

H = {"X-TT": "1"}
PW = "audit-pass-123"
TODAY = dt.date.today()


def nxt(weekday: int, after_days: int = 10, frm: dt.date | None = None) -> dt.date:
    """First date with this weekday (Mon=0) at least ``after_days`` after ``frm`` (default today)."""
    d = (frm or TODAY) + dt.timedelta(days=after_days)
    while d.weekday() != weekday:
        d += dt.timedelta(days=1)
    return d


_boot = {"done": False}


def boot():
    if not _boot["done"]:
        with TestClient(app):  # runs startup (creates the default super admin / HOD accounts)
            pass
        store.init()
        L.init()
        # the audit applies for leave directly; asking colleagues first has its own tests (tests/test_cover.py)
        L.save_settings(L.get_settings().model_copy(update={"cover_consent": False}))
        auth.ensure_accounts()
        _boot["done"] = True


def mk_user(name, role, teacher=None, departments=None, email=""):
    boot()
    existing = store.get_user(name)
    if existing:
        uid = existing["id"]
    else:
        uid = store.create_user(name, auth.hash_password(PW), role, teacher=teacher)
    if departments is not None:
        store.set_departments(uid, departments)
    if email:
        store.set_email(uid, email)
    return login(name)


def login(name, pw=PW):
    c = TestClient(app)
    r = c.post("/api/login", json={"username": name, "password": pw}, headers=H)
    assert r.status_code == 200, r.text
    return c


def uid_of(name):
    return store.get_user(name)["id"]


def tag() -> str:
    return uuid.uuid4().hex[:5]


def wait_job(c, jid, timeout=300):
    t0 = time.time()
    while True:
        st = c.get(f"/api/jobs/{jid}").json()
        if st["state"] not in ("queued", "running"):
            return st
        if time.time() - t0 > timeout:
            raise AssertionError("solver job timeout")
        time.sleep(0.4)


def retag(data: TermData, t: str, depts: dict | None = None) -> TermData:
    """Make teacher short names unique to this world so teacher keys never collide across worlds."""
    for tc in data.teachers:
        tc.short = f"{tc.short or tc.name.replace(' ', '')}{t}"
        tc.emp_id = tc.emp_id or f"E{tc.id}"
        tc.designation = tc.designation or "Assistant Professor"
        if depts:
            tc.department = depts.get(tc.id, tc.department)
    return data


class World:
    """One term + a generated/imported timetable + users. Everything is created through the real API."""

    def __init__(self, data: TermData, name: str | None = None, generate=True, approve=True, time_limit=20, tt_entries=None):
        boot()
        self.tag = tag()
        self.su = mk_user(f"su_{self.tag}", "superadmin")
        self.hod = mk_user(f"hod_{self.tag}", "admin")
        self.prin = mk_user(f"pr_{self.tag}", "principal")
        self.ed = mk_user(f"ed_{self.tag}", "editor")
        self.vw = mk_user(f"vw_{self.tag}", "viewer")
        self.data = data
        self.tid = store.create_term(name or f"World {self.tag}", data.model_dump())
        self.ttid = None
        self.faculty: dict[str, TestClient] = {}
        if tt_entries is not None:
            self.ttid = store.create_timetable(self.tid, "Provided", "generated", tt_entries, [], {"source": "audit"})
            if approve:
                self.set_status("final")
        elif generate:
            self.generate(time_limit=time_limit, approve=approve)
        for t in L.list_types():
            r = self.su.post(f"/api/leave/types/{t['code']}/verify", headers=H)
            assert r.status_code == 200, r.text

    # ---- timetable
    def generate(self, time_limit=20, approve=True, name="G", seed=0):
        j = self.su.post(f"/api/terms/{self.tid}/generate", json={"name": name, "time_limit": time_limit, "seed": seed}, headers=H)
        self.gen_http = (j.status_code, j.json())
        if j.status_code != 200:
            self.last_job = {"state": "refused", "result": None, "http": j.status_code, "detail": j.json()}
            return self.last_job
        st = wait_job(self.su, j.json()["job"], timeout=max(300, time_limit * 3))
        self.last_job = st
        res = st.get("result") or {}
        if res.get("timetable_id"):
            self.ttid = res["timetable_id"]
            if approve:
                self.set_status("final")
        return st

    def tt(self, ttid=None):
        return self.su.get(f"/api/timetables/{ttid or self.ttid}").json()

    def set_status(self, status, ttid=None, client=None):
        ttid = ttid or self.ttid
        c = client or self.su
        rev = c.get(f"/api/timetables/{ttid}").json()["timetable"]["revision"]
        return c.patch(f"/api/timetables/{ttid}", json={"status": status, "revision": rev}, headers=H)

    def entries(self, ttid=None):
        return store.get_timetable(ttid or self.ttid)["entries"]

    def term_data(self) -> TermData:
        return TermData.model_validate(store.get_term(self.tid)["data"])

    def save_data(self, data: TermData, client=None):
        c = client or self.su
        t = c.get(f"/api/terms/{self.tid}").json()
        r = c.put(f"/api/terms/{self.tid}/data", json={"revision": t["revision"], "data": data.model_dump()}, headers=H)
        return r

    # ---- people
    def key(self, tid_: str) -> str:
        t = next(x for x in self.term_data().teachers if x.id == tid_)
        return (t.short or t.name).strip()

    def fac(self, tid_: str) -> TestClient:
        k = self.key(tid_)
        if k not in self.faculty:
            self.faculty[k] = mk_user(f"f_{k}", "faculty", teacher=k)
        return self.faculty[k]

    # ---- leave helpers
    def apply(self, tid_: str, d, end=None, half="", type_code="CL", reason="Family function", subs=None, expect=200, attach=False):
        c = self.fac(tid_)
        body = {"type_code": type_code, "start": d.isoformat(), "end": (end or d).isoformat(), "half": half, "reason": reason, "contact": "", "substitutes": subs or {}}
        files = [("files", ("proof.pdf", b"%PDF-1.4 audit", "application/pdf"))] if attach else []
        r = c.post("/api/leave/me/apply", data={"data": json.dumps(body)}, files=files, headers=H)
        assert r.status_code == expect, f"apply {r.status_code}: {r.text}"
        return r.json()["id"] if expect == 200 else r

    def app(self, app_id, client=None):
        return (client or self.su).get(f"/api/leave/apps/{app_id}").json()

    def decide(self, app_id, what="approve", client=None, comment="ok to proceed", rev=None, expect=200):
        c = client or self.su
        if rev is None:
            rev = self.app(app_id, self.su)["revision"]
        r = c.post(f"/api/leave/apps/{app_id}/{what}", json={"revision": rev, "comment": comment}, headers=H)
        assert r.status_code == expect, f"{what} {app_id}: {r.status_code} {r.text}"
        return r

    def balance(self, tid_: str, code="CL", on=dt.date(2027, 3, 1)):
        """Leave account of the leave year containing ``on`` (default March 2027 = CY2027 / AY2026-27)."""
        t = L.get_type(code)
        st = L.get_settings()
        staff = next(x for x in self.term_data().teachers if x.id == tid_)
        yk = L.year_key(on, t["config"]["year_basis"], st)
        return L.account(self.key(tid_), staff.cadre, t, yk, st, upto=L.year_bounds(yk, st)[0])

    def subs(self, app_id):
        with store.conn() as c:
            return [dict(r) for r in c.execute("SELECT * FROM leave_subs WHERE app_id=? ORDER BY date, period", (app_id,)).fetchall()]


def sql(q, *a):
    with store.conn() as c:
        return [dict(r) for r in c.execute(q, a).fetchall()]


def sqlx(q, *a):
    with store.conn() as c:
        c.execute(q, a)
