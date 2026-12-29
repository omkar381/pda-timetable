"""Small requests of a teacher to the HOD: "something is broken" and "may I leave for an hour".

Neither touches the leave rules or a balance. The college has not given a limit for short permissions, so the HOD sees how many the
teacher had in that month and decides."""
from __future__ import annotations

import datetime as dt
import json
import re
import time
from typing import Callable, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from . import leave as L
from . import push, store

MAX_OPEN = 10  # open problem reports of one teacher
AHEAD = 60  # days in which a permission can be asked for
ABOUT = {"room": "room", "lab": "laboratory", "timetable": "timetable", "other": "other"}
DONE = {"solve": "solved", "decline": "declined", "approve": "approved", "reject": "rejected"}
FOR = {"problem": ("solve", "decline", "message"), "permission": ("approve", "reject", "message")}


class ProblemIn(BaseModel):
    about: Literal["room", "lab", "timetable", "other"]
    place: str = Field("", max_length=60)
    text: str = Field(min_length=5, max_length=1000)


class PermissionIn(BaseModel):
    date: str = Field(max_length=10)
    start: str = Field(max_length=5)
    end: str = Field(max_length=5)
    text: str = Field(min_length=3, max_length=500)


class AnswerIn(BaseModel):
    revision: int
    action: Literal["solve", "decline", "approve", "reject", "message"]
    text: str = Field("", max_length=1000)


def init() -> None:
    with store.conn() as c:
        c.execute("CREATE TABLE IF NOT EXISTS office_requests (id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, user_id INTEGER NOT NULL, teacher_key TEXT NOT NULL COLLATE NOCASE, "
                  "teacher_name TEXT NOT NULL, department TEXT NOT NULL DEFAULT '', about TEXT NOT NULL DEFAULT '', place TEXT NOT NULL DEFAULT '', date TEXT, start_min INTEGER, end_min INTEGER, "
                  "text TEXT NOT NULL, classes TEXT NOT NULL DEFAULT '[]', status TEXT NOT NULL DEFAULT 'open', log TEXT NOT NULL DEFAULT '[]', revision INTEGER NOT NULL DEFAULT 1, "
                  "created_at REAL NOT NULL, updated_at REAL NOT NULL)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_office_requests ON office_requests(status, date)")


def clock(m: int) -> str:
    return f"{m // 60 % 12 or 12}.{m % 60:02d}"


def _row(r) -> dict:
    x = {**dict(r), "classes": json.loads(r["classes"]), "log": json.loads(r["log"])}
    x["title"] = "Short permission" if x["kind"] == "permission" else f"Problem in {x['place']}" if x["place"] else "Problem with the timetable" if x["about"] == "timetable" else "Problem"
    x["when"] = f"{push.plain_text(x['date'])}, {clock(x['start_min'])} to {clock(x['end_min'])}" if x["kind"] == "permission" else ""
    x["over"] = x["kind"] == "permission" and x["status"] == "open" and x["date"] < dt.date.today().isoformat()  # nobody decided in time
    return x


def rows(where: str = "1=1", args: tuple = (), limit: int = 500) -> list[dict]:
    with store.conn() as c:
        return [_row(r) for r in c.execute(f"SELECT * FROM office_requests WHERE {where} ORDER BY id DESC LIMIT ?", (*args, limit))]


def waiting(departments: list[str]) -> list[dict]:
    return [x for x in rows("status='open'") if not x["over"] and (not departments or not x["department"] or x["department"] in departments)]


def away_rows() -> list[tuple[str, str, int, int]]:
    """Approved permissions from today on: these teachers are not free at that time."""
    with store.conn() as c:
        return [tuple(r) for r in c.execute("SELECT teacher_key, date, start_min, end_min FROM office_requests WHERE kind='permission' AND status='approved' AND date>=?", (dt.date.today().isoformat(),))]


def minutes(t: str) -> int:
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", t or ""):
        raise HTTPException(400, "Give the time as hours and minutes, for example 14:15.")
    return int(t[:2]) * 60 + int(t[3:])


