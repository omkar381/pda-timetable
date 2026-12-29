"""What waits for a person: the inbox with approval of several requests at once, circulars, phone messages and the morning e-mail.

The leave rules themselves stay in leave.py / leave_api.py: approving from the inbox runs the same steps as the button on
the application's page.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import threading
import time
from typing import Callable, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field, field_validator

from . import cie, circulars, cover, desk, mailer, meta, push, store
from . import leave as L

REMIND_GAP = 3600  # one reminder an hour
HALF = {"FN": "forenoon", "AN": "afternoon"}


class PickIn(BaseModel):
    id: int
    revision: int


class BulkIn(BaseModel):
    items: list[PickIn] = Field(min_length=1, max_length=50)


class DeviceIn(BaseModel):
    endpoint: str = Field(min_length=10, max_length=1000)
    p256dh: str = Field(min_length=20, max_length=200)
    auth: str = Field(min_length=10, max_length=60)
    label: str = Field("", max_length=60)


class EndpointIn(BaseModel):
    endpoint: str = Field(min_length=10, max_length=1000)


class DigestIn(BaseModel):
    on: bool = True
    time: str = "07:30"

    @field_validator("time")
    @classmethod
    def _t(cls, v):
        if not re.fullmatch(r"(0[4-9]|1[01]):[0-5]\d", v or ""):
            raise ValueError("The morning mail can go out between 04:00 and 11:59.")
        return v


def digest_settings() -> DigestIn:
    try:
        return DigestIn.model_validate_json(meta.get("digest") or "{}")
    except ValueError:
        return DigestIn()


def init() -> None:
    meta.init()
    push.init()
    circulars.init()


def day(iso: str) -> str:
    return push.plain_text(iso)


def dates(a: dict) -> str:
    return day(a["start"]) + (f" ({HALF.get(a['half'], a['half'])})" if a.get("half") else "") if a["start"] == a["end"] else f"{day(a['start'])} to {day(a['end'])}"


def many(n: float, one: str, more: str = "") -> str:
    return f"{n:g} {one if n == 1 else more or one + 's'}"


def names(xs: list[str]) -> str:
    xs = list(dict.fromkeys(xs))
    return " and ".join(xs) if len(xs) < 3 else f"{', '.join(xs[:2])} and {len(xs) - 2} more"


def build_router(current_user: Callable, load_term: Callable, leave_router) -> APIRouter:
    r = APIRouter()
    X = leave_router.shared  # directory, scope_deps, finish_approval, ... of the leave module

    def staff_only(user: dict = Depends(current_user)) -> dict:
        if user["role"] not in ("admin", "superadmin", "principal"):
            raise HTTPException(403, "Only the HOD, the principal and the super admin can do this.")
        return user

    # ------------------------------------------------------------ the inbox

    def leave_problems(a: dict, types: dict, st) -> list[str]:
        """Why this application should be opened and looked at before it is approved. Empty: it can be approved from the list."""
        out = []
        subs = L.app_detail(a["id"])["substitutes"]
        a["cover_total"], a["cover_set"] = len(subs), sum(1 for x in subs if x["substitute_key"])
        missing = len(subs) - a["cover_set"]
        if missing:
            out.append(f"{missing} of {many(len(subs), 'class', 'classes')} {'has' if missing == 1 else 'have'} no teacher yet")
        out += [push.plain_text(w) for w in a["warnings"] if not re.match(r"\d+ of \d+ class", w)]  # the classes are counted afresh above
        t = types.get(a["type_code"])
        if not t:
            out.append("This leave type no longer exists")
        elif t["config"]["uses_balance"] and not t["config"]["allow_negative"]:
            left = L.account(a["teacher_key"], a["cadre"], t, a["year_key"], st)["balance"]
            if left - a["days"] < 0:
                out.append(f"Only {many(left, 'day')} of {a['type_name']} left")
        return out

    def waiting_leave(user: dict) -> list[dict]:
        types, st = {t["code"]: t for t in L.list_types()}, L.get_settings()
        out = []
        for a in L.list_apps(departments=X.scope_deps(user), status=["pending"]):
            if not L.can_act(a, user):
                continue
            why = leave_problems(a, types, st)
            last = a["stage"] + 1 >= len(a["chain"])
            n = a["cover_total"]
            covered = "No classes in these days" if not n else "The class is covered" if n == 1 else "Both classes are covered" if n == 2 else f"All {n} classes are covered"
            out.append({"id": f"leave-{a['id']}", "kind": "leave", "title": a["teacher_name"], "text": f"{a['type_name']}, {dates(a)}",
                        "note": why[0] if why else covered, "problems": why, "bulk": not why, "date": a["start"], "since": a["updated_at"], "link": f"#/leave/app/{a['id']}",
                        "app": {k: a[k] for k in ("id", "revision", "days", "reason", "contact", "designation", "department", "type_name", "type_code", "start", "end", "half", "paid", "created_at", "cover_total", "cover_set")},
                        "verb": "Approve" if last else "Recommend"})
        return out

    def waiting_classes(user: dict, today: str) -> list[dict]:
        """Classes and duties of approved leaves for which nobody has been found."""
        deps = X.scope_deps(user)
        with store.conn() as c:
            rows = [dict(x) for x in c.execute(
                "SELECT s.app_id, s.date, s.period, s.label, s.sections, s.info, a.teacher_name, a.department, a.type_name, a.decided_at FROM leave_subs s JOIN leave_apps a ON a.id=s.app_id "
                "WHERE a.status='approved' AND s.date>=? AND s.substitute_key IS NULL AND s.status!='cancelled' ORDER BY s.date, s.start_min", (today,)).fetchall()]
        by: dict[int, list] = {}
        for x in rows:
            if not deps or x["department"] in deps:
                by.setdefault(x["app_id"], []).append(x)
        out = []
        for aid, xs in by.items():
            lines = []
            for x in xs:
                i = json.loads(x["info"] or "{}")
                lines.append({"date": x["date"], "day": i.get("day", ""), "time": i.get("time", ""), "label": x["label"], "sections": x["sections"], "rooms": i.get("rooms_text", "")})
            f = lines[0]
            out.append({"id": f"classes-{aid}", "kind": "classes", "title": f"{many(len(xs), 'class', 'classes')} without a teacher", "text": f"{xs[0]['teacher_name']} is on leave",
                        "note": ("First: " if len(xs) > 1 else "") + f"{day(f['date'])}, {f['time']}, {f['label']}", "problems": [], "bulk": False, "date": f["date"], "since": xs[0]["decided_at"] or 0, "link": f"#/leave/app/{aid}", "lines": lines})
        return out

    def waiting_exams(today: str) -> list[dict]:
        hol = {h["date"] for h in L.list_holidays()}
        out = []
        for t in store.list_terms():
            tests = [x for x in store.list_tests(t["id"]) if max(x["plan"].get("dates") or [""]) >= today]
            if not tests:
                continue
            try:
                _, data = load_term(t["id"])
            except HTTPException:
                continue
            for x in tests:
                try:
                    view = cie.build(data, cie.TestPlan.model_validate(x["plan"]), holidays=hol)
                except Exception:  # a damaged test must not close the inbox
                    continue
                if not view["issues"]:
                    continue
                n, err = len(view["issues"]), view["counts"]["error"]
                out.append({"id": f"exam-{x['id']}", "kind": "exam", "title": x["name"], "text": f"{many(n, 'point')} to check" + (f", {err} must be corrected" if err else ""), "note": push.plain_text(view["issues"][0]["message"]),
                            "problems": [push.plain_text(i["message"]) for i in view["issues"][:12]], "more": max(0, n - 12), "bulk": False,
                            "date": min(d for d in x["plan"]["dates"] if d >= today), "since": x["updated_at"], "link": f"#/test/{x['id']}"})
        return out

    def waiting_desk(user: dict) -> list[dict]:
        """Problem reports and short permissions (desk.py)."""
        xs, out = desk.waiting(X.scope_deps(user)), []
        for x in xs:
            it = {"id": f"desk-{x['id']}", "kind": x["kind"], "bulk": False, "since": x["created_at"], "link": f"#/requests/{x['id']}", "request": x}
            if x["kind"] == "permission":
                cl = x["classes"]
                why = [f"{many(len(cl), 'class', 'classes')} in this time: " + ", ".join(" ".join(p for p in (c["label"], c["sections"]) if p) for c in cl)] if cl else []
                out.append({**it, "title": x["teacher_name"], "text": f"Short permission, {x['when']}", "note": why[0] if why else "No class in this time", "problems": why, "date": x["date"]})
            else:
                again = {y["teacher_name"] for y in xs if y["id"] != x["id"] and y["place"] and y["place"].lower() == x["place"].lower() and y["user_id"] != x["user_id"]}
                out.append({**it, "title": x["title"], "text": f"{x['teacher_name']}: {x['text']}"[:160], "note": f"Also reported by {names(sorted(again))}" if again else "", "problems": [], "date": None})
        return out

    def waiting_circulars(user: dict) -> list[dict]:
        return [{"id": f"circular-{x['id']}", "kind": "circular", "title": x["title"], "text": f"Circular from {sender(x)}", "note": "", "problems": [], "bulk": False, "date": None,
                 "since": x["created_at"], "link": f"#/circulars/{x['id']}", "circular": x} for x in circulars.received(user["id"], unread_only=True)]

    def waiting_teacher(user: dict, today: str) -> list[dict]:
        key, out = user.get("teacher") or "", []
        by: dict[str, list] = {}
        for x in cover.received(key, today):
            if x["status"] == "asked":
                by.setdefault(x["asker_name"], []).append(x)
        for who, xs in by.items():
            i = xs[0]["info"]
            out.append({"id": f"request-{xs[0]['id']}", "kind": "request", "title": f"{who} asks you to take {'a class' if len(xs) == 1 else many(len(xs), 'class', 'classes')}",
                        "text": f"{i.get('day', '')} {day(xs[0]['date'])}, {i.get('time', '')}, {xs[0]['label']}".strip(), "note": xs[0]["message"], "problems": [], "bulk": False,
                        "date": xs[0]["date"], "since": min(x["created_at"] for x in xs), "link": "#/leave/requests"})
        for a in L.list_apps(teacher=key, status=["clarification"]) if key else []:
            asked = [x for x in L.app_detail(a["id"])["history"] if x["action"] == "clarification"]
            out.append({"id": f"question-{a['id']}", "kind": "question", "title": "The HOD has a question about your leave" if (a["stage_name"] or "hod") == "hod" else "The principal has a question about your leave",
                        "text": f"{a['type_name']}, {dates(a)}", "note": asked[-1]["comment"] if asked else "", "problems": [], "bulk": False, "date": a["start"], "since": a["updated_at"], "link": f"#/leave/my/{a['id']}"})
        return out

    @X.scoped
    def items_for(user: dict) -> list[dict]:
        today = dt.date.today()
        t = today.isoformat()
        out = waiting_circulars(user)
        if user["role"] == "faculty":
            out += waiting_teacher(user, t)
        elif user["role"] in ("admin", "superadmin", "principal"):
            out += waiting_leave(user)
            if user["role"] != "principal":
                out += waiting_classes(user, t) + waiting_exams(t) + waiting_desk(user)
        for x in out:
            x["days"] = (dt.date.fromisoformat(x["date"]) - today).days if x["date"] else None
        return sorted(out, key=lambda x: (x["date"] or t, x["since"]))  # the nearest date first; a circular counts as today

    r.items_for = items_for

    @r.get("/api/inbox")
    def inbox(user: dict = Depends(current_user)):
        xs = items_for(user)
        return {"items": xs, "bulk": sum(x["bulk"] for x in xs)}

    @r.post("/api/inbox/approve")
    def approve_many(body: BulkIn, user: dict = Depends(staff_only)):
        """Approve several applications. Each one is checked again now; one that is not in order is left waiting with the reason."""
        types, st = {t["code"]: t for t in L.list_types()}, L.get_settings()
        done, left = [], []
        for p in {p.id: p for p in body.items}.values():
            a = L.get_app(p.id)
            if not a or not L.in_scope(a, user):
                left.append({"id": p.id, "name": f"LA-{p.id:05d}", "why": "Not found."})
                continue
            who = {"id": p.id, "name": a["teacher_name"]}
            try:
                if a["revision"] != p.revision or not L.can_act(a, user):
                    raise L.LeaveError("It was changed or decided a moment ago.")
                why = leave_problems(a, types, st)
                if why:
                    raise L.LeaveError(f"{why[0]}. Open it to decide.")
                res = L.approve(p.id, p.revision, user, "")
            except (L.LeaveError, store.Conflict) as e:
                left.append({**who, "why": str(e)})
                continue
            out = X.finish_approval(p.id, user, res)
            un = (out["arrangement"] or {}).get("unfilled", 0)
            done.append({**who, "final": res["final"], "note": out["pdf_error"] or (f"{many(un, 'class', 'classes')} still without a teacher" if un else "")})
        store.audit(user["username"], "leave_approved_together", {"apps": [x["id"] for x in done], "left": [x["id"] for x in left]})
        return {"done": done, "left": left}

    # ------------------------------------------------------------ circulars

    def sender(x: dict) -> str:
        return {"admin": "the HOD", "principal": "the principal"}.get(x["author_role"], "the college office")

    @X.scoped
    def choices(user: dict) -> tuple[list[dict], list[str]]:
        """The teachers this person may write to, each with the login (or none)."""
        deps = X.scope_deps(user)
        logins = {(u.get("teacher") or "").lower(): u["id"] for u in store.list_users_full() if u["role"] == "faculty" and u.get("active", 1)}
        staff = sorted(({"key": s["key"], "name": s["name"], "department": s["department"], "user_id": logins.get(s["key"].lower())}
                        for s in X.directory().values() if not deps or s["department"] in deps), key=lambda s: s["name"].lower())
        return staff, sorted({s["department"] for s in staff if s["department"]})

    @r.get("/api/circulars/people")
    def circular_choices(user: dict = Depends(staff_only)):
        staff, deps = choices(user)
        return {"staff": [{k: s[k] for k in ("key", "name", "department")} | {"login": bool(s["user_id"])} for s in staff], "departments": deps, "hods": user["role"] != "admin"}

    @r.get("/api/circulars/mine")
    def circulars_mine(user: dict = Depends(current_user)):
        return circulars.received(user["id"])

    @r.post("/api/circulars/mine/{cid}/read")
    def circular_read(cid: int, user: dict = Depends(current_user)):
        if not circulars.mark_read(cid, user["id"]):
            raise HTTPException(404, "This circular was withdrawn or is not addressed to you.")
        return {"ok": True}

    def file_answer(cid: int, inline: int) -> Response:
        f = circulars.file_of(cid)
        if not f:
            raise HTTPException(404, "The file is not there.")
        name = f[1].encode("ascii", "ignore").decode().strip() or "circular"
        return Response(f[0], media_type=f[2], headers={"Content-Disposition": f'{"inline" if inline else "attachment"}; filename="{name}"'})

    @r.get("/api/circulars/mine/{cid}/file")
    def circular_my_file(cid: int, inline: int = 0, user: dict = Depends(current_user)):
        if not any(x["id"] == cid for x in circulars.received(user["id"], limit=5000)):
            raise HTTPException(404, "This circular was withdrawn or is not addressed to you.")
        return file_answer(cid, inline)

    def own(cid: int, user: dict) -> dict:
        x = circulars.get(cid)
        if not x or (user["role"] == "admin" and x["author_id"] != user["id"]):
            raise HTTPException(404, "Circular not found.")
        return x

    @r.get("/api/circulars")
    def circulars_sent(user: dict = Depends(staff_only)):
        return circulars.sent(user["id"] if user["role"] == "admin" else None)

    def tell(ids: list[int], x: dict, again: bool) -> None:
        """In the app, on the phones, and one mail to everybody with an address (one after the other, in one thread)."""
        head = f"{'Reminder: circular' if again else 'Circular'} from {sender(x)}"
        L.notify(ids, f"{head}: {x['title']}", x["body"], f"#/circulars/{x['id']}")
        users = {u["id"]: u for u in store.list_users_full()}
        to: list[str] = []
        for i in ids:
            u = users.get(i) or {}
            to += X.teacher_addrs(u["teacher"]) if u.get("role") == "faculty" and u.get("teacher") else [u.get("email", "")]
        cfg = mailer.load()
        acts = [("Open and confirm", f"{cfg.public_url}/#/circulars/{x['id']}")] if cfg.public_url else []
        text, html = mailer.render(x["title"], [f"{head}, {time.strftime('%d-%m-%Y', time.localtime(x['created_at']))}"] + [p for p in x["body"].splitlines() if p.strip()]
                                   + ([f"A document is attached to it in the app: {x['file_name']}"] if x["file_name"] else []) + ["Please confirm in the app that you have read it."], [], acts, X.institution())
        mailer.send([a for a in to if a], f"{'Reminder: ' if again else ''}Circular: {x['title']}", text, html, "circular")

    @r.post("/api/circulars")
    async def circular_send(title: str = Form(""), body: str = Form(""), to: str = Form("all"), departments: str = Form("[]"), people: str = Form("[]"), file: Optional[UploadFile] = File(None),
                            user: dict = Depends(staff_only)):
        title, body = " ".join(title.split()), body.strip()
        if not 3 <= len(title) <= 150:
            raise HTTPException(400, "Give the circular a title of 3 to 150 characters.")
        if not 5 <= len(body) <= 8000:
            raise HTTPException(400, "Write the text of the circular (5 to 8000 characters).")
        try:
            deps, keys = {str(x) for x in json.loads(departments)}, {str(x).lower() for x in json.loads(people)}
        except (ValueError, TypeError):
            raise HTTPException(400, "The list of people is not readable.") from None
        staff, all_deps = choices(user)
        if to == "hods" and user["role"] != "admin":
            pick = [{"user_id": u["id"], "name": u["username"], "department": ", ".join(L.user_departments(u))} for u in store.list_users_full() if u["role"] == "admin" and u.get("active", 1)]
            label = "All HODs"
        elif to == "departments":
            pick, label = [s for s in staff if s["department"] in deps], ", ".join(sorted(deps & set(all_deps)))
        elif to == "people":
            pick = [s for s in staff if s["key"].lower() in keys]
            label = names([s["name"] for s in pick])
        elif to == "all":
            pick, label = staff, "All teachers"
        else:
            raise HTTPException(400, "Choose who should get the circular.")
        got = [s for s in pick if s["user_id"]]
        if not pick:
            raise HTTPException(400, "Choose who should get the circular.")
        if not got:
            raise HTTPException(400, "None of these people has a login yet. Create the faculty logins first (Administration).")
        attached = (await X.read_files([file]) if file and file.filename else []) or [None]
        cid = circulars.create(title, body, user, label, got, [s["name"] for s in pick if not s["user_id"]], attached[0])
        store.audit(user["username"], "circular_sent", {"circular": cid, "title": title, "people": len(got)})
        x = circulars.get(cid)
        tell([s["user_id"] for s in got], x, False)
        return x

    @r.get("/api/circulars/{cid}")
    def circular_one(cid: int, user: dict = Depends(staff_only)):
        return {**own(cid, user), "people": circulars.people(cid)}

    @r.get("/api/circulars/{cid}/file")
    def circular_file(cid: int, inline: int = 0, user: dict = Depends(staff_only)):
        own(cid, user)
        return file_answer(cid, inline)

    @r.post("/api/circulars/{cid}/remind")
    def circular_remind(cid: int, user: dict = Depends(staff_only)):
        x = own(cid, user)
        active = {u["id"] for u in store.list_users_full() if u.get("active", 1)}
        ids = [p["user_id"] for p in circulars.people(cid) if not p["read_at"] and p["user_id"] in active]
        if x["withdrawn_at"] or not ids:
            raise HTTPException(409, "Nobody is left to remind.")
        if not circulars.claim_reminder(cid, REMIND_GAP):
            raise HTTPException(409, "A reminder went out less than an hour ago. Try again later.")
        tell(ids, x, True)
        store.audit(user["username"], "circular_reminder", {"circular": cid, "people": len(ids)})
        return {"told": len(ids)}

    @r.post("/api/circulars/{cid}/withdraw")
    def circular_withdraw(cid: int, user: dict = Depends(staff_only)):
        own(cid, user)
        circulars.withdraw(cid)
        store.audit(user["username"], "circular_withdrawn", {"circular": cid})
        return circulars.get(cid)

    # ------------------------------------------------------------ phone messages

    @r.get("/api/push")
    def push_state(user: dict = Depends(current_user)):
        ok = push.available()
        return {"available": ok, "key": push.public_key() if ok else None, "devices": len(push.devices([user["id"]]))}

    @r.post("/api/push")
    def push_on(body: DeviceIn, request: Request, user: dict = Depends(current_user)):
        if not push.available():
            raise HTTPException(503, "Phone messages are not installed on this server.")
        try:
            push.add(user["id"], body.endpoint, body.p256dh, body.auth, body.label)
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        site = request.headers.get("origin", "")
        if site.startswith("https://") and len(site) < 200:
            meta.put("push_site", site)  # tells the push service whose messages these are
        return {"ok": True}

    @r.post("/api/push/off")
    def push_off(body: EndpointIn, user: dict = Depends(current_user)):
        push.remove(body.endpoint)  # also when the person before on this device had turned them on; only the device itself knows its address
        return {"ok": True}

    @r.post("/api/push/test")
    def push_test(body: EndpointIn, user: dict = Depends(current_user)):
        d = next((d for d in push.devices([user["id"]]) if d["endpoint"] == body.endpoint), None)
        if not d:
            raise HTTPException(404, "Messages are not turned on for this device.")
        code = push.deliver(d, "Test message", "Messages from the timetable app reach this device.", "#/account", tries=1)
        if not 200 <= code < 300:
            raise HTTPException(502, "The message could not be delivered. " + ("Turn messages off and on again." if code in (400, 401, 403, 404, 410) else "Try again in a few minutes."))
        return {"ok": True}

    # ------------------------------------------------------------ the morning e-mail

    WORD = {"leave": "Leave", "classes": "Classes", "exam": "Examination", "request": "Class request", "question": "Question", "circular": "Circular", "problem": "Problem report", "permission": "Permission"}

    def left_text(x: dict) -> str:
        n = x["days"]
        return "" if n is None else " (today)" if n == 0 else " (tomorrow)" if n == 1 else f" (in {n} days)" if n > 1 else " (already started)"

    def digest_to(user: dict, wait: bool = False) -> int:
        """The list of one person by mail. 0 when nothing waits or there is no address."""
        to = X.teacher_addrs(user["teacher"]) if user["role"] == "faculty" and user.get("teacher") else [user.get("email", "").strip()]
        to = [a for a in to if a]
        xs = items_for(user) if to else []
        if not xs:
            return 0
        cfg = mailer.load()
        lines = [f"{WORD[x['kind']]}: {x['title']}" + (f" - {x['text']}" if x["text"] else "") + left_text(x) for x in xs[:25]]
        if len(xs) > 25:
            lines.append(f"... and {len(xs) - 25} more")
        easy = sum(x["bulk"] for x in xs)
        if easy > 1:
            lines.append(f"{easy} leave applications have no problem and can be approved together in the inbox.")
        acts = [("Open the inbox" if user["role"] != "faculty" else "Open the app", f"{cfg.public_url}/#/")] if cfg.public_url else []
        head = f"{many(len(xs), 'thing')} {'waits' if len(xs) == 1 else 'wait'} for you"
        return sum(mailer.send_personal(a, f"{head} - {day(dt.date.today().isoformat())}", head, lines, [], acts, "digest", None, X.institution(), wait) for a in to)

    def digest_run(now: Optional[dt.datetime] = None) -> int:
        """Called every minute. Sends once a day, on working days, from the chosen time until noon (a server that was asleep catches up)."""
        now = now or dt.datetime.now()
        s = digest_settings()
        if not s.on or not s.time <= now.strftime("%H:%M") < "12:00" or not mailer.configured():
            return 0
        d = now.date()
        if L.is_off_day(d, L.get_settings(), {h["date"]: h["name"] for h in L.list_holidays()}) or not meta.claim("digest_last", d.isoformat()):
            return 0
        n = 0
        for u in store.list_users_full():
            if not u.get("active", 1) or u["role"] not in ("admin", "superadmin", "principal", "faculty"):
                continue
            try:
                n += digest_to(u, wait=True)
            except Exception as e:  # one person's list must not stop the others
                print(f"Morning mail: the list of account {u['id']} could not be made: {type(e).__name__}", flush=True)
        if n:
            store.audit("system", "morning_mail", {"mails": n})
        return n

    r.digest_run = digest_run

    @r.get("/api/digest")
    def digest_get(_: dict = Depends(staff_only)):
        return {**digest_settings().model_dump(), "last": meta.get("digest_last"), "mail": mailer.configured()}

    @r.put("/api/digest")
    def digest_put(body: DigestIn, user: dict = Depends(staff_only)):
        if user["role"] == "principal":
            raise HTTPException(403, "Only the HOD or the super admin can change this.")
        meta.put("digest", body.model_dump_json())
        store.audit(user["username"], "morning_mail_settings", body.model_dump())
        return digest_get(user)

    @r.post("/api/digest/me")
    def digest_me(user: dict = Depends(staff_only)):
        if not mailer.configured():
            raise HTTPException(400, "Mail is not switched on.")
        if not user.get("email"):
            raise HTTPException(400, "Your account has no e-mail address yet.")
        return {"sent": digest_to(user)}

    return r


_stop = threading.Event()


def start(run: Callable[[], int]) -> None:
    def loop() -> None:
        while not _stop.wait(60):
            try:
                run()
            except Exception as e:
                print(f"Morning mail: {type(e).__name__}: {e}", flush=True)
    threading.Thread(target=loop, daemon=True, name="morning-mail").start()


def stop() -> None:
    _stop.set()
