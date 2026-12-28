"""Exam squad, attenders who carry the papers, SEE, seating plans and stickers."""
import datetime as dt
import io
import uuid

import pytest
from openpyxl import load_workbook
from pypdf import PdfReader

from app import cie, seating, store
from app import leave as L
from app.models import Allotment, Room, Section, Settings, Subject, Teacher, TermData
from app.substitute import Engine
from test_leave import H, mk_user, apply

TAG = uuid.uuid4().hex[:5]


def monday(after=20):
    d = dt.date.today() + dt.timedelta(days=after)
    while d.weekday():
        d += dt.timedelta(days=1)
    return d


D = [(monday() + dt.timedelta(days=i)).isoformat() for i in range(3)]


def exam_data() -> TermData:
    return TermData(
        settings=Settings(institution="PDA College of Engineering, Kalaburagi", department="CSE"),
        rooms=[Room(id=f"H{i}", name=f"H{i}", capacity=40) for i in range(1, 5)],
        teachers=[Teacher(id=f"T{i}", name=f"Teacher {i}", short=f"T{i}{TAG}", cadre="Professor" if i > 10 else "Assistant Professor", department="CSE") for i in range(1, 13)]
        + [Teacher(id="LS", name="Lab Person", short=f"LS{TAG}", cadre="Lab staff", department="CSE")],
        sections=[Section(id="A", name="3A", semester="3", strength=60, usns=[f"3PD23CS{i:03d}" for i in range(1, 61)], test_rooms=["H1", "H2"]),
                  Section(id="B", name="3B", semester="3", strength=60, usns=[f"3PD23CS{i:03d}" for i in range(61, 121)], test_rooms=["H3", "H4"])],
        subjects=[Subject(id=f"S{i}", code=f"22CS3{i}", short=f"SUB{i}", name=f"Subject {i}", L=3) for i in range(1, 5)],
        allotments=[Allotment(id=f"{s}{i}", section=s, subject=f"S{i}", teachers=[f"T{i + (4 if s == 'B' else 0)}"], sessions=3) for s in "AB" for i in range(1, 5)])


@pytest.fixture(scope="module")
def env():
    su = mk_user(f"exsu_{TAG}", "superadmin")
    vw = mk_user(f"exvw_{TAG}", "viewer")
    tid = store.create_term(f"Exam {TAG}", exam_data().model_dump())
    f1 = mk_user(f"ext1_{TAG}", "faculty", teacher=f"T1{TAG}")
    return dict(su=su, vw=vw, tid=tid, f1=f1)


def make(env, **kw):
    r = env["su"].post(f"/api/terms/{env['tid']}/tests", json={"name": "IA 1", "dates": D[:2], "semesters": ["3"], "squad_size": 2, **kw}, headers=H)
    assert r.status_code == 200, r.text
    return r.json()


def rev(v):
    return v["test"]["revision"]


def test_squad_is_filled_fairly_and_never_has_a_hall_duty(env):
    v = make(env)
    assert len(v["squad"]) == 4 and all(len(b["members"]) == 2 for b in v["squad"])
    assert v["counts"]["error"] == 0
    for b in v["squad"]:
        a, e = cie._minutes(b["start"]), cie._minutes(b["end"])
        busy = {t for r in v["rows"] if r["date"] == b["date"] and cie._minutes(r["start"]) < e and a < cie._minutes(r["end"]) for t in [r["staff"], *r["invig"]]}
        assert not busy & set(b["members"]) and "LS" not in b["members"]
    n = {}
    for b in v["squad"]:
        for t in b["members"]:
            n[t] = n.get(t, 0) + 1
    assert max(n.values()) <= 2
    d = next(x for x in v["duties"] if x["teacher"] == v["squad"][0]["members"][0])
    assert any(i["role"] == "Squad member" for i in d["items"])


def test_duties_of_a_day_are_listed_from_morning_to_evening(env):
    """02:30 PM comes after 11:30 AM (as text it would come first)."""
    v = make(env, name="IA order")
    clock = lambda x: (x["date"], dt.datetime.strptime(x["time_text"][:8], "%I:%M %p").time())
    lists = [d["items"] for d in v["duties"]] + [env["f1"].get("/api/my").json()["duties"]]
    assert any(len({x["time_text"] for x in xs if x["date"] == D[0]}) > 1 for xs in lists), "nobody has two duties on one day"
    for xs in lists:
        assert xs == sorted(xs, key=clock)


