"""Inbox with approval of several requests at once, circulars, phone messages and the morning e-mail."""
import datetime as dt
import json
import uuid

import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app import inbox_api, mailer, meta, push, store
from app import leave as L
from app.main import _inbox_router as R
from test_leave import H, apply, build_env, mk_user
from test_substitute import day_with_classes, engine

TAG = uuid.uuid4().hex[:5]


@pytest.fixture(scope="module")
def env():
    for t in store.list_terms():  # the terms and teachers of earlier test files must not be counted here
        store.delete_term(t["id"])
    for u in store.list_users():
        if u["role"] == "faculty":
            store.delete_user(u["id"])
    e = build_env(TAG)
    e["t2"] = mk_user(f"t2_{TAG}", "faculty", teacher=f"T2{TAG}")
    return e


@pytest.fixture
def sent():
    """Captures what goes to the push services."""
    out = []
    push._transport = lambda endpoint, headers, body: out.append((endpoint, headers, body)) or 201
    yield out
    push._transport = None


@pytest.fixture
def mails():
    out = []
    mailer._transport = lambda m, cfg: out.append(m)
    yield out
    mailer._transport = None


def uid(name):
    return store.get_user(f"{name}_{TAG}")["id"]


def free_days(env, tid, n, after=40):
    """Working days on which this teacher has no class (so nobody has to be found)."""
    eng, out, d = engine(env), [], dt.date.today() + dt.timedelta(days=after)
    hol = {x["date"] for x in L.list_holidays()}
    while len(out) < n:
        if d.weekday() != 6 and not eng.slots(tid, [d]) and d.isoformat() not in hol:
            out.append(d.isoformat())
        d += dt.timedelta(days=1)
    return out


class Device:
    """A phone: its own key pair, and it can open what the server sends."""

    def __init__(self, host="fcm.googleapis.com"):
        self.key, self.secret = ec.generate_private_key(ec.SECP256R1()), uuid.uuid4().bytes
        self.pub = push._public_bytes(self.key.public_key())
        self.endpoint = f"https://{host}/fcm/send/{uuid.uuid4().hex}"

    def body(self):
        return {"endpoint": self.endpoint, "p256dh": push.b64(self.pub), "auth": push.b64(self.secret), "label": "Phone"}

    def open(self, blob):
        salt, server = blob[:16], blob[21:21 + blob[20]]
        shared = self.key.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), server))
        k = push._hkdf(self.secret, shared, b"WebPush: info\0" + self.pub + server, 32)
        out = AESGCM(push._hkdf(salt, k, b"Content-Encoding: aes128gcm\0", 16)).decrypt(push._hkdf(salt, k, b"Content-Encoding: nonce\0", 12), blob[21 + blob[20]:], None)
        assert out[-1:] == b"\x02"
        return json.loads(out[:-1])


# ------------------------------------------------------------------ inbox


def items(c, kind=None):
    r = c.get("/api/inbox")
    assert r.status_code == 200, r.text
    return [x for x in r.json()["items"] if kind in (None, x["kind"])]


def test_several_clean_requests_are_approved_at_once_and_one_with_a_problem_stays(env):
    a, b = free_days(env, "T1", 2)
    ids = [apply(env["t1"], start=d, end=d).json()["id"] for d in (a, b)]
    busy = day_with_classes(engine(env), "T1", 1, after=75).isoformat()
    bad = apply(env["t1"], start=busy, end=busy).json()["id"]
    got = {x["app"]["id"]: x for x in items(env["hod_cse"], "leave")}
    assert all(got[i]["bulk"] and not got[i]["problems"] and got[i]["days"] >= 40 for i in ids)
    assert not got[bad]["bulk"] and "no teacher yet" in got[bad]["problems"][0]
    # other departments, teachers and the principal do not see them, and cannot approve them
    assert not [x for x in items(env["hod_ece"], "leave") if x["app"]["id"] in ids]
    pick = [{"id": i, "revision": got[i]["app"]["revision"]} for i in ids + [bad]]
    assert env["t1"].post("/api/inbox/approve", json={"items": pick}, headers=H).status_code == 403
    r = env["hod_ece"].post("/api/inbox/approve", json={"items": pick}, headers=H).json()
    assert not r["done"] and len(r["left"]) == 3
    # a stale line is refused, the rest goes through
    r = env["hod_cse"].post("/api/inbox/approve", json={"items": [{**pick[0], "revision": 99}, pick[1], pick[2]]}, headers=H).json()
    assert [x["id"] for x in r["done"]] == [ids[1]] and {x["id"] for x in r["left"]} == {ids[0], bad}
    assert L.get_app(ids[1])["status"] == "approved" and L.get_app(ids[1])["ref_no"]
    assert L.get_app(ids[0])["status"] == L.get_app(bad)["status"] == "pending"
    # the same request again: decided already, nothing is deducted twice
    r = env["hod_cse"].post("/api/inbox/approve", json={"items": [pick[1], pick[0], pick[0]]}, headers=H).json()
    assert [x["id"] for x in r["done"]] == [ids[0]] and [x["id"] for x in r["left"]] == [ids[1]]


