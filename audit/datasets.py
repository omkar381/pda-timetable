"""Synthetic datasets for the audit (proposed test configurations, not claims about the real college)."""
import importlib.util
from pathlib import Path

_p = Path(__file__).resolve().parents[1] / "tests" / "conftest.py"
_spec = importlib.util.spec_from_file_location("proj_tests_conftest", _p)
_m = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_m)
small_data = _m.small_data


from app.models import (Allotment, Combined, LabItem, Room, Section, Settings, Subject, Teacher, TermData)  # noqa: E402


def sub_data(n_theory_teachers=8, sections=("A", "B", "C"), days=("Mon", "Tue", "Wed", "Thu", "Fri"), sem="3") -> TermData:
    """Normal departmental dataset used for substitute / leave work: 8 lecture teachers, 2 lab teachers, 2 lab staff, 3 sections."""
    rooms = [Room(id=f"H{i}", name=f"H{i}", type="lecture", capacity=70) for i in range(1, 7)] + \
            [Room(id=f"L{i}", name=f"Lab{i}", type="lab", capacity=35) for i in range(1, 5)]
    teachers = [Teacher(id=f"T{i}", name=f"Teacher {i}", short=f"T{i}", department=("CSE" if i % 2 else "CSD")) for i in range(1, n_theory_teachers + 3)]
    teachers += [Teacher(id=f"T{i}", name=f"Lab Staff {i}", short=f"T{i}", cadre="Lab staff", department="CSE") for i in range(n_theory_teachers + 3, n_theory_teachers + 5)]
    secs = [Section(id=s, name=f"{sem}{s}", semester=sem, strength=60, batches=2, home_room=None, test_rooms=[f"H{2 * k + 1}", f"H{2 * k + 2}"]) for k, s in enumerate(sections)]
    subjects = [Subject(id=f"S{j}", code=f"CS{j}01", short=f"S{j}", L=3) for j in range(5)] + \
               [Subject(id="LX", code="CSL1", short="LX", P=2), Subject(id="LY", code="CSL2", short="LY", P=2)]
    allot, labs = [], []
    nt = n_theory_teachers
    for si, s in enumerate(sections):
        for j in range(5):
            allot.append(Allotment(id=f"a{s}{j}", section=s, subject=f"S{j}", teachers=[f"T{(j + 2 * si) % nt + 1}"], sessions=[4, 4, 3, 3, 3][j]))
        labs.append(LabItem(id=f"lx{s}", section=s, group="A", subject="LX", teachers=[f"T{nt + 1}"], rooms=[f"L{(si % 2) + 1}"]))
        labs.append(LabItem(id=f"ly{s}", section=s, group="A", subject="LY", teachers=[f"T{nt + 2}", f"T{nt + 3}"], rooms=[f"L{(si % 2) + 3}"]))
    return TermData(settings=Settings(days=list(days), department="CSE", institution="Audit College"), rooms=rooms, teachers=teachers, sections=secs,
                    subjects=subjects, allotments=allot, labs=labs, combined=[])


def complex_data(n_lec=48, n_lab=6) -> TermData:
    """Complex departmental dataset (~54 faculty, 14 sections, 3 semesters, shared elective, lab rotations, Saturday half day)."""
    days = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]
    st = Settings(days=days, department="CSE & CSD", institution="Audit College", closed=[[5, 4], [5, 5], [5, 6]])
    rooms = [Room(id=f"H{i}", name=f"H{i}", type="lecture", capacity=70) for i in range(1, 11)] + \
            [Room(id=f"L{i}", name=f"Lab{i}", type="lab", capacity=35) for i in range(1, 9)]
    teachers = [Teacher(id=f"T{i}", name=f"Faculty {i}", short=f"F{i}", department=("CSE" if i % 3 else "CSD"),
                        cadre=("Professor" if i % 9 == 0 else "Associate Professor" if i % 4 == 0 else "Assistant Professor")) for i in range(1, n_lec + 1)]
    teachers += [Teacher(id=f"T{n_lec + j}", name=f"Lab Staff {j}", short=f"LS{j}", cadre="Lab staff", department="CSE") for j in range(1, n_lab + 1)]
    layout = {"3": ["A", "B", "C", "D", "E"], "5": ["A", "B", "C", "D", "E"], "7": ["A", "B", "C", "D"]}
    secs, subjects, allot, labs, comb = [], [], [], [], []
    rr = 0
    ti = 0
    for sem, names in layout.items():
        for j in range(5):
            subjects.append(Subject(id=f"{sem}S{j}", code=f"CS{sem}0{j}", short=f"{sem}S{j}", L=3))
        subjects += [Subject(id=f"{sem}LX", code=f"CSL{sem}1", short=f"{sem}LX", P=2), Subject(id=f"{sem}LY", code=f"CSL{sem}2", short=f"{sem}LY", P=2),
                     Subject(id=f"{sem}EL", code=f"CSE{sem}1", short=f"{sem}EL", L=3)]
        for k, n in enumerate(names):
            sid = f"{sem}{n}"
            secs.append(Section(id=sid, name=sid, semester=sem, strength=60, batches=2, test_rooms=[f"H{(len(secs) % 5) * 2 + 1}", f"H{(len(secs) % 5) * 2 + 2}"]))
            for j in range(5):
                allot.append(Allotment(id=f"a{sid}{j}", section=sid, subject=f"{sem}S{j}", teachers=[f"T{(ti % n_lec) + 1}"], sessions=[4, 3, 3, 3, 3][j]))
                ti += 1
            labs.append(LabItem(id=f"lx{sid}", section=sid, group="A", subject=f"{sem}LX", teachers=[f"T{n_lec + (rr % n_lab) + 1}"], rooms=[f"L{(rr % 4) + 1}"]))
            labs.append(LabItem(id=f"ly{sid}", section=sid, group="A", subject=f"{sem}LY", teachers=[f"T{n_lec + ((rr + 1) % n_lab) + 1}"], rooms=[f"L{(rr % 4) + 5}"]))
            rr += 1
        comb.append(Combined(id=f"c{sem}", name=f"Elective {sem}", subject=f"{sem}EL", sections=[f"{sem}{n}" for n in names],
                             teachers=[f"T{(ti % n_lec) + 1 + i}" for i in range(2)], halls=len(names) if len(names) <= 5 else 4, sessions=3))
        ti += 2
    return TermData(settings=st, rooms=rooms, teachers=teachers, sections=secs, subjects=subjects, allotments=allot, labs=labs, combined=comb)
