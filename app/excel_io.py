"""Excel import / export.

* Data workbook: one sheet per kind of data. Export and import use the same
  layout, so the coordinator can keep working in Excel.
* Hand-made timetable workbook: one row per class, for checking an existing
  timetable without retyping it into the app.
* Timetable export: master grid in the college format, one sheet per section,
  teacher and room, workload and room-use sheets, and a flat list for ERPs.
"""
from __future__ import annotations

import csv
import io
import re
from collections import defaultdict
from typing import Any, Optional

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from pydantic import ValidationError

from .checker import Flat, Names
from .expand import TimeGrid
from .models import (
    Allotment,
    Combined,
    Duty,
    LabItem,
    RawRow,
    Room,
    Section,
    Subject,
    Teacher,
    TermData,
)

THIN = Side(style="thin", color="999999")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
HEAD = PatternFill("solid", fgColor="DDE4EE")
LAB = PatternFill("solid", fgColor="E8F1E4")
BAD = PatternFill("solid", fgColor="F8D0D0")
WRAP = Alignment(wrap_text=True, vertical="center", horizontal="center")
LEFT = Alignment(wrap_text=True, vertical="top", horizontal="left")

SPLIT = re.compile(r"\s*[,;/]\s*")


from .errors import ImportErrors  # noqa: E402,F401  (re-exported)


def _norm(s: Any) -> str:
    s = "" if s is None else str(s)
    s = re.sub(r"^(dr|prof|mr|mrs|ms|smt|sri|shri)\.?\s+", "", s.strip(), flags=re.I)
    return re.sub(r"\s+", " ", s).strip().lower()


