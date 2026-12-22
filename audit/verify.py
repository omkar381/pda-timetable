"""Independent verifiers. They deliberately do NOT import app.checker / app.expand / app.solver / app.substitute:
every rule is re-derived here from the raw data model (app.models) so a shared wrong assumption in the
production generator and its checker can still be caught.

  * verify_timetable(data, entries)  -> list[Violation]
  * quality(data, entries)           -> dict of soft-quality measures
  * ExamVerifier                     -> CIE rows
  * sub_oracle                       -> who may *really* cover a slot
  * RefLedger                        -> independent leave-balance model
"""
from __future__ import annotations

import datetime as dt
import itertools
import math
from collections import defaultdict
from dataclasses import dataclass


@dataclass
class V:
    sev: str  # "hard" | "soft"
    code: str
    msg: str

    def __repr__(self):
        return f"[{self.sev}:{self.code}] {self.msg}"


# ----------------------------------------------------------------------------- timetable


def _batch_sizes(strength, n):
    base, extra = divmod(strength, n)
    return [base + (1 if i < extra else 0) for i in range(n)]


def expand(data, entries):
    """entries -> activities. Each activity: dict(id, key, kind, day, p0, dur, parts=[dict(sec, batch|None, teachers, room, size, subj)], allow_closed)"""
    secs = {s.id: s for s in data.sections}
    allot = {a.id: a for a in data.allotments}
    comb = {c.id: c for c in data.combined}
    labs: dict[str, list] = defaultdict(list)
    for l in data.labs:
        labs[f"{l.section}|{l.group}"].append(l)
    acts, bad = [], []
    for n, e in enumerate(entries):
        key, day, p0, rooms = e["key"], e["day"], e["period"], list(e.get("rooms") or [])
        if key.startswith("al:") and key[3:] in allot:
            a = allot[key[3:]]
            sec = secs.get(a.section)
            acts.append(dict(id=n, key=key, kind="al", day=day, p0=p0, dur=a.duration, allow_closed=False, ref=a,
                             parts=[dict(sec=a.section, batch=None, teachers=list(dict.fromkeys(a.teachers)), room=(rooms[0] if rooms else None),
                                         size=sec.strength if sec else 0, subj=a.subject, lab=a.kind == "practical")]))
        elif key.startswith("lab:") and "#" in key:
            g, j = key[4:].rsplit("#", 1)
            items = labs.get(g)
            if not items:
                bad.append(V("hard", "orphan", f"entry {key} has no lab group in the data"))
                continue
            sec = secs[items[0].section]
            nb = sec.batches
            sizes = _batch_sizes(sec.strength, nb)
            m = max(len(items), nb)
            j = int(j)
            parts = []
            for b in range(nb):
                i = (b + j) % m
                if i < len(items):
                    parts.append(dict(sec=sec.id, batch=b, teachers=list(dict.fromkeys(items[i].teachers)), room=(rooms[i] if i < len(rooms) else None),
                                      size=sizes[b], subj=items[i].subject, lab=True))
            acts.append(dict(id=n, key=key, kind="lab", day=day, p0=p0, dur=max(i.duration for i in items), allow_closed=False, ref=items, group=g, block=j, parts=parts))
        elif key.startswith("cb:") and key[3:] in comb:
            c = comb[key[3:]]
            total = sum(secs[s].strength for s in c.sections if s in secs)
            nrooms = len(c.rooms) + c.halls
            per = c.seats_per_room or (math.ceil(total / nrooms) if nrooms else 0)
            parts = [dict(sec=s, batch=None, teachers=(list(dict.fromkeys(c.teachers)) if i == 0 else []), room=None, size=0, subj=c.subject, lab=False)
                     for i, s in enumerate(dict.fromkeys(c.sections))]
            rr = [r for r in rooms if r]
            acts.append(dict(id=n, key=key, kind="cb", day=day, p0=p0, dur=c.duration, allow_closed=c.allow_closed, ref=c, parts=parts, rooms=rr, per_room=per))
        else:
            bad.append(V("hard", "orphan", f"entry {key} does not exist in the data (deleted allotment/lab/activity?)"))
    return acts, bad


