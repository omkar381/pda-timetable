"""Teacher leave management: leave types, holidays, applications, approvals, the balance ledger.

Every rule is configurable. The defaults are placeholders marked *unverified* and start disabled,
because the HKE Society / PDA College service rules could not be found in a public source
(see docs/superpowers/specs/2026-12-05-teacher-leave-management-design.md).

Balances are never stored as a number: they are the sum of the ledger. Every ledger row has a
unique ``ref`` (e.g. ``debit:app:42``), so a retried or repeated approval can never deduct twice.
"""
from __future__ import annotations

import calendar
import datetime as dt
import hashlib
import json
import re
import time
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from . import store

# ---------------------------------------------------------------- schema

SCHEMA = """
CREATE TABLE IF NOT EXISTS leave_types (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  code TEXT UNIQUE NOT NULL COLLATE NOCASE,
  name TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  config TEXT NOT NULL DEFAULT '{}',
  active INTEGER NOT NULL DEFAULT 0,
  verified INTEGER NOT NULL DEFAULT 0,
  verified_by TEXT, verified_at REAL,
  sort INTEGER NOT NULL DEFAULT 0,
  revision INTEGER NOT NULL DEFAULT 1,
  created_at REAL NOT NULL, updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS leave_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS holidays (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  date TEXT UNIQUE NOT NULL,
  name TEXT NOT NULL,
  created_by TEXT, created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS leave_blackouts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  start TEXT NOT NULL, end TEXT NOT NULL,
  name TEXT NOT NULL,
  mode TEXT NOT NULL DEFAULT 'warn',
  types TEXT NOT NULL DEFAULT '[]',
  created_by TEXT, created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS leave_apps (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  teacher_key TEXT NOT NULL COLLATE NOCASE,
  teacher_name TEXT NOT NULL,
  designation TEXT NOT NULL DEFAULT '',
  cadre TEXT NOT NULL DEFAULT '',
  department TEXT NOT NULL DEFAULT '',
  emp_id TEXT NOT NULL DEFAULT '',
  type_code TEXT NOT NULL,
  type_name TEXT NOT NULL,
  start TEXT NOT NULL, end TEXT NOT NULL,
  half TEXT NOT NULL DEFAULT '',
  days REAL NOT NULL,
  year_key TEXT NOT NULL,
  reason TEXT NOT NULL DEFAULT '',
  contact TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL,
  stage INTEGER NOT NULL DEFAULT 0,
  chain TEXT NOT NULL DEFAULT '["hod"]',
  paid INTEGER NOT NULL DEFAULT 1,
  warnings TEXT NOT NULL DEFAULT '[]',
  impact TEXT NOT NULL DEFAULT '[]',
  ref_no TEXT,
  created_by TEXT,
  revision INTEGER NOT NULL DEFAULT 1,
  created_at REAL NOT NULL, updated_at REAL NOT NULL, decided_at REAL
);
CREATE INDEX IF NOT EXISTS idx_la_teacher ON leave_apps(teacher_key, start);
CREATE INDEX IF NOT EXISTS idx_la_status ON leave_apps(status);
CREATE TABLE IF NOT EXISTS leave_actions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  app_id INTEGER NOT NULL REFERENCES leave_apps(id) ON DELETE CASCADE,
  ts REAL NOT NULL,
  actor TEXT, actor_role TEXT,
  stage TEXT NOT NULL DEFAULT '',
  action TEXT NOT NULL,
  comment TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_lact_app ON leave_actions(app_id);
CREATE TABLE IF NOT EXISTS leave_files (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  app_id INTEGER NOT NULL REFERENCES leave_apps(id) ON DELETE CASCADE,
  kind TEXT NOT NULL,
  version INTEGER NOT NULL DEFAULT 1,
  filename TEXT NOT NULL,
  stored TEXT NOT NULL,
  mime TEXT NOT NULL,
  size INTEGER NOT NULL,
  sha256 TEXT NOT NULL,
  ref_no TEXT,
  superseded INTEGER NOT NULL DEFAULT 0,
  note TEXT NOT NULL DEFAULT '',
  created_by TEXT, created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_lf_app ON leave_files(app_id);
CREATE TABLE IF NOT EXISTS leave_ledger (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  teacher_key TEXT NOT NULL COLLATE NOCASE,
  type_code TEXT NOT NULL COLLATE NOCASE,
  year_key TEXT NOT NULL,
  ts REAL NOT NULL,
  kind TEXT NOT NULL,
  days REAL NOT NULL,
  app_id INTEGER,
  ref TEXT UNIQUE NOT NULL,
  reason TEXT NOT NULL DEFAULT '',
  actor TEXT
);
CREATE INDEX IF NOT EXISTS idx_ll_acct ON leave_ledger(teacher_key, type_code, year_key);
CREATE TABLE IF NOT EXISTS leave_subs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  app_id INTEGER NOT NULL REFERENCES leave_apps(id) ON DELETE CASCADE,
  date TEXT NOT NULL,
  period INTEGER NOT NULL,
  duration INTEGER NOT NULL DEFAULT 1,
  label TEXT NOT NULL DEFAULT '',
  sections TEXT NOT NULL DEFAULT '',
  substitute_key TEXT,
  substitute_name TEXT,
  status TEXT NOT NULL DEFAULT 'proposed',
  set_by TEXT, ts REAL NOT NULL,
  UNIQUE(app_id, date, period)
);
CREATE TABLE IF NOT EXISTS notifications (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  ts REAL NOT NULL,
  title TEXT NOT NULL,
  body TEXT NOT NULL DEFAULT '',
  link TEXT NOT NULL DEFAULT '',
  read INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_notif_user ON notifications(user_id, read);
CREATE TABLE IF NOT EXISTS leave_counters (key TEXT PRIMARY KEY, n INTEGER NOT NULL);
"""

STATUSES = ("pending", "clarification", "approved", "rejected", "withdrawn", "cancelled")
OPEN = ("pending", "clarification")
STAGE_LABEL = {"hod": "HOD", "principal": "Principal"}
STAGE_ROLES = {"hod": ("admin", "superadmin"), "principal": ("principal", "superadmin")}


class LeaveError(Exception):
    """A rule was broken; the message is shown to the user as it is."""

    def __init__(self, msg: str, status: int = 400):
        super().__init__(msg)
        self.status = status


# ---------------------------------------------------------------- configuration models


class _B(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)