def _cell(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip()


def _int(v: Any, default: Optional[int] = None) -> Optional[int]:
    s = _cell(v)
    if s == "":
        return default
    try:
        return int(float(s))
    except ValueError:
        raise ValueError(f"'{s}' is not a whole number")


def _bool(v: Any) -> bool:
    return _cell(v).lower() in ("y", "yes", "true", "1", "x")


def _list(v: Any) -> list[str]:
    s = _cell(v)
    return [x for x in SPLIT.split(s) if x] if s else []


# ----------------------------------------------------------------- slots


def parse_slots(text: str, data: TermData) -> list[list[int]]:
    """'Mon P1, Tue P3-P5, Sat' -> [[0,0],[1,2],[1,3],[1,4],[5,0..]]"""
    st = data.settings
    out: list[list[int]] = []
    for tok in re.split(r"\s*[,;]\s*", text or ""):
        tok = tok.strip()
        if not tok:
            continue
        m = re.match(r"^([A-Za-z]+)\s*(.*)$", tok)
        if not m:
            raise ValueError(f"cannot read slot '{tok}'")
        day = _day_index(m.group(1), st.days)
        rest = m.group(2).strip()
        if not rest:
            ps = list(range(len(st.periods)))
        else:
            parts = re.split(r"\s*-\s*", rest)
            a = _period_index(parts[0], st)
            b = _period_index(parts[-1], st)
            if b < a:
                a, b = b, a
            ps = list(range(a, b + 1))
        for p in ps:
            if [day, p] not in out:
                out.append([day, p])
    return out


def _day_index(s: str, days: list[str]) -> int:
    s = s.strip().lower()
    for i, d in enumerate(days):
        if d.lower() == s or d.lower()[:3] == s[:3]:
            return i
    raise ValueError(f"unknown day '{s}'")


def _period_index(s: str, st) -> int:
    s = s.strip()
    num = re.sub(r"^p\s*", "", s, flags=re.I)
    if num.isdigit():
        i = int(num) - 1
        if 0 <= i < len(st.periods):
            return i
        raise ValueError(f"period {num} does not exist")
    for i, p in enumerate(st.periods):
        if p.label.lower() in (s.lower(), num.lower()):
            return i
    raise ValueError(f"unknown period '{s}'")


def format_slots(slots: list[list[int]], data: TermData) -> str:
    st = data.settings
    by_day: dict[int, list[int]] = defaultdict(list)
    for d, p in slots:
        by_day[d].append(p)
    out = []
    for d in sorted(by_day):
        ps = sorted(by_day[d])
        dn = st.days[d] if d < len(st.days) else f"Day{d + 1}"
        if len(ps) == len(st.periods):
            out.append(dn)
            continue
        run = [ps[0]]
        for p in ps[1:] + [None]:
            if p is not None and p == run[-1] + 1:
                run.append(p)
                continue
            out.append(f"{dn} P{run[0] + 1}" + (f"-P{run[-1] + 1}" if len(run) > 1 else ""))
            if p is not None:
                run = [p]
    return ", ".join(out)


# ------------------------------------------------------------- resolvers


class Resolver:
    def __init__(self, data: TermData):
        self.data = data
        self.teacher: dict[str, str] = {}
        for t in data.teachers:
            self.teacher[_norm(t.name)] = t.id
            if t.short:
                self.teacher.setdefault(_norm(t.short), t.id)
        self.room = {_norm(r.name): r.id for r in data.rooms}
        self.section = {_norm(s.name): s.id for s in data.sections}
        self.subject: dict[str, str] = {}
        for s in data.subjects:
            self.subject[_norm(s.code)] = s.id
        for s in data.subjects:
            if s.short:
                self.subject.setdefault(_norm(s.short), s.id)
            if s.name:
                self.subject.setdefault(_norm(s.name), s.id)
        self.combined = {_norm(c.name): c.id for c in data.combined}

    def one(self, kind: str, name: str, required: bool = True) -> Optional[str]:
        if not _cell(name):
            if required:
                raise ValueError(f"{kind} is empty")
            return None
        got = getattr(self, kind).get(_norm(name))
        if got is None:
            raise ValueError(f"unknown {kind} '{name}'")
        return got

    def many(self, kind: str, value: Any) -> list[str]:
        return [self.one(kind, x) for x in _list(value)]


# --------------------------------------------------------- data workbook

DATA_SHEETS = {
    "Rooms": ["Name", "Type (lecture/lab)", "Capacity", "Shareable lab (yes/no)", "Notes", "Common hall (yes/no; no = only when a class names it, e.g. First-year Block)"],
    "Teachers": ["Name", "Short", "Cadre", "Max hours/week", "Unavailable (e.g. Mon P1-P3, Sat)", "Prefer not (same format)", "Notes", "Designation", "Department"],
    "Sections": ["Name", "Semester", "Branch", "Students", "Lab batches", "Home hall", "Blocked periods (e.g. Sat P5-P7)", "IA test halls", "USNs (roll order, comma separated)"],
    "Subjects": ["Code", "Name", "Short", "L", "T", "P"],
    "Allotments": ["Section", "Subject code", "Teachers", "Kind (lecture/tutorial/practical)", "Times/week", "Periods each", "Room options (blank = any hall)", "Max per day", "Fixed start slots"],
    "Labs": ["Section", "Group", "Subject code", "Teachers", "Lab options (blank = any lab)", "Periods each"],
    "Combined": ["Name", "Subject code", "Sections", "Teachers", "Rooms (all used)", "Extra halls", "Seats per room", "Periods each", "Times/week", "Max per day", "Fixed start slots", "May use half day (yes/no)"],
    "First-year duties": ["Teachers", "Subject", "Class (section, branch)", "Room", "Kind (lecture/lab)", "Periods each", "Start slots (e.g. Mon P2, Tue P4)", "Note"],
}

README = [
    "How to use this workbook",
    "",
    "Fill one row per item. Lists (teachers, rooms, sections) are separated by commas.",
    "Teachers may be written by full name or short name. Subjects by code.",
    "Slots look like: Mon P1, Tue P3-P5, Sat (whole day).",
    "Labs: rows with the same Section and Group form one batch-rotation group.",
    "  Each block, every batch does a different lab at the same time; over the week",
    "  every batch does every lab once. Example: CN + AIML lab for 5A -> two rows, group A.",
    "Combined: activities shared by several sections at once (electives, projects, NSS, COE).",
    "First-year duties: classes our faculty take for other departments' first-year sections at times",
    "  fixed by the Vice Principal's timetable. The timetable is planned around them.",
    "Importing replaces rooms, teachers, sections, subjects, allotments, labs and combined.",
    "Settings (days, periods, breaks, limits) are kept from the app.",
]


def _write_sheet(ws, header: list[str], rows: list[list[Any]]):
    ws.append(header)
    for c in ws[1]:
        c.font = Font(bold=True)
        c.fill = HEAD
    for r in rows:
        ws.append(r)
    for i, h in enumerate(header, 1):
        width = max([len(str(h))] + [len(str(r[i - 1])) for r in rows if i - 1 < len(r)])
        ws.column_dimensions[get_column_letter(i)].width = min(60, max(10, width + 2))
    ws.freeze_panes = "A2"


def export_data(data: TermData) -> bytes:
    nm = Names(data)
    rooms = {r.id: r.name for r in data.rooms}
    subj = {s.id: s.code for s in data.subjects}
    tname = {t.id: t.name for t in data.teachers}

    def tl(ids):
        return ", ".join(tname.get(i, "?") for i in ids)

    def rl(ids):
        return ", ".join(rooms.get(i, "?") for i in ids)

    wb = Workbook()
    ws = wb.active
    ws.title = "README"
    for line in README:
        ws.append([line])
    ws.column_dimensions["A"].width = 100
    sheets = {
        "Rooms": [[r.name, r.type, r.capacity, "yes" if r.shareable else "no", r.notes, "yes" if r.common else "no"] for r in data.rooms],
        "Teachers": [
            [t.name, t.short, t.cadre, "" if t.max_hours is None else t.max_hours, format_slots(t.unavailable, data), format_slots(t.avoid, data), t.notes, t.designation, t.department]
            for t in data.teachers
        ],
        "Sections": [[s.name, s.semester, s.branch, s.strength, s.batches, rooms.get(s.home_room, "") if s.home_room else "", format_slots(s.blocked, data), ", ".join(rooms.get(x, "") for x in s.test_rooms), ", ".join(s.usns)] for s in data.sections],
        "Subjects": [[s.code, s.name, s.short, s.L, s.T, s.P] for s in data.subjects],
        "Allotments": [
            [nm.s(a.section), subj.get(a.subject, "?"), tl(a.teachers), a.kind, a.sessions, a.duration, rl(a.rooms), a.max_per_day, format_slots(a.fixed, data)]
            for a in data.allotments
        ],
        "Labs": [[nm.s(l.section), l.group, subj.get(l.subject, "?"), tl(l.teachers), rl(l.rooms), l.duration] for l in data.labs],
        "Combined": [
            [c.name, subj.get(c.subject, "") if c.subject else "", ", ".join(nm.s(s) for s in c.sections), tl(c.teachers), rl(c.rooms), c.halls,
             c.seats_per_room or "", c.duration, c.sessions, c.max_per_day, format_slots(c.fixed, data), "yes" if c.allow_closed else "no"]
            for c in data.combined
        ],
        "First-year duties": [
            [tl(d.teachers), d.subject, d.group, d.where, d.kind, d.duration, format_slots(d.slots, data), d.notes] for d in data.duties
        ],
    }
    for name, header in DATA_SHEETS.items():
        _write_sheet(wb.create_sheet(name), header, sheets[name])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _rows(wb, name: str):
    if name not in wb.sheetnames:
        return []
    ws = wb[name]
    out = []
    for i, row in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
        if row is None or all(_cell(v) == "" for v in row):
            continue
        row = list(row) + [None] * 20
        out.append((i, row))
    return out


def import_data(current: TermData, content: bytes) -> TermData:
    try:
        wb = load_workbook(io.BytesIO(content), data_only=True, read_only=True)
    except Exception as e:  # noqa: BLE001
        raise ImportErrors([f"Could not open the file as an Excel workbook ({e})."])
    errors: list[str] = []
    old_rooms = {_norm(r.name): r.id for r in current.rooms}
    old_teachers = {_norm(t.name): t.id for t in current.teachers}
    old_sections = {_norm(s.name): s.id for s in current.sections}
    old_subjects = {_norm(s.code): s.id for s in current.subjects}
    old_combined = {_norm(c.name): c.id for c in current.combined}
    old_allot = {(a.section, a.subject, a.kind): a.id for a in current.allotments}
    old_labs = {(l.section, l.group, l.subject): l.id for l in current.labs}

    new = TermData(settings=current.settings)

    def guard(sheet, row, fn):
        try:
            fn()
        except ValidationError as e:
            msgs = "; ".join(f"{'.'.join(str(x) for x in er['loc'])}: {er['msg']}" for er in e.errors())
            errors.append(f"{sheet} row {row}: {msgs}")
        except ValueError as e:
            errors.append(f"{sheet} row {row}: {e}")

    def add_room(row):
        name = _cell(row[0])
        kw = dict(name=name, type=(_cell(row[1]).lower() or "lecture"), capacity=_int(row[2], 60), shareable=_bool(row[3]), notes=_cell(row[4]),
                  common=True if len(row) < 6 or _cell(row[5]) == "" else _bool(row[5]))
        if old_rooms.get(_norm(name)):
            kw["id"] = old_rooms[_norm(name)]
        new.rooms.append(Room(**kw))

    for i, row in _rows(wb, "Rooms"):
        guard("Rooms", i, lambda: add_room(row))

    # teachers need slots; settings are known already
    def add_teacher(row):
        name = _cell(row[0])
        kw = dict(name=name, short=_cell(row[1]), cadre=_cell(row[2]) or "Assistant Professor", max_hours=_int(row[3]),
                  unavailable=parse_slots(_cell(row[4]), new), avoid=parse_slots(_cell(row[5]), new), notes=_cell(row[6]),
                  designation=_cell(row[7]), department=_cell(row[8]))
        if old_teachers.get(_norm(name)):
            kw["id"] = old_teachers[_norm(name)]
        new.teachers.append(Teacher(**kw))

    for i, row in _rows(wb, "Teachers"):
        guard("Teachers", i, lambda: add_teacher(row))

    room_res = Resolver(new)

    def add_section(row):
        name = _cell(row[0])
        kw = dict(name=name, semester=_cell(row[1]), branch=_cell(row[2]), strength=_int(row[3], 60), batches=_int(row[4], 2),
                  home_room=room_res.one("room", row[5], required=False), blocked=parse_slots(_cell(row[6]), new),
                  test_rooms=room_res.many("room", row[7]), usns=[u for u in re.split(r"[\s,;]+", _cell(row[8])) if u])
        if old_sections.get(_norm(name)):
            kw["id"] = old_sections[_norm(name)]
        new.sections.append(Section(**kw))

    for i, row in _rows(wb, "Sections"):
        guard("Sections", i, lambda: add_section(row))

    def add_subject(row):
        code = _cell(row[0])
        kw = dict(code=code, name=_cell(row[1]), short=_cell(row[2]), L=_int(row[3], 0), T=_int(row[4], 0), P=_int(row[5], 0))
        if old_subjects.get(_norm(code)):
            kw["id"] = old_subjects[_norm(code)]
        new.subjects.append(Subject(**kw))

    for i, row in _rows(wb, "Subjects"):
        guard("Subjects", i, lambda: add_subject(row))

    res = Resolver(new)

    def add_allot(row):
        sec = res.one("section", row[0])
        sub = res.one("subject", row[1])
        kind = (_cell(row[3]) or "lecture").lower()
        kw = dict(section=sec, subject=sub, teachers=res.many("teacher", row[2]), kind=kind, sessions=_int(row[4], 1),
                  duration=_int(row[5], 1), rooms=res.many("room", row[6]), max_per_day=_int(row[7], 1), fixed=parse_slots(_cell(row[8]), new))
        k = (sec, sub, kind)
        if k in old_allot:
            kw["id"] = old_allot.pop(k)
        new.allotments.append(Allotment(**kw))

    for i, row in _rows(wb, "Allotments"):
        guard("Allotments", i, lambda: add_allot(row))

    def add_lab(row):
        sec = res.one("section", row[0])
        sub = res.one("subject", row[2])
        group = _cell(row[1]) or "A"
        kw = dict(section=sec, group=group, subject=sub, teachers=res.many("teacher", row[3]), rooms=res.many("room", row[4]), duration=_int(row[5], 2))
        k = (sec, group, sub)
        if k in old_labs:
            kw["id"] = old_labs.pop(k)
        new.labs.append(LabItem(**kw))

    for i, row in _rows(wb, "Labs"):
        guard("Labs", i, lambda: add_lab(row))

    def add_comb(row):
        name = _cell(row[0])
        kw = dict(name=name, subject=res.one("subject", row[1], required=False), sections=res.many("section", row[2]),
                  teachers=res.many("teacher", row[3]), rooms=res.many("room", row[4]), halls=_int(row[5], 0), seats_per_room=_int(row[6]),
                  duration=_int(row[7], 1), sessions=_int(row[8], 1), max_per_day=_int(row[9], 1), fixed=parse_slots(_cell(row[10]), new), allow_closed=_bool(row[11]))
        if old_combined.get(_norm(name)):
            kw["id"] = old_combined[_norm(name)]
        new.combined.append(Combined(**kw))

    for i, row in _rows(wb, "Combined"):
        guard("Combined", i, lambda: add_comb(row))

    old_duties: dict[tuple, list[str]] = {}
    for d in current.duties:
        old_duties.setdefault((_norm(d.subject), _norm(d.group), d.kind, d.duration), []).append(d.id)

    def add_duty(row):
        kind = _cell(row[4]).lower() or "lecture"
        kind = "lab" if kind.startswith("lab") else "lecture"
        same = old_duties.get((_norm(_cell(row[1])), _norm(_cell(row[2])), kind, _int(row[5], 1)))
        extra = {"id": same.pop(0)} if same else {}
        new.duties.append(Duty(**extra, teachers=res.many("teacher", row[0]), subject=_cell(row[1]), group=_cell(row[2]), where=_cell(row[3]),
                               kind=kind, duration=_int(row[5], 1),
                               slots=parse_slots(_cell(row[6]), new), notes=_cell(row[7])))

    if "First-year duties" in wb.sheetnames:
        for i, row in _rows(wb, "First-year duties"):
            guard("First-year duties", i, lambda: add_duty(row))
    else:  # an older workbook: keep the duties already in the app (teachers matched by name)
        new_t = {_norm(t.name): t.id for t in new.teachers}
        old_name = {t.id: _norm(t.name) for t in current.teachers}
        for d in current.duties:
            ids = [new_t[old_name[t]] for t in d.teachers if old_name.get(t) in new_t]
            new.duties.append(d.model_copy(update={"teachers": ids}))

    if not any(n in wb.sheetnames for n in DATA_SHEETS):
        errors.append("No data sheets found. Use the template from 'Download data as Excel'.")
    if errors:
        raise ImportErrors(errors)
    try:
        return TermData.model_validate(new.model_dump())
    except ValidationError as e:
        raise ImportErrors([str(er["msg"]) for er in e.errors()])


# ------------------------------------------------ hand-made timetable file

RAW_HEADER = ["Section", "Day", "Period (start)", "Periods", "Subject code / short / combined name", "Batch (blank = whole section)", "Teachers", "Rooms", "Together tag (same tag = one shared class)"]


def raw_template(data: TermData) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Timetable"
    example = []
    if data.sections and data.subjects:
        s = data.sections[0].name
        example = [
            [s, data.settings.days[0], 1, 1, data.subjects[0].code, "", data.teachers[0].name if data.teachers else "", data.rooms[0].name if data.rooms else "", ""],
        ]
    _write_sheet(ws, RAW_HEADER, example)
    help_ws = wb.create_sheet("Help")
    for line in [
        "One row per class. A 2-hour lab = one row with Periods = 2.",
        "Lab batches: one row per batch, e.g. batch 1 in L5 doing DSDO and batch 2 in L1 doing PMG at the same time.",
        "Electives shared by several sections: one row per section, same Together tag, same day and period.",
        "Days: " + ", ".join(data.settings.days) + ". Periods: 1 to " + str(len(data.settings.periods)) + ".",
    ]:
        help_ws.append([line])
    help_ws.column_dimensions["A"].width = 110
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def import_raw(data: TermData, content: bytes) -> list[RawRow]:
    try:
        wb = load_workbook(io.BytesIO(content), data_only=True, read_only=True)
    except Exception as e:  # noqa: BLE001
        raise ImportErrors([f"Could not open the file as an Excel workbook ({e})."])
    sheet = "Timetable" if "Timetable" in wb.sheetnames else wb.sheetnames[0]
    res = Resolver(data)
    rows: list[RawRow] = []
    errors: list[str] = []
    for i, row in _rows(wb, sheet):
        try:
            sec = res.one("section", row[0])
            day = _day_index(_cell(row[1]), data.settings.days)
            per = _period_index(_cell(row[2]), data.settings)
            dur = _int(row[3], 1)
            subj_txt = _cell(row[4])
            if _norm(subj_txt) in res.combined:
                subject = f"cb:{res.combined[_norm(subj_txt)]}"
            else:
                subject = f"sub:{res.one('subject', subj_txt)}"
            b = _int(row[5])
            rows.append(
                RawRow(
                    row=i, section=sec, day=day, period=per, duration=dur, subject=subject, batch=(b - 1) if b else None,
                    teachers=res.many("teacher", row[6]), rooms=res.many("room", row[7]), together=_cell(row[8]),
                    label=subj_txt + (f"-B{b}" if b else ""),
                )
            )
        except ValueError as e:
            errors.append(f"Row {i}: {e}")
    if errors:
        raise ImportErrors(errors)
    if not rows:
        raise ImportErrors(["The sheet has no classes."])
    return rows


# --------------------------------------------------------- timetable export


def cell_items(data: TermData, flats: list[Flat], who: str, ident: str) -> dict[int, list[dict]]:
    """Group flats into displayable items for one section / teacher / room, by day."""
    nm = Names(data)
    groups: dict[tuple, list[Flat]] = defaultdict(list)
    for f in flats:
        if who == "section" and ident not in f.sections:
            continue
        if who == "teacher" and ident not in f.teachers:
            continue
        if who == "room" and ident not in f.rooms:
            continue
        gk = (f.entry if f.entry is not None else ("raw", f.batch is not None, f.day, f.period, f.duration, tuple(f.sections) if f.batch is not None else f.id), f.day, f.period, f.duration)
        groups[gk].append(f)
    out: dict[int, list[dict]] = defaultdict(list)
    for (_, d, p, dur), fl in groups.items():
        parts = []
        for f in sorted(fl, key=lambda x: (x.batch if x.batch is not None else -1)):
            rooms = ",".join(nm.r(r) for r in f.rooms if r) or ("" if not f.rooms else "no room")
            txt = f.label
            if who != "room" and rooms:
                txt += f" ({rooms})"
            if who == "room" or who == "teacher":
                txt += " " + ",".join(nm.s(s) for s in f.sections)
            if who == "section" and f.teachers:
                txt += " - " + ",".join(nm.t(t) for t in f.teachers)
            parts.append(txt)
        out[d].append({"period": p, "duration": dur, "text": " / ".join(parts), "lab": any(f.batch is not None for f in fl)})
    return out


def _grid_rows(ws, start_row: int, first_cols: list, items_by_period: list[dict], P: int, col0: int):
    """Write one timetable row; merge multi-period items unless they overlap."""
    r = start_row
    for i, v in enumerate(first_cols):
        c = ws.cell(row=r, column=1 + i, value=v)
        c.border = BORDER
        c.alignment = WRAP
        c.font = Font(bold=True)
    cover: dict[int, list[int]] = defaultdict(list)
    for k, it in enumerate(items_by_period):
        for q in range(it["period"], min(P, it["period"] + it["duration"])):
            cover[q].append(k)
    for q in range(P):
        c = ws.cell(row=r, column=col0 + q)
        c.border = BORDER
        c.alignment = WRAP
    done: set[int] = set()
    for k, it in enumerate(items_by_period):
        qs = list(range(it["period"], min(P, it["period"] + it["duration"])))
        clash = any(len(cover[q]) > 1 for q in qs)
        if clash:
            for q in qs:
                c = ws.cell(row=r, column=col0 + q)
                c.value = " | ".join(items_by_period[j]["text"] for j in cover[q])
                c.fill = BAD
            continue
        if not qs or k in done:
            continue
        c = ws.cell(row=r, column=col0 + qs[0], value=it["text"])
        if it.get("lab"):
            c.fill = LAB
        if len(qs) > 1:
            ws.merge_cells(start_row=r, start_column=col0 + qs[0], end_row=r, end_column=col0 + qs[-1])
        done.add(k)


def _header(ws, data: TermData, title: str, first: list[str]) -> int:
    st = data.settings
    P = len(st.periods)
    ncols = len(first) + P
    lines = [st.institution, st.department, title]
    r = 1
    for line in lines:
        if not line:
            continue
        ws.cell(row=r, column=1, value=line).font = Font(bold=True, size=12 if r == 1 else 11)
        ws.cell(row=r, column=1).alignment = Alignment(horizontal="center")
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=ncols)
        r += 1
    for i, h in enumerate(first):
        c = ws.cell(row=r, column=1 + i, value=h)
        c.fill, c.border, c.font, c.alignment = HEAD, BORDER, Font(bold=True), WRAP
    for q, p in enumerate(st.periods):
        txt = p.label + (f"\n{p.start}-{p.end}" if p.start else "")
        c = ws.cell(row=r, column=len(first) + 1 + q, value=txt)
        c.fill, c.border, c.font, c.alignment = HEAD, BORDER, Font(bold=True), WRAP
        ws.column_dimensions[get_column_letter(len(first) + 1 + q)].width = 22
    ws.row_dimensions[r].height = 30
    for i in range(len(first)):
        ws.column_dimensions[get_column_letter(1 + i)].width = 10
    return r + 1