def verify_timetable(data, entries, expect_complete=True) -> list[V]:
    st = data.settings
    D, P = len(st.days), len(st.periods)
    secs = {s.id: s for s in data.sections}
    rooms = {r.id: r for r in data.rooms}
    teachers = {t.id: t for t in data.teachers}
    acts, out = expand(data, entries)
    closed = {tuple(x) for x in st.closed}
    # --- bounds, breaks, closed, blocked
    for a in acts:
        d, p0, dur = a["day"], a["p0"], a["dur"]
        if not (0 <= d < D) or p0 < 0 or p0 + dur > P:
            out.append(V("hard", "bounds", f"{a['key']} at day {d} period {p0}+{dur} is outside the working week/day"))
            continue
        for q in range(p0, p0 + dur - 1):
            br = st.periods[q].break_after
            if br == "long" or (br == "short" and not st.blocks_may_cross_short_break):
                out.append(V("hard", "break", f"{a['key']} ({dur} periods) from period {p0} runs across a {br} break"))
                break
        for q in range(p0, p0 + dur):
            if (d, q) in closed and not a["allow_closed"]:
                out.append(V("hard", "closed", f"{a['key']} is placed in a closed (half-day) slot day {d} period {q}"))
            for pt in a["parts"]:
                s = secs.get(pt["sec"])
                if s and [d, q] in [list(x) for x in s.blocked]:
                    out.append(V("hard", "blocked", f"{a['key']} placed in {s.name}'s blocked slot day {d} period {q}"))
        if st.last_period_labs_only and a["kind"] == "al" and dur == 1 and p0 == P - 1 and not a["parts"][0].get("lab"):
            out.append(V("hard", "last_period", f"{a['key']}: single-period lecture in the last period"))
    # --- occupancy maps
    t_occ = defaultdict(list)  # (teacher, day, q) -> [(act id, part idx)]
    s_occ = defaultdict(list)  # (section, day, q) -> [(act id, batch|None)]
    r_occ = defaultdict(list)  # (room, day, q) -> [(act id, size)]
    for a in acts:
        for q in range(a["p0"], a["p0"] + a["dur"]):
            for i, pt in enumerate(a["parts"]):
                for t in pt["teachers"]:
                    t_occ[(t, a["day"], q)].append((a["id"], i))
                nb = secs[pt["sec"]].batches if pt["sec"] in secs else 1
                if pt["batch"] is None:
                    s_occ[(pt["sec"], a["day"], q)].append((a["id"], None))
                else:
                    s_occ[(pt["sec"], a["day"], q)].append((a["id"], pt["batch"]))
                if pt["room"]:
                    r_occ[(pt["room"], a["day"], q)].append((a["id"], pt["size"]))
            if a["kind"] == "cb":
                for r in a["rooms"]:
                    r_occ[(r, a["day"], q)].append((a["id"], a["per_room"]))
    # outside duties
    for du in data.duties:
        for (d, p) in du.slots:
            for q in range(p, p + du.duration):
                for t in du.teachers:
                    t_occ[(t, d, q)].append((f"duty:{du.id}", 0))
    for (t, d, q), lst in t_occ.items():
        if len(lst) > 1:
            out.append(V("hard", "teacher_clash", f"{teachers[t].name if t in teachers else t} is in {len(lst)} places on day {d} period {q}: {sorted(map(str, lst))}"))
    for (s, d, q), lst in s_occ.items():
        ids = {i for i, _ in lst}
        if len(ids) < 2 and len(lst) == len(set(lst)):
            continue
        bad = False
        for (i1, b1), (i2, b2) in itertools.combinations(lst, 2):
            if i1 == i2 and b1 != b2:
                continue
            if i1 == i2 and b1 == b2:
                bad = True
            elif b1 is None or b2 is None or b1 == b2:
                bad = True
        if bad:
            out.append(V("hard", "section_clash", f"section {secs[s].name if s in secs else s} double-booked on day {d} period {q}: {lst}"))
    for (r, d, q), lst in r_occ.items():
        if len(lst) < 2:
            continue
        rm = rooms.get(r)
        if rm is None:
            out.append(V("hard", "room_unknown", f"room {r} not in data"))
            continue
        if rm.type == "lab" and rm.shareable and sum(x for _, x in lst) <= rm.capacity:
            continue
        out.append(V("hard", "room_clash", f"room {rm.name} used by {len(lst)} activities on day {d} period {q} (sizes {[x for _, x in lst]}, capacity {rm.capacity}, shareable={rm.shareable})"))
    # --- room presence and capacity
    for a in acts:
        for pt in a["parts"]:
            if a["kind"] == "cb":
                continue
            r = pt["room"]
            if not r:
                out.append(V("hard", "no_room", f"{a['key']} batch {pt['batch']} has no room"))
            elif r not in rooms:
                out.append(V("hard", "room_unknown", f"{a['key']} uses unknown room {r}"))
            elif rooms[r].capacity < pt["size"] and not (rooms[r].type == "lab" and rooms[r].shareable and False):
                out.append(V("hard", "capacity", f"{a['key']}: room {rooms[r].name} seats {rooms[r].capacity} < {pt['size']} students"))
        if a["kind"] == "cb":
            n_need = len(a["ref"].rooms) + a["ref"].halls
            if len(a["rooms"]) < n_need:
                out.append(V("hard", "no_room", f"{a['key']} needs {n_need} rooms, has {len(a['rooms'])}"))
            for r in a["rooms"]:
                if r in rooms and rooms[r].capacity < a["per_room"]:
                    out.append(V("hard", "capacity", f"{a['key']}: room {rooms[r].name} seats {rooms[r].capacity} < {a['per_room']}"))
    # --- teacher availability
    for a in acts:
        for q in range(a["p0"], a["p0"] + a["dur"]):
            for pt in a["parts"]:
                for t in pt["teachers"]:
                    if t in teachers and [a["day"], q] in [list(x) for x in teachers[t].unavailable]:
                        out.append(V("hard", "unavailable", f"{teachers[t].name} placed in own unavailable slot day {a['day']} period {q} ({a['key']})"))
    # --- required placement counts
    placed = defaultdict(int)
    for a in acts:
        placed[a["key"]] += 1
    exp = {}
    labs = defaultdict(list)
    for l in data.labs:
        labs[f"{l.section}|{l.group}"].append(l)
    for a in data.allotments:
        exp[f"al:{a.id}"] = a.sessions
    for g, items in labs.items():
        sec = secs.get(items[0].section)
        nb = sec.batches if sec else 1
        for j in range(max(len(items), nb)):
            exp[f"lab:{g}#{j}"] = 1
    for c in data.combined:
        exp[f"cb:{c.id}"] = c.sessions
    if expect_complete:
        for k, n in exp.items():
            if placed.get(k, 0) < n:
                out.append(V("hard", "missing", f"{k}: {placed.get(k, 0)} of {n} required session(s) placed"))
    for k, n in placed.items():
        if k in exp and n > exp[k]:
            out.append(V("hard", "extra", f"{k}: {n} placed, only {exp[k]} required"))
    # --- per-unit per-day caps, lab block days
    per_day = defaultdict(int)
    for a in acts:
        per_day[(a["key"], a["day"])] += 1
    for (k, d), n in per_day.items():
        cap = None
        if k.startswith("al:") and k[3:] in {x.id for x in data.allotments}:
            cap = next(x.max_per_day for x in data.allotments if x.id == k[3:])
        elif k.startswith("cb:"):
            cap = next((x.max_per_day for x in data.combined if x.id == k[3:]), None)
        if cap and n > cap:
            out.append(V("hard", "max_per_day", f"{k}: {n} sessions on day {d}, limit {cap}"))
    if st.lab_blocks_on_different_days:
        byg = defaultdict(list)
        for a in acts:
            if a["kind"] == "lab":
                byg[a["group"]].append(a["day"])
        for g, ds in byg.items():
            if len(ds) != len(set(ds)):
                out.append(V("hard", "lab_same_day", f"lab group {g} has two blocks on the same day {sorted(ds)}"))
    # --- daily & weekly teacher limits, section daily limit
    t_day = defaultdict(set)
    for (t, d, q), lst in t_occ.items():
        t_day[(t, d)].add(q)
    for (t, d), qs in t_day.items():
        if t in teachers and len(qs) > st.max_teacher_periods_per_day:
            out.append(V("hard", "teacher_daily", f"{teachers[t].name} has {len(qs)} periods on day {d} (limit {st.max_teacher_periods_per_day})"))
    s_day = defaultdict(set)
    for (s, d, q) in s_occ:
        s_day[(s, d)].add(q)
    for (s, d), qs in s_day.items():
        if len(qs) > st.max_section_periods_per_day:
            out.append(V("hard", "section_daily", f"section {secs[s].name} has {len(qs)} periods on day {d} (limit {st.max_section_periods_per_day})"))
    week = defaultdict(set)
    for (t, d, q) in t_occ:
        week[t].add((d, q))
    for t, cells in week.items():
        if t in teachers:
            tc = teachers[t]
            lim = tc.max_hours if tc.max_hours is not None else st.cadre_max_hours.get(tc.cadre, 99)
            if len(cells) > lim:
                out.append(V("soft", "teacher_weekly", f"{tc.name} ({tc.cadre}) teaches {len(cells)} periods a week (limit {lim})"))
    # --- lab staff only in lab sessions
    from_lab = {t.id for t in data.teachers if t.cadre.strip().lower() in ("lab staff", "lab instructor", "instructor", "programmer", "technician")}
    for a in acts:
        for pt in a["parts"]:
            for t in pt["teachers"]:
                if t in from_lab and not pt.get("lab") and a["kind"] != "lab":
                    out.append(V("soft", "lab_staff_theory", f"lab staff {teachers[t].name} teaches theory {a['key']}"))
    # --- soft quality
    for t, ds in t_day.items():
        pass
    for (t, d), qs in t_day.items():
        qs = sorted(qs)
        run = best = 1
        for x, y in zip(qs, qs[1:]):
            run = run + 1 if y == x + 1 else 1
            best = max(best, run)
        if t in teachers and best > st.max_teacher_consecutive:
            out.append(V("soft", "consecutive", f"{teachers[t].name} has {best} consecutive periods on day {d} (preference {st.max_teacher_consecutive})"))
    return out


