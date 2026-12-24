"""Reading a timetable from other sides: by hour, by class, by day, by subject, by teacher's hours, and which rooms are free.

Everything here is computed from the term data and the flat timetable; nothing is stored.
"""
from __future__ import annotations

import datetime as dt
import math
from collections import defaultdict
from typing import Optional

from .expand import TimeGrid, lab_groups
from .models import TermData

SAME_HOUR_MIN = 3  # a teacher with fewer classes a week cannot sensibly be spread over the day


def _hours(data: TermData, flats) -> dict[str, dict]:
    """teacher id -> {"count": [classes covering each period, over the week], "slots": {(day, period)}}"""
    P = len(data.settings.periods)
    out = {t.id: {"count": [0] * P, "slots": set(), "starts": set()} for t in data.teachers}
    for f in flats:
        for t in set(f.teachers):
            if t not in out:
                continue
            out[t]["starts"].add((f.day, f.period))
            for q in f.periods():
                if 0 <= q < P and (f.day, q) not in out[t]["slots"]:
                    out[t]["slots"].add((f.day, q))
                    out[t]["count"][q] += 1
    return out


def fair_share(load: int, periods: int) -> int:
    """The number of times a week one hour may come up for a teacher before it counts as too often."""
    return max(1, math.ceil(load / max(1, periods)))


def hour_fairness(data: TermData, flats) -> list[dict]:
    """How evenly each teacher's classes are spread over the hours of the day."""
    P = len(data.settings.periods)
    hours = _hours(data, flats)
    rows = []
    for t in data.teachers:
        h = hours[t.id]
        load, starts = len(h["slots"]), len(h["starts"])
        used = [q for q in range(P) if h["count"][q]]
        peak = max(h["count"], default=0)
        share = fair_share(load, P)
        only = starts >= SAME_HOUR_MIN and len({p for _, p in h["starts"]}) == 1
        state = "none" if not load else "only" if only else "uneven" if starts >= SAME_HOUR_MIN and peak > share + 2 else "ok"
        rows.append({"id": t.id, "name": t.name, "short": t.short, "cadre": t.cadre, "counts": h["count"], "load": load, "hours_used": len(used),
                     "peak": peak, "peak_periods": [q for q in range(P) if peak and h["count"][q] == peak], "share": share,
                     "first": h["count"][0] if P else 0, "last": h["count"][-1] if P else 0, "state": state})
    return rows


def same_hour_teachers(data: TermData, flats) -> list[dict]:
    return [r for r in hour_fairness(data, flats) if r["state"] == "only"]


def _subject_key(f) -> str:
    return f.subject or f.subject_key


def cells(data: TermData, flats) -> list[dict]:
    """One row per class (or lab batch) as printed in the hour and class views."""
    sec = {s.id: s for s in data.sections}
    tch = {t.id: t for t in data.teachers}
    rm = {r.id: r for r in data.rooms}
    sub = {s.id: s for s in data.subjects}
    out = []
    for f in flats:
        s = sub.get(f.subject or "")
        out.append({
            "day": f.day, "period": f.period, "duration": f.duration, "sections": [x for x in f.sections if x in sec], "batch": f.batch,
            "label": f.label, "code": s.code if s else "", "subject": s.name if s else "", "subject_id": f.subject or "",
            "teachers": [{"id": t, "name": tch[t].name} for t in dict.fromkeys(f.teachers) if t in tch],
            "rooms": [rm[r].name for r in dict.fromkeys(f.rooms) if r in rm],
            "lab": f.batch is not None or any(rm[r].type == "lab" for r in f.rooms if r in rm), "outside": f.src == "duty",
        })
    out.sort(key=lambda c: (c["day"], c["period"], c["label"], c["batch"] or 0))
    return out


