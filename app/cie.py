"""CIE / IA test timetables, in the department's own format.

How the department runs an IA test (from the signed sheets of 2026-27):

* theory subjects only, over a few dates, two sessions a day of 1 h 15 min;
* every semester has its own session times on the same dates (III 10:00, V 11:30, VII 12:00 ...),
  which is how the same halls serve all semesters;
* all sections of a semester write a common subject together; a CSD section writes its own
  equivalent paper in the same session (22CG51 with 22CS51);
* a shared elective is one paper for all its sections;
* each section sits in a fixed pair of halls, half the class in each, with two people:
  the concerned staff (subject teacher) and one faculty invigilator.

A plan stores only the user's choices (dates, times, who is away) and the result (which session
each paper is in, who sits in each room); the printable rows are rebuilt from the term data.
"""
from __future__ import annotations

import math
import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .layout import ROMAN, section_label, section_letter
from .models import TermData
from .solver import _workers

LAB_CADRES = ("lab staff", "lab assistant", "technical staff")

# default session times per semester (24 h), from the 2026-27 sheets
DEFAULT_TIMES = {
    "early": [("10:00", "11:15"), ("14:30", "15:45")],   # I-IV sem
    "mid": [("11:30", "12:45"), ("16:00", "17:15")],     # V-VI sem
    "late": [("12:00", "13:15"), ("15:15", "16:30")],    # VII-VIII sem
}


SEE_TIMES = [("09:30", "12:30"), ("14:00", "17:00")]  # semester end examination: three hours, one paper a day


def see_times() -> list[dict]:
    return [{"start": a, "end": b} for a, b in SEE_TIMES]


def default_times(sem: str) -> list[dict]:
    n = _sem_no(sem)
    k = "early" if n <= 4 else "mid" if n <= 6 else "late"
    return [{"start": a, "end": b} for a, b in DEFAULT_TIMES[k]]


def _sem_no(sem: str) -> int:
    m = re.match(r"\d+", str(sem or ""))
    return int(m.group(0)) if m else 0


def sem_words(sem: str) -> str:
    words = {1: "FIRST", 2: "SECOND", 3: "THIRD", 4: "FOURTH", 5: "FIFTH", 6: "SIXTH", 7: "SEVENTH", 8: "EIGHTH"}
    return f"{words.get(_sem_no(sem), str(sem).upper())} SEMESTER"


def _minutes(t: str) -> int:
    m = re.match(r"^\s*(\d{1,2})[:.](\d{2})\s*$", t or "")
    if not m:
        raise ValueError(f"time '{t}' must look like 10:00 or 14:30")
    h, mi = int(m.group(1)), int(m.group(2))
    if not (0 <= h < 24 and 0 <= mi < 60):
        raise ValueError(f"time '{t}' is not a real time")
    return h * 60 + mi


def fmt_time(t: str) -> str:
    m = _minutes(t)
    h, mi = divmod(m, 60)
    ap = "AM" if h < 12 else "PM"
    h12 = h % 12 or 12
    return f"{h12:02d}:{mi:02d} {ap}"


def fmt_date(d: str) -> str:
    y, m, dd = d.split("-")
    return f"{dd}-{m}-{y[2:]}"


# ------------------------------------------------------------------ plan model


class _B(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)


class TestSession(_B):
    start: str
    end: str

    @field_validator("start", "end")
    @classmethod
    def _t(cls, v: str) -> str:
        m = _minutes(v)
        return f"{m // 60:02d}:{m % 60:02d}"


class RowPeople(_B):
    staff: Optional[str] = None  # the concerned subject teacher, when present
    invig: list[str] = Field(default_factory=list)


class Attender(_B):
    id: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=80)
    phone: str = Field("", max_length=30)


