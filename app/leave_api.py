"""HTTP API of the leave module. ``build_router`` is called by main.py with the shared helpers."""
from __future__ import annotations

import calendar
import datetime as dt
import functools
import threading
from contextlib import contextmanager
import io
import json
import re
from types import SimpleNamespace
from collections import defaultdict
from typing import Callable, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field, ValidationError

from . import cie, cover, desk, keep, mailer
from . import leave as L
from . import store
from .substitute import Engine, Taken

LEAVE_STAFF = ("admin", "superadmin", "principal")
CONFIG_ROLES = ("admin", "superadmin")
MAX_FILE = 5 * 1024 * 1024
MAX_FILES = 5


def _sniff(content: bytes, name: str) -> str:
    if content.startswith(b"%PDF"):
        return "application/pdf"
    if content.startswith(b"\x89PNG"):
        return "image/png"
    if content[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    raise L.LeaveError(f"“{name}” is not a PDF, JPG or PNG file.")


class Helpers:
    """Functions from main.py (kept here to avoid a circular import)."""

    def __init__(self, load_term: Callable, load_tt: Callable, tt_flats: Callable, current_user: Callable):
        self.load_term, self.load_tt, self.tt_flats, self.current_user = load_term, load_tt, tt_flats, current_user


class Decision(BaseModel):
    revision: int
    comment: str = Field("", max_length=1000)


class ReadIn(BaseModel):
    id: Optional[int] = None


class EmailIn(BaseModel):
    email: str = Field("", max_length=120)


class MailTest(BaseModel):
    to: str


class SubIn(BaseModel):
    date: str
    period: int
    key: Optional[str] = None


class CoverItem(BaseModel):
    date: str
    period: int
    key: str = Field(min_length=1, max_length=80)


class CoverAsk(BaseModel):
    start: str
    end: str
    half: str = ""
    items: list[CoverItem] = Field(min_length=1, max_length=120)
    message: str = Field("", max_length=300)
    app_id: Optional[int] = None  # correcting an application that was sent back


class CoverAnswer(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=120)
    accept: bool
    note: str = Field("", max_length=300)


class AdjustIn(BaseModel):
    type_code: str
    year: Optional[str] = None
    days: float = Field(ge=-400, le=400)
    reason: str = Field(min_length=5, max_length=300)


class HolidayIn(BaseModel):
    date: str
    name: str = Field(min_length=1, max_length=80)


class HolidayBulk(BaseModel):
    text: str = Field(max_length=20000)


class BlackoutIn(BaseModel):
    start: str
    end: str
    name: str = Field(min_length=1, max_length=80)
    mode: str = "warn"
    types: list[str] = Field(default_factory=list)


class TypeSaveIn(L.TypeIn):
    revision: int = 0


class DeptIn(BaseModel):
    departments: list[str] = Field(default_factory=list)


class ReviseIn(BaseModel):
    revision: int
    start: str
    end: str
    half: str = ""
    comment: str = Field(min_length=5, max_length=500)


class RegenIn(BaseModel):
    note: str = Field(min_length=5, max_length=300)


def build_router(H: Helpers) -> APIRouter:
    r = APIRouter()
    current_user = H.current_user

    def staff_only(user: dict = Depends(current_user)) -> dict:
        if user["role"] not in LEAVE_STAFF:
            raise HTTPException(403, "Leave management is open to the HOD, the principal and the super admin.")
        return user

    def config_only(user: dict = Depends(current_user)) -> dict:
        if user["role"] not in CONFIG_ROLES:
            raise HTTPException(403, "Only the HOD (admin) or the super admin can change leave rules.")
        return user

    def wrap(fn):
        try:
            return fn()
        except L.LeaveError as e:
            raise HTTPException(e.status, str(e))

    # ------------------------------------------------------------ directory and timetable

    _tl = threading.local()

    @contextmanager
    def scope():
        """Inside a scope the (slow) lookups of terms, timetables and engines are remembered. They are kept for the next requests too, until a
        term, a timetable or an examination changes (keep.py): nobody may change what they return."""
        _tl.depth = getattr(_tl, "depth", 0) + 1
        try:
            if _tl.depth == 1:
                _tl.memo = keep.current()
            yield
        finally:
            _tl.depth -= 1
            if _tl.depth == 0:
                _tl.memo = {}

    allot_lock = threading.RLock()  # one arrangement at a time: "who is free" and the saving of it must not interleave with another approval

    def locked(fn):
        @functools.wraps(fn)
        def g(*a, **k):
            with allot_lock:
                return fn(*a, **k)
        return g

    def scoped(fn):
        @functools.wraps(fn)
        def g(*a, **k):
            with scope():
                return fn(*a, **k)
        return g

    def memo(fn):
        @functools.wraps(fn)
        def g(*a):
            if getattr(_tl, "depth", 0) == 0:
                with scope():
                    return g(*a)
            k = (fn.__name__,) + a
            return keep.once(_tl.memo, k, lambda: fn(*a))
        return g

    def lt(term_id: int):
        return _lt(term_id)

    @memo
    def _lt(term_id: int):
        return H.load_term(term_id)

    @memo
    def all_terms() -> list[dict]:
        """Terms with a usable timetable first, then newest created first. (Not 'last edited': editing an old term must not change anything.)"""
        ts = store.list_terms()
        return sorted(ts, key=lambda t: (0 if pick_tt(t["id"]) else 1, -t["id"]))

    @memo
    def directory() -> dict[str, dict]:
        out: dict[str, dict] = {}
        for t in all_terms():
            try:
                term, data = lt(t["id"])
            except HTTPException:
                continue
            for x in data.teachers:
                key = (x.short or x.name).strip()
                if key.lower() in out:
                    continue
                out[key.lower()] = {"key": key, "name": x.name, "designation": x.designation or x.cadre, "cadre": x.cadre,
                                    "department": (x.department or data.settings.department or "").strip(), "emp_id": x.emp_id,
                                    "email": (x.email or "").strip(), "term_id": t["id"], "teacher_id": x.id}
        return out

    def staff_of(key: str) -> dict:
        s = directory().get((key or "").lower())
        if not s:
            raise HTTPException(404, "This faculty member is not in any term. Add them on the Faculty page first.")
        return s

    @memo
    def pick_tt(term_id: int) -> Optional[dict]:
        return store.in_force(store.list_timetables(term_id))

    # ------------------------------------------------------------ substitutes: engine, slots, automatic allotment

    def tests_of(term_id: int, data) -> list[dict]:
        tests = []
        for row in store.list_tests(term_id):
            try:
                plan = cie.TestPlan.model_validate(row["plan"])
                tests.append({"name": row["name"], "plan": plan, "view": cie.build(data, plan)})
            except Exception:  # a damaged test must not stop a leave
                continue
        return tests

    def day3(data, day_idx: int) -> str:
        return data.settings.days[day_idx].strip().lower()[:3]

    def ext_for(term_id: int, data) -> dict:
        """What the people of this term also do in OTHER terms' Final timetables (shared faculty): classes and exam duties by teacher key."""
        mine = {(t.short or t.name).strip().lower() for t in data.teachers}
        ext = {"busy": defaultdict(list), "exam": defaultdict(list), "classes": defaultdict(list),
               "ok": lambda key, other_term, iso: any(o["term_id"] == other_term for o in terms_on(term_options(key), iso))}
        week = [dt.date(2001, 1, 1) + dt.timedelta(days=i) for i in range(7)]
        for t in store.list_terms():
            if t["id"] == term_id:
                continue
            try:
                _, d2 = lt(t["id"])
            except HTTPException:
                continue
            shared = {(x.short or x.name).strip().lower(): x.id for x in d2.teachers if (x.short or x.name).strip().lower() in mine}
            pick = pick_tt(t["id"])
            if not shared or not pick:
                continue
            try:
                flats2, _, _ = H.tt_flats(d2, H.load_tt(pick["id"]))
            except Exception:
                continue
            e2 = Engine(d2, flats2, tests_of(t["id"], d2))
            for key, tid2 in shared.items():
                for sl in e2.slots(tid2, week):
                    d3 = dt.date.fromisoformat(sl.date).strftime("%a").lower()
                    if sl.kind != "class":
                        continue
                    ext["busy"][(key, d3)].append((sl.start, sl.end, t["id"]))
                    ext["classes"][key].append({"term": t["id"], "day3": d3, "period": 20 + sl.period, "duration": sl.duration, "start": sl.start, "end": sl.end, "label": sl.label,
                                                "periods_text": sl.periods_text, "time": sl.time, "sections_text": sl.sections_text, "rooms_text": sl.rooms_text, "lab": sl.lab})
                for (tt_, iso), ivs in e2.exam_iv.items():
                    if tt_ == tid2:
                        ext["exam"][(key, iso)].extend(ivs)
        return ext

    @memo
    def engine_in(term_id: int) -> tuple[Optional[Engine], Optional[str]]:
        """The allotment engine of a term (its Final / published timetable + every CIE test + what shared faculty do elsewhere)."""
        try:
            _, data = lt(term_id)
        except HTTPException:
            return None, None
        pick = pick_tt(term_id)
        if not pick:
            return None, None
        flats, _, _ = H.tt_flats(data, H.load_tt(pick["id"]))
        return Engine(data, flats, tests_of(term_id, data), ext_for(term_id, data)), pick["name"]

    @memo
    def term_options(key: str) -> list[dict]:
        """Terms that contain this teacher and have a timetable: newest first, with the dates they are in force."""
        out = []
        for t in all_terms():
            if not pick_tt(t["id"]):
                continue
            try:
                _, data = lt(t["id"])
            except HTTPException:
                continue
            x = next((x for x in data.teachers if (x.short or x.name).strip().lower() == key.lower()), None)
            if x:
                out.append({"term_id": t["id"], "teacher_id": x.id, "from": t.get("effective_from"), "to": t.get("effective_to"),
                            "dept": (data.settings.department or "").strip().lower()})
        return out

    def terms_on(opts: list[dict], iso: str) -> list[dict]:
        """The terms in force on a date. Terms whose dates cover it; else the undated terms - the newest one of each department (a department's
        old and new semester must not both count; two departments' terms do). Fallback: the newest term."""
        dated = [o for o in opts if (o["from"] or o["to"]) and (not o["from"] or o["from"] <= iso) and (not o["to"] or iso <= o["to"])]
        if dated:
            return dated
        seen, out = set(), []
        for o in opts:
            if not (o["from"] or o["to"]) and o["dept"] not in seen:
                seen.add(o["dept"])
                out.append(o)
        return out  # every term has dates and none covers this day (vacation): no classes

    def slots_for(key: str, dates: list[dt.date], half: str):
        """Every class / exam duty of the teacher on these dates, from every term in force (shared faculty teach in two departments).
        Returns ([(slot, engine, term option)], whether any timetable is in force)."""
        opts = term_options(key)
        by_term: dict[int, tuple[dict, list]] = {}
        for d in dates:
            for o in terms_on(opts, d.isoformat()):
                by_term.setdefault(o["term_id"], (o, []))[1].append(d)
        out = []
        for idx, (tid, (o, ds)) in enumerate(sorted(by_term.items())):
            eng = engine_in(tid)[0]
            if not eng:
                continue
            for sl in eng.slots(o["teacher_id"], ds, half, with_ext=False):
                if idx and sl.kind == "class":
                    sl.period += 20 * idx  # keep (date, period) unique when two terms are in force
                sl.absent = o["teacher_id"]
                out.append((sl, eng, o))
        out.sort(key=lambda x: (x[0].date, x[0].start, x[0].kind))
        return out, bool(opts)

    def engine_for(staff: dict) -> tuple[Optional[Engine], Optional[str]]:
        return engine_in(staff["term_id"])

    def work_dates(a: dt.date, b: dt.date) -> list[dt.date]:
        lst = L.get_settings()
        hol = L.holidays_between(a, b)
        out, d = [], a
        while d <= b:
            if not L.is_off_day(d, lst, hol):
                out.append(d)
            d += dt.timedelta(days=1)
        return out

    def away_map(dates: list[dt.date]) -> dict[str, dict[str, list[str]]]:
        out: dict[str, dict[str, list[str]]] = {}
        for d in dates:
            m: dict[str, list[str]] = defaultdict(list)
            for x in L.on_leave(d.isoformat()):
                m[x["teacher_key"].lower()].append(x["half"] or "")
            out[d.isoformat()] = m
        return out

    def taken_from(c, eng: Engine, app_id=None, app_open: bool = False, skip: Optional[tuple[str, int]] = None, own: Optional[tuple[str, str, int]] = None) -> Taken:
        """Everything already promised: substitutions of approved leaves (not the applications being decided),
        plus, for an application not yet approved, its own other choices."""
        rows = L.taken_rows(c, exclude_app=app_id)
        if app_id is not None and app_open and isinstance(app_id, int):
            rows += [r for r in L.subs_rows(c, app_id) if r["substitute_key"]]
        tk = Taken()
        for r in rows:
            if skip and (r["date"], r["period"]) == skip and r["app_id"] == app_id:
                continue
            a, b = eng.slot_span(r["period"], r["duration"], r["kind"], r["start_min"], r["end_min"])
            tk.add(r["substitute_key"], r["date"], a, b, r["duration"] or 1)
        # a colleague who has agreed to take a class is as good as busy (``own``: the very class that is being asked about)
        for r in cover.promises(app_id):
            if own and (r["asker_key"].lower(), r["date"], r["start_min"]) == own:
                continue
            tk.add(r["colleague_key"], r["date"], r["start_min"], r["end_min"], r["duration"] or 1)
        for key, date, a, b in desk.away_rows():  # a short permission: away at that time, but no extra class
            tk.add(key, date, a, b, 0)
        return tk

    def slot_dict(sl, free: list[dict]) -> dict:
        return {"date": sl.date, "day": sl.day, "period": sl.period, "duration": sl.duration, "periods_text": sl.periods_text, "time": sl.time,
                "label": sl.label, "sections_text": sl.sections_text, "rooms_text": sl.rooms_text, "kind": sl.kind, "start": sl.start, "end": sl.end,
                "lab": sl.lab, "free": free}

    @scoped
    @scoped
    def impact(staff: dict, a: dt.date, b: dt.date, half: str, app_id: Optional[int] = None) -> tuple[list[dict], Optional[str]]:
        """Classes and exam duties of the teacher on the leave dates, each with the free colleagues ranked best first."""
        dates = work_dates(a, b)
        away = away_map(dates)
        out, ttname = [], None
        sl_all, _ = slots_for(staff["key"], dates, half)
        for sl, eng, o in sl_all:
            if ttname is None:
                pk = pick_tt(o["term_id"])
                ttname = pk["name"] if pk else None
            with store.conn() as c:
                taken = taken_from(c, eng, app_id)
            cands = eng.candidates(sl, o["teacher_id"], away, taken, limit=10)
            out.append(slot_dict(sl, [{"key": x["key"], "name": x["name"], "load": x["load"], "basis": x["basis"], "overload": x["overload"]} for x in cands]))
        return out, ttname

    def slot_text(sl, row: Optional[dict] = None) -> str:
        return f"{dt.date.fromisoformat(sl.date).strftime('%d-%m-%Y')} {sl.day} {sl.periods_text} ({sl.time}) - {sl.label}" + (f" - {sl.sections_text}" if sl.sections_text else "") \
            + (f" - {sl.rooms_text}" if sl.rooms_text else "")

    class Plan:
        """One leave application prepared for allotment: its slots (possibly from several terms) and the engines that made them."""

        def __init__(self, app: dict):
            self.app = app
            self.slots: list = []
            self.engines: dict[int, Engine] = {}
            self.eng_of: dict[str, Engine] = {}
            staff = directory().get(app["teacher_key"].lower())
            self.ok = bool(staff)
            self.note = "" if staff else "The teacher is not in any term."
            self.ttname = None
            self.has_tt = False
            if not staff:
                return
            dates = work_dates(L.parse_date(app["start"]), L.parse_date(app["end"]))
            a0, b0 = L.parse_date(app["start"]), L.parse_date(app["end"])
            allv, has = slots_for(staff["key"], [a0 + dt.timedelta(days=i) for i in range((b0 - a0).days + 1)], app["half"])
            self.has_tt = has
            if not has:
                self.note = "There is no Final or published timetable, so there is nothing to arrange."
            wd = {x.isoformat() for x in dates}
            # what was done on days already past stays as it was (a first arrangement of a backdated leave is still made)
            today = dt.date.today().isoformat()
            self.frozen: frozenset = frozenset()
            if app["status"] == "approved":
                with store.conn() as c:
                    rows = L.subs_rows(c, app["id"])
                if any(r["status"] != "proposed" for r in rows):
                    wd = {x for x in wd if x >= today}
                    self.frozen = frozenset(f"{r['date']}|{r['period']}" for r in rows if app["start"] <= r["date"] < today and r["date"] <= app["end"])
            for sl, eng, o in allv:
                if sl.date not in wd:
                    continue
                sl.app = app["id"]
                self.slots.append(sl)
                self.eng_of[sl.uid] = eng
                if self.ttname is None:
                    pk = pick_tt(o["term_id"])
                    self.ttname = pk["name"] if pk else None

    def run_allot(plans: list["Plan"], main_id: int, redo_all: bool, redo: Optional[set], joint: bool) -> dict[int, dict]:
        """Allot the slots of the given plans together. Returns app id -> {slot key -> result}."""
        batch = {p.app["id"] for p in plans}
        by_eng: dict[int, tuple[Engine, list]] = {}
        for p in plans:
            for sl in p.slots:
                e = p.eng_of[sl.uid]
                by_eng.setdefault(id(e), (e, []))[1].append(sl)
        dates = sorted({sl.date for p in plans for sl in p.slots})
        away = away_map([dt.date.fromisoformat(x) for x in dates]) if dates else {}
        results: dict[int, dict] = {p.app["id"]: {} for p in plans}
        with store.conn() as c:
            current: dict[str, dict] = {}
            for p in plans:
                for r in L.subs_rows(c, p.app["id"]):
                    k = f"{p.app['id']}|{r['date']}|{r['period']}"
                    if p.app["id"] == main_id:
                        rd = (redo_all and (not r["locked"] or not r["substitute_key"])) or (redo is not None and f"{r['date']}|{r['period']}" in redo)
                    else:
                        rd = bool(joint and not r["locked"])
                    current[k] = {"key": r["substitute_key"], "name": r["substitute_name"], "locked": bool(r["locked"]), "source": r["source"], "reason": r["reason"], "redo": rd}
            first_eng = next(iter(by_eng.values()))[0] if by_eng else None
            taken = taken_from(c, first_eng, batch) if first_eng else Taken()
            for e, sls in by_eng.values():
                res = e.allot(sls, "", away, taken, current)
                for sl in sls:
                    results[sl.app][sl.key] = res[sl.uid]
        return results

    def _count(results: dict[int, dict]) -> tuple[int, int]:
        got = sum(1 for r in results.values() for x in r.values() if x["key"])
        return got, sum(len(r) for r in results.values())

    @locked
    @scoped
    def allot_app(app_id: int, actor: str, redo_all: bool = False, redo: Optional[set] = None, announce: bool = True) -> dict:
        """Give every class / exam duty of the leave to a free colleague. Valid manual choices are kept, the rest is allotted
        automatically. When other approved leaves of the same days have classes that nobody could take, all the automatic
        choices of those days are decided together, if that covers more classes."""
        app = L.app_detail(app_id)
        main = Plan(app)
        if not main.ok:
            return {"slots": 0, "assigned": 0, "unfilled": 0, "note": main.note}
        if not main.slots:
            if main.has_tt:  # a timetable is in force and the teacher has no class that day: nothing to arrange (remove stale rows)
                with store.conn() as c:
                    if L.subs_rows(c, app_id):
                        L.write_subs(c, app_id, [], {}, app["status"] == "approved", actor, main.frozen)
            return {"slots": 0, "assigned": 0, "unfilled": 0, "note": main.note}
        approved = app["status"] == "approved"
        peers: list[Plan] = []
        if approved:
            today = dt.date.today().isoformat()
            for o in L.list_apps(status=["approved"], start=app["start"], end=app["end"], limit=2000):
                if o["id"] != app_id and o["end"] >= today:
                    pl = Plan(L.app_detail(o["id"]))
                    if pl.ok and pl.slots:
                        peers.append(pl)
        alone = run_allot([main] + peers, app_id, redo_all, redo, joint=False)
        best = alone
        got, total = _count(alone)
        if peers and got < total:
            joint = run_allot([main] + peers, app_id, redo_all, redo, joint=True)
            if _count(joint)[0] > got:
                best = joint
        actor_name = actor
        for p in [main] + peers:
            with store.conn() as c:
                before = {f"{r['date']}|{r['period']}": r for r in L.subs_rows(c, p.app["id"]) if f"{r['date']}|{r['period']}" not in p.frozen}
                want = "confirmed" if p.app["status"] == "approved" else "proposed"
                changed = len(before) != len(p.slots) or any(
                    (before.get(sl.key) or {}).get("substitute_key") != best[p.app["id"]][sl.key]["key"]
                    or (before.get(sl.key) or {}).get("status") not in ((want, "unfilled") if p.app["status"] == "approved" else (want,))
                    or bool(before.get(sl.key, {}).get("locked")) != bool(best[p.app["id"]][sl.key].get("locked")) for sl in p.slots)
                if not changed and not (p is main and (redo_all or redo)):
                    continue
                L.write_subs(c, p.app["id"], p.slots, best[p.app["id"]], p.app["status"] == "approved", actor_name, p.frozen)
                L._action(c, p.app["id"], actor_name, "", "substitute", "",
                          f"Automatic arrangement: {sum(1 for r in best[p.app['id']].values() if r['key'])} of {len(p.slots)} covered" + (" (decided together with other leaves of the same days)" if p is not main else ""))
            if p.app["status"] == "approved" and announce:
                announce_arrangement(p.app, p.slots, best[p.app["id"]], before)
        res = best[app_id]
        return {"slots": len(main.slots), "assigned": sum(1 for r in res.values() if r["key"]), "unfilled": sum(1 for r in res.values() if not r["key"]),
                "timetable": main.ttname, "note": ""}

    def announce_arrangement(app: dict, slots: list, results: dict, before: dict) -> None:
        inst = L.get_settings().letterhead.institution
        gained: dict[str, list] = defaultdict(list)
        lost: dict[str, list] = defaultdict(list)
        for sl in slots:
            new = results[sl.key]["key"]
            old_row = before.get(sl.key)
            old = old_row["substitute_key"] if old_row and old_row["status"] == "confirmed" else None
            if (new or "").lower() == (old or "").lower():
                continue
            if new:
                gained[new].append(sl)
            if old:
                lost[old].append(sl)
        for key, sls in gained.items():
            body = f"Please take {len(sls)} class(es)/duty for {app['teacher_name']}: " + "; ".join(slot_text(x) for x in sls[:4]) + ("; ..." if len(sls) > 4 else "")
            L.notify(L.teacher_user_ids(key), "Class arrangement", body, "#/leave")
            mail_teacher_key(key, f"Class arrangement: {len(sls)} class(es) to take for {app['teacher_name']}", "Class arrangement",
                             [f"{app['teacher_name']} is on {app['type_name']} leave. Please take the following:"] + [slot_text(x) for x in sls],
                             [("Leave", f"{app['start']} to {app['end']}")], app["id"], "arrangement", inst)
        for key, sls in lost.items():
            L.notify(L.teacher_user_ids(key), "Class arrangement changed", f"You no longer need to take {len(sls)} class(es) for {app['teacher_name']}: " + "; ".join(slot_text(x) for x in sls[:3]), "#/leave")
            mail_teacher_key(key, f"Class arrangement changed: {app['teacher_name']}", "Class arrangement changed",
                             [f"You no longer need to take these classes for {app['teacher_name']}:"] + [slot_text(x) for x in sls], [], app["id"], "arrangement", inst)
        unfilled = [sl for sl in slots if not results[sl.key]["key"]]
        if unfilled:
            hod = L.approvers_for({**app, "stage_name": "hod"})
            L.notify(hod, f"Substitute needed: {app['teacher_name']}", f"{len(unfilled)} class(es)/duty have no free teacher. Open the application and choose one.", f"#/leave/app/{app['id']}")
            mail_users(hod, f"Substitute needed for {app['teacher_name']}", "No free teacher for some classes",
                       [f"No free teacher could be found for {len(unfilled)} class(es)/duty of {app['teacher_name']}. Please arrange them by hand:"] + [slot_text(x) + "  [" + results[x.key]["reason"] + "]" for x in unfilled],
                       [], app, "unfilled", with_actions=False)

    @scoped
    def reallot_for_leave_of(app: dict, actor: str) -> list[int]:
        """A teacher who covers somebody has just got leave: re-arrange every approved leave that counted on them."""
        a, b = app["start"], app["end"]
        touched = []
        by_app: dict[int, set] = defaultdict(set)
        for r in L.cover_rows(app["teacher_key"], a, b):
            if r["app_id"] != app["id"]:
                by_app[r["app_id"]].add(f"{r['date']}|{r['period']}")
        for aid, keys in by_app.items():
            try:
                allot_app(aid, actor, redo=keys)
                touched.append(aid)
            except Exception as e:
                L.log_document(aid, actor, "", f"Automatic re-arrangement failed: {e}")
        return touched

    @scoped
    def reconcile(term_id: Optional[int], actor: str, start: Optional[str] = None, end: Optional[str] = None) -> None:
        """Re-check the arrangements of the approved leaves that have days still to come and are touched by a change (the term's people,
        the dates changed), after any change to timetable, exams, faculty or calendar."""
        today = dt.date.today().isoformat()
        d = directory()
        members = None
        if term_id:
            try:
                members = {(x.short or x.name).strip().lower() for x in lt(term_id)[1].teachers}
            except HTTPException:
                members = set()
        for a in L.list_apps(status=["approved"], limit=5000):
            if a["end"] < today:
                continue  # history is never rewritten
            if start and end and (a["end"] < start or a["start"] > end):
                continue
            if members is not None and a["teacher_key"].lower() not in members:
                continue
            s = d.get(a["teacher_key"].lower())
            if not s:
                continue
            try:
                allot_app(a["id"], actor)
            except Exception as e:
                L.log_document(a["id"], actor, "", f"Automatic re-check failed: {e}")

    r.reconcile_fn = reconcile  # main.py calls it after timetable / exam / data / calendar changes

    @scoped
    def validate_manual(a: dict, date: str, period: int, key: str) -> None:
        """A person picked a substitute: refuse it when it would double-book the colleague."""
        staff = directory().get(a["teacher_key"].lower())
        if not staff:
            return
        d = L.parse_date(date)
        allv, _ = slots_for(staff["key"], [d], a["half"])
        hit = next(((sl, eng, o) for sl, eng, o in allv if sl.period == period), None)
        if hit is None:
            return
        sl, eng, o = hit
        with store.conn() as c:
            taken = taken_from(c, eng, a["id"], app_open=a["status"] != "approved", skip=(date, period))
        cand, why = eng.check_key(key, sl, o["teacher_id"], away_map([d]), taken)
        if not cand:
            raise L.LeaveError(f"{(directory().get(key.lower()) or {}).get('name', key)} {why}, so cannot take this class.", 409)

    def _check(staff: dict, body: L.AppIn, n_files: int, skip: Optional[int] = None, consent: bool = False) -> tuple[dict, list[dict], Optional[str]]:
        res = L.check(staff, body, n_files, skip_app=skip)
        a, b = L.parse_date(body.start), L.parse_date(body.end)
        imp, ttname = impact(staff, a, b, body.half) if (b - a).days <= 62 else ([], None)
        res["impact"], res["timetable"] = imp, ttname
        missing = [i for i in imp if not body.substitutes.get(f"{i['date']}|{i['period']}")]
        if consent and L.get_settings().cover_consent and (b - a).days <= 62:
            st = cover_state(staff, a, b, body.half, skip)
            res["cover"] = {k: st[k] for k in ("total", "agreed", "open", "ready")}
        elif imp and missing:
            res["warnings"].append(f"{len(missing)} of {len(imp)} class(es)/duties have no substitute proposed; free teachers are given them automatically when the leave is approved.")
        return res, imp, ttname

    async def _files(files: list[UploadFile]) -> list[tuple[str, bytes, str]]:
        out = []
        files = [f for f in files or [] if f and f.filename]
        if len(files) > MAX_FILES:
            raise L.LeaveError(f"Attach at most {MAX_FILES} files.")
        for f in files:
            content = await f.read(MAX_FILE + 1)
            if len(content) > MAX_FILE:
                raise L.LeaveError(f"“{f.filename}” is larger than 5 MB.")
            out.append((f.filename, content, _sniff(content, f.filename)))
        return out

    def _parse(data: str) -> L.AppIn:
        try:
            return L.AppIn.model_validate_json(data)
        except ValidationError as e:
            raise HTTPException(422, "The form is incomplete: " + "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors()))

    # ------------------------------------------------------------ notifications

    def institution() -> str:
        return L.get_settings().letterhead.institution

    def app_facts(app: dict) -> list[tuple[str, str]]:
        n = len(app.get("impact") or [])
        return [("Faculty", f"{app['teacher_name']} ({app.get('designation') or ''})".replace(" ()", "")), ("Department", app.get("department") or "-"),
                ("Leave", f"{app['type_name']} ({app['type_code']})"), ("Dates", f"{app['start']} to {app['end']}" + (f" ({app['half']})" if app.get("half") else "")),
                ("Days", f"{app['days']:g}"), ("Reason", (app.get("reason") or "")[:200]),
                ("Classes / duties affected", str(n) if n else "none"), ("Reference", f"LA-{app['id']:05d}")]

    def mail_users(user_ids: list[int], subject: str, heading: str, lines: list[str], facts: list[tuple[str, str]], app: dict, kind: str, with_actions: bool = True) -> None:
        """One mail to each account that has an address. A mail to someone who may decide the application carries Approve / Reject links."""
        cfg = mailer.load()
        inst = institution()
        for uid in dict.fromkeys(user_ids):
            u = store.get_user_by_id(uid)
            addr = (u or {}).get("email", "").strip()
            if not addr:
                continue
            actions = []
            if with_actions and cfg.public_url and L.can_act(app, u):
                actions = [("Approve", f"{cfg.public_url}/leave-mail/{mailer.action_token(app['id'], uid, app['revision'], 'approve')}"),
                           ("Reject", f"{cfg.public_url}/leave-mail/{mailer.action_token(app['id'], uid, app['revision'], 'reject')}")]
            if cfg.public_url:
                actions.append(("Open the application", f"{cfg.public_url}/#/leave/app/{app['id']}"))
            mailer.send_personal(addr, subject, heading, lines, facts, actions, kind, app["id"], inst)

    def teacher_addrs(key: str) -> list[str]:
        out = [u["email"].strip() for u in store.list_users_full() if u["role"] == "faculty" and (u.get("teacher") or "").lower() == (key or "").lower() and (u.get("email") or "").strip()]
        if not out:
            e = (directory().get((key or "").lower()) or {}).get("email", "")
            out = [e] if e else []
        return out

    def mail_teacher_key(key: str, subject: str, heading: str, lines: list[str], facts: list[tuple[str, str]], app_id: Optional[int], kind: str, inst: str = "") -> None:
        cfg = mailer.load()
        acts = [("Open the timetable system", f"{cfg.public_url}/#/leave")] if cfg.public_url else []
        for addr in teacher_addrs(key):
            mailer.send_personal(addr, subject, heading, lines, facts, acts, kind, app_id, inst or institution())

    r.mail_teacher = mail_teacher_key  # main.py sends the examination duties with it

    def notify_new(app: dict, verb: str = "New") -> None:
        ids = L.approvers_for(app)
        L.notify(ids, f"{verb} leave application: {app['teacher_name']}",
                 f"{app['type_name']} · {app['start']} to {app['end']} · {app['days']:g} day(s)", f"#/leave/app/{app['id']}")
        stage = L.STAGE_LABEL.get(app.get("stage_name") or "", "HOD")
        mail_users(ids, f"Leave application: {app['teacher_name']} - {app['type_code']} {app['start']} to {app['end']}", f"{verb} leave application for your decision ({stage})",
                   [f"{app['teacher_name']} has applied for leave. You can decide it from this mail without logging in, or open the application to see the balance and the classes affected.",
                    "When a leave is approved, the classes and exam duties are given automatically to teachers who are free."], app_facts(app), app, "apply")

    def notify_teacher(app: dict, title: str, body: str = "", extra: Optional[list[str]] = None) -> None:
        text = body or f"{app['type_name']} · {app['start']} to {app['end']}"
        L.notify(L.teacher_user_ids(app["teacher_key"]), title, text, "#/leave")
        mail_teacher_key(app["teacher_key"], f"{title} ({app['type_code']} {app['start']} to {app['end']})", title, [text] + (extra or []),
                         [("Leave", f"{app['type_name']}: {app['start']} to {app['end']}"), ("Reference", f"LA-{app['id']:05d}")], app["id"], "decision")

    def generate_order(app_id: int, actor: dict, note: str = "") -> int:
        from .leave_pdf import sanction_order

        app = L.app_detail(app_id)
        st = L.get_settings()
        ref = app["ref_no"]
        if not ref:
            ref = L.next_ref(st.letterhead.ref_prefix, dt.date.today().year)
            L.set_ref(app_id, ref)
            app = L.app_detail(app_id)
        bal = None
        t = L.get_type(app["type_code"])
        if t and t["config"]["uses_balance"]:
            bal = L.account(app["teacher_key"], app["cadre"], t, app["year_key"], st)["balance"]
        version = len([f for f in app["files"] if f["kind"] == "sanction"]) + 1
        import time as _t
        pdf = sanction_order(app, st, ref, version, _t.time(), bal, note)
        fid = L.add_file(app_id, "sanction", f"Leave_Sanction_{ref.replace('/', '-')}_v{version}.pdf", pdf, "application/pdf", actor["username"], ref, note)
        L.log_document(app_id, actor["username"], actor["role"], f"Sanction order {ref} version {version} generated" + (f": {note}" if note else ""))
        return fid


    # ------------------------------------------------------------ class requests between teachers (asked before applying)

    def req_text(r: dict) -> str:
        i = r["info"]
        return f"{dt.date.fromisoformat(r['date']).strftime('%d-%m-%Y')} {i.get('day', '')} {i.get('periods_text', '')} ({i.get('time', '')}) - {r['label']}" + (f" - {r['sections']}" if r["sections"] else "") \
            + (f" - {i['rooms_text']}" if i.get("rooms_text") else "")

    def release(rows: list[dict], why: str) -> None:
        """Requests that are not needed any more: close them and tell the colleagues who had agreed (or were still asked)."""
        by: dict[str, list] = defaultdict(list)
        for x in rows:
            if x["status"] in cover.LIVE and cover.set_status(x["id"], "closed", why):
                by[x["colleague_key"]].append(x)
        for key, xs in by.items():
            L.notify(L.teacher_user_ids(key), "Class request closed", f"{why} You need not take: " + "; ".join(req_text(x) for x in xs[:3]) + ("; ..." if len(xs) > 3 else ""), "#/leave/requests")
            if any(x["status"] == "accepted" for x in xs):
                mail_teacher_key(key, f"Class request closed: {xs[0]['asker_name']}", "Class request closed", [why, "You need not take:"] + [req_text(x) for x in xs], [], None, "cover")

    @scoped
    def cover_state(staff: dict, a: dt.date, b: dt.date, half: str, app_id: Optional[int] = None) -> dict:
        """Every class missed in these dates, who can take it, who was asked and what they said.
        state: agreed | waiting | todo | nobody (no free colleague is left to ask: the HOD arranges it) | past (the date is over)."""
        dates = work_dates(a, b)
        away = away_map(dates)
        today = dt.date.today().isoformat()
        reqs: dict[tuple[str, int], list] = defaultdict(list)
        for x in cover.of_asker(staff["key"], a.isoformat(), b.isoformat(), app_id):
            reqs[(x["date"], x["start_min"])].append(x)
        out, agreed = [], []
        for sl, eng, o in slots_for(staff["key"], dates, half)[0]:
            rs = reqs.get((sl.date, sl.start), [])
            with store.conn() as c:
                taken = taken_from(c, eng, app_id, own=(staff["key"].lower(), sl.date, sl.start))
            cands = eng.candidates(sl, o["teacher_id"], away, taken)
            free = {x["key"].lower() for x in cands}
            said_no = {x["colleague_key"].lower() for x in rs if x["status"] == "declined"}
            yes = next((x for x in rs if x["status"] == "accepted"), None)
            lost = None
            if yes and yes["colleague_key"].lower() not in free:  # got a class, a duty or leave after agreeing
                lost, yes = yes, None
            wait = [x for x in rs if x["status"] == "asked" and x["colleague_key"].lower() in free]
            left = [x for x in cands if x["key"].lower() not in said_no]
            state = "agreed" if yes else "past" if sl.date < today else "waiting" if wait else "todo" if left else "nobody"
            if yes:
                agreed.append({**yes, "slot_key": sl.key})
            d = slot_dict(sl, [{"key": x["key"], "name": x["name"], "load": x["load"], "basis": x["basis"], "overload": x["overload"]} for x in left])
            d.update(state=state, requests=[{k: x[k] for k in ("id", "colleague_key", "colleague_name", "status", "reply", "created_at", "answered_at")} for x in rs if x["status"] != "closed"],
                     lost=lost["colleague_name"] if lost else None)
            out.append(d)
        opened = sum(1 for x in out if x["state"] in ("todo", "waiting"))
        return {"slots": out, "total": len(out), "agreed": len(agreed), "open": opened, "ready": opened == 0, "required": L.get_settings().cover_consent, "agreed_rows": agreed}

    def settle_cover(s: dict, body: L.AppIn, imp: list[dict], app_id: Optional[int]) -> list[dict]:
        """At submission: every class must have a colleague who agreed (when the office asks for it). Agreed colleagues become the substitutes."""
        a, b = L.parse_date(body.start), L.parse_date(body.end)
        if (b - a).days > 62:
            return []
        st = cover_state(s, a, b, body.half, app_id)
        if st["required"] and not st["ready"]:
            miss = [f"{x['day']} {dt.date.fromisoformat(x['date']).strftime('%d-%m-%Y')} {x['periods_text']}" for x in st["slots"] if x["state"] in ("todo", "waiting")]
            raise L.LeaveError(f"{st['open']} of {st['total']} class(es) have no colleague who has agreed yet: {', '.join(miss[:6])}{' ...' if len(miss) > 6 else ''}. "
                               "Ask a free colleague and apply when they accept.", 409)
        for x in st["agreed_rows"]:
            body.substitutes[x["slot_key"]] = x["colleague_key"]
        return st["agreed_rows"]

    def break_promises_of(app: dict) -> None:
        """A teacher whose own leave is now approved cannot keep the classes they had agreed to take on those days."""
        lunch = 13 * 60
        for x in cover.promises():
            if x["colleague_key"].lower() != app["teacher_key"].lower() or not app["start"] <= x["date"] <= app["end"]:
                continue
            if (app["half"] == "FN" and x["start_min"] >= lunch) or (app["half"] == "AN" and x["start_min"] < lunch):
                continue
            back_out(x, "is on leave that day")

    def back_out(x: dict, why: str) -> None:
        if not cover.set_status(x["id"], "declined", why, ("accepted",)):
            return
        body = f"{x['colleague_name']} {why} and cannot take {req_text(x)}."
        L.notify(L.teacher_user_ids(x["asker_key"]), "A colleague cannot take your class any more", body + ("" if x["app_id"] else " Please ask somebody else."), "#/leave/requests")
        mail_teacher_key(x["asker_key"], f"Class request: {x['colleague_name']} cannot take it any more", "A colleague cannot take your class any more", [body], [], x["app_id"], "cover")
        app = L.get_app(x["app_id"]) if x["app_id"] else None
        if app and app["status"] in L.OPEN:
            cover.clear_sub(app["id"], x["date"], x["start_min"], f"{x['colleague_name']} {why}")
            L.log_document(app["id"], x["colleague_key"], "faculty", body)
            L.notify(L.approvers_for({**app, "stage_name": app["chain"][min(app["stage"], len(app["chain"]) - 1)]}), f"Class without a teacher: {app['teacher_name']}", body, f"#/leave/app/{app['id']}")

    def own_app(s: dict, app_id: Optional[int]) -> Optional[int]:
        if app_id is None:
            return None
        app = L.get_app(app_id)
        if not app or app["teacher_key"].lower() != s["key"].lower() or app["status"] != "clarification":
            raise L.LeaveError("Leave application not found.", 404)
        return app_id

    def cover_dates(start: str, end: str, half: str) -> tuple[dt.date, dt.date]:
        a, b = L.parse_date(start), L.parse_date(end)
        if b < a:
            raise L.LeaveError("The “To” date is before the “From” date.")
        if (b - a).days > 62:
            raise L.LeaveError("Colleagues can be asked for at most two months at a time. For a longer leave the HOD makes the arrangement.")
        if half not in ("", "FN", "AN"):
            raise L.LeaveError("Half must be empty, FN or AN.")
        return a, b

    def cover_view(s: dict, a: dt.date, b: dt.date, half: str, app_id: Optional[int]) -> dict:
        st = cover_state(s, a, b, half, app_id)
        st.pop("agreed_rows")
        return st

    @r.get("/api/leave/me/cover")
    def my_cover(start: str, end: str, half: str = "", app_id: Optional[int] = None, user: dict = Depends(current_user)):
        s = me_staff(user)
        return wrap(lambda: cover_view(s, *cover_dates(start, end, half), half, own_app(s, app_id)))

    @r.post("/api/leave/me/cover/ask")
    def my_cover_ask(body: CoverAsk, user: dict = Depends(current_user)):
        s = me_staff(user)

        def go():
            a, b = cover_dates(body.start, body.end, body.half)
            own_app(s, body.app_id)
            asked: dict[str, list] = defaultdict(list)
            skipped: list[str] = []
            with allot_lock:
                st = {f"{x['date']}|{x['period']}": x for x in cover_state(s, a, b, body.half, body.app_id)["slots"]}
                sls = {sl.key: sl for sl, _, _ in slots_for(s["key"], work_dates(a, b), body.half)[0]}
                for it in body.items:
                    k = f"{it.date}|{it.period}"
                    x, col = st.get(k), directory().get(it.key.lower())
                    if not x or k not in sls:
                        raise L.LeaveError("That class is not in these dates. Reload the page.", 409)
                    if not col:
                        raise L.LeaveError("Unknown faculty member.", 404)
                    where = f"{x['day']} {x['periods_text']}"
                    if x["state"] == "agreed":
                        skipped.append(f"{where}: a colleague has already agreed")
                    elif x["state"] == "past":
                        skipped.append(f"{where}: the date is over")
                    elif any(q["status"] == "asked" and q["colleague_key"].lower() == it.key.lower() for q in x["requests"]) or any(y["date"] == it.date and y["start_min"] == x["start"] for y in asked[col["key"]]):
                        skipped.append(f"{where}: {col['name']} has already been asked")
                    elif it.key.lower() not in {f["key"].lower() for f in x["free"]}:
                        skipped.append(f"{where}: {col['name']} is not free any more, or has said no")
                    else:
                        rid = cover.add(s, col, sls[k], body.message.strip())
                        if body.app_id:
                            cover.tie([rid], body.app_id)
                        asked[col["key"]].append(cover.get(rid))
            n = sum(len(v) for v in asked.values())
            if not n:
                raise L.LeaveError("Nobody was asked. " + "; ".join(skipped) + ".", 409)
            cfg = mailer.load()
            for key, rs in asked.items():
                if not rs:
                    continue
                what = [req_text(x) for x in rs]
                L.notify(L.teacher_user_ids(key), f"{s['name']} asks you to take {len(rs)} class(es)", "; ".join(what[:4]) + ("; ..." if len(what) > 4 else ""), "#/leave/requests")
                tok = mailer.cover_token([x["id"] for x in rs], key)
                acts = [("Answer this request", f"{cfg.public_url}/cover-mail/{tok}"), ("Open the timetable system", f"{cfg.public_url}/#/leave/requests")] if cfg.public_url else []
                for addr in teacher_addrs(key):
                    mailer.send_personal(addr, f"Class request from {s['name']}: {len(rs)} class(es)", "Can you take these classes?",
                                         [f"{s['name']} plans to be on leave and asks whether you can take:"] + what + ([f"Message: {body.message.strip()}"] if body.message.strip() else [])
                                         + ["You are free at these times according to the timetable. Please accept or decline; the leave can be applied for only after a colleague accepts."],
                                         [], acts, "cover", None, institution())
            store.audit(user["username"], "cover_asked", {"teacher": s["key"], "requests": n})
            return {"asked": n, "skipped": skipped, "cover": cover_view(s, a, b, body.half, body.app_id)}
        return wrap(go)

    @r.post("/api/leave/me/cover/{rid}/cancel")
    def my_cover_cancel(rid: int, user: dict = Depends(current_user)):
        s = me_staff(user)
        with allot_lock:
            x = cover.get(rid)
            if not x or x["asker_key"].lower() != s["key"].lower():
                raise HTTPException(404, "Request not found.")
            if x["app_id"] and (L.get_app(x["app_id"]) or {}).get("status") in ("pending", "approved"):
                raise HTTPException(409, "This class is part of a leave application. Withdraw the application, or ask the HOD to change the arrangement.")
            if x["status"] not in cover.LIVE:
                raise HTTPException(409, "This request is already closed.")
            release([x], f"{s['name']} no longer needs a teacher for this class.")
        return {"ok": True}

    @r.get("/api/leave/me/requests")
    def my_requests(user: dict = Depends(current_user)):
        s = me_staff(user)
        today = dt.date.today().isoformat()
        return {"received": [x for x in cover.received(s["key"], today) if x["app_status"] in (None,) + L.OPEN], "sent": [x for x in cover.sent(s["key"], today) if not x["app_id"]]}

    def answer(key: str, ids: list[int], accept: bool, note: str) -> dict:
        """A colleague says yes or no to one or more requests. Everything is checked again: things may have changed since they were asked."""
        done, problems = [], []
        with allot_lock, scope():
            for rid in dict.fromkeys(ids):
                x = cover.get(rid)
                if not x or x["colleague_key"].lower() != key.lower():
                    raise L.LeaveError("Request not found.", 404)
                txt = req_text(x)
                if x["status"] == "accepted" and not accept:
                    app = L.get_app(x["app_id"]) if x["app_id"] else None
                    if app and app["status"] == "approved":
                        problems.append(f"{txt}: the leave is already approved. Please speak to the HOD.")
                    else:
                        back_out(x, "is not able to take it after all" + (f" ({note.strip()})" if note.strip() else ""))
                        done.append(x)
                    continue
                if x["status"] != "asked":
                    problems.append(f"{txt}: " + ("you have already accepted this." if x["status"] == "accepted" else "this request is closed; a teacher has been found or it is not needed any more."))
                    continue
                if x["date"] < dt.date.today().isoformat():
                    problems.append(f"{txt}: the date is over.")
                    continue
                if not accept:
                    cover.set_status(rid, "declined", note.strip(), ("asked",))
                    done.append(x)
                    continue
                staff = directory().get(x["asker_key"].lower())
                d = L.parse_date(x["date"])
                hit = next(((sl, eng, o) for sl, eng, o in slots_for(staff["key"], [d], "")[0] if sl.start == x["start_min"] and sl.kind == x["kind"]), None) if staff else None
                if not hit:
                    cover.set_status(rid, "closed", "The timetable has changed; this class does not take place then.", ("asked",))
                    problems.append(f"{txt}: the timetable has changed and this class does not take place then.")
                    continue
                sl, eng, o = hit
                with store.conn() as c:
                    taken = taken_from(c, eng, None, own=(x["asker_key"].lower(), x["date"], x["start_min"]))
                cand, why = eng.check_key(key, sl, o["teacher_id"], away_map([d]), taken)
                if not cand:
                    problems.append(f"{txt}: you cannot take it - your record shows that this teacher {why}.")
                    continue
                if any(y["status"] == "accepted" for y in cover.siblings(x)):
                    problems.append(f"{txt}: another teacher has already agreed.")
                    continue
                cover.set_status(rid, "accepted", note.strip(), ("asked",))
                done.append(x)
                release(cover.siblings(x), "Another teacher has agreed to take this class.")
        by: dict[str, list] = defaultdict(list)
        for x in done:
            if x["status"] == "asked":  # (a promise taken back has told the asker already)
                by[x["asker_key"]].append(x)
        me = (directory().get(key.lower()) or {}).get("name", key)
        for ak, xs in by.items():
            word = "accepted" if accept else "declined"
            tail = f" Message: {note.strip()}" if note.strip() else ""
            L.notify(L.teacher_user_ids(ak), f"{me} {word} your class request", "; ".join(req_text(x) for x in xs[:4]) + tail, "#/leave/requests")
            mail_teacher_key(ak, f"{me} {word} your class request", f"{me} {word} your request", [req_text(x) for x in xs] + ([tail.strip()] if tail else [])
                             + (["When every class has a teacher you can apply for the leave."] if accept else ["Please ask another free colleague."]), [], None, "cover")
        return {"done": len(done), "problems": problems}

    @r.post("/api/leave/me/requests/answer")
    def my_answer(body: CoverAnswer, user: dict = Depends(current_user)):
        s = me_staff(user)
        res = wrap(lambda: answer(s["key"], body.ids, body.accept, body.note))
        store.audit(user["username"], "cover_answered", {"accept": body.accept, "ids": body.ids, "done": res["done"]})
        if not res["done"]:
            raise HTTPException(409, " ".join(res["problems"]) or "Nothing was changed.")
        return res

    # ------------------------------------------------------------ teacher (faculty PWA)

    def places(key: str) -> list[str]:
        """The rooms and laboratories of the terms in which this teacher works."""
        ids = {o["term_id"] for o in term_options(key)} or {staff_of(key)["term_id"]}
        return sorted({x.name.strip() for i in ids for x in lt(i)[1].rooms if x.name.strip()})

    def me_staff(user: dict) -> dict:
        if user["role"] != "faculty" or not user.get("teacher"):
            raise HTTPException(400, "This page is for faculty accounts.")
        return staff_of(user["teacher"])

    def public_types() -> list[dict]:
        return [{"code": t["code"], "name": t["name"], "description": t["description"], "config": t["config"]} for t in L.list_types(active_only=True)]

    @r.get("/api/leave/me")
    def my_leave(user: dict = Depends(current_user)):
        s = me_staff(user)
        st = L.get_settings()
        today = dt.date.today()
        return {"staff": s, "email": (user.get("email") or "").strip() or s.get("email", ""), "accounts": [a for a in L.accounts_for(s["key"], s["cadre"], st) + L.later_accounts(s["key"], s["cadre"], st) if a["eligible"]],
                "types": [t for t in public_types() if L.eligible(t, s["cadre"])], "apps": L.list_apps(teacher=s["key"], limit=300),
                "holidays": [h for h in L.list_holidays() if h["date"] >= today.isoformat()][:15],
                "blackouts": [b for b in L.list_blackouts() if b["end"] >= today.isoformat()]}

    @r.post("/api/leave/me/preview")
    def my_preview(body: L.AppIn, attachments: int = 0, skip: Optional[int] = None, user: dict = Depends(current_user)):
        s = me_staff(user)
        return wrap(lambda: _check(s, body, attachments, skip, consent=True)[0])

    @r.post("/api/leave/me/apply")
    async def my_apply(data: str = Form(...), files: list[UploadFile] = File(default=[]), user: dict = Depends(current_user)):
        s = me_staff(user)
        body = _parse(data)
        try:
            ups = await _files(files)
            return _submit(s, body, ups, user)
        except L.LeaveError as e:
            raise HTTPException(e.status, str(e))

    def _uncovered(res: dict) -> None:
        """Tell the approver about classes for which nobody could be asked."""
        c = res.get("cover")
        if c and c["total"] > c["agreed"]:
            res["warnings"].append(f"{c['total'] - c['agreed']} of {c['total']} class(es)/duties have no colleague who agreed, because nobody was free; free teachers are looked for again when the leave is approved.")

    def _submit(s: dict, body: L.AppIn, ups: list, user: dict) -> dict:
        with allot_lock:  # nobody can take back an agreement between the check and the saving
            own = user["role"] == "faculty"
            res, imp, _ = _check(s, body, len(ups), consent=own)
            agreed = settle_cover(s, body, imp, None) if own else []
            _uncovered(res)
            app_id = L.create_app(s, body, user, imp, res)
            cover.tie([r["id"] for r in agreed], app_id)
            cover.mark_agreed(app_id, agreed)
        for name, content, mime in ups:
            L.add_file(app_id, "attachment", name, content, mime, user["username"])
        app = L.get_app(app_id)
        store.audit(user["username"], "leave_applied", {"app": app_id, "teacher": s["key"], "type": body.type_code, "days": res["days"]})
        notify_new(app)
        return {"id": app_id, "app": app}

    @r.get("/api/leave/me/apps/{app_id}")
    def my_app(app_id: int, user: dict = Depends(current_user)):
        s = me_staff(user)
        a = wrap(lambda: L.app_detail(app_id))
        if a["teacher_key"].lower() != s["key"].lower():
            raise HTTPException(404, "Leave application not found.")
        return a

    @r.post("/api/leave/me/apps/{app_id}/withdraw")
    def my_withdraw(app_id: int, user: dict = Depends(current_user)):
        s = me_staff(user)
        a = wrap(lambda: L.withdraw(app_id, user, s["key"]))
        L.notify(L.approvers_for({**a, "stage_name": a["chain"][min(a["stage"], len(a["chain"]) - 1)]}), f"Leave application withdrawn: {a['teacher_name']}",
                 f"{a['type_name']} · {a['start']} to {a['end']}", f"#/leave/app/{a['id']}")
        release(cover.of_app(app_id), f"{a['teacher_name']} withdrew the leave application.")
        return a

    @r.post("/api/leave/me/apps/{app_id}/resubmit")
    async def my_resubmit(app_id: int, revision: int, data: str = Form(...), files: list[UploadFile] = File(default=[]), user: dict = Depends(current_user)):
        s = me_staff(user)
        body = _parse(data)
        try:
            ups = await _files(files)
            old = L.app_detail(app_id)
            have = len([f for f in old["files"] if f["kind"] == "attachment"])
            with allot_lock:
                res, imp, _ = _check(s, body, have + len(ups), skip=app_id, consent=True)
                agreed = settle_cover(s, body, imp, app_id)
                _uncovered(res)
                a = L.resubmit(app_id, revision, s, body, user, imp, res)
                cover.tie([r["id"] for r in agreed], app_id)
                cover.mark_agreed(app_id, agreed)
            keep = {r["id"] for r in agreed}
            release([r for r in cover.of_app(app_id) if r["status"] in cover.LIVE and r["id"] not in keep], f"{a['teacher_name']} changed the leave dates.")
            for name, content, mime in ups:
                L.add_file(app_id, "attachment", name, content, mime, user["username"])
        except L.LeaveError as e:
            raise HTTPException(e.status, str(e))
        notify_new(a, "Corrected")
        return a

    @r.get("/api/leave/me/files/{fid}")
    def my_file(fid: int, inline: int = 0, user: dict = Depends(current_user)):
        s = me_staff(user)
        f = L.get_file(fid)
        a = L.get_app(f["app_id"]) if f else None
        if not f or not a or a["teacher_key"].lower() != s["key"].lower():
            raise HTTPException(404, "File not found.")
        return _file_response(f, inline)

    def _file_response(f: dict, inline: int) -> Response:
        data = wrap(lambda: L.file_bytes(f))
        disp = "inline" if inline else "attachment"
        return Response(data, media_type=f["mime"], headers={"Content-Disposition": f'{disp}; filename="{f["filename"]}"'})

    # ------------------------------------------------------------ notifications

    @r.get("/api/notifications")
    def notifications(user: dict = Depends(current_user)):
        return L.list_notifications(user["id"])

    @r.post("/api/notifications/read")
    def notifications_read(body: ReadIn, user: dict = Depends(current_user)):
        L.mark_read(user["id"], body.id)
        return {"ok": True}

    # ------------------------------------------------------------ HOD / principal

    def scope_deps(user: dict) -> Optional[list[str]]:
        if user["role"] == "admin":
            deps = L.user_departments(user)
            return deps + [""] if deps else None
        return None

    def visible(app: dict, user: dict) -> dict:
        if not L.in_scope(app, user):
            raise HTTPException(404, "Leave application not found.")
        return app

    r.shared = SimpleNamespace(directory=lambda: directory(), scope_deps=scope_deps, scoped=scoped, finish_approval=lambda *a: finish_approval(*a), teacher_addrs=teacher_addrs,
                               read_files=_files, institution=institution, me_staff=lambda u: me_staff(u), day_view=lambda *a: day_view(*a), places=lambda k: places(k))  # used by inbox_api.py

    @r.get("/api/leave/overview")
    def overview(user: dict = Depends(staff_only)):
        today = dt.date.today().isoformat()
        deps = scope_deps(user)
        apps = L.list_apps(departments=deps, status=["pending", "clarification", "approved"], end=None)
        mine = [a for a in apps if L.can_act(a, user)]
        on = [a for a in apps if a["status"] == "approved" and a["start"] <= today <= a["end"]]
        up = sorted([a for a in apps if a["status"] == "approved" and a["start"] > today], key=lambda a: a["start"])[:20]
        types = L.list_types()
        for a in mine:
            subs = L.app_detail(a["id"])["substitutes"]
            a["cover_total"], a["cover_agreed"], a["cover_set"] = len(subs), sum(1 for x in subs if x["source"] == "agreed" and x["substitute_key"]), sum(1 for x in subs if x["substitute_key"])
        dirx = directory()
        reqs = [x for x in cover.upcoming(today) if not deps or (dirx.get(x["asker_key"].lower()) or {}).get("department", "") in deps]
        return {"to_act": mine, "cover_requests": reqs, "on_leave_today": on, "upcoming": up, "pending_total": len([a for a in apps if a["status"] in L.OPEN]),
                "unverified_types": [t["code"] for t in types if not t["verified"]], "active_types": len([t for t in types if t["active"]]),
                "departments": departments(), "scope": deps, "role": user["role"]}

    def departments() -> list[str]:
        return sorted({s["department"] for s in directory().values() if s["department"]})

    @r.get("/api/leave/departments")
    def deps_api(_: dict = Depends(staff_only)):
        return departments()

    @r.get("/api/leave/staff")
    def staff_list(user: dict = Depends(staff_only)):
        deps = scope_deps(user)
        return [s for s in directory().values() if not deps or s["department"] in deps]

    @r.get("/api/leave/apps")
    def apps(status: str = "", dept: str = "", type: str = "", start: str = "", end: str = "", q: str = "", teacher: str = "", todo: int = 0,
             user: dict = Depends(staff_only)):
        deps = scope_deps(user)
        if dept:
            if deps and dept not in deps:
                raise HTTPException(403, "That department is outside your scope.")
            deps = [dept]
        rows = L.list_apps(teacher=teacher or None, status=[s for s in status.split(",") if s] or None, departments=deps, type_code=type or None,
                           start=start or None, end=end or None, q=q.strip())
        for a in rows:
            a["can_act"] = L.can_act(a, user)
        if todo:
            rows = [a for a in rows if a["can_act"]]
        return rows

    @r.get("/api/leave/apps/{app_id}")
    def app_get(app_id: int, user: dict = Depends(staff_only)):
        a = visible(wrap(lambda: L.app_detail(app_id)), user)
        a["can_act"] = L.can_act(a, user)
        a["cover"] = [x for x in cover.of_asker(a["teacher_key"], a["start"], a["end"], app_id) if x["app_id"] == app_id or a["status"] in L.OPEN]
        st = L.get_settings()
        t = L.get_type(a["type_code"])
        a["account"] = L.account(a["teacher_key"], a["cadre"], t, a["year_key"], st) if t else None
        a["type_config"] = t["config"] if t else None
        # fresh list of free colleagues for each affected class (the timetable may have changed)
        s = directory().get(a["teacher_key"].lower())
        if s and (a["status"] in L.OPEN or (a["status"] == "approved" and a["end"] >= dt.date.today().isoformat())):
            live, ttname = impact(s, L.parse_date(a["start"]), L.parse_date(a["end"]), a["half"], a["id"])
            a["impact_live"], a["timetable"] = live, ttname
        else:
            a["impact_live"], a["timetable"] = a["impact"], None
        others = L.list_apps(status=["approved", "pending", "clarification"], departments=[a["department"]] if a["department"] else None, start=a["start"], end=a["end"])
        a["overlapping"] = [{"id": o["id"], "teacher_name": o["teacher_name"], "type_code": o["type_code"], "start": o["start"], "end": o["end"], "status": o["status"]}
                            for o in others if o["id"] != a["id"]]
        return a

    def _decide(app_id: int, user: dict, fn):
        visible(wrap(lambda: L.app_detail(app_id)), user)
        return wrap(fn)

    def arrangement_lines(app_id: int) -> list[str]:
        rows = L.app_detail(app_id)["substitutes"]
        out = []
        for x in rows:
            info = json.loads(x.get("info") or "{}")
            who = x["substitute_name"] or "NOT YET ARRANGED"
            out.append(f"{dt.date.fromisoformat(x['date']).strftime('%d-%m-%Y')} {info.get('periods_text', '')} {info.get('time', '')} {x['label']} ({x['sections']}): {who}")
        return out

    def finish_approval(app_id: int, user: dict, res: dict) -> dict:
        """Everything that follows a decision: the sanction order, the automatic arrangement, the messages."""
        a = res["app"]
        pdf_error, arr = None, None
        if res["final"]:
            try:
                generate_order(app_id, user)
            except Exception as e:  # the approval stands; the order can be generated again from the application
                pdf_error = f"The leave is approved, but the sanction order could not be made: {e}"
                L.log_document(app_id, user["username"], user["role"], pdf_error)
            try:
                arr = allot_app(app_id, user["username"])
                reallot_for_leave_of(L.get_app(app_id), user["username"])
                break_promises_of(L.get_app(app_id))
            except Exception as e:  # the leave stays approved; the HOD can press "Allot automatically" again
                arr = {"slots": 0, "assigned": 0, "unfilled": 0, "note": f"Automatic arrangement failed: {e}"}
                L.log_document(app_id, user["username"], user["role"], arr["note"])
            lines = arrangement_lines(app_id)
            notify_teacher(a, f"Leave approved: {a['type_name']}", f"{a['start']} to {a['end']} · {a['days']:g} day(s). The sanction order is ready.",
                           (["Class arrangements made for you:"] + lines) if lines else None)
        else:
            notify_new(a, "Forwarded")
            notify_teacher(a, f"Leave recommended by the HOD: {a['type_name']}", "Waiting for the principal's approval.")
        return {"app": L.get_app(app_id), "final": res["final"], "pdf_error": pdf_error, "arrangement": arr}

    @r.post("/api/leave/apps/{app_id}/approve")
    def app_approve(app_id: int, body: Decision, user: dict = Depends(staff_only)):
        res = _decide(app_id, user, lambda: L.approve(app_id, body.revision, user, body.comment))
        return finish_approval(app_id, user, res)

    @r.post("/api/leave/apps/{app_id}/allot")
    def app_allot(app_id: int, user: dict = Depends(config_only)):
        """Allot (again) every class / exam duty of the leave automatically. Choices made by hand stay while they are still valid."""
        a = visible(wrap(lambda: L.app_detail(app_id)), user)
        if a["status"] not in L.OPEN + ("approved",):
            raise HTTPException(400, "This application is closed.")
        summary = wrap(lambda: allot_app(app_id, user["username"], redo_all=True))
        store.audit(user["username"], "leave_allot", {"app": app_id, **{k: v for k, v in summary.items() if k != "note"}})
        return {"summary": summary, "app": L.app_detail(app_id)}

    @r.post("/api/leave/apps/{app_id}/reject")
    def app_reject(app_id: int, body: Decision, user: dict = Depends(staff_only)):
        a = _decide(app_id, user, lambda: L.reject(app_id, body.revision, user, body.comment))
        notify_teacher(a, f"Leave not approved: {a['type_name']}", f"{a['start']} to {a['end']}. Reason: {body.comment}")
        release(cover.of_app(app_id), f"The leave of {a['teacher_name']} was not approved.")
        return a

    @r.post("/api/leave/apps/{app_id}/clarify")
    def app_clarify(app_id: int, body: Decision, user: dict = Depends(staff_only)):
        a = _decide(app_id, user, lambda: L.clarify(app_id, body.revision, user, body.comment))
        notify_teacher(a, "Clarification needed on your leave application", body.comment)
        return a

    @r.post("/api/leave/apps/{app_id}/cancel")
    def app_cancel(app_id: int, body: Decision, user: dict = Depends(staff_only)):
        if user["role"] not in ("admin", "superadmin", "principal"):
            raise HTTPException(403, "Not allowed.")
        a = _decide(app_id, user, lambda: L.cancel_approved(app_id, body.revision, user, body.comment))
        try:
            generate_order(app_id, user, f"Cancelled: {body.comment}")
        except Exception as e:
            L.log_document(app_id, user["username"], user["role"], f"Cancellation copy of the order could not be made: {e}")
        notify_teacher(a, f"Approved leave cancelled: {a['type_name']}", f"{a['start']} to {a['end']}. {body.comment}. The days are back in your balance.")
        for x in cover.of_app(app_id):  # the arrangement itself is taken back below, with its own message
            cover.set_status(x["id"], "closed", "The leave was cancelled.")
        told = {x["substitute_key"] for x in L.app_detail(app_id)["substitutes"] if x["substitute_key"]}
        for k in told:
            L.notify(L.teacher_user_ids(k), "Class arrangement cancelled", f"{a['teacher_name']}'s leave was cancelled; you need not take the classes.", "#/leave")
            mail_teacher_key(k, f"Class arrangement cancelled: {a['teacher_name']}", "Class arrangement cancelled",
                             [f"{a['teacher_name']}'s leave ({a['start']} to {a['end']}) was cancelled. You need not take the classes arranged for you."], [], app_id, "arrangement")
        return a

    @r.post("/api/leave/apps/{app_id}/revise")
    def app_revise(app_id: int, body: ReviseIn, user: dict = Depends(staff_only)):
        """Extend, shorten or move an approved leave (HOD / principal / super admin)."""
        if body.half not in ("", "FN", "AN"):
            raise HTTPException(400, "Half must be empty, FN or AN.")
        visible(wrap(lambda: L.app_detail(app_id)), user)
        a = wrap(lambda: L.revise_approved(app_id, body.revision, user, body.start, body.end, body.half, body.comment))
        try:
            allot_app(app_id, user["username"])
        except Exception as e:
            L.log_document(app_id, user["username"], user["role"], f"Automatic re-arrangement failed: {e}")
        try:
            generate_order(app_id, user, f"Revised: {body.comment}")
        except Exception as e:
            L.log_document(app_id, user["username"], user["role"], f"Revised copy of the order could not be made: {e}")
        notify_teacher(a, f"Approved leave changed: {a['type_name']}", f"Now {a['start']} to {a['end']} ({a['days']:g} day(s)). {body.comment}")
        return L.app_detail(app_id)

    @r.post("/api/leave/apps/{app_id}/substitute")
    def app_sub(app_id: int, body: SubIn, user: dict = Depends(staff_only)):
        a = visible(wrap(lambda: L.app_detail(app_id)), user)
        if a["status"] not in L.OPEN + ("approved",):
            raise HTTPException(400, "This application is closed.")
        name = None
        if body.key:
            s = directory().get(body.key.lower())
            if not s:
                raise HTTPException(404, "Unknown faculty member.")
            name = s["name"]
        old = next((x for x in a["substitutes"] if x["date"] == body.date and x["period"] == body.period), None)
        with allot_lock:  # check and save together
            if body.key:
                wrap(lambda: validate_manual(a, body.date, body.period, body.key))
            wrap(lambda: L.set_substitute(app_id, body.date, body.period, body.key, name, user["username"], confirm=a["status"] == "approved"))
        if a["status"] != "approved" and old and old["source"] == "agreed" and (old["substitute_key"] or "").lower() != (body.key or "").lower():
            release([x for x in cover.of_app(app_id) if x["status"] == "accepted" and x["date"] == body.date and x["start_min"] == old["start_min"]], "The HOD has arranged this class differently.")
        if a["status"] == "approved":
            what = f"{body.date} {(json.loads(old['info']) if old else {}).get('periods_text', '')} {old['label'] if old else ''} ({old['sections'] if old else ''})"
            if body.key and (not old or (old["substitute_key"] or "").lower() != body.key.lower()):
                L.notify(L.teacher_user_ids(body.key), "Class arrangement", f"Please take {what} for {a['teacher_name']}.", "#/leave")
                mail_teacher_key(body.key, f"Class arrangement: {a['teacher_name']}", "Class arrangement", [f"Please take this for {a['teacher_name']}:", what], [], app_id, "arrangement")
            if old and old["substitute_key"] and old["substitute_key"].lower() != (body.key or "").lower():
                L.notify(L.teacher_user_ids(old["substitute_key"]), "Class arrangement changed", f"You no longer need to take {what} for {a['teacher_name']}.", "#/leave")
        return L.app_detail(app_id)

    @r.post("/api/leave/apps/{app_id}/regenerate")
    def app_regen(app_id: int, body: RegenIn, user: dict = Depends(config_only)):
        a = visible(wrap(lambda: L.app_detail(app_id)), user)
        if a["status"] not in ("approved", "cancelled"):
            raise HTTPException(400, "Only an approved (or cancelled) leave has a sanction order.")
        fid = wrap(lambda: generate_order(app_id, user, body.note))
        store.audit(user["username"], "leave_order_regenerated", {"app": app_id, "note": body.note})
        return {"file_id": fid, "app": L.app_detail(app_id)}

    @r.get("/api/leave/files/{fid}")
    def file_get(fid: int, inline: int = 0, user: dict = Depends(staff_only)):
        f = L.get_file(fid)
        a = L.get_app(f["app_id"]) if f else None
        if not f or not a:
            raise HTTPException(404, "File not found.")
        visible(a, user)
        return _file_response(f, inline)

    @r.post("/api/leave/preview")
    def office_preview(body: L.AppIn, teacher: str, attachments: int = 0, user: dict = Depends(config_only)):
        s = staff_of(teacher)
        return wrap(lambda: _check(s, body, attachments)[0])

    @r.post("/api/leave/apply")
    async def office_apply(teacher: str = Form(...), data: str = Form(...), files: list[UploadFile] = File(default=[]), user: dict = Depends(config_only)):
        s = staff_of(teacher)
        deps = scope_deps(user)
        if deps and s["department"] not in deps:
            raise HTTPException(403, "That faculty member is outside your departments.")
        body = _parse(data)
        try:
            ups = await _files(files)
            return _submit(s, body, ups, user)
        except L.LeaveError as e:
            raise HTTPException(e.status, str(e))

    # ------------------------------------------------------------ balances

    @r.get("/api/leave/balances")
    def balances(dept: str = "", user: dict = Depends(staff_only)):
        deps = scope_deps(user)
        st = L.get_settings()
        types = L.list_types(active_only=True)
        rows = []
        for s in sorted(directory().values(), key=lambda x: (x["department"], x["name"])):
            if deps and s["department"] not in deps or dept and s["department"] != dept:
                continue
            rows.append({**s, "accounts": [a for a in L.accounts_for(s["key"], s["cadre"], st, types=types)]})
        return {"types": [{"code": t["code"], "name": t["name"], "uses_balance": t["config"]["uses_balance"]} for t in types], "rows": rows,
                "low": st.low_balance}

    @r.get("/api/leave/balances/{key}")
    def balance_one(key: str, user: dict = Depends(staff_only)):
        s = staff_of(key)
        deps = scope_deps(user)
        if deps and s["department"] not in deps:
            raise HTTPException(403, "That faculty member is outside your departments.")
        st = L.get_settings()
        types = L.list_types()
        return {"staff": s, "accounts": L.accounts_for(s["key"], s["cadre"], st, types=types) + L.later_accounts(s["key"], s["cadre"], st, types=types), "ledger": L.ledger(s["key"]),
                "apps": L.list_apps(teacher=s["key"], limit=500)}

    @r.post("/api/leave/balances/{key}/adjust")
    def balance_adjust(key: str, body: AdjustIn, user: dict = Depends(config_only)):
        s = staff_of(key)
        deps = scope_deps(user)
        if deps and s["department"] not in deps:
            raise HTTPException(403, "That faculty member is outside your departments.")
        st = L.get_settings()
        t = L.get_type(body.type_code)
        if not t:
            raise HTTPException(404, "Unknown leave type.")
        ykey = body.year or L.year_key(dt.date.today(), t["config"]["year_basis"], st)
        wrap(lambda: L.adjust(s["key"], s["cadre"], t["code"], ykey, body.days, body.reason, user["username"]))
        return balance_one(key, user)

    # ------------------------------------------------------------ calendar

    @r.get("/api/leave/calendar")
    def leave_calendar(month: str = "", dept: str = "", user: dict = Depends(staff_only)):
        try:
            y, m = (int(x) for x in (month or dt.date.today().strftime("%Y-%m")).split("-"))
            first = dt.date(y, m, 1)
        except ValueError:
            raise HTTPException(400, "month must be YYYY-MM")
        last = dt.date(y, m, calendar.monthrange(y, m)[1])
        deps = scope_deps(user)
        if dept:
            deps = [dept] if not deps or dept in deps else []
        apps_ = L.list_apps(status=["approved", "pending", "clarification"], departments=deps, start=first.isoformat(), end=last.isoformat())
        st = L.get_settings()
        hol = L.holidays_between(first, last)
        days = []
        d = first
        while d <= last:
            iso = d.isoformat()
            people = [{"id": a["id"], "name": a["teacher_name"], "dept": a["department"], "type": a["type_code"], "status": a["status"], "half": a["half"]}
                      for a in apps_ if a["start"] <= iso <= a["end"]]
            per_dept = defaultdict(int)
            for p in people:
                if p["status"] == "approved":
                    per_dept[p["dept"]] += 1
            days.append({"date": iso, "off": L.is_off_day(d, st, hol), "people": people, "clash": any(v >= 2 for v in per_dept.values())})
            d += dt.timedelta(days=1)
        bos = [b for b in L.list_blackouts() if b["start"] <= last.isoformat() and b["end"] >= first.isoformat()]
        return {"month": f"{y}-{m:02d}", "days": days, "blackouts": bos, "first_weekday": first.weekday()}

    # ------------------------------------------------------------ configuration

    @r.get("/api/leave/types")
    def types_list(_: dict = Depends(staff_only)):
        return L.list_types()

    @r.post("/api/leave/types")
    def types_create(body: L.TypeIn, user: dict = Depends(config_only)):
        return wrap(lambda: L.create_type(body, user["username"]))

    @r.put("/api/leave/types/{code}")
    def types_save(code: str, body: TypeSaveIn, user: dict = Depends(config_only)):
        return wrap(lambda: L.update_type(code, body, body.revision, user["username"]))

    @r.post("/api/leave/types/{code}/verify")
    def types_verify(code: str, user: dict = Depends(config_only)):
        return wrap(lambda: L.set_type_state(code, user["username"], verify=True))

    @r.post("/api/leave/types/{code}/enable")
    def types_enable(code: str, user: dict = Depends(config_only)):
        return wrap(lambda: L.set_type_state(code, user["username"], active=True))

    @r.post("/api/leave/types/{code}/disable")
    def types_disable(code: str, user: dict = Depends(config_only)):
        return wrap(lambda: L.set_type_state(code, user["username"], active=False))

    @r.get("/api/leave/settings")
    def settings_get(_: dict = Depends(staff_only)):
        return L.get_settings()

    @r.put("/api/leave/settings")
    def settings_put(body: L.LeaveSettings, user: dict = Depends(config_only)):
        old = L.get_settings()
        L.save_settings(body)
        store.audit(user["username"], "leave_settings_changed", {"before": old.model_dump(), "after": body.model_dump()})
        if (old.weekly_offs, old.off_saturdays) != (body.weekly_offs, body.off_saturdays):
            calendar_changed(None, None, user["username"])
        return body

    def calendar_changed(a: Optional[str], b: Optional[str], actor: str) -> None:
        """Holidays / weekly offs changed: recount the days of leave they touch, then re-check every arrangement."""
        try:
            L.recount_calendar(a, b, actor)
        except Exception as e:
            print(f"recount failed: {e}", flush=True)
        reconcile(None, actor, a, b)

    @r.get("/api/leave/holidays")
    def holidays(year: Optional[int] = None, _: dict = Depends(staff_only)):
        return L.list_holidays(year)

    @r.post("/api/leave/holidays")
    def holiday_add(body: HolidayIn, user: dict = Depends(config_only)):
        wrap(lambda: L.add_holiday(body.date, body.name, user["username"]))
        calendar_changed(body.date, body.date, user["username"])
        return L.list_holidays()

    @r.post("/api/leave/holidays/bulk")
    def holiday_bulk(body: HolidayBulk, user: dict = Depends(config_only)):
        """One holiday per line: 2026-12-25 Christmas   (also 25-12-2026, comma or tab separated)."""
        added, bad = 0, []
        for line in body.text.splitlines():
            line = line.strip()
            if not line:
                continue
            parts = [p.strip() for p in line.replace("\t", ",").split(",", 1)] if ("," in line or "\t" in line) else line.split(None, 1)
            ds, name = parts[0], (parts[1] if len(parts) > 1 else "Holiday")
            try:
                if len(ds) == 10 and ds[2] in "-/." and ds[5] in "-/.":
                    ds = f"{ds[6:]}-{ds[3:5]}-{ds[:2]}"
                L.add_holiday(ds.replace("/", "-").replace(".", "-"), name, user["username"])
                added += 1
            except L.LeaveError:
                bad.append(line)
        if added:
            calendar_changed(None, None, user["username"])
        return {"added": added, "bad": bad, "holidays": L.list_holidays()}

    @r.delete("/api/leave/holidays/{hid}")
    def holiday_del(hid: int, user: dict = Depends(config_only)):
        row = next((h for h in L.list_holidays() if h["id"] == hid), None)
        L.delete_holiday(hid, user["username"])
        if row:
            calendar_changed(row["date"], row["date"], user["username"])
        return L.list_holidays()

    @r.get("/api/leave/blackouts")
    def blackouts(_: dict = Depends(staff_only)):
        return L.list_blackouts()

    @r.post("/api/leave/blackouts")
    def blackout_add(body: BlackoutIn, user: dict = Depends(config_only)):
        wrap(lambda: L.add_blackout(body.start, body.end, body.name, body.mode, body.types, user["username"]))
        return L.list_blackouts()

    @r.delete("/api/leave/blackouts/{bid}")
    def blackout_del(bid: int, user: dict = Depends(config_only)):
        L.delete_blackout(bid, user["username"])
        return L.list_blackouts()

    @r.put("/api/users/{uid}/departments")
    def user_departments(uid: int, body: DeptIn, user: dict = Depends(config_only)):
        target = store.get_user_by_id(uid)
        if not target or target["role"] != "admin":
            raise HTTPException(400, "Departments are set on HOD (admin) accounts.")
        if user["role"] != "superadmin":
            raise HTTPException(403, "Only the super admin sets which departments an HOD approves.")
        store.set_departments(uid, [d.strip() for d in body.departments if d.strip()])
        store.audit(user["username"], "hod_departments_set", {"user": target["username"], "departments": body.departments})
        return {"ok": True}

    # ------------------------------------------------------------ reports

    REPORTS = {
        "applications": "Leave applications", "individual": "Individual leave history", "department": "Department-wise leave utilisation",
        "type": "Leave type-wise utilisation", "monthly": "Monthly leave report", "annual": "Annual leave report (faculty × leave type)",
        "pending": "Pending leave applications", "rejected": "Rejected leave applications", "lwp": "Leave without pay", "low_balance": "Faculty with low leave balance",
        "substitutes": "Substitution duty by teacher", "arrangements": "Class arrangements (who covered whom)",
    }

    def report_data(kind: str, user: dict, dept: str, teacher: str, type_: str, start: str, end: str, status: str) -> tuple[str, str, list[str], list[list]]:
        if kind not in REPORTS:
            raise HTTPException(404, "Unknown report.")
        today = dt.date.today()
        start = start or f"{today.year}-01-01"
        end = end or f"{today.year}-12-31"
        deps = scope_deps(user)
        if dept:
            if deps and dept not in deps:
                raise HTTPException(403, "That department is outside your scope.")
            deps = [dept]
        sub = f"{L.parse_date(start).strftime('%d-%m-%Y')} to {L.parse_date(end).strftime('%d-%m-%Y')}" + (f" · {dept}" if dept else "") + (f" · {type_}" if type_ else "")
        if kind in ("substitutes", "arrangements"):
            title = REPORTS[kind]
            with store.conn() as c:
                got = [dict(x) for x in c.execute(
                    "SELECT s.*, a.teacher_name, a.teacher_key, a.department FROM leave_subs s JOIN leave_apps a ON a.id = s.app_id "
                    "WHERE a.status='approved' AND s.status='confirmed' AND s.date BETWEEN ? AND ? ORDER BY s.date, s.start_min, s.period", (start, end)).fetchall()]
            got = [x for x in got if (not deps or x["department"] in deps or not x["department"]) and (not teacher or teacher.lower() in (x["teacher_key"].lower(), (x["substitute_key"] or "").lower()))]
            if kind == "arrangements":
                out = []
                for x in got:
                    info = json.loads(x.get("info") or "{}")
                    out.append([dt.date.fromisoformat(x["date"]).strftime("%d-%m-%Y"), info.get("day", ""), info.get("periods_text", ""), info.get("time", ""), x["label"], x["sections"],
                                x["teacher_name"], x["substitute_name"] or "", "Automatic" if x["source"] == "auto" else "Chosen by hand"])
                return title, sub, ["Date", "Day", "Period", "Time", "Class / duty", "Section(s)", "Absent teacher", "Covered by", "How"], out
            agg = defaultdict(lambda: {"name": "", "classes": 0, "exams": 0, "periods": 0, "auto": 0})
            for x in got:
                a_ = agg[x["substitute_key"].lower()]
                a_["name"] = x["substitute_name"] or x["substitute_key"]
                if x["kind"] == "exam":
                    a_["exams"] += 1
                else:
                    a_["classes"] += 1
                    a_["periods"] += x["duration"] or 1
                a_["auto"] += 1 if x["source"] == "auto" else 0
            return title, sub, ["Teacher", "Classes covered", "Periods", "Exam duties covered", "Allotted automatically"], \
                [[v["name"], str(v["classes"]), float(v["periods"]), str(v["exams"]), str(v["auto"])] for v in sorted(agg.values(), key=lambda v: (-(v["classes"] + v["exams"]), v["name"]))]
        stat = {"pending": ["pending", "clarification"], "rejected": ["rejected"], "lwp": ["approved"]}.get(kind)
        if kind in ("applications", "individual") and status:
            stat = [s for s in status.split(",") if s]
        if kind == "individual" and not teacher:
            raise HTTPException(400, "Choose a faculty member.")
        rows = L.list_apps(teacher=teacher or None, status=stat, departments=deps, type_code=type_ or None, start=start, end=end, limit=10000)
        if kind == "lwp":
            rows = [a for a in rows if not a["paid"]]
        title = REPORTS[kind]
        if kind in ("applications", "individual", "pending", "rejected", "lwp"):
            cols = ["Ref / No.", "Faculty", "Department", "Leave", "From", "To", "Days", "Status", "Applied", "Remarks"]
            out = []
            for a in rows:
                last = ""
                if a["status"] in ("rejected", "clarification", "cancelled"):
                    with store.conn() as c:
                        h = c.execute("SELECT comment FROM leave_actions WHERE app_id=? AND action IN ('rejected','clarification','cancelled') ORDER BY id DESC LIMIT 1", (a["id"],)).fetchone()
                    last = h["comment"] if h else ""
                out.append([a["ref_no"] or f"LA-{a['id']:05d}", a["teacher_name"], a["department"], a["type_code"] + (f" ({a['half']})" if a["half"] else ""),
                            a["start"], a["end"], float(a["days"]), a["status"].capitalize(), dt.date.fromtimestamp(a["created_at"]).isoformat(), last or a["reason"][:80]])
            if kind == "individual" and rows:
                title = f"{title} — {rows[0]['teacher_name']}"
            return title, sub, cols, out
        approved = [a for a in rows if a["status"] == "approved"]
        if kind == "department":
            codes = sorted({a["type_code"] for a in approved})
            agg = defaultdict(lambda: defaultdict(float))
            people = defaultdict(set)
            for a in approved:
                agg[a["department"] or "—"][a["type_code"]] += a["days"]
                people[a["department"] or "—"].add(a["teacher_key"].lower())
            cols = ["Department", "Faculty on leave"] + codes + ["Total days"]
            return title, sub, cols, [[d, str(len(people[d]))] + [float(agg[d][c]) for c in codes] + [float(sum(agg[d].values()))] for d in sorted(agg)]
        if kind == "type":
            agg = defaultdict(lambda: {"n": 0, "days": 0.0, "people": set(), "name": ""})
            for a in approved:
                x = agg[a["type_code"]]
                x["n"] += 1
                x["days"] += a["days"]
                x["people"].add(a["teacher_key"].lower())
                x["name"] = a["type_name"]
            cols = ["Code", "Leave type", "Applications approved", "Faculty", "Total days", "Average days"]
            return title, sub, cols, [[c, x["name"], str(x["n"]), str(len(x["people"])), float(x["days"]), float(round(x["days"] / x["n"], 2))] for c, x in sorted(agg.items())]
        if kind == "monthly":
            st = L.get_settings()
            codes = sorted({a["type_code"] for a in approved})
            agg = defaultdict(lambda: defaultdict(float))
            for a in approved:
                t = L.get_type(a["type_code"])
                mode = t["config"]["count"] if t else "calendar"
                _, br = L.count_days(L.parse_date(a["start"]), L.parse_date(a["end"]), mode, "", st)
                per = 0.5 if a["half"] else 1.0
                for x in br:
                    if x["counted"] and start <= x["date"] <= end:
                        agg[x["date"][:7]][a["type_code"]] += per
            cols = ["Month"] + codes + ["Total days"]
            return title, sub, cols, [[dt.date.fromisoformat(m + "-01").strftime("%B %Y")] + [float(agg[m][c]) for c in codes] + [float(sum(agg[m].values()))] for m in sorted(agg)]
        if kind == "annual":
            codes = sorted({a["type_code"] for a in approved})
            agg = defaultdict(lambda: defaultdict(float))
            who = {}
            for a in approved:
                agg[a["teacher_key"].lower()][a["type_code"]] += a["days"]
                who[a["teacher_key"].lower()] = (a["teacher_name"], a["department"])
            cols = ["Faculty", "Department"] + codes + ["Total days", "Without pay"]
            lwp = defaultdict(float)
            for a in approved:
                if not a["paid"]:
                    lwp[a["teacher_key"].lower()] += a["days"]
            return title, sub, cols, [[who[k][0], who[k][1]] + [float(agg[k][c]) for c in codes] + [float(sum(agg[k].values())), float(lwp[k])]
                                      for k in sorted(agg, key=lambda k: who[k])]
        # low balance
        st = L.get_settings()
        types = [t for t in L.list_types(active_only=True) if t["config"]["uses_balance"] and (not type_ or t["code"] == type_)]
        out = []
        for s in sorted(directory().values(), key=lambda x: (x["department"], x["name"])):
            if deps and s["department"] not in deps or teacher and s["key"].lower() != teacher.lower():
                continue
            for a in L.accounts_for(s["key"], s["cadre"], st, types=types):
                credited = a["allocated"] + a["carried"] + a["adjusted"]
                if a["eligible"] and a["available"] is not None and credited > 0 and a["available"] <= st.low_balance:
                    out.append([s["name"], s["department"], a["code"], a["year"], float(a["allocated"] + a["carried"] + a["adjusted"]), float(a["used"]),
                                float(a["pending"]), float(a["available"])])
        return title, f"Available balance ≤ {st.low_balance:g} day(s) · as on {today.strftime('%d-%m-%Y')}", \
            ["Faculty", "Department", "Leave", "Year", "Credited", "Used", "Pending", "Available"], out

    @r.get("/api/leave/reports/{kind}")
    def report(kind: str, dept: str = "", teacher: str = "", type: str = "", start: str = "", end: str = "", status: str = "", format: str = "json",
               user: dict = Depends(staff_only)):
        title, sub, cols, rows = wrap(lambda: report_data(kind, user, dept, teacher, type, start, end, status))
        fname = f"{kind}_{dt.date.today().isoformat()}"
        if format == "xlsx":
            return Response(_xlsx(title, sub, cols, rows), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                            headers={"Content-Disposition": f'attachment; filename="Leave_{fname}.xlsx"'})
        if format == "pdf":
            from .leave_pdf import report_pdf
            return Response(report_pdf(L.get_settings(), title, sub, cols, rows), media_type="application/pdf",
                            headers={"Content-Disposition": f'attachment; filename="Leave_{fname}.pdf"'})
        return {"title": title, "subtitle": sub, "columns": cols, "rows": rows, "reports": REPORTS}

    def _xlsx(title: str, sub: str, cols: list[str], rows: list[list]) -> bytes:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

        lh = L.get_settings().letterhead
        wb = Workbook()
        ws = wb.active
        ws.title = "Report"
        n = max(1, len(cols))
        for i, (text, font) in enumerate([(lh.institution.upper(), Font(bold=True, size=13)), (title, Font(bold=True, size=11)), (sub, Font(italic=True, size=9))], 1):
            ws.cell(i, 1, text).font = font
            ws.merge_cells(start_row=i, start_column=1, end_row=i, end_column=n)
            ws.cell(i, 1).alignment = Alignment(horizontal="center")
        thin = Side(style="thin", color="999999")
        for j, c in enumerate(cols, 1):
            cell = ws.cell(5, j, c)
            cell.font = Font(bold=True)
            cell.fill = PatternFill("solid", fgColor="E3E9F0")
            cell.border = Border(top=thin, bottom=thin, left=thin, right=thin)
            ws.column_dimensions[cell.column_letter].width = max(10, min(40, len(c) + 4))
        for i, row in enumerate(rows, 6):
            for j, v in enumerate(row, 1):
                cell = ws.cell(i, j, v)
                cell.border = Border(top=thin, bottom=thin, left=thin, right=thin)
        ws.freeze_panes = "A6"
        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue()

    # ------------------------------------------------------------ class arrangements

    @r.get("/api/leave/arrangements")
    def arrangements(date: str = "", user: dict = Depends(staff_only)):
        d = L.parse_date(date) if date else dt.date.today()
        deps = scope_deps(user)
        rows = []
        for x in L.day_arrangements(d.isoformat()):
            if deps and x["department"] not in deps:
                continue
            x["info"] = json.loads(x.get("info") or "{}")
            rows.append(x)
        away = [x for x in L.on_leave(d.isoformat())]
        return {"date": d.isoformat(), "weekday": d.strftime("%A"), "rows": rows, "on_leave": away,
                "unfilled": sum(1 for x in rows if not x["substitute_key"]), "institution": L.get_settings().letterhead.institution}

    @r.get("/api/leave/me/covers")
    def my_covers(days: int = 90, user: dict = Depends(current_user)):
        s = me_staff(user)
        today = dt.date.today()
        rows = L.cover_rows(s["key"], today.isoformat(), (today + dt.timedelta(days=max(1, min(days, 366)))).isoformat())
        for x in rows:
            x["info"] = json.loads(x.get("info") or "{}")
        return rows

    @scoped
    def day_view(s: dict, a: dt.date, b: dt.date) -> dict:
        """What really happens on each day: the classes that take place (none on a holiday, on own leave or during the students' examination),
        the exam duties, and the classes taken for colleagues."""
        lst, hol = L.get_settings(), L.holidays_between(a, b)
        dates = [a + dt.timedelta(days=i) for i in range((b - a).days + 1)]
        own = L.list_apps(teacher=s["key"], status=["approved"], start=a.isoformat(), end=b.isoformat())
        subjects: dict[str, str] = {}
        for o in term_options(s["key"]) or [s]:
            for x in lt(o["term_id"])[1].subjects:
                subjects.setdefault(x.short or x.code, x.name)
        name = lambda label: subjects.get(label) or subjects.get(re.sub(r"-B\d+$", "", label or "")) or label or ""
        off = {d.isoformat(): L.is_off_day(d, lst, hol) or "" for d in dates}
        leave: dict[str, dict] = {}
        want: dict[str, list[dt.date]] = {"": [], "FN": [], "AN": []}  # the part of the day that is still the teacher's own
        for d in dates:
            iso = d.isoformat()
            mine = [x for x in own if x["start"] <= iso <= x["end"]]
            if mine:
                full = next((x for x in mine if not x["half"]), None)
                x = full or mine[0]
                half = "" if full or len({y["half"] for y in mine}) > 1 else x["half"]
                leave[iso] = {"id": x["id"], "code": x["type_code"], "name": x["type_name"], "half": half}
                if half:
                    want["AN" if half == "FN" else "FN"].append(d)
            else:
                want[""].append(d)
        items: dict[str, list[dict]] = defaultdict(list)
        for half, ds in want.items():
            for sl, _, _ in slots_for(s["key"], ds, half)[0] if ds else []:
                if sl.kind == "class" and off[sl.date]:
                    continue
                x = {"kind": sl.kind, "start": sl.start, "end": sl.end, "period": sl.period, "duration": sl.duration, "periods_text": sl.periods_text, "label": sl.label, "name": name(sl.label),
                     "sections": sl.sections_text, "rooms": sl.rooms_text, "lab": sl.lab, "for": "", "test": "", "role": ""}
                m = re.fullmatch(r"(.*): (.*) \(([^()]*)\)", sl.label) if sl.kind == "exam" else None
                if m:
                    x.update(test=m[1], label=m[2], name=name(m[2]), role=m[3])
                items[sl.date].append(x)
        for x in L.cover_rows(s["key"], a.isoformat(), b.isoformat()):
            i = json.loads(x.get("info") or "{}")
            if x["kind"] != "exam" and off[x["date"]]:
                continue
            m = re.fullmatch(r"(.*): (.*) \(([^()]*)\)", x["label"]) if x["kind"] == "exam" else None
            label = m[2] if m else x["label"]
            items[x["date"]].append({"kind": "cover", "start": x["start_min"], "end": x["end_min"], "period": x["period"], "duration": x["duration"], "periods_text": i.get("periods_text", ""), "label": label, "name": name(label),
                                     "sections": x["sections"], "rooms": i.get("rooms_text", ""), "lab": bool(i.get("lab")), "for": x["absent_name"], "test": m[1] if m else "", "role": m[3] if m else ""})
        return {"days": [{"date": k, "off": v, "leave": leave.get(k), "items": sorted(items[k], key=lambda x: (x["start"] or 0, x["kind"]))} for k, v in off.items()], "subjects": subjects}

    @r.get("/api/leave/me/days")
    def my_days(start: str, end: str, user: dict = Depends(current_user)):
        s = me_staff(user)

        def go():
            a, b = L.parse_date(start), L.parse_date(end)
            if b < a or (b - a).days > 62:
                raise L.LeaveError("Choose at most two months, the first day first.")
            return day_view(s, a, b)
        return wrap(go)

    @r.get("/api/leave/me/requests/answered")
    def my_answered(user: dict = Depends(current_user)):
        return cover.answered(me_staff(user)["key"])

    def _set_email(uid: int, email: str, actor: dict) -> dict:
        email = (email or "").strip()
        if email and not mailer.valid_address(email):
            raise HTTPException(400, "That is not an e-mail address.")
        store.set_email(uid, email)
        store.audit(actor["username"], "email_set", {"user": uid})
        return {"email": email}

    @r.put("/api/leave/me/email")
    def my_email(body: EmailIn, user: dict = Depends(current_user)):
        return _set_email(user["id"], body.email, user)

    @r.put("/api/users/{uid}/email")
    def user_email(uid: int, body: EmailIn, user: dict = Depends(staff_only)):
        # an address receives the approval links, so only its owner or the super admin may set it
        if uid != user["id"] and user["role"] != "superadmin":
            raise HTTPException(403, "Only the super admin can set another person's e-mail address.")
        if not store.get_user_by_id(uid):
            raise HTTPException(404, "No such user.")
        return _set_email(uid, body.email, user)

    # ------------------------------------------------------------ mail settings and the one-click page

    def mail_state() -> dict:
        accounts = [{"id": u["id"], "username": u["username"], "role": u["role"], "email": u.get("email", ""), "departments": L.user_departments(u)}
                    for u in store.list_users_full() if u["role"] in ("admin", "principal", "superadmin")]
        return {"settings": mailer.public(), "accounts": accounts, "log": mailer.recent(80)}

    @r.get("/api/leave/mail")
    def mail_get(_: dict = Depends(config_only)):
        return mail_state()

    @r.put("/api/leave/mail")
    def mail_put(body: mailer.MailConfig, user: dict = Depends(config_only)):
        if body.public_url and not body.public_url.lower().startswith(("http://", "https://")):
            raise HTTPException(400, "The website address must start with https://")
        mailer.save(body)
        store.audit(user["username"], "mail_settings_changed", {"host": body.host, "enabled": body.enabled})
        return mail_state()

    @r.post("/api/leave/mail/test")
    def mail_test(body: MailTest, _: dict = Depends(config_only)):
        ok, msg = mailer.test_message(body.to.strip())
        return {"ok": ok, "message": msg, "log": mailer.recent(30)}

    def _mail_page(title: str, lines: list[str], form: str = "", status: int = 200) -> HTMLResponse:
        import html as _h
        body = "".join(f"<p>{_h.escape(x)}</p>" for x in lines)
        page = (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{_h.escape(title)}</title>'
                '<style>body{font-family:Segoe UI,Arial,sans-serif;background:#eef1f5;margin:0;color:#222}header{background:#1f3b66;color:#fff;padding:14px 22px;font-size:16px}'
                'main{max-width:560px;margin:26px auto;background:#fff;border:1px solid #cfd6df;padding:22px}h1{font-size:18px;color:#1f3b66;margin:0 0 12px}'
                'p{line-height:1.5;margin:0 0 10px}dt{color:#555;float:left;clear:left;width:120px}dd{margin:0 0 6px 130px;font-weight:600}'
                'button{padding:9px 24px;background:#1f3b66;color:#fff;border:0;font-size:14px;cursor:pointer}button.red{background:#9b1c1c}textarea{width:100%;box-sizing:border-box;padding:7px;font:inherit}'
                '</style></head><body><header>PDA Timetable &middot; Leave</header><main>'
                f'<h1>{_h.escape(title)}</h1>{body}{form}</main></body></html>')
        return HTMLResponse(page, status_code=status)

    def _mail_target(token: str):
        d = mailer.read_action_token(token)
        if not d:
            return None, None, _mail_page("This link is not valid", ["The link has expired or was copied incompletely. Open the timetable system and decide the application there."], status=400)
        app, user = L.get_app(d["a"]), store.get_user_by_id(d["u"])
        if not app or not user:
            return None, None, _mail_page("Application not found", ["This leave application no longer exists."], status=404)
        if app["revision"] != d["r"] or not L.can_act(app, user):
            return None, None, _mail_page("Already dealt with", [f"The application of {app['teacher_name']} has been decided or changed since this mail was sent.", "Open the timetable system to see its present state."], status=409)
        return d, (app, user), None

    @r.get("/leave-mail/{token}")
    def mail_link(token: str):
        d, got, err = _mail_target(token)
        if err:
            return err
        app, user = got
        import html as _h
        facts = "".join(f"<dt>{_h.escape(k)}</dt><dd>{_h.escape(v)}</dd>" for k, v in app_facts(app))
        if d["k"] == "approve":
            form = f'<dl>{facts}</dl><form method="post"><button type="submit">Approve this leave</button></form>'
            head = f"Approve the leave of {app['teacher_name']}?"
        else:
            form = (f'<dl>{facts}</dl><form method="post"><p><label>Reason for rejecting (the teacher will read it)</label></p>'
                    '<textarea name="reason" rows="3" minlength="5" maxlength="500" required></textarea><p><button class="red" type="submit">Reject this leave</button></p></form>')
            head = f"Reject the leave of {app['teacher_name']}?"
        return _mail_page(head, [f"You are deciding as {user['username']}."], form)

    @r.post("/leave-mail/{token}")
    def mail_decide(token: str, reason: str = Form("")):
        d, got, err = _mail_target(token)
        if err:
            return err
        app, user = got
        try:
            if d["k"] == "approve":
                res = L.approve(app["id"], app["revision"], user, "Approved from the e-mail link")
                out = finish_approval(app["id"], user, res)
                store.audit(user["username"], "leave_mail_approve", {"app": app["id"]})
                arr = out.get("arrangement") or {}
                lines = ["The leave is approved and the teacher has been told."] if res["final"] else ["Recommended and forwarded to the principal."]
                if res["final"] and arr.get("slots"):
                    lines.append(f"{arr['assigned']} of {arr['slots']} class(es)/duties were given to free colleagues automatically." + (f" {arr['unfilled']} need your decision in the application." if arr["unfilled"] else ""))
                return _mail_page("Approved", lines)
            if len(reason.strip()) < 5:
                return _mail_page("Reason needed", ["Go back and write the reason (at least 5 characters)."], status=400)
            a = L.reject(app["id"], app["revision"], user, reason.strip())
            notify_teacher(a, f"Leave not approved: {a['type_name']}", f"{a['start']} to {a['end']}. Reason: {reason.strip()}")
            release(cover.of_app(app["id"]), f"The leave of {a['teacher_name']} was not approved.")
            store.audit(user["username"], "leave_mail_reject", {"app": app["id"]})
            return _mail_page("Rejected", ["The leave is rejected and the teacher has been told the reason."])
        except (L.LeaveError, store.Conflict) as e:
            return _mail_page("Not done", [str(e)], status=409)

    @r.get("/cover-mail/{token}")
    def cover_link(token: str):
        d = mailer.read_cover_token(token)
        if not d:
            return _mail_page("This link is not valid", ["The link has expired or was copied incompletely. Open the timetable system and answer there."], status=400)
        rows = [x for x in (cover.get(i) for i in d["c"]) if x and x["colleague_key"].lower() == d["t"].lower()]
        live = [x for x in rows if x["status"] == "asked"]
        if not live:
            return _mail_page("Already answered", ["This request has been answered, or a teacher has been found. Nothing more is needed."], status=409)
        form = ('<form method="post"><p><label>Message (optional)</label></p><textarea name="note" rows="2" maxlength="300"></textarea>'
                '<p><button type="submit" name="answer" value="yes">I will take ' + ("this class" if len(live) == 1 else f"all {len(live)} classes") + '</button> '
                '<button class="red" type="submit" name="answer" value="no">I cannot</button></p></form>')
        return _mail_page(f"{live[0]['asker_name']} asks you to take {len(live)} class(es)", [req_text(x) for x in live] + (["To accept only some of them, open the timetable system."] if len(live) > 1 else []), form)

    @r.post("/cover-mail/{token}")
    def cover_answer(token: str, answer_: str = Form("", alias="answer"), note: str = Form("")):
        d = mailer.read_cover_token(token)
        if not d or answer_ not in ("yes", "no"):
            return _mail_page("This link is not valid", ["Open the timetable system and answer there."], status=400)
        ids = [i for i in d["c"] if (cover.get(i) or {}).get("status") == "asked"]
        if not ids:
            return _mail_page("Already answered", ["This request has been answered, or a teacher has been found."], status=409)
        try:
            res = answer(d["t"], ids, answer_ == "yes", note[:300])
        except L.LeaveError as e:
            return _mail_page("Not done", [str(e)], status=409)
        if not res["done"]:
            return _mail_page("Not done", res["problems"], status=409)
        return _mail_page("Thank you", [("You have agreed to take " if answer_ == "yes" else "You have declined ") + f"{res['done']} class(es). The teacher has been told."] + res["problems"])

    return r
