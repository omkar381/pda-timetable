"""Web server: JSON API + static single-page app."""
from __future__ import annotations

import json
import os
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Literal, Optional

from fastapi import Depends, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ValidationError
from starlette.middleware.sessions import SessionMiddleware

from . import analysis, auth, cie, desk, golive, inbox_api, jobs, keep, leave, meta, search, store, trash
from . import backup as cloud_backup
from . import seating
from .checker import (
    Flat,
    check_data,
    check_flats,
    counts,
    entries_to_flats,
    raw_to_flats,
    summarize,
)
from .catalog import catalog_json
from .checker import scorecard
from .demo import demo_data, demo_raw_rows
from .errors import ImportErrors
from .layout import allotment_boxes, college_matrix
from .expand import TimeGrid, build_units
from .models import Entry, RawRow, TermData


# The solver (OR-Tools), Excel (openpyxl) and PDF (ReportLab) libraries are large and take
# seconds to load on a college PC, so they are loaded the first time they are needed
# instead of when the program starts.
def solve(*a, **k):
    from .solver import solve as f
    return f(*a, **k)


def master_pdf(*a, **k):
    from .pdf import master_pdf as f
    return f(*a, **k)


def entity_pdf(*a, **k):
    from .pdf import entity_pdf as f
    return f(*a, **k)


def _excel(name):
    def call(*a, **k):
        from . import excel_io
        return getattr(excel_io, name)(*a, **k)
    call.__name__ = name
    return call


export_csv, export_data, export_timetable = _excel("export_csv"), _excel("export_data"), _excel("export_timetable")
import_data, import_raw, raw_template = _excel("import_data"), _excel("import_raw"), _excel("raw_template")


class _LazyCieExport:
    def __getattr__(self, name):
        from . import cie_export as m
        return getattr(m, name)


cie_export = _LazyCieExport()


def warm_up() -> None:
    """Load the heavy libraries in the background after start-up, so the first PDF / generate is quick too."""
    try:
        from . import cie_export as _a, excel_io as _b, pdf as _c, solver as _d  # noqa: F401
    except Exception:
        pass

VERSION = "2.11.0"
STATIC = Path(__file__).resolve().parent.parent / "static"
MAX_UPLOAD = 5 * 1024 * 1024

meta.use_india_time()
cloud_backup.restore(store.DATA_DIR)  # no permanent disk (Render free plan): bring back the saved copy first
store.init()
leave.init()
seating.init()
inbox_api.init()
desk.init()
trash.init()
_msg = auth.ensure_accounts()
if _msg:
    print(_msg, flush=True)

app = FastAPI(title="Timetable Management System", version=VERSION, docs_url=None, redoc_url=None, openapi_url=None)
login_throttle = auth.Throttle()
OFFLINE = os.environ.get("TT_OFFLINE", "0") == "1"


@app.middleware("http")
async def guard(request: Request, call_next):
    # CSRF defence: state-changing API calls must carry our custom header,
    # which a cross-site HTML form cannot set.
    if request.url.path.startswith("/api/") and request.method not in ("GET", "HEAD", "OPTIONS"):
        if request.headers.get("x-tt") != "1":
            return JSONResponse({"detail": "Missing request header."}, status_code=400)
    resp = await call_next(request)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "same-origin"
    resp.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
        "connect-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'self'"
    )
    if request.url.path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-store"
    elif request.url.path.startswith("/static/") or request.url.path == "/":
        resp.headers["Cache-Control"] = "no-cache"  # always re-check, so updates show at once
    return resp


app.add_middleware(
    SessionMiddleware,
    secret_key=auth.secret_key(),
    session_cookie="tt_session",
    max_age=12 * 3600,
    same_site="lax",
    https_only=os.environ.get("TT_SECURE_COOKIES", "0") == "1",
)

# Internet deployment with the website on another host (Vercel / Cloudflare Pages):
# list its address in TT_CORS_ORIGINS, e.g. "https://pda-timetable.vercel.app".
_origins = [o.strip().rstrip("/") for o in os.environ.get("TT_CORS_ORIGINS", "").split(",") if o.strip()]
if _origins:
    from fastapi.middleware.cors import CORSMiddleware

    app.add_middleware(
        CORSMiddleware,
        allow_origins=_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["Content-Disposition"],
        max_age=3600,
    )


@app.exception_handler(store.Conflict)
async def _conflict(_: Request, exc: store.Conflict):
    return JSONResponse({"detail": str(exc)}, status_code=409)


@app.exception_handler(leave.LeaveError)
async def _leave_err(_: Request, exc: leave.LeaveError):
    return JSONResponse({"detail": str(exc)}, status_code=exc.status)


@app.exception_handler(OverflowError)
async def _too_big(_: Request, exc: OverflowError):  # a number that the database cannot hold
    return JSONResponse({"detail": "A number in this request is too large."}, status_code=400)


@app.exception_handler(ImportErrors)
async def _import_err(_: Request, exc: ImportErrors):
    return JSONResponse({"detail": "The file has problems.", "errors": exc.errors[:200]}, status_code=422)


# ------------------------------------------------------------------- auth


def current_user(request: Request) -> dict:
    user = None
    authz = request.headers.get("authorization", "")
    if authz.lower().startswith("bearer "):
        user = auth.user_from_token(authz[7:].strip())
    if user is None:
        uid = request.session.get("uid")
        user = store.get_user_by_id(uid) if uid else None
        if user and request.session.get("pw") != auth.password_mark(user):  # the password was changed or reset since: log in again
            user = None
    if not user:
        raise HTTPException(401, "Please log in.")
    if not user.get("active", 1):
        raise HTTPException(401, "This account has been deactivated.")
    # faculty accounts see only their own timetable and duties
    if user["role"] == "faculty" and not any(request.url.path.startswith(p) for p in FACULTY_PATHS):
        raise HTTPException(403, "Faculty accounts can only open My timetable and Take a leave.")
    return user


FACULTY_PATHS = ("/api/me", "/api/my", "/api/logout", "/api/search", "/api/leave/me", "/api/notifications", "/api/inbox", "/api/circulars/mine", "/api/requests/mine", "/api/push")
# the principal sees timetables like a viewer and works in the leave module


def need(role: str):
    def dep(user: dict = Depends(current_user)) -> dict:
        if auth.RANK.get(user["role"], -1) < auth.RANK[role]:
            raise HTTPException(403, "You do not have permission for this.")
        return user

    return dep


class LoginIn(BaseModel):
    username: str = Field(min_length=1, max_length=60)
    password: str = Field(min_length=1, max_length=200)


@app.post("/api/login")
def login(body: LoginIn, request: Request):
    key = f"{request.client.host if request.client else '?'}|{body.username.lower()}"
    if login_throttle.blocked(key):
        raise HTTPException(429, "Too many failed attempts. Wait 10 minutes.")
    user = store.get_user(body.username.strip())
    if not user or not auth.verify_password(body.password, user["pw_hash"]):
        login_throttle.fail(key)
        time.sleep(0.5)
        raise HTTPException(401, "Wrong username or password.")
    if not user.get("active", 1):
        raise HTTPException(403, "This account has been deactivated. Ask the HOD.")
    login_throttle.ok(key)
    request.session.clear()
    request.session["uid"], request.session["pw"] = user["id"], auth.password_mark(user)
    store.audit(user["username"], "login")
    return {"username": user["username"], "role": user["role"], "must_change": bool(user.get("must_change")), "token": auth.make_token(user)}


@app.post("/api/logout")
def logout(request: Request):
    request.session.clear()
    return {"ok": True}


@app.get("/api/me")
def me(user: dict = Depends(current_user)):
    return {"username": user["username"], "role": user["role"], "version": VERSION, "offline": OFFLINE,
            "must_change": bool(user.get("must_change")), "teacher": user.get("teacher"),
            "departments": leave.user_departments(user),
            "data_dir": str(store.DATA_DIR) if OFFLINE else None}


class PasswordIn(BaseModel):
    old: str
    new: str


@app.post("/api/me/password")
def change_password(body: PasswordIn, request: Request, user: dict = Depends(current_user)):
    if not auth.verify_password(body.old, user["pw_hash"]):
        raise HTTPException(400, "Current password is wrong.")
    try:
        auth.check_password_rules(body.new)
    except ValueError as e:
        raise HTTPException(400, str(e))
    store.set_password(user["id"], auth.hash_password(body.new))
    store.audit(user["username"], "password_changed")
    fresh = store.get_user_by_id(user["id"])
    if request.session.get("uid") == user["id"]:
        request.session["pw"] = auth.password_mark(fresh)
    return {"ok": True, "token": auth.make_token(fresh)}


class UserIn(BaseModel):
    username: str = Field(min_length=2, max_length=60, pattern=r"^[A-Za-z0-9_.@-]+$")
    password: str
    role: str = "editor"


@app.get("/api/users")
def users(user: dict = Depends(need("admin"))):
    out = []
    for u in store.list_users():
        u["can_manage"] = u["id"] != user["id"] and auth.can_manage(user, u["role"])
        out.append(u)
    return out


@app.post("/api/users")
def add_user(body: UserIn, user: dict = Depends(need("admin"))):
    if body.role not in auth.ROLES:
        raise HTTPException(400, "Unknown role.")
    if body.role == "faculty":
        raise HTTPException(400, "Create faculty accounts with “Create faculty accounts”, so each is linked to a faculty member.")
    if not auth.can_manage(user, body.role):
        raise HTTPException(403, "Only the super admin can create an account with this role.")
    try:
        auth.check_password_rules(body.password)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if store.get_user(body.username):
        raise HTTPException(400, "That username exists.")
    uid = store.create_user(body.username, auth.hash_password(body.password), body.role)
    store.audit(user["username"], "user_added", {"username": body.username, "role": body.role})
    return {"id": uid}


class UserPatch(BaseModel):
    active: Optional[bool] = None
    password: Optional[str] = None
    role: Optional[str] = None
    username: Optional[str] = Field(None, min_length=2, max_length=60, pattern=r"^[A-Za-z0-9_.@-]+$")