class TestPlan(_B):
    kind: Literal["CIE", "SEE"] = "CIE"
    name: str = Field("1st IA Test", min_length=1, max_length=80)
    dates: list[str] = Field(default_factory=list)  # ISO yyyy-mm-dd
    semesters: list[str] = Field(default_factory=list)
    times: dict[str, list[TestSession]] = Field(default_factory=dict)  # semester -> sessions of a day
    exclude: list[str] = Field(default_factory=list)  # teacher ids not available for invigilation
    max_per_day: int = Field(2, ge=1, le=6)
    slots: dict[str, list[int]] = Field(default_factory=dict)  # paper key -> [date index, session index]
    people: dict[str, RowPeople] = Field(default_factory=dict)  # "paper|section" -> people
    squad_size: int = Field(0, ge=0, le=10)  # squad members for each half day with papers; 0 = no squad
    squad: dict[str, list[str]] = Field(default_factory=dict)  # "yyyy-mm-dd|FN" or "...|AN" -> teacher ids
    attenders: list[Attender] = Field(default_factory=list, max_length=60)  # office attenders who carry the papers to the halls
    attend: dict[str, str] = Field(default_factory=dict)  # "yyyy-mm-dd|10:00|room id" -> attender id

    @field_validator("dates")
    @classmethod
    def _dates(cls, v: list[str]) -> list[str]:
        out = []
        for d in v or []:
            d = str(d).strip()
            if not d:
                continue
            try:
                date.fromisoformat(d)
            except ValueError:
                raise ValueError(f"'{d}' is not a date (use yyyy-mm-dd)")
            if d in out:
                raise ValueError(f"date {d} is listed twice")
            out.append(d)
        if len(out) > 15:
            raise ValueError("at most 15 test dates")
        return sorted(out)


# ------------------------------------------------------------------ papers


@dataclass
class PaperRow:
    section: str
    subject: str
    staff: list[str]


@dataclass
class Paper:
    key: str
    sems: list[str]
    label: str
    rows: list[PaperRow] = field(default_factory=list)


def _family(code: str) -> str:
    digits = re.sub(r"\D", "", code or "")
    return digits if len(digits) >= 2 else (code or "").upper()


def _is_lab_subject(sub) -> bool:
    return sub is not None and (sub.L or 0) == 0 and (sub.T or 0) == 0 and (sub.P or 0) > 0


def papers(data: TermData, semesters: list[str]) -> list[Paper]:
    """Every theory paper of the chosen semesters, with the sections that write it together."""
    sems = {str(s) for s in semesters}
    secs = {s.id: s for s in data.sections}
    subs = {s.id: s for s in data.subjects}
    out: dict[str, Paper] = {}
    used: set[tuple[str, str]] = set()  # (section, subject) already a paper

    def add(key, sem_list, label, sec, subj, staff):
        p = out.setdefault(key, Paper(key=key, sems=[], label=label))
        for s in sem_list:
            if s not in p.sems:
                p.sems.append(s)
        p.rows.append(PaperRow(section=sec, subject=subj, staff=list(staff)))

    # shared electives first: one paper for all of their sections
    for c in data.combined:
        sub = subs.get(c.subject or "")
        if sub is None or _is_lab_subject(sub) or (sub.L or 0) == 0:
            continue
        members = [x for x in c.sections if x in secs and secs[x].semester in sems]
        if not members:
            continue
        for i, x in enumerate(c.sections):
            if x not in members:
                continue
            staff = [c.teachers[i]] if len(c.teachers) == len(c.sections) else list(c.teachers)
            add(f"c:{c.id}", sorted({secs[m].semester for m in members}), sub.short or sub.code, x, sub.id, staff)
            used.add((x, sub.id))

    for a in data.allotments:
        if a.kind != "lecture" or a.section not in secs:
            continue
        sec = secs[a.section]
        if sec.semester not in sems:
            continue
        sub = subs.get(a.subject)
        if sub is None or (a.section, sub.id) in used:
            continue
        used.add((a.section, sub.id))
        key = f"{sec.semester}:{_family(sub.code)}"
        # the same section cannot write two different subjects as one paper
        if key in out and any(r.section == a.section for r in out[key].rows):
            key = f"{sec.semester}:{sub.code.upper()}"
        add(key, [sec.semester], sub.short or sub.code, a.section, sub.id, a.teachers)
    # stable order: semester, then the order subjects were allotted
    return list(out.values())


# ------------------------------------------------------------------ rooms & seating


def section_rooms(data: TermData, sec) -> list[str]:
    rooms = {r.id for r in data.rooms}
    got = [r for r in sec.test_rooms if r in rooms]
    if got:
        return got
    # default: pair the lecture halls in list order, A -> first pair, B -> second pair ...
    halls = [r.id for r in data.rooms if r.type == "lecture"]
    same_sem = sorted([s for s in data.sections if s.semester == sec.semester], key=lambda s: s.name)
    i = next((k for k, s in enumerate(same_sem) if s.id == sec.id), 0)
    pair = halls[2 * i: 2 * i + 2]
    return pair or halls[:1]