def test_squad_can_be_changed_but_only_to_free_people(env):
    v = make(env)
    b = v["squad"][0]
    tid = v["test"]["id"]
    free = env["su"].get(f"/api/tests/{tid}/squad-free", params={"key": b["key"]}).json()["free"]
    hall = next(r["staff"] or r["invig"][0] for r in v["rows"] if r["date"] == b["date"] and r["start"] == b["start"])
    assert hall not in free
    r = env["su"].post(f"/api/tests/{tid}/squad", json={"revision": rev(v), "key": b["key"], "members": [hall]}, headers=H)
    assert r.status_code == 409 and "not free" in r.json()["detail"]
    r = env["su"].post(f"/api/tests/{tid}/squad", json={"revision": rev(v), "key": b["key"], "members": free[-2:]}, headers=H)
    assert r.status_code == 200 and r.json()["squad"][0]["members"] == free[-2:]
    old = env["su"].post(f"/api/tests/{tid}/squad", json={"revision": rev(v), "key": b["key"], "members": free[:1]}, headers=H)
    assert old.status_code == 409
    assert env["vw"].post(f"/api/tests/{tid}/squad", json={"revision": 9, "key": b["key"], "members": []}, headers=H).status_code == 403


def test_moving_a_paper_keeps_the_squad_consistent(env):
    v = make(env)
    p = v["papers"][0]
    r = env["su"].post(f"/api/tests/{v['test']['id']}/move", json={"revision": rev(v), "paper": p["key"], "slot": [1 - p["slot"][0], p["slot"][1]]}, headers=H).json()
    assert not any("squad" in i["message"] and i["severity"] == "error" for i in r["issues"])


def test_squad_member_on_leave_gets_a_replacement_slot():
    data = exam_data()
    plan, _ = cie.generate(data, cie.TestPlan(dates=D[:2], semesters=["3"], squad_size=2))
    view = cie.build(data, plan)
    eng = Engine(data, [], [{"name": "IA 1", "plan": plan, "view": view}])
    t = view["squad"][0]["members"][0]
    sl = [s for s in eng.slots(t, [dt.date.fromisoformat(D[0])]) if "Squad" in s.label]
    assert len(sl) >= 1 and sl[0].kind == "exam"
    from app.substitute import Taken
    c = [x["id"] for x in eng.candidates(sl[0], t, {}, Taken())]
    assert not set(c) & set(view["squad"][0]["members"])
    assert not eng.suspended(D[0], sl[0].start, sl[0].end, frozenset(["5"]))


def test_attenders_are_shared_out_and_shown_to_the_faculty(env):
    v = make(env)
    tid = v["test"]["id"]
    att = [{"id": "a1", "name": "Shivappa", "phone": "98450 11111"}, {"id": "a2", "name": "Ramesh", "phone": ""}]
    r = env["su"].put(f"/api/tests/{tid}/attenders", json={"revision": rev(v), "attenders": att}, headers=H)
    assert r.status_code == 200, r.text
    v = r.json()
    assert v["attend"] and all(x["attender"] for x in v["attend"])
    n = [sum(1 for x in v["attend"] if x["attender"] == a) for a in ("a1", "a2")]
    assert abs(n[0] - n[1]) <= 1
    one = v["attend"][0]
    other = "a2" if one["attender"] == "a1" else "a1"
    v = env["su"].post(f"/api/tests/{tid}/attend", json={"revision": rev(v), "key": one["key"], "attender": other}, headers=H).json()
    assert next(x for x in v["attend"] if x["key"] == one["key"])["attender"] == other
    my = env["f1"].get("/api/my").json()["duties"]
    mine = [d for d in my if d["rooms"]]
    assert mine and all(d["attenders"] and d["attenders"][0]["name"] in ("Shivappa", "Ramesh") for d in mine if d["test"] == "IA 1" and d["attenders"])
    assert any(d["attenders"] for d in mine)
    # the next examination starts with the same people
    assert [a["name"] for a in make(env, name="IA 2", dates=D[2:])["plan"]["attenders"]] == ["Shivappa", "Ramesh"]
    # a removed attender leaves no hall behind
    v = env["su"].get(f"/api/tests/{tid}").json()
    v = env["su"].put(f"/api/tests/{tid}/attenders", json={"revision": rev(v), "attenders": att[:1]}, headers=H).json()
    assert {x["attender"] for x in v["attend"]} == {"a1"}
    twice = env["su"].put(f"/api/tests/{tid}/attenders", json={"revision": rev(v), "attenders": [att[0], {**att[0], "id": "a9"}]}, headers=H)
    assert twice.status_code == 400
    for kind in ("squad", "attenders"):
        pdf = env["vw"].get(f"/api/tests/{tid}/duty.pdf?kind={kind}")
        assert pdf.status_code == 200
        text = "".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf.content)).pages)
        assert ("Shivappa" if kind == "attenders" else v["squad"][0]["names"][0]) in text
    names = load_workbook(io.BytesIO(env["vw"].get(f"/api/tests/{tid}/export.xlsx").content)).sheetnames
    assert {"Squad", "Attenders", "Duties"} <= set(names)
    r = env["su"].post(f"/api/tests/{tid}/notify", headers=H)
    assert r.status_code == 200 and r.json()["told"] == 1 and len(r.json()["no_login"]) >= 5
    note = L.list_notifications(store.get_user(f"ext1_{TAG}")["id"])
    assert any("Shivappa" in x["body"] for x in note[next(k for k in note if isinstance(note[k], list))])


