from collections import Counter

from app.checker import check_data, check_flats, entries_to_flats, raw_to_flats
from app.expand import build_units, rotation
from app.models import Allotment, Entry, RawRow, Room, Section
from app.solver import solve

from conftest import small_data


def errors(data, entries):
    flats, orphan = entries_to_flats(data, entries)
    issues = orphan + check_flats(data, flats, entries=entries)
    return [i for i in issues if i.severity == "error"], flats


def test_rotation_every_batch_every_item_once():
    for items in range(1, 5):
        for batches in range(1, 5):
            n = max(items, batches)
            seen = Counter()
            for j in range(n):
                pairs = rotation(items, batches, j)
                assert len({i for _, i in pairs}) == len(pairs)  # no item twice in a block
                assert len({b for b, _ in pairs}) == len(pairs)
                seen.update(pairs)
            for b in range(batches):
                for i in range(items):
                    assert seen[(b, i)] == 1


def test_data_check_clean(data):
    errs = [i for i in check_data(data) if i.severity == "error"]
    assert errs == []


def test_generate_has_no_errors(data):
    res = solve(data, time_limit=20)
    assert res.status in ("optimal", "feasible"), res.messages
    errs, flats = errors(data, res.entries)
    assert errs == [], [e.message for e in errs]
    # every batch does both labs exactly once
    per = Counter((f.sections[0], f.batch, f.subject) for f in flats if f.batch is not None)
    for sec in ("A", "B"):
        for b in (0, 1):
            assert per[(sec, b, "LX")] == 1 and per[(sec, b, "LY")] == 1
    # every placed class has rooms
    assert all(r for f in flats for r in f.rooms)


def test_checker_finds_teacher_and_room_clash(data):
    res = solve(data, time_limit=20)
    entries = list(res.entries)
    a1 = next(e for e in entries if e.key == "al:a1")
    i3 = next(i for i, e in enumerate(entries) if e.key == "al:a3")
    entries[i3] = entries[i3].model_copy(update={"day": a1.day, "period": a1.period, "rooms": a1.rooms})
    errs, _ = errors(data, entries)
    codes = {e.code for e in errs}
    assert "teacher_clash" in codes
    assert "room_clash" in codes


def test_checker_finds_non_rotating_batches(data):
    res = solve(data, time_limit=20)
    entries = list(res.entries)
    # make block #1 a copy of block #0 -> batches do the same lab twice
    b0 = next(e for e in entries if e.key == "lab:A|A#0")
    i1 = next(i for i, e in enumerate(entries) if e.key == "lab:A|A#1")
    entries[i1] = entries[i1].model_copy(update={"key": "lab:A|A#0"})
    flats, _ = entries_to_flats(data, entries)
    issues = check_flats(data, flats, entries=entries)
    msgs = " ".join(i.message for i in issues if i.code in ("hours", "not_placed", "extra"))
    assert "rotate" in msgs or "not placed" in msgs


def test_hall_pool_never_double_books():
    d = small_data(
        rooms=[
            Room(id="H1", name="H1", type="lecture", capacity=70),
            Room(id="L1", name="L1", type="lab", capacity=35),
            Room(id="L2", name="L2", type="lab", capacity=35),
            Room(id="H2", name="H2", type="lecture", capacity=70),
        ]
    )
    res = solve(d, time_limit=20)
    errs, _ = errors(d, res.entries)
    assert res.status in ("optimal", "feasible")
    assert errs == []


def test_capacity_thresholds():
    # one big hall, one small hall; the 100-student section must always get the big one
    d = small_data(
        rooms=[
            Room(id="H1", name="Big", type="lecture", capacity=120),
            Room(id="H2", name="Small", type="lecture", capacity=60),
            Room(id="L1", name="L1", type="lab", capacity=60),
            Room(id="L2", name="L2", type="lab", capacity=60),
        ],
        sections=[
            Section(id="A", name="3A", strength=100, batches=2),
            Section(id="B", name="3B", strength=60, batches=2),
        ],
    )
    # the elective (160 students over 2 halls = 80 each) cannot fit a 60-seat hall
    assert any(i.code == "no_room" for i in check_data(d))
    d.combined = []
    assert [i for i in check_data(d) if i.severity == "error"] == []
    res = solve(d, time_limit=20)
    errs, flats = errors(d, res.entries)
    assert errs == [], [e.message for e in errs]
    for f in flats:
        if f.sections == ["A"] and f.batch is None:
            assert f.rooms == ["H1"]


def test_impossible_gives_partial_with_unplaced():
    d = small_data()
    d.teachers[0].unavailable = [[day, p] for day in range(5) for p in range(7) if not (day == 0 and p == 0)]
    res = solve(d, time_limit=15)
    assert res.status == "partial"
    assert res.unplaced
    errs, _ = errors(d, res.entries)
    # only "missing class" errors, never a clash
    assert all(e.code in ("not_placed", "hours") for e in errs), [e.message for e in errs]


def test_repair_moves_few_classes(data):
    res = solve(data, time_limit=20)
    before = res.entries
    # re-allot: A's S2 now taught by T1 (who also teaches S1 in both sections)
    data.allotments[1] = data.allotments[1].model_copy(update={"teachers": ["T1"]})
    errs, _ = errors(data, before)
    rep = solve(data, time_limit=20, reference=before)
    assert rep.status in ("optimal", "feasible"), rep.messages
    errs2, _ = errors(data, rep.entries)
    assert errs2 == []
    old = Counter((e.key, e.day, e.period) for e in before)
    new = Counter((e.key, e.day, e.period) for e in rep.entries)
    moved = sum((old - new).values())
    # only classes involved in a clash should move; never most of the week
    assert moved <= max(len(errs) * 2, 3)


def test_locked_entries_are_kept(data):
    res = solve(data, time_limit=20)
    lock = [e.model_copy(update={"locked": True}) for e in res.entries if e.key == "al:a2"]
    res2 = solve(data, time_limit=20, locked=lock, seed=7)
    got = {(e.key, e.day, e.period) for e in res2.entries if e.key == "al:a2"}
    assert got == {(e.key, e.day, e.period) for e in lock}


def test_raw_import_checks():
    d = small_data()
    rows = [
        RawRow(row=2, section="A", day=0, period=0, duration=2, subject="sub:LX", batch=0, teachers=["T4"], rooms=["L1"]),
        RawRow(row=3, section="A", day=0, period=0, duration=2, subject="sub:LY", batch=1, teachers=["T5"], rooms=["L1"]),
        RawRow(row=4, section="B", day=0, period=0, duration=1, subject="sub:S1", teachers=["T4"], rooms=["H1"]),
    ]
    flats, _ = raw_to_flats(d, rows)
    issues = check_flats(d, flats)
    codes = {i.code for i in issues if i.severity == "error"}
    assert "room_clash" in codes  # two batches in L1
    assert "teacher_clash" in codes  # T4 in lab and lecture
    assert "hours" in codes  # most classes missing


def test_orphan_entry_reported(data):
    errs, _ = errors(data, [Entry(key="al:nope", day=0, period=0, rooms=["H1"])])
    assert any(e.code == "orphan" for e in errs)


def test_units_cover_everything(data):
    units = build_units(data)
    keys = {u.key for u in units}
    assert "al:a1" in keys and "cb:c1" in keys
    assert {"lab:A|A#0", "lab:A|A#1", "lab:B|A#0", "lab:B|A#1"} <= keys


def test_bad_reference_detected(data):
    data.allotments.append(Allotment(section="ghost", subject="S1", teachers=["T1"]))
    assert any(i.code == "bad_ref" for i in check_data(data))