def usn_range(usns: list[str]) -> str:
    if not usns:
        return ""
    a, b = usns[0], usns[-1]
    if a == b:
        return a
    ma, mb = re.match(r"^(.*?)(\d+)$", a), re.match(r"^(.*?)(\d+)$", b)
    if ma and mb and ma.group(1) == mb.group(1):
        return f"{a}-{mb.group(2)}"
    return f"{a}-{b}"


def split_usns(usns: list[str], parts: int) -> list[list[str]]:
    parts = max(1, parts)
    n = len(usns)
    out, start = [], 0
    for k in range(parts):
        size = n // parts + (1 if k < n % parts else 0)
        out.append(usns[start:start + size])
        start += size
    return out


# ------------------------------------------------------------------ time helpers


def session_times(plan: TestPlan, sem: str) -> list[TestSession]:
    got = plan.times.get(str(sem))
    if got:
        return got
    return [TestSession(**t) for t in default_times(sem)]


def n_sessions(plan: TestPlan, p: Paper) -> int:
    return min(len(session_times(plan, s)) for s in p.sems) if p.sems else 2


def interval(plan: TestPlan, sem: str, d: int, s: int) -> tuple[int, int, int]:
    st = session_times(plan, sem)
    s = min(s, len(st) - 1)
    return d, _minutes(st[s].start), _minutes(st[s].end)


def _overlap(a, b) -> bool:
    return a[0] == b[0] and a[1] < b[2] and b[1] < a[2]


# ------------------------------------------------------------------ scheduling


def schedule(data: TermData, plan: TestPlan, time_limit: float = 20) -> tuple[dict[str, list[int]], list[str]]:
    """Put every paper in a session: one paper per section per session, at most
    max_per_day per section per date, earliest sessions first."""
    from ortools.sat.python import cp_model

    ps = papers(data, plan.semesters)
    D = len(plan.dates)
    msgs: list[str] = []
    if D == 0:
        return {}, ["Add the test dates first."]
    m = cp_model.CpModel()
    x: dict[tuple[str, int, int], cp_model.IntVar] = {}
    by_sec: dict[str, list[tuple[str, int, int]]] = defaultdict(list)
    for p in ps:
        S = n_sessions(plan, p)
        for d in range(D):
            for s in range(S):
                v = m.NewBoolVar(f"{p.key}_{d}_{s}")
                x[(p.key, d, s)] = v
                for r in p.rows:
                    by_sec[r.section].append((p.key, d, s))
        m.AddExactlyOne(x[(p.key, d, s)] for d in range(D) for s in range(S))
    secs = {s.id: s for s in data.sections}
    for sec, keys in by_sec.items():
        cells = defaultdict(list)
        days = defaultdict(list)
        for k in keys:
            cells[(k[1], k[2])].append(x[k])
            days[k[1]].append(x[k])
        for vs in cells.values():
            m.Add(sum(vs) <= 1)
        for vs in days.values():
            m.Add(sum(vs) <= plan.max_per_day)
        npapers = len({k[0] for k in keys})
        cap = sum(min(plan.max_per_day, len({k[2] for k in keys if k[1] == d})) for d in range(D))
        if npapers > cap:
            name = section_label(secs[sec].name) if sec in secs else sec
            msgs.append(f"{name} has {npapers} papers but only {cap} sessions fit in {D} date(s). Add a date.")
    if msgs:
        return {}, msgs
    # a hall holds one section at a time: two semesters that share halls cannot write at overlapping times
    room_use: dict[str, list[tuple[tuple, cp_model.IntVar, str]]] = defaultdict(list)
    for p in ps:
        S = n_sessions(plan, p)
        for r in p.rows:
            sec = secs[r.section]
            for rm in section_rooms(data, sec):
                for d in range(D):
                    for s in range(S):
                        room_use[rm].append((interval(plan, sec.semester, d, s), x[(p.key, d, s)], f"{p.key}|{r.section}"))
    for uses in room_use.values():
        for i in range(len(uses)):
            for j in range(i + 1, len(uses)):
                a, b = uses[i], uses[j]
                if a[2] != b[2] and _overlap(a[0], b[0]):
                    m.AddBoolOr([a[1].Not(), b[1].Not()])
    # earliest sessions first; spread a section's papers so no date is empty before a later one is full
    m.Minimize(sum(v * (k[1] * 10 + k[2]) for k, v in x.items()))
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = time_limit
    solver.parameters.num_workers = min(4, _workers())
    st = solver.Solve(m)
    if st not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        clash = _sharing_semesters(data, plan)
        hint = f" {clash}" if clash else ""
        return {}, ["The papers do not fit in these dates." + hint + " Add a date, change the session times, or allow more papers per day."]
    out = {}
    for (k, d, s), v in x.items():
        if solver.Value(v):
            out[k] = [d, s]
    return out, []


