"""Class requests between teachers: ask free colleagues first, apply for leave only when every class has a teacher who agreed."""
import datetime as dt
import re
import uuid

import pytest

from app import cover, mailer, store
from app import leave as L
from test_leave import H, apply, build_env, mk_user
from test_substitute import day_with_classes, engine

TAG = uuid.uuid4().hex[:5]
_cl: dict = {}


@pytest.fixture(scope="module")
def env():
    return build_env(TAG)


@pytest.fixture(autouse=True)
def consent_on():
    old = L.get_settings()
    L.save_settings(old.model_copy(update={"cover_consent": True}))
    yield
    L.save_settings(old)


def cl(env, key):
    n = key[1]
    if n in "14":
        return env["t" + n]
    if key not in _cl:
        _cl[key] = mk_user(f"t{n}_{TAG}", "faculty", teacher=key)
    return _cl[key]


def state(c, d, half="", app_id=None):
    q = f"/api/leave/me/cover?start={d}&end={d}&half={half}" + (f"&app_id={app_id}" if app_id else "")
    r = c.get(q)
    assert r.status_code == 200, r.text
    return r.json()


def ask(c, d, picks, app_id=None, expect=200):
    r = c.post("/api/leave/me/cover/ask", json={"start": d, "end": d, "items": [{"date": x["date"], "period": x["period"], "key": k} for x, k in picks], "message": "Please help", "app_id": app_id}, headers=H)
    assert r.status_code == expect, r.text
    return r.json()


def inbox(c):
    return c.get("/api/leave/me/requests").json()["received"]


def answer(c, ids, accept=True, expect=200):
    r = c.post("/api/leave/me/requests/answer", json={"ids": ids, "accept": accept, "note": ""}, headers=H)
    assert r.status_code == expect, r.text
    return r.json()


_after = {"n": 10}


def fresh_day(env, tid="T1", at_least=1):
    d = day_with_classes(engine(env), tid, at_least, after=_after["n"])
    _after["n"] = (d - dt.date.today()).days + 1
    return d.isoformat()


def settle(env, c, d):
    """Ask the first free colleague for every class and let them agree."""
    st = state(c, d)
    for x in st["slots"]:
        k = x["free"][0]["key"]
        ask(c, d, [(x, k)])
        answer(cl(env, k), [r["id"] for r in inbox(cl(env, k)) if r["status"] == "asked"])
    return state(c, d)


def test_apply_only_after_everyone_agreed_then_hod_sees_and_colleague_is_told(env, monkeypatch):
    mails = []
    monkeypatch.setattr(mailer, "send_personal", lambda *a, **k: mails.append(a))
    c, d = env["t1"], fresh_day(env)
    st = state(c, d)
    assert st["total"] >= 1 and not st["ready"] and all(x["free"] for x in st["slots"])
    r = apply(c, start=d, end=d)
    assert r.status_code == 409 and "agreed" in r.json()["detail"]
    # preview says the same thing without an error
    pv = c.post("/api/leave/me/preview", json={"type_code": "CL", "start": d, "end": d, "half": "", "reason": "", "contact": "", "substitutes": {}}, headers=H).json()
    assert pv["cover"] == {"total": st["total"], "agreed": 0, "open": st["total"], "ready": False}
    st = settle(env, c, d)
    assert st["ready"] and st["agreed"] == st["total"]
    r = apply(c, start=d, end=d)
    assert r.status_code == 200, r.text
    aid = r.json()["id"]
    a = env["hod_cse"].get(f"/api/leave/apps/{aid}").json()
    assert all(x["source"] == "agreed" and x["substitute_key"] for x in a["substitutes"]) and len(a["cover"]) == st["total"]
    assert not any("no substitute" in w or "no colleague" in w for w in a["warnings"])
    mine = next(x for x in env["hod_cse"].get("/api/leave/overview").json()["to_act"] if x["id"] == aid)
    assert mine["cover_agreed"] == mine["cover_total"] == st["total"]
    who = {x["substitute_key"] for x in a["substitutes"]}
    assert env["hod_cse"].post(f"/api/leave/apps/{aid}/approve", json={"revision": a["revision"], "comment": ""}, headers=H).status_code == 200
    a = env["hod_cse"].get(f"/api/leave/apps/{aid}").json()
    assert {x["substitute_key"] for x in a["substitutes"]} == who and all(x["status"] == "confirmed" for x in a["substitutes"])
    for k in who:
        notes = cl(env, k).get("/api/notifications").json()
        rows = notes["items"] if isinstance(notes, dict) and "items" in notes else notes.get("notifications", notes) if isinstance(notes, dict) else notes
        assert any("class" in (n["title"] + n.get("body", "")).lower() for n in rows)


