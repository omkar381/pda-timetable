"""College-format layout of the master timetable.

Mirrors the department's printed timetable: one block per day, sections grouped
by semester (IIIA..IIIE, VA..VE, VIIA..VIID), a lunch column between periods IV
and V, labs written as "DSC C1-(L6)/CP C2-(L5)", and shared classes merged
across the rows of the sections that attend them. The same layout feeds the
web view, the PDF and the Excel export, so all three always agree.
"""
from __future__ import annotations

import re
from collections import defaultdict
from typing import Optional

from .checker import Flat
from .expand import TimeGrid
from .models import TermData

ROMAN = {1: "I", 2: "II", 3: "III", 4: "IV", 5: "V", 6: "VI", 7: "VII", 8: "VIII", 9: "IX", 10: "X"}


def section_label(name: str) -> str:
    m = re.match(r"^\s*(\d+)\s*[-_ ]?\s*([A-Za-z]+)\s*$", name)
    if m and int(m.group(1)) in ROMAN:
        return ROMAN[int(m.group(1))] + m.group(2).upper()
    return name


def section_letter(name: str) -> str:
    m = re.search(r"([A-Za-z])\s*$", name)
    return m.group(1).upper() if m else ""


def sem_key(s) -> tuple:
    m = re.match(r"\d+", s.semester or "") or re.match(r"\d+", s.name or "")
    return (int(m.group(0)) if m else 99, s.name)


def ordered_sections(data: TermData) -> list:
    return sorted(data.sections, key=sem_key)


def _group_key(f: Flat):
    if f.entry is not None:
        return ("e", f.entry)
    if f.batch is not None:
        return ("rb", f.day, f.period, f.duration, tuple(f.sections))
    return ("f", f.id)


class Labeler:
    def __init__(self, data: TermData):
        self.data = data
        self.subj = {s.id: (s.short or s.code) for s in data.subjects}
        self.code = {s.id: s.code for s in data.subjects}
        self.room = {r.id: r.name for r in data.rooms}
        self.sec = {s.id: s for s in data.sections}
        self.teacher = {t.id: (t.short or t.name) for t in data.teachers}
        self.comb = {c.id: c for c in data.combined}

    def base(self, f: Flat) -> str:
        if f.src == "cb" or f.subject_key.startswith("cb:"):
            cid = f.unit[3:] if f.unit.startswith("cb:") else f.subject_key[3:]
            c = self.comb.get(cid)
            if c and c.subject and c.subject in self.subj:
                return self.subj[c.subject]
            return c.name if c else f.label
        if f.subject and f.subject in self.subj:
            b = self.subj[f.subject]
        else:
            b = re.sub(r"-B\d+$", "", f.label)
        if f.label.endswith("(T)"):
            b += " TUTORIAL"
        elif f.label.endswith("(P)"):
            b += " LAB"
        return b

    def rooms(self, f: Flat) -> str:
        names = [self.room.get(r, "?") for r in f.rooms if r]
        return f"({','.join(names)})" if names else ""

    def text(self, parts: list[Flat]) -> str:
        """College style text for one cell."""
        if any(p.batch is not None for p in parts):
            out = []
            for p in sorted(parts, key=lambda x: x.batch or 0):
                sec = self.sec.get(p.sections[0]) if p.sections else None
                letter = section_letter(sec.name) if sec else ""
                rm = self.rooms(p)
                out.append(f"{self.base(p)} {letter}{(p.batch or 0) + 1}" + (f"-{rm}" if rm else "-(no lab!)"))
            return " / ".join(out)
        p = parts[0]
        rm = self.rooms(p)
        if p.rooms and not rm:
            rm = "(no room!)"
        return f"{self.base(p)}{rm}"

    def teachers(self, parts: list[Flat]) -> str:
        seen = []
        for p in parts:
            for t in p.teachers:
                n = self.teacher.get(t, "?")
                if n not in seen:
                    seen.append(n)
        return ", ".join(seen)


def columns(data: TermData) -> list[dict]:
    cols = []
    st = data.settings
    for q, p in enumerate(st.periods):
        cols.append({"kind": "period", "p": q, "label": p.label, "time": f"{p.start}-{p.end}" if p.start else "", "brk": p.break_after})
        if p.break_after == "long" and q < len(st.periods) - 1:
            nxt = st.periods[q + 1]
            cols.append({"kind": "lunch", "p": None, "label": "LUNCH", "time": f"{p.end}-{nxt.start}" if p.end and nxt.start else "", "brk": "none"})
    return cols