def _sharing_semesters(data: TermData, plan: TestPlan) -> str:
    """Explain semesters that use the same halls at overlapping session times."""
    sems = list(plan.semesters)
    halls = {s: set() for s in sems}
    for sec in data.sections:
        if sec.semester in halls:
            halls[sec.semester].update(section_rooms(data, sec))
    out = []
    for i in range(len(sems)):
        for j in range(i + 1, len(sems)):
            a, b = sems[i], sems[j]
            if not halls[a] & halls[b]:
                continue
            ta, tb = session_times(plan, a), session_times(plan, b)
            n = sum(1 for x in ta for y in tb if _minutes(x.start) < _minutes(y.end) and _minutes(y.start) < _minutes(x.end))
            if n:
                out.append(f"{roman_sem(a)} and {roman_sem(b)} sem use the same halls at overlapping times ({n} of their sessions overlap), so they need different dates.")
    return " ".join(out)


def _lab_staff(data: TermData) -> set[str]:
    return {t.id for t in data.teachers if t.cadre.strip().lower() in LAB_CADRES}


LUNCH_MIN = 13 * 60


def _unavailable(away, busy, plan: TestPlan, t: str, iv: tuple) -> bool:
    """Approved leave (half-day aware) or a class that is not suspended by this test (another semester) at that time."""
    date = plan.dates[iv[0]] if 0 <= iv[0] < len(plan.dates) else None
    if date is None:
        return False
    for h in (away or {}).get((t, date), ()):
        if not h or (h == "FN" and iv[1] < LUNCH_MIN) or (h == "AN" and iv[1] >= LUNCH_MIN):
            return True
    return bool(busy and busy(t, date, iv[1], iv[2]))


def assign_people(data: TermData, plan: TestPlan, only: Optional[set[str]] = None, away=None, busy=None) -> dict[str, RowPeople]:
    """Concerned staff + invigilators for every section row, fewest duties first.

    With ``only`` (paper keys) the other rows keep their people and are treated as busy."""
    ps = papers(data, plan.semesters)
    secs = {s.id: s for s in data.sections}
    lab = _lab_staff(data)
    excluded = set(plan.exclude)
    busy_iv: dict[str, list[tuple]] = defaultdict(list)
    duties: dict[str, int] = defaultdict(int)
    day_duties: dict[tuple[str, int], int] = defaultdict(int)
    people: dict[str, RowPeople] = {}
    todo = []
    for p in ps:
        if p.key not in plan.slots:
            continue
        d, s = plan.slots[p.key]
        for r in p.rows:
            sec = secs.get(r.section)
            if sec is None:
                continue
            iv = interval(plan, sec.semester, d, s)
            key = f"{p.key}|{r.section}"
            if only is not None and p.key not in only and key in plan.people:
                kept = plan.people[key]
                people[key] = kept
                for t in ([kept.staff] if kept.staff else []) + kept.invig:
                    busy_iv[t].append(iv)
                    duties[t] += 1
                    day_duties[(t, d)] += 1
            else:
                todo.append((iv, p, r, sec, key))
    if only is not None:  # the squad keeps its half days
        for b in squad_blocks(data, plan):
            for t in plan.squad.get(b["key"], []):
                busy_iv[t].append(b["iv"])
    todo.sort(key=lambda z: (z[0], z[3].name))
    pool = [t for t in data.teachers if t.id not in lab and t.id not in excluded]
    for iv, p, r, sec, key in todo:
        need = max(1, len(section_rooms(data, sec)))
        row = RowPeople()
        for t in (r.staff if plan.kind == "CIE" else ()):  # at an SEE the subject teacher does not sit in the hall
            if t in excluded or any(_overlap(iv, b) for b in busy_iv[t]) or _unavailable(away, busy, plan, t, iv):
                continue
            row.staff = t
            break
        if row.staff:
            busy_iv[row.staff].append(iv)
            duties[row.staff] += 1
            day_duties[(row.staff, iv[0])] += 1
            need -= 1
        taken = set(r.staff)
        while need > 0:
            cands = [t for t in pool if t.id not in taken and not any(_overlap(iv, b) for b in busy_iv[t.id]) and not _unavailable(away, busy, plan, t.id, iv)]
            if not cands:
                break
            cands.sort(key=lambda t: (duties[t.id], day_duties[(t.id, iv[0])], t.short or t.name))
            t = cands[0].id
            row.invig.append(t)
            taken.add(t)
            busy_iv[t].append(iv)
            duties[t] += 1
            day_duties[(t, iv[0])] += 1
            need -= 1
        people[key] = row
    return people