def test_first_yes_wins_and_the_other_is_released(env):
    c, d = env["t1"], fresh_day(env)
    x = next(s for s in state(c, d)["slots"] if len(s["free"]) >= 2)
    k1, k2 = x["free"][0]["key"], x["free"][1]["key"]
    ask(c, d, [(x, k1), (x, k2)])
    r1 = next(r for r in inbox(cl(env, k1)) if r["date"] == d and r["start_min"] == x["start"])
    r2 = next(r for r in inbox(cl(env, k2)) if r["date"] == d and r["start_min"] == x["start"])
    answer(cl(env, k2), [r2["id"]])
    assert cover.get(r1["id"])["status"] == "closed"
    assert "closed" in answer(cl(env, k1), [r1["id"]], expect=409)["detail"]
    now = next(s for s in state(c, d)["slots"] if s["key"] == x["key"]) if "key" in x else next(s for s in state(c, d)["slots"] if s["period"] == x["period"])
    assert now["state"] == "agreed"


def test_answering_somebody_elses_request_is_refused(env):
    c, d = env["t1"], fresh_day(env)
    x = state(c, d)["slots"][0]
    k = x["free"][0]["key"]
    ask(c, d, [(x, k)])
    rid = next(r["id"] for r in inbox(cl(env, k)) if r["date"] == d)
    other = next(f"T{n}{TAG}" for n in range(2, 7) if f"T{n}{TAG}" != k)
    answer(cl(env, other), [rid], expect=404)
    assert cl(env, other).post(f"/api/leave/me/cover/{rid}/cancel", headers=H).status_code == 404
    assert cover.get(rid)["status"] == "asked"
    assert c.post(f"/api/leave/me/cover/{rid}/cancel", headers=H).status_code == 200
    assert cover.get(rid)["status"] == "closed"


def test_all_declined_goes_to_the_hod_instead_of_blocking(env):
    c, d = env["t1"], fresh_day(env)
    for _ in range(12):
        todo = [s for s in state(c, d)["slots"] if s["state"] == "todo"]
        if not todo:
            break
        k = todo[0]["free"][0]["key"]
        ask(c, d, [(todo[0], k)])
        answer(cl(env, k), [r["id"] for r in inbox(cl(env, k)) if r["status"] == "asked"], accept=False)
    st = state(c, d)
    assert {s["state"] for s in st["slots"]} == {"nobody"} and st["ready"]
    assert apply(c, start=d, end=d).status_code == 200


def test_taking_back_a_promise_before_and_after_applying(env):
    c, d = env["t1"], fresh_day(env)
    settle(env, c, d)
    x = state(c, d)["slots"][0]
    q = next(r for r in x["requests"] if r["status"] == "accepted")
    answer(cl(env, q["colleague_key"]), [q["id"]], accept=False)
    assert apply(c, start=d, end=d).status_code == 409
    settle_one = next(s for s in state(c, d)["slots"] if s["period"] == x["period"])
    k = settle_one["free"][0]["key"]
    ask(c, d, [(settle_one, k)])
    rid = next(r["id"] for r in inbox(cl(env, k)) if r["status"] == "asked")
    answer(cl(env, k), [rid])
    aid = apply(c, start=d, end=d).json()["id"]
    answer(cl(env, k), [rid], accept=False)  # still allowed until the HOD approves
    sub = next(s for s in env["hod_cse"].get(f"/api/leave/apps/{aid}").json()["substitutes"] if s["period"] == x["period"])
    assert sub["substitute_key"] is None


def test_withdrawing_the_leave_releases_the_colleagues(env):
    c, d = env["t1"], fresh_day(env)
    settle(env, c, d)
    aid = apply(c, start=d, end=d).json()["id"]
    assert c.post(f"/api/leave/me/apps/{aid}/withdraw", headers=H).status_code == 200
    assert {r["status"] for r in cover.of_app(aid)} == {"closed"}
    assert all(s["state"] == "todo" for s in state(c, d)["slots"])


def test_a_promise_makes_the_colleague_busy_for_others(env):
    """Two teachers with classes at the same time cannot both be promised the same colleague."""
    eng = engine(env)
    d0 = dt.date.today() + dt.timedelta(days=_after["n"])
    for i in range(30):
        d = d0 + dt.timedelta(days=i)
        s1, s2 = (eng.slots(t, [d]) if d.weekday() < 5 else [] for t in ("T1", "T2"))
        pair = next(((a, b) for a in s1 for b in s2 if a.start < b.end and b.start < a.end), None)
        if pair:
            break
    else:
        pytest.skip("no overlapping classes in this timetable")
    _after["n"] = (d - dt.date.today()).days + 1  # no other test uses this day
    d = d.isoformat()
    c1, c2 = env["t1"], cl(env, f"T2{TAG}")
    x1 = next(s for s in state(c1, d)["slots"] if s["period"] == pair[0].period)
    x2 = next(s for s in state(c2, d)["slots"] if s["period"] == pair[1].period)
    both = [f["key"] for f in x1["free"] if f["key"] in {g["key"] for g in x2["free"]}]
    if not both:
        pytest.skip("no common free colleague")
    k = both[0]
    ask(c1, d, [(x1, k)])
    ask(c2, d, [(x2, k)])
    ids = {r["asker_key"]: r["id"] for r in inbox(cl(env, k)) if r["date"] == d and r["status"] == "asked"}
    answer(cl(env, k), [ids[f"T1{TAG}"]])
    assert "cannot take it" in answer(cl(env, k), [ids[f"T2{TAG}"]], expect=409)["detail"]