def test_clarification_question_waits_for_the_teacher(env):
    d = free_days(env, "T4", 1, 50)[0]
    aid = apply(env["t4"], start=d, end=d).json()["id"]
    env["hod_ece"].post(f"/api/leave/apps/{aid}/clarify", json={"revision": 1, "comment": "Which hospital?"}, headers=H)
    q = items(env["t4"], "question")
    assert len(q) == 1 and q[0]["note"] == "Which hospital?" and q[0]["link"] == f"#/leave/my/{aid}"
    assert not [x for x in items(env["hod_ece"], "leave") if x["app"]["id"] == aid]
    assert not items(env["t1"], "question")


def test_class_without_a_teacher_and_exam_with_a_problem_are_listed(env):
    busy = day_with_classes(engine(env), "T1", 1, after=100).isoformat()
    aid = apply(env["t1"], start=busy, end=busy).json()["id"]
    a = env["hod_cse"].get(f"/api/leave/apps/{aid}").json()
    env["hod_cse"].post(f"/api/leave/apps/{aid}/approve", json={"revision": a["revision"], "comment": ""}, headers=H)
    s = L.app_detail(aid)["substitutes"][0]
    env["hod_cse"].post(f"/api/leave/apps/{aid}/substitute", json={"date": s["date"], "period": s["period"], "key": None}, headers=H)
    c = [x for x in items(env["hod_cse"], "classes") if x["link"] == f"#/leave/app/{aid}"]
    assert len(c) == 1 and c[0]["date"] == busy and c[0]["lines"][0]["label"]
    assert not [x for x in items(env["hod_ece"], "classes") if x["link"] == f"#/leave/app/{aid}"]
    # an examination for which nobody is available
    day = (dt.date.today() + dt.timedelta(days=20)).isoformat()
    row = store.get_term(env["term"])
    for x in row["data"]["sections"]:
        x["semester"] = "3"
    store.save_term_data(env["term"], row["data"], row["revision"])
    t = env["su"].post(f"/api/terms/{env['term']}/tests", json={"name": "IA crowded", "dates": [day], "semesters": ["3"], "exclude": [f"T{i}" for i in range(1, 7)]}, headers=H)
    assert t.status_code == 200, t.text
    ex = [x for x in items(env["hod_cse"], "exam") if x["link"] == f"#/test/{t.json()['test']['id']}"]
    assert t.json()["issues"] and len(ex) == 1 and ex[0]["days"] == 20 and ex[0]["problems"]
    assert not items(env["prin"], "exam") and not items(env["t1"], "exam")
    env["su"].delete(f"/api/tests/{t.json()['test']['id']}", headers=H)


# ------------------------------------------------------------------ circulars


def send(c, **kw):
    f = kw.pop("files", None)
    return c.post("/api/circulars", data={"title": "Lab records", "body": "Submit the lab records by Friday.", **kw}, files=f, headers=H)