@app.patch("/api/users/{uid}")
def patch_user(uid: int, body: UserPatch, user: dict = Depends(need("admin"))):
    target = store.get_user_by_id(uid)
    if not target:
        raise HTTPException(404, "No such user.")
    if target["id"] != user["id"] and not auth.can_manage(user, target["role"]):
        raise HTTPException(403, "Only the super admin can change this account.")
    if body.role and body.role != target["role"]:
        if body.role not in auth.ROLES:
            raise HTTPException(400, "Unknown role.")
        if (body.role == "faculty") != (target["role"] == "faculty"):
            raise HTTPException(400, "Faculty accounts stay faculty accounts. Create a separate staff account instead.")
        if not auth.can_manage(user, body.role) or target["id"] == user["id"]:
            raise HTTPException(403, "You cannot give this role.")
        if target["role"] == "superadmin" and target.get("active", 1) and store.role_count("superadmin") <= 1:
            raise HTTPException(400, "There must be at least one super admin.")
        store.set_role(uid, body.role)
    if body.active is not None and body.active != bool(target.get("active", 1)):
        if target["id"] == user["id"]:
            raise HTTPException(400, "You cannot deactivate your own account.")
        if not body.active and target["role"] == "superadmin" and sum(1 for u in store.list_users() if u["role"] == "superadmin" and u["active"]) <= 1:
            raise HTTPException(400, "There must be at least one active super admin.")
        store.set_user_active(uid, body.active)
    if body.username and body.username.lower() != target["username"].lower():
        if store.get_user(body.username):
            raise HTTPException(400, "That username exists.")
        store.set_username(uid, body.username)
    if body.password:
        try:
            auth.check_password_rules(body.password)
        except ValueError as e:
            raise HTTPException(400, str(e))
        # a reset password must be changed at the next login (except your own)
        store.set_password(uid, auth.hash_password(body.password), must_change=target["id"] != user["id"])
    store.audit(user["username"], "user_changed", {"user": target["username"], "new_username": body.username, "role": body.role, "password": bool(body.password), "active": body.active})
    return {"ok": True}


@app.delete("/api/users/{uid}")
def del_user(uid: int, user: dict = Depends(need("admin"))):
    target = store.get_user_by_id(uid)
    if not target:
        raise HTTPException(404, "No such user.")
    if target["id"] == user["id"]:
        raise HTTPException(400, "You cannot delete yourself.")
    if not auth.can_manage(user, target["role"]):
        raise HTTPException(403, "Only the super admin can delete this account.")
    if target["role"] == "superadmin" and target.get("active", 1) and store.role_count("superadmin") <= 1:
        raise HTTPException(400, "There must be at least one super admin.")
    store.delete_user(uid)
    store.audit(user["username"], "user_deleted", {"username": target["username"]})
    return {"ok": True}


@app.get("/api/audit")
def audit_log(_: dict = Depends(need("admin"))):
    return store.recent_audit()


# ------------------------------------------------------------------ terms


def load_term(tid: int) -> tuple[dict, TermData]:
    t = store.get_term(tid)
    if not t:
        raise HTTPException(404, "Term not found.")
    try:
        data = TermData.model_validate(t["data"])
    except ValidationError as e:
        raise HTTPException(500, f"Stored data is damaged: {e.errors()[:3]}")
    return t, data


def issues_json(issues) -> list[dict]:
    order = {"error": 0, "warning": 1, "info": 2}
    return [i.to_dict() for i in sorted(issues, key=lambda i: order.get(i.severity, 3))]


@app.get("/api/terms")
def terms(_: dict = Depends(current_user)):
    return {"terms": store.list_terms(), "version": VERSION, "real": golive.since() is not None}


class TermIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    copy_from: Optional[int] = None


@app.post("/api/terms")
def create_term(body: TermIn, user: dict = Depends(need("editor"))):
    data = TermData()
    if body.copy_from:
        _, data = load_term(body.copy_from)
    tid = store.create_term(body.name.strip(), data.model_dump())
    store.audit(user["username"], "term_created", {"id": tid, "name": body.name})
    return {"id": tid}


@app.post("/api/terms/demo")
def create_demo(user: dict = Depends(need("editor"))):
    if golive.since():
        raise HTTPException(409, "The college works with real data now. The demo term can no longer be loaded.")
    data = demo_data()
    tid = store.create_term("DEMO - PDA CSE & CSD odd sem 2026-27", data.model_dump())
    rows = demo_raw_rows(data)
    store.create_timetable(
        tid, "Hand-made FINAL (from photos)", "imported", [], [r.model_dump() for r in rows],
        {"source": "demo", "note": "Typed by eye from phone photos of the printed final timetable. Verify on paper."},
        status="final",
    )
    store.audit(user["username"], "demo_created", {"id": tid})
    return {"id": tid}


@app.get("/api/terms/{tid}")
def get_term(tid: int, _: dict = Depends(current_user)):
    t, data = load_term(tid)
    return {"id": t["id"], "name": t["name"], "revision": t["revision"], "data": data.model_dump(), "job": jobs.active_for_term(tid)}


class TermDataIn(BaseModel):
    revision: int
    data: dict


@app.put("/api/terms/{tid}/data")
def save_term(tid: int, body: TermDataIn, user: dict = Depends(need("editor"))):
    t, _ = load_term(tid)
    try:
        data = TermData.model_validate(body.data)
    except ValidationError as e:
        errs = [f"{'.'.join(str(x) for x in er['loc'])}: {er['msg']}" for er in e.errors()[:50]]
        return JSONResponse({"detail": "Some values are not valid.", "errors": errs}, status_code=422)
    rev = store.save_term_data(tid, data.model_dump(), body.revision)
    store.audit(user["username"], "data_saved", {"term": tid})
    _prune_exam_people(tid, data)
    for t in store.list_timetables(tid):
        if t["published"]:
            _refresh_snapshot(t["id"], data)
    reconcile(tid, user["username"])
    issues = check_data(data)
    return {"revision": rev, "issues": issues_json(issues), "counts": counts(issues)}


class RenameIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)


@app.post("/api/terms/{tid}/rename")
def rename_term(tid: int, body: RenameIn, user: dict = Depends(need("editor"))):
    load_term(tid)
    store.rename_term(tid, body.name.strip())
    store.audit(user["username"], "term_renamed", {"term": tid, "name": body.name})
    return {"ok": True}


class EffectiveIn(BaseModel):
    start: Optional[str] = None
    end: Optional[str] = None


@app.put("/api/terms/{tid}/effective")
def term_effective(tid: int, body: EffectiveIn, user: dict = Depends(need("admin"))):
    """The dates this term's timetable is in force (e.g. 2027-01-04 to 2027-05-28). Leave arrangements use the term in force on each date."""
    import datetime as _d
    load_term(tid)
    try:
        a = _d.date.fromisoformat(body.start) if body.start else None
        b = _d.date.fromisoformat(body.end) if body.end else None
    except ValueError:
        raise HTTPException(400, "Dates must be YYYY-MM-DD.")
    if a and b and b < a:
        raise HTTPException(400, "The end date is before the start date.")
    store.set_term_dates(tid, a.isoformat() if a else None, b.isoformat() if b else None)
    store.audit(user["username"], "term_effective_dates", {"term": tid, "start": body.start, "end": body.end})
    reconcile(tid, user["username"])
    return {"ok": True}


@app.delete("/api/terms/{tid}")
def delete_term(tid: int, user: dict = Depends(need("admin"))):
    t, _ = load_term(tid)
    trash.remove("term", tid, user["username"])
    store.audit(user["username"], "term_deleted", {"term": tid, "name": t["name"]})
    reconcile(None, user["username"])
    return {"ok": True}


@app.get("/api/catalog")
def catalog(_: dict = Depends(current_user)):
    return catalog_json()


class CatalogIn(BaseModel):
    revision: int
    schemes: list[str] = Field(default_factory=list)
    faculty: bool = False


@app.post("/api/terms/{tid}/import-catalog")
def import_catalog(tid: int, body: CatalogIn, user: dict = Depends(need("editor"))):
    import re as _re

    from .models import Subject, Teacher

    _, data = load_term(tid)
    cat = catalog_json()
    added_s = skipped_s = added_t = updated_t = 0
    codes = {s.code.strip().lower() for s in data.subjects}
    for sch in cat["schemes"]:
        if sch["id"] not in body.schemes:
            continue
        for s in sch["subjects"]:
            if s["code"].lower() in codes:
                skipped_s += 1
                continue
            data.subjects.append(Subject(code=s["code"], name=s["name"], short=s["short"], L=s["L"], T=s["T"], P=s["P"]))
            codes.add(s["code"].lower())
            added_s += 1
    if body.faculty:
        def norm(x: str) -> str:
            x = _re.sub(r"^(dr|prof|mr|mrs|ms|miss|smt|sri|shri)\.?\s+", "", x.strip(), flags=_re.I)
            return _re.sub(r"[^a-z]", "", x.lower())

        by_key = {}
        for t in data.teachers:
            by_key[norm(t.name)] = t
            if t.short:
                by_key.setdefault(norm(t.short), t)
        for f in cat["faculty"]:
            t = by_key.get(norm(f["name"])) or by_key.get(norm(f["short"]))
            if t:
                changed = False
                for k in ("designation", "department"):
                    if not getattr(t, k) and f[k]:
                        setattr(t, k, f[k])
                        changed = True
                if not t.short:
                    t.short = f["short"]
                    changed = True
                updated_t += changed
                continue
            nt = Teacher(name=f["name"], short=f["short"], cadre=f["cadre"], designation=f["designation"], department=f["department"])
            data.teachers.append(nt)
            by_key[norm(nt.name)] = nt
            added_t += 1
        if "Lab staff" not in data.settings.cadre_max_hours:
            data.settings.cadre_max_hours["Lab staff"] = 30
    data = TermData.model_validate(data.model_dump())
    rev = store.save_term_data(tid, data.model_dump(), body.revision)
    store.audit(user["username"], "catalog_imported", {"term": tid, "schemes": body.schemes, "faculty": body.faculty})
    return {"revision": rev, "subjects_added": added_s, "subjects_skipped": skipped_s, "teachers_added": added_t, "teachers_updated": updated_t}


@app.get("/api/terms/{tid}/check")
def term_check(tid: int, _: dict = Depends(current_user)):
    _, data = load_term(tid)
    issues = check_data(data)
    from .expand import teacher_loads

    loads = teacher_loads(data)
    return {
        "issues": issues_json(issues),
        "counts": counts(issues),
        "loads": [{"id": t.id, "name": t.name, **loads[t.id]} for t in data.teachers],
    }