def test_clarification_keeps_agreements_for_the_same_dates_and_drops_the_others(env):
    c, d = env["t1"], fresh_day(env)
    n = settle(env, c, d)["total"]
    aid = apply(c, start=d, end=d).json()["id"]
    rev = env["hod_cse"].get(f"/api/leave/apps/{aid}").json()["revision"]
    assert env["hod_cse"].post(f"/api/leave/apps/{aid}/clarify", json={"revision": rev, "comment": "Which function?"}, headers=H).status_code == 200
    assert state(c, d, app_id=aid)["agreed"] == n
    import json
    d2 = fresh_day(env)

    def send(day):
        rv = env["hod_cse"].get(f"/api/leave/apps/{aid}").json()["revision"]
        body = {"type_code": "CL", "start": day, "end": day, "half": "", "reason": "Family function again", "contact": "", "substitutes": {}}
        return c.post(f"/api/leave/me/apps/{aid}/resubmit?revision={rv}", data={"data": json.dumps(body)}, headers=H)
    assert send(d2).status_code == 409
    r = send(d)
    assert r.status_code == 200, r.text
    assert all(s["source"] == "agreed" for s in env["hod_cse"].get(f"/api/leave/apps/{aid}").json()["substitutes"])


def test_mail_link_answers_the_request(env, monkeypatch):
    sent = []
    monkeypatch.setattr(mailer, "send_personal", lambda *a, **k: sent.append(a))
    monkeypatch.setattr(mailer, "load", lambda _l=mailer.load: _l().model_copy(update={"public_url": "https://tt.example"}))
    c, d = env["t1"], fresh_day(env)
    x = state(c, d)["slots"][0]
    k = x["free"][0]["key"]
    assert cl(env, k).put("/api/leave/me/email", json={"email": f"{k}@pda.test"}, headers=H).status_code == 200
    ask(c, d, [(x, k)])
    urls = re.findall(r"/cover-mail/([\w.\-]+)", str(sent))
    assert urls
    page = c.get(f"/cover-mail/{urls[0]}")
    assert page.status_code == 200 and "I will take" in page.text
    assert c.get(f"/cover-mail/{urls[0]}x").status_code == 400
    done = c.post(f"/cover-mail/{urls[0]}", data={"answer": "yes"})
    assert done.status_code == 200 and "agreed" in done.text
    assert next(s for s in state(c, d)["slots"] if s["period"] == x["period"])["state"] == "agreed"
    assert c.post(f"/cover-mail/{urls[0]}", data={"answer": "no"}).status_code == 409


def test_office_entry_and_switched_off_rule_do_not_wait_for_colleagues(env):
    import json
    d = fresh_day(env)
    body = {"type_code": "CL", "start": d, "end": d, "half": "", "reason": "Emergency at home", "contact": "", "substitutes": {}}
    r = env["hod_cse"].post("/api/leave/apply", data={"data": json.dumps(body), "teacher": f"T1{TAG}"}, headers=H)
    assert r.status_code == 200, r.text
    L.save_settings(L.get_settings().model_copy(update={"cover_consent": False}))
    d2 = fresh_day(env)
    assert apply(env["t1"], start=d2, end=d2).status_code == 200


def test_new_leave_types_are_there_once_and_closed_until_verified():
    codes = [t["code"] for t in L.list_types()]
    assert codes.count("CML") == codes.count("RH") == 1
    with store.conn() as c:
        c.execute("DELETE FROM leave_types WHERE code='RH'")
        c.execute("DELETE FROM leave_meta WHERE key='types_v28'")
    L.init()
    rh = L.get_type("RH")
    assert rh and not rh["active"] and not rh["verified"]
    with store.conn() as c:
        c.execute("DELETE FROM leave_types WHERE code='RH'")
    L.init()
    assert L.get_type("RH") is None  # deleted by the office: it does not come back
    with store.conn() as c:
        c.execute("DELETE FROM leave_meta WHERE key='types_v28'")
    L.init()


def test_restricted_holiday_only_on_listed_days(env):
    env["su"].post("/api/leave/types/RH/verify", headers=H)
    st = L.get_settings()
    good = fresh_day(env)
    L.save_settings(st.model_copy(update={"cover_consent": False, "restricted_holidays": [L.RestrictedHoliday(date=good, name="Varamahalakshmi Vrata")]}))
    bad = fresh_day(env)
    r = apply(env["t1"], type_code="RH", start=bad, end=bad)
    assert r.status_code == 400 and "Varamahalakshmi" in r.json()["detail"]
    assert apply(env["t1"], type_code="RH", start=good, end=good).status_code == 200
    L.save_settings(st)