def _signatures(ws, data: TermData, row: int, semester: str = ""):
    sigs = data.settings.signatures_for(semester)
    P = len(data.settings.periods)
    if not sigs:
        return
    step = max(1, (P + 1) // len(sigs))
    for i, s in enumerate(sigs):
        ws.cell(row=row + 2, column=1 + i * step, value="Signature of " + s).font = Font(bold=True)


def _safe_title(s: str, used: set) -> str:
    t = re.sub(r"[\[\]\*\?/\\:]", "-", s)[:28] or "Sheet"
    base, n = t, 2
    while t.lower() in used:
        t = f"{base[:25]}~{n}"
        n += 1
    used.add(t.lower())
    return t


def export_timetable(data: TermData, flats: list[Flat], title: str, summary: dict) -> bytes:
    st = data.settings
    grid = TimeGrid(data)
    P = grid.P
    nm = Names(data)
    wb = Workbook()
    used: set[str] = set()

    ws = wb.active
    ws.title = _safe_title("Master", used)
    _master_college(ws, data, flats, title)

    def per_entity(kind: str, items, prefix: str):
        for ent in items:
            ws2 = wb.create_sheet(_safe_title(prefix + ent["name"], used))
            rr = _header(ws2, data, f"{title} - {ent['label']}", ["Day"])
            cells = cell_items(data, flats, kind, ent["id"])
            for d, dn in enumerate(st.days):
                _grid_rows(ws2, rr, [dn], cells.get(d, []), P, 2)
                ws2.row_dimensions[rr].height = 40
                rr += 1
            _signatures(ws2, data, rr, ent.get("sem", ""))

    per_entity("section", [{"id": s.id, "name": s.name, "label": f"Section {s.name}", "sem": s.semester} for s in data.sections], "Sec ")
    per_entity("teacher", [{"id": t.id, "name": t.short or t.name, "label": t.name} for t in data.teachers], "T ")
    per_entity("room", [{"id": x.id, "name": x.name, "label": f"Room {x.name}"} for x in data.rooms], "R ")

    wl = wb.create_sheet(_safe_title("Workload", used))
    _write_sheet(
        wl,
        ["Teacher", "Cadre", "Lecture h", "Lab h (per batch)", "Other h", "Total h", "Limit"] + list(st.days),
        [[t["name"], t["cadre"], t["lecture"], t["lab"], t["other"], t["total"], t["limit"]] + t["days"] for t in summary["teachers"]],
    )
    for row in wl.iter_rows(min_row=2):
        if row[5].value is not None and row[6].value is not None and row[5].value > row[6].value:
            row[5].fill = BAD
    ru = wb.create_sheet(_safe_title("Room use", used))
    _write_sheet(ru, ["Room", "Type", "Periods used", "Periods in week", "Use %"], [[x["name"], x["type"], x["used"], x["slots"], x["percent"]] for x in summary["rooms"]])

    fl = wb.create_sheet(_safe_title("All classes", used))
    _write_sheet(fl, FLAT_HEADER, flat_rows(data, flats))
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


THICK = Side(style="medium", color="000000")
SHADE = PatternFill("solid", fgColor="D9D9D9")
SHADE2 = PatternFill("solid", fgColor="EDEDED")
LUNCHF = PatternFill("solid", fgColor="F3F4F6")


def _master_college(ws, data: TermData, flats: list[Flat], title: str):
    from .layout import college_matrix

    st = data.settings
    m = college_matrix(data, flats)
    cols = m["columns"]
    ncols = 2 + len(cols)
    r = 1
    for line, size in ((st.society, 10), (st.institution, 13), (st.affiliation, 9), (st.department, 11), (title, 11)):
        if not line:
            continue
        c = ws.cell(row=r, column=1, value=line.upper() if size != 9 else line)
        c.font = Font(bold=size != 9, size=size)
        c.alignment = Alignment(horizontal="center")
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=ncols)
        r += 1
    heads = ["Day", "Sem / Period"] + [(c["label"] if c["kind"] == "period" else "") + ("\n" + c["time"] if c["time"] else "") for c in cols]
    for i, hd in enumerate(heads, 1):
        c = ws.cell(row=r, column=i, value=hd)
        c.font, c.fill, c.border, c.alignment = Font(bold=True, size=9), HEAD, BORDER, WRAP
    ws.row_dimensions[r].height = 28
    ws.column_dimensions["A"].width = 7
    ws.column_dimensions["B"].width = 8
    for i, c in enumerate(cols):
        ws.column_dimensions[get_column_letter(3 + i)].width = 6 if c["kind"] == "lunch" else 21
    r += 1
    ws.freeze_panes = ws.cell(row=r, column=3)
    for d in m["days"]:
        top = r
        n = len(d["rows"])
        # borders first, before any cell of this day is merged
        for ri, row in enumerate(d["rows"]):
            rr = r + ri
            ws.row_dimensions[rr].height = 24
            for col in range(1, ncols + 1):
                topb = THICK if ri == 0 else (Side(style="medium", color="555555") if row["group_start"] and col > 1 else THIN)
                ws.cell(row=rr, column=col).border = Border(left=THIN, right=THIN, top=topb, bottom=THIN)
            c = ws.cell(row=rr, column=2, value=row["label"])
            c.font, c.alignment = Font(bold=True, size=9), WRAP
        for ri, row in enumerate(d["rows"]):
            rr = r + ri
            for cell in row["cells"]:
                x = 3 + cell["col"]
                tgt = ws.cell(row=rr, column=x)
                if cell["kind"] == "lunch":
                    for k in range(cell["rowspan"]):
                        ws.cell(row=rr + k, column=x).fill = LUNCHF
                    if cell["rowspan"] > 1:
                        ws.merge_cells(start_row=rr, start_column=x, end_row=rr + cell["rowspan"] - 1, end_column=x)
                    tgt.value = "LUNCH"
                    tgt.alignment = Alignment(text_rotation=90, horizontal="center", vertical="center")
                    tgt.font = Font(size=8, color="888888")
                    continue
                tgt.value = cell["text"] or None
                tgt.alignment = WRAP
                tgt.font = Font(size=8, bold=cell["kind"] == "clash")
                fill = {"lab": SHADE, "shared": SHADE2, "closed": SHADE2, "clash": BAD}.get(cell["kind"])
                if cell.get("bad"):
                    fill = BAD
                if fill:
                    for a in range(cell["rowspan"]):
                        for b in range(cell["colspan"]):
                            ws.cell(row=rr + a, column=x + b).fill = fill
                if cell["colspan"] > 1 or cell["rowspan"] > 1:
                    ws.merge_cells(start_row=rr, start_column=x, end_row=rr + cell["rowspan"] - 1, end_column=x + cell["colspan"] - 1)
        c = ws.cell(row=top, column=1, value=d["name"].upper())
        c.font, c.alignment = Font(bold=True, size=10), Alignment(text_rotation=90, horizontal="center", vertical="center")
        if n > 1:
            ws.merge_cells(start_row=top, start_column=1, end_row=top + n - 1, end_column=1)
        r += n
    _signatures(ws, data, r)
    ws.page_setup.orientation = "portrait"
    ws.page_setup.fitToWidth = 1
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToHeight = 0


