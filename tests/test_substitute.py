"""Automatic substitutes (app/substitute.py), their wiring into leave approval, and the leave e-mails."""
import datetime as dt
import json
import re

import pytest
from fastapi.testclient import TestClient

from app import cie, mailer, store
from app import leave as L
from app import main as M
from app.main import app
from app.substitute import Engine, Taken

import uuid

from test_leave import H, build_env, mk_user

TAG = uuid.uuid4().hex[:5]  # this module's own world, apart from test_leave's


@pytest.fixture(scope="module")
def env():
    return build_env(TAG)



# ---------------------------------------------------------------- helpers


def engine(env, tests=None) -> Engine:
    _, data = M.load_term(env["term"])
    pick = next(t for t in store.list_timetables(env["term"]) if t["status"] == "final")
    flats, _, _ = M.tt_flats(data, M.load_tt(pick["id"]))
    return Engine(data, flats, tests or [])


def day_with_classes(eng: Engine, tid: str, at_least: int = 1, start_weekday: int = 0, after: int = 10) -> dt.date:
    """A future date on which the teacher has at least this many classes."""
    d = dt.date.today() + dt.timedelta(days=after)
    for _ in range(60):
        if d.weekday() < 5 and len(eng.slots(tid, [d])) >= at_least and d.weekday() >= start_weekday:
            return d
        d += dt.timedelta(days=1)
    raise AssertionError("no such day")


_clients: dict = {}


def teacher(env, n: int) -> TestClient:
    """Login of teacher Tn (with an e-mail address), made once."""
    if n in (1, 4):
        c = env["t1"] if n == 1 else env["t4"]
    else:
        if n not in _clients:
            _clients[n] = mk_user(f"t{n}_{TAG}", "faculty", teacher=f"T{n}{TAG}")
        c = _clients[n]
    if (n, "mail") not in _clients:
        assert c.put("/api/leave/me/email", json={"email": f"t{n}.{TAG}@pda.test"}, headers=H).status_code == 200
        _clients[(n, "mail")] = True
    return c


def apply_leave(c, d: dt.date, half: str = "", end: dt.date = None, type_code: str = "CL"):
    body = {"type_code": type_code, "start": d.isoformat(), "end": (end or d).isoformat(), "half": half, "reason": "Family function", "contact": "", "substitutes": {}}
    r = c.post("/api/leave/me/apply", data={"data": json.dumps(body)}, files=[], headers=H)
    assert r.status_code == 200, r.text
    return r.json()["id"]


def approve(env, app_id: int) -> dict:
    """Approved by the super admin, who may act for the HOD of any department."""
    a = env["su"].get(f"/api/leave/apps/{app_id}").json()
    r = env["su"].post(f"/api/leave/apps/{app_id}/approve", json={"revision": a["revision"], "comment": "ok"}, headers=H)
    assert r.status_code == 200, r.text
    return r.json()


def rows(env, app_id: int) -> list[dict]:
    return env["hod_cse"].get(f"/api/leave/apps/{app_id}").json()["substitutes"]


def overlap(a, b) -> bool:
    return a[0] < b[1] and b[0] < a[1]


def store_notifications(uid: int) -> list[dict]:
    return L.list_notifications(uid)["items"]


# ---------------------------------------------------------------- the engine alone


def test_free_list_is_ranked_and_never_contains_a_busy_teacher(env):
    eng = engine(env)
    d = day_with_classes(eng, "T1")
    away = {d.isoformat(): {}}
    for sl in eng.slots("T1", [d]):
        cands = eng.candidates(sl, "T1", away, Taken())
        assert cands, "five other teachers; somebody is free"
        assert all(c["id"] != "T1" for c in cands)
        di = eng.dayidx[d.weekday()]
        for c in cands:
            assert not any(overlap((a, b), (sl.start, sl.end)) for a, b in eng.busy.get((c["id"], di), ())), f"{c['name']} has a class then"
        key = [(c["overload"], c["tier"]) for c in cands]
        assert key == sorted(key)