class TypeConfig(_B):
    annual: float = Field(0, ge=0, le=400)  # entitlement per leave year
    accrual: Literal["yearly", "monthly", "manual", "none"] = "yearly"
    year_basis: Literal["calendar", "academic", "financial"] = "calendar"
    count: Literal["working", "sandwich", "calendar"] = "working"
    max_at_a_time: Optional[float] = Field(None, ge=0.5, le=400)
    min_notice_days: int = Field(0, ge=0, le=90)
    backdate_days: int = Field(0, ge=0, le=365)  # may be applied for after the leave started (e.g. medical)
    carry_forward: bool = False
    max_carry_forward: float = Field(0, ge=0, le=1000)
    max_accumulation: Optional[float] = Field(None, ge=0, le=1000)
    encashable: bool = False
    half_day: bool = False
    doc_after_days: Optional[float] = Field(None, ge=0, le=400)  # attachment needed when days > this (0 = always)
    doc_label: str = Field("", max_length=120)
    paid: bool = True
    uses_balance: bool = True  # False for OD / LWP: no balance, only recorded
    allow_negative: bool = False
    cadres: list[str] = Field(default_factory=list)  # empty = every category
    chain: list[Literal["hod", "principal"]] = Field(default_factory=lambda: ["hod"])
    source: str = Field("", max_length=400)  # where the rule comes from

    @field_validator("chain")
    @classmethod
    def _chain(cls, v):
        out = []
        for s in v or []:
            if s not in out:
                out.append(s)
        return out or ["hod"]


class TypeIn(_B):
    code: str = Field(min_length=1, max_length=8, pattern=r"^[A-Za-z][A-Za-z0-9_-]*$")
    name: str = Field(min_length=2, max_length=60)
    description: str = Field("", max_length=600)
    config: TypeConfig = Field(default_factory=TypeConfig)
    sort: int = 0


UNVERIFIED = "UNVERIFIED placeholder (HKE Society / PDA service rules not found in a public source). Check against the office circular before enabling."

DEFAULT_TYPES: list[dict] = [
    dict(code="CL", name="Casual Leave", sort=1, description="Short absence for personal reasons. Not usually combined with other leave.",
         config=dict(annual=15, accrual="yearly", year_basis="calendar", count="working", max_at_a_time=7, min_notice_days=1,
                     backdate_days=2, half_day=True, chain=["hod"], source=UNVERIFIED)),
    dict(code="SCL", name="Special Casual Leave", sort=2, description="For specified purposes (e.g. blood donation, family planning) as notified by the institution.",
         config=dict(annual=0, accrual="manual", count="working", doc_after_days=0, doc_label="Proof of the purpose", chain=["hod", "principal"], source=UNVERIFIED)),
    dict(code="EL", name="Earned Leave", sort=3, description="Earned by service. Teaching staff with vacation usually earn less EL.",
         config=dict(annual=10, accrual="yearly", year_basis="academic", count="sandwich", min_notice_days=7, carry_forward=True,
                     max_carry_forward=300, max_accumulation=300, encashable=True, chain=["hod", "principal"], source=UNVERIFIED)),
    dict(code="ML", name="Medical Leave", sort=4, description="On medical grounds, supported by a medical certificate.",
         config=dict(annual=10, accrual="yearly", year_basis="calendar", count="calendar", backdate_days=30, carry_forward=True,
                     max_carry_forward=180, doc_after_days=2, doc_label="Medical certificate (and fitness certificate on rejoining)",
                     chain=["hod", "principal"], source=UNVERIFIED)),
    dict(code="MAT", name="Maternity Leave", sort=5, description="For women employees, as per the Maternity Benefit Act / institutional rules.",
         config=dict(annual=180, accrual="yearly", count="calendar", max_at_a_time=180, min_notice_days=14, backdate_days=7,
                     doc_after_days=0, doc_label="Medical certificate showing expected date of delivery", chain=["hod", "principal"], source=UNVERIFIED)),
    dict(code="PAT", name="Paternity Leave", sort=6, description="For male employees around childbirth.",
         config=dict(annual=15, accrual="yearly", count="calendar", max_at_a_time=15, doc_after_days=0, doc_label="Birth / hospital certificate",
                     chain=["hod", "principal"], source=UNVERIFIED)),
    dict(code="OD", name="On Duty", sort=7, description="Official work away from the college (exam duty, conferences, FDPs, VTU work). Not leave; not deducted.",
         config=dict(accrual="none", uses_balance=False, count="working", half_day=True, min_notice_days=1, backdate_days=3,
                     doc_after_days=0, doc_label="Order / invitation / relieving letter", chain=["hod"], source=UNVERIFIED)),
    dict(code="CO", name="Compensatory Off", sort=8, description="For work done on a holiday. Credited by the office for each such day.",
         config=dict(accrual="manual", count="working", half_day=True, year_basis="academic", chain=["hod"], source=UNVERIFIED)),
    dict(code="LWP", name="Extraordinary Leave / Leave Without Pay", sort=9, description="When no other leave is due. Unpaid.",
         config=dict(accrual="none", uses_balance=False, paid=False, count="calendar", min_notice_days=7, chain=["hod", "principal"], source=UNVERIFIED)),
    dict(code="AL", name="Academic Leave", sort=10, description="Higher studies / research / sabbatical, if the institution provides it.",
         config=dict(accrual="manual", count="calendar", min_notice_days=30, doc_after_days=0, doc_label="Admission / sponsorship letter",
                     chain=["hod", "principal"], source=UNVERIFIED)),
]


class Letterhead(_B):
    society: str = "Hyderabad Karnataka Education Society's"
    institution: str = "Poojya Doddappa Appa College of Engineering"
    affiliation: str = "(An Autonomous Institution affiliated to Visvesvaraya Technological University, Belagavi)"
    address: str = "Aiwan-E-Shahi Area, Kalaburagi - 585 102, Karnataka"
    contact: str = "www.pdacek.ac.in"
    ref_prefix: str = Field("PDACE/LV", max_length=30)
    hod_title: str = "Head of the Department"
    principal_title: str = "Principal"


class LeaveSettings(_B):
    weekly_offs: list[int] = Field(default_factory=lambda: [6])  # Python weekday: Monday 0 ... Sunday 6
    off_saturdays: list[int] = Field(default_factory=list)  # e.g. [2, 4] = second and fourth Saturday off
    academic_start_month: int = Field(8, ge=1, le=12)
    low_balance: float = Field(2, ge=0, le=100)
    letterhead: Letterhead = Field(default_factory=Letterhead)
    verified_note: str = ""

    @field_validator("weekly_offs")
    @classmethod
    def _wo(cls, v):
        return sorted({int(x) for x in v if 0 <= int(x) <= 6})

    @field_validator("off_saturdays")
    @classmethod
    def _os(cls, v):
        return sorted({int(x) for x in v if 1 <= int(x) <= 5})


# ---------------------------------------------------------------- init / meta


def init() -> None:
    with store.conn() as c:
        c.executescript(SCHEMA)
        if c.execute("SELECT COUNT(*) FROM leave_types").fetchone()[0] == 0:
            now = time.time()
            for t in DEFAULT_TYPES:
                cfg = TypeConfig.model_validate(t["config"])
                c.execute("INSERT INTO leave_types(code, name, description, config, active, verified, sort, created_at, updated_at) VALUES (?,?,?,?,0,0,?,?,?)",
                          (t["code"], t["name"], t["description"], cfg.model_dump_json(), t["sort"], now, now))


def get_settings() -> LeaveSettings:
    with store.conn() as c:
        r = c.execute("SELECT value FROM leave_meta WHERE key='settings'").fetchone()
    return LeaveSettings.model_validate(json.loads(r["value"])) if r else LeaveSettings()


