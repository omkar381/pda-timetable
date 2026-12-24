"""Data model for one term (semester) of a department.

Everything the coordinator enters lives in ``TermData``. A generated or edited
timetable is a list of ``Entry`` objects that point back at this data, so when a
teacher is re-allotted the timetable automatically shows the new name and the
checker can tell at once whether that causes a clash.
"""
from __future__ import annotations

import uuid
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


def is_first_year(semester) -> bool:
    return str(semester or "").strip() in ("1", "2")


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


class _Base(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)


# A slot is [day_index, period_index]; both start at 0.
SlotList = list[list[int]]


def _check_slots(v: SlotList) -> SlotList:
    out: SlotList = []
    for s in v or []:
        if not isinstance(s, (list, tuple)) or len(s) != 2:
            raise ValueError("each slot must be [day, period]")
        d, p = int(s[0]), int(s[1])
        if d < 0 or p < 0:
            raise ValueError("slot indexes cannot be negative")
        if [d, p] not in out:
            out.append([d, p])
    return out


class Period(_Base):
    label: str = Field(min_length=1, max_length=20)
    start: str = ""
    end: str = ""
    # What comes after this period: nothing, a short (tea) break or a long (lunch) break.
    break_after: Literal["none", "short", "long"] = "none"


class Weights(_Base):
    """How much each "try to" rule matters. 0 switches a rule off."""

    section_gap: int = Field(3, ge=0, le=100)
    teacher_gap: int = Field(1, ge=0, le=100)
    last_period: int = Field(1, ge=0, le=100)
    morning: int = Field(1, ge=0, le=100)  # fill morning periods first, like the college timetable
    teacher_consecutive: int = Field(2, ge=0, le=100)
    teacher_avoid: int = Field(3, ge=0, le=100)
    hour_spread: int = Field(3, ge=0, le=100)  # share the hours fairly: no teacher always in the same period
    home_room: int = Field(1, ge=0, le=100)
    change: int = Field(50, ge=1, le=1000)


def _default_periods() -> list[Period]:
    return [
        Period(label="I", start="9:00", end="10:00"),
        Period(label="II", start="10:00", end="11:00", break_after="short"),
        Period(label="III", start="11:15", end="12:15"),
        Period(label="IV", start="12:15", end="1:15", break_after="long"),
        Period(label="V", start="2:15", end="3:15"),
        Period(label="VI", start="3:15", end="4:15"),
        Period(label="VII", start="4:15", end="5:15"),
    ]


