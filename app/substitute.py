"""Automatic substitutes for the classes and exam duties a teacher misses while on leave.

The engine is pure (no database, no web): it is given the term data, the flat timetable, the built CIE tests,
who is away on which date, and who already covers something, and it returns who takes each class.

Hard rules (a candidate who breaks one is never chosen, whatever the ranking):
  * not the absent teacher, and not on approved leave at that time (half-day aware);
  * not marked unavailable in the term data, and no class of their own that overlaps the slot;
  * no exam duty (concerned staff / invigilator) that overlaps the slot;
  * not already covering another class or duty that overlaps the slot (this leave or any other approved leave);
  * lab staff take laboratory sessions only; nobody who is excluded from invigilation takes an exam duty.

Ranking among the free (best first): the teacher is not over the daily limit, teaches the same section,
teaches the same subject, teaches the same semester, anybody; then teachers who do not "avoid" the hour, then
the lightest day, then the fewest substitutions so far, then the name.
"""
from __future__ import annotations

import calendar
import datetime as dt
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Optional

from .cie import LAB_CADRES

BASIS = {0: "Teaches the same section", 1: "Teaches the same subject", 2: "Teaches the same semester", 3: "Free teacher"}
EXAM_PERIOD_BASE = 100  # leave_subs.period of an exam duty = 100 + start minute // 5 (unique inside a day)


def hm(s: str) -> Optional[int]:
    """'9:00' / '1:15' / '14:30' -> minutes since midnight. Hours before 8 are afternoon (the college day is 8-18)."""
    try:
        h, m = str(s).replace(".", ":").strip().split(":")[:2]
        h, m = int(h), int(m)
    except (ValueError, AttributeError):
        return None
    if h < 8:
        h += 12
    return h * 60 + m


def fmt_min(m: int) -> str:
    return f"{m // 60:02d}:{m % 60:02d}"


@dataclass
class Slot:
    date: str
    period: int
    duration: int
    kind: str  # "class" | "exam"
    start: int
    end: int
    label: str
    sections_text: str = ""
    day: str = ""
    periods_text: str = ""
    time: str = ""
    rooms_text: str = ""
    sections: frozenset = frozenset()
    sems: frozenset = frozenset()
    subject: str = ""
    lab: bool = False
    exclude: frozenset = frozenset()  # teacher ids that must not take this duty
    app: int = 0  # leave application (only when several leaves are allotted together)
    absent: str = ""  # teacher id of the absent teacher (when several leaves are allotted together)

    @property
    def key(self) -> str:
        return f"{self.date}|{self.period}"

    @property
    def uid(self) -> str:
        return f"{self.app}|{self.date}|{self.period}" if self.app else self.key

    def info(self) -> dict:
        return {"day": self.day, "periods_text": self.periods_text, "time": self.time, "rooms_text": self.rooms_text, "lab": self.lab}


class Taken:
    """Who already covers something: (teacher key, date) -> intervals; and a count per teacher for fairness."""

    def __init__(self) -> None:
        self.iv: dict[tuple[str, str], list[tuple[int, int]]] = defaultdict(list)
        self.count: Counter = Counter()
        self.extra_load: Counter = Counter()  # (teacher key, date) -> periods taken in this run

    def add(self, key: str, date: str, start: int, end: int, periods: int = 1) -> None:
        k = key.lower()
        self.iv[(k, date)].append((start, end))
        if periods:  # 0: busy at that time without teaching (a short permission)
            self.count[k] += 1
            self.extra_load[(k, date)] += periods

    def clash(self, key: str, date: str, start: int, end: int) -> bool:
        return any(s < end and start < e for s, e in self.iv.get((key.lower(), date), ()))