def test_see_has_no_subject_teacher_in_the_hall(env):
    v = make(env, kind="SEE", max_per_day=1, dates=[(monday(40) + dt.timedelta(days=i)).isoformat() for i in range(4)])
    assert {r["start"] for r in v["rows"]} <= {"09:30", "14:00"} and all(r["end"] in ("12:30", "17:00") for r in v["rows"])
    by = {(r["section"], r["date"]) for r in v["rows"]}
    assert len(by) == len(v["rows"]) == 8
    for r in v["rows"]:
        assert r["staff"] is None and len(r["invig"]) == 2 and not set(r["invig_names"]) & set(r["subject_teachers"])
    assert v["counts"]["error"] == 0


def test_an_old_plan_without_squad_opens_unchanged():
    data = exam_data()
    plan, _ = cie.generate(data, cie.TestPlan(dates=D[:2], semesters=["3"]))
    raw = plan.model_dump()
    for k in ("squad", "squad_size", "attenders", "attend", "kind"):
        raw.pop(k)
    v = cie.build(data, cie.TestPlan.model_validate(raw))
    assert v["squad"] == [] and v["counts"] == {"error": 0, "warning": 0}


# ---------------------------------------------------------------- USNs, seats, stickers


@pytest.mark.parametrize("text,n,last", [
    ("3PD23CS001-065", 65, "3PD23CS065"), ("3pd23cs001 to 3pd23cs010, 3PD24CS400", 11, "3PD24CS400"), ("3PD23CS098 – 102", 5, "3PD23CS102"), ("3PD23CS001\n3PD23CS002;3PD23CS003", 3, "3PD23CS003"), ("", 0, None)])
def test_usn_ranges(text, n, last):
    got = seating.parse_usns(text)
    assert len(got) == n and (got[-1] if got else None) == last


@pytest.mark.parametrize("bad", ["3PD23CS010-005", "3PD23CS001-3PD24CS010", "3PD23CS001,3PD23CS001", "3PD23CS001-9999999", "3PD23CS-", "<b>x</b>", "3PD0001-5000"])
def test_bad_usns_are_refused(bad):
    with pytest.raises(seating.SeatingError):
        seating.parse_usns(bad)


def plan(**kw):
    base = dict(title="IA 1", groups=[{"name": "3A", "subject": "DS", "usns": "3PD23CS001-060"}, {"name": "5A", "subject": "OS", "usns": "3PD22CS001-058"}],
                halls=[{"name": "H1", "rows": 7, "cols": 6}, {"name": "H2", "rows": 7, "cols": 6}, {"name": "H3", "rows": 7, "cols": 6}])
    return seating.SeatPlan(**{**base, **kw})


@pytest.mark.parametrize("mixed", [True, False])
def test_everybody_gets_one_seat(mixed):
    p = plan(mixed=mixed)
    r = seating.seat(p)
    st = [s for x in r["halls"] for s in x["students"]]
    assert sorted(s["usn"] for s in st) == sorted(seating.parse_usns("3PD23CS001-060,3PD22CS001-058"))
    assert [s["no"] for s in st] == list(range(1, 119))
    for x in r["halls"]:
        assert sum(s["count"] for s in x["summary"]) == x["count"] <= 42
        for g in range(2):  # USNs run in order
            u = [s["usn"] for s in x["students"] if s["g"] == g]
            assert u == sorted(u)
        if mixed:
            for row in x["grid"]:
                assert all(not (a and b and a["g"] == b["g"]) for a, b in zip(row, row[1:]))


