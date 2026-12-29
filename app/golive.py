"""From the demo to real use.

The demo (app/mock.py) fills the system with invented leave records and gives every teacher the same password. Before the college works
with it, the super admin presses "Start real use" once: the invented records go, master data, timetables, examinations, holidays and rules
stay, and every teacher gets a first password of their own on a slip. After that neither the demo nor this step can run again, so real
records cannot be removed by a wrong click.
"""
from __future__ import annotations

import io
import json
import secrets
import shutil
import threading
import time
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel

from . import auth, backup, meta, store

SINCE = "real_use_since"
# what people did while trying the system; children before parents
RECORDS = ("leave_files", "leave_actions", "leave_subs", "cover_requests", "leave_apps", "leave_ledger", "leave_counters",
           "notifications", "mail_log", "circular_people", "circulars", "office_requests")
LETTERS = "abcdefghjkmnpqrstuvwxyz"  # without i, l and o, which are misread on paper
DIGITS = "23456789"
_busy = threading.Lock()
_job: dict = {"state": "idle"}  # the demo refresh


def since() -> Optional[float]:
    v = meta.get(SINCE)
    return float(v) if v else None


def is_demo() -> bool:
    """Demo records were created here and real use has not started."""
    if since():
        return False
    with store.conn() as c:
        return c.execute("SELECT 1 FROM audit WHERE action='mock_data' LIMIT 1").fetchone() is not None


def counts() -> dict:
    with store.conn() as c:
        one = lambda q: c.execute(q).fetchone()[0]
        return {"leave": one("SELECT COUNT(*) FROM leave_apps"), "requests": one("SELECT COUNT(*) FROM cover_requests"), "circulars": one("SELECT COUNT(*) FROM circulars"),
                "terms": one("SELECT COUNT(*) FROM terms"), "timetables": one("SELECT COUNT(*) FROM timetables"), "exams": one("SELECT COUNT(*) FROM tests"),
                "teachers": one("SELECT COUNT(*) FROM users WHERE role='faculty'"), "waiting": one("SELECT COUNT(*) FROM users WHERE role IN ('faculty','principal') AND must_change=1 AND active=1"),
                "open_types": one("SELECT COUNT(*) FROM leave_types WHERE active=1"), "last_leave": one("SELECT MAX(created_at) FROM leave_apps")}


def _clear(c) -> None:
    for t in RECORDS:
        c.execute(f"DELETE FROM {t}")


def _remove_files() -> None:
    """The documents of the removed records (the rows are gone already; a file that is still open somewhere is only left behind)."""
    folder = store.DATA_DIR / "leave_files"
    if folder.exists():
        for p in folder.iterdir():
            shutil.rmtree(p, ignore_errors=True) if p.is_dir() else p.unlink(missing_ok=True)


def new_password() -> str:
    pick = lambda chars, n: "".join(secrets.choice(chars) for _ in range(n))
    return f"{pick(LETTERS, 4)}-{pick(DIGITS, 4)}-{pick(LETTERS, 2)}"


def _names() -> dict[str, dict]:
    """Every teacher by key, the newest term first."""
    out: dict[str, dict] = {}
    for t in store.list_terms():
        term = store.get_term(t["id"])
        for x in (term or {}).get("data", {}).get("teachers", []):
            key = (x.get("short") or x.get("name") or "").strip()
            out.setdefault(key.lower(), {"key": key, "name": x.get("name") or key, "designation": x.get("designation") or "", "department": x.get("department") or ""})
    return out


def _people(only_waiting: bool = False) -> list[dict]:
    names, out = _names(), []
    for u in store.list_users():
        if u["role"] not in ("faculty", "principal") or not u["active"] or (only_waiting and not u["must_change"]):
            continue
        t = names.get((u.get("teacher") or "").lower(), {})
        out.append({"id": u["id"], "username": u["username"], "role": u["role"], "name": "Principal" if u["role"] == "principal" else t.get("name") or u.get("teacher") or u["username"],
                    "designation": t.get("designation", ""), "department": t.get("department", "")})
    return sorted(out, key=lambda x: (x["role"] != "principal", x["username"]))