def hours_by_section_subject(data, entries):
    """Independent weekly hours per (section, subject, batch) actually placed."""
    acts, _ = expand(data, entries)
    got = defaultdict(int)
    for a in acts:
        for pt in a["parts"]:
            if a["kind"] == "cb":
                got[(pt["sec"], pt["subj"], None)] += a["dur"]
            elif a["kind"] == "lab":
                got[(pt["sec"], pt["subj"], pt["batch"])] += a["dur"]
            else:
                got[(pt["sec"], pt["subj"], None)] += a["dur"]
    return got


def required_hours(data):
    req = defaultdict(int)
    secs = {s.id: s for s in data.sections}
    for a in data.allotments:
        req[(a.section, a.subject, None)] += a.sessions * a.duration
    groups = defaultdict(list)
    for l in data.labs:
        groups[f"{l.section}|{l.group}"].append(l)
    for g, items in groups.items():
        nb = secs[items[0].section].batches
        for it in items:
            for b in range(nb):
                req[(it.section, it.subject, b)] += it.duration
    for c in data.combined:
        for s in dict.fromkeys(c.sections):
            req[(s, c.subject, None)] += c.sessions * c.duration
    return req


def quality(data, entries) -> dict:
    """Soft-quality measures (independent of the solver's own objective)."""
    st = data.settings
    acts, _ = expand(data, entries)
    s_cells = defaultdict(set)
    t_cells = defaultdict(set)
    for a in acts:
        for q in range(a["p0"], a["p0"] + a["dur"]):
            for pt in a["parts"]:
                s_cells[(pt["sec"], a["day"])].add(q)
                for t in pt["teachers"]:
                    t_cells[(t, a["day"])].add(q)
    def gaps(cells):
        g = 0
        for qs in cells.values():
            qs = sorted(qs)
            g += sum(max(0, y - x - 1) for x, y in zip(qs, qs[1:]))
        return g
    loads = defaultdict(int)
    for (t, d), qs in t_cells.items():
        loads[t] += len(qs)
    vals = list(loads.values()) or [0]
    mean = sum(vals) / len(vals)
    sd = (sum((v - mean) ** 2 for v in vals) / len(vals)) ** 0.5
    same_day_repeat = 0
    day_subj = defaultdict(int)
    for a in acts:
        if a["kind"] == "al":
            day_subj[(a["parts"][0]["sec"], a["parts"][0]["subj"], a["day"])] += 1
    same_day_repeat = sum(1 for v in day_subj.values() if v > 1)
    cons = 0
    for (t, d), qs in t_cells.items():
        qs = sorted(qs)
        run = 1
        for x, y in zip(qs, qs[1:]):
            run = run + 1 if y == x + 1 else 1
            if run > st.max_teacher_consecutive:
                cons += 1
    return {"section_gaps": gaps(s_cells), "teacher_gaps": gaps(t_cells), "teacher_load_mean": round(mean, 2), "teacher_load_sd": round(sd, 2),
            "teacher_load_max": max(vals), "subject_repeat_same_day": same_day_repeat, "consecutive_over_pref": cons}


