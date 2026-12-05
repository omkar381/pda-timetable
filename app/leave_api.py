"""HTTP API of the leave module. ``build_router`` is called by main.py with the shared helpers."""
from __future__ import annotations

import calendar
import datetime as dt
import io
import json
from collections import defaultdict
from typing import Callable, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field, ValidationError

from . import leave as L
from . import store
from .cie import LAB_CADRES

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


class SubIn(BaseModel):
    date: str
    period: int
    key: Optional[str] = None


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

    def directory() -> dict[str, dict]:
        out: dict[str, dict] = {}
        for t in store.list_terms():  # newest first
            try:
                term, data = H.load_term(t["id"])
            except HTTPException:
                continue
            for x in data.teachers:
                key = (x.short or x.name).strip()
                if key.lower() in out:
                    continue
                out[key.lower()] = {"key": key, "name": x.name, "designation": x.designation or x.cadre, "cadre": x.cadre,
                                    "department": (x.department or data.settings.department or "").strip(), "emp_id": x.emp_id,
                                    "term_id": t["id"], "teacher_id": x.id}
        return out

    def staff_of(key: str) -> dict:
        s = directory().get((key or "").lower())
        if not s:
            raise HTTPException(404, "This faculty member is not in any term. Add them on the Faculty page first.")
        return s

    def pick_tt(term_id: int) -> Optional[dict]:
        tts = store.list_timetables(term_id)
        return next((t for t in tts if t["status"] == "final"), None) or next((t for t in tts if t["published"]), None)

    def impact(staff: dict, a: dt.date, b: dt.date, half: str) -> tuple[list[dict], Optional[str]]:
        """Classes of the teacher on the leave dates, each with free colleagues who could take it."""
        try:
            _, data = H.load_term(staff["term_id"])
        except HTTPException:
            return [], None
        pick = pick_tt(staff["term_id"])
        if not pick:
            return [], None
        tt = H.load_tt(pick["id"])
        flats, _, _ = H.tt_flats(data, tt)
        st = data.settings
        lst = L.get_settings()
        dayidx = {}
        for i, name in enumerate(st.days):
            for wd in range(7):
                if name.strip().lower()[:3] == calendar.day_abbr[wd].lower():
                    dayidx[wd] = i
        long_break = next((i for i, p in enumerate(st.periods) if p.break_after == "long"), len(st.periods) // 2 - 1)
        tid = staff["teacher_id"]
        busy = defaultdict(set)
        day_load = defaultdict(int)
        for f in flats:
            for t in f.teachers:
                day_load[(t, f.day)] += f.duration
                for p in f.periods():
                    busy[(f.day, p)].add(t)
        names = {s.id: s.name for s in data.sections}
        rooms = {x.id: x.name for x in data.rooms}
        rtype = {x.id: x.type for x in data.rooms}
        hol = L.holidays_between(a, b)
        out = []
        d = a
        while d <= b:
            di = dayidx.get(d.weekday())
            if di is not None and not L.is_off_day(d, lst, hol):
                away = {x["teacher_key"].lower() for x in L.on_leave(d.isoformat())}
                seen = set()
                for f in sorted((f for f in flats if tid in f.teachers and f.day == di), key=lambda f: f.period):
                    if (f.period, f.label) in seen:
                        continue
                    seen.add((f.period, f.label))
                    if half == "FN" and f.period > long_break or half == "AN" and f.period <= long_break:
                        continue
                    free = []
                    is_lab = any(rtype.get(x) == "lab" for x in f.rooms if x) or "lab" in (f.label or "").lower()
                    for t in data.teachers:
                        k = (t.short or t.name).strip()
                        if not is_lab and t.cadre.strip().lower() in LAB_CADRES:
                            continue  # lab staff take laboratory sessions only
                        if t.id == tid or k.lower() in away or any(t.id in busy[(di, p)] or [di, p] in t.unavailable for p in f.periods()):
                            continue
                        free.append({"key": k, "name": t.name, "load": day_load[(t.id, di)]})
                    free.sort(key=lambda x: (x["load"], x["name"]))
                    p0, p1 = st.periods[f.period], st.periods[min(len(st.periods) - 1, f.period + f.duration - 1)]
                    out.append({"date": d.isoformat(), "day": st.days[di], "period": f.period, "duration": f.duration,
                                "periods_text": f"P{p0.label}" + (f"–{p1.label}" if f.duration > 1 else ""), "time": f"{p0.start}–{p1.end}",
                                "label": f.label, "sections_text": ", ".join(names.get(s, "?") for s in f.sections),
                                "rooms_text": ", ".join(rooms.get(x, "") for x in f.rooms if x), "free": free[:10]})
            d += dt.timedelta(days=1)
        return out, pick["name"]

    def _check(staff: dict, body: L.AppIn, n_files: int, skip: Optional[int] = None) -> tuple[dict, list[dict], Optional[str]]:
        res = L.check(staff, body, n_files, skip_app=skip)
        a, b = L.parse_date(body.start), L.parse_date(body.end)
        imp, ttname = impact(staff, a, b, body.half) if (b - a).days <= 62 else ([], None)
        res["impact"], res["timetable"] = imp, ttname
        missing = [i for i in imp if not body.substitutes.get(f"{i['date']}|{i['period']}")]
        if imp and missing:
            res["warnings"].append(f"{len(missing)} of {len(imp)} class(es) have no substitute proposed yet; the HOD will arrange them.")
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

    def notify_new(app: dict, verb: str = "New") -> None:
        L.notify(L.approvers_for(app), f"{verb} leave application: {app['teacher_name']}",
                 f"{app['type_name']} · {app['start']} to {app['end']} · {app['days']:g} day(s)", f"#/leave/app/{app['id']}")

    def notify_teacher(app: dict, title: str, body: str = "") -> None:
        L.notify(L.teacher_user_ids(app["teacher_key"]), title, body or f"{app['type_name']} · {app['start']} to {app['end']}", "#/leave")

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

    # ------------------------------------------------------------ teacher (faculty PWA)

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
        return {"staff": s, "accounts": [a for a in L.accounts_for(s["key"], s["cadre"], st) if a["eligible"]],
                "types": [t for t in public_types() if L.eligible(t, s["cadre"])], "apps": L.list_apps(teacher=s["key"], limit=300),
                "holidays": [h for h in L.list_holidays() if h["date"] >= today.isoformat()][:15],
                "blackouts": [b for b in L.list_blackouts() if b["end"] >= today.isoformat()]}

    @r.post("/api/leave/me/preview")
    def my_preview(body: L.AppIn, attachments: int = 0, skip: Optional[int] = None, user: dict = Depends(current_user)):
        s = me_staff(user)
        return wrap(lambda: _check(s, body, attachments, skip)[0])

    @r.post("/api/leave/me/apply")
    async def my_apply(data: str = Form(...), files: list[UploadFile] = File(default=[]), user: dict = Depends(current_user)):
        s = me_staff(user)
        body = _parse(data)
        try:
            ups = await _files(files)
            return _submit(s, body, ups, user)
        except L.LeaveError as e:
            raise HTTPException(e.status, str(e))

    def _submit(s: dict, body: L.AppIn, ups: list, user: dict) -> dict:
        res, imp, _ = _check(s, body, len(ups))
        app_id = L.create_app(s, body, user, imp, res)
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
        return a

    @r.post("/api/leave/me/apps/{app_id}/resubmit")
    async def my_resubmit(app_id: int, revision: int, data: str = Form(...), files: list[UploadFile] = File(default=[]), user: dict = Depends(current_user)):
        s = me_staff(user)
        body = _parse(data)
        try:
            ups = await _files(files)
            old = L.app_detail(app_id)
            have = len([f for f in old["files"] if f["kind"] == "attachment"])
            res, imp, _ = _check(s, body, have + len(ups), skip=app_id)
            a = L.resubmit(app_id, revision, s, body, user, imp, res)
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

    class ReadIn(BaseModel):
        id: Optional[int] = None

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

    @r.get("/api/leave/overview")
    def overview(user: dict = Depends(staff_only)):
        today = dt.date.today().isoformat()
        deps = scope_deps(user)
        apps = L.list_apps(departments=deps, status=["pending", "clarification", "approved"], end=None)
        mine = [a for a in apps if L.can_act(a, user)]
        on = [a for a in apps if a["status"] == "approved" and a["start"] <= today <= a["end"]]
        up = sorted([a for a in apps if a["status"] == "approved" and a["start"] > today], key=lambda a: a["start"])[:20]
        types = L.list_types()
        return {"to_act": mine, "on_leave_today": on, "upcoming": up, "pending_total": len([a for a in apps if a["status"] in L.OPEN]),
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
        st = L.get_settings()
        t = L.get_type(a["type_code"])
        a["account"] = L.account(a["teacher_key"], a["cadre"], t, a["year_key"], st) if t else None
        a["type_config"] = t["config"] if t else None
        # fresh list of free colleagues for each affected class (the timetable may have changed)
        s = directory().get(a["teacher_key"].lower())
        if s and a["status"] in L.OPEN + ("approved",):
            live, ttname = impact(s, L.parse_date(a["start"]), L.parse_date(a["end"]), a["half"])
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

    @r.post("/api/leave/apps/{app_id}/approve")
    def app_approve(app_id: int, body: Decision, user: dict = Depends(staff_only)):
        res = _decide(app_id, user, lambda: L.approve(app_id, body.revision, user, body.comment))
        a = res["app"]
        pdf_error = None
        if res["final"]:
            try:
                generate_order(app_id, user)
            except Exception as e:  # the approval stands; the order can be generated again from the application
                pdf_error = f"The leave is approved, but the sanction order could not be made: {e}"
                L.log_document(app_id, user["username"], user["role"], pdf_error)
            notify_teacher(a, f"Leave approved: {a['type_name']}", f"{a['start']} to {a['end']} · {a['days']:g} day(s). The sanction order is ready.")
            subs = [s for s in L.app_detail(app_id)["substitutes"] if s["substitute_key"]]
            for s in subs:
                L.notify(L.teacher_user_ids(s["substitute_key"]), "Class arrangement",
                         f"Please take {s['label']} ({s['sections']}) on {s['date']} period {s['period'] + 1} for {a['teacher_name']}.", "#/")
        else:
            notify_new(a, "Forwarded")
            notify_teacher(a, f"Leave recommended by the HOD: {a['type_name']}", "Waiting for the principal's approval.")
        return {"app": L.get_app(app_id), "final": res["final"], "pdf_error": pdf_error}

    @r.post("/api/leave/apps/{app_id}/reject")
    def app_reject(app_id: int, body: Decision, user: dict = Depends(staff_only)):
        a = _decide(app_id, user, lambda: L.reject(app_id, body.revision, user, body.comment))
        notify_teacher(a, f"Leave not approved: {a['type_name']}", f"{a['start']} to {a['end']}. Reason: {body.comment}")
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
        return a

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
        wrap(lambda: L.set_substitute(app_id, body.date, body.period, body.key, name, user["username"], confirm=a["status"] == "approved"))
        if body.key and a["status"] == "approved":
            L.notify(L.teacher_user_ids(body.key), "Class arrangement", f"Please take a class on {body.date} period {body.period + 1} for {a['teacher_name']}.", "#/")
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
        return {"staff": s, "accounts": L.accounts_for(s["key"], s["cadre"], st, types=types), "ledger": L.ledger(s["key"]),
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
        return body

    @r.get("/api/leave/holidays")
    def holidays(year: Optional[int] = None, _: dict = Depends(staff_only)):
        return L.list_holidays(year)

    @r.post("/api/leave/holidays")
    def holiday_add(body: HolidayIn, user: dict = Depends(config_only)):
        wrap(lambda: L.add_holiday(body.date, body.name, user["username"]))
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
        return {"added": added, "bad": bad, "holidays": L.list_holidays()}

    @r.delete("/api/leave/holidays/{hid}")
    def holiday_del(hid: int, user: dict = Depends(config_only)):
        L.delete_holiday(hid, user["username"])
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

    return r
