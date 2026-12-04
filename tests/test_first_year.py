"""I sem (first year) sections scheduled with II-IV year in one clash-free timetable."""
from app.checker import check_data, entries_to_flats, check_flats, raw_to_flats
from app.demo import demo_data, demo_raw_rows
from app.models import Settings
from app.solver import solve


def test_first_year_data_is_clean_and_other_departments_are_a_note():
    d = demo_data()
    fy = [s for s in d.sections if s.semester == "1"]
    assert [s.name for s in fy] == ["1A", "1B", "1C", "1D", "1E"]
    issues = check_data(d)
    assert not [i for i in issues if i.severity == "error"]
    assert sum(1 for i in issues if i.code == "other_dept") == 5
    assert not [i for i in issues if i.code == "no_teacher" and i.section in {s.id for s in fy}]
    # only CSE staff are named on first-year classes
    cse = {t.id for t in d.teachers if t.department == "CSE"}
    fy_ids = {s.id for s in fy}
    named = {t for a in d.allotments if a.section in fy_ids for t in a.teachers}
    named |= {t for l in d.labs if l.section in fy_ids for t in l.teachers}
    assert named and named <= cse


def test_handmade_first_year_draft_shows_the_real_clash():
    d = demo_data()
    flats, _ = raw_to_flats(d, demo_raw_rows(d))
    msgs = [i.message for i in check_flats(d, flats) if i.code == "teacher_clash"]
    assert any("Shivani" in m and "1C" in m and "5D" in m for m in msgs)


def test_generate_all_years_without_clashes_or_first_year_halls_misused():
    d = demo_data()
    r = solve(d, time_limit=90)
    assert r.status in ("optimal", "feasible") and not r.unplaced
    flats, _ = entries_to_flats(d, r.entries)
    assert not [i for i in check_flats(d, flats) if i.severity == "error"]
    fb = {x.id for x in d.rooms if not x.common}
    sem = {s.id: s.semester for s in d.sections}
    assert not [f for f in flats if set(f.rooms) & fb and any(sem[s] != "1" for s in f.sections)]
    assert any(set(f.rooms) & fb for f in flats)


def test_first_year_signatures():
    st = Settings()
    assert st.signatures_for("1") == ["Vice Principal (Academics)", "Principal"]
    assert st.signatures_for("3") == st.signatures


def test_outside_duties_block_teachers_and_show_real_clashes():
    d = demo_data()
    assert len(d.duties) == 28 and not [i for i in check_data(d) if i.severity == "error"]
    flats, _ = raw_to_flats(d, demo_raw_rows(d))
    msgs = [i.message for i in check_flats(d, flats) if i.code == "teacher_clash"]
    # the department's hand-made timetable against the Vice Principal's first-year timetable
    assert any("Sushmita" in m and "I sem K" in m for m in msgs)
    assert any("Priyanka N" in m and "I sem H" in m for m in msgs)
    # duties appear on the teacher's own timetable and in the workload
    from app.checker import summarize
    pooja = next(t.id for t in d.teachers if t.short == "Pooja B")
    row = next(t for t in summarize(d, flats)["teachers"] if t["id"] == pooja)
    assert row["outside"] == 7


def test_generated_timetable_never_uses_a_duty_hour():
    d = demo_data()
    r = solve(d, time_limit=90)
    flats, _ = entries_to_flats(d, r.entries)
    taken = {}
    for f in flats:
        for t in f.teachers:
            for q in f.periods():
                taken.setdefault((t, f.day, q), []).append(f.src)
    assert not [k for k, v in taken.items() if len(v) > 1]
    assert sum(1 for f in flats if f.src == "duty") == sum(len(x.slots) for x in d.duties)


def test_duties_survive_excel_round_trip():
    from app.excel_io import export_data, import_data
    d = demo_data()
    d2 = import_data(d, export_data(d))
    assert [x.model_dump(exclude={"id"}) for x in d2.duties] == [x.model_dump(exclude={"id"}) for x in d.duties]