def _missing_accounts() -> list[dict]:
    """Teachers of the terms who have no login yet."""
    users = store.list_users()
    linked, taken, out = {(u.get("teacher") or "").lower() for u in users if u["role"] == "faculty"}, {u["username"].lower() for u in users}, []
    for k, t in _names().items():
        if not k or k in linked:
            continue
        base = auth.faculty_username(t["key"], t["name"])
        name, n = base, 2
        while name in taken:
            name, n = f"{base}{n}", n + 1
        taken.add(name)
        out.append({**t, "username": name})
    return out


def slips_pdf(people: list[dict], site: str) -> bytes:
    """One slip for each person, to be cut and handed over."""
    from xml.sax.saxutils import escape

    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Table, TableStyle

    st = lambda size, bold=False, after=0, col="#14201f": ParagraphStyle("s", fontName="Helvetica-Bold" if bold else "Helvetica", fontSize=size, leading=size * 1.3, spaceAfter=after, textColor=colors.HexColor(col))
    head, name, line, foot = st(8, False, 3, "#4a5553"), st(12, True, 4), st(10.5, False, 2), st(8, False, 0, "#4a5553")
    cells = [[Paragraph("PDA College of Engineering, Kalaburagi. Timetable Management System", head), Paragraph(escape(p["name"]), name), Paragraph(f"Address: <b>{escape(site)}</b>", line),
              Paragraph(f"Username: <b>{escape(p['username'])}</b>", line), Paragraph(f"First password: <font name='Courier-Bold'>{escape(p['password'])}</font>", line),
              Paragraph("At the first login you choose your own password. Keep this slip to yourself.", foot)] for p in people]
    rows = [cells[i:i + 2] + [""] * (2 - len(cells[i:i + 2])) for i in range(0, len(cells), 2)] or [["", ""]]
    buf = io.BytesIO()
    table = Table(rows, colWidths=[95 * mm] * 2, rowHeights=[44 * mm] * len(rows))
    table.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.6, colors.HexColor("#8a9391")), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 5 * mm), ("RIGHTPADDING", (0, 0), (-1, -1), 4 * mm)]))
    SimpleDocTemplate(buf, pagesize=A4, leftMargin=10 * mm, rightMargin=10 * mm, topMargin=12 * mm, bottomMargin=12 * mm, title="First passwords").build([table])
    return buf.getvalue()


class StartIn(BaseModel):
    confirm: str = ""
    leave: str = ""  # "open": keep the open leave types open; "closed": close them until the HOD has checked each rule


class PeopleIn(BaseModel):
    people: list[dict]