def save_settings(s: LeaveSettings) -> None:
    with store.conn() as c:
        c.execute("INSERT INTO leave_meta(key, value) VALUES ('settings', ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (s.model_dump_json(),))


# ---------------------------------------------------------------- leave types


def _type_row(r) -> dict:
    d = dict(r)
    d["config"] = TypeConfig.model_validate(json.loads(d["config"])).model_dump()
    d["active"], d["verified"] = bool(d["active"]), bool(d["verified"])
    return d


def list_types(active_only: bool = False) -> list[dict]:
    with store.conn() as c:
        rows = c.execute("SELECT * FROM leave_types" + (" WHERE active=1" if active_only else "") + " ORDER BY sort, code").fetchall()
    return [_type_row(r) for r in rows]


def get_type(code: str) -> Optional[dict]:
    with store.conn() as c:
        r = c.execute("SELECT * FROM leave_types WHERE code=?", (code,)).fetchone()
    return _type_row(r) if r else None


def create_type(body: TypeIn, actor: str) -> dict:
    if get_type(body.code):
        raise LeaveError(f"A leave type with code {body.code} already exists.")
    now = time.time()
    with store.conn() as c:
        c.execute("INSERT INTO leave_types(code, name, description, config, active, verified, sort, created_at, updated_at) VALUES (?,?,?,?,0,0,?,?,?)",
                  (body.code.upper(), body.name, body.description, body.config.model_dump_json(), body.sort, now, now))
    store.audit(actor, "leave_type_created", {"code": body.code.upper()})
    return get_type(body.code)


def update_type(code: str, body: TypeIn, revision: int, actor: str) -> dict:
    old = get_type(code)
    if not old:
        raise LeaveError("Unknown leave type.", 404)
    # Changing a rule withdraws the verification: someone must check it again.
    changed = old["config"] != body.config.model_dump() or old["name"] != body.name
    with store.conn() as c:
        cur = c.execute(
            "UPDATE leave_types SET name=?, description=?, config=?, sort=?, verified=CASE WHEN ? THEN 0 ELSE verified END, "
            "active=CASE WHEN ? THEN 0 ELSE active END, revision=revision+1, updated_at=? WHERE code=? AND revision=?",
            (body.name, body.description, body.config.model_dump_json(), body.sort, changed, changed, time.time(), code, revision))
        if cur.rowcount != 1:
            raise store.Conflict("This leave type was changed by someone else. Reload and try again.")
    store.audit(actor, "leave_type_changed", {"code": code, "before": old["config"], "after": body.config.model_dump()})
    return get_type(code)


def set_type_state(code: str, actor: str, active: Optional[bool] = None, verify: bool = False) -> dict:
    t = get_type(code)
    if not t:
        raise LeaveError("Unknown leave type.", 404)
    with store.conn() as c:
        if verify:
            c.execute("UPDATE leave_types SET verified=1, active=1, verified_by=?, verified_at=?, revision=revision+1, updated_at=? WHERE code=?",
                      (actor, time.time(), time.time(), code))
        if active is not None:
            if active and not (t["verified"] or verify):
                raise LeaveError("Check the rule and press “Verify & enable” first.")
            c.execute("UPDATE leave_types SET active=?, revision=revision+1, updated_at=? WHERE code=?", (1 if active else 0, time.time(), code))
    store.audit(actor, "leave_type_verified" if verify else ("leave_type_enabled" if active else "leave_type_disabled"), {"code": code})
    return get_type(code)


# ---------------------------------------------------------------- calendar: holidays, blackouts, working days


def parse_date(s: str) -> dt.date:
    try:
        return dt.date.fromisoformat(str(s)[:10])
    except ValueError:
        raise LeaveError(f"“{s}” is not a date (use YYYY-MM-DD).")


def holidays_between(a: dt.date, b: dt.date) -> dict[str, str]:
    with store.conn() as c:
        rows = c.execute("SELECT date, name FROM holidays WHERE date BETWEEN ? AND ?", (a.isoformat(), b.isoformat())).fetchall()
    return {r["date"]: r["name"] for r in rows}


def list_holidays(year: Optional[int] = None) -> list[dict]:
    with store.conn() as c:
        if year:
            rows = c.execute("SELECT * FROM holidays WHERE date LIKE ? ORDER BY date", (f"{year}-%",)).fetchall()
        else:
            rows = c.execute("SELECT * FROM holidays ORDER BY date").fetchall()
    return [dict(r) for r in rows]


def add_holiday(date: str, name: str, actor: str) -> None:
    d = parse_date(date)
    if not name.strip():
        raise LeaveError("Give the holiday a name.")
    with store.conn() as c:
        c.execute("INSERT INTO holidays(date, name, created_by, created_at) VALUES (?,?,?,?) ON CONFLICT(date) DO UPDATE SET name=excluded.name",
                  (d.isoformat(), name.strip()[:80], actor, time.time()))
    store.audit(actor, "holiday_saved", {"date": d.isoformat(), "name": name})


def delete_holiday(hid: int, actor: str) -> None:
    with store.conn() as c:
        c.execute("DELETE FROM holidays WHERE id=?", (hid,))
    store.audit(actor, "holiday_deleted", {"id": hid})


def list_blackouts() -> list[dict]:
    with store.conn() as c:
        rows = c.execute("SELECT * FROM leave_blackouts ORDER BY start").fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["types"] = json.loads(d["types"])
        out.append(d)
    return out


def add_blackout(start: str, end: str, name: str, mode: str, types: list[str], actor: str) -> None:
    a, b = parse_date(start), parse_date(end)
    if b < a:
        raise LeaveError("The end date is before the start date.")
    if mode not in ("warn", "block"):
        raise LeaveError("Mode must be warn or block.")
    with store.conn() as c:
        c.execute("INSERT INTO leave_blackouts(start, end, name, mode, types, created_by, created_at) VALUES (?,?,?,?,?,?,?)",
                  (a.isoformat(), b.isoformat(), name.strip()[:80] or "Restricted period", mode, json.dumps([t.upper() for t in types]), actor, time.time()))
    store.audit(actor, "leave_blackout_added", {"start": a.isoformat(), "end": b.isoformat(), "name": name, "mode": mode})


def delete_blackout(bid: int, actor: str) -> None:
    with store.conn() as c:
        c.execute("DELETE FROM leave_blackouts WHERE id=?", (bid,))
    store.audit(actor, "leave_blackout_deleted", {"id": bid})


def is_off_day(d: dt.date, st: LeaveSettings, hol: dict[str, str]) -> Optional[str]:
    """Why this date is not a working day, or None."""
    if d.isoformat() in hol:
        return hol[d.isoformat()]
    if d.weekday() in st.weekly_offs:
        return calendar.day_name[d.weekday()]
    if d.weekday() == 5 and st.off_saturdays and (d.day - 1) // 7 + 1 in st.off_saturdays:
        n = (d.day - 1) // 7 + 1
        return f"{n}{'st' if n == 1 else 'nd' if n == 2 else 'rd' if n == 3 else 'th'} Saturday"
    return None


def count_days(a: dt.date, b: dt.date, mode: str, half: str, st: LeaveSettings) -> tuple[float, list[dict]]:
    """Leave days between a and b (inclusive) under the type's counting rule, and the day-by-day breakdown."""
    hol = holidays_between(a, b)
    days = []
    d = a
    while d <= b:
        days.append({"date": d.isoformat(), "off": is_off_day(d, st, hol)})
        d += dt.timedelta(days=1)
    if mode == "calendar":
        for x in days:
            x["counted"] = True
    elif mode == "sandwich":
        work = [i for i, x in enumerate(days) if not x["off"]]
        lo, hi = (work[0], work[-1]) if work else (1, 0)
        for i, x in enumerate(days):
            x["counted"] = lo <= i <= hi
    else:
        for x in days:
            x["counted"] = not x["off"]
    n = float(sum(1 for x in days if x["counted"]))
    if half and n:
        n = 0.5
    return n, days


# ---------------------------------------------------------------- leave years


def year_key(d: dt.date, basis: str, st: LeaveSettings) -> str:
    if basis == "calendar":
        return f"CY{d.year}"
    start = 4 if basis == "financial" else st.academic_start_month
    y = d.year if d.month >= start else d.year - 1
    return f"{'FY' if basis == 'financial' else 'AY'}{y}-{str(y + 1)[2:]}"


def year_bounds(key: str, st: LeaveSettings) -> tuple[dt.date, dt.date]:
    if key.startswith("CY"):
        y = int(key[2:])
        return dt.date(y, 1, 1), dt.date(y, 12, 31)
    y = int(key[2:6])
    m = 4 if key.startswith("FY") else st.academic_start_month
    a = dt.date(y, m, 1)
    b = dt.date(y + 1, m, 1) - dt.timedelta(days=1)
    return a, b


def prev_year_key(key: str, st: LeaveSettings) -> str:
    a, _ = year_bounds(key, st)
    prefix = key[:2]
    basis = {"CY": "calendar", "AY": "academic", "FY": "financial"}[prefix]
    return year_key(a - dt.timedelta(days=1), basis, st)


# ---------------------------------------------------------------- ledger


def _ledger_sum(c, teacher: str, code: str, ykey: str) -> float:
    return float(c.execute("SELECT COALESCE(SUM(days),0) FROM leave_ledger WHERE teacher_key=? AND type_code=? AND year_key=?",
                           (teacher, code, ykey)).fetchone()[0])


def _ledger_add(c, teacher: str, code: str, ykey: str, kind: str, days: float, ref: str, reason: str = "", actor: str = None, app_id: int = None) -> bool:
    cur = c.execute("INSERT OR IGNORE INTO leave_ledger(teacher_key, type_code, year_key, ts, kind, days, app_id, ref, reason, actor) VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (teacher, code, ykey, time.time(), kind, round(days, 2), app_id, ref, reason, actor))
    return cur.rowcount == 1


def eligible(t: dict, cadre: str) -> bool:
    cad = [x.strip().lower() for x in t["config"]["cadres"] if x.strip()]
    return not cad or (cadre or "").strip().lower() in cad


def ensure_credits(c, teacher: str, cadre: str, t: dict, ykey: str, st: LeaveSettings, today: Optional[dt.date] = None,
                   upto: Optional[dt.date] = None) -> None:
    """Write the credits due for this leave year up to ``upto`` (default today; a leave date in the next year
    counts that year's credit in advance). Carry-forward and lapse wait until the old year has really ended.
    Safe to call any number of times: every row has a unique ref."""
    cfg = t["config"]
    code = t["code"]
    if not cfg["uses_balance"] or cfg["accrual"] in ("none",) or not eligible(t, cadre):
        return
    today = today or dt.date.today()
    upto = max(today, upto or today)
    a, b = year_bounds(ykey, st)
    if upto < a:
        return
    ended = today > year_bounds(prev_year_key(ykey, st), st)[1]
    # carry forward from the previous leave year (only if that year has an account)
    if cfg["carry_forward"]:
        pk = prev_year_key(ykey, st)
        has_prev = c.execute("SELECT 1 FROM leave_ledger WHERE teacher_key=? AND type_code=? AND year_key=? LIMIT 1", (teacher, code, pk)).fetchone()
        if has_prev and ended:
            ensure_credits(c, teacher, cadre, t, pk, st, today)
            left = max(0.0, _ledger_sum(c, teacher, code, pk))
            carry = min(left, cfg["max_carry_forward"])
            if carry:
                _ledger_add(c, teacher, code, ykey, "carry", carry, f"carry:{teacher}:{code}:{ykey}", f"Carried forward from {pk}")
                _ledger_add(c, teacher, code, pk, "carry_out", -carry, f"carryout:{teacher}:{code}:{pk}", f"Carried forward to {ykey}")
            lapse = left - carry
            if lapse > 0:
                _ledger_add(c, teacher, code, pk, "lapse", -lapse, f"lapse:{teacher}:{code}:{pk}", "Lapsed at the end of the leave year (above the carry-forward limit)")
    elif cfg["accrual"] != "manual":
        pk = prev_year_key(ykey, st)
        left = _ledger_sum(c, teacher, code, pk)
        if left > 0 and ended:
            _ledger_add(c, teacher, code, pk, "lapse", -left, f"lapse:{teacher}:{code}:{pk}", "Lapsed at the end of the leave year (no carry forward)")
    cap = cfg["max_accumulation"]

    def credit(days: float, ref: str, reason: str):
        if cap is not None:
            days = max(0.0, min(days, cap - _ledger_sum(c, teacher, code, ykey)))
        _ledger_add(c, teacher, code, ykey, "credit", days, ref, reason)

    if cfg["accrual"] == "yearly" and cfg["annual"]:
        credit(cfg["annual"], f"credit:{teacher}:{code}:{ykey}", f"Annual entitlement {ykey}")
    elif cfg["accrual"] == "monthly" and cfg["annual"]:
        m, y = a.month, a.year
        while dt.date(y, m, 1) <= min(upto, b):
            credit(cfg["annual"] / 12, f"accrual:{teacher}:{code}:{ykey}:{y}-{m:02d}", f"Monthly accrual {calendar.month_abbr[m]} {y}")
            m += 1
            if m > 12:
                m, y = 1, y + 1


def account(teacher: str, cadre: str, t: dict, ykey: str, st: LeaveSettings, today: Optional[dt.date] = None, upto: Optional[dt.date] = None, c=None) -> dict:
    if c is None:
        with store.conn() as c2:
            return account(teacher, cadre, t, ykey, st, today, upto, c2)
    today = today or dt.date.today()
    code = t["code"]
    ensure_credits(c, teacher, cadre, t, ykey, st, today, upto)
    rows = [dict(r) for r in c.execute("SELECT kind, days FROM leave_ledger WHERE teacher_key=? AND type_code=? AND year_key=?", (teacher, code, ykey)).fetchall()]
    apps = [dict(r) for r in c.execute("SELECT status, days, start FROM leave_apps WHERE teacher_key=? AND type_code=? AND year_key=? AND status IN ('pending','clarification','approved')",
                                       (teacher, code, ykey)).fetchall()]
    alloc = sum(r["days"] for r in rows if r["kind"] in ("credit", "accrual"))
    carried = sum(r["days"] for r in rows if r["kind"] in ("carry", "carry_out"))
    adjusted = sum(r["days"] for r in rows if r["kind"] == "adjust")
    used = -sum(r["days"] for r in rows if r["kind"] in ("debit", "reversal"))
    lapsed = -sum(r["days"] for r in rows if r["kind"] == "lapse")
    balance = sum(r["days"] for r in rows)
    pending = sum(a["days"] for a in apps if a["status"] in OPEN)
    upcoming = sum(a["days"] for a in apps if a["status"] == "approved" and a["start"] > today.isoformat())
    approved_total = sum(a["days"] for a in apps if a["status"] == "approved")
    cfg = t["config"]
    return {
        "code": code, "name": t["name"], "year": ykey, "uses_balance": cfg["uses_balance"], "paid": cfg["paid"],
        "allocated": round(alloc, 2), "carried": round(carried, 2), "adjusted": round(adjusted, 2), "used": round(used if cfg["uses_balance"] else approved_total, 2),
        "lapsed": round(lapsed, 2), "balance": round(balance, 2), "pending": round(pending, 2), "upcoming": round(upcoming, 2),
        "available": round(balance - pending, 2) if cfg["uses_balance"] else None, "eligible": eligible(t, cadre),
    }


def accounts_for(teacher: str, cadre: str, st: LeaveSettings, today: Optional[dt.date] = None, types: Optional[list[dict]] = None) -> list[dict]:
    today = today or dt.date.today()
    types = types if types is not None else list_types(active_only=True)
    with store.conn() as c:
        return [account(teacher, cadre, t, year_key(today, t["config"]["year_basis"], st), st, today, c=c) for t in types]


def adjust(teacher: str, cadre: str, code: str, ykey: str, days: float, reason: str, actor: str) -> None:
    if not reason or len(reason.strip()) < 5:
        raise LeaveError("A reason of at least 5 characters is required for a manual adjustment.")
    if not days:
        raise LeaveError("The adjustment cannot be zero.")
    t = get_type(code)
    if not t:
        raise LeaveError("Unknown leave type.", 404)
    st = get_settings()
    with store.conn() as c:
        ensure_credits(c, teacher, cadre, t, ykey, st, upto=year_bounds(ykey, st)[0])
        if days < 0 and not t["config"]["allow_negative"] and _ledger_sum(c, teacher, code, ykey) + days < 0:
            raise LeaveError("This adjustment would make the balance negative.")
        _ledger_add(c, teacher, code, ykey, "adjust", days, f"adjust:{teacher}:{code}:{ykey}:{time.time_ns()}", reason.strip()[:300], actor)
    store.audit(actor, "leave_balance_adjusted", {"teacher": teacher, "type": code, "year": ykey, "days": days, "reason": reason})


def ledger(teacher: str, code: Optional[str] = None) -> list[dict]:
    with store.conn() as c:
        if code:
            rows = c.execute("SELECT * FROM leave_ledger WHERE teacher_key=? AND type_code=? ORDER BY ts DESC, id DESC", (teacher, code)).fetchall()
        else:
            rows = c.execute("SELECT * FROM leave_ledger WHERE teacher_key=? ORDER BY ts DESC, id DESC", (teacher,)).fetchall()
    return [dict(r) for r in rows]


# ---------------------------------------------------------------- applications: checking


class AppIn(_B):
    type_code: str = Field(min_length=1, max_length=8)
    start: str
    end: str
    half: Literal["", "FN", "AN"] = ""
    reason: str = Field("", max_length=1000)
    contact: str = Field("", max_length=200)
    substitutes: dict[str, str] = Field(default_factory=dict)  # "date|period" -> teacher key


def _overlaps(c, teacher: str, a: dt.date, b: dt.date, half: str, skip: Optional[int] = None) -> list[dict]:
    rows = c.execute("SELECT id, type_code, start, end, half, status FROM leave_apps WHERE teacher_key=? AND status IN ('pending','clarification','approved') "
                     "AND start<=? AND end>=?", (teacher, b.isoformat(), a.isoformat())).fetchall()
    out = []
    for r in rows:
        if skip and r["id"] == skip:
            continue
        # two half days of the same date in different halves do not clash
        if half and r["half"] and r["start"] == r["end"] == a.isoformat() == b.isoformat() and r["half"] != half:
            continue
        out.append(dict(r))
    return out


def check(staff: dict, body: AppIn, attachments: int = 0, today: Optional[dt.date] = None, skip_app: Optional[int] = None) -> dict:
    """Everything the teacher sees before submitting: days, balance, policy problems and warnings."""
    today = today or dt.date.today()
    st = get_settings()
    t = get_type(body.type_code)
    errors: list[str] = []
    warnings: list[str] = []
    if not t:
        raise LeaveError("Unknown leave type.")
    cfg = t["config"]
    a, b = parse_date(body.start), parse_date(body.end)
    if b < a:
        raise LeaveError("The “To” date is before the “From” date.")
    if (b - a).days > 400:
        raise LeaveError("An application can cover at most 400 days.")
    if not t["active"]:
        errors.append(f"{t['name']} is not open for applications (the office has not verified this rule yet).")
    if not eligible(t, staff.get("cadre", "")):
        errors.append(f"{t['name']} is not available for {staff.get('cadre') or 'your category'}.")
    half = body.half
    if half:
        if not cfg["half_day"]:
            errors.append(f"Half-day {t['name']} is not allowed.")
        if a != b:
            errors.append("A half day must be a single date (From = To).")
    days, breakdown = count_days(a, b, cfg["count"], half, st)
    if days <= 0:
        errors.append("There is no working day in these dates (all are holidays or weekly offs).")
    ka, kb = year_key(a, cfg["year_basis"], st), year_key(b, cfg["year_basis"], st)
    if ka != kb:
        errors.append(f"The dates run across two leave years ({ka} and {kb}). Apply separately for each part.")
    if cfg["max_at_a_time"] and days > cfg["max_at_a_time"]:
        errors.append(f"At most {cfg['max_at_a_time']:g} day(s) of {t['name']} can be taken at a time; you asked for {days:g}.")
    notice = (a - today).days
    if notice < 0:
        if -notice > cfg["backdate_days"]:
            errors.append(f"{t['name']} cannot be applied for after the leave has started"
                          + (f" (allowed up to {cfg['backdate_days']} day(s) later)." if cfg["backdate_days"] else "."))
        else:
            warnings.append(f"Applied {-notice} day(s) after the leave started (allowed for {t['name']}).")
    elif notice < cfg["min_notice_days"]:
        errors.append(f"{t['name']} needs {cfg['min_notice_days']} day(s) notice; the leave starts in {notice} day(s).")
    need_doc = cfg["doc_after_days"] is not None and days > cfg["doc_after_days"]
    if need_doc and attachments == 0:
        errors.append(f"Attach a supporting document: {cfg['doc_label'] or 'supporting document'}.")
    if not body.reason.strip() or len(body.reason.strip()) < 5:
        errors.append("Write the reason for leave (at least 5 characters).")
    for bo in list_blackouts():
        if bo["start"] <= b.isoformat() and bo["end"] >= a.isoformat() and (not bo["types"] or t["code"].upper() in bo["types"]):
            msg = f"{bo['name']} ({bo['start']} to {bo['end']})"
            if bo["mode"] == "block":
                errors.append(f"Leave is not allowed during {msg}.")
            else:
                warnings.append(f"The dates fall in {msg}; the HOD will decide.")
    acct = None
    after = None
    with store.conn() as c:
        ov = _overlaps(c, staff["key"], a, b, half, skip_app)
    for o in ov:
        errors.append(f"You already have {o['type_code']} from {o['start']} to {o['end']} ({o['status']}).")
    if ka == kb:
        acct = account(staff["key"], staff.get("cadre", ""), t, ka, st, today, upto=a)
        if cfg["uses_balance"]:
            avail = acct["available"]
            if skip_app:  # a resubmitted application's own days are already in "pending"
                with store.conn() as c:
                    r = c.execute("SELECT days FROM leave_apps WHERE id=? AND status IN ('pending','clarification')", (skip_app,)).fetchone()
                avail += r["days"] if r else 0
            after = round(avail - days, 2)
            if after < 0 and not cfg["allow_negative"]:
                errors.append(f"Not enough {t['code']} balance: {avail:g} available, {days:g} asked.")
            elif after < 0:
                warnings.append(f"The {t['code']} balance will go negative ({after:g}).")
    if not cfg["paid"]:
        warnings.append(f"{t['name']} is unpaid (leave without pay).")
    return {
        "type": {"code": t["code"], "name": t["name"], "count": cfg["count"], "paid": cfg["paid"], "uses_balance": cfg["uses_balance"],
                 "chain": cfg["chain"], "doc_required": need_doc, "doc_label": cfg["doc_label"]},
        "days": days, "year": ka, "breakdown": breakdown, "account": acct, "after": after,
        "errors": errors, "warnings": warnings, "ok": not errors,
    }


# ---------------------------------------------------------------- applications: storage


def _app_row(r) -> dict:
    d = dict(r)
    for k in ("chain", "warnings", "impact"):
        d[k] = json.loads(d[k])
    d["paid"] = bool(d["paid"])
    chain = d["chain"]
    d["stage_name"] = chain[d["stage"]] if d["status"] in OPEN and d["stage"] < len(chain) else None
    return d


def get_app(app_id: int) -> Optional[dict]:
    with store.conn() as c:
        r = c.execute("SELECT * FROM leave_apps WHERE id=?", (app_id,)).fetchone()
    return _app_row(r) if r else None


def app_detail(app_id: int) -> dict:
    a = get_app(app_id)
    if not a:
        raise LeaveError("Leave application not found.", 404)
    with store.conn() as c:
        a["history"] = [dict(r) for r in c.execute("SELECT * FROM leave_actions WHERE app_id=? ORDER BY id", (app_id,)).fetchall()]
        a["files"] = [dict(r) for r in c.execute("SELECT id, kind, version, filename, mime, size, ref_no, superseded, note, created_by, created_at FROM leave_files WHERE app_id=? ORDER BY kind, version DESC, id", (app_id,)).fetchall()]
        a["substitutes"] = [dict(r) for r in c.execute("SELECT * FROM leave_subs WHERE app_id=? ORDER BY date, period", (app_id,)).fetchall()]
    return a


def list_apps(teacher: Optional[str] = None, status: Optional[list[str]] = None, departments: Optional[list[str]] = None,
              type_code: Optional[str] = None, start: Optional[str] = None, end: Optional[str] = None, q: str = "", limit: int = 2000) -> list[dict]:
    sql, args = ["SELECT * FROM leave_apps WHERE 1=1"], []
    if teacher:
        sql.append("AND teacher_key=?")
        args.append(teacher)
    if status:
        sql.append(f"AND status IN ({','.join('?' * len(status))})")
        args += status
    if departments:
        sql.append(f"AND department IN ({','.join('?' * len(departments))})")
        args += departments
    if type_code:
        sql.append("AND type_code=?")
        args.append(type_code)
    if start:
        sql.append("AND end>=?")
        args.append(start)
    if end:
        sql.append("AND start<=?")
        args.append(end)
    if q:
        sql.append("AND (teacher_name LIKE ? OR reason LIKE ? OR ref_no LIKE ? OR teacher_key LIKE ?)")
        args += [f"%{q}%"] * 4
    sql.append("ORDER BY start DESC, id DESC LIMIT ?")
    args.append(limit)
    with store.conn() as c:
        rows = c.execute(" ".join(sql), args).fetchall()
    return [_app_row(r) for r in rows]


def _action(c, app_id: int, actor: str, role: str, action: str, stage: str = "", comment: str = "") -> None:
    c.execute("INSERT INTO leave_actions(app_id, ts, actor, actor_role, stage, action, comment) VALUES (?,?,?,?,?,?,?)",
              (app_id, time.time(), actor, role, stage, action, comment[:1000]))


def create_app(staff: dict, body: AppIn, actor: dict, impact: list[dict], checked: dict) -> int:
    if not checked["ok"]:
        raise LeaveError(" ".join(checked["errors"]))
    t = get_type(body.type_code)
    now = time.time()
    a, b = parse_date(body.start), parse_date(body.end)
    with store.conn() as c:
        # re-check overlap inside the write lock (two quick taps on Submit must not make two applications)
        if _overlaps(c, staff["key"], a, b, body.half):
            raise LeaveError("You already have a leave application for these dates.")
        cur = c.execute(
            "INSERT INTO leave_apps(teacher_key, teacher_name, designation, cadre, department, emp_id, type_code, type_name, start, end, half, days, year_key, "
            "reason, contact, status, stage, chain, paid, warnings, impact, created_by, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (staff["key"], staff["name"], staff.get("designation", ""), staff.get("cadre", ""), staff.get("department", ""), staff.get("emp_id", ""),
             t["code"], t["name"], a.isoformat(), b.isoformat(), body.half, checked["days"], checked["year"], body.reason.strip(), body.contact.strip(),
             "pending", 0, json.dumps(t["config"]["chain"]), 1 if t["config"]["paid"] else 0, json.dumps(checked["warnings"]), json.dumps(impact),
             actor["username"], now, now))
        app_id = cur.lastrowid
        on_behalf = actor.get("role") != "faculty"
        _action(c, app_id, actor["username"], actor["role"], "submitted", "", "Entered by the office on behalf of the teacher" if on_behalf else "")
        _save_subs(c, app_id, impact, body.substitutes, actor["username"])
    return app_id


def _save_subs(c, app_id: int, impact: list[dict], chosen: dict[str, str], actor: str) -> None:
    names = {}
    for i in impact:
        for f in i.get("free", []):
            names[f["key"]] = f["name"]
    for i in impact:
        k = f"{i['date']}|{i['period']}"
        sub = chosen.get(k) or None
        c.execute("INSERT INTO leave_subs(app_id, date, period, duration, label, sections, substitute_key, substitute_name, status, set_by, ts) "
                  "VALUES (?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(app_id, date, period) DO UPDATE SET substitute_key=excluded.substitute_key, "
                  "substitute_name=excluded.substitute_name, set_by=excluded.set_by, ts=excluded.ts",
                  (app_id, i["date"], i["period"], i.get("duration", 1), i.get("label", ""), i.get("sections_text", ""), sub, names.get(sub, sub),
                   "proposed", actor, time.time()))


def set_substitute(app_id: int, date: str, period: int, key: Optional[str], name: Optional[str], actor: str, confirm: bool = False) -> None:
    with store.conn() as c:
        cur = c.execute("UPDATE leave_subs SET substitute_key=?, substitute_name=?, status=?, set_by=?, ts=? WHERE app_id=? AND date=? AND period=?",
                        (key or None, name or None, "confirmed" if confirm and key else "proposed", actor, time.time(), app_id, date, period))
        if cur.rowcount != 1:
            raise LeaveError("That class is not part of this leave.", 404)
        _action(c, app_id, actor, "", "substitute", "", f"{date} P{period + 1}: {name or 'no substitute'}")


def add_file(app_id: int, kind: str, filename: str, content: bytes, mime: str, actor: str, ref_no: Optional[str] = None, note: str = "") -> int:
    folder = store.DATA_DIR / "leave_files" / str(app_id)
    folder.mkdir(parents=True, exist_ok=True)
    sha = hashlib.sha256(content).hexdigest()
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", filename)[-80:] or "file"
    with store.conn() as c:
        ver = 1
        if kind == "sanction":
            ver = (c.execute("SELECT COALESCE(MAX(version),0) FROM leave_files WHERE app_id=? AND kind='sanction'", (app_id,)).fetchone()[0] or 0) + 1
            c.execute("UPDATE leave_files SET superseded=1 WHERE app_id=? AND kind='sanction'", (app_id,))
        stored = f"{kind}_{ver}_{int(time.time() * 1000)}_{safe}"
        (folder / stored).write_bytes(content)
        cur = c.execute("INSERT INTO leave_files(app_id, kind, version, filename, stored, mime, size, sha256, ref_no, note, created_by, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                        (app_id, kind, ver, filename[:120], f"{app_id}/{stored}", mime, len(content), sha, ref_no, note[:300], actor, time.time()))
        return cur.lastrowid


def get_file(fid: int) -> Optional[dict]:
    with store.conn() as c:
        r = c.execute("SELECT * FROM leave_files WHERE id=?", (fid,)).fetchone()
    return dict(r) if r else None


def file_bytes(f: dict) -> bytes:
    p = (store.DATA_DIR / "leave_files" / f["stored"]).resolve()
    base = (store.DATA_DIR / "leave_files").resolve()
    if base not in p.parents:
        raise LeaveError("Bad file reference.", 400)
    return p.read_bytes()


def next_ref(prefix: str, year: int) -> str:
    key = f"{prefix}/{year}"
    with store.conn() as c:
        c.execute("INSERT INTO leave_counters(key, n) VALUES (?, 1) ON CONFLICT(key) DO UPDATE SET n=n+1", (key,))
        n = c.execute("SELECT n FROM leave_counters WHERE key=?", (key,)).fetchone()[0]
    return f"{prefix}/{year}/{n:04d}"


# ---------------------------------------------------------------- workflow


def can_act(app: dict, user: dict) -> bool:
    if app["status"] != "pending" or app["stage_name"] is None:
        return False
    if user["role"] not in STAGE_ROLES[app["stage_name"]]:
        return False
    return in_scope(app, user)


def user_departments(user: dict) -> list[str]:
    try:
        return [d for d in json.loads(user.get("departments") or "[]") if d]
    except ValueError:
        return []


def in_scope(app: dict, user: dict) -> bool:
    """HODs see their own departments only (no departments set = every department)."""
    if user["role"] in ("superadmin", "principal"):
        return True
    deps = user_departments(user)
    return not deps or app["department"] in deps or not app["department"]


def _guarded_update(c, app: dict, **fields) -> None:
    sets = ", ".join(f"{k}=?" for k in fields)
    cur = c.execute(f"UPDATE leave_apps SET {sets}, revision=revision+1, updated_at=? WHERE id=? AND revision=?",
                    (*fields.values(), time.time(), app["id"], app["revision"]))
    if cur.rowcount != 1:
        raise store.Conflict("This application was changed by someone else a moment ago. Reload it.")


def approve(app_id: int, revision: int, user: dict, comment: str = "") -> dict:
    """Approve the current stage. The last stage deducts the balance in the same transaction.
    Returns {"final": bool, "app": ...}."""
    app = get_app(app_id)
    if not app:
        raise LeaveError("Leave application not found.", 404)
    if app["revision"] != revision:
        raise store.Conflict("This application was changed by someone else a moment ago. Reload it.")
    if not can_act(app, user):
        raise LeaveError("You cannot approve this application at its present stage.", 403)
    stage = app["stage_name"]
    final = app["stage"] + 1 >= len(app["chain"])
    st = get_settings()
    t = get_type(app["type_code"])
    with store.conn() as c:
        if not final:
            _guarded_update(c, app, stage=app["stage"] + 1)
            _action(c, app_id, user["username"], user["role"], "approved_stage", stage, comment)
        else:
            _guarded_update(c, app, status="approved", decided_at=time.time())
            if t and t["config"]["uses_balance"]:
                ensure_credits(c, app["teacher_key"], app["cadre"], t, app["year_key"], st, upto=parse_date(app["start"]))
                bal = _ledger_sum(c, app["teacher_key"], app["type_code"], app["year_key"])
                if bal - app["days"] < 0 and not t["config"]["allow_negative"]:
                    raise LeaveError(f"Not enough {app['type_code']} balance any more ({bal:g} left, {app['days']:g} asked). Reject or ask the teacher to change the leave type.")
                if not _ledger_add(c, app["teacher_key"], app["type_code"], app["year_key"], "debit", -app["days"], f"debit:app:{app_id}",
                                   f"Leave {app['start']} to {app['end']}", user["username"], app_id):
                    raise LeaveError("This leave was already deducted.", 409)
            _action(c, app_id, user["username"], user["role"], "approved", stage, comment)
            c.execute("UPDATE leave_subs SET status='confirmed' WHERE app_id=? AND substitute_key IS NOT NULL", (app_id,))
    store.audit(user["username"], "leave_approved" if final else "leave_stage_approved", {"app": app_id, "stage": stage})
    return {"final": final, "app": get_app(app_id)}


def reject(app_id: int, revision: int, user: dict, reason: str) -> dict:
    if not reason or len(reason.strip()) < 5:
        raise LeaveError("Give the reason for rejection (at least 5 characters).")
    app = get_app(app_id)
    if not app:
        raise LeaveError("Leave application not found.", 404)
    if app["revision"] != revision:
        raise store.Conflict("This application was changed by someone else a moment ago. Reload it.")
    if not can_act(app, user):
        raise LeaveError("You cannot reject this application at its present stage.", 403)
    with store.conn() as c:
        _guarded_update(c, app, status="rejected", decided_at=time.time())
        _action(c, app_id, user["username"], user["role"], "rejected", app["stage_name"], reason.strip())
    store.audit(user["username"], "leave_rejected", {"app": app_id})
    return get_app(app_id)


def clarify(app_id: int, revision: int, user: dict, question: str) -> dict:
    if not question or len(question.strip()) < 5:
        raise LeaveError("Write what the teacher should clarify (at least 5 characters).")
    app = get_app(app_id)
    if not app:
        raise LeaveError("Leave application not found.", 404)
    if app["revision"] != revision:
        raise store.Conflict("This application was changed by someone else a moment ago. Reload it.")
    if not can_act(app, user):
        raise LeaveError("You cannot return this application at its present stage.", 403)
    with store.conn() as c:
        _guarded_update(c, app, status="clarification")
        _action(c, app_id, user["username"], user["role"], "clarification", app["stage_name"], question.strip())
    store.audit(user["username"], "leave_clarification_requested", {"app": app_id})
    return get_app(app_id)


def resubmit(app_id: int, revision: int, staff: dict, body: AppIn, user: dict, impact: list[dict], checked: dict) -> dict:
    app = get_app(app_id)
    if not app or app["teacher_key"].lower() != staff["key"].lower():
        raise LeaveError("Leave application not found.", 404)
    if app["status"] != "clarification":
        raise LeaveError("Only an application returned for clarification can be corrected.")
    if app["revision"] != revision:
        raise store.Conflict("This application was changed a moment ago. Reload it.")
    if not checked["ok"]:
        raise LeaveError(" ".join(checked["errors"]))
    t = get_type(body.type_code)
    with store.conn() as c:
        # the approval goes back to the stage that asked the question
        _guarded_update(c, app, status="pending", type_code=t["code"], type_name=t["name"], start=body.start, end=body.end, half=body.half,
                        days=checked["days"], year_key=checked["year"], reason=body.reason.strip(), contact=body.contact.strip(),
                        chain=json.dumps(t["config"]["chain"]), stage=min(app["stage"], len(t["config"]["chain"]) - 1),
                        paid=1 if t["config"]["paid"] else 0, warnings=json.dumps(checked["warnings"]), impact=json.dumps(impact))
        c.execute("DELETE FROM leave_subs WHERE app_id=?", (app_id,))
        _save_subs(c, app_id, impact, body.substitutes, user["username"])
        _action(c, app_id, user["username"], user["role"], "resubmitted", "", body.reason.strip()[:200])
    store.audit(user["username"], "leave_resubmitted", {"app": app_id})
    return get_app(app_id)


def withdraw(app_id: int, user: dict, staff_key: Optional[str]) -> dict:
    app = get_app(app_id)
    if not app or (staff_key and app["teacher_key"].lower() != staff_key.lower()):
        raise LeaveError("Leave application not found.", 404)
    if app["status"] not in OPEN:
        raise LeaveError("Only a pending application can be withdrawn. Ask the HOD to cancel an approved leave.")
    with store.conn() as c:
        _guarded_update(c, app, status="withdrawn", decided_at=time.time())
        _action(c, app_id, user["username"], user["role"], "withdrawn")
    store.audit(user["username"], "leave_withdrawn", {"app": app_id})
    return get_app(app_id)


def cancel_approved(app_id: int, revision: int, user: dict, reason: str) -> dict:
    """Cancel an approved leave and give the days back (one reversal, never twice)."""
    if not reason or len(reason.strip()) < 5:
        raise LeaveError("Give the reason for cancellation (at least 5 characters).")
    app = get_app(app_id)
    if not app:
        raise LeaveError("Leave application not found.", 404)
    if app["status"] != "approved":
        raise LeaveError("Only an approved leave can be cancelled.")
    if app["revision"] != revision:
        raise store.Conflict("This application was changed a moment ago. Reload it.")
    with store.conn() as c:
        _guarded_update(c, app, status="cancelled", decided_at=time.time())
        debit = c.execute("SELECT days FROM leave_ledger WHERE ref=?", (f"debit:app:{app_id}",)).fetchone()
        if debit:
            _ledger_add(c, app["teacher_key"], app["type_code"], app["year_key"], "reversal", -debit["days"], f"reversal:app:{app_id}",
                        f"Cancelled: {reason.strip()[:200]}", user["username"], app_id)
        _action(c, app_id, user["username"], user["role"], "cancelled", "", reason.strip())
    store.audit(user["username"], "leave_cancelled", {"app": app_id, "reason": reason})
    return get_app(app_id)


def set_ref(app_id: int, ref: str) -> None:
    with store.conn() as c:
        c.execute("UPDATE leave_apps SET ref_no=? WHERE id=? AND ref_no IS NULL", (ref, app_id))


def log_document(app_id: int, actor: str, role: str, note: str) -> None:
    with store.conn() as c:
        _action(c, app_id, actor, role, "document", "", note)


# ---------------------------------------------------------------- notifications


def notify(user_ids: list[int], title: str, body: str = "", link: str = "") -> None:
    now = time.time()
    with store.conn() as c:
        for uid in set(user_ids):
            c.execute("INSERT INTO notifications(user_id, ts, title, body, link) VALUES (?,?,?,?,?)", (uid, now, title[:200], body[:500], link[:200]))


def list_notifications(uid: int, limit: int = 40) -> dict:
    with store.conn() as c:
        rows = c.execute("SELECT * FROM notifications WHERE user_id=? ORDER BY id DESC LIMIT ?", (uid, limit)).fetchall()
        unread = c.execute("SELECT COUNT(*) FROM notifications WHERE user_id=? AND read=0", (uid,)).fetchone()[0]
    return {"items": [dict(r) for r in rows], "unread": unread}


def mark_read(uid: int, nid: Optional[int] = None) -> None:
    with store.conn() as c:
        if nid:
            c.execute("UPDATE notifications SET read=1 WHERE user_id=? AND id=?", (uid, nid))
        else:
            c.execute("UPDATE notifications SET read=1 WHERE user_id=?", (uid,))


def approvers_for(app: dict) -> list[int]:
    """Accounts that must act on the application's current stage."""
    stage = app.get("stage_name")
    if not stage:
        return []
    out = []
    for u in store.list_users_full():
        if u["role"] not in STAGE_ROLES[stage] or u["role"] == "superadmin" and stage == "hod":
            continue
        if stage == "hod":
            deps = user_departments(u)
            if deps and app["department"] and app["department"] not in deps:
                continue
        out.append(u["id"])
    if not out:  # nobody holds the role: the super admin gets it
        out = [u["id"] for u in store.list_users_full() if u["role"] == "superadmin"]
    return out


def teacher_user_ids(teacher_key: str) -> list[int]:
    k = (teacher_key or "").lower()
    return [u["id"] for u in store.list_users_full() if u["role"] == "faculty" and (u.get("teacher") or "").lower() == k]


def on_leave(date: str) -> list[dict]:
    """Approved leave on a date (for substitutes and the calendar)."""
    with store.conn() as c:
        rows = c.execute("SELECT teacher_key, teacher_name, half, type_code FROM leave_apps WHERE status='approved' AND start<=? AND end>=?", (date, date)).fetchall()
    return [dict(r) for r in rows]