def test_circular_goes_to_the_department_and_reading_is_counted(env, sent, mails):
    store.set_email(uid("t2"), "t2@example.com")
    phone = Device()
    assert env["t1"].post("/api/push", json=phone.body(), headers=H).status_code == 200
    r = send(env["hod_cse"], files={"file": ("order.pdf", b"%PDF-1.4 x", "application/pdf")})
    assert r.status_code == 200, r.text
    c = r.json()
    assert c["total"] == 2 and c["read_count"] == 0 and len(c["no_login"]) == 1  # T1, T2 have logins; T3 has none; ECE is not asked
    assert not items(env["t4"], "circular")
    assert "Lab records" in phone.open(sent[-1][2])["title"]
    assert [m["To"] for m in mails] == ["t2@example.com"] and "Lab records" in mails[0]["Subject"]
    assert items(env["t1"], "circular")[0]["circular"]["body"].startswith("Submit")
    assert env["t1"].get(f"/api/circulars/mine/{c['id']}/file").content == b"%PDF-1.4 x"
    assert env["t4"].get(f"/api/circulars/mine/{c['id']}/file").status_code == 404
    assert env["t4"].post(f"/api/circulars/mine/{c['id']}/read", headers=H).status_code == 404
    for _ in range(2):
        assert env["t1"].post(f"/api/circulars/mine/{c['id']}/read", headers=H).status_code == 200
    one = env["hod_cse"].get(f"/api/circulars/{c['id']}").json()
    assert one["read_count"] == 1 and [p["name"] for p in one["people"] if not p["read_at"]] == ["Teacher 2"]
    assert not items(env["t1"], "circular") and len(env["t1"].get("/api/circulars/mine").json()) == 1
    # another HOD neither sees nor changes it; a teacher cannot open the sender's side
    assert env["hod_ece"].get(f"/api/circulars/{c['id']}").status_code == 404
    assert env["t1"].get(f"/api/circulars/{c['id']}").status_code == 403 and env["t1"].get("/api/circulars").status_code == 403
    assert send(env["t1"]).status_code == 403
    # the reminder goes only to the one who has not read it, and not twice in an hour
    n = len(sent)
    assert env["hod_cse"].post(f"/api/circulars/{c['id']}/remind", headers=H).json() == {"told": 1}
    assert len(sent) == n and len(mails) == 2
    assert env["hod_cse"].post(f"/api/circulars/{c['id']}/remind", headers=H).status_code == 409
    # withdrawn: gone for the teachers, kept in the sender's list
    env["hod_cse"].post(f"/api/circulars/{c['id']}/withdraw", headers=H)
    assert not items(env["t2"], "circular") and env["hod_cse"].get("/api/circulars").json()[0]["withdrawn_at"]
    assert env["t2"].post(f"/api/circulars/mine/{c['id']}/read", headers=H).status_code == 404
    # the next person on the same phone can switch the messages of the one before off
    env["t2"].post("/api/push/off", json={"endpoint": phone.endpoint}, headers=H)
    assert env["t1"].get("/api/push").json()["devices"] == 0


def test_circular_checks(env):
    c = env["hod_cse"]
    assert send(c, title="ab").status_code == 400 and send(c, body=" ").status_code == 400
    assert send(c, to="people", people="[]").status_code == 400
    assert send(c, to="people", people=json.dumps([f"T4{TAG}"])).status_code == 400  # another department
    assert send(c, to="departments", departments='["ECE"]').status_code == 400
    assert send(c, to="hods").status_code == 400
    assert send(c, files={"file": ("a.exe", b"MZ", "application/pdf")}).status_code == 400
    r = send(env["prin"], to="hods", title="Meeting of the HODs")
    assert r.status_code == 200 and [x["title"] for x in items(env["hod_ece"], "circular")] == ["Meeting of the HODs"]
    x = items(env["hod_ece"], "circular")[0]["circular"]
    assert env["hod_ece"].post(f"/api/circulars/mine/{x['id']}/read", headers=H).status_code == 200


# ------------------------------------------------------------------ phone messages


def test_encryption_matches_the_example_of_rfc_8291():
    priv = ec.derive_private_key(int.from_bytes(push.unb64("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"), "big"), ec.SECP256R1())
    out = push.encrypt(b"When I grow up, I want to be a watermelon",
                       push.unb64("BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4"),
                       push.unb64("BTBZMqHH6r4Tts7J_aSIgg"), push.unb64("DGv6ra1nlYgDCS1FRnbzlw"), priv)
    assert push.b64(out) == ("DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A_"
                             "yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN")


