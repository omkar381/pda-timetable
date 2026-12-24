"""Independent rule checker.

The checker never trusts the generator. Every timetable, whether generated,
edited by hand or imported from Excel, is flattened into simple "flat items"
(who / where / when) and checked against every rule here.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict, dataclass, field
from typing import Optional

from .expand import (
    TimeGrid,
    Unit,
    build_units,
    duty_label,
    lab_groups,
    requirements,
    teacher_limit,
    teacher_loads,
)
from .models import is_first_year, Entry, RawRow, TermData


@dataclass
class Flat:
    id: str
    entry: Optional[int]  # index into entries (generated) or None
    row: Optional[int]  # Excel row (imported)
    day: int
    period: int
    duration: int
    sections: list[str]
    batch: Optional[int]
    teachers: list[str]
    rooms: list[Optional[str]]
    needs: list[int]
    subject: Optional[str]
    subject_key: str
    label: str
    unit: str = ""
    src: str = ""
    locked: bool = False

    def periods(self):
        return range(self.period, self.period + self.duration)


@dataclass
class Issue:
    severity: str  # error | warning | info
    code: str
    message: str
    flats: list[str] = field(default_factory=list)
    slots: list[list[int]] = field(default_factory=list)
    section: Optional[str] = None
    teacher: Optional[str] = None
    room: Optional[str] = None

    def to_dict(self):
        return asdict(self)


class Names:
    def __init__(self, data: TermData):
        self.room = {r.id: r.name for r in data.rooms}
        self.teacher = {t.id: (t.short or t.name) for t in data.teachers}
        self.section = {s.id: s.name for s in data.sections}
        self.subject = {s.id: (s.short or s.code) for s in data.subjects}

    def r(self, i):
        return self.room.get(i, "?") if i else "-"

    def t(self, i):
        return self.teacher.get(i, "?")

    def s(self, i):
        return self.section.get(i, "?")


# ---------------------------------------------------------------- flattening


def duty_flats(data: TermData) -> list[Flat]:
    """Fixed outside duties as timetable items: they never move, belong to no section of this
    timetable, and take the teacher's time (so clashes with them are found like any other)."""
    out: list[Flat] = []
    for d in data.duties:
        for i, (day, p) in enumerate(d.slots):
            out.append(Flat(id=f"duty:{d.id}:{i}", entry=None, row=None, day=day, period=p, duration=d.duration,
                            sections=[], batch=None, teachers=list(dict.fromkeys(d.teachers)), rooms=[], needs=[],
                            subject=None, subject_key=f"duty:{d.id}", label=duty_label(d), unit=f"duty:{d.id}",
                            src="duty", locked=True))
    return out


def entries_to_flats(
    data: TermData, entries: list[Entry], units: Optional[list[Unit]] = None
) -> tuple[list[Flat], list[Issue]]:
    units = units if units is not None else build_units(data)
    umap = {u.key: u for u in units}
    flats: list[Flat] = []
    issues: list[Issue] = []
    for idx, e in enumerate(entries):
        u = umap.get(e.key)
        if u is None:
            issues.append(
                Issue(
                    "error",
                    "orphan",
                    "A placed class no longer exists in the data (it was deleted or changed). "
                    "Run 'Fix after changes' or delete it.",
                    flats=[f"{idx}"],
                    slots=[[e.day, e.period]],
                )
            )
            continue
        for pi, part in enumerate(u.parts):
            if u.src == "cb":
                rooms = [e.rooms[i] if i < len(e.rooms) else None for i in range(len(u.reqs))]
                needs = [r.need for r in u.reqs]
            elif part.req is not None:
                rooms = [e.rooms[part.req] if part.req < len(e.rooms) else None]
                needs = [u.reqs[part.req].need]
            else:
                rooms, needs = [], []
            if u.src == "cb":
                skey = f"sub:{part.subject}" if part.subject else f"cb:{u.ref}"
            else:
                skey = f"sub:{part.subject}"
            flats.append(
                Flat(
                    id=f"{idx}.{pi}",
                    entry=idx,
                    row=None,
                    day=e.day,
                    period=e.period,
                    duration=u.duration,
                    sections=list(u.sections),
                    batch=part.batch,
                    teachers=list(part.teachers),
                    rooms=rooms,
                    needs=needs,
                    subject=part.subject,
                    subject_key=skey,
                    label=part.label,
                    unit=u.key,
                    src=u.src,
                    locked=e.locked,
                )
            )
    flats.extend(duty_flats(data))
    return flats, issues


