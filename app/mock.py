"""Mock data for the online demo (Render free plan).

The free plan has no permanent disk, so the database starts empty after every restart. With
TT_MOCK_DATA=1 the server fills an empty database again at start-up: the demo term with its
final timetable, faculty and principal logins, holidays, and leave applications in every state
(approved, waiting for the HOD, waiting for the principal, clarification asked, rejected,
cancelled). Dates are counted from the day the server starts, so the demo always looks current.

Everything goes through the normal API (same checks, ledger, PDFs and notifications as real use).
Leave types are enabled for the demo only; their rules are still the unverified placeholders.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import threading
import traceback

from . import auth, leave as L, store

MOCK_PASSWORD_DEFAULT = "pda@demo2026"
PRINCIPAL = ("principal", "principal")
H = {"X-TT": "1"}

# fixed-date public holidays (Karnataka); festival dates change every year and are left to the office
HOLIDAYS = [("01-26", "Republic Day"), ("05-01", "May Day"), ("08-15", "Independence Day"), ("10-02", "Gandhi Jayanti"),
            ("11-01", "Kannada Rajyotsava"), ("12-25", "Christmas")]


def enabled() -> bool:
    """On by default on Render (it sets RENDER=true); TT_MOCK_DATA=0 / 1 decides everywhere."""
    from . import golive

    if golive.since():  # the college works with this data: never again invented records, whatever the setting says
        return False
    v = os.environ.get("TT_MOCK_DATA", "").strip()
    return v == "1" if v else bool(os.environ.get("RENDER"))


def password() -> str:
    return os.environ.get("TT_MOCK_PASSWORD", "").strip() or MOCK_PASSWORD_DEFAULT


def start(app) -> None:
    """Seed in the background so the server answers its health check at once."""
    from . import backup

    if not enabled() or store.list_terms() or backup.status().get("restore_failed"):  # data exists but could not be fetched: do not invent any
        return
    threading.Thread(target=_run, args=(app,), name="mock-seed", daemon=True).start()


def _run(app) -> None:
    try:
        n = seed(app)
        print(f"Mock data: demo term, accounts and {n} leave applications created.", flush=True)
    except Exception:
        print("Mock data could not be created:\n" + traceback.format_exc(), flush=True)


class _Client:
    """The app's own API, called in-process as a given user."""

    def __init__(self, app, user: dict):
        from fastapi.testclient import TestClient

        self.c = TestClient(app, base_url="https://mock.local")
        self.h = {**H, "Authorization": "Bearer " + auth.make_token(user)}

    def call(self, method: str, path: str, ok=(200,), **kw):
        r = self.c.request(method, path, headers=self.h, **kw)
        if r.status_code not in ok:
            raise RuntimeError(f"{method} {path}: {r.status_code} {r.text[:300]}")
        return r.json() if r.headers.get("content-type", "").startswith("application/json") else r


def _user(name: str, role: str, pw_hash: str, teacher: str | None = None) -> dict:
    u = store.get_user(name)
    if not u:
        store.create_user(name, pw_hash, role, teacher=teacher)
        u = store.get_user(name)
    return u


def _mock_pdf(title: str, lines: list[str]) -> bytes:
    from io import BytesIO

    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    buf = BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.setFont("Times-Bold", 14)
    c.drawString(72, 770, title)
    c.setFont("Times-Roman", 11)
    for i, s in enumerate(lines + ["", "MOCK DOCUMENT - created for the online demo."]):
        c.drawString(72, 740 - 18 * i, s)
    c.showPage()
    c.save()
    return buf.getvalue()