def build_router(need, app) -> APIRouter:
    r = APIRouter()
    owner, admin = need("superadmin"), need("admin")

    def alone(fn):
        if not _busy.acquire(blocking=False):
            raise HTTPException(409, "This is already running. Wait a moment.")
        try:
            return fn()
        finally:
            _busy.release()

    @r.get("/api/golive")
    def state(user: dict = Depends(admin)):
        return {"since": since(), "demo": is_demo(), "counts": counts(), "owner": user["role"] == "superadmin", "refresh": dict(_job)}

    @r.get("/api/golive/copy")
    def copy(user: dict = Depends(owner)):
        blob, _ = backup._snapshot(store.DATA_DIR)
        store.audit(user["username"], "data_copy_downloaded")
        return Response(blob, media_type="application/gzip", headers={"Content-Disposition": f'attachment; filename="timetable-data-{time.strftime("%Y-%m-%d-%H%M")}.tar.gz"', "Cache-Control": "no-store"})

    @r.post("/api/golive/demo")
    def refresh_demo(user: dict = Depends(owner)):
        """The invented records again, with dates counted from today."""
        if not is_demo():
            raise HTTPException(409, "Real use has started. Demo records cannot be created any more." if since() else "There are no demo records here.")

        if not _busy.acquire(blocking=False):
            raise HTTPException(409, "This is already running. Wait a moment.")
        _job.clear()
        _job.update(state="running", at=time.time())

        def run():
            try:
                from . import mock
                with store.conn() as c:
                    _clear(c)
                _remove_files()
                n = mock.seed(app, again=True)
                store.audit(user["username"], "demo_refreshed", {"records": n})
                _job.update(state="done", records=n)
            except Exception as e:
                print(f"Demo refresh failed: {e!r}", flush=True)
                _job.update(state="failed")
            finally:
                _busy.release()
        threading.Thread(target=run, name="demo-refresh", daemon=True).start()
        return {"state": "running"}

    @r.post("/api/golive/start")
    def start(body: StartIn, user: dict = Depends(owner)):
        if since():
            raise HTTPException(409, "Real use has already started. Nothing was changed.")
        if body.confirm.strip().upper() != "START":
            raise HTTPException(400, "Type START to confirm.")
        if body.leave not in ("open", "closed"):
            raise HTTPException(400, "Choose whether teachers can apply for leave now.")

        def run():
            if since():
                raise HTTPException(409, "Real use has already started. Nothing was changed.")
            before, people, fresh = counts(), _people(), _missing_accounts()
            for p in people + fresh:  # the slow part, before anything is changed
                p["password"] = new_password()
                p["hash"] = auth.hash_password(p["password"])
            now = time.time()
            with store.conn() as c:  # all or nothing
                _clear(c)
                for p in people:
                    c.execute("UPDATE users SET pw_hash=?, must_change=1 WHERE id=?", (p["hash"], p["id"]))
                    c.execute("DELETE FROM push_devices WHERE user_id=?", (p["id"],))
                for p in fresh:
                    c.execute("INSERT INTO users(username, pw_hash, role, teacher, must_change, created_at) VALUES (?,?,'faculty',?,1,?)", (p["username"], p["hash"], p["key"], now))
                c.execute("UPDATE terms SET name=TRIM(SUBSTR(name, 8)) WHERE name LIKE 'DEMO - %' AND LENGTH(TRIM(SUBSTR(name, 8)))>0")
                # the demo opened every leave type in the name of the super admin; nobody has checked those numbers
                c.execute("UPDATE leave_types SET verified=0, verified_by=NULL, verified_at=NULL, revision=revision+1, updated_at=?" + (", active=0" if body.leave == "closed" else "") +
                          " WHERE verified=1 AND EXISTS (SELECT 1 FROM audit WHERE action='mock_data')", (now,))
                if body.leave == "closed":
                    c.execute("UPDATE leave_types SET active=0 WHERE verified=0")
                c.execute("INSERT INTO app_meta(key, value) VALUES (?,?)", (SINCE, str(now)))
                c.execute("INSERT INTO audit(ts, username, action, detail) VALUES (?,?,?,?)", (now, user["username"], "real_use_started", json.dumps({"removed": {k: before[k] for k in ("leave", "requests", "circulars")}, "logins": len(people) + len(fresh), "leave": body.leave})))
            _remove_files()
            return {"since": now, "people": [{k: p.get(k, "") for k in ("username", "name", "designation", "department", "password")} for p in people + fresh]}
        return alone(run)

    @r.post("/api/golive/passwords")
    def passwords(user: dict = Depends(admin)):
        """New first passwords for those who have not logged in yet (a lost slip, or a closed window)."""
        if not since():
            raise HTTPException(409, "Start real use first.")

        def run():
            people = _people(only_waiting=True)
            if not people:
                raise HTTPException(409, "Everybody has already chosen a password.")
            for p in people:
                p["password"] = new_password()
                p["hash"] = auth.hash_password(p["password"])
            with store.conn() as c:
                # someone may have logged in meanwhile: that password stays
                done = [p for p in people if c.execute("UPDATE users SET pw_hash=? WHERE id=? AND must_change=1", (p["hash"], p["id"])).rowcount]
            store.audit(user["username"], "first_passwords_renewed", {"count": len(done)})
            return {"people": [{k: p[k] for k in ("username", "name", "designation", "department", "password")} for p in done]}
        return alone(run)

    @r.post("/api/golive/slips")
    def slips(body: PeopleIn, request: Request, user: dict = Depends(admin)):
        """The slips as a PDF. The passwords come from the page that has just shown them: the server keeps none."""
        people = [{k: str(p.get(k, ""))[:120] for k in ("username", "name", "password")} for p in body.people[:1000]]
        return Response(slips_pdf(people, str(request.base_url).rstrip("/")), media_type="application/pdf", headers={"Content-Disposition": 'attachment; filename="First-passwords.pdf"', "Cache-Control": "no-store"})

    return r
