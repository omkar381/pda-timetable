"""CIE / IA test timetables and faculty accounts."""
import os
import tempfile

os.environ.setdefault("TT_DATA_DIR", tempfile.mkdtemp(prefix="tt_cie_"))
os.environ.setdefault("TT_ADMIN_PASSWORD", "admin-pass-123")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import cie  # noqa: E402
from app.demo import demo_data  # noqa: E402
from app.main import app  # noqa: E402

H = {"X-TT": "1"}
IA1 = ["2026-10-29", "2026-10-30", "2026-10-31"]


def test_iii_and_v_sem_like_the_department_sheet():
    d = demo_data()
    plan, msgs = cie.generate(d, cie.TestPlan(dates=IA1, semesters=["3", "5"]))
    assert msgs == []
    v = cie.build(d, plan)
    assert v["counts"]["error"] == 0, v["issues"]
    rows = v["rows"]
    # theory only: III has 5 papers, V has 6, labs never appear
    assert {r["subject"] for r in rows if r["sem"] == "3"} == {"MATHS", "DSDO", "OOPS", "OS", "DSC"}
    assert not any(r["subject"].endswith("L") and r["subject"] in ("DSL", "AIMLL", "CNL") for r in rows)
    # every section of a semester writes a common paper together; CSD 5E writes SEPM with SET
    by_slot = {}
    for r in rows:
        by_slot.setdefault((r["sem"], tuple(r["slot"])), set()).add(r["subject"])
    assert any(s == {"SET", "SEPM"} for s in by_slot.values())
    # at most two papers a day, one per session
    seen = {}
    for r in rows:
        seen.setdefault((r["section"], r["date"]), []).append(r["slot"][1])
    assert all(len(v_) <= 2 and len(set(v_)) == len(v_) for v_ in seen.values())
    # session times per semester as on the sheets
    assert {r["time_text"] for r in rows if r["sem"] == "3"} == {"10:00 AM to 11:15 AM", "02:30 PM to 03:45 PM"}
    assert {r["time_text"] for r in rows if r["sem"] == "5"} == {"11:30 AM to 12:45 PM", "04:00 PM to 05:15 PM"}
    # two halls and two people per section; seating splits the USNs
    a = next(r for r in rows if r["class"] == "VA")
    assert a["room_names"] == ["LH20", "LH21"]
    assert a["seating"][0]["usns"].endswith("-030") and a["seating"][0]["count"] == 30
    for r in rows:
        assert (1 if r["staff"] else 0) + len(r["invig"]) == 2, r


def test_lab_staff_and_away_faculty_never_invigilate():
    d = demo_data()
    away = [t.id for t in d.teachers if t.short in ("Sudha", "Chetan K")]
    plan, _ = cie.generate(d, cie.TestPlan(dates=IA1, semesters=["3", "5"], exclude=away))
    lab = {t.id for t in d.teachers if t.cadre == "Lab staff"}
    for ppl in plan.people.values():
        assert not (set(ppl.invig) & lab)
        assert not (set(ppl.invig) & set(away))


def test_semesters_sharing_halls_at_overlapping_times_are_refused():
    d = demo_data()
    plan, msgs = cie.generate(d, cie.TestPlan(dates=IA1, semesters=["3", "5", "7"]))
    assert msgs and "V and VII sem use the same halls" in msgs[0]
    # VII alone on its own dates is fine and ends with a single paper on the last day
    plan, msgs = cie.generate(d, cie.TestPlan(dates=["2026-11-22", "2026-11-23", "2026-11-24"], semesters=["7"]))
    v = cie.build(d, plan)
    assert not msgs and v["counts"]["error"] == 0
    assert len({tuple(r["slot"]) for r in v["rows"] if r["date"] == "2026-11-24"}) == 1


def test_checker_catches_manual_clash():
    d = demo_data()
    plan, _ = cie.generate(d, cie.TestPlan(dates=IA1, semesters=["3"]))
    keys = list(plan.slots)
    plan.slots[keys[1]] = list(plan.slots[keys[0]])
    v = cie.build(d, plan)
    assert v["counts"]["error"] > 0