def college_matrix(data: TermData, flats: list[Flat], bad: Optional[set] = None, warn: Optional[set] = None) -> dict:
    bad = bad or set()
    warn = warn or set()
    grid = TimeGrid(data)
    lab = Labeler(data)
    cols = columns(data)
    col_of = {c["p"]: i for i, c in enumerate(cols) if c["kind"] == "period"}
    lunch_cols = [i for i, c in enumerate(cols) if c["kind"] == "lunch"]
    secs = ordered_sections(data)
    row_of = {s.id: i for i, s in enumerate(secs)}

    groups: dict = defaultdict(list)
    for f in flats:
        if 0 <= f.day < grid.D and 0 <= f.period < grid.P:
            groups[_group_key(f)].append(f)

    days = []
    for d in range(grid.D):
        R, P = len(secs), grid.P
        occ = [[[] for _ in range(P)] for _ in range(R)]
        for k, parts in groups.items():
            f0 = parts[0]
            if f0.day != d:
                continue
            rows = sorted({row_of[s] for p in parts for s in p.sections if s in row_of})
            for r in rows:
                for q in range(f0.period, min(P, f0.period + f0.duration)):
                    if k not in occ[r][q]:
                        occ[r][q].append(k)
        placed = [[False] * P for _ in range(R)]
        out_rows = []
        prev_sem = None
        for r, s in enumerate(secs):
            sem = sem_key(s)[0]
            cells = []
            if r == 0:
                for lc in lunch_cols:
                    cells.append({"col": lc, "colspan": 1, "rowspan": R, "text": "", "kind": "lunch"})
            for q in range(P):
                if placed[r][q]:
                    continue
                keys = occ[r][q]
                if len(keys) == 1:
                    k = keys[0]
                    parts = groups[k]
                    f0 = parts[0]
                    q2 = q
                    while q2 + 1 < P and occ[r][q2 + 1] == [k] and not placed[r][q2 + 1] and not _lunch_between(cols, col_of, q2):
                        q2 += 1
                    r2 = r
                    while r2 + 1 < R and all(occ[r2 + 1][x] == [k] and not placed[r2 + 1][x] for x in range(q, q2 + 1)) and sem_key(secs[r2 + 1])[0] == sem:
                        r2 += 1
                    # a multi-row merge must cover exactly the same columns in every row
                    for rr in range(r, r2 + 1):
                        for x in range(q, q2 + 1):
                            placed[rr][x] = True
                    ids = [p.id for p in parts]
                    kind = "lab" if any(p.batch is not None for p in parts) else ("shared" if (f0.src == "cb" or f0.subject_key.startswith("cb:")) else "lecture")
                    cells.append(
                        {
                            "col": col_of[q],
                            "colspan": col_of[q2] - col_of[q] + 1,
                            "rowspan": r2 - r + 1,
                            "text": lab.text(parts),
                            "teachers": lab.teachers(parts),
                            "kind": kind,
                            "bad": any(i in bad for i in ids),
                            "warn": any(i in warn for i in ids),
                            "entry": f0.entry,
                            "key": "|".join(map(str, k)),
                            "ids": ids,
                            "locked": any(p.locked for p in parts),
                        }
                    )
                elif len(keys) > 1:
                    placed[r][q] = True
                    txt = " | ".join(lab.text(groups[k]) for k in keys)
                    ids = [p.id for k in keys for p in groups[k]]
                    cells.append({"col": col_of[q], "colspan": 1, "rowspan": 1, "text": txt, "kind": "clash", "bad": True, "entry": None, "key": None, "ids": ids})
                else:
                    placed[r][q] = True
                    closed = not grid.open_for([s.id], d, q, 1)
                    cells.append({"col": col_of[q], "colspan": 1, "rowspan": 1, "text": "", "kind": "closed" if closed else "empty", "day": d, "period": q, "section": s.id})
            cells.sort(key=lambda c: c["col"])
            out_rows.append({"section": s.id, "label": section_label(s.name), "name": s.name, "group_start": prev_sem is not None and sem != prev_sem, "cells": cells})
            prev_sem = sem
        days.append({"name": grid.days[d], "rows": out_rows})
    return {"columns": cols, "days": days}


def _lunch_between(cols, col_of, q) -> bool:
    a, b = col_of.get(q), col_of.get(q + 1)
    return a is not None and b is not None and b - a > 1


def allotment_boxes(data: TermData) -> dict:
    """Per-section subject / teacher list, like the second page of the college timetable."""
    t_full = {t.id: t.name for t in data.teachers}
    subj = {s.id: s for s in data.subjects}
    boxes = []
    for s in ordered_sections(data):
        order: list[str] = []
        teachers: dict[str, list[str]] = defaultdict(list)
        for a in data.allotments:
            if a.section == s.id and a.subject in subj:
                if a.subject not in order:
                    order.append(a.subject)
                for t in a.teachers:
                    if t not in teachers[a.subject]:
                        teachers[a.subject].append(t)
        for l in data.labs:
            if l.section == s.id and l.subject in subj:
                if l.subject not in order:
                    order.append(l.subject)
                for t in l.teachers:
                    if t not in teachers[l.subject]:
                        teachers[l.subject].append(t)
        lines = []
        for sid in order:
            sb = subj[sid]
            names = " / ".join(t_full.get(t, "?").upper() for t in teachers[sid]) or "— (teacher not allotted)"
            lines.append({"subject": (sb.name or sb.short).upper(), "code": sb.code, "teachers": names, "missing": not teachers[sid]})
        sem = sem_key(s)[0]
        title = f"{ROMAN.get(sem, s.semester)} SEM {section_letter(s.name)} SECTION" if sem != 99 else f"SECTION {s.name}"
        boxes.append({"title": title, "section": s.id, "lines": lines})
    shared = []
    for c in data.combined:
        if not c.teachers:
            continue
        sb = subj.get(c.subject) if c.subject else None
        shared.append(
            {
                "title": c.name.upper(),
                "lines": [
                    {
                        "subject": (sb.name.upper() if sb else c.name.upper()),
                        "code": sb.code if sb else "",
                        "teachers": " / ".join(t_full.get(t, "?").upper() for t in c.teachers),
                        "missing": False,
                    }
                ],
                "sections": ", ".join(section_label(x.name) for x in data.sections if x.id in c.sections),
            }
        )
    labs = [{"name": r.name, "notes": r.notes} for r in data.rooms if r.type == "lab"]
    return {"sections": boxes, "shared": shared, "labs": labs}