class Settings(_Base):
    society: str = ""  # printed above the college name
    institution: str = ""
    affiliation: str = ""  # e.g. "(An Autonomous Institution under VTU)"
    department: str = ""
    term_label: str = ""
    days: list[str] = Field(default_factory=lambda: ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat"])
    periods: list[Period] = Field(default_factory=_default_periods)
    blocks_may_cross_short_break: bool = False
    max_section_periods_per_day: int = Field(7, ge=1, le=20)
    max_teacher_periods_per_day: int = Field(6, ge=1, le=20)
    max_teacher_consecutive: int = Field(3, ge=1, le=20)
    lab_blocks_on_different_days: bool = True
    # single-period lectures never in the last period (only labs run into it), as in the college timetable
    last_period_labs_only: bool = False
    cadre_max_hours: dict[str, int] = Field(
        default_factory=lambda: {
            "Professor": 14,
            "Associate Professor": 14,
            "Assistant Professor": 16,
            "Guest / Other": 20,
            "Lab staff": 30,
        }
    )
    # periods when nobody has class (half days, college events): [day, period]
    closed: SlotList = Field(default_factory=list)
    weights: Weights = Field(default_factory=Weights)
    signatures: list[str] = Field(
        default_factory=lambda: ["Time Table Coordinator", "HOD", "Principal"]
    )
    # first-year (I / II sem) timetables are made by the Vice Principal (Academics), not the department
    first_year_signatures: list[str] = Field(
        default_factory=lambda: ["Vice Principal (Academics)", "Principal"]
    )

    def signatures_for(self, semester: str = "") -> list[str]:
        return self.first_year_signatures if is_first_year(semester) and self.first_year_signatures else self.signatures

    @field_validator("days")
    @classmethod
    def _days(cls, v: list[str]) -> list[str]:
        v = [d.strip() for d in v if d and d.strip()]
        if not 1 <= len(v) <= 7:
            raise ValueError("there must be 1 to 7 days")
        if len(set(x.lower() for x in v)) != len(v):
            raise ValueError("day names must be different")
        return v

    @field_validator("periods")
    @classmethod
    def _periods(cls, v: list[Period]) -> list[Period]:
        if not 1 <= len(v) <= 16:
            raise ValueError("there must be 1 to 16 periods a day")
        return v

    @field_validator("closed")
    @classmethod
    def _closed(cls, v: SlotList) -> SlotList:
        return _check_slots(v)


class Room(_Base):
    id: str = Field(default_factory=lambda: new_id("r"))
    name: str = Field(min_length=1, max_length=40)
    type: Literal["lecture", "lab"] = "lecture"
    capacity: int = Field(60, ge=1, le=2000)
    # Only for labs: several batches may sit here together while total students <= capacity.
    shareable: bool = False
    # False = never picked for "any hall" / "any lab" classes; used only when a class names it
    # (e.g. the First-year Block halls and the first-year Physics / C labs).
    common: bool = True
    notes: str = ""


class Teacher(_Base):
    id: str = Field(default_factory=lambda: new_id("t"))
    name: str = Field(min_length=1, max_length=80)
    short: str = Field("", max_length=20)
    cadre: str = "Assistant Professor"
    designation: str = ""
    department: str = ""
    emp_id: str = Field("", max_length=30)  # employee ID, printed on leave orders
    email: str = Field("", max_length=120)  # leave / class-arrangement mails
    max_hours: Optional[int] = Field(None, ge=0, le=60)
    unavailable: SlotList = Field(default_factory=list)  # hard: never teach here
    avoid: SlotList = Field(default_factory=list)  # soft: prefer not to teach here
    notes: str = ""

    @field_validator("unavailable", "avoid")
    @classmethod
    def _slots(cls, v: SlotList) -> SlotList:
        return _check_slots(v)


class Section(_Base):
    id: str = Field(default_factory=lambda: new_id("s"))
    name: str = Field(min_length=1, max_length=20)
    semester: str = ""
    branch: str = ""
    strength: int = Field(60, ge=1, le=500)
    batches: int = Field(2, ge=1, le=6)
    home_room: Optional[str] = None
    blocked: SlotList = Field(default_factory=list)  # this section never has class here
    # CIE / IA tests: the halls the section writes in (half the class in each) and its USNs in roll order
    test_rooms: list[str] = Field(default_factory=list)
    usns: list[str] = Field(default_factory=list)

    @field_validator("usns")
    @classmethod
    def _usns(cls, v: list[str]) -> list[str]:
        out = []
        for u in v or []:
            u = str(u).strip().upper()
            if u and u not in out:
                out.append(u)
        return out

    @field_validator("blocked")
    @classmethod
    def _slots(cls, v: SlotList) -> SlotList:
        return _check_slots(v)


class Subject(_Base):
    id: str = Field(default_factory=lambda: new_id("sub"))
    code: str = Field(min_length=1, max_length=30)
    name: str = Field("", max_length=150)
    short: str = Field("", max_length=20)
    L: int = Field(0, ge=0, le=20)
    T: int = Field(0, ge=0, le=20)
    P: int = Field(0, ge=0, le=20)


class Allotment(_Base):
    """A whole-section class: a lecture, a tutorial, or a whole-section practical."""

    id: str = Field(default_factory=lambda: new_id("a"))
    section: str
    subject: str
    teachers: list[str] = Field(default_factory=list)
    kind: Literal["lecture", "tutorial", "practical"] = "lecture"
    sessions: int = Field(1, ge=1, le=20)  # times per week
    duration: int = Field(1, ge=1, le=8)  # periods each time
    rooms: list[str] = Field(default_factory=list)  # options; empty = any lecture hall
    max_per_day: int = Field(1, ge=1, le=8)
    fixed: SlotList = Field(default_factory=list)  # start slots that must be used

    @field_validator("fixed")
    @classmethod
    def _slots(cls, v: SlotList) -> SlotList:
        return _check_slots(v)


class LabItem(_Base):
    """One lab subject inside a batch-rotation group.

    All rows with the same section and group form one group. Each block of the
    group occupies the whole section; every batch does a different item at the
    same time, and over the week every batch does every item exactly once.
    """

    id: str = Field(default_factory=lambda: new_id("l"))
    section: str
    group: str = Field("A", min_length=1, max_length=10)
    subject: str
    teachers: list[str] = Field(default_factory=list)
    rooms: list[str] = Field(default_factory=list)  # lab options; empty = any lab
    duration: int = Field(2, ge=1, le=8)


class Combined(_Base):
    """An activity shared by several sections at once (electives, projects, COE, NSS...)."""

    id: str = Field(default_factory=lambda: new_id("c"))
    name: str = Field(min_length=1, max_length=80)
    subject: Optional[str] = None
    sections: list[str] = Field(default_factory=list)
    teachers: list[str] = Field(default_factory=list)
    rooms: list[str] = Field(default_factory=list)  # all of these rooms are used
    halls: int = Field(0, ge=0, le=20)  # plus this many free lecture halls
    # students in each room; blank = all students of the sections shared equally
    seats_per_room: Optional[int] = Field(None, ge=1, le=2000)
    duration: int = Field(1, ge=1, le=8)
    sessions: int = Field(1, ge=1, le=20)
    max_per_day: int = Field(1, ge=1, le=8)
    fixed: SlotList = Field(default_factory=list)
    # may also use half-day / no-class periods (e.g. COE activities on Saturday afternoon)
    allow_closed: bool = False

    @field_validator("fixed")
    @classmethod
    def _slots(cls, v: SlotList) -> SlotList:
        return _check_slots(v)


class Duty(_Base):
    """A class a teacher takes outside this timetable at a time fixed by someone else, e.g. Introduction to C
    for a first-year section of another department (set by the Vice Principal). It is never moved: the
    timetable is planned around it, and it shows on the teacher's own timetable and workload."""

    id: str = Field(default_factory=lambda: new_id("d"))
    teachers: list[str] = Field(default_factory=list)
    subject: str = Field(min_length=1, max_length=80)  # e.g. "Introduction to C"
    group: str = Field("", max_length=80)  # the class, e.g. "I sem K (E&CE)"
    where: str = Field("", max_length=60)  # room as written on the other timetable, e.g. "MBLH55"
    kind: Literal["lecture", "lab"] = "lecture"
    duration: int = Field(1, ge=1, le=8)
    slots: SlotList = Field(default_factory=list)  # start [day, period] of every session
    notes: str = ""

    @field_validator("slots")
    @classmethod
    def _slots(cls, v: SlotList) -> SlotList:
        return _check_slots(v)


class TermData(_Base):
    settings: Settings = Field(default_factory=Settings)
    rooms: list[Room] = Field(default_factory=list)
    teachers: list[Teacher] = Field(default_factory=list)
    sections: list[Section] = Field(default_factory=list)
    subjects: list[Subject] = Field(default_factory=list)
    allotments: list[Allotment] = Field(default_factory=list)
    labs: list[LabItem] = Field(default_factory=list)
    combined: list[Combined] = Field(default_factory=list)
    duties: list[Duty] = Field(default_factory=list)

    @model_validator(mode="after")
    def _unique_ids(self) -> "TermData":
        seen: set[str] = set()
        for coll in (
            self.rooms,
            self.teachers,
            self.sections,
            self.subjects,
            self.allotments,
            self.labs,
            self.combined,
            self.duties,
        ):
            for item in coll:
                if item.id in seen:
                    raise ValueError(f"duplicate id {item.id}")
                seen.add(item.id)
        return self


class Entry(_Base):
    """One placed session of a unit (see expand.py for unit keys)."""

    key: str
    day: int = Field(ge=0)
    period: int = Field(ge=0)
    rooms: list[Optional[str]] = Field(default_factory=list)
    locked: bool = False


class RawRow(_Base):
    """One row of a hand-made timetable imported only for checking."""

    row: int = 0
    section: str = ""
    day: int = 0
    period: int = 0
    duration: int = 1
    subject: str = ""
    batch: Optional[int] = None
    teachers: list[str] = Field(default_factory=list)
    rooms: list[str] = Field(default_factory=list)
    together: str = ""
    label: str = ""