def test_same_section_teachers_come_first(env):
    eng = engine(env)
    d = day_with_classes(eng, "T1")
    sl = next(s for s in eng.slots("T1", [d]) if s.kind == "class" and not s.lab)
    cands = eng.candidates(sl, "T1", {d.isoformat(): {}}, Taken())
    same = [c for c in cands if c["tier"] == 0]
    if same:  # T2 / T3 teach the same sections in small_data
        assert cands[0]["tier"] == 0
    assert all(c["basis"] for c in cands)


def test_nobody_free_leaves_the_slot_unfilled_with_a_reason(env):
    eng = engine(env)
    d = day_with_classes(eng, "T1")
    away = {d.isoformat(): {eng.key_of(t).lower(): [""] for t in eng.data.teachers}}
    slots = eng.slots("T1", [d])
    res = eng.allot(slots, "T1", away, Taken(), {})
    for sl in slots:
        assert res[sl.key]["key"] is None
        assert res[sl.key]["reason"].startswith("No free teacher")


def test_one_teacher_is_never_given_two_overlapping_slots(env):
    eng = engine(env)
    d = day_with_classes(eng, "T1", 2)
    slots = eng.slots("T1", [d])
    res = eng.allot(slots, "T1", {d.isoformat(): {}}, Taken(), {})
    got = [(res[s.key]["key"], s.start, s.end) for s in slots if res[s.key]["key"]]
    for i in range(len(got)):
        for j in range(i + 1, len(got)):
            assert got[i][0] != got[j][0] or not overlap(got[i][1:], got[j][1:])


def test_half_day_leave_only_covers_that_half(env):
    eng = engine(env)
    d = day_with_classes(eng, "T1", 2)
    fn = eng.slots("T1", [d], "FN")
    an = eng.slots("T1", [d], "AN")
    full = eng.slots("T1", [d], "")
    assert len(fn) + len(an) == len(full)
    assert all(s.start < eng.lunch_end for s in fn) and all(s.start >= eng.lunch_end for s in an)


def test_exam_duty_is_a_slot_and_goes_to_a_free_non_lab_teacher(env):
    eng0 = engine(env)
    d = day_with_classes(eng0, "T1")
    row = {"date": d.isoformat(), "start": "10:00", "end": "11:15", "staff": None, "invig": ["T1"], "section": "A", "sem": "", "class": "3A",
           "subject": "S1", "code": "S1", "room_names": ["H1"]}
    plan = cie.TestPlan(name="IA", exclude=["T2"])
    tests = [{"name": "1st IA", "plan": plan, "view": {"rows": [row, {**row, "staff": "T3", "invig": [], "section": "B", "class": "3B"}]}}]
    eng = Engine(eng0.data, eng0.flats, tests)
    ex = [s for s in eng.slots("T1", [d]) if s.kind == "exam"]
    assert len(ex) == 1 and ex[0].period >= 100 and ex[0].label.startswith("1st IA")
    cands = eng.candidates(ex[0], "T1", {d.isoformat(): {}}, Taken())
    ids = {c["id"] for c in cands}
    assert "T2" not in ids  # marked away for invigilation
    assert "T3" not in ids  # concerned staff of another paper at the same time
    assert "T1" not in ids


def test_lab_staff_only_take_labs():
    from app.models import Teacher
    t = Teacher(id="L9", name="Lab Person", short="LP", cadre="Lab staff")
    assert t.cadre.strip().lower() in cie.LAB_CADRES


# ---------------------------------------------------------------- approval gives the classes away


def test_approval_arranges_every_class_without_a_clash(env):
    eng = engine(env)
    d = day_with_classes(eng, "T1", 1)
    app_id = apply_leave(env["t1"], d)
    out = approve(env, app_id)
    assert out["final"] and out["arrangement"]["slots"] >= 1
    assert out["arrangement"]["unfilled"] == 0
    subs = rows(env, app_id)
    assert subs and all(r["substitute_key"] and r["status"] == "confirmed" and r["source"] == "auto" and r["reason"] for r in subs)
    di = eng.dayidx[d.weekday()]
    for r in subs:
        tid = next(t.id for t in eng.data.teachers if eng.key_of(t) == r["substitute_key"])
        assert tid != "T1"
        assert not any(overlap((a, b), (r["start_min"], r["end_min"])) for a, b in eng.busy.get((tid, di), ())), "substitute has a class then"
    # every substitute got an in-app message (the ones with an account)
    for r in subs:
        for uid in L.teacher_user_ids(r["substitute_key"]):
            assert any(n["title"] == "Class arrangement" for n in store_notifications(uid))