def generate(data: TermData, plan: TestPlan, away=None, busy=None) -> tuple[TestPlan, list[str]]:
    slots, msgs = schedule(data, plan)
    plan = plan.model_copy(update={"slots": slots, "people": {}, "squad": {}, "attend": {}})
    if slots:
        plan.people = assign_people(data, plan, away=away, busy=busy)
        complete_duties(data, plan, away=away, busy=busy)
    return plan, msgs


# ------------------------------------------------------------------ squad and attenders


def _placed(data: TermData, plan: TestPlan):
    """(paper, row, section, date index, session index) of every paper that has a valid session."""
    secs = {s.id: s for s in data.sections}
    for p in papers(data, plan.semesters):
        slot = plan.slots.get(p.key)
        if slot is None or not (0 <= slot[0] < len(plan.dates) and 0 <= slot[1] < n_sessions(plan, p)):
            continue
        for r in p.rows:
            yield p, r, secs[r.section], slot[0], slot[1]


def squad_blocks(data: TermData, plan: TestPlan) -> list[dict]:
    """The half days on which papers are written, from the first start to the last end."""
    span: dict[tuple[int, str], list[int]] = {}
    for _, _, sec, d, s in _placed(data, plan):
        _, a, b = interval(plan, sec.semester, d, s)
        k = (d, "FN" if a < LUNCH_MIN else "AN")
        got = span.setdefault(k, [a, b])
        got[0], got[1] = min(got[0], a), max(got[1], b)
    return [{"key": f"{plan.dates[d]}|{half}", "date": plan.dates[d], "half": half, "start": f"{a // 60:02d}:{a % 60:02d}", "end": f"{b // 60:02d}:{b % 60:02d}", "iv": (d, a, b)}
            for (d, half), (a, b) in sorted(span.items(), key=lambda kv: (kv[0][0], kv[1][0]))]


def _hall_duties(data: TermData, plan: TestPlan) -> dict[str, list[tuple]]:
    out: dict[str, list[tuple]] = defaultdict(list)
    for p, r, sec, d, s in _placed(data, plan):
        ppl = plan.people.get(f"{p.key}|{r.section}")
        for t in (([ppl.staff] if ppl.staff else []) + ppl.invig) if ppl else ():
            out[t].append(interval(plan, sec.semester, d, s))
    return out


SENIOR = {"professor": 0, "associate professor": 1}


def squad_free(data: TermData, plan: TestPlan, block: dict, away=None, busy=None) -> list[str]:
    """Who can be in the squad for this half day: no hall duty, no class, no leave, not marked away; senior and least used first."""
    lab, halls = _lab_staff(data), _hall_duties(data, plan)
    order = {b["key"]: b for b in squad_blocks(data, plan)}
    count: dict[str, int] = defaultdict(int)
    for k, ts in plan.squad.items():
        if k in order and k != block["key"]:
            for t in ts:
                count[t] += 1
    ok = [t for t in data.teachers if t.id not in lab and t.id not in plan.exclude and not any(_overlap(block["iv"], x) for x in halls.get(t.id, ()))
          and not any(_overlap(block["iv"], order[k]["iv"]) for k, ts in plan.squad.items() if k in order and k != block["key"] and t.id in ts)
          and not _unavailable(away, busy, plan, t.id, block["iv"])]
    ok.sort(key=lambda t: (count[t.id], len(halls.get(t.id, ())), SENIOR.get(t.cadre.strip().lower(), 2), t.short or t.name))
    return [t.id for t in ok]


def halls_in_use(data: TermData, plan: TestPlan) -> dict[tuple[str, str], list[str]]:
    """(date, start time) -> halls in the order of the room list"""
    order = {r.id: i for i, r in enumerate(data.rooms)}
    out: dict[tuple[str, str], set] = defaultdict(set)
    for _, _, sec, d, s in _placed(data, plan):
        out[(plan.dates[d], session_times(plan, sec.semester)[s].start)].update(section_rooms(data, sec))
    return {k: sorted(v, key=lambda r: order.get(r, 999)) for k, v in sorted(out.items())}