def raw_to_flats(data: TermData, rows: list[RawRow]) -> tuple[list[Flat], list[Issue]]:
    """Rows already carry resolved ids (see excel_io). Rows that share a
    'together' tag at the same time become one combined class."""
    sections = {s.id: s for s in data.sections}
    roomless = {c.id for c in data.combined if not c.rooms and not c.halls}
    cb_subject = {c.id: c.subject for c in data.combined if c.subject}
    flats: list[Flat] = []
    issues: list[Issue] = []
    merged: dict[tuple, Flat] = {}
    for r in rows:
        sec = sections.get(r.section)
        size = sec.strength if sec else 0
        if r.batch is not None and sec:
            from .expand import batch_sizes

            bs = batch_sizes(sec.strength, sec.batches)
            size = bs[r.batch] if 0 <= r.batch < len(bs) else size
        if r.subject.startswith("cb:") and r.subject[3:] in cb_subject:
            skey = f"sub:{cb_subject[r.subject[3:]]}"
        elif r.subject.startswith("cb:") or r.subject.startswith("sub:"):
            skey = r.subject
        else:
            skey = f"raw:{r.subject}"
        subj = skey[4:] if skey.startswith("sub:") else None
        if r.together:
            k = (r.together, r.day, r.period, r.duration)
            if k in merged:
                f = merged[k]
                if r.section and r.section not in f.sections:
                    f.sections.append(r.section)
                for t in r.teachers:
                    if t not in f.teachers:
                        f.teachers.append(t)
                for rm in r.rooms:
                    if rm not in f.rooms:
                        f.rooms.append(rm)
                        f.needs.append(size)
                continue
        no_room_needed = r.subject.startswith("cb:") and r.subject[3:] in roomless
        if r.rooms:
            frooms: list = list(r.rooms)
        elif no_room_needed:
            frooms = []
        else:
            frooms = [None]
        f = Flat(
            id=f"r{r.row}",
            entry=None,
            row=r.row,
            day=r.day,
            period=r.period,
            duration=r.duration,
            sections=[r.section] if r.section else [],
            batch=r.batch,
            teachers=list(r.teachers),
            rooms=frooms,
            needs=[size] * len(frooms),
            subject=subj,
            subject_key=skey,
            label=r.label or "?",
            src="raw",
        )
        flats.append(f)
        if r.together:
            merged[(r.together, r.day, r.period, r.duration)] = f
    flats.extend(duty_flats(data))
    return flats, issues


# ------------------------------------------------------------------ checking


def _group_conflicts(occ: dict, conflict_fn) -> dict[tuple, dict]:
    """Collapse per-period conflicts into one issue per (who, day, flats)."""
    out: dict[tuple, dict] = {}
    for (who, d, q), lst in occ.items():
        if len(lst) < 2:
            continue
        bad = conflict_fn(who, lst)
        if not bad:
            continue
        k = (who, d, frozenset(f.id for f in bad))
        rec = out.setdefault(k, {"who": who, "day": d, "flats": bad, "periods": []})
        rec["periods"].append(q)
    return out


