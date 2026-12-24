"""Analysis: free rooms on a date, what every class does in an hour, subject allotment, fair hours."""
import datetime as dt
import io
import uuid
from collections import Counter

import pytest
from openpyxl import load_workbook

from app import analysis, cie
from app import leave as L
from app.checker import check_flats, entries_to_flats
from app.models import Allotment, Entry, Section, Settings, Subject, Teacher, Room, TermData, Weights
from app.solver import solve
from conftest import small_data
from test_leave import H, build_env
from test_substitute import engine

TAG = uuid.uuid4().hex[:5]


@pytest.fixture(scope="module")
def env():
    return build_env(TAG)


def rep(env):
    tts = env["su"].get(f"/api/terms/{env['term']}/timetables").json()["timetables"]
    r = env["vwr"] if "vwr" in env else env["su"]
    x = r.get(f"/api/timetables/{tts[0]['id']}/analysis")
    assert x.status_code == 200, x.text
    return tts[0]["id"], x.json()


def test_every_class_appears_in_its_hour(env):
    _, r = rep(env)
    eng = engine(env)
    want = Counter((f.day, q, s) for f in eng.flats for q in f.periods() for s in f.sections)
    got = Counter((c["day"], q, s) for c in r["cells"] for q in range(c["period"], c["period"] + c["duration"]) for s in c["sections"])
    assert want == got
    for d in r["by_day"]:
        for p in d["periods"]:
            busy = {s for (dd, q, s) in want if dd == d["day"] and q == p["period"]}
            assert p["sections"] == len(busy) and len(p["free_sections"]) == len(r["sections"]) - len(busy)


def test_subject_hours_match_the_allotment(env):
    _, r = rep(env)
    by = {(s["code"], y["section"]): y for s in r["subjects"] for y in s["rows"]}
    assert by[("S1", "3A")]["need"] == by[("S1", "3A")]["placed"] == 4
    assert by[("LX", "3B")]["need"] == by[("LX", "3B")]["placed"] == 2 and by[("LX", "3B")]["kind"] == "Lab"
    assert by[("EL", "3A")]["placed"] == 2
    assert all(y["state"] == "ok" for y in by.values())
    fair = {t["id"]: t for t in r["fairness"]}
    assert fair["T1"]["load"] == 8 and sum(fair["T1"]["counts"]) == 8 and fair["T1"]["subjects"] == ["S1"]


def test_missing_hours_are_reported():
    d = small_data()
    r = analysis.subject_analysis(d, [])
    assert all(y["placed"] == 0 and y["state"] == "short" for s in r for y in s["rows"])
    assert analysis.report(TermData(), [])["cells"] == []


def test_free_rooms_against_the_timetable_exams_and_holidays(env):
    eng = engine(env)
    d = dt.date.today() + dt.timedelta(days=7)
    while d.weekday() != 0:
        d += dt.timedelta(days=1)
    for q, (a, b) in enumerate(eng.spans):
        r = env["su"].get(f"/api/terms/{env['term']}/free-rooms?date={d}&start={a // 60:02d}:{a % 60:02d}&end={b // 60:02d}:{b % 60:02d}").json()
        used = {x for f in eng.flats if f.day == 0 and q in f.periods() for x in f.rooms}
        assert {x["id"] for x in r["rooms"] if not x["free"]} == used
    bad = env["su"].get(f"/api/terms/{env['term']}/free-rooms?date={d}&start=12:00&end=11:00")
    assert bad.status_code == 400
    # an examination takes its halls and suspends the classes of its semesters
    data = env["data"].model_copy(deep=True)
    for s in data.sections:
        s.semester = "3"
    plan, msgs = cie.generate(data, cie.TestPlan(dates=[d.isoformat(), (d + dt.timedelta(days=1)).isoformat()], semesters=["3"], times={"3": [{"start": "09:00", "end": "16:00"}]}))
    from app.substitute import Engine
    e2 = Engine(data, eng.flats, [{"name": "IA", "plan": plan, "view": cie.build(data, plan)}])
    if not msgs:
        r = analysis.free_rooms(e2, d, 9 * 60, 16 * 60)
        halls = {x for row in cie.build(data, plan)["rows"] if row["date"] == d.isoformat() for x in row["rooms"]}
        assert {x["id"] for x in r["rooms"] if not x["free"]} == halls
    assert all(x["free"] for x in analysis.free_rooms(e2, d, 0, 1439, "Holiday")["rooms"])


def one_teacher(weight: int) -> TermData:
    """Three teachers and one section each: nothing but the goal decides who gets which hour."""
    st = Settings(days=["Mon", "Tue", "Wed", "Thu", "Fri"], weights=Weights(hour_spread=weight))
    return TermData(settings=st, rooms=[Room(id="H", name="H", capacity=70)], sections=[Section(id="A", name="3A", strength=60)],
                    teachers=[Teacher(id=f"T{i}", name=f"T{i}", short=f"T{i}") for i in range(1, 4)],
                    subjects=[Subject(id=f"S{i}", code=f"S{i}", short=f"S{i}", L=5) for i in range(1, 4)],
                    allotments=[Allotment(id=f"a{i}", section="A", subject=f"S{i}", teachers=[f"T{i}"], sessions=5) for i in range(1, 4)])


def test_solver_shares_the_hours():
    d = one_teacher(3)
    res = solve(d, time_limit=8)
    flats, _ = entries_to_flats(d, res.entries)
    rows = analysis.hour_fairness(d, flats)
    assert all(r["peak"] <= 3 and r["hours_used"] >= 2 for r in rows), rows
    assert not analysis.same_hour_teachers(d, flats)


def test_checker_warns_when_a_teacher_always_gets_the_same_hour():
    d = one_teacher(0)
    es = [Entry(key=f"al:a{i}", day=day, period=i - 1, rooms=["H"]) for i in range(1, 4) for day in range(5)]
    flats, _ = entries_to_flats(d, es)
    hit = [i for i in check_flats(d, flats, entries=es) if i.code == "same_hour"]
    assert len(hit) == 3 and all(i.severity == "warning" for i in hit)


def test_workbook_opens_and_has_every_sheet(env):
    ttid, _ = rep(env)
    x = env["su"].get(f"/api/timetables/{ttid}/analysis.xlsx")
    assert x.status_code == 200
    assert load_workbook(io.BytesIO(x.content)).sheetnames == ["Hour-wise", "Class-wise", "Day-wise", "Subjects", "Fair hours"]


def test_faculty_accounts_do_not_open_the_department_analysis(env):
    ttid, _ = rep(env)
    assert env["t1"].get(f"/api/timetables/{ttid}/analysis").status_code == 403