def _xlsx(content: bytes, name: str) -> Response:
    return Response(
        content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


def _safe_name(s: str) -> str:
    import re

    return re.sub(r"[^A-Za-z0-9._-]+", "_", s)[:60] or "file"


@app.get("/api/terms/{tid}/data.xlsx")
def term_xlsx(tid: int, _: dict = Depends(current_user)):
    t, data = load_term(tid)
    return _xlsx(export_data(data), f"{_safe_name(t['name'])}_data.xlsx")


async def _read_upload(file: UploadFile) -> bytes:
    content = await file.read(MAX_UPLOAD + 1)
    if len(content) > MAX_UPLOAD:
        raise HTTPException(413, "File is larger than 5 MB.")
    if not content:
        raise HTTPException(400, "The file is empty.")
    return content


@app.post("/api/terms/{tid}/import")
async def term_import(tid: int, revision: int, file: UploadFile = File(...), user: dict = Depends(need("editor"))):
    t, data = load_term(tid)
    content = await _read_upload(file)
    new = import_data(data, content)
    rev = store.save_term_data(tid, new.model_dump(), revision)
    store.audit(user["username"], "data_imported", {"term": tid, "file": file.filename})
    issues = check_data(new)
    return {"revision": rev, "issues": issues_json(issues), "counts": counts(issues)}


@app.get("/api/terms/{tid}/handmade-template.xlsx")
def raw_tpl(tid: int, _: dict = Depends(current_user)):
    _, data = load_term(tid)
    return _xlsx(raw_template(data), "timetable_to_check.xlsx")


@app.post("/api/terms/{tid}/check-handmade")
async def check_handmade(tid: int, file: UploadFile = File(...), user: dict = Depends(need("editor"))):
    _, data = load_term(tid)
    content = await _read_upload(file)
    rows = import_raw(data, content)
    name = f"Imported: {file.filename or 'timetable'}"[:100]
    ttid = store.create_timetable(tid, name, "imported", [], [r.model_dump() for r in rows], {"source": "upload"})
    store.audit(user["username"], "handmade_imported", {"term": tid, "timetable": ttid})
    return {"id": ttid}


@app.get("/api/terms/{tid}/backup.json")
def backup(tid: int, _: dict = Depends(current_user)):
    t, data = load_term(tid)
    tts = []
    for x in store.list_timetables(tid):
        full = store.get_timetable(x["id"])
        tts.append({k: full[k] for k in ("name", "status", "kind", "entries", "raw", "meta")})
    body = {"format": "dept-timetable-backup", "version": 1, "name": t["name"], "data": data.model_dump(), "timetables": tts}
    return Response(json.dumps(body, indent=1), media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="{_safe_name(t["name"])}_backup.json"'})


@app.post("/api/terms/restore")
async def restore(file: UploadFile = File(...), user: dict = Depends(need("editor"))):
    content = await _read_upload(file)
    try:
        body = json.loads(content)
        if body.get("format") != "dept-timetable-backup":
            raise ValueError("not a backup file from this app")
        data = TermData.model_validate(body["data"])
        tts = []
        for x in body.get("timetables", []):
            entries = [Entry.model_validate(e).model_dump() for e in x.get("entries", [])]
            raw = [RawRow.model_validate(r).model_dump() for r in x.get("raw", [])]
            kind = x.get("kind") if x.get("kind") in ("generated", "imported") else "generated"
            status = x.get("status") if x.get("status") in ("draft", "tentative", "final") else "draft"
            tts.append((str(x.get("name", "Timetable"))[:100], kind, entries, raw, x.get("meta") or {}, status))
    except (ValueError, KeyError, TypeError, ValidationError) as e:
        raise HTTPException(400, f"Cannot restore this file: {e}")
    tid = store.create_term(f"{body.get('name', 'Restored')} (restored)"[:100], data.model_dump())
    for name, kind, entries, raw, meta, status in tts:
        store.create_timetable(tid, name, kind, entries, raw, meta, status)
    store.audit(user["username"], "term_restored", {"term": tid})
    return {"id": tid}


# -------------------------------------------------------------- timetables


def load_tt(ttid: int) -> dict:
    tt = store.get_timetable(ttid)
    if not tt:
        raise HTTPException(404, "Timetable not found.")
    return tt


def tt_flats(data: TermData, tt: dict):
    if tt["kind"] == "imported":
        rows = [RawRow.model_validate(r) for r in tt["raw"]]
        flats, issues = raw_to_flats(data, rows)
        return flats, issues, None
    entries = [Entry.model_validate(e) for e in tt["entries"]]
    flats, issues = entries_to_flats(data, entries)
    return flats, issues, entries


def flat_dict(f: Flat) -> dict:
    return {
        "id": f.id, "entry": f.entry, "row": f.row, "day": f.day, "period": f.period, "duration": f.duration,
        "sections": f.sections, "batch": f.batch, "teachers": f.teachers, "rooms": f.rooms, "subject": f.subject,
        "label": f.label, "unit": f.unit, "src": f.src, "locked": f.locked,
    }


def full_check(data: TermData, tt: dict):
    flats, issues, entries = tt_flats(data, tt)
    issues = issues + check_flats(data, flats, entries=entries, hours=True)
    if entries is not None:
        # for generated timetables, hours problems repeat not_placed; keep the clearer one
        if any(i.code in ("not_placed", "extra") for i in issues):
            issues = [i for i in issues if i.code != "hours"]
    return flats, issues, entries


def _blocking_errors(data: TermData, tt: dict) -> list[str]:
    """Mandatory-rule errors of a timetable (the same checks the editor sees). Used as the gate for Final and publication."""
    _, issues, _ = full_check(data, tt)
    return [i.message for i in issues if i.severity == "error"]


def _gate(tt: dict, what: str) -> None:
    _, data = load_term(tt["term_id"])
    errs = _blocking_errors(data, tt)
    if errs:
        more = f" (and {len(errs) - 5} more)" if len(errs) > 5 else ""
        raise HTTPException(409, f"This timetable cannot be {what} because it breaks mandatory rules: " + " | ".join(errs[:5]) + more)


def _snapshot(data: TermData, tt: dict) -> dict:
    flats, _, _ = tt_flats(data, tt)
    return {
        "title": tt["name"],
        "status": tt["status"],
        "published_at": time.time(),
        "settings": data.settings.model_dump(),
        "sections": [{"id": s.id, "name": s.name} for s in data.sections],
        "teachers": [{"id": t.id, "name": t.name, "short": t.short} for t in data.teachers],
        "rooms": [{"id": r.id, "name": r.name} for r in data.rooms],
        "subjects": [{"id": s.id, "code": s.code, "short": s.short, "name": s.name} for s in data.subjects],
        "flats": [flat_dict(f) for f in flats],
        "college": college_matrix(data, flats),
    }


RECONCILE: dict = {}


def reconcile(term_id: Optional[int], actor: str = "system") -> None:
    """After any change that can alter classes, exams or the calendar, re-check every future arrangement of approved leave."""
    fn = RECONCILE.get("fn")
    if fn:
        try:
            fn(term_id, actor)
        except Exception as e:  # never fail the user's save because of the follow-up check
            print(f"reconcile failed: {e}", flush=True)


def _refresh_snapshot(ttid: int, data: Optional[TermData] = None) -> None:
    """A published timetable that is edited must not leave the public page on an older version."""
    tt = store.get_timetable(ttid)
    if tt and tt["published"]:
        if data is None:
            _, data = load_term(tt["term_id"])
        store.set_snapshot(ttid, _snapshot(data, tt))


@app.get("/api/terms/{tid}/timetables")
def list_tts(tid: int, _: dict = Depends(current_user)):
    load_term(tid)
    return {"timetables": store.list_timetables(tid), "job": jobs.active_for_term(tid)}


@app.get("/api/timetables/{ttid}")
def get_tt(ttid: int, _: dict = Depends(current_user)):
    tt = load_tt(ttid)
    term, data = load_term(tt["term_id"])
    flats, issues, entries = full_check(data, tt)
    units_info = {}
    if entries is not None:
        rooms = {r.id: r for r in data.rooms}
        for u in build_units(data):
            units_info[u.key] = {
                "label": u.label,
                "duration": u.duration,
                "count": u.count,
                "sections": u.sections,
                "reqs": [
                    {
                        "label": r.label,
                        "active": r.active,
                        "pool": r.pool,
                        "options": [x.id for x in (
                            [h for h in data.rooms if h.type == "lecture" and h.common] if r.pool else
                            [rooms[c] for c in r.candidates if c in rooms] if r.candidates else
                            [h for h in data.rooms if h.type == "lab" and h.common]
                        ) if x.capacity >= r.need or (x.shareable and x.type == "lab")],
                    }
                    for r in u.reqs
                ],
            }
    bad = {fid for i in issues if i.severity == "error" for fid in i.flats}
    warn = {fid for i in issues if i.severity == "warning" for fid in i.flats}
    return {
        "college": college_matrix(data, flats, bad, warn),
        "allotment": allotment_boxes(data),
        "scorecard": scorecard(data, flats, issues),
        "timetable": {k: tt[k] for k in ("id", "term_id", "name", "status", "kind", "published", "public_token", "revision", "created_at", "updated_at")}
        | {"meta": {k: v for k, v in tt["meta"].items() if k != "undo"}, "undo": len(tt["meta"].get("undo", []))},
        "term": {"id": term["id"], "name": term["name"], "revision": term["revision"]},
        "data": data.model_dump(),
        "entries": [e.model_dump() for e in entries] if entries is not None else None,
        "flats": [flat_dict(f) for f in flats],
        "issues": issues_json(issues),
        "counts": counts(issues),
        "summary": summarize(data, flats),
        "units": units_info,
    }


class GenerateIn(BaseModel):
    name: str = Field("Generated timetable", max_length=100)
    time_limit: int = Field(60, ge=5, le=1800)
    seed: int = Field(0, ge=0, le=1_000_000)
    keep_locked_from: Optional[int] = None


def _store_result(term_id: int, name: str, res, meta_extra: dict) -> dict:
    out = {"status": res.status, "seconds": res.seconds, "messages": res.messages, "unplaced": res.unplaced, "moved": res.moved}
    if res.entries and res.status in ("optimal", "feasible", "partial"):
        meta = {"solver": out, **meta_extra}
        ttid = store.create_timetable(term_id, name, "generated", [e.model_dump() for e in res.entries], [], meta)
        out["timetable_id"] = ttid
    return out


@app.post("/api/terms/{tid}/generate")
def generate(tid: int, body: GenerateIn, user: dict = Depends(need("editor"))):
    _, data = load_term(tid)
    data_issues = [i for i in check_data(data) if i.severity == "error"]
    if data_issues:
        return JSONResponse({"detail": "Fix the data errors first.", "errors": [i.message for i in data_issues[:50]]}, status_code=422)
    locked = []
    if body.keep_locked_from:
        src = load_tt(body.keep_locked_from)
        if src["term_id"] != tid or src["kind"] != "generated":
            raise HTTPException(400, "Locks must come from a generated timetable of this term.")
        locked = [Entry.model_validate(e) for e in src["entries"] if e.get("locked")]

    def work(progress, stop):
        res = solve(data, time_limit=body.time_limit, locked=locked, progress=progress, stop_event=stop, seed=body.seed)
        return _store_result(tid, body.name or "Generated timetable", res, {"source": "generate", "by": user["username"]})

    try:
        jid = jobs.submit("generate", tid, work, user["username"])
    except RuntimeError as e:
        raise HTTPException(409, str(e))
    store.audit(user["username"], "generate_started", {"term": tid})
    return {"job": jid}


class RepairIn(BaseModel):
    time_limit: int = Field(60, ge=5, le=1800)
    name: Optional[str] = None


@app.post("/api/timetables/{ttid}/repair")
def repair(ttid: int, body: RepairIn, user: dict = Depends(need("editor"))):
    tt = load_tt(ttid)
    if tt["kind"] != "generated":
        raise HTTPException(400, "Only generated timetables can be repaired. Generate a new one instead.")
    tid = tt["term_id"]
    _, data = load_term(tid)
    data_issues = [i for i in check_data(data) if i.severity == "error"]
    if data_issues:
        return JSONResponse({"detail": "Fix the data errors first.", "errors": [i.message for i in data_issues[:50]]}, status_code=422)
    keys = {u.key for u in build_units(data)}
    entries = [Entry.model_validate(e) for e in tt["entries"]]
    ref = [e for e in entries if e.key in keys]
    locked = [e for e in ref if e.locked]
    name = body.name or f"{tt['name']} (fixed)"

    def work(progress, stop):
        res = solve(data, time_limit=body.time_limit, reference=ref, locked=locked, progress=progress, stop_event=stop)
        out = _store_result(tid, name[:100], res, {"source": "repair", "parent": ttid, "by": user["username"]})
        if out.get("timetable_id"):
            out["diff"] = diff_entries(data, entries, res.entries)
        return out

    try:
        jid = jobs.submit("repair", tid, work, user["username"])
    except RuntimeError as e:
        raise HTTPException(409, str(e))
    store.audit(user["username"], "repair_started", {"timetable": ttid})
    return {"job": jid}


@app.get("/api/jobs/{jid}")
def job(jid: str, _: dict = Depends(current_user)):
    j = jobs.get(jid)
    if not j:
        raise HTTPException(404, "Job not found (the server may have restarted).")
    return j


@app.post("/api/jobs/{jid}/cancel")
def job_cancel(jid: str, _: dict = Depends(need("editor"))):
    return {"cancelled": jobs.cancel(jid)}


class TTPatch(BaseModel):
    revision: int
    name: Optional[str] = Field(None, min_length=1, max_length=100)
    status: Optional[str] = None


@app.patch("/api/timetables/{ttid}")
def patch_tt(ttid: int, body: TTPatch, user: dict = Depends(need("editor"))):
    tt = load_tt(ttid)
    fields: dict[str, Any] = {}
    if body.name:
        fields["name"] = body.name.strip()
    if body.status:
        if body.status not in ("draft", "tentative", "final"):
            raise HTTPException(400, "Status must be draft, tentative or final.")
        if (body.status == "final" or tt["status"] == "final") and auth.RANK.get(user["role"], 0) < auth.RANK["admin"]:
            raise HTTPException(403, "Only the HOD (admin) can approve a timetable as Final or withdraw the approval.")
        if body.status == "final" and tt["status"] != "final":
            _gate(tt, "approved as Final")
        fields["status"] = body.status
        meta = {k: v for k, v in tt["meta"].items()}
        if body.status == "final":
            meta["approved_by"], meta["approved_at"] = user["username"], time.time()
            meta.pop("superseded_by", None)
        else:
            meta.pop("approved_by", None)
            meta.pop("approved_at", None)
        fields["meta"] = meta
    rev = store.update_timetable(ttid, body.revision, **fields)
    store.audit(user["username"], "timetable_changed", {"timetable": ttid, **{k: v for k, v in fields.items() if k != "meta"}})
    if fields.get("status") == "final":
        # only one Final timetable per term: the earlier one is superseded (back to Tentative)
        for other in store.list_timetables(tt["term_id"]):
            if other["id"] != ttid and other["status"] == "final":
                o = store.get_timetable(other["id"])
                om = dict(o["meta"])
                om.pop("approved_by", None)
                om.pop("approved_at", None)
                om["superseded_by"] = ttid
                store.update_timetable(other["id"], o["revision"], status="tentative", meta=om)
                store.audit(user["username"], "timetable_superseded", {"timetable": other["id"], "by": ttid})
                _refresh_snapshot(other["id"])
    if "status" in fields or body.name:
        _refresh_snapshot(ttid)
    reconcile(tt["term_id"], user["username"])
    return {"revision": rev}


@app.delete("/api/timetables/{ttid}")
def del_tt(ttid: int, user: dict = Depends(need("editor"))):
    tt = load_tt(ttid)
    if tt["status"] == "final":
        raise HTTPException(409, "This is the approved Final timetable. The HOD must withdraw its approval (set it back to Tentative) before it can be deleted.")
    if tt["published"]:
        raise HTTPException(409, "This timetable is published. Unpublish it before deleting it.")
    trash.remove("timetable", ttid, user["username"])
    store.audit(user["username"], "timetable_deleted", {"timetable": ttid, "name": tt["name"]})
    reconcile(tt["term_id"], user["username"])
    return {"ok": True}


class CopyIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)


@app.post("/api/timetables/{ttid}/copy")
def copy_tt(ttid: int, body: CopyIn, user: dict = Depends(need("editor"))):
    tt = load_tt(ttid)
    meta = {k: v for k, v in tt["meta"].items() if k != "undo"} | {"copied_from": ttid}
    new = store.create_timetable(tt["term_id"], body.name, tt["kind"], tt["entries"], tt["raw"], meta)
    store.audit(user["username"], "timetable_copied", {"from": ttid, "to": new})
    return {"id": new}


# ---- editing entries


def _occupancy(data: TermData, flats: list[Flat], skip_entry: int):
    rooms_busy = defaultdict(set)
    for f in flats:
        if f.entry == skip_entry:
            continue
        for r in f.rooms:
            if r:
                for q in f.periods():
                    rooms_busy[(f.day, q)].add(r)
    return rooms_busy


def _auto_rooms(data: TermData, unit_info, entry: Entry, day: int, period: int, busy) -> list[Optional[str]]:
    """Keep each room if it is free at the new time, else take the first free option."""
    rooms = list(entry.rooms)
    while len(rooms) < len(unit_info.reqs):
        rooms.append(None)
    taken: set[str] = set()
    room_by_id = {r.id: r for r in data.rooms}
    for i, req in enumerate(unit_info.reqs):
        if not req.active:
            rooms[i] = None
            continue
        if req.pool:
            opts = [h.id for h in data.rooms if h.type == "lecture" and h.common and h.capacity >= req.need]
        elif req.candidates:
            opts = [c for c in req.candidates if c in room_by_id and room_by_id[c].capacity >= req.need]
        else:
            opts = [h.id for h in data.rooms if h.type == "lab" and h.common and h.capacity >= req.need]
        # rooms shared across sessions (same lab item / allotment) must stay the same for labs
        def free(r):
            return r not in taken and all(r not in busy[(day, q)] for q in range(period, period + unit_info.duration))

        cur = rooms[i]
        if cur and cur in opts and free(cur):
            taken.add(cur)
            continue
        choice = next((r for r in opts if free(r)), cur)
        rooms[i] = choice
        if choice:
            taken.add(choice)
    return rooms


def _error_keys(issues) -> Counter:
    return Counter((i.code, i.message) for i in issues if i.severity == "error")


@app.get("/api/timetables/{ttid}/entries/{idx}/options")
def move_options(ttid: int, idx: int, _: dict = Depends(current_user)):
    tt = load_tt(ttid)
    if tt["kind"] != "generated":
        raise HTTPException(400, "Imported timetables cannot be edited here.")
    _, data = load_term(tt["term_id"])
    entries = [Entry.model_validate(e) for e in tt["entries"]]
    if not 0 <= idx < len(entries):
        raise HTTPException(404, "No such class.")
    units = build_units(data)
    umap = {u.key: u for u in units}
    u = umap.get(entries[idx].key)
    if not u:
        raise HTTPException(400, "This class no longer exists in the data.")
    flats, _ = entries_to_flats(data, entries, units)
    base = _error_keys(check_flats(data, flats, entries=entries, units=units, hours=False))
    busy = _occupancy(data, flats, idx)
    grid = TimeGrid(data)
    out = []
    for d in range(grid.D):
        for p in grid.starts(u.duration):
            if d == entries[idx].day and p == entries[idx].period:
                continue
            e2 = entries[idx].model_copy(update={"day": d, "period": p})
            e2 = e2.model_copy(update={"rooms": _auto_rooms(data, u, e2, d, p, busy)})
            trial = list(entries)
            trial[idx] = e2
            fl, _ = entries_to_flats(data, trial, units)
            now = _error_keys(check_flats(data, fl, entries=trial, units=units, hours=False))
            new = now - base
            fixed = base - now
            out.append({"day": d, "period": p, "rooms": e2.rooms, "new_errors": sum(new.values()), "fixed_errors": sum(fixed.values()),
                        "problems": [m for (_, m) in list(new)[:3]]})
    out.sort(key=lambda x: (x["new_errors"], -x["fixed_errors"], x["day"], x["period"]))
    return {"options": out}


class EntryPatch(BaseModel):
    revision: int
    day: Optional[int] = None
    period: Optional[int] = None
    rooms: Optional[list[Optional[str]]] = None
    locked: Optional[bool] = None
    auto_room: bool = True


def _editable(tt: dict) -> None:
    if tt["kind"] != "generated":
        raise HTTPException(400, "Imported timetables cannot be edited here.")
    if tt["status"] == "final":
        raise HTTPException(409, "This timetable is approved as Final. Set its status back to Tentative (HOD) before editing.")


def _push_undo(tt: dict) -> dict:
    meta = dict(tt["meta"])
    undo = list(meta.get("undo", []))
    undo.append(tt["entries"])
    meta["undo"] = undo[-15:]
    return meta


@app.patch("/api/timetables/{ttid}/entries/{idx}")
def patch_entry(ttid: int, idx: int, body: EntryPatch, user: dict = Depends(need("editor"))):
    tt = load_tt(ttid)
    _editable(tt)
    _, data = load_term(tt["term_id"])
    entries = [Entry.model_validate(e) for e in tt["entries"]]
    if not 0 <= idx < len(entries):
        raise HTTPException(404, "No such class.")
    e = entries[idx]
    grid = TimeGrid(data)
    units = build_units(data)
    u = next((x for x in units if x.key == e.key), None)
    upd: dict[str, Any] = {}
    if body.day is not None or body.period is not None:
        d = e.day if body.day is None else body.day
        p = e.period if body.period is None else body.period
        dur = u.duration if u else 1
        if not (0 <= d < grid.D) or not grid.valid_start(p, dur):
            raise HTTPException(400, "That slot is not a valid start for this class.")
        upd["day"], upd["period"] = d, p
    if body.rooms is not None:
        known = {r.id for r in data.rooms}
        if any(r and r not in known for r in body.rooms):
            raise HTTPException(400, "Unknown room.")
        upd["rooms"] = body.rooms
    if body.locked is not None:
        upd["locked"] = body.locked
    new_e = e.model_copy(update=upd)
    if u and body.rooms is None and ("day" in upd) and body.auto_room:
        flats, _ = entries_to_flats(data, entries, units)
        busy = _occupancy(data, flats, idx)
        new_e = new_e.model_copy(update={"rooms": _auto_rooms(data, u, new_e, new_e.day, new_e.period, busy)})
    entries[idx] = new_e
    meta = _push_undo(tt)
    rev = store.update_timetable(ttid, body.revision, entries=[x.model_dump() for x in entries], meta=meta)
    store.audit(user["username"], "entry_changed", {"timetable": ttid, "entry": idx, **{k: v for k, v in upd.items()}})
    _refresh_snapshot(ttid, data)
    reconcile(tt["term_id"], user["username"])
    return {"revision": rev}


@app.delete("/api/timetables/{ttid}/entries/{idx}")
def delete_entry(ttid: int, idx: int, revision: int, user: dict = Depends(need("editor"))):
    tt = load_tt(ttid)
    _editable(tt)
    entries = list(tt["entries"])
    if not 0 <= idx < len(entries):
        raise HTTPException(404, "No such class.")
    entries.pop(idx)
    rev = store.update_timetable(ttid, revision, entries=entries, meta=_push_undo(tt))
    store.audit(user["username"], "entry_deleted", {"timetable": ttid, "entry": idx})
    _refresh_snapshot(ttid)
    reconcile(tt["term_id"], user["username"])
    return {"revision": rev}


class LockAllIn(BaseModel):
    revision: int
    locked: bool


@app.post("/api/timetables/{ttid}/lock-all")
def lock_all(ttid: int, body: LockAllIn, user: dict = Depends(need("editor"))):
    tt = load_tt(ttid)
    _editable(tt)
    entries = [dict(e, locked=body.locked) for e in tt["entries"]]
    rev = store.update_timetable(ttid, body.revision, entries=entries, meta=_push_undo(tt))
    store.audit(user["username"], "lock_all", {"timetable": ttid, "locked": body.locked})
    return {"revision": rev}


class RevIn(BaseModel):
    revision: int


@app.post("/api/timetables/{ttid}/undo")
def undo(ttid: int, body: RevIn, user: dict = Depends(need("editor"))):
    tt = load_tt(ttid)
    _editable(tt)
    meta = dict(tt["meta"])
    stack = list(meta.get("undo", []))
    if not stack:
        raise HTTPException(400, "Nothing to undo.")
    prev = stack.pop()
    meta["undo"] = stack
    rev = store.update_timetable(ttid, body.revision, entries=prev, meta=meta)
    store.audit(user["username"], "undo", {"timetable": ttid})
    _refresh_snapshot(ttid)
    reconcile(tt["term_id"], user["username"])
    return {"revision": rev}


# ---- diff


def diff_entries(data: TermData, old: list[Entry], new: list[Entry]) -> dict:
    grid = TimeGrid(data)
    umap = {u.key: u for u in build_units(data)}
    nm_sec = {s.id: s.name for s in data.sections}
    rname = {r.id: r.name for r in data.rooms}

    def label(key):
        u = umap.get(key)
        if not u:
            return "(deleted class)", ""
        return u.label, ", ".join(nm_sec.get(s, "?") for s in u.sections)

    by_old, by_new = defaultdict(list), defaultdict(list)
    for e in old:
        by_old[e.key].append(e)
    for e in new:
        by_new[e.key].append(e)
    changes = []
    unchanged = 0
    for key in sorted(set(by_old) | set(by_new)):
        a, b = list(by_old.get(key, [])), list(by_new.get(key, []))
        for e in list(a):
            m = next((x for x in b if x.day == e.day and x.period == e.period), None)
            if m:
                a.remove(e)
                b.remove(m)
                if [r or "" for r in m.rooms] != [r or "" for r in e.rooms]:
                    lb, secs = label(key)
                    changes.append({"type": "room", "label": lb, "sections": secs, "from": grid.slot_name(e.day, e.period),
                                    "to": grid.slot_name(m.day, m.period), "rooms_from": [rname.get(r, "-") for r in e.rooms if r], "rooms_to": [rname.get(r, "-") for r in m.rooms if r]})
                else:
                    unchanged += 1
        for e, m in zip(a, b):
            lb, secs = label(key)
            changes.append({"type": "moved", "label": lb, "sections": secs, "from": grid.slot_name(e.day, e.period), "to": grid.slot_name(m.day, m.period),
                            "rooms_from": [rname.get(r, "-") for r in e.rooms if r], "rooms_to": [rname.get(r, "-") for r in m.rooms if r]})
        for e in a[len(b):]:
            lb, secs = label(key)
            changes.append({"type": "removed", "label": lb, "sections": secs, "from": grid.slot_name(e.day, e.period), "to": ""})
        for m in b[len(a):]:
            lb, secs = label(key)
            changes.append({"type": "added", "label": lb, "sections": secs, "from": "", "to": grid.slot_name(m.day, m.period)})
    return {"changes": changes, "unchanged": unchanged}


@app.get("/api/timetables/{ttid}/diff/{other}")
def diff(ttid: int, other: int, _: dict = Depends(current_user)):
    a, b = load_tt(other), load_tt(ttid)
    if a["term_id"] != b["term_id"]:
        raise HTTPException(400, "Both timetables must belong to the same term.")
    if a["kind"] != "generated" or b["kind"] != "generated":
        raise HTTPException(400, "Compare works between generated timetables.")
    _, data = load_term(a["term_id"])
    return diff_entries(data, [Entry.model_validate(e) for e in a["entries"]], [Entry.model_validate(e) for e in b["entries"]])


# ---- free teachers (substitution)


@app.get("/api/timetables/{ttid}/free-teachers")
def free_teachers(ttid: int, day: int, period: int, _: dict = Depends(current_user)):
    tt = load_tt(ttid)
    _, data = load_term(tt["term_id"])
    flats, _, _ = tt_flats(data, tt)
    busy = set()
    load = Counter()
    day_load = Counter()
    for f in flats:
        for t in f.teachers:
            load[t] += f.duration
            if f.day == day:
                day_load[t] += f.duration
            if f.day == day and f.period <= period < f.period + f.duration:
                busy.add(t)
    out = []
    for t in data.teachers:
        if t.id in busy or [day, period] in t.unavailable:
            continue
        out.append({"id": t.id, "name": t.name, "cadre": t.cadre, "week": load[t.id], "today": day_load[t.id]})
    out.sort(key=lambda x: (x["today"], x["week"], x["name"]))
    return {"free": out}


# ---- analysis: by hour, by class, by day, by subject, fair hours, free rooms


@app.get("/api/timetables/{ttid}/analysis")
def tt_analysis(ttid: int, _: dict = Depends(current_user)):
    tt = load_tt(ttid)
    term, data = load_term(tt["term_id"])
    flats, _, _ = tt_flats(data, tt)
    return {"timetable": {"id": tt["id"], "name": tt["name"], "status": tt["status"]}, **analysis.report(data, flats)}


@app.get("/api/timetables/{ttid}/analysis.xlsx")
def tt_analysis_xlsx(ttid: int, _: dict = Depends(current_user)):
    tt = load_tt(ttid)
    term, data = load_term(tt["term_id"])
    flats, _, _ = tt_flats(data, tt)
    from .analysis_xlsx import workbook

    return _xlsx(workbook(data, analysis.report(data, flats), tt["name"]), f"{_safe_name('Analysis ' + tt['name'])}.xlsx")


@app.get("/api/terms/{tid}/free-rooms")
def free_rooms(tid: int, date: str, start: str, end: str, _: dict = Depends(current_user)):
    """Halls and laboratories that are free on a date between two times (24 h)."""
    import datetime as _dt

    from .substitute import Engine

    term, data = load_term(tid)
    try:
        d = _dt.date.fromisoformat(date)
        a, b = cie._minutes(start), cie._minutes(end)
    except ValueError as e:
        raise HTTPException(400, f"Check the date and the times: {e}")
    if b <= a:
        raise HTTPException(400, "The end time must be after the start time.")
    if not data.settings.periods or not data.rooms:
        raise HTTPException(400, "Enter the periods and the rooms of this term first.")
    pick = _pick_timetable(tid)
    flats = tt_flats(data, load_tt(pick["id"]))[0] if pick else []
    tests = []
    for t in store.list_tests(tid):
        plan = cie.TestPlan.model_validate(t["plan"])
        tests.append({"id": t["id"], "name": t["name"], "plan": plan, "view": cie.build(data, plan)})
    off = leave.is_off_day(d, leave.get_settings(), leave.holidays_between(d, d))
    res = analysis.free_rooms(Engine(data, flats, tests), d, a, b, off)
    return {**res, "timetable": {"id": pick["id"], "name": pick["name"], "status": pick["status"]} if pick else None}


# ---- export / publish


@app.get("/api/timetables/{ttid}/export.xlsx")
def tt_xlsx(ttid: int, _: dict = Depends(current_user)):
    tt = load_tt(ttid)
    _, data = load_term(tt["term_id"])
    flats, _, _ = tt_flats(data, tt)
    title = f"{data.settings.term_label or ''} {tt['name']} ({tt['status'].upper()})".strip()
    return _xlsx(export_timetable(data, flats, title, summarize(data, flats)), f"{_safe_name(tt['name'])}.xlsx")


def _pdf_title(data: TermData, tt: dict) -> str:
    status = {"final": "Final", "tentative": "Tentative", "draft": "Draft"}.get(tt["status"], "")
    return f"{status} Time Table {data.settings.term_label}".strip()


@app.get("/api/timetables/{ttid}/export.pdf")
def tt_pdf(ttid: int, kind: str = "master", _: dict = Depends(current_user)):
    if kind not in ("master", "section", "teacher", "room"):
        raise HTTPException(400, "Unknown PDF kind.")
    tt = load_tt(ttid)
    _, data = load_term(tt["term_id"])
    flats, issues, entries = full_check(data, tt)
    title = _pdf_title(data, tt)
    if kind == "master":
        bad = {fid for i in issues if i.severity == "error" for fid in i.flats}
        content = master_pdf(data, flats, title, bad)
    else:
        content = entity_pdf(data, flats, title, kind)
    name = f"{_safe_name(tt['name'])}_{kind}.pdf"
    return Response(content, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{name}"'})


@app.get("/api/timetables/{ttid}/compare/{other}")
def compare(ttid: int, other: int, _: dict = Depends(current_user)):
    a, b = load_tt(ttid), load_tt(other)
    if a["term_id"] != b["term_id"]:
        raise HTTPException(400, "Both timetables must belong to the same term.")
    _, data = load_term(a["term_id"])
    out = []
    for tt in (a, b):
        flats, issues, _ = full_check(data, tt)
        bad = {fid for i in issues if i.severity == "error" for fid in i.flats}
        out.append({
            "id": tt["id"], "name": tt["name"], "kind": tt["kind"], "status": tt["status"],
            "counts": counts(issues), "scorecard": scorecard(data, flats, issues),
            "flats": [flat_dict(f) for f in flats], "bad": sorted(bad),
        })
    # weekly hours per section / subject / batch, side by side, against what the allotment needs
    from .expand import requirements

    need = requirements(data)
    sec_name = {s.id: s.name for s in data.sections}
    sub_name = {s.id: (s.short or s.code) for s in data.subjects}
    cb_name = {c.id: c.name for c in data.combined}
    hrs = []
    for tt in (a, b):
        flats, _, _ = tt_flats(data, tt)
        hm: dict = defaultdict(int)
        for f in flats:
            for s in f.sections:
                hm[(s, f.subject_key, f.batch)] += f.duration
        hrs.append(hm)
    rows = []
    keys = set(need) | set(hrs[0]) | set(hrs[1])
    for k in sorted(keys, key=lambda x: (sec_name.get(x[0], "~"), str(x[1]), -1 if x[2] is None else x[2])):
        s, sk, bt = k
        label = sub_name.get(sk[4:], sk) if sk.startswith("sub:") else cb_name.get(sk[3:], sk.split(":", 1)[-1])
        rows.append({"section": sec_name.get(s, "?"), "subject": label + (f" lab B{bt + 1}" if bt is not None else ""),
                     "need": need.get(k, 0), "a": hrs[0].get(k, 0), "b": hrs[1].get(k, 0)})
    return {"a": out[0], "b": out[1], "hours": rows}


@app.get("/api/timetables/{ttid}/export.csv")
def tt_csv(ttid: int, _: dict = Depends(current_user)):
    tt = load_tt(ttid)
    _, data = load_term(tt["term_id"])
    flats, _, _ = tt_flats(data, tt)
    return Response("﻿" + export_csv(data, flats), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{_safe_name(tt["name"])}.csv"'})


class PublishIn(BaseModel):
    revision: int
    published: bool


@app.post("/api/timetables/{ttid}/publish")
def publish(ttid: int, body: PublishIn, user: dict = Depends(need("editor"))):
    tt = load_tt(ttid)
    _, data = load_term(tt["term_id"])
    fields: dict[str, Any] = {"published": 1 if body.published else 0}
    if body.published:
        _gate(tt, "published")
        fields["snapshot"] = _snapshot(data, tt)
        if not tt.get("public_token"):
            fields["public_token"] = store.new_token()
    rev = store.update_timetable(ttid, body.revision, **fields)
    store.audit(user["username"], "published" if body.published else "unpublished", {"timetable": ttid})
    reconcile(tt["term_id"], user["username"])
    return {"revision": rev, "token": fields.get("public_token") or tt.get("public_token")}


@app.get("/api/public/{token}")
def public(token: str):
    tt = store.get_timetable_by_token(token)
    if not tt or not tt.get("snapshot"):
        raise HTTPException(404, "This timetable is not published.")
    return tt["snapshot"]


# ------------------------------------------------------- faculty accounts


class FacultyAccountsIn(BaseModel):
    password: str
    include_lab_staff: bool = True


@app.post("/api/terms/{tid}/faculty-accounts")
def faculty_accounts(tid: int, body: FacultyAccountsIn, user: dict = Depends(need("admin"))):
    _, data = load_term(tid)
    try:
        auth.check_password_rules(body.password)
    except ValueError as e:
        raise HTTPException(400, str(e))
    linked = {(u.get("teacher") or "").lower() for u in store.list_users() if u["role"] == "faculty"}
    pw = auth.hash_password(body.password)
    created, skipped = [], []
    for t in data.teachers:
        key = t.short or t.name
        if not body.include_lab_staff and t.cadre.strip().lower() in cie.LAB_CADRES:
            continue
        if key.lower() in linked:
            skipped.append(t.name)
            continue
        base = auth.faculty_username(t.short, t.name)
        uname, n = base, 2
        while store.get_user(uname):
            uname, n = f"{base}{n}", n + 1
        store.create_user(uname, pw, "faculty", teacher=key, must_change=True)
        linked.add(key.lower())
        created.append({"username": uname, "name": t.name})
    store.audit(user["username"], "faculty_accounts_created", {"term": tid, "count": len(created)})
    return {"created": created, "skipped": skipped}


def _teacher_term(key: str):
    """The term whose timetable this teacher follows today: in force by its dates, then without dates, then any with a timetable, then the newest."""
    import datetime as _d
    k, today, kept = (key or "").strip().lower(), _d.date.today().isoformat(), keep.current()
    best = None
    for t in store.list_terms():
        try:
            term, data = keep.once(kept, ("term", t["id"]), lambda: load_term(t["id"]))
        except HTTPException:  # one damaged old term must not take every teacher's page down
            continue
        tch = next((x for x in data.teachers if (x.short or x.name).strip().lower() == k), None)
        if not tch:
            continue
        a, b = t.get("effective_from"), t.get("effective_to")
        has = store.in_force(store.list_timetables(t["id"])) is not None
        force = 2 if (a or b) and (not a or a <= today) and (not b or today <= b) else 1 if not (a or b) else 0
        rank = (has, force, t["id"])
        if best is None or rank > best[0]:
            best = (rank, term, data, tch)
    return best[1:] if best else (None, None, None)


@app.get("/api/my")
def my_timetable(user: dict = Depends(current_user)):
    key = user.get("teacher")
    if user["role"] != "faculty" or not key:
        raise HTTPException(400, "This page is for faculty accounts.")
    term, data, tch = _teacher_term(key)
    if tch is None:
        return {"teacher": None, "message": "Your name is not in any term yet. Ask the HOD."}
    tts = store.list_timetables(term["id"])
    pick = store.in_force(tts)
    flats_out = []
    kept = keep.current()
    if pick:
        flats = keep.once(kept, ("flats", pick["id"]), lambda: tt_flats(data, load_tt(pick["id"]))[0])
        flats_out = [flat_dict(f) for f in flats if tch.id in f.teachers]

    def all_duties() -> list[tuple]:
        out = []
        for row in store.list_tests(term["id"]):
            try:
                view = cie.build(data, cie.TestPlan.model_validate(row["plan"]))
            except Exception:
                continue
            out += [(d["teacher"], row["name"], d["items"]) for d in view["duties"]]
        return out
    duties = [{**x, "test": name} for who, name, items in keep.once(kept, ("duties", term["id"]), all_duties) if who == tch.id for x in items]
    duties.sort(key=lambda x: (x["date"], cie._minutes(x["start"])))
    st = data.settings
    return {
        "teacher": {"id": tch.id, "name": tch.name, "short": tch.short, "designation": tch.designation},
        "term": {"id": term["id"], "name": term["name"], "label": st.term_label},
        "timetable": {"name": pick["name"], "status": pick["status"]} if pick else None,
        "settings": {"days": st.days, "periods": [p.model_dump() for p in st.periods], "closed": st.closed, "institution": st.institution,
                     "society": st.society, "department": st.department, "signatures": st.signatures},
        "flats": flats_out,
        "names": {
            "section": {s.id: s.name for s in data.sections},
            "room": {r.id: r.name for r in data.rooms},
            "teacher": {t.id: t.short or t.name for t in data.teachers},
            "subject": {s.id: s.short or s.code for s in data.subjects},
        },
        "duties": duties,
    }


# --------------------------------------------------------------- CIE tests


def _exam_context(term_id: int, data: TermData, semesters: list[str]):
    """(away, busy) for the exam planner: approved leave of each teacher, and classes that an examination does NOT suspend
    (classes of semesters that are not writing this test)."""
    from .substitute import hm
    import datetime as _dt
    key2id = {(t.short or t.name).strip().lower(): t.id for t in data.teachers}
    away: dict = defaultdict(list)
    for a in leave.list_apps(status=["approved"], limit=100000):
        tid_ = key2id.get(a["teacher_key"].lower())
        if not tid_:
            continue
        x, e = _dt.date.fromisoformat(a["start"]), _dt.date.fromisoformat(a["end"])
        while x <= e:
            away[(tid_, x.isoformat())].append(a["half"] or "")
            x += _dt.timedelta(days=1)
    pick = _pick_timetable(term_id)
    classes: dict = defaultdict(list)
    if pick:
        try:
            flats, _, _ = tt_flats(data, load_tt(pick["id"]))
            secs = {s.id: s for s in data.sections}
            st = data.settings
            spans = []
            for i, p in enumerate(st.periods):
                a, b = hm(p.start), hm(p.end)
                spans.append((a, b) if a is not None and b is not None and b > a else (9 * 60 + i * 60, 10 * 60 + i * 60))
            sems = {str(x) for x in semesters}
            for f in flats:
                if all(str(secs[x].semester) in sems for x in f.sections if x in secs) and f.sections:
                    continue  # suspended by the examination
                a = spans[min(f.period, len(spans) - 1)][0]
                b = spans[min(len(spans) - 1, f.period + f.duration - 1)][1]
                for t in f.teachers:
                    classes[(t, f.day)].append((a, b))
        except Exception:
            classes = defaultdict(list)
    days = [d.strip().lower()[:3] for d in data.settings.days]

    def busy(t, iso, s0, e0):
        wd = _dt.date.fromisoformat(iso).strftime("%a").lower()
        if wd not in days:
            return False
        return any(a < e0 and s0 < b for a, b in classes.get((t, days.index(wd)), ()))
    return away, busy


def _prune_exam_people(term_id: int, data: TermData) -> None:
    """A teacher who left the term cannot keep exam duties: remove them and give those papers to someone else."""
    tids = {t.id for t in data.teachers}
    for row in store.list_tests(term_id):
        try:
            plan = cie.TestPlan.model_validate(row["plan"])
        except Exception:
            continue
        bad_papers = set()
        for k, ppl in list(plan.people.items()):
            ids = ([ppl.staff] if ppl.staff else []) + list(ppl.invig)
            if any(t not in tids for t in ids):
                bad_papers.add(k.split("|")[0])
                plan.people.pop(k, None)
        if bad_papers:
            away, busy = _exam_context(term_id, data, plan.semesters)
            plan.people = cie.assign_people(data, plan, only=bad_papers, away=away, busy=busy)
            store.save_test(row["id"], row["revision"], plan.name, plan.model_dump())
            store.audit("system", "exam_duties_reassigned", {"test": row["id"], "reason": "faculty removed"})




class TestIn(BaseModel):
    name: str = Field("1st IA Test", min_length=1, max_length=80)
    dates: list[str] = Field(default_factory=list)
    semesters: list[str] = Field(default_factory=list)
    times: dict[str, list[dict]] = Field(default_factory=dict)
    exclude: list[str] = Field(default_factory=list)
    max_per_day: int = Field(2, ge=1, le=6)
    kind: Literal["CIE", "SEE"] = "CIE"
    squad_size: int = Field(0, ge=0, le=10)


def _plan_from(body: TestIn, data: TermData, keep: Optional[cie.TestPlan] = None) -> cie.TestPlan:
    sems = [s for s in body.semesters if s in cie.semesters_of(data)]
    if not sems:
        raise HTTPException(400, "Choose at least one semester.")
    if not body.dates:
        raise HTTPException(400, "Add the test dates.")
    tids = {t.id for t in data.teachers}
    try:
        return cie.TestPlan(name=body.name, dates=body.dates, semesters=sems, kind=body.kind,
                            times={s: body.times.get(s) or (cie.see_times() if body.kind == "SEE" else cie.default_times(s)) for s in sems},
                            exclude=[t for t in body.exclude if t in tids], max_per_day=body.max_per_day, squad_size=body.squad_size,
                            attenders=keep.attenders if keep else [])
    except ValidationError as e:
        raise HTTPException(400, "; ".join(str(x.get("msg", "")).replace("Value error, ", "") for x in e.errors()))


def load_test(test_id: int) -> tuple[dict, TermData, cie.TestPlan]:
    row = store.get_test(test_id)
    if not row:
        raise HTTPException(404, "Test timetable not found.")
    _, data = load_term(row["term_id"])
    return row, data, cie.TestPlan.model_validate(row["plan"])


def _test_view(row: dict, data: TermData, plan: cie.TestPlan, messages=None) -> dict:
    view = cie.build(data, plan, holidays={h["date"] for h in leave.list_holidays()})
    return {
        "test": {"id": row["id"], "term_id": row["term_id"], "name": row["name"], "revision": row["revision"], "updated_at": row["updated_at"]},
        "plan": plan.model_dump(),
        "messages": messages or [],
        "teachers": [{"id": t.id, "name": t.name, "short": t.short, "lab": t.cadre.strip().lower() in cie.LAB_CADRES} for t in data.teachers],
        "semesters": cie.semesters_of(data),
        **view,
    }


@app.get("/api/terms/{tid}/tests")
def list_tests(tid: int, _: dict = Depends(current_user)):
    _, data = load_term(tid)
    out = []
    for r in store.list_tests(tid):
        p = r["plan"]
        out.append({"id": r["id"], "name": r["name"], "semesters": p.get("semesters", []), "dates": p.get("dates", []), "updated_at": r["updated_at"]})
    sems = cie.semesters_of(data)
    return {"tests": out, "semesters": sems, "default_times": {s: cie.default_times(s) for s in sems}, "see_times": cie.see_times(),
            "teachers": [{"id": t.id, "name": t.name, "lab": t.cadre.strip().lower() in cie.LAB_CADRES} for t in data.teachers]}


@app.post("/api/terms/{tid}/tests")
def create_test(tid: int, body: TestIn, user: dict = Depends(need("editor"))):
    _, data = load_term(tid)
    p0 = _plan_from(body, data)
    last = next((x for x in store.list_tests(tid) if x["plan"].get("attenders")), None)
    if last:  # the same office attenders as in the last examination of this term
        p0.attenders = cie.TestPlan.model_validate(last["plan"]).attenders
    away, busy = _exam_context(tid, data, p0.semesters)
    plan, msgs = cie.generate(data, p0, away=away, busy=busy)
    test_id = store.create_test(tid, plan.name, plan.model_dump())
    store.audit(user["username"], "test_created", {"term": tid, "test": test_id, "name": plan.name})
    reconcile(tid, user["username"])
    row, data, plan = load_test(test_id)
    return _test_view(row, data, plan, msgs)


@app.get("/api/tests/{test_id}")
def get_test(test_id: int, _: dict = Depends(current_user)):
    row, data, plan = load_test(test_id)
    return _test_view(row, data, plan)


class TestSaveIn(TestIn):
    revision: int
    regenerate: bool = True


@app.put("/api/tests/{test_id}")
def save_test(test_id: int, body: TestSaveIn, user: dict = Depends(need("editor"))):
    row, data, old = load_test(test_id)
    plan = _plan_from(body, data, old)
    msgs: list[str] = []
    away, busy = _exam_context(row["term_id"], data, plan.semesters)
    if body.regenerate:
        plan, msgs = cie.generate(data, plan, away=away, busy=busy)
    else:
        plan.slots, plan.people, plan.squad, plan.attend = old.slots, old.people, old.squad, old.attend
        cie.complete_duties(data, plan, away=away, busy=busy)
    rev = store.save_test(test_id, body.revision, plan.name, plan.model_dump())
    store.audit(user["username"], "test_changed", {"test": test_id, "regenerated": body.regenerate})
    reconcile(row["term_id"], user["username"])
    row, data, plan = load_test(test_id)
    return _test_view(row, data, plan, msgs)


class TestMoveIn(BaseModel):
    revision: int
    paper: str
    slot: list[int] = Field(min_length=2, max_length=2)


@app.post("/api/tests/{test_id}/move")
def move_paper(test_id: int, body: TestMoveIn, user: dict = Depends(need("editor"))):
    row, data, plan = load_test(test_id)
    if body.paper not in {p.key for p in cie.papers(data, plan.semesters)}:
        raise HTTPException(400, "Unknown paper.")
    d, s = body.slot
    if not (0 <= d < len(plan.dates) and 0 <= s < 6):
        raise HTTPException(400, "No such session.")
    plan.slots[body.paper] = [d, s]
    away, busy = _exam_context(row["term_id"], data, plan.semesters)
    plan.people = cie.assign_people(data, plan, only={body.paper}, away=away, busy=busy)
    cie.complete_duties(data, plan, away=away, busy=busy)
    store.save_test(test_id, body.revision, plan.name, plan.model_dump())
    store.audit(user["username"], "test_paper_moved", {"test": test_id, "paper": body.paper, "slot": body.slot})
    reconcile(row["term_id"], user["username"])
    row, data, plan = load_test(test_id)
    return _test_view(row, data, plan)


class TestPeopleIn(BaseModel):
    revision: int
    row: str
    staff: Optional[str] = None
    invig: list[str] = Field(default_factory=list)


@app.post("/api/tests/{test_id}/people")
def set_people(test_id: int, body: TestPeopleIn, user: dict = Depends(need("editor"))):
    row, data, plan = load_test(test_id)
    tids = {t.id for t in data.teachers}
    if any(t not in tids for t in ([body.staff] if body.staff else []) + body.invig):
        raise HTTPException(400, "Unknown faculty member.")
    if body.row not in {r["key"] for r in cie.build(data, plan)["rows"]}:
        raise HTTPException(400, "Unknown row.")
    away, _b = _exam_context(row["term_id"], data, plan.semesters)
    view_row = next((r for r in cie.build(data, plan)["rows"] if r["key"] == body.row), None)
    if view_row and view_row.get("date"):
        from .substitute import hm as _hm
        s0 = _hm(view_row["start"])
        for t in ([body.staff] if body.staff else []) + body.invig:
            for h in away.get((t, view_row["date"]), ()):
                if not h or (h == "FN" and s0 < cie.LUNCH_MIN) or (h == "AN" and s0 >= cie.LUNCH_MIN):
                    nm = next((x.name for x in data.teachers if x.id == t), t)
                    raise HTTPException(409, f"{nm} is on approved leave on {view_row['date']}; choose another person.")
    plan.people[body.row] = cie.RowPeople(staff=body.staff or None, invig=[t for t in dict.fromkeys(body.invig) if t])
    store.save_test(test_id, body.revision, plan.name, plan.model_dump())
    store.audit(user["username"], "test_people_changed", {"test": test_id, "row": body.row})
    reconcile(row["term_id"], user["username"])
    row, data, plan = load_test(test_id)
    return _test_view(row, data, plan)


class SquadIn(BaseModel):
    revision: int
    key: str
    members: list[str] = Field(default_factory=list, max_length=20)


@app.get("/api/tests/{test_id}/squad-free")
def squad_free(test_id: int, key: str, _: dict = Depends(need("editor"))):
    """Faculty who can be in the squad on this half day (best first)."""
    row, data, plan = load_test(test_id)
    b = next((x for x in cie.squad_blocks(data, plan) if x["key"] == key), None)
    if not b:
        raise HTTPException(404, "No papers are written on that half day.")
    away, busy = _exam_context(row["term_id"], data, plan.semesters)
    return {"free": cie.squad_free(data, plan, b, away, busy)}


@app.post("/api/tests/{test_id}/squad")
def set_squad(test_id: int, body: SquadIn, user: dict = Depends(need("editor"))):
    row, data, plan = load_test(test_id)
    b = next((x for x in cie.squad_blocks(data, plan) if x["key"] == body.key), None)
    if not b or not plan.squad_size:
        raise HTTPException(400, "There is no squad on that half day.")
    away, busy = _exam_context(row["term_id"], data, plan.semesters)
    free = cie.squad_free(data, plan, b, away, busy)
    names = {t.id: t.name for t in data.teachers}
    for t in body.members:
        if t not in names:
            raise HTTPException(400, "Unknown faculty member.")
        if t not in free:
            raise HTTPException(409, f"{names[t]} is not free on that half day (hall duty, class, leave or marked away). Choose another person.")
    plan.squad[body.key] = list(dict.fromkeys(body.members))
    store.save_test(test_id, body.revision, plan.name, plan.model_dump())
    store.audit(user["username"], "test_squad_changed", {"test": test_id, "key": body.key})
    reconcile(row["term_id"], user["username"])
    row, data, plan = load_test(test_id)
    return _test_view(row, data, plan)


class AttendersIn(BaseModel):
    revision: int
    attenders: list[cie.Attender] = Field(default_factory=list, max_length=60)
    again: bool = False  # share all halls out again


@app.put("/api/tests/{test_id}/attenders")
def set_attenders(test_id: int, body: AttendersIn, user: dict = Depends(need("editor"))):
    row, data, plan = load_test(test_id)
    ids = [a.id for a in body.attenders]
    names = [a.name.lower() for a in body.attenders]
    if len(set(ids)) != len(ids) or len(set(names)) != len(names):
        raise HTTPException(400, "The same attender is in the list twice. Add an initial or the staff number to tell two people apart.")
    plan.attenders = body.attenders
    if body.again:
        plan.attend = {}
    cie.complete_duties(data, plan, *_exam_context(row["term_id"], data, plan.semesters))
    store.save_test(test_id, body.revision, plan.name, plan.model_dump())
    store.audit(user["username"], "test_attenders_changed", {"test": test_id, "attenders": len(ids)})
    row, data, plan = load_test(test_id)
    return _test_view(row, data, plan)


class AttendIn(BaseModel):
    revision: int
    key: str
    attender: str


@app.post("/api/tests/{test_id}/attend")
def set_attend(test_id: int, body: AttendIn, user: dict = Depends(need("editor"))):
    row, data, plan = load_test(test_id)
    if body.attender not in {a.id for a in plan.attenders}:
        raise HTTPException(400, "Unknown attender.")
    if body.key not in {x["key"] for x in cie.build(data, plan)["attend"]}:
        raise HTTPException(400, "That hall is not used in that session.")
    plan.attend[body.key] = body.attender
    store.save_test(test_id, body.revision, plan.name, plan.model_dump())
    store.audit(user["username"], "test_attender_set", {"test": test_id, "key": body.key})
    row, data, plan = load_test(test_id)
    return _test_view(row, data, plan)


@app.post("/api/tests/{test_id}/notify")
def notify_duties(test_id: int, user: dict = Depends(need("editor"))):
    """Tell every faculty member their duties of this examination (in the app and by e-mail), with the attender of each hall."""
    row, data, plan = load_test(test_id)
    view = cie.build(data, plan, holidays={h["date"] for h in leave.list_holidays()})
    if view["counts"]["error"]:
        raise HTTPException(409, "Fix the errors in the check first; otherwise faculty would get wrong duties.")
    keys = {t.id: (t.short or t.name).strip() for t in data.teachers}
    told, no_login = 0, []
    for d in view["duties"]:
        key = keys.get(d["teacher"])
        lines = [f"{x['date_text']}, {x['time_text']}: {x['role']}" + (f", {x['class']} {x['subject']}".rstrip() if x["rooms"] else "") + (f", hall {' & '.join(x['rooms'])}" if x["rooms"] else "")
                 + (f". Attender: {', '.join(a['name'] + (' (' + a['phone'] + ')' if a['phone'] else '') for a in x['attenders'])}" if x["attenders"] else "") for x in d["items"]]
        ids = leave.teacher_user_ids(key)
        if not ids:
            no_login.append(d["name"])
        leave.notify(ids, f"{plan.name}: your {d['count']} duty(ies)", "; ".join(lines), "#/")
        _leave_router.mail_teacher(key, f"{plan.name}: your examination duties", f"Your duties for {plan.name}", lines, [], None, "exam")
        told += bool(ids)
    store.audit(user["username"], "test_duties_sent", {"test": test_id, "faculty": told})
    return {"told": told, "no_login": no_login}


@app.get("/api/tests/{test_id}/duty.pdf")
def duty_pdf(test_id: int, kind: Literal["squad", "attenders"] = "squad", _: dict = Depends(current_user)):
    row, data, plan = load_test(test_id)
    view = cie.build(data, plan)
    if kind == "squad" and not view["squad"]:
        raise HTTPException(400, "This examination has no squad. Set the squad size first.")
    if kind == "attenders" and not plan.attenders:
        raise HTTPException(400, "Enter the attenders first.")
    f = cie_export.squad_pdf if kind == "squad" else cie_export.attender_pdf
    name = _safe_name(f"{plan.name} {'squad' if kind == 'squad' else 'attenders'}")
    return Response(f(data, plan.name, view), media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{name}.pdf"'})


@app.delete("/api/tests/{test_id}")
def delete_test(test_id: int, user: dict = Depends(need("editor"))):
    row, _, _ = load_test(test_id)
    trash.remove("test", test_id, user["username"])
    store.audit(user["username"], "test_deleted", {"test": test_id, "name": row["name"]})
    reconcile(row["term_id"], user["username"])
    return {"ok": True}


@app.get("/api/tests/{test_id}/export.pdf")
def test_pdf_export(test_id: int, _: dict = Depends(current_user)):
    row, data, plan = load_test(test_id)
    pdf = cie_export.test_pdf(data, plan.name, data.settings.term_label, cie.build(data, plan))
    return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{_safe_name(plan.name)}.pdf"'})


@app.get("/api/tests/{test_id}/export.xlsx")
def test_xlsx_export(test_id: int, _: dict = Depends(current_user)):
    row, data, plan = load_test(test_id)
    return _xlsx(cie_export.test_xlsx(data, plan.name, data.settings.term_label, cie.build(data, plan)), f"{_safe_name(plan.name)}.xlsx")


# ------------------------------------------------------------------ seating and table stickers


def load_seating(sid: int) -> tuple[dict, TermData, seating.SeatPlan]:
    row = seating.get(sid)
    if not row:
        raise HTTPException(404, "Seating plan not found.")
    _, data = load_term(row["term_id"])
    return row, data, seating.SeatPlan.model_validate(row["plan"])


def _seat(fn):
    try:
        return fn()
    except seating.SeatingError as e:
        raise HTTPException(400, str(e))


def _seating_view(sid: int) -> dict:
    row, _, plan = load_seating(sid)
    return {"id": row["id"], "term_id": row["term_id"], "revision": row["revision"], "plan": plan.model_dump(), "result": _seat(lambda: seating.seat(plan))}


@app.get("/api/terms/{tid}/seatings")
def list_seatings(tid: int, _: dict = Depends(current_user)):
    load_term(tid)
    return [{"id": r["id"], "title": r["title"], "kind": r["plan"].get("kind"), "date": r["plan"].get("date"), "session": r["plan"].get("session"), "classes": [g["name"] for g in r["plan"]["groups"]],
             "halls": [x["name"] for x in r["plan"]["halls"]], "updated_at": r["updated_at"]} for r in seating.rows(tid)]


@app.post("/api/terms/{tid}/seatings")
def create_seating(tid: int, body: seating.SeatPlan, user: dict = Depends(need("editor"))):
    load_term(tid)
    _seat(lambda: seating.seat(body))
    sid = seating.create(tid, body)
    store.audit(user["username"], "seating_created", {"term": tid, "seating": sid, "title": body.title})
    return _seating_view(sid)


@app.get("/api/seatings/{sid}")
def get_seating(sid: int, _: dict = Depends(current_user)):
    return _seating_view(sid)


@app.put("/api/seatings/{sid}")
def save_seating(sid: int, revision: int, body: seating.SeatPlan, user: dict = Depends(need("editor"))):
    load_seating(sid)
    _seat(lambda: seating.seat(body))
    seating.save(sid, revision, body)
    store.audit(user["username"], "seating_changed", {"seating": sid})
    return _seating_view(sid)


@app.delete("/api/seatings/{sid}")
def delete_seating(sid: int, user: dict = Depends(need("editor"))):
    row, _, _ = load_seating(sid)
    trash.remove("seating", sid, user["username"])
    store.audit(user["username"], "seating_deleted", {"seating": sid, "title": row["title"]})
    return {"ok": True}


@app.get("/api/seatings/{sid}/stickers.pdf")
def seating_stickers(sid: int, layout: Literal["24", "14", "40"] = "24", hall: str = "", _: dict = Depends(current_user)):
    _r, data, plan = load_seating(sid)
    pdf = _seat(lambda: seating.stickers_pdf(data, plan, layout, hall))
    return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{_safe_name("Stickers " + plan.title + " " + hall)}.pdf"'})


@app.get("/api/seatings/{sid}/charts.pdf")
def seating_charts(sid: int, _: dict = Depends(current_user)):
    _r, data, plan = load_seating(sid)
    return Response(_seat(lambda: seating.charts_pdf(data, plan)), media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{_safe_name("Seating " + plan.title)}.pdf"'})


@app.get("/api/seatings/{sid}/list.xlsx")
def seating_xlsx(sid: int, _: dict = Depends(current_user)):
    _r, _d, plan = load_seating(sid)
    return _xlsx(_seat(lambda: seating.workbook(plan)), f"{_safe_name('Seating ' + plan.title)}.xlsx")


# ------------------------------------------------------------------ search


def _pick_timetable(term_id: int) -> Optional[dict]:
    """The timetable everyone should follow: Final, else published, else the newest."""
    tts = store.list_timetables(term_id)
    return (store.in_force(tts)
            or next((t for t in tts if t["kind"] == "generated"), None) or (tts[0] if tts else None))


@app.get("/api/search")
def search_api(q: str = "", term: Optional[int] = None, day: Optional[int] = None, minute: Optional[int] = None,
               user: dict = Depends(current_user)):
    q = q.strip()[:200]
    if user["role"] == "faculty":
        t, _, _ = _teacher_term(user.get("teacher") or "")
        if t is None:
            raise HTTPException(404, "No term found for your account.")
        term = t["id"]
    if term is None:
        terms = store.list_terms()
        if not terms:
            raise HTTPException(404, "There is no term yet.")
        term = terms[0]["id"]
    t, data = load_term(term)
    pick = _pick_timetable(term)
    flats = []
    if pick:
        flats, _, _ = tt_flats(data, load_tt(pick["id"]))
    tests = []
    for row in store.list_tests(term):
        try:
            v = cie.build(data, cie.TestPlan.model_validate(row["plan"]))
            tests.append({"name": row["name"], "rows": v["rows"]})
        except Exception:
            continue
    # "today" from the browser's clock (the server may be in another time zone); Python weekday: Mon = 0
    if day is not None and not 0 <= day <= 6:
        day = None
    if minute is not None and not 0 <= minute < 24 * 60:
        minute = None
    res = search.Engine(data, flats, tests).answer(q, day, minute) if q else {"query": "", "understood": [], "answers": []}
    res["term"] = {"id": t["id"], "name": t["name"]}
    res["timetable"] = {"id": pick["id"], "name": pick["name"], "status": pick["status"]} if pick else None
    if not pick and q:
        res["answers"].insert(0, {"title": "No timetable yet", "lines": ["This term has no timetable, so only allotment questions can be answered."], "kind": "info"})
    return res


# ------------------------------------------------------------------ pages


# ------------------------------------------------------------- leave management

from .leave_api import Helpers, build_router  # noqa: E402

_leave_router = build_router(Helpers(load_term, load_tt, tt_flats, current_user))
RECONCILE["fn"] = _leave_router.reconcile_fn
app.include_router(_leave_router)
_inbox_router = inbox_api.build_router(current_user, load_term, _leave_router)
app.include_router(_inbox_router)
app.include_router(golive.build_router(need, app))
app.include_router(desk.build_router(current_user, _leave_router.shared))
app.include_router(trash.build_router(need, reconcile))


@app.get("/sw.js")
def service_worker():
    # served from the root so the installed app (PWA) covers every page
    return FileResponse(STATIC / "sw.js", media_type="text/javascript", headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"})


@app.get("/manifest.webmanifest")
def manifest():
    return FileResponse(STATIC / "manifest.webmanifest", media_type="application/manifest+json")


@app.get("/healthz")
def health():
    b = cloud_backup.status()
    return {"ok": True, "version": VERSION, "backup": b["enabled"], "saved": b["last_save"], "restored": b["restored"],
            "backup_ok": b["last_error"] is None, "backup_error": (b["last_error"] or "")[:160] or None, "has_data": bool(store.list_terms())}


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/p/{token}")
def public_page(token: str):
    return FileResponse(STATIC / "public.html")


app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.on_event("startup")
async def _few_at_a_time() -> None:
    """Requests that are worked on at the same moment; the others wait a little. The usual 40 would each hold a timetable in memory,
    and a server with 512 MB is stopped when a whole department opens the app together."""
    from anyio import to_thread

    to_thread.current_default_thread_limiter().total_tokens = max(2, int(os.environ.get("TT_THREADS", "8") or 8))


@app.on_event("startup")
def _mock_data() -> None:
    """Online demo: refill an empty database with mock data (TT_MOCK_DATA=1, see app/mock.py)."""
    from . import mock

    mock.start(app)
    cloud_backup.start(store.DATA_DIR)
    inbox_api.start(_inbox_router.digest_run)


@app.on_event("shutdown")
def _final_backup() -> None:
    inbox_api.stop()
    cloud_backup.stop(store.DATA_DIR)