def check_flats(
    data: TermData,
    flats: list[Flat],
    *,
    entries: Optional[list[Entry]] = None,
    units: Optional[list[Unit]] = None,
    hours: bool = True,
) -> list[Issue]:
    grid = TimeGrid(data)
    nm = Names(data)
    st = data.settings
    rooms = {r.id: r for r in data.rooms}
    teachers = {t.id: t for t in data.teachers}
    closed_ok = {c.id for c in data.combined if c.allow_closed}
    issues: list[Issue] = []

    def when(d, periods):
        ps = sorted(periods)
        if not ps:
            return ""
        lo, hi = ps[0], ps[-1]
        a = grid.slot_name(d, lo)
        return a if lo == hi else f"{a}-{grid.periods[hi].label if hi < grid.P else hi + 1}"

    # 1. time range and breaks
    good: list[Flat] = []
    for f in flats:
        if not (0 <= f.day < grid.D) or not (0 <= f.period < grid.P) or f.period + f.duration > grid.P:
            issues.append(
                Issue("error", "out_of_range", f"{f.label}: day/period is outside the week grid.", [f.id])
            )
            continue
        if not grid.valid_start(f.period, f.duration):
            issues.append(
                Issue(
                    "error",
                    "crosses_break",
                    f"{f.label} ({', '.join(nm.s(s) for s in f.sections)}) at "
                    f"{grid.slot_name(f.day, f.period)} runs across a break.",
                    [f.id],
                    [[f.day, f.period]],
                )
            )
        cb_id = f.unit[3:] if f.unit.startswith("cb:") else (f.subject_key[3:] if f.subject_key.startswith("cb:") else None)
        shut = [] if cb_id in closed_ok else [q for q in f.periods() if (f.day, q) in grid.closed]
        if st.last_period_labs_only and f.batch is None and f.duration == 1 and f.period == grid.P - 1 and f.src in ("al", "raw"):
            issues.append(
                Issue("warning", "last_period", f"{f.label} ({', '.join(nm.s(s) for s in f.sections)}) is a single lecture in the last period; the college keeps that period for labs.",
                      [f.id], [[f.day, f.period]])
            )
        if shut:
            issues.append(
                Issue("error", "closed_slot", f"{f.label} ({', '.join(nm.s(s) for s in f.sections)}) is at {when(f.day, shut)}, which is marked as no-class time (half day / holiday).",
                      [f.id], [[f.day, q] for q in shut])
            )
        for s in f.sections:
            hit = [q for q in f.periods() if (f.day, q) in grid.blocked.get(s, ())]
            if hit:
                issues.append(
                    Issue("error", "section_blocked", f"Section {nm.s(s)} must be free at {when(f.day, hit)} but has {f.label}.", [f.id], [[f.day, q] for q in hit], section=s)
                )
        good.append(f)

    sec_occ: dict[tuple, list[Flat]] = defaultdict(list)
    tea_occ: dict[tuple, list[Flat]] = defaultdict(list)
    room_occ: dict[tuple, list[tuple[Flat, int]]] = defaultdict(list)
    for f in good:
        for q in f.periods():
            for s in f.sections:
                sec_occ[(s, f.day, q)].append(f)
            for t in dict.fromkeys(f.teachers):
                tea_occ[(t, f.day, q)].append(f)
            seen = set()
            for i, r in enumerate(f.rooms):
                if r and r not in seen:
                    seen.add(r)
                    room_occ[(r, f.day, q)].append((f, f.needs[i] if i < len(f.needs) else 0))

    # 2. section / batch clashes
    def sec_conflict(_, lst):
        bad = []
        for i, a in enumerate(lst):
            for b in lst[i + 1 :]:
                if a.batch is None or b.batch is None or a.batch == b.batch:
                    bad += [a, b]
        return list({x.id: x for x in bad}.values())

    for rec in _group_conflicts(sec_occ, sec_conflict).values():
        labels = ", ".join(sorted({x.label for x in rec["flats"]}))
        issues.append(
            Issue(
                "error",
                "section_clash",
                f"Section {nm.s(rec['who'])} has two classes at once at {when(rec['day'], rec['periods'])}: {labels}.",
                [x.id for x in rec["flats"]],
                [[rec["day"], q] for q in sorted(rec["periods"])],
                section=rec["who"],
            )
        )

    # 3. teacher clashes
    for rec in _group_conflicts(tea_occ, lambda _, lst: lst).values():
        what = "; ".join(
            sorted({(f"{x.label} ({', '.join(nm.s(s) for s in x.sections)})" if x.sections else x.label) for x in rec["flats"]})
        )
        issues.append(
            Issue(
                "error",
                "teacher_clash",
                f"{nm.t(rec['who'])} is in two places at {when(rec['day'], rec['periods'])}: {what}.",
                [x.id for x in rec["flats"]],
                [[rec["day"], q] for q in sorted(rec["periods"])],
                teacher=rec["who"],
            )
        )

    # 4. rooms: unknown, double booking, capacity
    room_bad: dict[tuple, dict] = {}
    for (r, d, q), lst in room_occ.items():
        room = rooms.get(r)
        if room is None:
            continue
        shareable = room.shareable and room.type == "lab"
        distinct = list({f.id: (f, n) for f, n in lst}.values())
        if shareable:
            total = sum(n for _, n in distinct)
            if total > room.capacity:
                k = (r, d, frozenset(f.id for f, _ in distinct), "cap")
                room_bad.setdefault(k, {"r": r, "d": d, "fl": distinct, "ps": [], "why": f"{total} students for {room.capacity} seats"})["ps"].append(q)
        elif len(distinct) > 1:
            k = (r, d, frozenset(f.id for f, _ in distinct), "dbl")
            room_bad.setdefault(k, {"r": r, "d": d, "fl": distinct, "ps": [], "why": "booked twice"})["ps"].append(q)
    for rec in room_bad.values():
        what = "; ".join(sorted({f"{f.label} ({', '.join(nm.s(s) for s in f.sections)})" for f, _ in rec["fl"]}))
        issues.append(
            Issue(
                "error",
                "room_clash",
                f"Room {nm.r(rec['r'])} {rec['why']} at {when(rec['d'], rec['ps'])}: {what}.",
                [f.id for f, _ in rec["fl"]],
                [[rec["d"], q] for q in sorted(rec["ps"])],
                room=rec["r"],
            )
        )
    for f in good:
        for i, r in enumerate(f.rooms):
            where = f"{f.label} ({', '.join(nm.s(s) for s in f.sections)}) at {grid.slot_name(f.day, f.period)}"
            if not r:
                issues.append(Issue("error", "no_room", f"{where} has no room.", [f.id], [[f.day, f.period]]))
                continue
            room = rooms.get(r)
            if room is None:
                issues.append(Issue("error", "unknown_room", f"{where} uses a room that does not exist.", [f.id], [[f.day, f.period]]))
                continue
            need = f.needs[i] if i < len(f.needs) else 0
            if not (room.shareable and room.type == "lab") and need > room.capacity:
                issues.append(
                    Issue(
                        "error",
                        "room_small",
                        f"{where}: room {room.name} has {room.capacity} seats but {need} students.",
                        [f.id],
                        [[f.day, f.period]],
                        room=r,
                    )
                )

    # 5. teacher availability
    for f in good:
        for t in f.teachers:
            tch = teachers.get(t)
            if tch is None:
                issues.append(Issue("error", "unknown_teacher", f"{f.label} uses a teacher that does not exist.", [f.id]))
                continue
            un = {tuple(s) for s in tch.unavailable}
            av = {tuple(s) for s in tch.avoid}
            hit = [q for q in f.periods() if (f.day, q) in un]
            if hit:
                issues.append(
                    Issue(
                        "error",
                        "teacher_unavailable",
                        f"{nm.t(t)} is marked unavailable at {when(f.day, hit)} but has {f.label}.",
                        [f.id],
                        [[f.day, q] for q in hit],
                        teacher=t,
                    )
                )
            soft = [q for q in f.periods() if (f.day, q) in av]
            if soft:
                issues.append(
                    Issue(
                        "info",
                        "teacher_avoid",
                        f"{nm.t(t)} prefers no class at {when(f.day, soft)} ({f.label}).",
                        [f.id],
                        [[f.day, q] for q in soft],
                        teacher=t,
                    )
                )

    # 6. daily limits
    sec_day: dict[tuple, set] = defaultdict(set)
    tea_day: dict[tuple, set] = defaultdict(set)
    for f in good:
        for q in f.periods():
            for s in f.sections:
                sec_day[(s, f.day)].add(q)
            for t in f.teachers:
                tea_day[(t, f.day)].add(q)
    for (s, d), ps in sec_day.items():
        if len(ps) > st.max_section_periods_per_day:
            issues.append(
                Issue("error", "section_day_limit", f"Section {nm.s(s)} has {len(ps)} periods on {grid.days[d]} (limit {st.max_section_periods_per_day}).", section=s, slots=[[d, q] for q in sorted(ps)])
            )
    for (t, d), ps in tea_day.items():
        if len(ps) > st.max_teacher_periods_per_day:
            issues.append(
                Issue("error", "teacher_day_limit", f"{nm.t(t)} teaches {len(ps)} periods on {grid.days[d]} (limit {st.max_teacher_periods_per_day}).", teacher=t, slots=[[d, q] for q in sorted(ps)])
            )

    # 7. weekly load per teacher
    week: dict[str, int] = defaultdict(int)
    for f in good:
        for t in dict.fromkeys(f.teachers):
            week[t] += f.duration
    for t, h in week.items():
        tch = teachers.get(t)
        if tch and h > teacher_limit(data, tch):
            issues.append(
                Issue("warning", "teacher_week_limit", f"{nm.t(t)} teaches {h} hours a week (limit {teacher_limit(data, tch)} for {tch.cadre}).", teacher=t)
            )

    # 7b. fair hours: nobody should always get the same hour of the day
    from .analysis import same_hour_teachers

    for r in same_hour_teachers(data, good):
        issues.append(Issue("warning", "same_hour", f"{r['name']} gets only period {st.periods[r['peak_periods'][0]].label} in the whole week ({r['peak']} days). Share the hours more evenly.", teacher=r["id"]))

    # 8. completeness
    units = units if units is not None else build_units(data)
    if entries is not None:
        umap = {u.key: u for u in units}
        placed: dict[str, int] = defaultdict(int)
        per_day: dict[tuple, int] = defaultdict(int)
        grp_day: dict[tuple, int] = defaultdict(int)
        for e in entries:
            placed[e.key] += 1
            per_day[(e.key, e.day)] += 1
            u = umap.get(e.key)
            if u and u.group:
                grp_day[(u.group, e.day)] += 1
        for u in units:
            have = placed.get(u.key, 0)
            secs = ", ".join(nm.s(s) for s in u.sections)
            if have < u.count:
                issues.append(Issue("error", "not_placed", f"{u.label} ({secs}): {u.count - have} of {u.count} sessions are not placed.", section=u.sections[0] if u.sections else None))
            elif have > u.count:
                issues.append(Issue("error", "extra", f"{u.label} ({secs}): placed {have} times but needs {u.count}.", section=u.sections[0] if u.sections else None))
        for (key, d), n in per_day.items():
            u = umap.get(key)
            if u and not u.group and n > u.max_per_day:
                issues.append(Issue("error", "same_day", f"{u.label} ({', '.join(nm.s(s) for s in u.sections)}) has {n} sessions on {grid.days[d]} (allowed {u.max_per_day}).", slots=[[d, 0]], section=u.sections[0] if u.sections else None))
        if st.lab_blocks_on_different_days:
            for (g, d), n in grp_day.items():
                if n > 1:
                    sec_id = g.split("|")[0]
                    issues.append(Issue("error", "lab_same_day", f"Section {nm.s(sec_id)}: {n} blocks of the same lab group on {grid.days[d]}.", section=sec_id))
    if hours:
        issues.extend(_hours_issues(data, good, nm))
    return issues