def seed(app, again: bool = False) -> int:
    """`again`: the term and the logins exist; only the leave records and circulars are made anew, with dates counted from today."""
    today = dt.date.today()
    pw = auth.hash_password(password())
    su = next((u for u in store.list_users_full() if u["role"] == "superadmin"), None)
    hod = next((u for u in store.list_users_full() if u["role"] == "admin"), None)
    if not su or not hod:
        raise RuntimeError("the super admin and HOD accounts are missing")
    su, hod = store.get_user(su["username"]), store.get_user(hod["username"])
    office = _Client(app, su)

    # 1. demo term with the hand-made final timetable
    old = next((t for t in store.list_terms() if t["name"].startswith("DEMO")), None) or next(iter(store.list_terms()), None)
    tid = old["id"] if again and old else office.call("POST", "/api/terms/demo")["id"]

    # 2. logins: principal and every faculty member (username = short name, e.g. radha_b)
    prin = _user(PRINCIPAL[0], "principal", pw)
    term = office.call("GET", f"/api/terms/{tid}")["data"]
    for t in term["teachers"]:
        key = (t.get("short") or t["name"]).strip()
        name = auth.faculty_username(t.get("short", ""), t["name"])
        if not store.get_user(name):
            store.create_user(name, pw, "faculty", teacher=key)
    store.audit("system", "mock_data", {"term": tid, "note": "Online demo data created at start-up (TT_MOCK_DATA=1)."})

    # 3. leave rules enabled for the demo (still marked unverified placeholders in their source note)
    for t in L.list_types():
        office.call("POST", f"/api/leave/types/{t['code']}/verify")
    for y in (today.year, today.year + 1):
        office.call("POST", "/api/leave/holidays/bulk", json={"text": "\n".join(f"{y}-{md} {n}" for md, n in HOLIDAYS)})

    hol = {h["date"] for h in L.list_holidays()}
    st = L.get_settings()

    def work_day(d: dt.date) -> bool:
        return d.weekday() < 5 and d.isoformat() not in hol and not L.is_off_day(d, st, {})

    def nth_work_day(n: int, frm: dt.date = today) -> dt.date:
        d, step = frm, (1 if n >= 0 else -1)
        k = abs(n)
        while k:
            d += dt.timedelta(days=step)
            if work_day(d):
                k -= 1
        return d

    teachers = {(t.get("short") or t["name"]).strip(): t for t in term["teachers"]}

    def client_for(key: str) -> _Client:
        return _Client(app, store.get_user(auth.faculty_username(teachers[key].get("short", ""), teachers[key]["name"])))

    def apply(key: str, code: str, a: dt.date, b: dt.date, reason: str, half: str = "", contact: str = "",
              subs: bool = True, doc: tuple[str, list[str]] | None = None) -> dict:
        c = client_for(key)
        body = {"type_code": code, "start": a.isoformat(), "end": b.isoformat(), "half": half, "reason": reason,
                "contact": contact, "substitutes": {}}
        if subs:  # as in real use: colleagues are asked first and agree
            ask_colleagues(key, a, b, half)
        files = [("files", (doc[0], _mock_pdf(doc[0].rsplit(".", 1)[0].replace("_", " "), doc[1]), "application/pdf"))] if doc else []
        if not subs:  # entered by the office (a paper application): nobody has been asked
            return office.call("POST", "/api/leave/apply", data={"data": json.dumps(body), "teacher": key}, files=files)["app"]
        return c.call("POST", "/api/leave/me/apply", data={"data": json.dumps(body)}, files=files)["app"]

    def ask_colleagues(key: str, a: dt.date, b: dt.date, half: str = "", answer: bool = True, limit: int = 0) -> None:
        c = client_for(key)
        when = {"start": a.isoformat(), "end": b.isoformat(), "half": half}
        slots = [x for x in c.call("GET", "/api/leave/me/cover", params=when)["slots"] if x["state"] == "todo"]
        used: dict[str, int] = {}
        for x in slots[: limit or None]:
            if not x["free"]:
                continue
            pick = min(x["free"][:6], key=lambda f: used.get(f["key"], 0))["key"]
            used[pick] = used.get(pick, 0) + 1
            c.call("POST", "/api/leave/me/cover/ask", ok=(200, 409), json={**when, "items": [{"date": x["date"], "period": x["period"], "key": pick}], "message": "Kindly help."})
            if answer:
                mate = client_for(pick)
                ids = [q["id"] for q in mate.call("GET", "/api/leave/me/requests")["received"] if q["status"] == "asked" and q["asker_key"].lower() == key.lower()]
                if ids:
                    mate.call("POST", "/api/leave/me/requests/answer", ok=(200, 409), json={"ids": ids, "accept": True, "note": ""})

    hodc, princ = _Client(app, hod), _Client(app, store.get_user(prin["username"]))

    def act(c: _Client, app_id: int, what: str, comment: str = "") -> dict:
        rev = c.call("GET", f"/api/leave/apps/{app_id}")["revision"]
        return c.call("POST", f"/api/leave/apps/{app_id}/{what}", json={"revision": rev, "comment": comment})

    made = 0

    def step(fn):
        nonlocal made
        try:
            fn()
            made += 1
        except Exception as e:  # one bad sample must not stop the rest
            print(f"Mock data: one sample leave was skipped: {e}", flush=True)

    # on duty today (started on the last working day, ends on the next one) - approved, with sanction order
    def s1():
        a = apply("Radha B", "OD", nth_work_day(-1) if today.weekday() < 5 else nth_work_day(-1), nth_work_day(1),
                  "Deputed as VTU practical examiner at another college.", contact="98450 00001",
                  doc=("VTU_exam_duty_order.pdf", ["Visvesvaraya Technological University", "Appointment as external examiner (practical)."]))
        act(hodc, a["id"], "approve", "Approved. Classes arranged as proposed.")

    # casual leave the next working day - approved, substitutes confirmed
    def s2():
        d = nth_work_day(1)
        a = apply("Santosh B", "CL", d, d, "Family function at native place.", contact="98450 00002")
        act(hodc, a["id"], "approve", "Approved.")

    # earned leave - recommended by the HOD, waiting for the principal
    def s3():
        a0 = nth_work_day(8)
        a = apply("Shailaja", "EL", a0, nth_work_day(2, a0), "Personal work at home town (house registration).", contact="98450 00003")
        act(hodc, a["id"], "approve", "Recommended. Lectures arranged.")

    # half-day casual leave - waiting for the HOD
    def s4():
        d = nth_work_day(3)
        apply("Pooja A", "CL", d, d, "Hospital appointment for a family member.", half="AN", contact="98450 00004")

    # casual leave - waiting for the HOD, no substitutes proposed yet
    def s5():
        d = nth_work_day(4)
        apply("Pankaj C", "CL", d, nth_work_day(1, d), "Sister's engagement ceremony.", contact="98450 00005", subs=False)

    # on duty for an FDP - waiting for the HOD
    def s6():
        a0 = nth_work_day(6)
        apply("Smitha", "OD", a0, nth_work_day(4, a0), "Five-day AICTE ATAL FDP on Generative AI (online + campus sessions).", contact="98450 00006",
              doc=("FDP_selection_letter.pdf", ["AICTE Training and Learning (ATAL) Academy", "Selection for the five-day Faculty Development Programme."]))

    # clarification asked by the HOD
    def s7():
        d = nth_work_day(5)
        a = apply("Amar C", "CL", d, d, "Personal work.", contact="98450 00007")
        act(hodc, a["id"], "clarify", "Please state the nature of the personal work; IA-2 is scheduled that week.")

    # rejected
    def s8():
        d = nth_work_day(7)
        a = apply("Neha P", "CL", d, nth_work_day(2, d), "Trip with family.", contact="98450 00008")
        act(hodc, a["id"], "reject", "Not possible during the internal assessment week. Please apply after the IA.")

    # approved and then cancelled at the teacher's request (days back in the balance)
    def s9():
        d = nth_work_day(2)
        a = apply("Sushmita", "CL", d, d, "Bank work.", contact="98450 00009")
        act(hodc, a["id"], "approve", "Approved.")
        act(hodc, a["id"], "cancel", "Cancelled at the request of the faculty member; she will be on duty.")

    # an earlier earned leave fully approved by the principal
    def s10():
        a0 = nth_work_day(12)
        a = apply("Priyanka N", "EL", a0, nth_work_day(1, a0), "Attending a family wedding in Pune.", contact="98450 00010")
        act(hodc, a["id"], "approve", "Recommended.")
        act(princ, a["id"], "approve", "Sanctioned.")

    # a teacher who has only asked colleagues so far: requests waiting for an answer
    def s11():
        d = nth_work_day(9)
        ask_colleagues("Radha B", d, d, answer=False)

    # circulars from the HOD: one that some teachers have read, one new
    def circular(title: str, body: str) -> int:
        r = hodc.c.request("POST", "/api/circulars", headers=hodc.h, data={"title": title, "body": body, "to": "all"})
        if r.status_code != 200:
            raise RuntimeError(r.text[:200])
        return r.json()["id"]

    def s12():
        cid = circular("Internal test marks", "Please enter the marks of the internal test by Saturday and hand the answer books to the office.")
        for key in ("Shailaja", "Santosh B", "Priyanka N", "Sushmita"):
            client_for(key).call("POST", f"/api/circulars/mine/{cid}/read")

    def s13():
        circular("Department meeting", "All teachers meet in the seminar hall on the next working day at 3.15 in the afternoon.")

    # small requests: a broken projector, and permission to leave for an hour
    def s14():
        client_for("Shailaja").call("POST", "/api/requests/mine/problem", json={"about": "room", "place": "LH21", "text": "The projector does not start. The lamp blinks red."})

    def s15():
        d = nth_work_day(1)
        client_for("Amareshwari").call("POST", "/api/requests/mine/permission", json={"date": d.isoformat(), "start": "14:15", "end": "15:15", "text": "Work at the bank."})

    for fn in (s1, s2, s3, s4, s5, s6, s7, s8, s9, s10, s11, s12, s13, s14, s15):
        step(fn)
    return made