def test_usn_range_format():
    assert cie.usn_range(["3PD23CS001", "3PD23CS036"]) == "3PD23CS001-036"
    assert cie.usn_range(["3PD23CS175", "3PD24CS415"]) == "3PD23CS175-3PD24CS415"
    assert [len(x) for x in cie.split_usns(list("abcde"), 2)] == [3, 2]


@pytest.fixture(scope="module")
def c():
    client = TestClient(app)
    r = client.post("/api/login", json={"username": os.environ.get("TT_ADMIN_USER", "hod_cse"), "password": os.environ["TT_ADMIN_PASSWORD"]}, headers=H)
    assert r.status_code == 200, r.text
    return client


def test_test_api_and_exports(c):
    tid = c.post("/api/terms/demo", headers=H).json()["id"]
    r = c.post(f"/api/terms/{tid}/tests", json={"name": "1st IA Test", "dates": IA1, "semesters": ["3", "5"]}, headers=H)
    assert r.status_code == 200, r.text
    t = r.json()
    assert t["counts"]["error"] == 0 and t["rows"]
    test_id = t["test"]["id"]
    # move a paper, then change the people of a row
    paper = t["papers"][0]
    other = [0, 1] if paper["slot"] != [0, 1] else [1, 0]
    r = c.post(f"/api/tests/{test_id}/move", json={"revision": t["test"]["revision"], "paper": paper["key"], "slot": other}, headers=H)
    assert r.status_code == 200, r.text
    t = r.json()
    row = t["rows"][0]
    r = c.post(f"/api/tests/{test_id}/people", json={"revision": t["test"]["revision"], "row": row["key"], "staff": None, "invig": []}, headers=H)
    assert r.status_code == 200 and any("0 of 2 people" in i["message"] for i in r.json()["issues"])
    p = c.get(f"/api/tests/{test_id}/export.pdf")
    assert p.status_code == 200 and p.content[:5] == b"%PDF-"
    x = c.get(f"/api/tests/{test_id}/export.xlsx")
    assert x.status_code == 200
    assert any(z["id"] == test_id for z in c.get(f"/api/terms/{tid}/tests").json()["tests"])


def test_faculty_accounts_and_my_timetable(c):
    tid = c.post("/api/terms/demo", headers=H).json()["id"]
    # publish the hand-made timetable as Final so faculty can see it
    tt = c.get(f"/api/terms/{tid}/timetables").json()["timetables"][0]
    assert c.patch(f"/api/timetables/{tt['id']}", json={"revision": tt["revision"], "status": "final"}, headers=H).status_code == 200
    c.post(f"/api/terms/{tid}/tests", json={"name": "1st IA Test", "dates": IA1, "semesters": ["3", "5"]}, headers=H)
    r = c.post(f"/api/terms/{tid}/faculty-accounts", json={"password": "Faculty@123"}, headers=H)
    assert r.status_code == 200, r.text
    made = {x["name"]: x["username"] for x in r.json()["created"]}
    assert len(made) >= 50
    again = c.post(f"/api/terms/{tid}/faculty-accounts", json={"password": "Faculty@123"}, headers=H).json()
    assert again["created"] == []

    f = TestClient(app)
    uname = next(u for n, u in made.items() if "Rameshwari" in n)
    lr = f.post("/api/login", json={"username": uname, "password": "Faculty@123"}, headers=H).json()
    assert lr["role"] == "faculty" and lr["must_change"] is True
    my = f.get("/api/my").json()
    assert "Rameshwari" in my["teacher"]["name"] and my["flats"] and my["duties"]
    # nothing else is open to a faculty account
    assert f.get("/api/terms").status_code == 403
    assert f.get(f"/api/terms/{tid}").status_code == 403
    assert f.post("/api/me/password", json={"old": "Faculty@123", "new": "Mine@2026x"}, headers=H).status_code == 200
    assert f.get("/api/me").json()["must_change"] is False