def complete_duties(data: TermData, plan: TestPlan, away=None, busy=None) -> None:
    """Fill what is missing in the squad and the attenders' allocation; what is there and still possible stays as it is."""
    blocks = squad_blocks(data, plan)
    keys = {b["key"] for b in blocks}
    plan.squad = {k: v for k, v in plan.squad.items() if k in keys} if plan.squad_size else {}
    for b in blocks if plan.squad_size else ():
        have = plan.squad.get(b["key"])
        free = squad_free(data, plan, b, away, busy)
        keep = [t for t in have or [] if t in free]
        want = plan.squad_size if have is None else len(have)
        plan.squad[b["key"]] = keep + [t for t in free if t not in keep][: max(0, want - len(keep))]
    ids = [a.id for a in plan.attenders]
    use = halls_in_use(data, plan)
    valid = {f"{d}|{t}|{r}" for (d, t), rooms in use.items() for r in rooms}
    plan.attend = {k: v for k, v in plan.attend.items() if k in valid and v in ids}
    if not ids:
        return
    count = {i: 0 for i in ids}
    for v in plan.attend.values():
        count[v] += 1
    for (d, t), rooms in use.items():
        todo = [r for r in rooms if f"{d}|{t}|{r}" not in plan.attend]
        if not todo:
            continue
        # neighbouring halls go to the same attender; the least used attenders first
        people = sorted(ids, key=lambda i: (count[i], ids.index(i)))[: len(todo)]
        for i, part in zip(people, split_usns(todo, len(people))):
            for r in part:
                plan.attend[f"{d}|{t}|{r}"] = i
                count[i] += 1


# ------------------------------------------------------------------ rows, checks


