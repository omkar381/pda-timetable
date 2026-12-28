"""Plain-language search over the timetable.

Understands questions such as

    what is running in IIIB now          where is Rekha now
    Sayyada free on Tuesday              free halls now / free labs Friday P5
    is LH22 free on Thursday period 3    who teaches DSDO in 3B
    when is OS for 3A                    IIIA timetable Monday
    who is in L2 now                     IA test VA
    Rameshwari workload                  AIML

It finds the things named in the question (sections, faculty, halls/labs, subjects,
days, periods or clock times, and words like now / next / free / who / when / test)
and answers from the approved timetable. Nothing is sent anywhere; it is plain rules.
"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Optional

from .checker import Flat
from .layout import ROMAN, section_label
from .models import TermData

ROMAN_TO_INT = {v.lower(): k for k, v in ROMAN.items()}
DAY_WORDS = {
    "mon": 0, "monday": 0, "tue": 1, "tues": 1, "tuesday": 1, "wed": 2, "wednesday": 2,
    "thu": 3, "thur": 3, "thurs": 3, "thursday": 3, "fri": 4, "friday": 4, "sat": 5, "saturday": 5, "sun": 6, "sunday": 6,
}
TITLES = {"dr", "prof", "mr", "mrs", "ms", "miss", "sri", "smt", "shri"}
COMMON = {"is", "in", "on", "at", "the", "a", "an", "of", "for", "to", "and", "set", "who", "what", "where", "when", "now",
          "free", "class", "today", "next", "which", "lab", "hall", "room", "time", "table", "test", "pe", "oe", "it", "me", "my"}
ORDINAL = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7, "eighth": 8, "last": -1}


def clock_minutes(t: str) -> Optional[int]:
    """College period times are written 12-hour without AM/PM ("2.15" is 2:15 PM)."""
    m = re.search(r"(\d{1,2})[.:](\d{2})", t or "")
    if not m:
        return None
    h = int(m.group(1))
    if h < 8:
        h += 12
    return h * 60 + int(m.group(2))


@dataclass
class Ask:
    text: str
    sections: list = field(default_factory=list)
    teachers: list = field(default_factory=list)
    rooms: list = field(default_factory=list)
    subjects: list = field(default_factory=list)
    day: Optional[int] = None
    period: Optional[int] = None
    minutes: Optional[int] = None
    now: bool = False
    next: bool = False
    free: bool = False
    who: bool = False
    when: bool = False
    test: bool = False
    load: bool = False
    want_lab: bool = False
    want_hall: bool = False
    day_word: str = ""


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9:.]+", " ", s.lower())).strip()


class Engine:
    def __init__(self, data: TermData, flats: list[Flat], tests: list[dict] | None = None):
        self.d = data
        self.flats = flats
        self.tests = tests or []
        self.st = data.settings
        self.sec = {s.id: s for s in data.sections}
        self.tch = {t.id: t for t in data.teachers}
        self.room = {r.id: r for r in data.rooms}
        self.sub = {s.id: s for s in data.subjects}
        self.P = len(self.st.periods)
        self.times = [(clock_minutes(p.start), clock_minutes(p.end)) for p in self.st.periods]

    # ------------------------------------------------------------ names
    def sname(self, sid):
        s = self.sec.get(sid)
        return section_label(s.name) if s else "?"

    def tname(self, tid):
        t = self.tch.get(tid)
        return t.name if t else "?"

    def rname(self, rid):
        r = self.room.get(rid)
        return r.name if r else "?"

    def pname(self, p, dur=1):
        a = self.st.periods[p]
        b = self.st.periods[min(self.P - 1, p + dur - 1)]
        lab = f"P{a.label}" + (f"–{b.label}" if dur > 1 else "")
        return f"{lab} ({a.start}–{b.end})" if a.start else lab

    def dname(self, d):
        if 0 <= d < len(self.st.days):
            return self.st.days[d]
        return ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"][d] if 0 <= d < 7 else "?"

    # ------------------------------------------------------------ parsing
    def parse(self, q: str, now_day: Optional[int], now_min: Optional[int]) -> Ask:
        raw = q.strip()
        t = _norm(raw)
        words = t.split()
        a = Ask(text=raw)
        has = lambda *ws: any(w in words for w in ws)
        a.now = has("now", "current", "currently", "present", "presently", "right") or "at present" in t or "at the moment" in t
        a.next = has("next", "upcoming")
        a.free = has("free", "empty", "vacant", "available", "idle")
        a.who = has("who", "whom", "teacher", "teachers", "faculty", "staff")
        a.when = has("when", "timing", "timings", "slots", "schedule", "days")
        # "IA" alone means the IA test; "I A", "1A" or "IA section" mean first-year section A
        ia_section = bool(re.search(r"\bia\s+sec(?:tion)?\b", t))
        a.test = has("cie", "test", "tests", "exam", "exams", "invigilation", "duty", "duties") or (has("ia") and not ia_section)
        a.load = has("load", "workload", "hours")
        a.want_lab = has("lab", "labs", "laboratory", "laboratories")
        a.want_hall = has("hall", "halls", "room", "rooms", "classroom", "classrooms", "lh")

        # sections: "3B", "3 b", "IIIB", "iii b", "III-B", "VII D"
        for s in self.d.sections:
            m = re.match(r"^\s*(\d+)\s*[-_ ]?\s*([A-Za-z]+)\s*$", s.name)
            if not m:
                if re.search(rf"\b{re.escape(s.name.lower())}\b", t):
                    a.sections.append(s.id)
                continue
            num, let = int(m.group(1)), m.group(2).lower()
            rom = ROMAN.get(num, "").lower()
            pat = rf"\b(?:{num}|{rom})\s*-?\s*{let}\b" if rom else rf"\b{num}\s*-?\s*{let}\b"
            if num == 1:  # "IA" is the IA test: first-year section A must be "1A", "I A", "I-A" or "IA section"
                pat = rf"\b(?:1\s*-?\s*{let}|i\s*[- ]\s*{let}|i{let}\s+sec(?:tion)?)\b"
            if re.search(pat, t):
                a.sections.append(s.id)
        # whole semester: "III sem", "5th sem", "VII semester"
        for m in re.finditer(r"\b(\d|[ivx]+)\s*(?:st|nd|rd|th)?\s*sem(?:ester)?\b", t):
            v = m.group(1)
            n = int(v) if v.isdigit() else ROMAN_TO_INT.get(v)
            if n:
                for s in self.d.sections:
                    if s.semester == str(n) and s.id not in a.sections:
                        a.sections.append(s.id)

        # rooms: "LH22", "lh 22", "L2", "lab 2"
        for r in self.d.rooms:
            m = re.match(r"^([A-Za-z]+)\s*-?\s*(\d+)$", r.name)
            if m:
                pre, num = m.group(1).lower(), m.group(2)
                pats = [rf"\b{pre}\s*-?\s*{num}\b"]
                if pre.startswith("fb") and len(pre) > 2:  # First-year Block: "FB LH01", "fb lh 1"
                    pats.append(rf"\bfb\s*-?\s*{pre[2:]}\s*-?\s*0*{int(num)}\b")
                if r.type == "lab":
                    pats.append(rf"\blab\s*-?\s*{num}\b")
                if any(re.search(p, t) for p in pats):
                    a.rooms.append(r.id)
            elif len(r.name) >= 3 and r.name.lower() in t:
                a.rooms.append(r.id)

        # faculty: every word of the short name, or a distinctive word of the full name
        tokens = set(words)
        best = 0
        found = []
        for x in self.d.teachers:
            short = [w for w in _norm(x.short or "").split() if w not in TITLES]
            full = [w for w in _norm(x.name).split() if w not in TITLES and len(w) >= 4 and w not in COMMON]
            score = 0
            if short and all(w in tokens for w in short):
                score = 3 + len(short)
            elif any(w in tokens for w in full):
                score = 1 + sum(1 for w in full if w in tokens)
            if score:
                found.append((score, x.id))
                best = max(best, score)
        a.teachers = [tid for sc, tid in found if sc == best]

        # subjects: code, short name (case-sensitive for common words), or the full title
        orig_tokens = set(re.findall(r"[A-Za-z0-9-]+", raw))
        for s in self.d.subjects:
            code = (s.code or "").lower()
            short = (s.short or "").lower()
            hit = False
            if code and code in tokens:
                hit = True
            elif short and short in tokens:
                hit = (short not in COMMON) or (s.short in orig_tokens and s.short.isupper())
            elif s.name and len(s.name) > 8 and _norm(s.name) in t:
                hit = True
            if hit:
                a.subjects.append(s.id)
        # a section name like "3A" is never also a subject; drop subjects that only matched a room name
        a.subjects = [x for x in a.subjects if (self.sub[x].short or "").lower() not in {self.rname(r).lower() for r in a.rooms}]

        # day
        if "tomorrow" in words and now_day is not None:
            a.day, a.day_word = (now_day + 1) % 7, "tomorrow"
        elif "today" in words and now_day is not None:
            a.day, a.day_word = now_day, "today"
        else:
            for w in words:
                if w in DAY_WORDS:
                    a.day = DAY_WORDS[w]
                    break
        # period: "P3", "period 3", "3rd period", "period III", "last period", or a clock time "10:30"
        m = re.search(r"\bp\s*(\d{1,2})\b", t) or re.search(r"\bperiod\s*(\d{1,2}|[ivx]+)\b", t) or re.search(r"\b(\d{1,2})\s*(?:st|nd|rd|th)\s*(?:period|hour|class)\b", t)
        if m:
            v = m.group(1)
            n = int(v) if v.isdigit() else ROMAN_TO_INT.get(v)
            if n:
                a.period = min(self.P, max(1, n)) - 1
        else:
            m2 = re.search(r"\b(first|second|third|fourth|fifth|sixth|seventh|last)\s*(?:period|hour|class)\b", t)
            if m2:
                n = ORDINAL[m2.group(1)]
                a.period = self.P - 1 if n == -1 else min(self.P, n) - 1
            else:
                m3 = re.search(r"\b(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm)\b", t) or re.search(r"\bat\s+(\d{1,2})[:.](\d{2})\b", t)
                if m3:
                    h = int(m3.group(1))
                    mi = int(m3.group(2) or 0)
                    ap = m3.group(3) if m3.lastindex and m3.lastindex >= 3 else None
                    if ap == "pm" and h < 12:
                        h += 12
                    elif ap is None and h < 8:
                        h += 12
                    a.minutes = h * 60 + mi
                    a.period = self.period_at(a.minutes)
        # "where is X", "what is running / happening / going on" mean right now unless a day or period is given
        if a.day is None and a.period is None and (has("where", "running", "happening", "going") or "going on" in t):
            a.now = True
        if a.now and now_day is not None and a.day is None:
            a.day = now_day
        if (a.now or a.next) and a.period is None and now_min is not None and (a.day is None or a.day == now_day):
            a.minutes = now_min
            a.period = self.period_at(now_min)
            if a.day is None:
                a.day = now_day
        return a

    def period_at(self, minutes: int) -> Optional[int]:
        for i, (s, e) in enumerate(self.times):
            if s is not None and e is not None and s <= minutes < e:
                return i
        return None

    def next_period(self, minutes: int) -> Optional[int]:
        for i, (s, _) in enumerate(self.times):
            if s is not None and s >= minutes:
                return i
        return None

    # ------------------------------------------------------------ data helpers
    def at(self, day, period, pred) -> list[Flat]:
        return [f for f in self.flats if f.day == day and f.period <= period < f.period + f.duration and pred(f)]

    def day_list(self, day, pred) -> list[Flat]:
        return sorted([f for f in self.flats if f.day == day and pred(f)], key=lambda f: (f.period, f.batch or 0))

    def closed(self, day, period) -> bool:
        return [day, period] in self.st.closed

    def describe(self, f: Flat, show=("sections", "teachers", "rooms")) -> str:
        bits = [f.label]
        if "sections" in show:
            bits.append(", ".join(self.sname(s) for s in f.sections))
        rooms = [self.rname(r) for r in f.rooms if r]
        if "rooms" in show and rooms:
            bits.append("in " + ", ".join(rooms))
        if "teachers" in show and f.teachers:
            bits.append("· " + ", ".join(self.tname(t) for t in f.teachers))
        return " ".join(b for b in bits if b)

    def group(self, flats: list[Flat]) -> list[list[Flat]]:
        """Lab batches of one block are shown on one line."""
        g: dict = {}
        for f in flats:
            k = (f.day, f.period, f.duration, tuple(f.sections)) if f.batch is not None else (f.id,)
            g.setdefault(k, []).append(f)
        return list(g.values())

    def line(self, parts: list[Flat], show=("sections", "teachers", "rooms"), with_time=True) -> str:
        f = parts[0]
        body = " | ".join(self.describe(p, show) for p in parts)
        return f"{self.pname(f.period, f.duration)} — {body}" if with_time else body

    # ------------------------------------------------------------ answering
    def answer(self, q: str, now_day: Optional[int], now_min: Optional[int]) -> dict:
        a = self.parse(q, now_day, now_min)
        out: list[dict] = []
        understood = []
        if a.sections:
            understood.append("Section " + ", ".join(self.sname(s) for s in a.sections[:6]) + ("…" if len(a.sections) > 6 else ""))
        if a.teachers:
            understood.append("Faculty " + ", ".join(self.tname(t) for t in a.teachers[:4]))
        if a.rooms:
            understood.append("Room " + ", ".join(self.rname(r) for r in a.rooms))
        if a.subjects:
            understood.append("Subject " + ", ".join(self.sub[s].short or self.sub[s].code for s in a.subjects[:4]))
        if a.day is not None:
            understood.append(self.dname(a.day) + (f" ({a.day_word})" if a.day_word else ""))
        if a.period is not None:
            understood.append(self.pname(a.period))
        elif a.now:
            understood.append("now")

        if a.day is not None and a.day >= len(self.st.days):
            out.append(card("No classes", [f"There are no classes on that day ({['Mon','Tue','Wed','Thu','Fri','Sat','Sun'][a.day]})."], "info"))
            return self.done(a, understood, out)
        if (a.now or a.next) and a.period is None and a.minutes is not None:
            nxt = self.next_period(a.minutes)
            if nxt is None:
                if a.now and not a.next:
                    out.append(card("College is over for today", ["Classes have finished for the day. Ask about a day, e.g. “… tomorrow” or “… Monday”."], "info"))
                    return self.done(a, understood, out)
            elif a.now and not a.next:
                start = self.st.periods[nxt]
                out.append(card("Between periods", [f"No period is running right now (break / before college). The next period is {self.pname(nxt)}."], "info"))
                a.period, a.next = nxt, False
                understood.append(f"next: {self.pname(nxt)}")
            else:
                a.period = nxt

        if a.test:
            self.ans_tests(a, out)
        elif a.load and a.teachers:
            self.ans_load(a, out)
        elif a.free:
            self.ans_free(a, out)
        elif a.who and a.subjects and not (a.now or a.period is not None):
            self.ans_who(a, out)
        elif a.teachers:
            self.ans_entity(a, out, "teacher")
        elif a.rooms:
            self.ans_entity(a, out, "room")
        elif a.sections and a.subjects:
            self.ans_when(a, out)
        elif a.sections:
            self.ans_entity(a, out, "section")
        elif a.subjects:
            self.ans_who(a, out)
            self.ans_when(a, out)
        elif a.period is not None or a.day is not None:
            self.ans_all_at(a, out)
        if not out:
            out.append(card("No answer found", ["Name a section, faculty member, hall, lab or subject, with a day or period if needed."], "info"))
        return self.done(a, understood, out)

    def done(self, a: Ask, understood: list, out: list) -> dict:
        return {"query": a.text, "understood": understood, "answers": out}

    def when_text(self, a: Ask) -> str:
        if a.day is None:
            return ""
        return f"{self.dname(a.day)}" + (f", {self.pname(a.period)}" if a.period is not None else "")

    def ans_entity(self, a: Ask, out: list, kind: str):
        ids = {"teacher": a.teachers, "room": a.rooms, "section": a.sections}[kind]
        many = len(ids) > 6
        for eid in ids[:12]:
            pred = {
                "teacher": lambda f, e=eid: e in f.teachers,
                "room": lambda f, e=eid: e in f.rooms,
                "section": lambda f, e=eid: e in f.sections,
            }[kind]
            name = {"teacher": self.tname, "room": self.rname, "section": self.sname}[kind](eid)
            show = {"teacher": ("sections", "rooms"), "room": ("sections", "teachers"), "section": ("teachers", "rooms")}[kind]
            if a.subjects:
                base = pred
                pred = lambda f, b=base: b(f) and f.subject in a.subjects
            if a.period is not None and a.day is not None:
                hits = self.at(a.day, a.period, pred)
                when = self.when_text(a)
                if hits:
                    lines = [self.line(g, show) for g in self.group(hits)]
                    title = {"teacher": f"{name} is in class", "room": f"{name} is in use", "section": f"{name} has class"}[kind]
                    out.append(card(f"{title} — {when}", lines, "now"))
                else:
                    later = [f for f in self.day_list(a.day, pred) if f.period > a.period]
                    msg = {"teacher": f"{name} has no class at this time (free).", "room": f"{name} is free at this time.", "section": f"{name} has no class at this time."}[kind]
                    if self.closed(a.day, a.period):
                        msg += " (This period is closed — half day / no classes.)"
                    lines = [msg]
                    if later:
                        lines.append("Next: " + self.line(self.group(later)[0], show))
                    else:
                        lines.append("Nothing more on this day.")
                    out.append(card(f"{name} — {when}", lines, "free"))
                if many:
                    continue
            elif not many or kind != "section":
                day = a.day if a.day is not None else None
                days = [day] if day is not None else range(len(self.st.days))
                lines = []
                for d in days:
                    items = self.day_list(d, pred)
                    if not items:
                        if day is not None:
                            lines.append("No classes.")
                        continue
                    if day is None:
                        lines.append(f"{self.dname(d)}:")
                    lines += [("  " if day is None else "") + self.line(g, show) for g in self.group(items)]
                title = f"{name} — " + (self.dname(day) if day is not None else "whole week")
                out.append(card(title, lines or ["No classes."], "list"))
        if many and a.period is None:
            out.append(card("Many sections matched", ["Ask about one section, e.g. “IIIB Monday”."], "info"))

    def ans_all_at(self, a: Ask, out: list):
        if a.day is None:
            return
        if a.period is None:
            out.append(card(f"{self.dname(a.day)}", [f"{sum(1 for _ in self.day_list(a.day, lambda f: True))} classes. Ask about a section, faculty member or hall, e.g. “IIIB {self.dname(a.day)}”."], "info"))
            return
        hits = self.at(a.day, a.period, lambda f: True)
        lines = [self.line(g, ("sections", "teachers", "rooms"), with_time=False) for g in self.group(sorted(hits, key=lambda f: (self.sname(f.sections[0]) if f.sections else "", f.batch or 0)))]
        out.append(card(f"Running — {self.when_text(a)}", lines or ["No classes at this time."], "now"))

    def ans_free(self, a: Ask, out: list):
        day = a.day
        if a.teachers or a.sections and not (a.rooms or a.want_hall or a.want_lab):
            ids = a.teachers or a.sections
            kind = "teacher" if a.teachers else "section"
            for eid in ids[:10]:
                pred = (lambda f, e=eid: e in f.teachers) if kind == "teacher" else (lambda f, e=eid: e in f.sections)
                name = self.tname(eid) if kind == "teacher" else self.sname(eid)
                days = [day] if day is not None else range(len(self.st.days))
                if a.period is not None and day is not None:
                    busy = self.at(day, a.period, pred)
                    out.append(card(f"{name} — {self.when_text(a)}", ["Free." if not busy else "Not free: " + self.line(self.group(busy)[0], ("sections", "rooms") if kind == "teacher" else ("teachers", "rooms"))], "free" if not busy else "now"))
                    continue
                lines = []
                for d in days:
                    busy = set()
                    for f in self.day_list(d, pred):
                        busy.update(range(f.period, f.period + f.duration))
                    free = [p for p in range(self.P) if p not in busy and not self.closed(d, p)]
                    txt = ", ".join(f"P{self.st.periods[p].label}" for p in free) or "no free period"
                    lines.append(f"{self.dname(d)}: {txt}")
                out.append(card(f"{name} — free periods", lines, "free"))
            return
        if a.who and not (a.rooms or a.want_hall or a.want_lab):
            if day is None or a.period is None:
                out.append(card("Which day and period?", ["Add a time, e.g. “who is free now” or “who is free Friday P5”."], "info"))
                return
            busy = {t for f in self.at(day, a.period, lambda f: True) for t in f.teachers}
            names = sorted(t.name for t in self.d.teachers if t.id not in busy and [day, a.period] not in t.unavailable)
            out.append(card(f"Free teachers — {self.when_text(a)}", [", ".join(names) or "No teacher is free.", "By the timetable; leave is not counted."], "free"))
            return
        # rooms
        if day is None or a.period is None:
            if a.rooms and day is not None:
                for rid in a.rooms:
                    busy = set()
                    for f in self.day_list(day, lambda f, r=rid: r in f.rooms):
                        busy.update(range(f.period, f.period + f.duration))
                    free = [p for p in range(self.P) if p not in busy and not self.closed(day, p)]
                    out.append(card(f"{self.rname(rid)} — free on {self.dname(day)}", [", ".join(f"P{self.st.periods[p].label}" for p in free) or "Busy all day."], "free"))
                return
            if day is None or a.period is None:
                out.append(card("Which day and period?", ["Add a time, e.g. “free halls now”, “free labs Friday P5”, “is LH22 free Thursday period 3”."], "info"))
                return
        rooms = [self.room[r] for r in a.rooms] if a.rooms else [r for r in self.d.rooms if (r.type == "lab") == a.want_lab or (not a.want_lab and not a.want_hall)]
        if a.want_hall and not a.want_lab and not a.rooms:
            rooms = [r for r in self.d.rooms if r.type == "lecture"]
        used = {r for f in self.at(day, a.period, lambda f: True) for r in f.rooms if r}
        if a.rooms:
            for r in rooms:
                hits = self.at(day, a.period, lambda f, x=r.id: x in f.rooms)
                out.append(card(f"{r.name} — {self.when_text(a)}", ["Free." if not hits else "In use: " + self.line(self.group(hits)[0], ("sections", "teachers"), with_time=False)], "free" if not hits else "now"))
            return
        free = [r for r in rooms if r.id not in used]
        kind = "labs" if a.want_lab and not a.want_hall else "halls" if a.want_hall and not a.want_lab else "rooms"
        out.append(card(f"Free {kind} — {self.when_text(a)}", [", ".join(f"{r.name} ({r.capacity})" for r in free) or f"No free {kind}."], "free"))

    def ans_who(self, a: Ask, out: list):
        secs = set(a.sections)
        lines = []
        for al in self.d.allotments:
            if al.subject in a.subjects and (not secs or al.section in secs):
                lines.append(f"{self.sname(al.section)} — {self.sub[al.subject].short or self.sub[al.subject].code} ({al.kind}): " + (", ".join(self.tname(t) for t in al.teachers) or "not allotted"))
        for lb in self.d.labs:
            if lb.subject in a.subjects and (not secs or lb.section in secs):
                lines.append(f"{self.sname(lb.section)} — {self.sub[lb.subject].short or self.sub[lb.subject].code} lab: " + ", ".join(self.tname(t) for t in lb.teachers))
        for c in self.d.combined:
            if c.subject in a.subjects and (not secs or secs & set(c.sections)):
                lines.append(f"{', '.join(self.sname(s) for s in c.sections)} — {c.name}: " + ", ".join(self.tname(t) for t in c.teachers))
        if lines:
            out.append(card("Who teaches", lines, "list"))

    def ans_when(self, a: Ask, out: list):
        secs = a.sections or sorted({s for f in self.flats if f.subject in a.subjects for s in f.sections}, key=lambda s: self.sname(s))
        for sid in secs[:8]:
            items = sorted([f for f in self.flats if f.subject in a.subjects and sid in f.sections], key=lambda f: (f.day, f.period))
            if not items:
                continue
            lines = [f"{self.dname(g[0].day)} {self.line(g, ('teachers', 'rooms'))}" for g in self.group(items)]
            out.append(card(f"{', '.join(self.sub[s].short or self.sub[s].code for s in a.subjects[:3])} for {self.sname(sid)}", lines, "list"))

    def ans_load(self, a: Ask, out: list):
        for tid in a.teachers[:6]:
            hours = defaultdict(int)
            for f in self.flats:
                if tid in f.teachers:
                    hours["outside" if f.src == "duty" else "lab" if f.batch is not None else "class"] += f.duration
            t = self.tch[tid]
            limit = t.max_hours if t.max_hours is not None else self.st.cadre_max_hours.get(t.cadre)
            total = hours["class"] + hours["lab"] + hours["outside"]
            lines = [f"Class periods: {hours['class']}", f"Lab periods: {hours['lab']}"]
            if hours["outside"]:
                lines.append(f"First-year classes of other departments: {hours['outside']}")
            lines.append(f"Total: {total}" + (f" (limit {limit} for {t.cadre})" if limit else ""))
            out.append(card(f"{t.name} — weekly load", lines, "list"))

    def ans_tests(self, a: Ask, out: list):
        if not self.tests:
            out.append(card("IA tests", ["No IA test timetable has been prepared for this term yet."], "info"))
            return
        for t in self.tests:
            rows = t["rows"]
            lines = []
            for r in rows:
                if a.sections and r["section"] not in a.sections:
                    continue
                if a.subjects and not any(self.sub[s].code == r["code"] for s in a.subjects):
                    continue
                if a.teachers and r.get("staff") not in a.teachers and not set(r.get("invig", [])) & set(a.teachers):
                    continue
                role = ""
                if a.teachers:
                    role = " · concerned staff" if r.get("staff") in a.teachers else " · invigilator"
                lines.append(f"{r.get('date_text', '?')} {r.get('time_text', '')} — {r['class']} {r['subject']} ({r['code']}) in {' & '.join(r['room_names'])}{role}")
            if lines:
                out.append(card(t["name"], lines[:60], "list"))
        if not out:
            out.append(card("IA tests", ["Nothing matched in the IA test timetables."], "info"))


def card(title: str, lines: list[str], kind: str) -> dict:
    return {"title": title, "lines": lines, "kind": kind}