def test_full_halls_and_too_few_seats():
    p = plan(groups=[{"name": "3A", "usns": "3PD23CS001-042"}], halls=[{"name": "H1", "rows": 7, "cols": 6}])
    assert seating.seat(p)["halls"][0]["count"] == 42
    p = plan(groups=[{"name": "3A", "usns": "3PD23CS001-043"}], halls=[{"name": "H1", "rows": 7, "cols": 6}])
    with pytest.raises(seating.SeatingError, match="1 seats are missing"):
        seating.seat(p)
    # one class but room to spare: every second column stays empty
    p = plan(groups=[{"name": "3A", "usns": "3PD23CS001-040"}, {"name": "3B", "usns": "3PD23CS061-062"}])
    r = seating.seat(p)
    assert r["beside"] == 0 and r["total"] == 42
    with pytest.raises(seating.SeatingError, match="is in 3A and in 3B"):
        seating.seat(plan(groups=[{"name": "3A", "usns": "3PD23CS001-005"}, {"name": "3B", "usns": "3PD23CS005"}]))


def test_numbers_can_start_again_in_every_hall():
    r = seating.seat(plan(numbering="hall"))
    assert all([s["no"] for s in x["students"]] == list(range(1, x["count"] + 1)) for x in r["halls"])


@pytest.mark.parametrize("layout,per", [("24", 24), ("14", 14), ("40", 40)])
def test_every_student_has_one_sticker(layout, per):
    pdf = PdfReader(io.BytesIO(seating.stickers_pdf(exam_data(), plan(), layout)))
    text = "\n".join(p.extract_text() for p in pdf.pages)
    assert len(pdf.pages) == -(-118 // per)
    for u in seating.parse_usns("3PD23CS001-060,3PD22CS001-058"):
        assert text.count(u) == 1, u


def test_seating_through_the_api(env):
    body = plan(kind="SEE", date=D[0], session="9:30 AM").model_dump()
    r = env["su"].post(f"/api/terms/{env['tid']}/seatings", json=body, headers=H)
    assert r.status_code == 200, r.text
    s = r.json()
    assert env["vw"].post(f"/api/terms/{env['tid']}/seatings", json=body, headers=H).status_code == 403
    assert env["f1"].get(f"/api/seatings/{s['id']}").status_code == 403
    for f in ("stickers.pdf", "stickers.pdf?hall=H2&layout=14", "charts.pdf", "list.xlsx"):
        assert env["vw"].get(f"/api/seatings/{s['id']}/{f}").status_code == 200, f
    assert env["vw"].get(f"/api/seatings/{s['id']}/stickers.pdf?hall=none").status_code == 400
    ws = load_workbook(io.BytesIO(env["vw"].get(f"/api/seatings/{s['id']}/list.xlsx").content)).active
    assert ws.max_row == 119
    body["groups"][0]["usns"] = "3PD23CS001-500"
    bad = env["su"].put(f"/api/seatings/{s['id']}?revision={s['revision']}", json=body, headers=H)
    assert bad.status_code == 400 and "seats are missing" in bad.json()["detail"]
    body["groups"][0]["usns"] = "3PD23CS001-010"
    assert env["su"].put(f"/api/seatings/{s['id']}?revision={s['revision']}", json=body, headers=H).json()["result"]["total"] == 68
    assert env["su"].put(f"/api/seatings/{s['id']}?revision={s['revision']}", json=body, headers=H).status_code == 409
    assert len(env["vw"].get(f"/api/terms/{env['tid']}/seatings").json()) == 1
    assert env["su"].delete(f"/api/seatings/{s['id']}", headers=H).status_code == 200
    assert env["su"].get(f"/api/seatings/{s['id']}").status_code == 404


def test_mixing_never_loses_or_repeats_anyone():
    import random
    rnd = random.Random(5)
    for _ in range(150):
        gs = [{"name": f"C{i}", "usns": f"3PD2{i}CS001-{rnd.randint(1, 70):03d}"} for i in range(rnd.randint(1, 5))]
        n = sum(len(seating.parse_usns(g["usns"])) for g in gs)
        hs, cap = [], 0
        while cap < n:
            hs.append({"name": f"H{len(hs)}", "rows": rnd.randint(2, 9), "cols": rnd.randint(1, 8)})
            cap += hs[-1]["rows"] * hs[-1]["cols"]
        r = seating.seat(plan(groups=gs, halls=hs))
        got = [s["usn"] for x in r["halls"] for s in x["students"]]
        assert len(got) == len(set(got)) == n
        big = max(len(seating.parse_usns(g["usns"])) for g in gs)
        if cap >= 2 * n and len(gs) > 1:
            assert r["beside"] == 0
        assert big <= n