def build(data: TermData, plan: TestPlan, holidays=()) -> dict:
    """Everything the page, the PDF and the Excel need."""
    ps = papers(data, plan.semesters)
    secs = {s.id: s for s in data.sections}
    subs = {s.id: s for s in data.subjects}
    rooms = {r.id: r for r in data.rooms}
    tch = {t.id: t for t in data.teachers}
    lab = _lab_staff(data)
    issues: list[dict] = []

    def issue(sev, msg, keys=()):
        issues.append({"severity": sev, "message": msg, "rows": list(keys)})

    def tname(t):
        x = tch.get(t)
        return x.name if x else "?"

    rows = []
    for p in ps:
        slot = plan.slots.get(p.key)
        ok = slot is not None and 0 <= slot[0] < len(plan.dates) and 0 <= slot[1] < n_sessions(plan, p)
        if not ok:
            issue("error", f"{p.label} ({', '.join(section_label(secs[r.section].name) for r in p.rows)}) has no session.", [f"{p.key}|{r.section}" for r in p.rows])
        for r in p.rows:
            sec = secs[r.section]
            sub = subs.get(r.subject)
            key = f"{p.key}|{r.section}"
            rm = section_rooms(data, sec)
            ppl = plan.people.get(key, RowPeople())
            parts = split_usns(sec.usns, len(rm) or 1)
            row = {
                "key": key, "paper": p.key, "sem": sec.semester, "section": sec.id,
                "class": section_label(sec.name), "letter": section_letter(sec.name),
                "subject": (sub.short or sub.code) if sub else "?", "code": sub.code if sub else "", "subject_name": sub.name if sub else "",
                "staff": ppl.staff, "invig": list(ppl.invig),
                "staff_name": tname(ppl.staff) if ppl.staff else "", "invig_names": [tname(t) for t in ppl.invig],
                "subject_teachers": [tname(t) for t in r.staff],
                "rooms": rm, "room_names": [rooms[x].name for x in rm if x in rooms],
                "seating": [{"room": rooms[x].name if x in rooms else "?", "usns": usn_range(parts[i]) if i < len(parts) else "", "count": len(parts[i]) if i < len(parts) else 0} for i, x in enumerate(rm)],
                "slot": slot if ok else None,
            }
            if ok:
                d, s = slot
                t = session_times(plan, sec.semester)[s]
                row.update(date=plan.dates[d], date_text=fmt_date(plan.dates[d]), start=t.start, end=t.end,
                           time_text=f"{fmt_time(t.start)} to {fmt_time(t.end)}", iv=interval(plan, sec.semester, d, s))
            rows.append(row)

    for r in rows:  # people who are no longer in the faculty list cannot hold a duty
        ghosts = [t for t in ([r["staff"]] if r["staff"] else []) + r["invig"] if t not in tch]
        if ghosts:
            issue("error", f"{r['class']} {r['subject']}: a duty is assigned to someone who is no longer in the faculty list. Choose another person.", [r["key"]])
            if r["staff"] not in tch:
                r["staff"], r["staff_name"] = None, ""
            r["invig"] = [t for t in r["invig"] if t in tch]
            r["invig_names"] = [tname(t) for t in r["invig"]]
    placed = [r for r in rows if r["slot"] is not None]
    for d_ in plan.dates:  # the calendar of the leave module knows the college holidays
        if d_ in holidays:
            on = [r["key"] for r in placed if r["date"] == d_]
            if on:
                issue("error", f"{len(on)} paper(s) are fixed on {fmt_date(d_)}, which is a declared holiday. Move them to a working day.", on)
    # a section writes one paper per session, at most max_per_day a day
    per_cell = defaultdict(list)
    per_day = defaultdict(list)
    for r in placed:
        per_cell[(r["section"], tuple(r["slot"]))].append(r)
        per_day[(r["section"], r["slot"][0])].append(r)
    for (sec, _), rs in per_cell.items():
        if len(rs) > 1:
            issue("error", f"{rs[0]['class']} has {len(rs)} papers in the same session ({', '.join(x['subject'] for x in rs)}) on {rs[0]['date_text']}.", [x["key"] for x in rs])
    for (sec, d), rs in per_day.items():
        if len(rs) > plan.max_per_day:
            issue("warning", f"{rs[0]['class']} writes {len(rs)} papers on {rs[0]['date_text']} (limit {plan.max_per_day}).", [x["key"] for x in rs])
    # rooms and people never in two places at overlapping times
    for kind in ("room", "person"):
        seen = defaultdict(list)
        for r in placed:
            ids = r["rooms"] if kind == "room" else ([r["staff"]] if r["staff"] else []) + r["invig"]
            for i in ids:
                seen[i].append(r)
        for i, rs in seen.items():
            rs = sorted(rs, key=lambda z: z["iv"])
            for a in range(len(rs)):
                for b in range(a + 1, len(rs)):
                    if _overlap(rs[a]["iv"], rs[b]["iv"]) and rs[a]["key"] != rs[b]["key"]:
                        who = rooms[i].name if kind == "room" and i in rooms else tname(i)
                        issue("error", f"{who} is needed for {rs[a]['class']} {rs[a]['subject']} and {rs[b]['class']} {rs[b]['subject']} at the same time on {rs[a]['date_text']}.", [rs[a]["key"], rs[b]["key"]])
    for r in placed:
        sec = secs[r["section"]]
        n = len(r["rooms"])
        if n == 0:
            issue("error", f"{r['class']} has no test hall. Set the test halls on the Sections page.", [r["key"]])
            continue
        have = (1 if r["staff"] else 0) + len(r["invig"])
        if have < n:
            issue("warning", f"{r['class']} {r['subject']} on {r['date_text']} has {have} of {n} people for its {n} hall(s).", [r["key"]])
        for t in r["invig"]:
            if t in lab:
                issue("error", f"{tname(t)} is lab staff and cannot invigilate ({r['class']} {r['subject']}).", [r["key"]])
            if t in plan.exclude:
                issue("warning", f"{tname(t)} is marked away but invigilates {r['class']} {r['subject']} on {r['date_text']}.", [r["key"]])
        per_room = math.ceil(sec.strength / n)
        for x in r["rooms"]:
            if x in rooms and rooms[x].capacity < per_room:
                issue("warning", f"{rooms[x].name} seats {rooms[x].capacity} but {r['class']} puts {per_room} students in it.", [r["key"]])
    # attenders who bring the papers
    att = {a.id: a for a in plan.attenders}
    halls = halls_in_use(data, plan)
    attend = []
    for (d_, t_), rms in halls.items():
        for x in rms:
            a_ = att.get(plan.attend.get(f"{d_}|{t_}|{x}", ""))
            attend.append({"key": f"{d_}|{t_}|{x}", "date": d_, "date_text": fmt_date(d_), "start": t_, "time_text": fmt_time(t_), "room": x, "room_name": rooms[x].name if x in rooms else "?",
                           "classes": sorted({r["class"] for r in placed if r["date"] == d_ and r["start"] == t_ and x in r["rooms"]}),
                           "attender": a_.id if a_ else None, "attender_name": a_.name if a_ else "", "phone": a_.phone if a_ else ""})
    if att:
        gone = [x for x in attend if not x["attender"]]
        if gone:
            issue("warning", f"{len(gone)} hall(s) have no attender: " + ", ".join(f"{x['room_name']} on {x['date_text']} {x['time_text']}" for x in gone[:4]) + (" ..." if len(gone) > 4 else "") + ".")

    def attender_of(r):
        out = []
        for x in r["rooms"]:
            a_ = att.get(plan.attend.get(f"{r['date']}|{r['start']}|{x}", ""))
            if a_ and not any(o["name"] == a_.name for o in out):
                out.append({"name": a_.name, "phone": a_.phone})
        return out

    # squad
    squad = []
    if plan.squad_size:
        halls_of = _hall_duties(data, plan)
        for b in squad_blocks(data, plan):
            mem = [t for t in plan.squad.get(b["key"], []) if t in tch]
            txt = f"{fmt_date(b['date'])} {'forenoon' if b['half'] == 'FN' else 'afternoon'}"
            if len(mem) < len(plan.squad.get(b["key"], [])):
                issue("error", f"The squad of {txt} has someone who is no longer in the faculty list. Choose the members again.")
            if len(mem) < plan.squad_size:
                issue("warning", f"The squad of {txt} has {len(mem)} of {plan.squad_size} members. Nobody else may be free; reduce the size or change the hall duties.")
            for t in mem:
                if any(_overlap(b["iv"], x) for x in halls_of.get(t, ())):
                    issue("error", f"{tname(t)} is in the squad of {txt} and also has a hall duty at that time.")
                if t in plan.exclude:
                    issue("warning", f"{tname(t)} is marked away but is in the squad of {txt}.")
                if t in lab:
                    issue("error", f"{tname(t)} is lab staff and cannot be in the squad ({txt}).")
            squad.append({**{k: b[k] for k in ("key", "date", "half", "start", "end")}, "date_text": fmt_date(b["date"]), "weekday": date.fromisoformat(b["date"]).strftime("%A"),
                          "time_text": f"{fmt_time(b['start'])} to {fmt_time(b['end'])}", "members": mem, "names": [tname(t) for t in mem], "need": plan.squad_size})
    # duties
    duties = defaultdict(list)
    for b in squad:
        for t in b["members"]:
            duties[t].append({"key": f"squad|{b['key']}", "role": "Squad member", "date": b["date"], "date_text": b["date_text"], "start": b["start"], "time_text": b["time_text"], "class": "All halls", "subject": "", "rooms": [], "attenders": []})
    for r in placed:
        if r["staff"]:
            duties[r["staff"]].append({"key": r["key"], "role": "Concerned staff", "date": r["date"], "date_text": r["date_text"], "start": r["start"], "time_text": r["time_text"], "class": r["class"], "subject": r["subject"], "rooms": r["room_names"], "attenders": attender_of(r)})
        for t in r["invig"]:
            duties[t].append({"key": r["key"], "role": "Invigilator", "date": r["date"], "date_text": r["date_text"], "start": r["start"], "time_text": r["time_text"], "class": r["class"], "subject": r["subject"], "rooms": r["room_names"], "attenders": attender_of(r)})
    duty_list = sorted(
        ({"teacher": t, "name": tname(t), "count": len(v), "invig": sum(1 for x in v if x["role"] == "Invigilator"), "items": sorted(v, key=lambda z: (z["date"], _minutes(z["start"])))} for t, v in duties.items()),
        key=lambda z: (-z["count"], z["name"]),
    )
    for r in rows:
        r.pop("iv", None)
    rows.sort(key=lambda r: (_sem_no(r["sem"]), r["slot"] or [99, 99], r["class"]))
    order = {"error": 0, "warning": 1}
    issues.sort(key=lambda i: order.get(i["severity"], 2))
    sessions = {
        s: [{"start": t.start, "end": t.end, "text": f"{fmt_time(t.start)} to {fmt_time(t.end)}"} for t in session_times(plan, s)]
        for s in plan.semesters
    }
    return {
        "rows": rows,
        "papers": [{"key": p.key, "label": p.label, "sems": p.sems, "sessions": n_sessions(plan, p), "slot": plan.slots.get(p.key)} for p in ps],
        "issues": issues,
        "counts": {"error": sum(1 for i in issues if i["severity"] == "error"), "warning": sum(1 for i in issues if i["severity"] == "warning")},
        "duties": duty_list,
        "squad": squad,
        "attend": attend,
        "sessions": sessions,
        "dates": [{"iso": d, "text": fmt_date(d), "weekday": date.fromisoformat(d).strftime("%A")} for d in plan.dates],
    }


def semesters_of(data: TermData) -> list[str]:
    out = sorted({s.semester for s in data.sections if s.semester}, key=_sem_no)
    return out


def roman_sem(sem: str) -> str:
    return ROMAN.get(_sem_no(sem), str(sem))
