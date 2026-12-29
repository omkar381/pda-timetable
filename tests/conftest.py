import os
import sys
import tempfile
from pathlib import Path

# Tests must NEVER open the real database (timetable-app/data), whichever file is run and in whatever order it imports the app.
os.environ["TT_DATA_DIR"] = tempfile.mkdtemp(prefix="tt_tests_")
os.environ.setdefault("TT_ADMIN_PASSWORD", "admin-pass-123")  # before the first file opens the app, which creates this account

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.models import (  # noqa: E402
    Allotment,
    Combined,
    LabItem,
    Room,
    Section,
    Settings,
    Subject,
    Teacher,
    TermData,
)


def small_data(**overrides) -> TermData:
    rooms = [
        Room(id="H1", name="H1", type="lecture", capacity=70),
        Room(id="H2", name="H2", type="lecture", capacity=70),
        Room(id="L1", name="L1", type="lab", capacity=35),
        Room(id="L2", name="L2", type="lab", capacity=35),
    ]
    teachers = [Teacher(id=f"T{i}", name=f"Teacher {i}", short=f"T{i}") for i in range(1, 7)]
    sections = [
        Section(id="A", name="3A", strength=60, batches=2),
        Section(id="B", name="3B", strength=60, batches=2),
    ]
    subjects = [
        Subject(id="S1", code="S1", short="S1", L=4),
        Subject(id="S2", code="S2", short="S2", L=3),
        Subject(id="S3", code="S3", short="S3", L=3),
        Subject(id="LX", code="LX", short="LX", P=2),
        Subject(id="LY", code="LY", short="LY", P=2),
        Subject(id="EL", code="EL", short="EL", L=2),
    ]
    allot = [
        Allotment(id="a1", section="A", subject="S1", teachers=["T1"], sessions=4),
        Allotment(id="a2", section="A", subject="S2", teachers=["T2"], sessions=3),
        Allotment(id="a3", section="B", subject="S1", teachers=["T1"], sessions=4),
        Allotment(id="a4", section="B", subject="S3", teachers=["T3"], sessions=3),
    ]
    labs = [
        LabItem(id="la1", section="A", group="A", subject="LX", teachers=["T4"], rooms=["L1"]),
        LabItem(id="la2", section="A", group="A", subject="LY", teachers=["T5"], rooms=["L2"]),
        LabItem(id="lb1", section="B", group="A", subject="LX", teachers=["T4"], rooms=["L1"]),
        LabItem(id="lb2", section="B", group="A", subject="LY", teachers=["T5"], rooms=["L2"]),
    ]
    comb = [
        Combined(id="c1", name="Elective", subject="EL", sections=["A", "B"], teachers=["T6", "T2"], halls=2, sessions=2)
    ]
    kw = dict(
        settings=Settings(days=["Mon", "Tue", "Wed", "Thu", "Fri"]),
        rooms=rooms,
        teachers=teachers,
        sections=sections,
        subjects=subjects,
        allotments=allot,
        labs=labs,
        combined=comb,
    )
    kw.update(overrides)
    return TermData(**kw)


@pytest.fixture
def data():
    return small_data()