# ----------------------------------------------------------------------------- exams


def hm(s):
    h, m = str(s).replace(".", ":").split(":")[:2]
    h, m = int(h), int(m)
    if h < 8:
        h += 12
    return h * 60 + m


def verify_exams(data, view, plan_exclude=(), leave_rows=(), covered_exam=()) -> list[V]:
    """view = app.cie.build(data, plan) result."""
    out = []
    rooms = {r.id: r for r in data.rooms}
    secs = {s.id: s for s in data.sections}
    teachers = {t.id: t for t in data.teachers}
    placed = [r for r in view["rows"] if r.get("slot")]
    unplaced = [r for r in view["rows"] if not r.get("slot")]
    for r in unplaced:
        out.append(V("hard", "exam_unscheduled", f"{r['class']} {r['subject']} has no session"))
    iv = {r["key"]: (r["date"], hm(r["start"]), hm(r["end"])) for r in placed}

    def ov(a, b):
        return a[0] == b[0] and a[1] < b[2] and b[1] < a[2]
    for a, b in itertools.combinations(placed, 2):
        if ov(iv[a["key"]], iv[b["key"]]) and a["section"] == b["section"]:
            out.append(V("hard", "exam_section_clash", f"section {a['class']} has {a['subject']} and {b['subject']} at overlapping times {iv[a['key']]}"))
        if ov(iv[a["key"]], iv[b["key"]]):
            for rm in set(a["rooms"]) & set(b["rooms"]):
                out.append(V("hard", "exam_room_clash", f"hall {rooms[rm].name} used by {a['class']} {a['subject']} and {b['class']} {b['subject']} at once"))
            pa = ([a["staff"]] if a["staff"] else []) + a["invig"]
            pb = ([b["staff"]] if b["staff"] else []) + b["invig"]
            for t in set(pa) & set(pb):
                out.append(V("hard", "exam_person_clash", f"{teachers[t].name if t in teachers else t} has two exam duties at overlapping times {iv[a['key']]}"))
    for r in placed:
        n = len(r["rooms"])
        have = (1 if r["staff"] else 0) + len(r["invig"])
        if n == 0:
            out.append(V("hard", "exam_no_hall", f"{r['class']} {r['subject']} has no hall"))
        if have < n:
            out.append(V("hard", "exam_uncovered", f"{r['class']} {r['subject']} on {r['date']}: {have} of {n} hall duties assigned (uncovered, must be flagged)"))
        sec = secs[r["section"]]
        for rm in r["rooms"]:
            per = math.ceil(sec.strength / max(1, n))
            if rm in rooms and rooms[rm].capacity < per:
                out.append(V("hard", "exam_capacity", f"{rooms[rm].name} seats {rooms[rm].capacity}, {r['class']} puts {per}"))
        ppl = ([r["staff"]] if r["staff"] else []) + r["invig"]
        for t in ppl:
            if t not in teachers:
                out.append(V("hard", "exam_ghost", f"{r['class']} {r['subject']} on {r['date']}: duty assigned to '{t}' who is no longer in the faculty list"))
                continue
            if t in plan_exclude:
                out.append(V("hard", "exam_excluded", f"{teachers[t].name} marked away but has duty on {r['date']}"))
            for (key, d, half) in leave_rows:
                if key == (teachers[t].short or teachers[t].name).strip().lower() and d == r["date"] and (key, d) not in covered_exam:
                    out.append(V("hard", "exam_on_leave", f"{teachers[t].name} has an exam duty on {d} but is on approved leave ({half or 'full day'})"))
            for (d0, s0, e0) in [iv[r["key"]]]:
                for x in teachers[t].unavailable:
                    pass
    return out