def day_analysis(data: TermData, flats) -> list[dict]:
    """For each day: how many classes, halls, labs and teachers are engaged in every period, and the load of each class and teacher."""
    st = data.settings
    D, P = len(st.days), len(st.periods)
    grid = TimeGrid(data)
    halls = {r.id for r in data.rooms if r.type == "lecture"}
    labs = {r.id for r in data.rooms if r.type == "lab"}
    sec = [s.id for s in data.sections]
    tch = {t.id: t for t in data.teachers}
    out = []
    for d in range(D):
        S = [set() for _ in range(P)]
        T = [set() for _ in range(P)]
        R = [set() for _ in range(P)]
        sload: dict[str, set] = defaultdict(set)
        tload: dict[str, set] = defaultdict(set)
        for f in flats:
            if f.day != d:
                continue
            for q in f.periods():
                if not 0 <= q < P:
                    continue
                S[q].update(f.sections)
                T[q].update(f.teachers)
                R[q].update(r for r in f.rooms if r)
                for s in f.sections:
                    sload[s].add(q)
                for t in f.teachers:
                    tload[t].add(q)
        names = {s.id: s.name for s in data.sections}
        gaps = [{"section": names[s], "periods": [q for q in range(min(v), max(v)) if q not in v]} for s, v in sload.items() if s in names and v and len(v) < max(v) - min(v) + 1]
        out.append({
            "day": d, "name": st.days[d],
            "periods": [{"period": q, "closed": (d, q) in grid.closed, "sections": len(S[q] & set(sec)), "teachers": len(T[q] & set(tch)),
                         "halls": len(R[q] & halls), "labs": len(R[q] & labs), "free_sections": [names[s] for s in sec if s not in S[q]]} for q in range(P)],
            "sections": {s: len(sload.get(s, ())) for s in sec},
            "gaps": gaps,
            "teachers_free": sum(1 for t in tch if t not in tload),
            "over": [tch[t].name for t, v in tload.items() if t in tch and len(v) > st.max_teacher_periods_per_day],
            "class_periods": sum(len(v) for s, v in sload.items() if s in names),
        })
    return out


def subject_analysis(data: TermData, flats) -> list[dict]:
    """Every subject with the classes that take it: who teaches, hours needed and hours placed."""
    st = data.settings
    sec = {s.id: s for s in data.sections}
    tch = {t.id: t for t in data.teachers}
    sub = {s.id: s for s in data.subjects}
    need: dict[tuple[str, str], int] = defaultdict(int)
    who: dict[tuple[str, str], list] = defaultdict(list)
    kind: dict[tuple[str, str], set] = defaultdict(set)
    names: dict[str, str] = {}

    def want(s, k, hours, teachers, what):
        need[(s, k)] += hours
        kind[(s, k)].add(what)
        for t in teachers:
            if t not in who[(s, k)]:
                who[(s, k)].append(t)

    for a in data.allotments:
        want(a.section, a.subject, a.sessions * a.duration, a.teachers, {"tutorial": "Tutorial", "practical": "Practical"}.get(a.kind, "Theory"))
    for items in lab_groups(data).values():
        dur = max(i.duration for i in items)
        for i in items:
            want(i.section, i.subject, dur, i.teachers, "Lab")
    for c in data.combined:
        k = c.subject or f"cb:{c.id}"
        names[k] = c.name
        for i, s in enumerate(c.sections):
            want(s, k, c.sessions * c.duration, [c.teachers[i]] if len(c.teachers) == len(c.sections) else c.teachers, "Shared" if c.subject else "Activity")
    placed: dict[tuple[str, str], dict] = defaultdict(lambda: defaultdict(set))
    seen_by: dict[tuple[str, str], list] = defaultdict(list)
    for f in flats:
        if f.src == "duty":
            continue
        k = _subject_key(f)
        for s in f.sections:
            for q in f.periods():
                placed[(s, k)][f.batch].add((f.day, q))
            for t in f.teachers:
                if t not in seen_by[(s, k)]:
                    seen_by[(s, k)].append(t)
    keys = list(dict.fromkeys(list(need) + [x for x in placed if x[0] in sec]))
    by_sub: dict[str, list] = defaultdict(list)
    for s, k in keys:
        if s not in sec:
            continue
        v = placed.get((s, k), {})
        whole = v.get(None, set())
        got = max([len(whole | x) for b, x in v.items() if b is not None] or [len(whole)])
        slots = set().union(*v.values()) if v else set()
        n = need.get((s, k), 0)
        by_sub[k].append({
            "section": sec[s].name, "section_id": s, "semester": sec[s].semester, "teachers": [tch[t].name for t in (who.get((s, k)) or seen_by.get((s, k)) or []) if t in tch],
            "teacher_ids": [t for t in (who.get((s, k)) or seen_by.get((s, k)) or []) if t in tch], "kind": ", ".join(sorted(kind.get((s, k), ()))), "need": n, "placed": got,
            "days": [st.days[d] for d in sorted({d for d, _ in slots}) if d < len(st.days)], "periods": sorted({q for _, q in slots}),
            "state": "ok" if got == n else "short" if got < n else "extra",
        })
    out = []
    for k, rows in by_sub.items():
        s = sub.get(k)
        rows.sort(key=lambda r: r["section"])
        out.append({
            "id": k, "code": s.code if s else "", "name": s.name if s else names.get(k, k.removeprefix("raw:")), "short": (s.short or s.code) if s else names.get(k, ""),
            "ltp": f"{s.L or 0}-{s.T or 0}-{s.P or 0}" if s else "", "activity": s is None, "rows": rows,
            "sections": len(rows), "teachers": len({t for r in rows for t in r["teacher_ids"]}), "need": sum(r["need"] for r in rows), "placed": sum(r["placed"] for r in rows),
            "semesters": sorted({r["semester"] for r in rows if r["semester"]}),
        })
    out.sort(key=lambda x: (x["activity"], x["semesters"][:1], x["code"] or x["name"]))
    return out