def _hours_issues(data: TermData, flats: list[Flat], nm: Names) -> list[Issue]:
    issues: list[Issue] = []
    expect = requirements(data)
    sections = {s.id: s for s in data.sections}
    actual: dict[tuple, int] = defaultdict(int)
    labels: dict[tuple, str] = {}
    for f in flats:
        for s in f.sections:
            k = (s, f.subject_key, f.batch)
            actual[k] += f.duration
            labels[k] = f.label
    cb_names = {f"cb:{c.id}": c.name for c in data.combined}
    for k in sorted(set(expect) | set(actual), key=lambda x: (nm.s(x[0]), x[1], -1 if x[2] is None else x[2])):
        e, a = expect.get(k, 0), actual.get(k, 0)
        if e == a:
            continue
        s, skey, b = k
        if skey.startswith("sub:"):
            what = nm.subject.get(skey[4:], "?")
        else:
            what = cb_names.get(skey, labels.get(k, skey.split(":", 1)[-1]))
        who = f"Section {nm.s(s)}" + (f" batch {b + 1}" if b is not None else "")
        kind = " lab" if b is not None else ""
        if e == 0:
            issues.append(Issue("warning", "not_in_data", f"{who}: {what}{kind} appears ({a} h) but is not in the allotment data.", section=s))
        else:
            sev = "error"
            if b is not None and sections.get(s):
                msg = f"{who}: {what}{kind} gets {a} h a week, needs {e} h (batches must rotate through every lab)."
            else:
                msg = f"{who}: {what}{kind} gets {a} h a week, needs {e} h."
            issues.append(Issue(sev, "hours", msg, section=s))
    return issues


# ---------------------------------------------------------------- data check