# ----------------------------------------------------------------------------- substitutes


def period_spans(st):
    spans = []
    for i, p in enumerate(st.periods):
        try:
            a, b = hm(p.start), hm(p.end)
            assert b > a
        except Exception:
            a, b = 9 * 60 + i * 60, 10 * 60 + i * 60
        spans.append((a, b))
    return spans


def teacher_busy_intervals(data, entries):
    """(teacher id, day idx) -> list of (start, end) minutes, from the independent expansion."""
    spans = period_spans(data.settings)
    acts, _ = expand(data, entries)
    secsem = {s.id: str(s.semester) for s in data.sections}
    busy = defaultdict(list)
    for a in acts:
        iv = (spans[a["p0"]][0], spans[min(len(spans) - 1, a["p0"] + a["dur"] - 1)][1])
        sems = frozenset(secsem.get(pt["sec"], "") for pt in a["parts"])
        for pt in a["parts"]:
            for t in pt["teachers"]:
                busy[(t, a["day"])].append(iv + (sems,))
    for du in data.duties:
        for (d, p) in du.slots:
            iv = (spans[p][0], spans[min(len(spans) - 1, p + du.duration - 1)][1])
            for t in du.teachers:
                busy[(t, d)].append(iv + (frozenset(),))
    return busy


def long_break_end(st):
    spans = period_spans(st)
    idx = next((i for i, p in enumerate(st.periods) if p.break_after == "long"), len(st.periods) // 2 - 1)
    return spans[max(0, min(idx, len(spans) - 1))][1]


def overlap(a0, a1, b0, b1):
    return a0 < b1 and b0 < a1


def is_suspended(susp, date, a, b, sems):
    """Policy (HOD, 2026-12-21): an examination suspends the regular classes of the semesters that write it, for the session."""
    if not susp or not sems or "" in sems:
        return False
    return any(overlap(sa, sb, a, b) and sems <= ss for sa, sb, ss in susp.get(date, ()))


def oracle_eligible(data, entries, view_rows, leaves, taken, absent_id, date, start, end, kind, lab_slot, exclude_ids=(), susp=None):
    """Independent candidate pool for one slot.

    leaves: {(teacher key lower, iso date): [half,...]} approved leave; taken: [(teacher key lower, date, start, end)] other substitutions;
    returns {teacher id: reason or None}  (None = eligible)."""
    st = data.settings
    day_idx = None
    d = dt.date.fromisoformat(date)
    for i, name in enumerate(st.days):
        if name.strip().lower()[:3] == d.strftime("%a").lower():
            day_idx = i
    spans = period_spans(st)
    lunch_end = long_break_end(st)
    busy = teacher_busy_intervals(data, entries)
    lab_cadres = ("lab staff", "lab instructor", "instructor", "programmer", "technician")
    exam_iv = defaultdict(list)
    for r in view_rows:
        if r.get("date") and r.get("start"):
            for t in ([r["staff"]] if r.get("staff") else []) + list(r.get("invig") or []):
                exam_iv[(t, r["date"])].append((hm(r["start"]), hm(r["end"])))
    res = {}
    for t in data.teachers:
        key = (t.short or t.name).strip().lower()
        why = None
        if t.id == absent_id:
            why = "absent"
        elif t.cadre.strip().lower() in lab_cadres and not lab_slot:
            why = "lab staff only labs"
        elif kind == "exam" and t.id in exclude_ids:
            why = "excluded from invigilation"
        else:
            for half in leaves.get((key, date), ()):
                if not half or (half == "FN" and start < lunch_end) or (half == "AN" and start >= lunch_end):
                    why = "on approved leave"
            if why is None and day_idx is not None:
                for p, (a, b) in enumerate(spans):
                    if overlap(a, b, start, end) and [day_idx, p] in [list(x) for x in t.unavailable]:
                        why = "unavailable slot"
                if why is None and any(overlap(a, b, start, end) and not is_suspended(susp, date, a, b, sems) for a, b, sems in busy.get((t.id, day_idx), ())):
                    why = "own class/lab"
            if why is None and any(overlap(a, b, start, end) for a, b in exam_iv.get((t.id, date), ())):
                why = "exam duty"
            if why is None and any(k == key and dd == date and overlap(a, b, start, end) for k, dd, a, b in taken):
                why = "already substituting"
        res[t.id] = why
    return res


def max_coverage(slots, options):
    """Exhaustive: slots = [(id, start, end, date)]; options = {slot id: [teacher ids]}.
    Returns the maximum number of slots that can be covered with no teacher double-booked (overlapping)."""
    ids = [s[0] for s in slots]
    info = {s[0]: s for s in slots}
    best = 0

    def clash(t, assigned, sid):
        _, s0, e0, d0 = info[sid]
        for sid2, t2 in assigned.items():
            if t2 == t:
                _, s1, e1, d1 = info[sid2]
                if d0 == d1 and overlap(s0, e0, s1, e1):
                    return True
        return False

    def rec(i, assigned, covered):
        nonlocal best
        if covered + (len(ids) - i) <= best:
            return
        if i == len(ids):
            best = max(best, covered)
            return
        sid = ids[i]
        for t in options.get(sid, []):
            if not clash(t, assigned, sid):
                assigned[sid] = t
                rec(i + 1, assigned, covered + 1)
                del assigned[sid]
        rec(i + 1, assigned, covered)
    rec(0, {}, 0)
    return best


# ----------------------------------------------------------------------------- leave accounting


class RefLedger:
    """Independent leave-balance model: a plain list of events per (teacher, type, year).
    balance = credits + carry-in + adjustments - sum(valid approved deductions) + sum(refunds) - lapses/carry-out
    The reference never reads app.leave.ledger tables; the caller feeds it the events it expects."""

    def __init__(self):
        self.credit = defaultdict(float)
        self.adjust = defaultdict(float)
        self.debits = {}  # app id -> (acct, days)
        self.refunded = set()

    def add_credit(self, acct, d):
        self.credit[acct] += d

    def add_adjust(self, acct, d):
        self.adjust[acct] += d

    def approve(self, app_id, acct, days):
        if app_id not in self.debits:
            self.debits[app_id] = (acct, days)

    def cancel(self, app_id):
        if app_id in self.debits:
            self.refunded.add(app_id)

    def balance(self, acct):
        used = sum(d for a, (ac, d) in self.debits.items() if ac == acct and a not in self.refunded)
        return round(self.credit[acct] + self.adjust[acct] - used, 2)


def max_cov_cpsat(slots, options):
    """Independent maximum coverage with CP-SAT. slots=[(id,start,end,date)], options={id:[teacher ids]}."""
    from ortools.sat.python import cp_model
    m = cp_model.CpModel()
    x = {}
    for sid, s0, e0, dd in slots:
        for t in options.get(sid, []):
            x[(sid, t)] = m.NewBoolVar(f"x{sid}_{t}")
        m.AddAtMostOne([x[(sid, t)] for t in options.get(sid, [])]) if options.get(sid) else None
    info = {s[0]: s for s in slots}
    ids = list(info)
    for i in range(len(ids)):
        for j in range(i + 1, len(ids)):
            a, b = info[ids[i]], info[ids[j]]
            if a[3] == b[3] and overlap(a[1], a[2], b[1], b[2]):
                for t in set(options.get(a[0], [])) & set(options.get(b[0], [])):
                    m.AddBoolOr([x[(a[0], t)].Not(), x[(b[0], t)].Not()])
    m.Maximize(sum(x.values()) if x else 0)
    s = cp_model.CpSolver()
    s.parameters.max_time_in_seconds = 20
    s.parameters.num_workers = 1
    st = s.Solve(m)
    assert st in (cp_model.OPTIMAL, cp_model.FEASIBLE)
    return int(round(s.ObjectiveValue()))
