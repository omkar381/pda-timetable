"""From the demo to real use: the invented records go, the timetable stays, everybody gets a password of their own, and it works only once."""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# a server of its own: this step empties the leave records, which the other test files are still using
SCRIPT = r'''
import datetime as dt, sys, time
from fastapi.testclient import TestClient
from app import auth, golive, leave as L, mock, store
from app.main import app
H = {"X-TT": "1"}
def login(u, p, expect=200):
    c = TestClient(app); r = c.post("/api/login", json={"username": u, "password": p}, headers=H); assert r.status_code == expect, (u, r.text)
    if expect == 200: c.headers["Authorization"] = "Bearer " + r.json()["token"]; c.first = r.json()["must_change"]
    return c
su, hod = login("omkar", "owner-pass-1"), login("hod_cse", "hod-pass-12")
assert su.get("/api/golive").json()["demo"] is False
assert su.post("/api/golive/demo", headers=H).status_code == 409
assert mock.seed(app) >= 11
s = su.get("/api/golive").json(); assert s["demo"] and s["counts"]["leave"] >= 9 and s["counts"]["circulars"] == 2, s

# the demo again: old records leave, new ones count from today, no second term
with store.conn() as c: c.execute("UPDATE leave_apps SET start='2020-01-01', end='2020-01-01'")
users = len(store.list_users())
assert hod.post("/api/golive/demo", headers=H).status_code == 403
r = su.post("/api/golive/demo", headers=H); assert r.status_code == 200, r.text
assert su.post("/api/golive/start", json={"confirm": "START", "leave": "open"}, headers=H).status_code == 409  # not at the same time
while (j := su.get("/api/golive").json()["refresh"])["state"] == "running": time.sleep(0.3)
assert j["state"] == "done" and 11 <= j["records"] <= 15, j  # near 31 December the sample leaves that would cross the year are left out
apps = L.list_apps(); assert len(apps) == s["counts"]["leave"] and all(a["end"] >= (dt.date.today() - dt.timedelta(days=9)).isoformat() for a in apps), apps
assert len(store.list_terms()) == 1 and len(store.list_users()) == users
assert {"pending", "approved", "clarification", "rejected"} <= {a["status"] for a in apps}

# a copy can be saved first; a real start needs the word, the choice and the super admin
r = su.get("/api/golive/copy"); assert r.status_code == 200 and r.content[:2] == b"\x1f\x8b"
go = lambda c, **b: c.post("/api/golive/start", json=b, headers=H)
assert go(hod, confirm="START", leave="open").status_code == 403
assert go(su, confirm="yes", leave="open").status_code == 400 and go(su, confirm="START").status_code == 400
assert len(L.list_apps()) == len(apps)
teacher = login("neha_p", "pda@demo2026")
data_before = store.get_term(store.list_terms()[0]["id"])["data"]
tts = [store.get_timetable(t["id"])["raw"] for t in store.list_timetables(store.list_terms()[0]["id"])]
active = [t["code"] for t in L.list_types(active_only=True)]
r = go(su, confirm="start", leave=MODE); assert r.status_code == 200, r.text
people = {p["username"]: p for p in r.json()["people"]}
assert len(people) == users - 2 and len({p["password"] for p in people.values()}) == len(people)  # not the super admin, not the HOD
assert not L.list_apps() and not list((store.DATA_DIR / "leave_files").glob("*"))
s = su.get("/api/golive").json(); assert s["since"] and not s["demo"] and s["counts"]["leave"] == s["counts"]["circulars"] == s["counts"]["requests"] == 0, s
t = store.list_terms()[0]; assert not t["name"].startswith("DEMO") and t["name"]
assert store.get_term(t["id"])["data"] == data_before and [store.get_timetable(x["id"])["raw"] for x in store.list_timetables(t["id"])] == tts
assert [t["code"] for t in L.list_types(active_only=True)] == (active if MODE == "open" else []) and not any(t["verified"] for t in L.list_types())
assert L.list_holidays()

# old passwords and old logins are dead, the new ones work and must be changed
login("neha_p", "pda@demo2026", 401); assert teacher.get("/api/my").status_code == 401
n = login("neha_p", people["neha_p"]["password"]); assert n.first
r = n.post("/api/me/password", json={"old": people["neha_p"]["password"], "new": "my-own-pass-1"}, headers=H); assert r.status_code == 200
login("hod_cse", "hod-pass-12"); assert login("principal", people["principal"]["password"]).first
n = login("neha_p", "my-own-pass-1"); assert n.get("/api/my").json()["term"]
if MODE == "open":
    acc = n.get("/api/leave/me").json()["accounts"]; assert [a for a in acc if a["code"] == "CL"][0]["available"] > 0, acc

# only once: nothing can remove real records after this
store.audit("x", "marker")
assert go(su, confirm="START", leave="open").status_code == 409 and su.post("/api/golive/demo", headers=H).status_code == 409
import os; os.environ["TT_MOCK_DATA"] = "1"; assert not mock.enabled()

# a lost slip: new passwords only for those who have not logged in yet
r = hod.post("/api/golive/passwords", headers=H); again = {p["username"]: p for p in r.json()["people"]}
assert "neha_p" not in again and len(again) == len(people) - 1 and again["radha_b"]["password"] != people["radha_b"]["password"]
login("neha_p", "my-own-pass-1"); login("radha_b", people["radha_b"]["password"], 401); login("radha_b", again["radha_b"]["password"])
r = hod.post("/api/golive/slips", json={"people": list(again.values())}, headers=H); assert r.content[:4] == b"%PDF"
assert n.get("/api/golive").status_code == 403 and n.post("/api/golive/passwords", headers=H).status_code == 403
print("ALL GOOD")
'''


def run(mode):
    env = {**os.environ, "TT_DATA_DIR": tempfile.mkdtemp(prefix="tt_golive_"), "TT_MOCK_DATA": "0", "TT_SUPERADMIN_USER": "omkar", "TT_SUPERADMIN_PASSWORD": "owner-pass-1",
           "TT_ADMIN_USER": "hod_cse", "TT_ADMIN_PASSWORD": "hod-pass-12", "PYTHONUTF8": "1"}
    env.pop("TT_MOCK_PASSWORD", None)
    p = subprocess.run([sys.executable, "-W", "ignore", "-c", SCRIPT.replace("MODE", json.dumps(mode))], cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8")
    assert p.returncode == 0 and "ALL GOOD" in p.stdout, p.stdout[-1500:] + p.stderr[-3000:]


def test_demo_then_real_use_with_leave_open():
    run("open")


def test_demo_then_real_use_with_leave_closed_until_checked():
    run("closed")