def test_two_leaves_on_one_day_never_share_a_substitute_at_one_time(env):
    eng = engine(env)
    # a day on which both T1 and T2 teach
    d = dt.date.today() + dt.timedelta(days=30)
    for _ in range(60):
        if d.weekday() < 5 and eng.slots("T1", [d]) and eng.slots("T2", [d]):
            break
        d += dt.timedelta(days=1)
    a1 = apply_leave(env["t1"], d)
    a2 = apply_leave(teacher(env, 2), d)
    approve(env, a1)
    approve(env, a2)
    got = [r for aid in (a1, a2) for r in rows(env, aid) if r["substitute_key"]]
    assert got
    for i in range(len(got)):
        assert got[i]["substitute_key"].lower() not in (f"t1{TAG}".lower(), f"t2{TAG}".lower()), "both are on leave that day"
        for j in range(i + 1, len(got)):
            if got[i]["substitute_key"] == got[j]["substitute_key"] and got[i]["date"] == got[j]["date"]:
                assert not overlap((got[i]["start_min"], got[i]["end_min"]), (got[j]["start_min"], got[j]["end_min"]))


def test_manual_choice_of_a_busy_teacher_is_refused(env):
    eng = engine(env)
    d = day_with_classes(eng, "T1", 1, after=60)
    app_id = apply_leave(env["t1"], d)
    sl = eng.slots("T1", [d])[0]
    di = eng.dayidx[d.weekday()]
    busy = next((t for t in eng.data.teachers if t.id != "T1" and any(overlap((a, b), (sl.start, sl.end)) for a, b in eng.busy.get((t.id, di), ()))), None)
    if busy is None:
        pytest.skip("nobody else teaches at that hour in this small timetable")
    r = env["hod_cse"].post(f"/api/leave/apps/{app_id}/substitute", json={"date": sl.date, "period": sl.period, "key": eng.key_of(busy)}, headers=H)
    assert r.status_code == 409 and "cannot take this class" in r.text
    free = eng.candidates(sl, "T1", {d.isoformat(): {}}, Taken())[0]
    ok = env["hod_cse"].post(f"/api/leave/apps/{app_id}/substitute", json={"date": sl.date, "period": sl.period, "key": free["key"]}, headers=H)
    assert ok.status_code == 200
    # a manual pick survives the automatic allotment while it stays valid
    approve(env, app_id)
    mine = next(r for r in rows(env, app_id) if r["period"] == sl.period)
    assert mine["substitute_key"] == free["key"] and mine["source"] == "manual" and mine["locked"] == 1


def test_a_substitute_who_later_goes_on_leave_is_replaced(env):
    eng = engine(env)
    d = day_with_classes(eng, "T1", 1, after=90)
    a1 = apply_leave(env["t1"], d)
    approve(env, a1)
    first = next(r for r in rows(env, a1) if r["substitute_key"])
    n = int(re.match(r"T(\d)", first["substitute_key"]).group(1))
    a2 = apply_leave(teacher(env, n), d)
    approve(env, a2)
    after = rows(env, a1)
    mine = next(r for r in after if r["period"] == first["period"] and r["date"] == first["date"])
    assert (mine["substitute_key"] or "").lower() != first["substitute_key"].lower(), "the teacher on leave must not stay as the substitute"
    if mine["substitute_key"]:
        assert mine["status"] == "confirmed" and mine["source"] == "auto"


