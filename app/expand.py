"""Turn the coordinator's data into schedulable *units*.

A unit is one thing that must be placed ``count`` times in the week, each time
occupying ``duration`` consecutive periods:

* ``al:<allotment id>``            a lecture / tutorial / whole-section practical
* ``lab:<section id>|<group>#<j>`` block ``j`` of a lab batch-rotation group
* ``cb:<combined id>``             an activity shared by several sections

Lab rotation: a group has ``n = max(items, batches)`` blocks. In block ``j``
batch ``b`` does item ``(b + j) mod n``; an index that is not a real item means
that batch has no lab in that block. Over the ``n`` blocks every batch does
every item exactly once.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from .models import TermData


@dataclass
class RoomReq:
    candidates: list[str]  # allowed room ids (explicit choice); ignored when pool
    pool: bool  # any lecture hall with capacity >= need
    need: int  # seats needed
    size: int  # students sitting there (for shareable labs)
    zkey: str  # requirements with the same zkey always get the same room
    label: str = ""
    active: bool = True  # False = this lab item is idle in this block (room is None)


@dataclass
class Part:
    """What one batch (or the whole section) does inside a unit."""

    batch: Optional[int]  # None = whole section(s)
    subject: Optional[str]  # subject id
    teachers: list[str]
    req: Optional[int]  # index into unit.reqs (None = no room)
    label: str
    item: Optional[str] = None  # lab item id


@dataclass
class Unit:
    key: str
    src: str
    ref: str
    label: str
    sections: list[str]
    teachers: list[str]
    duration: int
    count: int
    max_per_day: int
    reqs: list[RoomReq]
    parts: list[Part]
    fixed: list[tuple[int, int]] = field(default_factory=list)
    group: Optional[str] = None
    block: Optional[int] = None
    group_size: int = 1
    symmetric: bool = False
    family: str = ""  # units of one family are interchangeable for "minimal change"
    allow_closed: bool = False  # may use half-day / no-class periods


def batch_sizes(strength: int, batches: int) -> list[int]:
    base, extra = divmod(strength, batches)
    return [base + (1 if i < extra else 0) for i in range(batches)]


def rotation(items: int, batches: int, block: int) -> list[tuple[int, int]]:
    """(batch, item) pairs active in a block."""
    n = max(items, batches)
    out = []
    for b in range(batches):
        i = (b + block) % n
        if i < items:
            out.append((b, i))
    return out


def lab_group_key(section_id: str, group: str) -> str:
    return f"{section_id}|{group}"


def subject_label(data: TermData, subject_id: Optional[str]) -> str:
    for s in data.subjects:
        if s.id == subject_id:
            return s.short or s.code
    return "?"


def lab_groups(data: TermData) -> dict[str, list]:
    groups: dict[str, list] = {}
    for item in data.labs:
        groups.setdefault(lab_group_key(item.section, item.group), []).append(item)
    return groups


def duty_label(d) -> str:
    """Text shown in grids for an outside duty, e.g. "Intro to C lab · I sem K (E&CE) · MBLH55"."""
    head = d.subject + (" lab" if d.kind == "lab" and "lab" not in d.subject.lower() else "")
    return " · ".join(x for x in (head, d.group, d.where) if x)


def duty_busy(data: TermData) -> dict[str, set[tuple[int, int]]]:
    """teacher id -> (day, period) taken by fixed outside duties."""
    out: dict[str, set[tuple[int, int]]] = {}
    for d in data.duties:
        for day, p in d.slots:
            for q in range(p, p + d.duration):
                for t in d.teachers:
                    out.setdefault(t, set()).add((day, q))
    return out


def build_units(data: TermData) -> list[Unit]:
    sections = {s.id: s for s in data.sections}
    units: list[Unit] = []

    for a in data.allotments:
        sec = sections.get(a.section)
        strength = sec.strength if sec else 0
        lbl = subject_label(data, a.subject)
        if a.kind == "tutorial":
            lbl += " (T)"
        elif a.kind == "practical":
            lbl += " (P)"
        req = RoomReq(
            candidates=list(a.rooms),
            pool=not a.rooms,
            need=strength,
            size=strength,
            zkey=f"al:{a.id}:0",
            label=lbl,
        )
        key = f"al:{a.id}"
        units.append(
            Unit(
                key=key,
                src="al",
                ref=a.id,
                label=lbl,
                sections=[a.section],
                teachers=list(dict.fromkeys(a.teachers)),
                duration=a.duration,
                count=a.sessions,
                max_per_day=a.max_per_day,
                reqs=[req],
                parts=[Part(None, a.subject, list(a.teachers), 0, lbl)],
                fixed=[(d, p) for d, p in a.fixed],
                family=key,
            )
        )

    for gkey, items in lab_groups(data).items():
        sec = sections.get(items[0].section)
        nb = sec.batches if sec else 1
        sizes = batch_sizes(sec.strength, nb) if sec else [0]
        need = max(sizes) if sizes else 0
        n = max(len(items), nb)
        duration = max(i.duration for i in items)
        group_label = " / ".join(subject_label(data, i.subject) for i in items)
        for j in range(n):
            active = rotation(len(items), nb, j)
            active_items = {i for _, i in active}
            reqs = []
            for idx, it in enumerate(items):
                reqs.append(
                    RoomReq(
                        candidates=list(it.rooms),
                        pool=False,
                        need=need,
                        size=need,
                        zkey=f"lab:{it.id}",
                        label=subject_label(data, it.subject),
                        active=idx in active_items,
                    )
                )
            parts = []
            teachers: list[str] = []
            for b, i in active:
                it = items[i]
                lbl = f"{subject_label(data, it.subject)}-B{b + 1}"
                parts.append(Part(b, it.subject, list(it.teachers), i, lbl, it.id))
                teachers.extend(it.teachers)
            units.append(
                Unit(
                    key=f"lab:{gkey}#{j}",
                    src="lab",
                    ref=gkey,
                    label=f"{group_label} lab",
                    sections=[items[0].section],
                    teachers=list(dict.fromkeys(teachers)),
                    duration=duration,
                    count=1,
                    max_per_day=1,
                    reqs=reqs,
                    parts=parts,
                    group=gkey,
                    block=j,
                    group_size=n,
                    symmetric=len(items) == nb,
                    family=f"lab:{gkey}",
                )
            )

    for c in data.combined:
        total = sum(sections[s].strength for s in c.sections if s in sections)
        nrooms = len(c.rooms) + c.halls
        per_room = c.seats_per_room or (-(-total // nrooms) if nrooms else 0)
        reqs = [
            RoomReq([r], False, per_room, per_room, f"cb:{c.id}:{i}", c.name)
            for i, r in enumerate(c.rooms)
        ]
        for h in range(c.halls):
            reqs.append(
                RoomReq([], True, per_room, per_room, f"cb:{c.id}:h{h}", c.name)
            )
        key = f"cb:{c.id}"
        units.append(
            Unit(
                key=key,
                src="cb",
                ref=c.id,
                label=c.name,
                sections=list(dict.fromkeys(c.sections)),
                teachers=list(dict.fromkeys(c.teachers)),
                duration=c.duration,
                count=c.sessions,
                max_per_day=c.max_per_day,
                reqs=reqs,
                parts=[
                    Part(None, c.subject, list(c.teachers), 0 if reqs else None, c.name)
                ],
                fixed=[(d, p) for d, p in c.fixed],
                family=key,
                allow_closed=c.allow_closed,
            )
        )
    return units


class TimeGrid:
    def __init__(self, data: TermData):
        st = data.settings
        self.D = len(st.days)
        self.P = len(st.periods)
        self.days = st.days
        self.periods = st.periods
        self.closed = {(d, p) for d, p in st.closed}
        self.blocked = {s.id: {(d, p) for d, p in s.blocked} for s in data.sections}
        self.can_join = []
        for p in range(self.P - 1):
            b = st.periods[p].break_after
            self.can_join.append(
                b == "none" or (b == "short" and st.blocks_may_cross_short_break)
            )

    def valid_start(self, period: int, duration: int) -> bool:
        if period < 0 or duration < 1 or period + duration > self.P:
            return False
        return all(self.can_join[q] for q in range(period, period + duration - 1))

    def open_for(self, sections, d: int, p: int, duration: int, allow_closed: bool = False) -> bool:
        """No closed (half-day) period and no blocked period of these sections."""
        for q in range(p, p + duration):
            if (d, q) in self.closed and not allow_closed:
                return False
            for s in sections:
                if (d, q) in self.blocked.get(s, ()):
                    return False
        return True

    def starts(self, duration: int) -> list[int]:
        return [p for p in range(self.P) if self.valid_start(p, duration)]

    def segments(self) -> list[list[int]]:
        """Runs of periods not separated by a long break."""
        segs, cur = [], []
        for p in range(self.P):
            cur.append(p)
            if p == self.P - 1 or self.periods[p].break_after == "long":
                segs.append(cur)
                cur = []
        return segs

    def slot_name(self, d: int, p: int) -> str:
        day = self.days[d] if 0 <= d < self.D else f"Day{d + 1}"
        per = self.periods[p].label if 0 <= p < self.P else str(p + 1)
        return f"{day} P{per}"


def teacher_limit(data: TermData, teacher) -> int:
    if teacher.max_hours is not None:
        return teacher.max_hours
    return data.settings.cadre_max_hours.get(teacher.cadre, 99)


def teacher_loads(data: TermData) -> dict[str, dict]:
    """Weekly hours each teacher must teach, from the data alone (lab hours per batch)."""
    loads = {t.id: {"lecture": 0, "lab": 0, "other": 0, "outside": 0} for t in data.teachers}
    for u in build_units(data):
        for part in u.parts:
            for t in part.teachers:
                if t not in loads:
                    continue
                kind = "lab" if u.src == "lab" else ("other" if u.src == "cb" else "lecture")
                loads[t][kind] += u.duration * u.count
    for d in data.duties:  # fixed classes outside this timetable (e.g. first-year sections of other departments)
        for t in dict.fromkeys(d.teachers):
            if t in loads:
                loads[t]["outside"] += d.duration * len(d.slots)
    for t, v in loads.items():
        v["total"] = v["lecture"] + v["lab"] + v["other"] + v["outside"]
    return loads


def requirements(data: TermData) -> dict[tuple, int]:
    """Expected weekly hours per (section, subject key, batch)."""
    req: dict[tuple, int] = {}

    def add(k, h):
        req[k] = req.get(k, 0) + h

    for a in data.allotments:
        add((a.section, f"sub:{a.subject}", None), a.sessions * a.duration)
    for gkey, items in lab_groups(data).items():
        sec = next((s for s in data.sections if s.id == items[0].section), None)
        nb = sec.batches if sec else 1
        for it in items:
            for b in range(nb):
                add((it.section, f"sub:{it.subject}", b), it.duration)
    for c in data.combined:
        k = f"sub:{c.subject}" if c.subject else f"cb:{c.id}"
        for s in dict.fromkeys(c.sections):
            add((s, k, None), c.sessions * c.duration)
    return req