def test_a_notification_reaches_the_phone_signed_and_encrypted(env, sent):
    phone, c = Device(), env["t2"]
    st = c.get("/api/push").json()
    assert st["available"] and st["devices"] == 0 and len(push.unb64(st["key"])) == 65
    assert c.post("/api/push", json=phone.body(), headers={**H, "Origin": "https://college.example"}).status_code == 200
    L.notify([uid("t2")], "Leave approved: Casual Leave", "2027-02-22 to 2027-02-22 · 1 day(s)", "#/leave")
    endpoint, head, body = sent[-1]
    assert endpoint == phone.endpoint and phone.open(body) == {"title": "Leave approved: Casual Leave", "body": "22 Feb 2027 · 1 day", "link": "#/leave"}
    # the signature can be checked with the public key the browser was given
    from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
    from cryptography.hazmat.primitives.hashes import SHA256
    token, key = head["Authorization"].removeprefix("vapid t=").split(", k=")
    assert key == st["key"]
    data, sig = token.rsplit(".", 1)
    raw = push.unb64(sig)
    ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), push.unb64(key)).verify(
        encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big")), data.encode(), ec.ECDSA(SHA256()))
    claims = json.loads(push.unb64(data.split(".")[1]))
    assert claims["aud"] == "https://fcm.googleapis.com" and claims["sub"] == "https://college.example"
    # the test button
    assert c.post("/api/push/test", json={"endpoint": phone.endpoint}, headers=H).status_code == 200
    assert env["t1"].post("/api/push/test", json={"endpoint": phone.endpoint}, headers=H).status_code == 404
    # somebody else logs in on the same phone: from now on it is theirs
    env["t1"].post("/api/push", json=phone.body(), headers=H)
    n = len(sent)
    L.notify([uid("t2")], "For T2", "", "")
    assert len(sent) == n
    # the phone is gone: it is forgotten, and the work that caused the message goes on
    push._transport = lambda *a: 410
    L.notify([uid("t1")], "x", "", "")
    assert not push.devices([uid("t1")])


def test_only_known_push_services_are_accepted(env):
    c = env["t1"]
    for host in ("evil.example", "127.0.0.1", "fcm.googleapis.com.evil.example", "fcm.googleapis.com:8443", "x@fcm.googleapis.com", "notfcm.googleapis.com"):
        r = c.post("/api/push", json=Device(host).body(), headers=H)
        assert r.status_code == 400, host
    assert c.post("/api/push", json={**Device().body(), "endpoint": "http://fcm.googleapis.com/x/y"}, headers=H).status_code == 400
    assert c.post("/api/push", json={**Device().body(), "p256dh": "A" * 87}, headers=H).status_code == 400
    for host in ("web.push.apple.com", "updates.push.services.mozilla.com", "wns2-pn1p.notify.windows.com"):
        assert push.allowed(f"https://{host}/x")
    assert "private" not in json.dumps(c.get("/api/push").json()).lower()


def test_a_broken_push_service_does_not_stop_a_leave(env):
    phone = Device()
    env["hod_cse"].post("/api/push", json=phone.body(), headers=H)

    def broken(*_):
        raise OSError("no network")
    push._transport = broken
    try:
        d = free_days(env, "T1", 1, 130)[0]
        assert apply(env["t1"], start=d, end=d).status_code == 200
    finally:
        push._transport = None
        push.remove(phone.endpoint)


# ------------------------------------------------------------------ morning mail


def working_morning(hh=8, mm=0):
    d = dt.date.today()
    hol = {x["date"]: x["name"] for x in L.list_holidays()}
    while L.is_off_day(d, L.get_settings(), hol):
        d += dt.timedelta(days=1)
    return dt.datetime.combine(d, dt.time(hh, mm))


def test_morning_mail_once_a_day_and_only_when_something_waits(env, mails):
    store.set_email(uid("hodece"), "ece@example.com")
    store.set_email(uid("t2"), "")
    d = free_days(env, "T4", 1, 60)[0]
    assert apply(env["t4"], start=d, end=d).status_code == 200
    mails.clear()
    meta.put("digest_last", "")
    when = working_morning()
    assert R.digest_run(when.replace(hour=7, minute=29)) == 0  # too early
    assert R.digest_run(when.replace(hour=13)) == 0  # too late
    assert R.digest_run(when) == len(mails) >= 1
    m = next(m for m in mails if m["To"] == "ece@example.com")
    text = m.get_body(("plain",)).get_content()
    assert "wait" in m["Subject"] and "Teacher 4" in text and "Casual Leave" in text
    assert not any("wait for you" in m["Subject"] and m["To"] == "t2@example.com" for m in mails)
    n = len(mails)
    assert R.digest_run(when.replace(hour=9)) == 0 and len(mails) == n  # not twice
    sunday = when + dt.timedelta(days=(6 - when.weekday()) % 7)
    meta.put("digest_last", "")
    assert R.digest_run(sunday) == 0
    assert env["hod_ece"].put("/api/digest", json={"on": False, "time": "08:15"}, headers=H).json()["time"] == "08:15"
    assert R.digest_run(when) == 0
    assert env["hod_ece"].put("/api/digest", json={"on": True, "time": "23:00"}, headers=H).status_code == 422
    assert env["prin"].put("/api/digest", json={"on": True, "time": "08:00"}, headers=H).status_code == 403
    assert env["t1"].get("/api/digest").status_code == 403
    assert env["hod_ece"].post("/api/digest/me", headers=H).json()["sent"] == 1
    meta.put("digest", "{}")


def test_no_mail_when_nothing_waits(env, mails):
    store.set_email(uid("t1"), "t1@example.com")
    mails.clear()
    meta.put("digest_last", "")
    if not items(env["t1"]):
        R.digest_run(working_morning())
        assert not any(m["To"] == "t1@example.com" for m in mails)