def build_router(current_user: Callable, X) -> APIRouter:
    r = APIRouter()

    def staff_only(user: dict = Depends(current_user)) -> dict:
        if user["role"] not in ("admin", "superadmin", "principal"):
            raise HTTPException(403, "Only the HOD, the principal and the super admin can do this.")
        return user

    def month_count(key: str, iso: str) -> int:
        with store.conn() as c:
            return c.execute("SELECT COUNT(*) FROM office_requests WHERE kind='permission' AND status='approved' AND teacher_key=? AND substr(date,1,7)=?", (key, iso[:7])).fetchone()[0]

    def check_time(s: dict, date: str, start: str, end: str) -> dict:
        """The classes in this time, or why it is not possible."""
        d, a, b, now = L.parse_date(date), minutes(start), minutes(end), dt.datetime.now()
        if b <= a:
            raise HTTPException(400, "The end must be later than the beginning.")
        if d < now.date() or (d == now.date() and b <= now.hour * 60 + now.minute):
            raise HTTPException(400, "This time is over already.")
        if (d - now.date()).days > AHEAD:
            raise HTTPException(400, f"Permission can be asked for {AHEAD} days ahead at most.")
        day = X.day_view(s, d, d)["days"][0]
        if day["off"]:
            raise HTTPException(400, f"{push.plain_text(d.isoformat())} is not a working day: {day['off']}.")
        if day["leave"] and not day["leave"]["half"]:
            raise HTTPException(409, "You are on leave on this day.")
        own = rows("kind='permission' AND teacher_key=? AND date=? AND status IN ('open','approved') AND start_min<? AND end_min>?", (s["key"], d.isoformat(), b, a))
        if own:
            raise HTTPException(409, f"You have asked for permission at this time already ({clock(own[0]['start_min'])} to {clock(own[0]['end_min'])}).")
        classes = [{k: x[k] for k in ("label", "name", "sections", "rooms", "start", "end", "kind")} for x in day["items"] if x["start"] is not None and x["start"] < b and a < x["end"]]
        return {"date": d.isoformat(), "a": a, "b": b, "classes": classes}

    def add(user: dict, s: dict, kind: str, **f) -> int:
        now = time.time()
        f = {"kind": kind, "user_id": user["id"], "teacher_key": s["key"], "teacher_name": s["name"], "department": s["department"], "created_at": now, "updated_at": now,
             "log": json.dumps([{"ts": now, "by": s["name"], "what": "sent", "text": ""}]), **f}
        with store.conn() as c:
            if kind == "problem" and c.execute("SELECT COUNT(*) FROM office_requests WHERE kind='problem' AND status='open' AND user_id=?", (user["id"],)).fetchone()[0] >= MAX_OPEN:
                raise HTTPException(409, f"{MAX_OPEN} of your reports are still open. Wait for an answer, or withdraw one.")
            rid = c.execute(f"INSERT INTO office_requests({', '.join(f)}) VALUES ({', '.join('?' * len(f))})", list(f.values())).lastrowid
        x = rows("id=?", (rid,))[0]
        L.notify(hods(x), f"{x['title']}: {x['teacher_name']}", " ".join(p for p in (x["when"] + "." if x["when"] else "", x["text"]) if p), f"#/requests/{rid}")
        store.audit(user["username"], f"{kind}_sent", {"request": rid})
        return rid

    def hods(x: dict) -> list[int]:
        return L.approvers_for({"stage_name": "hod", "department": x["department"]})

    @r.get("/api/requests/mine")
    @X.scoped
    def mine(user: dict = Depends(current_user)):
        s = X.me_staff(user)
        return {"items": rows("teacher_key=?", (s["key"],), 100), "places": X.places(s["key"])}

    @r.post("/api/requests/mine/problem")
    def problem(body: ProblemIn, user: dict = Depends(current_user)):
        s, place, text = X.me_staff(user), " ".join(body.place.split()), body.text.strip()
        if body.about in ("room", "lab") and not place:
            raise HTTPException(400, "Say which room it is.")
        if len(text) < 5:
            raise HTTPException(400, "Write what is wrong.")
        return {"id": add(user, s, "problem", about=body.about, place=place if body.about != "timetable" else "", text=text)}

    @r.get("/api/requests/mine/time")
    @X.scoped
    def time_info(date: str, start: str, end: str, user: dict = Depends(current_user)):
        s = X.me_staff(user)
        n = month_count(s["key"], date)
        try:
            return {"ok": True, "why": "", "classes": check_time(s, date, start, end)["classes"], "month": n}
        except (HTTPException, L.LeaveError) as e:
            return {"ok": False, "why": getattr(e, "detail", "") or str(e), "classes": [], "month": n}

    @r.post("/api/requests/mine/permission")
    @X.scoped
    def permission(body: PermissionIn, user: dict = Depends(current_user)):
        s, text = X.me_staff(user), body.text.strip()
        if len(text) < 3:
            raise HTTPException(400, "Write the reason.")
        t = check_time(s, body.date, body.start, body.end)
        return {"id": add(user, s, "permission", date=t["date"], start_min=t["a"], end_min=t["b"], text=text, classes=json.dumps(t["classes"]))}

    def change(x: dict, revision: int, status: str, entry: dict) -> None:
        with store.conn() as c:
            n = c.execute("UPDATE office_requests SET status=?, log=?, revision=revision+1, updated_at=? WHERE id=? AND revision=? AND status=?",
                          (status, json.dumps(x["log"] + [{"ts": time.time(), **entry}]), time.time(), x["id"], revision, x["status"])).rowcount
        if n != 1:
            raise HTTPException(409, "It was changed or decided a moment ago. Open it again.")

    @r.post("/api/requests/mine/{rid}/withdraw")
    def withdraw(rid: int, user: dict = Depends(current_user)):
        s = X.me_staff(user)
        x = next(iter(rows("id=? AND teacher_key=?", (rid, s["key"]))), None)
        if not x:
            raise HTTPException(404, "Request not found.")
        if x["status"] != "open" and not (x["status"] == "approved" and x["date"] >= dt.date.today().isoformat()):
            raise HTTPException(409, "It is closed already.")
        change(x, x["revision"], "withdrawn", {"by": s["name"], "what": "withdrawn", "text": ""})
        if x["status"] == "approved":
            L.notify(hods(x), f"Permission not needed: {x['teacher_name']}", f"{x['when']}. The teacher stays.", f"#/requests/{rid}")
        store.audit(user["username"], "request_withdrawn", {"request": rid})
        return {"ok": True}

    @r.get("/api/requests")
    def all_requests(user: dict = Depends(staff_only)):
        deps = X.scope_deps(user)
        xs = [x for x in rows(limit=1000) if not deps or not x["department"] or x["department"] in deps]
        for x in xs:
            x["month"] = month_count(x["teacher_key"], x["date"]) if x["kind"] == "permission" and x["status"] == "open" else 0
        return {"items": xs, "can_act": user["role"] != "principal"}

    @r.post("/api/requests/{rid}/answer")
    def answer(rid: int, body: AnswerIn, user: dict = Depends(staff_only)):
        if user["role"] == "principal":
            raise HTTPException(403, "The HOD answers these requests.")
        deps, text = X.scope_deps(user), body.text.strip()
        x = next((x for x in rows("id=?", (rid,)) if not deps or not x["department"] or x["department"] in deps), None)
        if not x:
            raise HTTPException(404, "Request not found.")
        if body.action not in FOR[x["kind"]]:
            raise HTTPException(400, "This answer does not fit the request.")
        if x["status"] != "open":
            raise HTTPException(409, "It was answered or withdrawn already.")
        if x["over"] and body.action == "approve":
            raise HTTPException(409, "This day is over.")
        if body.action in ("decline", "reject", "message") and len(text) < 3:
            raise HTTPException(400, "Write a few words; the teacher reads them.")
        change(x, body.revision, DONE.get(body.action, "open"), {"by": "The HOD" if user["role"] == "admin" else "The office", "what": body.action, "text": text})
        head = {"solve": "Solved", "decline": "Not possible", "approve": "Permission given", "reject": "Permission not given", "message": "Answer of the HOD"}[body.action]
        L.notify(L.teacher_user_ids(x["teacher_key"]), f"{head}: {x['when'] or x['title']}", text or x["text"], f"#/requests/{rid}")
        store.audit(user["username"], f"request_{body.action}", {"request": rid, "kind": x["kind"]})
        return {"ok": True, "status": DONE.get(body.action, "open")}

    return r