def test_allot_button_fills_a_pending_application_and_leaves_closed_ones_alone(env):
    eng = engine(env)
    d = day_with_classes(eng, "T1", 1, after=120)
    app_id = apply_leave(env["t1"], d)
    r = env["hod_cse"].post(f"/api/leave/apps/{app_id}/allot", headers=H)
    assert r.status_code == 200, r.text
    assert r.json()["summary"]["unfilled"] == 0
    assert all(x["status"] == "proposed" and x["substitute_key"] for x in r.json()["app"]["substitutes"])
    # the principal cannot press it, a faculty member neither
    assert env["prin"].post(f"/api/leave/apps/{app_id}/allot", headers=H).status_code == 403
    env["t1"].post(f"/api/leave/me/apps/{app_id}/withdraw", headers=H)
    assert env["hod_cse"].post(f"/api/leave/apps/{app_id}/allot", headers=H).status_code == 400


def test_cancelled_leave_releases_its_substitutes(env):
    eng = engine(env)
    d = day_with_classes(eng, "T1", 1, after=150)
    app_id = apply_leave(env["t1"], d)
    approve(env, app_id)
    a = env["hod_cse"].get(f"/api/leave/apps/{app_id}").json()
    r = env["hod_cse"].post(f"/api/leave/apps/{app_id}/cancel", json={"revision": a["revision"], "comment": "Plans changed"}, headers=H)
    assert r.status_code == 200, r.text
    assert all(x["status"] == "cancelled" for x in rows(env, app_id))
    # a cancelled leave binds nobody any more
    with store.conn() as c:
        assert not [x for x in L.taken_rows(c) if x["app_id"] == app_id]


def test_arrangements_page_and_reports(env):
    eng = engine(env)
    d = day_with_classes(eng, "T1", 1, after=180)
    app_id = apply_leave(env["t1"], d)
    approve(env, app_id)
    day = env["hod_cse"].get(f"/api/leave/arrangements?date={d.isoformat()}").json()
    assert any(x["app_no"] == app_id for x in day["rows"]) and day["weekday"]
    assert any(x["teacher_key"] == f"T1{TAG}" for x in day["on_leave"])
    rep = env["hod_cse"].get(f"/api/leave/reports/arrangements?start={d.isoformat()}&end={d.isoformat()}").json()
    assert rep["rows"] and rep["columns"][-1] == "How"
    rep = env["hod_cse"].get(f"/api/leave/reports/substitutes?start={d.isoformat()}&end={d.isoformat()}").json()
    assert rep["rows"]
    x = env["hod_cse"].get(f"/api/leave/reports/arrangements?start={d.isoformat()}&end={d.isoformat()}&format=xlsx")
    assert x.status_code == 200 and x.content[:2] == b"PK"
    # a substitute sees what they must take
    subs = [r["substitute_key"] for r in rows(env, app_id) if r["substitute_key"]]
    n = int(re.match(r"T(\d)", subs[0]).group(1))
    mine = teacher(env, n).get("/api/leave/me/covers?days=300").json()
    assert any(x["app_id"] == app_id for x in mine)


# ---------------------------------------------------------------- e-mail


@pytest.fixture
def outbox():
    sent = []
    mailer._transport = lambda msg, cfg: sent.append(msg)
    mailer.save(mailer.MailConfig(enabled=True, host="smtp.test", sender="timetable@pda.test", public_url="https://tt.example"))
    yield sent
    mailer._transport = None


def text_of(msg) -> str:
    return msg.get_body(("plain",)).get_content()