class Engine:
    def __init__(self, data, flats, tests: list[dict], ext: Optional[dict] = None):
        """``tests``: [{"name": str, "plan": cie.TestPlan, "view": cie.build(...)}]
        ``ext``: what the same people do in OTHER terms (shared faculty): {"busy": {(key, day3): [(a, b)]}, "exam": {(key, iso): [(a, b)]},
        "classes": {key: [{day3, period, duration, start, end, label, ...}]}}"""
        self.ext = ext or {"busy": {}, "exam": {}, "classes": {}}
        self.ext_ok = self.ext.get("ok") or (lambda key, term, iso: True)
        self.data = data
        st = data.settings
        self.st = st
        self.teachers = {t.id: t for t in data.teachers}
        self.sections = {s.id: s for s in data.sections}
        self.rooms = {r.id: r for r in data.rooms}
        self.subjects = {s.id: s for s in data.subjects}
        self.flats = flats
        self.tests = tests
        # period -> minutes (a period without times falls back to an hour a period from 9:00)
        self.spans: list[tuple[int, int]] = []
        for i, p in enumerate(st.periods):
            a, b = hm(p.start), hm(p.end)
            if a is None or b is None or b <= a:
                a, b = 9 * 60 + i * 60, 10 * 60 + i * 60
            self.spans.append((a, b))
        self.long_break = next((i for i, p in enumerate(st.periods) if p.break_after == "long"), len(st.periods) // 2 - 1)
        self.lunch_end = self.spans[max(0, min(self.long_break, len(self.spans) - 1))][1]
        self.dayidx: dict[int, int] = {}
        for i, name in enumerate(st.days):
            for wd in range(7):
                if name.strip().lower()[:3] == calendar.day_abbr[wd].lower():
                    self.dayidx[wd] = i
        self.lab_ids = {t.id for t in data.teachers if t.cadre.strip().lower() in LAB_CADRES}
        self.by_key = {self.key_of(t).lower(): t for t in data.teachers}
        # timetable facts
        self.busy: dict[tuple[str, int], list[tuple[int, int]]] = defaultdict(list)
        self.busy_sems: dict[tuple[str, int], list[tuple[int, int, frozenset]]] = defaultdict(list)  # the same, with the semesters of the class
        self.day_load: Counter = Counter()
        self.t_sections: dict[str, set] = defaultdict(set)
        self.t_subjects: dict[str, set] = defaultdict(set)
        self.t_sems: dict[str, set] = defaultdict(set)
        for f in flats:
            iv = self.span(f.period, f.duration)
            sems = {self.sections[s].semester for s in f.sections if s in self.sections and self.sections[s].semester}
            fsems = frozenset(sems)
            for t in f.teachers:
                self.busy[(t, f.day)].append(iv)
                self.busy_sems[(t, f.day)].append((iv[0], iv[1], fsems))
                self.day_load[(t, f.day)] += f.duration
                self.t_sections[t].update(f.sections)
                if f.subject:
                    self.t_subjects[t].add(f.subject)
                self.t_sems[t].update(sems)
        # exam duties: (teacher id, date) -> intervals
        self.exam_iv: dict[tuple[str, str], list[tuple[int, int]]] = defaultdict(list)
        self.exam_rows: list[tuple[dict, dict]] = []
        # examinations suspend the regular classes of the semesters that write them, for the length of the session
        self.susp: dict[str, list[tuple[int, int, frozenset]]] = defaultdict(list)
        for tst in tests:
            tsems = frozenset(str(x) for x in tst["plan"].semesters)
            for r in tst["view"]["rows"]:
                if not r.get("date") or not r.get("start"):
                    continue
                a, b = hm(r["start"]), hm(r["end"])
                if a is None or b is None:
                    continue
                self.susp[r["date"]].append((a, b, tsems))
                for t in ([r["staff"]] if r.get("staff") else []) + list(r.get("invig") or []):
                    self.exam_iv[(t, r["date"])].append((a, b))
                self.exam_rows.append((tst, r))
            for b in tst["view"].get("squad") or []:  # the examination squad: a duty for the half day, without a hall and without suspending classes
                a, e = hm(b["start"]), hm(b["end"])
                for t in b["members"]:
                    self.exam_iv[(t, b["date"])].append((a, e))
                self.exam_rows.append((tst, {"key": f"squad|{b['key']}", "date": b["date"], "start": b["start"], "end": b["end"], "staff": None, "invig": list(b["members"]),
                                             "subject": "Squad duty", "class": "All halls", "rooms": [], "room_names": [], "section": "", "sem": "", "squad": True}))

    # ------------------------------------------------------------------ small helpers

    @staticmethod
    def key_of(t) -> str:
        return (t.short or t.name).strip()

    def span(self, period: int, duration: int = 1) -> tuple[int, int]:
        last = min(len(self.spans) - 1, period + max(1, duration) - 1)
        return self.spans[min(period, len(self.spans) - 1)][0], self.spans[last][1]

    def slot_span(self, period: int, duration: int, kind: str, start_min: Optional[int], end_min: Optional[int]) -> tuple[int, int]:
        if start_min is not None and end_min is not None:
            return start_min, end_min
        return self.span(period, duration)

    def suspended(self, date: str, a: int, b: int, sems: frozenset) -> bool:
        """True when an examination of all these semesters is running at that time (their classes do not take place)."""
        if not sems:
            return False
        return any(sa < b and a < sb and sems <= ss for sa, sb, ss in self.susp.get(date, ()))

    def _periods_overlapping(self, start: int, end: int) -> list[int]:
        return [i for i, (a, b) in enumerate(self.spans) if a < end and start < b]

    def _away(self, away: dict, key: str, slot: Slot) -> bool:
        for half in away.get(slot.date, {}).get(key.lower(), ()):
            if not half or (half == "FN" and slot.start < self.lunch_end) or (half == "AN" and slot.start >= self.lunch_end):
                return True
        return False

    # ------------------------------------------------------------------ slots of the absent teacher

    def slots(self, teacher_id: str, dates: list[dt.date], half: str = "", with_ext: bool = True) -> list[Slot]:
        names = {s.id: s.name for s in self.data.sections}
        rooms = {x.id: x.name for x in self.data.rooms}
        st = self.st
        out: list[Slot] = []
        for d in dates:
            di = self.dayidx.get(d.weekday())
            iso = d.isoformat()
            if di is not None:
                seen = set()
                for f in sorted((f for f in self.flats if teacher_id in f.teachers and f.day == di), key=lambda f: (f.period, f.label)):
                    if (f.period, f.label) in seen:
                        continue
                    seen.add((f.period, f.label))
                    if half == "FN" and f.period > self.long_break or half == "AN" and f.period <= self.long_break:
                        continue
                    a, b = self.span(f.period, f.duration)
                    fs = frozenset(self.sections[x].semester for x in f.sections if x in self.sections and self.sections[x].semester)
                    if self.suspended(iso, a, b, fs):
                        continue  # the class does not run: an examination is on
                    p0, p1 = st.periods[f.period], st.periods[min(len(st.periods) - 1, f.period + f.duration - 1)]
                    lab = any(self.rooms.get(x) is not None and self.rooms[x].type == "lab" for x in f.rooms if x) or "lab" in (f.label or "").lower()
                    out.append(Slot(
                        date=iso, period=f.period, duration=f.duration, kind="class", start=a, end=b, label=f.label or "", day=st.days[di],
                        periods_text=f"P{p0.label}" + (f"–{p1.label}" if f.duration > 1 else ""), time=f"{p0.start}–{p1.end}",
                        sections_text=", ".join(names.get(s, "?") for s in f.sections), rooms_text=", ".join(rooms.get(x, "") for x in f.rooms if x),
                        sections=frozenset(f.sections), sems=frozenset(self.sections[s].semester for s in f.sections if s in self.sections and self.sections[s].semester),
                        subject=f.subject or "", lab=lab))
            tk = self.key_of(self.teachers[teacher_id]).lower() if teacher_id in self.teachers else ""
            for c in (self.ext["classes"].get(tk, ()) if with_ext else ()):
                if c["day3"] != d.strftime("%a").lower() or not self.ext_ok(tk, c["term"], iso):
                    continue
                if half == "FN" and c["start"] >= self.lunch_end or half == "AN" and c["start"] < self.lunch_end:
                    continue
                out.append(Slot(date=iso, period=c["period"], duration=c["duration"], kind="class", start=c["start"], end=c["end"], label=c["label"], day=d.strftime("%a"),
                                periods_text=c["periods_text"], time=c["time"], sections_text=c["sections_text"], rooms_text=c["rooms_text"], subject="", lab=c["lab"]))
            for tst, r in self.exam_rows:
                if r["date"] != iso or teacher_id not in ([r["staff"]] if r.get("staff") else []) + list(r.get("invig") or []):
                    continue
                a, b = hm(r["start"]), hm(r["end"])
                if half == "FN" and a >= self.lunch_end or half == "AN" and a < self.lunch_end:
                    continue
                role = "Squad member" if r.get("squad") else "Concerned staff" if r.get("staff") == teacher_id else "Invigilator"
                out.append(Slot(
                    date=iso, period=EXAM_PERIOD_BASE + a // 5, duration=1, kind="exam", start=a, end=b,
                    label=f"{tst['name']}: {r['subject']} ({role})", day=d.strftime("%a"), periods_text="Exam", time=f"{fmt_min(a)}–{fmt_min(b)}",
                    sections_text=r["class"], rooms_text=", ".join(r.get("room_names") or []), sections=frozenset([r["section"]] if r["section"] else []),
                    sems=frozenset([r["sem"]] if r.get("sem") else []), subject=self._subject_id(r), exclude=frozenset(tst["plan"].exclude)))
        out.sort(key=lambda s: (s.date, s.start, s.kind))
        return out

    def _subject_id(self, r: dict) -> str:
        for s in self.data.subjects:
            if (s.short or s.code) == r.get("subject") or s.code == r.get("code"):
                return s.id
        return ""

    # ------------------------------------------------------------------ the rules

    def blocked(self, t, slot: Slot, absent_id: str, away: dict, taken: Taken) -> Optional[str]:
        """Why this teacher cannot take the slot (None when free)."""
        key = self.key_of(t)
        if t.id == absent_id:
            return "is the absent teacher"
        if t.id in self.lab_ids and not (slot.kind == "class" and slot.lab):
            return "lab staff take laboratory sessions only"
        if slot.kind == "exam" and t.id in slot.exclude:
            return "is marked away for invigilation"
        if self._away(away, key, slot):
            return "on leave"
        d = dt.date.fromisoformat(slot.date)
        di = self.dayidx.get(d.weekday())
        if di is not None:
            if any([di, p] in t.unavailable for p in self._periods_overlapping(slot.start, slot.end)):
                return "unavailable at this hour"
            if any(a < slot.end and slot.start < b and not self.suspended(slot.date, a, b, fs) for a, b, fs in self.busy_sems.get((t.id, di), ())):
                return "has a class of their own"
        dk = d.strftime("%a").lower()
        if any(a < slot.end and slot.start < b and self.ext_ok(key.lower(), tid_, slot.date) for a, b, tid_ in self.ext["busy"].get((key.lower(), dk), ())):
            return "teaches in another department's timetable at that time"
        if any(a < slot.end and slot.start < b for a, b in self.ext["exam"].get((key.lower(), slot.date), ())):
            return "has an exam duty (another department)"
        if any(a < slot.end and slot.start < b for a, b in self.exam_iv.get((t.id, slot.date), ())):
            return "has an exam duty"
        if taken.clash(key, slot.date, slot.start, slot.end):
            return "already covering another class"
        return None

    def _rank(self, t, slot: Slot, taken: Taken) -> dict:
        key = self.key_of(t)
        d = dt.date.fromisoformat(slot.date)
        di = self.dayidx.get(d.weekday())
        tier = 3
        if slot.sections & self.t_sections.get(t.id, set()):
            tier = 0
        elif slot.subject and slot.subject in self.t_subjects.get(t.id, set()):
            tier = 1
        elif slot.sems & self.t_sems.get(t.id, set()):
            tier = 2
        load = (self.day_load.get((t.id, di), 0) if di is not None else 0) + taken.extra_load.get((key.lower(), slot.date), 0)
        overload = load + slot.duration > self.st.max_teacher_periods_per_day
        avoid = any([di, p] in t.avoid for p in self._periods_overlapping(slot.start, slot.end)) if di is not None else False
        return {"key": key, "name": t.name, "id": t.id, "tier": tier, "basis": BASIS[tier], "load": load, "overload": overload, "avoid": avoid,
                "subs": taken.count.get(key.lower(), 0)}

    @staticmethod
    def _order(c: dict) -> tuple:
        return (c["overload"], c["tier"], c["avoid"], c["load"], c["subs"], c["name"])

    def candidates(self, slot: Slot, absent_id: str, away: dict, taken: Taken, limit: Optional[int] = None) -> list[dict]:
        out = [self._rank(t, slot, taken) for t in self.data.teachers if self.blocked(t, slot, absent_id, away, taken) is None]
        out.sort(key=self._order)
        return out[:limit] if limit else out

    def why_none(self, slot: Slot, absent_id: str, away: dict, taken: Taken) -> str:
        c = Counter(self.blocked(t, slot, absent_id, away, taken) for t in self.data.teachers)
        c.pop(None, None)
        c.pop("is the absent teacher", None)
        if not c:
            return "no other teacher in this term"
        return "; ".join(f"{n} {why}" for why, n in c.most_common())

    def check_key(self, key: str, slot: Slot, absent_id: str, away: dict, taken: Taken) -> tuple[Optional[dict], str]:
        """(candidate, "") when ``key`` may take the slot, else (None, reason)."""
        t = self.by_key.get((key or "").lower())
        if not t:
            return None, "is not in this term"
        why = self.blocked(t, slot, absent_id, away, taken)
        if why:
            return None, why
        return self._rank(t, slot, taken), ""

    # ------------------------------------------------------------------ the allotment

    def allot(self, slots: list[Slot], absent_id: str, away: dict, taken: Taken, current: dict[str, dict]) -> dict[str, dict]:
        """``current``: slot uid -> {"key", "locked", "source", "redo"}. Returns slot uid -> result:
        {"key": str|None, "name", "source": "auto"|"manual", "reason", "tier", "locked", "changed_from": str|None}.
        Choices that are still valid are kept first (so an automatic pick can never steal a manual one); the rest are
        decided TOGETHER (maximum number of classes covered, then best ranking, then fewest changes), not one by one."""
        res: dict[str, dict] = {}
        todo: list[Slot] = []
        notes: dict[str, str] = {}
        for s in sorted(slots, key=lambda s: (s.date, s.start, s.kind, s.app)):
            ab = s.absent or absent_id
            cur = current.get(s.uid) or {}
            ck = cur.get("key")
            if ck and (cur.get("locked") or not cur.get("redo")):
                cand, why = self.check_key(ck, s, ab, away, taken)
                if cand:
                    taken.add(cand["key"], s.date, s.start, s.end, s.duration)
                    src = cur.get("source") or "manual"
                    res[s.uid] = {"key": cand["key"], "name": cand["name"], "source": src, "tier": cand["tier"], "locked": bool(cur.get("locked")),
                                  "reason": cur.get("reason") or (cand["basis"] if src == "auto" else "Chosen by the HOD / teacher"), "changed_from": None}
                    continue
                notes[s.uid] = f"{cur.get('name') or ck} {why}"
            elif cur.get("locked") and not ck and not cur.get("redo"):  # the HOD left it empty on purpose
                res[s.uid] = {"key": None, "name": None, "source": "manual", "tier": None, "locked": True, "changed_from": None, "reason": cur.get("reason") or "Left empty by hand"}
                continue
            elif ck:
                notes[s.uid] = ""
            todo.append(s)
        if not todo:
            return res
        options = {s.uid: self.candidates(s, s.absent or absent_id, away, taken) for s in todo}
        pick = self._solve(todo, options, current)
        if pick is None:  # solver unavailable: most constrained class first
            pick = {}
            left = list(todo)
            while left:
                opts = {s.uid: [c for c in self.candidates(s, s.absent or absent_id, away, taken)] for s in left}
                s = min(left, key=lambda s: (len(opts[s.uid]) or 10 ** 6, s.date, s.start))
                left.remove(s)
                if opts[s.uid]:
                    pick[s.uid] = opts[s.uid][0]
                    taken.add(opts[s.uid][0]["key"], s.date, s.start, s.end, s.duration)
        else:
            for s in todo:
                c = pick.get(s.uid)
                if c:
                    taken.add(c["key"], s.date, s.start, s.end, s.duration)
        for s in todo:
            cur = current.get(s.uid) or {}
            prev = cur.get("key")
            c = pick.get(s.uid)
            note = notes.get(s.uid, "")
            if not c:
                res[s.uid] = {"key": None, "name": None, "source": "auto", "tier": None, "locked": False, "changed_from": prev,
                              "reason": "No free teacher: " + self.why_none(s, s.absent or absent_id, away, taken)}
                continue
            why = c["basis"] + f" · {c['load']} period(s) that day"
            if c["overload"]:
                why += " · over the daily limit, please check"
            if note:
                why = f"Replaced {note}. " + why
            res[s.uid] = {"key": c["key"], "name": c["name"], "source": "auto", "tier": c["tier"], "locked": False, "reason": why, "changed_from": prev}
        return res

    def _solve(self, todo: list[Slot], options: dict[str, list[dict]], current: dict[str, dict]) -> Optional[dict[str, dict]]:
        """Exact assignment with CP-SAT: maximise classes covered, then minimise rank cost and the busiest substitute's load,
        and prefer the person who already had the class (fewer notifications). Returns uid -> candidate, or None."""
        try:
            from ortools.sat.python import cp_model
        except Exception:
            return None
        m = cp_model.CpModel()
        x: dict[tuple[str, str], object] = {}
        cand: dict[tuple[str, str], dict] = {}
        for s in todo:
            vs = []
            for idx, c in enumerate(options[s.uid]):
                v = m.NewBoolVar(f"x{len(x)}")
                x[(s.uid, c["key"])] = v
                cand[(s.uid, c["key"])] = {**c, "_idx": min(idx, 9)}
                vs.append(v)
            if vs:
                m.AddAtMostOne(vs)
        by_teacher: dict[str, list] = defaultdict(list)
        for (uid, k), v in x.items():
            by_teacher[k.lower()].append((uid, v))
        info = {s.uid: s for s in todo}
        for k, lst in by_teacher.items():
            for i in range(len(lst)):
                for j in range(i + 1, len(lst)):
                    a, b = info[lst[i][0]], info[lst[j][0]]
                    if a.date == b.date and a.start < b.end and b.start < a.end:
                        m.AddBoolOr([lst[i][1].Not(), lst[j][1].Not()])
        cost = []
        for (uid, k), v in x.items():
            c = cand[(uid, k)]
            # same order as _order(): over the limit, relation to the class, avoided hour, load of the day, substitutions so far, name
            w = c["overload"] * 100000 + c["tier"] * 10000 + (2000 if c["avoid"] else 0) + min(c["load"], 15) * 100 + min(c["subs"], 9) * 10 + c["_idx"]
            if (current.get(uid) or {}).get("key", "") and (current[uid]["key"] or "").lower() == k.lower():
                w -= 5000  # keep the person who already has it
            cost.append(w * v)
        loads = []
        for k, lst in by_teacher.items():
            ld = m.NewIntVar(0, len(lst), f"l{len(loads)}")
            m.Add(ld == sum(v for _, v in lst))
            loads.append(ld)
        mx = m.NewIntVar(0, max([len(todo)] + [0]), "mx")
        if loads:
            m.AddMaxEquality(mx, loads)
        big = 200000 * (len(todo) + 1)  # covering one more class always outweighs every ranking preference together
        m.Maximize(big * sum(x.values()) - sum(cost) - 150 * mx)
        sol = cp_model.CpSolver()
        sol.parameters.max_time_in_seconds = 8
        sol.parameters.num_workers = 1
        sol.parameters.random_seed = 0
        st = sol.Solve(m)
        if st not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            return None
        return {uid: cand[(uid, k)] for (uid, k), v in x.items() if sol.Value(v)}