FLAT_HEADER = ["Day", "Period", "Periods", "Start", "End", "Section(s)", "Batch", "Subject code", "Class", "Teachers", "Rooms"]


def flat_rows(data: TermData, flats: list[Flat]) -> list[list]:
    st = data.settings
    nm = Names(data)
    code = {s.id: s.code for s in data.subjects}
    rows = []
    for f in sorted(flats, key=lambda f: (f.day, f.period, nm.s(f.sections[0]) if f.sections else "", f.batch or 0)):
        if not (0 <= f.day < len(st.days)) or not (0 <= f.period < len(st.periods)):
            continue
        end_p = min(len(st.periods) - 1, f.period + f.duration - 1)
        rows.append(
            [
                st.days[f.day], st.periods[f.period].label, f.duration, st.periods[f.period].start, st.periods[end_p].end,
                ", ".join(nm.s(s) for s in f.sections), "" if f.batch is None else f.batch + 1,
                code.get(f.subject, "") if f.subject else "", f.label,
                ", ".join((data_teacher_name(data, t)) for t in f.teachers), ", ".join(nm.r(r) for r in f.rooms if r),
            ]
        )
    return rows


def data_teacher_name(data: TermData, tid: str) -> str:
    for t in data.teachers:
        if t.id == tid:
            return t.name
    return "?"


def export_csv(data: TermData, flats: list[Flat]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(FLAT_HEADER)
    for r in flat_rows(data, flats):
        w.writerow(r)
    return buf.getvalue()