def check_data(data: TermData) -> list[Issue]:
    issues: list[Issue] = []
    grid = TimeGrid(data)
    st = data.settings
    nm = Names(data)
    rooms = {r.id: r for r in data.rooms}
    teachers = {t.id: t for t in data.teachers}
    sections = {s.id: s for s in data.sections}
    subjects = {s.id: s for s in data.subjects}

    def err(code, msg, **kw):
        issues.append(Issue("error", code, msg, **kw))

    # first-year classes taught by other departments (Maths, Physics, ...) may have no teacher named yet
    other_dept: dict[str, list[str]] = defaultdict(list)

    def warn(code, msg, **kw):
        issues.append(Issue("warning", code, msg, **kw))

    # duplicates (import and display rely on unique names)
    for coll, attr, what in (
        (data.rooms, "name", "room"),
        (data.teachers, "name", "teacher"),
        (data.sections, "name", "section"),
        (data.subjects, "code", "subject code"),
        (data.combined, "name", "combined activity"),
    ):
        seen: dict[str, int] = {}
        for x in coll:
            k = getattr(x, attr).strip().lower()
            seen[k] = seen.get(k, 0) + 1
        for k, n in seen.items():
            if n > 1:
                err("duplicate", f"The {what} '{k}' is entered {n} times.")
    shorts: dict[str, int] = defaultdict(int)
    for t in data.teachers:
        if t.short:
            shorts[t.short.lower()] += 1
    for k, n in shorts.items():
        if n > 1:
            err("duplicate", f"Teacher short name '{k}' is used {n} times.")

    lecture_halls = [r for r in data.rooms if r.type == "lecture" and r.common]
    labs = [r for r in data.rooms if r.type == "lab"]

    for t in data.teachers:
        for d, p in t.unavailable + t.avoid:
            if d >= grid.D or p >= grid.P:
                err("bad_slot", f"Teacher {nm.t(t.id)} has a blocked slot outside the week grid.", teacher=t.id)
                break

    if any(d >= grid.D or p >= grid.P for d, p in st.closed):
        err("bad_slot", "Settings: a no-class (half day) slot is outside the week grid.")
    for s in data.sections:
        if any(d >= grid.D or p >= grid.P for d, p in s.blocked):
            err("bad_slot", f"Section {s.name} has a blocked slot outside the week grid.", section=s.id)
        if s.home_room and (s.home_room not in rooms or rooms[s.home_room].type != "lecture"):
            err("bad_ref", f"Section {s.name}: home room must be an existing lecture hall.", section=s.id)

    def check_teachers(where, ids, sec=None):
        for t in ids:
            if t not in teachers:
                err("bad_ref", f"{where}: a teacher no longer exists.", section=sec)

    def check_time(where, duration, sessions, max_per_day, fixed, sec=None, tids=(), secs=(), allow_closed=False):
        secs = list(secs) or ([sec] if sec else [])
        starts = grid.starts(duration)
        if not starts:
            err("no_start", f"{where}: a {duration}-period class does not fit anywhere in a day (check periods and breaks).", section=sec)
            return
        if sessions > grid.D * max_per_day:
            err("too_many", f"{where}: {sessions} sessions a week but only {grid.D} days x {max_per_day} per day.", section=sec)
        else:
            open_days = [d for d in range(grid.D) if any(grid.open_for(secs, d, p, duration, allow_closed) for p in starts)]
            if sessions > len(open_days) * max_per_day:
                err("too_many", f"{where}: needs {sessions} sessions but only {len(open_days)} day(s) have a free {duration}-period slot (half days / blocked periods).", section=sec)
        for d, p in fixed:
            if d >= grid.D or not grid.valid_start(p, duration):
                err("bad_fixed", f"{where}: fixed slot {grid.slot_name(d, p) if d < grid.D and p < grid.P else (d, p)} is not a valid start.", section=sec)
            elif not grid.open_for(secs, d, p, duration, allow_closed):
                err("bad_fixed", f"{where}: fixed slot {grid.slot_name(d, p)} is in no-class time (half day / blocked).", section=sec)
            for t in tids:
                tch = teachers.get(t)
                if tch and any([d, q] in tch.unavailable for q in range(p, p + duration)):
                    err("bad_fixed", f"{where}: fixed slot is when {nm.t(t)} is unavailable.", section=sec)
        if len(fixed) > sessions:
            err("bad_fixed", f"{where}: more fixed slots than sessions.", section=sec)

    # lab assistants / technical staff may only be allotted to laboratory sessions
    lab_staff = {t.id for t in data.teachers if t.cadre.strip().lower() in ("lab staff", "lab assistant", "technical staff")}
    for a in data.allotments:
        if a.kind != "practical":
            for t in a.teachers:
                if t in lab_staff:
                    sec, sub = sections.get(a.section), subjects.get(a.subject)
                    err("lab_staff_theory", f"{nm.t(t)} is lab staff and cannot take the {a.kind} {sub.code if sub else '?'} for section {sec.name if sec else '?'}; lab staff only assist in labs.", teacher=t)
    for c in data.combined:
        for t in c.teachers:
            if t in lab_staff:
                err("lab_staff_theory", f"{nm.t(t)} is lab staff and cannot take the shared class '{c.name}'.", teacher=t)
    for gkey, items in lab_groups(data).items():
        for it in items:
            if it.teachers and all(t in lab_staff for t in it.teachers):
                sec, sub = sections.get(it.section), subjects.get(it.subject)
                warn("lab_no_faculty", f"Lab {sub.code if sub else '?'} for section {sec.name if sec else '?'} has only lab staff; add the faculty member in charge.", section=it.section)

    for a in data.allotments:
        sec = sections.get(a.section)
        sub = subjects.get(a.subject)
        where = f"Allotment {sec.name if sec else '?'} / {sub.code if sub else '?'}"
        if not sec or not sub:
            err("bad_ref", f"{where}: section or subject no longer exists.")
            continue
        check_teachers(where, a.teachers, sec.id)
        if not a.teachers and is_first_year(sec.semester):
            other_dept[sec.id].append(sub.short or sub.code)
        elif not a.teachers:
            warn("no_teacher", f"{where} ({a.kind}) has no teacher.", section=sec.id)
        check_time(where, a.duration, a.sessions, a.max_per_day, a.fixed, sec.id, a.teachers)
        if a.rooms:
            opts = [rooms[r] for r in a.rooms if r in rooms]
            if len(opts) != len(a.rooms):
                err("bad_ref", f"{where}: a room option no longer exists.", section=sec.id)
            if not any(r.capacity >= sec.strength for r in opts):
                err("no_room", f"{where}: no room option seats {sec.strength} students.", section=sec.id)
        elif not any(r.capacity >= sec.strength for r in lecture_halls):
            err("no_room", f"{where}: no lecture hall seats {sec.strength} students.", section=sec.id)

    for gkey, items in lab_groups(data).items():
        sec = sections.get(items[0].section)
        where = f"Lab group {sec.name if sec else '?'} {items[0].group}"
        if not sec:
            err("bad_ref", f"{where}: section no longer exists.")
            continue
        durs = {i.duration for i in items}
        if len(durs) > 1:
            err("lab_duration", f"{where}: all labs in one rotation group must have the same length.", section=sec.id)
        from .expand import batch_sizes

        need = max(batch_sizes(sec.strength, sec.batches))
        for it in items:
            sub = subjects.get(it.subject)
            if not sub:
                err("bad_ref", f"{where}: a subject no longer exists.", section=sec.id)
            check_teachers(where, it.teachers, sec.id)
            if not it.teachers and is_first_year(sec.semester):
                other_dept[sec.id].append(f"{sub.short or sub.code if sub else '?'} lab")
            elif not it.teachers:
                warn("no_teacher", f"{where}: {sub.code if sub else '?'} lab has no teacher.", section=sec.id)
            opts = [rooms[r] for r in it.rooms if r in rooms] if it.rooms else labs
            if it.rooms and len(opts) != len(it.rooms):
                err("bad_ref", f"{where}: a lab option no longer exists.", section=sec.id)
            if not any(r.capacity >= need for r in opts):
                err("no_room", f"{where}: no lab option seats a batch of {need}.", section=sec.id)
        n = max(len(items), sec.batches)
        check_time(where, max(durs), n, 1, [], sec.id)
        if st.lab_blocks_on_different_days and n > grid.D:
            err("too_many", f"{where}: {n} blocks cannot be on different days of a {grid.D}-day week.", section=sec.id)
        if len(items) < sec.batches:
            issues.append(Issue("info", "idle_batch", f"{where}: {sec.batches} batches but {len(items)} lab(s); some batches will be free in some blocks.", section=sec.id))
        if len(items) == sec.batches:
            seen_t: dict[str, int] = defaultdict(int)
            for it in items:
                for t in set(it.teachers):
                    seen_t[t] += 1
            for t, c in seen_t.items():
                if c > 1:
                    err("lab_teacher_twice", f"{where}: {nm.t(t)} is listed for {c} labs that run at the same time.", section=sec.id, teacher=t)

    for c in data.combined:
        where = f"Combined '{c.name}'"
        if not c.sections:
            err("bad_ref", f"{where} has no sections.")
        if any(s not in sections for s in c.sections):
            err("bad_ref", f"{where}: a section no longer exists.")
        if c.subject and c.subject not in subjects:
            err("bad_ref", f"{where}: subject no longer exists.")
        check_teachers(where, c.teachers)
        if any(r not in rooms for r in c.rooms):
            err("bad_ref", f"{where}: a room no longer exists.")
        if len(set(c.rooms)) != len(c.rooms):
            err("bad_ref", f"{where}: the same room is listed twice.")
        check_time(where, c.duration, c.sessions, c.max_per_day, c.fixed, None, c.teachers, c.sections, c.allow_closed)
        total = sum(sections[s].strength for s in c.sections if s in sections)
        nrooms = len(c.rooms) + c.halls
        per_room = c.seats_per_room or (-(-total // nrooms) if nrooms else 0)
        for r in c.rooms:
            if r in rooms and rooms[r].capacity < per_room:
                err("no_room", f"{where}: room {rooms[r].name} seats {rooms[r].capacity}, but {per_room} students go there ({total} shared over {nrooms} rooms).")
        if c.halls:
            big = [h for h in lecture_halls if h.capacity >= per_room and h.id not in c.rooms]
            if len(big) < c.halls:
                err("no_room", f"{where}: needs {c.halls} free lecture hall(s) seating {per_room}, only {len(big)} exist.")

    if issues and any(i.severity == "error" and i.code == "bad_ref" for i in issues):
        return issues  # the counts below would be misleading

    units = build_units(data)

    # loads per section
    sec_load: dict[str, int] = defaultdict(int)
    for u in units:
        for s in u.sections:
            sec_load[s] += u.duration * u.count
    for s in data.sections:
        h = sec_load.get(s.id, 0)
        cap = 0
        for d in range(grid.D):
            open_p = sum(1 for q in range(grid.P) if grid.open_for([s.id], d, q, 1))
            cap += min(open_p, st.max_section_periods_per_day)
        if h > cap:
            err("section_overload", f"Section {s.name} needs {h} periods a week but only {cap} are open (check half days, blocked periods and the daily limit).", section=s.id)

    # loads per teacher
    loads = teacher_loads(data)
    for t in data.teachers:
        h = loads[t.id]["total"]
        free = sum(1 for d in range(grid.D) for q in range(grid.P) if (d, q) not in grid.closed and [d, q] not in t.unavailable)
        cap = min(free, grid.D * st.max_teacher_periods_per_day)
        if h > cap:
            err("teacher_overload", f"{nm.t(t.id)} must teach {h} periods but only {cap} are possible.", teacher=t.id)
        elif h > teacher_limit(data, t):
            warn("teacher_week_limit", f"{nm.t(t.id)} has {h} hours a week (limit {teacher_limit(data, t)} for {t.cadre}).", teacher=t.id)

    for du in data.duties:
        where = f"First-year duty {du.subject}" + (f" ({du.group})" if du.group else "")
        if not du.teachers:
            warn("duty_no_teacher", f"{where} has no teacher.")
        for t in du.teachers:
            if t not in teachers:
                err("bad_ref", f"{where}: a teacher no longer exists.")
        if not du.slots:
            warn("duty_no_time", f"{where} has no day and period.")
        for d, p in du.slots:
            if d >= grid.D or p >= grid.P or p + du.duration > grid.P:
                err("bad_slot", f"{where}: {d + 1}/{p + 1} is outside the week grid.")
                continue
            for t in du.teachers:
                tch = teachers.get(t)
                if tch and any([d, q] in tch.unavailable for q in range(p, p + du.duration)):
                    warn("duty_unavailable", f"{where}: {nm.t(t)} is marked unavailable at {grid.slot_name(d, p)}.", teacher=t)

    for s_id, what in other_dept.items():
        issues.append(Issue("info", "other_dept", f"I sem {nm.s(s_id)}: {', '.join(dict.fromkeys(what))} have no teacher named "
                            "(taught by other departments; only CSE staff are allotted for now).", section=s_id))

    # lecture hall demand
    pool = sum(u.duration * u.count for u in units for r in u.reqs if r.pool and r.active)
    explicit_lec = sum(
        u.duration * u.count
        for u in units
        for r in u.reqs
        if not r.pool and r.active and len(r.candidates) == 1 and r.candidates[0] in rooms and rooms[r.candidates[0]].type == "lecture" and rooms[r.candidates[0]].common
    )
    cap = len(lecture_halls) * grid.D * grid.P
    if pool + explicit_lec > cap:
        err("hall_overload", f"Classes need {pool + explicit_lec} hall-periods a week but {len(lecture_halls)} halls give only {cap}.")

    # single-option rooms
    fixed_room_load: dict[str, int] = defaultdict(int)
    for u in units:
        for r in u.reqs:
            if r.active and not r.pool and len(r.candidates) == 1:
                fixed_room_load[r.candidates[0]] += u.duration * u.count
    for rid, h in fixed_room_load.items():
        rm = rooms.get(rid)
        if rm and not rm.shareable and h > grid.D * grid.P:
            err("room_overload", f"Room {rm.name} is the only option for {h} periods a week but has {grid.D * grid.P}.", room=rid)

    # L-T-P vs allotment (warnings only; schemes are messy)
    got: dict[tuple, list[int]] = defaultdict(lambda: [0, 0, 0])
    for a in data.allotments:
        i = {"lecture": 0, "tutorial": 1, "practical": 2}[a.kind]
        got[(a.section, a.subject)][i] += a.sessions * a.duration
    for it in data.labs:
        got[(it.section, it.subject)][2] += it.duration
    for (s, sub_id), (l, t, p) in got.items():
        sub = subjects.get(sub_id)
        if not sub or (sub.L + sub.T + sub.P) == 0:
            continue
        if (l, t, p) != (sub.L, sub.T, sub.P):
            warn(
                "ltp",
                f"Section {nm.s(s)} {sub.code}: timetable gives L-T-P {l}-{t}-{p} (lab per batch), scheme says {sub.L}-{sub.T}-{sub.P}.",
                section=s,
            )
    return issues


# ---------------------------------------------------------------- summaries


def summarize(data: TermData, flats: list[Flat]) -> dict:
    grid = TimeGrid(data)
    nm = Names(data)
    teachers = {t.id: t for t in data.teachers}
    load: dict[str, dict] = {
        t.id: {"lecture": 0, "lab": 0, "other": 0, "outside": 0, "days": [0] * grid.D} for t in data.teachers
    }
    for f in flats:
        if not (0 <= f.day < grid.D):
            continue
        kind = "outside" if f.src == "duty" else "lab" if f.batch is not None or f.src == "lab" else ("other" if f.src == "cb" else "lecture")
        for t in dict.fromkeys(f.teachers):
            if t in load:
                load[t][kind] += f.duration
                load[t]["days"][f.day] += f.duration
    teacher_rows = []
    for t in data.teachers:
        v = load[t.id]
        total = v["lecture"] + v["lab"] + v["other"] + v["outside"]
        teacher_rows.append(
            {
                "id": t.id,
                "name": t.name,
                "short": t.short,
                "cadre": t.cadre,
                "lecture": v["lecture"],
                "lab": v["lab"],
                "other": v["other"],
                "outside": v["outside"],
                "total": total,
                "limit": teacher_limit(data, teachers[t.id]),
                "days": v["days"],
            }
        )
    used: dict[str, set] = defaultdict(set)
    for f in flats:
        for r in f.rooms:
            if r:
                for q in f.periods():
                    used[r].add((f.day, q))
    total_slots = grid.D * grid.P
    room_rows = [
        {
            "id": r.id,
            "name": r.name,
            "type": r.type,
            "used": len(used.get(r.id, ())),
            "slots": total_slots,
            "percent": round(100 * len(used.get(r.id, ())) / total_slots) if total_slots else 0,
        }
        for r in data.rooms
    ]
    busy: dict[str, set] = defaultdict(set)
    for f in flats:
        for s in f.sections:
            for q in f.periods():
                busy[s].add((f.day, q))
    section_rows = [
        {"id": s.id, "name": s.name, "busy": len(busy.get(s.id, ())), "free": total_slots - len(busy.get(s.id, ()))}
        for s in data.sections
    ]
    # peak demand per period: how many lecture halls / labs in use
    peak = []
    for d in range(grid.D):
        row = []
        for q in range(grid.P):
            halls = sum(1 for r in data.rooms if r.type == "lecture" and (d, q) in used.get(r.id, ()))
            labs = sum(1 for r in data.rooms if r.type == "lab" and (d, q) in used.get(r.id, ()))
            row.append({"halls": halls, "labs": labs})
        peak.append(row)
    return {"teachers": teacher_rows, "rooms": room_rows, "sections": section_rows, "peak": peak}


def scorecard(data: TermData, flats: list[Flat], issues: list[Issue]) -> list[dict]:
    """Measures used to compare two timetables. 'better' says which direction is good."""
    grid = TimeGrid(data)
    by = defaultdict(int)
    for i in issues:
        by[(i.severity, i.code)] += 1

    def n(*codes, sev="error"):
        return sum(by[(sev, c)] for c in codes)

    def gaps(key):
        busy: dict[tuple, set] = defaultdict(set)
        for f in flats:
            for who in key(f):
                for q in f.periods():
                    busy[(who, f.day)].add(q)
        total = 0
        for ps in busy.values():
            if len(ps) > 1:
                total += (max(ps) - min(ps) + 1) - len(ps)
        return total

    last = grid.P - 1
    last_use = sum(len(f.sections) for f in flats if f.batch in (None, 0) and f.period + f.duration - 1 == last)
    same_day = defaultdict(int)
    for f in flats:
        if f.batch is None and f.src in ("al", "raw"):
            for s in f.sections:
                same_day[(s, f.day, f.subject_key)] += 1
    repeats = sum(v - 1 for v in same_day.values() if v > 1)
    summ = summarize(data, flats)
    over = sum(1 for t in summ["teachers"] if t["total"] > t["limit"])
    heavy_days = sum(1 for t in summ["teachers"] for x in t["days"] if x > data.settings.max_teacher_periods_per_day)
    labs = [r for r in summ["rooms"] if r["type"] == "lab"]
    lab_use = round(sum(r["percent"] for r in labs) / len(labs)) if labs else 0
    closed_ok = {c.id for c in data.combined if c.allow_closed}
    halfday = 0
    for f in flats:
        cb = f.unit[3:] if f.unit.startswith("cb:") else (f.subject_key[3:] if f.subject_key.startswith("cb:") else None)
        if cb not in closed_ok and any((f.day, q) in grid.closed for q in f.periods()):
            halfday += 1
    last_lect = sum(1 for f in flats if f.batch is None and f.duration == 1 and f.period == last and f.src in ("al", "raw"))
    lecture_rooms = {r.id for r in data.rooms if r.type == "lecture"}
    halls: dict[tuple, set] = defaultdict(set)
    for f in flats:
        if f.batch is None and len(f.sections) == 1:
            for r in f.rooms:
                if r in lecture_rooms:
                    halls[(f.sections[0], f.day)].add(r)
    hall_moves = sum(len(v) - 1 for v in halls.values() if v)
    rows = [
        ("Total errors (rules broken)", sum(v for (s, _), v in by.items() if s == "error"), "low"),
        ("Teacher in two places at once", n("teacher_clash"), "low"),
        ("Room / lab booked twice", n("room_clash"), "low"),
        ("Section has two classes at once", n("section_clash"), "low"),
        ("Lab batches not rotating / wrong hours", n("hours"), "low"),
        ("Class without a room", n("no_room"), "low"),
        ("Classes not placed", n("not_placed"), "low"),
        ("Teachers over weekly limit", over, "low"),
        ("Teacher-days over the daily limit", heavy_days, "low"),
        ("Teachers who always get the same hour", n("same_hour", sev="warning"), "low"),
        ("Student free periods between classes", gaps(lambda f: f.sections), "low"),
        ("Teacher free periods between classes", gaps(lambda f: f.teachers), "low"),
        ("Same subject twice on one day", repeats, "low"),
        ("Classes in the last period", last_use, "low"),
        ("Single lectures in the last period", last_lect, "low"),
        ("Regular classes in half-day periods", halfday, "low"),
        ("Hall changes within a day (sections)", hall_moves, "low"),
        ("Average lab use %", lab_use, "info"),
        ("Warnings", sum(v for (s, _), v in by.items() if s == "warning"), "low"),
    ]
    return [{"label": a, "value": b, "better": c} for a, b, c in rows]


def counts(issues: list[Issue]) -> dict:
    c = {"error": 0, "warning": 0, "info": 0}
    for i in issues:
        c[i.severity] = c.get(i.severity, 0) + 1
    return c
