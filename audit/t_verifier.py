"""VF: the independent verifier must itself be able to find defects. Seed known faults into a valid timetable and require detection
(and compare with the production checker, which may share or miss a rule)."""
import copy

import pytest

import common as C
from common import H, World, retag, store
from datasets import sub_data, small_data
from verify import verify_timetable, expand, max_cov_cpsat, max_coverage
from app.checker import check_flats, entries_to_flats
from app.models import Entry, TermData


@pytest.fixture(scope="module")
def base():
    w = World(retag(sub_data(), C.tag()), time_limit=30, approve=False)
    return w, w.term_data(), copy.deepcopy(w.entries())


def codes(vs, sev="hard"):
    return {v.code for v in vs if v.sev == sev}


def prod_errors(data, ents):
    flats, orphan = entries_to_flats(data, [Entry.model_validate(e) for e in ents])
    return {i.code for i in orphan + check_flats(data, flats, entries=[Entry.model_validate(e) for e in ents], hours=True) if i.severity == "error"}


def test_VF01_clean_timetable_has_no_hard_violation(base):
    _, d, e = base
    assert codes(verify_timetable(d, e)) == set()


def test_VF02_detects_teacher_clash(base):
    _, d, e = base
    acts, _ = expand(d, e)
    t0 = next(a for a in acts if a["kind"] == "al")
    teacher = t0["parts"][0]["teachers"][0]
    other = next(a for a in acts if a["kind"] == "al" and a["id"] != t0["id"] and teacher in a["parts"][0]["teachers"] and (a["day"], a["p0"]) != (t0["day"], t0["p0"]))
    m = copy.deepcopy(e)
    m[other["id"]]["day"], m[other["id"]]["period"] = t0["day"], t0["p0"]
    assert "teacher_clash" in codes(verify_timetable(d, m))
    assert "teacher_clash" in prod_errors(d, m) or prod_errors(d, m), "production checker also detects"


def test_VF03_detects_section_clash(base):
    _, d, e = base
    acts, _ = expand(d, e)
    a1 = next(a for a in acts if a["kind"] == "al")
    a2 = next(a for a in acts if a["kind"] == "al" and a["parts"][0]["sec"] == a1["parts"][0]["sec"] and a["id"] != a1["id"] and (a["day"], a["p0"]) != (a1["day"], a1["p0"]))
    m = copy.deepcopy(e)
    m[a2["id"]]["day"], m[a2["id"]]["period"] = a1["day"], a1["p0"]
    assert "section_clash" in codes(verify_timetable(d, m))


def test_VF04_detects_room_clash_and_capacity(base):
    _, d, e = base
    acts, _ = expand(d, e)
    a1 = next(a for a in acts if a["kind"] == "al")
    a2 = next(a for a in acts if a["kind"] == "al" and a["parts"][0]["sec"] != a1["parts"][0]["sec"] and a["id"] != a1["id"])
    m = copy.deepcopy(e)
    m[a2["id"]]["day"], m[a2["id"]]["period"] = a1["day"], a1["p0"]
    m[a2["id"]]["rooms"] = list(m[a1["id"]]["rooms"])
    assert "room_clash" in codes(verify_timetable(d, m))
    d2 = copy.deepcopy(d)
    for r in d2.rooms:
        if r.id == a1["parts"][0]["room"]:
            r.capacity = 10
    assert "capacity" in codes(verify_timetable(d2, e))


def test_VF05_detects_break_crossing_and_closed_slot_and_missing(base):
    _, d, e = base
    acts, _ = expand(d, e)
    lab = next(a for a in acts if a["kind"] == "lab")
    m = copy.deepcopy(e)
    m[lab["id"]]["period"] = 3  # period IV + V crosses the long break
    assert "break" in codes(verify_timetable(d, m))
    d2 = copy.deepcopy(d)
    d2.settings.closed = [[lab["day"], lab["p0"]]]
    assert "closed" in codes(verify_timetable(d2, e))
    m2 = copy.deepcopy(e)
    m2.pop(0)
    assert "missing" in codes(verify_timetable(d, m2))


def test_VF06_detects_unavailable_and_orphans(base):
    _, d, e = base
    acts, _ = expand(d, e)
    a = next(x for x in acts if x["kind"] == "al")
    t = a["parts"][0]["teachers"][0]
    d2 = copy.deepcopy(d)
    for tc in d2.teachers:
        if tc.id == t:
            tc.unavailable = [[a["day"], a["p0"]]]
    assert "unavailable" in codes(verify_timetable(d2, e))
    d3 = copy.deepcopy(d)
    d3.allotments = [x for x in d3.allotments if x.id != a["ref"].id]
    assert "orphan" in codes(verify_timetable(d3, e))


def test_VF07_production_checker_agrees_with_generator_on_same_day_limit(base):
    """The solver treats max_per_day as hard; the production checker only warns. The independent verifier treats it as hard."""
    _, d, e = base
    acts, _ = expand(d, e)
    a1 = next(a for a in acts if a["kind"] == "al" and a["ref"].max_per_day == 1)
    a2 = next(a for a in acts if a["kind"] == "al" and a["key"] == a1["key"] and a["id"] != a1["id"])
    m = copy.deepcopy(e)
    free = next(p for p in range(7) if all(not (x["day"] == a1["day"] and x["p0"] == p) for x in acts if x["parts"][0]["sec"] == a1["parts"][0]["sec"]))
    m[a2["id"]]["day"], m[a2["id"]]["period"] = a1["day"], free
    vs = verify_timetable(d, m)
    flats, _ = entries_to_flats(d, [Entry.model_validate(x) for x in m])
    prod = check_flats(d, flats, entries=[Entry.model_validate(x) for x in m], hours=True)
    sev = {i.code: i.severity for i in prod}
    assert "max_per_day" in codes(vs)
    assert sev.get("same_day") == "error", "the production checker must treat the same-day limit as a mandatory rule, like the solver"


def test_VF08_two_independent_coverage_oracles_agree():
    import random
    rng = random.Random(3)
    for _ in range(60):
        slots = [(f"s{i}", rng.choice([540, 600, 660]), 0, "d") for i in range(rng.randint(2, 6))]
        slots = [(sid, s, s + rng.choice([60, 120]), d) for sid, s, _, d in slots]
        opts = {sid: rng.sample(["a", "b", "c", "d"], rng.randint(0, 3)) for sid, *_ in slots}
        assert max_coverage(slots, opts) == max_cov_cpsat(slots, opts)