def teacher_subjects(subjects: list[dict]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = defaultdict(list)
    for s in subjects:
        for r in s["rows"]:
            for t in r["teacher_ids"]:
                txt = s["short"] or s["code"] or s["name"]
                if txt not in out[t]:
                    out[t].append(txt)
    return out


def report(data: TermData, flats) -> dict:
    subs = subject_analysis(data, flats)
    by_t = teacher_subjects(subs)
    grid = TimeGrid(data)
    fair = hour_fairness(data, flats)
    for r in fair:
        r["subjects"] = by_t.get(r["id"], [])
    return {
        "days": data.settings.days,
        "periods": [p.model_dump() for p in data.settings.periods],
        "closed": sorted([list(x) for x in grid.closed]),
        "sections": [{"id": s.id, "name": s.name, "semester": s.semester, "strength": s.strength, "blocked": [list(x) for x in s.blocked]} for s in data.sections],
        "teachers": [{"id": t.id, "name": t.name, "unavailable": [list(x) for x in t.unavailable]} for t in data.teachers],
        "rooms": [{"id": r.id, "name": r.name, "type": r.type} for r in data.rooms],
        "cells": cells(data, flats), "by_day": day_analysis(data, flats), "subjects": subs, "fairness": fair,
    }


# ------------------------------------------------------------------ free rooms on a date


def free_rooms(engine, date: dt.date, start: int, end: int, holiday: Optional[str] = None) -> dict:
    """Which halls and labs are free on a date from ``start`` to ``end`` (minutes). Classes that an examination suspends do not count,
    the examination itself does. ``engine`` is a substitute.Engine of the term (it knows classes, examinations and period times)."""
    from .substitute import hm

    iso = date.isoformat()
    di = engine.dayidx.get(date.weekday())
    use: dict[str, list] = defaultdict(list)
    if not holiday and di is not None:
        for f in engine.flats:
            if f.day != di:
                continue
            a, b = engine.span(f.period, f.duration)
            sems = frozenset(engine.sections[s].semester for s in f.sections if s in engine.sections and engine.sections[s].semester)
            if engine.suspended(iso, a, b, sems):
                continue
            txt = f"{f.label} ({', '.join(engine.sections[s].name for s in f.sections if s in engine.sections)})" if f.sections else f.label
            for r in dict.fromkeys(x for x in f.rooms if x):
                use[r].append((a, b, txt))
    for tst, r in engine.exam_rows:
        if r["date"] == iso:
            for x in r["rooms"]:
                use[x].append((hm(r["start"]), hm(r["end"]), f"{tst['name']}: {r['subject']} ({r['class']})"))
    rooms = []
    first, last = engine.spans[0][0], engine.spans[-1][1]
    for r in engine.data.rooms:
        iv = sorted(set(use.get(r.id, ())))
        hits = [x for x in iv if x[0] < end and start < x[1]]
        free, at = [], first
        for a, b, _ in iv:
            if a > at:
                free.append((at, a))
            at = max(at, b)
        if at < last:
            free.append((at, last))
        rooms.append({
            "id": r.id, "name": r.name, "type": r.type, "capacity": r.capacity, "free": not hits,
            "busy_with": [{"start": a, "end": b, "what": w} for a, b, w in hits],
            "periods": [next((w for a, b, w in iv if a < pb and pa < b), "") for pa, pb in engine.spans],
            "free_windows": [list(x) for x in free if x[1] - x[0] >= 30],
        })
    rooms.sort(key=lambda r: (not r["free"], r["type"] != "lab", r["name"]))
    return {"date": iso, "weekday": date.strftime("%A"), "holiday": holiday, "working": di is not None and not holiday, "rooms": rooms,
            "periods": [{"label": p.label, "start": p.start, "end": p.end} for p in engine.st.periods]}