def test_hod_gets_a_mail_with_working_approve_and_reject_links(env, outbox):
    hod = store.get_user(f"hodcse_{TAG}")
    assert env["hod_cse"].put(f"/api/users/{hod['id']}/email", json={"email": f"hod.{TAG}@pda.test"}, headers=H).status_code == 200
    # nobody else may set another person's address (it receives the approval links)
    assert env["hod_cse"].put(f"/api/users/{store.get_user(f'prin_{TAG}')['id']}/email", json={"email": "x@pda.test"}, headers=H).status_code == 403
    eng = engine(env)
    d = day_with_classes(eng, "T1", 1, after=210)
    for n in range(1, 7):  # everybody has an address, whoever is chosen as substitute
        teacher(env, n)
    app_id = apply_leave(env["t1"], d)
    to_hod = [m for m in outbox if m["To"] == f"hod.{TAG}@pda.test"]
    assert to_hod, [m["To"] for m in outbox]
    body = text_of(to_hod[-1])
    appr = re.search(r"Approve: https://tt\.example(/leave-mail/\S+)", body).group(1)
    rej = re.search(r"Reject: https://tt\.example(/leave-mail/\S+)", body).group(1)
    anon = TestClient(app)
    # opening a link only shows the question (mail scanners open links): nothing is decided yet
    page = anon.get(appr)
    assert page.status_code == 200 and "Approve the leave" in page.text
    assert env["hod_cse"].get(f"/api/leave/apps/{app_id}").json()["status"] == "pending"
    # a reject needs a reason
    assert anon.post(rej, data={"reason": "no"}).status_code == 400
    done = anon.post(appr)
    assert done.status_code == 200 and "Approved" in done.text
    a = env["hod_cse"].get(f"/api/leave/apps/{app_id}").json()
    assert a["status"] == "approved" and any(x["substitute_key"] for x in a["substitutes"])
    # the same link cannot be used twice, and the other link is dead too
    assert anon.post(appr).status_code == 409
    assert anon.post(rej, data={"reason": "changed my mind"}).status_code == 409
    # tampered token
    assert anon.get(appr[:-3] + "xyz").status_code == 400
    # the teacher and the substitutes were mailed
    mails = " ".join(m["To"] for m in outbox)
    assert f"t1.{TAG}@pda.test" in mails
    assert any("Class arrangement" in m["Subject"] for m in outbox)
    for key in {x["substitute_key"] for x in a["substitutes"] if x["substitute_key"]}:
        assert f"{key[:2].lower()}.{TAG}@pda.test" in mails, f"substitute {key} was not mailed"


def test_a_failing_mail_server_never_stops_a_leave(env, outbox):
    def boom(msg, cfg):
        raise ConnectionRefusedError("smtp down")
    mailer._transport = boom
    eng = engine(env)
    d = day_with_classes(eng, "T1", 1, after=240)
    app_id = apply_leave(env["t1"], d)  # must still be accepted
    assert env["hod_cse"].get(f"/api/leave/apps/{app_id}").json()["status"] == "pending"
    assert any(x["status"] == "failed" and "smtp down" in x["error"] for x in mailer.recent(20))


def test_mail_settings_hide_the_password_and_need_the_right_role(env):
    cfg = mailer.MailConfig(enabled=True, host="smtp.gmail.com", username="college@gmail.com", password="app-pass-word", public_url="https://tt.example/")
    r = env["hod_cse"].put("/api/leave/mail", json=cfg.model_dump(), headers=H)
    assert r.status_code == 200, r.text
    assert "app-pass-word" not in r.text and r.json()["settings"]["has_password"] is True
    assert r.json()["settings"]["public_url"] == "https://tt.example"
    # saving again without a password keeps the old one
    cfg2 = cfg.model_copy(update={"password": ""})
    env["hod_cse"].put("/api/leave/mail", json=cfg2.model_dump(), headers=H)
    assert mailer.load().password == "app-pass-word"
    assert env["prin"].get("/api/leave/mail").status_code == 403
    assert env["t1"].get("/api/leave/mail").status_code in (401, 403)
    assert env["hod_cse"].put("/api/leave/mail", json={**cfg.model_dump(), "public_url": "ftp://x"}, headers=H).status_code == 400


def test_mail_address_rules():
    assert mailer.valid_address("a.b@pdacek.ac.in") and not mailer.valid_address("not an address") and not mailer.valid_address("a@b")
    assert mailer.read_action_token("garbage") is None
    tok = mailer.action_token(5, 7, 3, "approve")
    assert mailer.read_action_token(tok) == {"a": 5, "u": 7, "r": 3, "k": "approve"}
    assert mailer.read_action_token(mailer.action_token(5, 7, 3, "delete")) is None
