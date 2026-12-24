"""Timetable generator and minimal-change repair, built on OR-Tools CP-SAT.

Hard rules (never broken in a returned timetable):
  * a section / batch, teacher or room is in one place at a time
  * labs shareable only up to their seats; every room big enough
  * sessions do not cross breaks; teachers' unavailable slots respected
  * each unit placed exactly ``count`` times, at most ``max_per_day`` a day
  * lab rotation blocks on different days (setting); fixed and locked slots kept
  * daily limits for sections and teachers
Soft rules (minimised): student and teacher gaps, last-period use, long
teacher runs, teacher "avoid" slots, and in repair mode every moved class.

Lecture halls are handled as a pool: the main model only guarantees that, at
every period and for every seat size, enough halls are free (an exact Hall
condition for nested capacities). Real halls are given afterwards, day by day.
If that ever fails, the model is solved again with explicit hall choice.
After solving, the independent checker re-checks everything.
"""
from __future__ import annotations

import os
import threading
import time
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Callable, Optional

from ortools.sat.python import cp_model

from .checker import check_flats, entries_to_flats
from .expand import TimeGrid, Unit, build_units, duty_busy
from .models import Entry, TermData


@dataclass
class SolveResult:
    status: str  # optimal | feasible | partial | infeasible | timeout | invalid | cancelled
    entries: list[Entry] = field(default_factory=list)
    unplaced: list[dict] = field(default_factory=list)
    objective: Optional[float] = None
    messages: list[str] = field(default_factory=list)
    seconds: float = 0.0
    moved: Optional[int] = None


class _Progress(cp_model.CpSolverSolutionCallback):
    def __init__(self, cb, stop_event):
        super().__init__()
        self.cb = cb
        self.stop_event = stop_event
        self.n = 0
        self.t0 = time.time()

    def on_solution_callback(self):
        self.n += 1
        if self.cb:
            try:
                self.cb({"solutions": self.n, "objective": self.ObjectiveValue(), "seconds": round(time.time() - self.t0, 1)})
            except Exception:
                pass
        if self.stop_event is not None and self.stop_event.is_set():
            self.StopSearch()


def _workers() -> int:
    env = os.environ.get("TT_SOLVER_WORKERS")
    if env and env.isdigit():
        return max(1, int(env))
    cpus = os.cpu_count() or 1
    if os.environ.get("TT_OFFLINE") == "1":
        # desktop app: the window, the page and Windows itself run on this PC too,
        # so keep two threads free or the program lags / shows "Not responding"
        cpus -= 2
    return max(1, min(8, cpus))


class _Model:
    def __init__(
        self,
        data: TermData,
        units: list[Unit],
        *,
        locked: list[Entry],
        reference: Optional[list[Entry]],
        allow_unplaced: bool,
        explicit_halls: bool,
        soft: bool = True,
    ):
        self.data = data
        self.units = units
        self.grid = TimeGrid(data)
        self.m = cp_model.CpModel()
        self.allow_unplaced = allow_unplaced
        self.explicit_halls = explicit_halls
        self.messages: list[str] = []
        self.rooms = {r.id: r for r in data.rooms}
        self.halls = [r for r in data.rooms if r.type == "lecture" and r.common]
        self.labs = [r for r in data.rooms if r.type == "lab" and r.common]
        self.teachers = {t.id: t for t in data.teachers}
        # fixed outside duties (e.g. first-year classes of other departments): those hours are taken
        self.duty = duty_busy(data)
        self.x: dict[int, dict[tuple[int, int], cp_model.IntVar]] = {}
        self.z: dict[str, dict[str, cp_model.IntVar]] = {}
        self.y: dict[tuple, cp_model.IntVar] = {}
        self.miss: dict[int, cp_model.IntVar] = {}
        self.obj: list = []
        self.locked = locked
        self.reference = reference or []
        self._build(soft)

    # -- helpers -------------------------------------------------------------
    def _candidates(self, req) -> list[str]:
        if req.pool:
            opts = self.halls
        elif req.candidates:
            opts = [self.rooms[r] for r in req.candidates if r in self.rooms]
        else:
            opts = self.labs
        out = []
        for r in opts:
            if r.capacity >= req.need or (r.shareable and r.type == "lab" and r.capacity >= req.need):
                out.append(r.id)
        return out

    def _domain(self, u: Unit) -> list[tuple[int, int]]:
        g = self.grid
        out = []
        for d in range(g.D):
            for p in g.starts(u.duration):
                if not g.open_for(u.sections, d, p, u.duration, u.allow_closed):
                    continue
                if self.data.settings.last_period_labs_only and u.src != "lab" and u.duration == 1 and p == g.P - 1:
                    continue
                ok = True
                for t in u.teachers:
                    tch = self.teachers.get(t)
                    if tch and any([d, q] in tch.unavailable for q in range(p, p + u.duration)):
                        ok = False
                        break
                    if any((d, q) in self.duty.get(t, ()) for q in range(p, p + u.duration)):
                        ok = False
                        break
                if ok:
                    out.append((d, p))
        return out

    # -- model ---------------------------------------------------------------
    def _build(self, soft: bool):
        m, g, st = self.m, self.grid, self.data.settings
        W = st.weights
        lock_by_key: dict[str, list[Entry]] = defaultdict(list)
        for e in self.locked:
            lock_by_key[e.key].append(e)

        sec_cover = defaultdict(list)  # (s, d, q) -> vars (whole section units)
        tea_cover = defaultdict(list)
        sec_day = defaultdict(list)  # (s, d) -> (var, weight)
        tea_day = defaultdict(list)
        room_terms = defaultdict(list)  # (room, d, q) -> (var, size)
        pool_terms = defaultdict(list)  # (d, q) -> (need, var)
        zfixed: dict[str, str] = {}

        # room choices locked by locked entries
        for u in self.units:
            for e in lock_by_key.get(u.key, []):
                for i, req in enumerate(u.reqs):
                    if req.active and i < len(e.rooms) and e.rooms[i] and (not req.pool or self.explicit_halls):
                        zfixed[req.zkey] = e.rooms[i]

        for ui, u in enumerate(self.units):
            dom = self._domain(u)
            forced = []
            for e in lock_by_key.get(u.key, []):
                if (e.day, e.period) in dom:
                    forced.append((e.day, e.period))
                else:
                    self.messages.append(f"Lock on {u.label} at {g.slot_name(e.day, e.period)} could not be kept (slot no longer allowed).")
            for d, p in u.fixed:
                if (d, p) in dom and (d, p) not in forced:
                    forced.append((d, p))
            forced = forced[: u.count]
            xs = {}
            for d, p in dom:
                v = m.NewBoolVar(f"x{ui}_{d}_{p}")
                xs[(d, p)] = v
            for fp in forced:
                m.Add(xs[fp] == 1)
            self.x[ui] = xs
            if self.allow_unplaced:
                miss = m.NewIntVar(0, u.count, f"miss{ui}")
                self.miss[ui] = miss
                m.Add(sum(xs.values()) + miss == u.count)
                self.obj.append(10000 * miss)
            else:
                if len(xs) < u.count:
                    m.AddBoolOr([])  # infeasible on purpose
                    self.messages.append(f"{u.label}: not enough allowed slots.")
                m.Add(sum(xs.values()) == u.count)
            for d in range(g.D):
                day_vars = [v for (dd, _), v in xs.items() if dd == d]
                if day_vars and len(day_vars) > u.max_per_day:
                    m.Add(sum(day_vars) <= u.max_per_day)

            for (d, p), v in xs.items():
                for q in range(p, p + u.duration):
                    for s in u.sections:
                        sec_cover[(s, d, q)].append(v)
                    for t in u.teachers:
                        tea_cover[(t, d, q)].append(v)
                for s in u.sections:
                    sec_day[(s, d)].append((v, u.duration))
                for t in u.teachers:
                    tea_day[(t, d)].append((v, u.duration))

            # rooms
            for ri, req in enumerate(u.reqs):
                if not req.active:
                    continue
                if req.pool and not self.explicit_halls and u.duration == 1:
                    for (d, p), v in xs.items():
                        for q in range(p, p + u.duration):
                            pool_terms[(d, q)].append((req.need, v))
                    continue
                if req.pool:  # exact hall choice per session (multi-period classes keep one hall)
                    cands = self._candidates(req)
                    if not cands:
                        m.AddBoolOr([])
                        self.messages.append(f"{u.label}: no lecture hall is big enough.")
                        continue
                    lock_room = {
                        (e.day, e.period): e.rooms[ri]
                        for e in lock_by_key.get(u.key, [])
                        if ri < len(e.rooms) and e.rooms[ri] in cands
                    }
                    for (d, p), v in xs.items():
                        ys = []
                        for r in cands:
                            y = m.NewBoolVar("")
                            ys.append(y)
                            self.y[(ui, ri, d, p, r)] = y
                            if lock_room.get((d, p)) and lock_room[(d, p)] != r:
                                m.Add(y == 0)
                            for q in range(p, p + u.duration):
                                room_terms[(r, d, q)].append((y, req.size))
                        m.Add(sum(ys) == v)
                    continue
                cands = self._candidates(req)
                if req.zkey in zfixed and zfixed[req.zkey] in cands:
                    cands = [zfixed[req.zkey]]
                if not cands:
                    m.AddBoolOr([])
                    self.messages.append(f"{u.label}: no room is big enough.")
                    continue
                if len(cands) == 1:
                    for (d, p), v in xs.items():
                        for q in range(p, p + u.duration):
                            room_terms[(cands[0], d, q)].append((v, req.size))
                    self.z.setdefault(req.zkey, {})
                    if cands[0] not in self.z[req.zkey]:
                        one = m.NewConstant(1)
                        self.z[req.zkey][cands[0]] = one
                    continue
                zs = self.z.get(req.zkey)
                if zs is None:
                    zs = {r: m.NewBoolVar(f"z_{req.zkey}_{r}") for r in cands}
                    m.AddExactlyOne(zs.values())
                    self.z[req.zkey] = zs
                for (d, p), v in xs.items():
                    for r, zv in zs.items():
                        y = m.NewBoolVar("")
                        m.AddImplication(y, v)
                        m.AddImplication(y, zv)
                        m.AddBoolOr([y, v.Not(), zv.Not()])
                        self.y[(ui, ri, d, p, r)] = y
                        for q in range(p, p + u.duration):
                            room_terms[(r, d, q)].append((y, req.size))

        # lab groups: different days + symmetry breaking
        groups = defaultdict(list)
        for ui, u in enumerate(self.units):
            if u.group:
                groups[u.group].append(ui)
        for gk, uis in groups.items():
            n = len(uis)
            if st.lab_blocks_on_different_days and n <= g.D:
                for d in range(g.D):
                    vs = [v for ui in uis for (dd, _), v in self.x[ui].items() if dd == d]
                    if len(vs) > 1:
                        m.AddAtMostOne(vs)
            u0 = self.units[uis[0]]
            has_lock = any(lock_by_key.get(self.units[ui].key) for ui in uis)
            if u0.symmetric and not self.allow_unplaced and not has_lock and n > 1:
                order = sorted(uis, key=lambda i: self.units[i].block)
                tvars = []
                for ui in order:
                    tv = sum((d * g.P + p) * v for (d, p), v in self.x[ui].items())
                    tvars.append(tv)
                for a, b in zip(tvars, tvars[1:]):
                    m.Add(a < b)

        # clashes
        for vs in sec_cover.values():
            if len(vs) > 1:
                m.AddAtMostOne(vs)
        for vs in tea_cover.values():
            if len(vs) > 1:
                m.AddAtMostOne(vs)
        for (r, d, q), terms in room_terms.items():
            room = self.rooms[r]
            if room.shareable and room.type == "lab":
                if sum(sz for _, sz in terms) > room.capacity:
                    m.Add(sum(sz * v for v, sz in terms) <= room.capacity)
            elif len(terms) > 1:
                m.AddAtMostOne([v for v, _ in terms])

        # lecture hall pool (Hall's condition for nested capacities)
        if pool_terms:
            needs = sorted({n for terms in pool_terms.values() for n, _ in terms})
            for (d, q), terms in pool_terms.items():
                for c in needs:
                    big_halls = [h for h in self.halls if h.capacity >= c]
                    lhs = [v for n, v in terms if n >= c]
                    if not lhs:
                        continue
                    used_explicit = []
                    for h in big_halls:
                        used_explicit += [v for v, _ in room_terms.get((h.id, d, q), [])]
                    if len(lhs) + len(used_explicit) > len(big_halls):
                        m.Add(sum(lhs) + sum(used_explicit) <= len(big_halls))

        # daily limits
        for (s, d), terms in sec_day.items():
            if sum(w for _, w in terms) > st.max_section_periods_per_day:
                m.Add(sum(w * v for v, w in terms) <= st.max_section_periods_per_day)
        for (t, d), terms in tea_day.items():
            outside = sum(1 for dd, _ in self.duty.get(t, ()) if dd == d)  # duty periods count towards the day
            cap = max(0, st.max_teacher_periods_per_day - outside)
            if sum(w for _, w in terms) > cap:
                m.Add(sum(w * v for v, w in terms) <= cap)

        if not soft:
            return

        # soft: gaps
        def gaps(cover, ids, weight):
            if weight <= 0:
                return
            for who in ids:
                for d in range(g.D):
                    busy = [cover.get((who, d, q), []) for q in range(g.P)]
                    if sum(1 for b in busy if b) < 2:
                        continue
                    pre = [None] * g.P
                    suf = [None] * g.P
                    for q in range(1, g.P):
                        pv = m.NewBoolVar("")
                        if busy[q - 1]:
                            m.Add(pv >= sum(busy[q - 1]))
                        if pre[q - 1] is not None:
                            m.Add(pv >= pre[q - 1])
                        pre[q] = pv
                    for q in range(g.P - 2, -1, -1):
                        sv = m.NewBoolVar("")
                        if busy[q + 1]:
                            m.Add(sv >= sum(busy[q + 1]))
                        if suf[q + 1] is not None:
                            m.Add(sv >= suf[q + 1])
                        suf[q] = sv
                    for q in range(1, g.P - 1):
                        gv = m.NewBoolVar("")
                        m.Add(gv >= pre[q] + suf[q] - 1 - (sum(busy[q]) if busy[q] else 0))
                        self.obj.append(weight * gv)

        # the section "busy" signal must count lab blocks too; sec_cover already has them
        gaps(sec_cover, [s.id for s in self.data.sections], W.section_gap)
        gaps(tea_cover, [t.id for t in self.data.teachers], W.teacher_gap)

        if getattr(W, "morning", 0) > 0:
            # like the college timetable: fill the morning first, the afternoon after
            for (s, d, q), vs in sec_cover.items():
                if q > 0:
                    self.obj.append(W.morning * q * sum(vs))

        if W.last_period > 0:
            for d in range(g.D):
                for s in self.data.sections:
                    vs = sec_cover.get((s.id, d, g.P - 1), [])
                    if vs:
                        self.obj.append(W.last_period * sum(vs))

        if W.teacher_consecutive > 0:
            k = st.max_teacher_consecutive
            for t in self.data.teachers:
                for d in range(g.D):
                    for seg in g.segments():
                        for i in range(len(seg) - k):
                            window = [v for q in seg[i : i + k + 1] for v in tea_cover.get((t.id, d, q), [])]
                            fixed = sum(1 for q in seg[i : i + k + 1] if (d, q) in self.duty.get(t.id, ()))
                            if window and len(window) + fixed > k:
                                over = m.NewIntVar(0, len(window) + fixed, "")
                                m.Add(over >= sum(window) + fixed - k)
                                self.obj.append(W.teacher_consecutive * over)

        if W.hour_spread > 0 and len(self.data.teachers):
            # fair hours: one period of the day should not come up for a teacher more often than an even share of the week
            from .analysis import fair_share

            for t in self.data.teachers:
                duty = [sum(1 for d in range(g.D) if (d, q) in self.duty.get(t.id, ())) for q in range(g.P)]
                load = sum(u.count * u.duration for u in self.units if t.id in u.teachers) + sum(duty)
                if load < 2:
                    continue
                share = fair_share(load, g.P)
                for q in range(g.P):
                    vs = [v for d in range(g.D) for v in tea_cover.get((t.id, d, q), [])]
                    if len(vs) + duty[q] > share:
                        over = m.NewIntVar(0, len(vs) + duty[q], "")
                        m.Add(over >= sum(vs) + duty[q] - share)
                        self.obj.append(W.hour_spread * over)

        if W.teacher_avoid > 0:
            for t in self.data.teachers:
                for d, q in t.avoid:
                    vs = tea_cover.get((t.id, d, q), [])
                    if vs:
                        self.obj.append(W.teacher_avoid * sum(vs))

        # minimal change against a reference timetable
        if self.reference:
            ref_pos: dict[str, set] = defaultdict(set)
            ref_room: dict[str, str] = {}
            umap = {u.key: u for u in self.units}
            for e in self.reference:
                u = umap.get(e.key)
                if not u:
                    continue
                ref_pos[u.family].add((e.day, e.period))
                for i, req in enumerate(u.reqs):
                    if i < len(e.rooms) and e.rooms[i]:
                        ref_room[req.zkey] = e.rooms[i]
            fam_units = defaultdict(list)
            for ui, u in enumerate(self.units):
                fam_units[u.family].append(ui)
            self.moved_terms = []
            for fam, uis in fam_units.items():
                pos = ref_pos.get(fam)
                if not pos:
                    continue
                stay = [self.x[ui][p] for ui in uis for p in pos if p in self.x[ui]]
                total = sum(self.units[ui].count for ui in uis)
                moved = m.NewIntVar(0, total, "")
                m.Add(moved >= min(total, len(pos)) - sum(stay))
                self.moved_terms.append(moved)
                self.obj.append(W.change * 10 * moved)
                for ui in uis:
                    for p, v in self.x[ui].items():
                        m.AddHint(v, 1 if p in pos else 0)
            for zk, zs in self.z.items():
                r = ref_room.get(zk)
                if r and r in zs and len(zs) > 1:
                    self.obj.append(W.change * (1 - zs[r]))
                    for rr, zv in zs.items():
                        m.AddHint(zv, 1 if rr == r else 0)

        if self.obj:
            m.Minimize(sum(self.obj))


def _assign_halls(data: TermData, units: list[Unit], entries: list[Entry], reference: list[Entry], locked: list[Entry]) -> bool:
    """Fill pool hall requirements in place. Returns False if some day fails."""
    g = TimeGrid(data)
    halls = [r for r in data.rooms if r.type == "lecture" and r.common]
    umap = {u.key: u for u in units}
    sections = {s.id: s for s in data.sections}
    W = data.settings.weights
    used = defaultdict(set)  # (d, q) -> explicit rooms in use
    for e in entries:
        u = umap[e.key]
        for i, req in enumerate(u.reqs):
            if i < len(e.rooms) and e.rooms[i]:
                for q in range(e.period, e.period + u.duration):
                    used[(e.day, q)].add(e.rooms[i])
    ref_room = {}
    for e in (reference or []) + (locked or []):
        u = umap.get(e.key)
        if not u:
            continue
        for i, req in enumerate(u.reqs):
            if req.pool and i < len(e.rooms) and e.rooms[i]:
                ref_room[(e.key, e.day, e.period, i)] = e.rooms[i]
    for d in range(g.D):
        sess = []
        for ei, e in enumerate(entries):
            if e.day != d:
                continue
            u = umap[e.key]
            for i, req in enumerate(u.reqs):
                if req.pool and req.active and not (i < len(e.rooms) and e.rooms[i]):
                    sess.append((ei, i, u, req))
        if not sess:
            continue
        m = cp_model.CpModel()
        a = {}
        obj = []
        cover = defaultdict(list)
        sec_hall = defaultdict(list)
        for si, (ei, i, u, req) in enumerate(sess):
            e = entries[ei]
            opts = [h for h in halls if h.capacity >= req.need and not any(h.id in used[(d, q)] for q in range(e.period, e.period + u.duration))]
            if not opts:
                return False
            vs = {}
            for h in opts:
                v = m.NewBoolVar("")
                vs[h.id] = v
                for q in range(e.period, e.period + u.duration):
                    cover[(h.id, q)].append(v)
                pref = ref_room.get((e.key, e.day, e.period, i))
                if pref and pref != h.id:
                    obj.append(W.change * 5 * v)
                if len(u.sections) == 1:
                    sec = sections.get(u.sections[0])
                    if sec and sec.home_room and sec.home_room != h.id:
                        obj.append(max(1, W.home_room) * 3 * v)
                    sec_hall[(u.sections[0], h.id)].append(v)
            m.AddExactlyOne(vs.values())
            a[si] = vs
        for vs in cover.values():
            if len(vs) > 1:
                m.AddAtMostOne(vs)
        # prefer few different halls per section per day
        for (s, h), vs in sec_hall.items():
            usev = m.NewBoolVar("")
            for v in vs:
                m.AddImplication(v, usev)
            obj.append(usev)
        if obj:
            m.Minimize(sum(obj))
        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = 10
        solver.parameters.num_workers = _workers()
        st = solver.Solve(m)
        if st not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            return False
        for si, (ei, i, u, req) in enumerate(sess):
            for h, v in a[si].items():
                if solver.Value(v):
                    rooms = list(entries[ei].rooms)
                    while len(rooms) < len(u.reqs):
                        rooms.append(None)
                    rooms[i] = h
                    entries[ei] = entries[ei].model_copy(update={"rooms": rooms})
    return True


def _run(
    data: TermData,
    units: list[Unit],
    *,
    time_limit: float,
    locked: list[Entry],
    reference: Optional[list[Entry]],
    allow_unplaced: bool,
    explicit_halls: bool,
    progress: Optional[Callable],
    stop_event: Optional[threading.Event],
    seed: int,
) -> tuple[int, Optional[_Model], Optional[cp_model.CpSolver]]:
    mdl = _Model(
        data,
        units,
        locked=locked,
        reference=reference,
        allow_unplaced=allow_unplaced,
        explicit_halls=explicit_halls,
    )
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = max(1.0, float(time_limit))
    solver.parameters.num_workers = _workers()
    solver.parameters.random_seed = int(seed)
    cb = _Progress(progress, stop_event)
    if stop_event is not None:
        watcher_done = threading.Event()

        def watch():
            while not watcher_done.is_set():
                if stop_event.is_set():
                    solver.StopSearch()
                    return
                time.sleep(0.2)

        th = threading.Thread(target=watch, daemon=True)
        th.start()
    status = solver.Solve(mdl.m, cb)
    if stop_event is not None:
        watcher_done.set()
    return status, mdl, solver


def _extract(mdl: _Model, solver: cp_model.CpSolver) -> tuple[list[Entry], list[dict]]:
    entries: list[Entry] = []
    unplaced: list[dict] = []
    lock_keys = {(e.key, e.day, e.period) for e in mdl.locked}
    ysel = {(a, b, dd, pp): r for (a, b, dd, pp, r), yv in mdl.y.items() if solver.Value(yv)}
    for ui, u in enumerate(mdl.units):
        for (d, p), v in mdl.x[ui].items():
            if solver.Value(v):
                rooms: list[Optional[str]] = []
                for ri, req in enumerate(u.reqs):
                    if not req.active:
                        rooms.append(None)
                        continue
                    if req.pool and not mdl.explicit_halls and u.duration == 1:
                        rooms.append(None)  # filled by _assign_halls
                        continue
                    if req.pool:
                        rooms.append(ysel.get((ui, ri, d, p)))
                        continue
                    zs = mdl.z.get(req.zkey, {})
                    chosen = None
                    for r, zv in zs.items():
                        if isinstance(zv, int) or solver.Value(zv):
                            chosen = r
                            break
                    rooms.append(chosen)
                entries.append(Entry(key=u.key, day=d, period=p, rooms=rooms, locked=(u.key, d, p) in lock_keys))
        if ui in mdl.miss:
            n = solver.Value(mdl.miss[ui])
            if n:
                unplaced.append({"key": u.key, "label": u.label, "sections": u.sections, "missing": n})
    return entries, unplaced


def solve(
    data: TermData,
    *,
    time_limit: float = 60,
    reference: Optional[list[Entry]] = None,
    locked: Optional[list[Entry]] = None,
    allow_unplaced: bool = True,
    progress: Optional[Callable] = None,
    stop_event: Optional[threading.Event] = None,
    seed: int = 0,
) -> SolveResult:
    t0 = time.time()
    units = build_units(data)
    locked = list(locked or [])
    unit_keys = {u.key for u in units}
    locked = [e for e in locked if e.key in unit_keys]
    if not units:
        return SolveResult(status="invalid", messages=["Nothing to schedule: add allotments, labs or combined activities."])

    def attempt(explicit: bool, allow: bool, limit: float):
        return _run(
            data,
            units,
            time_limit=limit,
            locked=locked,
            reference=reference,
            allow_unplaced=allow,
            explicit_halls=explicit,
            progress=progress,
            stop_event=stop_event,
            seed=seed,
        )

    msgs: list[str] = []
    # 1) strict model: everything must be placed
    strict_limit = time_limit if not allow_unplaced else max(5.0, time_limit * 0.7)
    status, mdl, solver = attempt(False, False, strict_limit)
    explicit = False
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        if stop_event is not None and stop_event.is_set():
            return SolveResult(status="cancelled", seconds=time.time() - t0)
        if status == cp_model.INFEASIBLE:
            msgs.append("It is impossible to place every class under the hard rules.")
        else:
            msgs.append("No complete timetable was found in the time limit.")
        if not allow_unplaced:
            return SolveResult(status="infeasible" if status == cp_model.INFEASIBLE else "timeout", messages=msgs + mdl.messages, seconds=time.time() - t0)
        # 2) relaxed: place as much as possible and report the rest
        remaining = max(5.0, time_limit - (time.time() - t0))
        status, mdl, solver = attempt(False, True, remaining)
        if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            return SolveResult(status="infeasible" if status == cp_model.INFEASIBLE else "timeout", messages=msgs + mdl.messages, seconds=time.time() - t0)

    entries, unplaced = _extract(mdl, solver)
    objective = solver.ObjectiveValue() if mdl.obj else 0.0
    moved = None
    if getattr(mdl, "moved_terms", None):
        moved = int(sum(solver.Value(v) for v in mdl.moved_terms))
    best_status = solver.StatusName(status).lower()

    if not _assign_halls(data, units, entries, reference or [], locked):
        msgs.append("Hall assignment needed a second pass with exact hall choice.")
        explicit = True
        status, mdl, solver = attempt(True, bool(unplaced), max(10.0, time_limit))
        if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            return SolveResult(status="timeout", messages=msgs + mdl.messages, seconds=time.time() - t0)
        entries, unplaced = _extract(mdl, solver)
        objective = solver.ObjectiveValue() if mdl.obj else 0.0
        best_status = solver.StatusName(status).lower()

    # final safety net: the independent checker must agree
    flats, orphan = entries_to_flats(data, entries, units)
    issues = check_flats(data, flats, entries=entries, units=units, hours=False)
    hard = [i for i in orphan + issues if i.severity == "error" and i.code not in ("not_placed",)]
    if hard:
        msgs.append("INTERNAL CHECK FAILED: " + "; ".join(i.message for i in hard[:5]))
    result_status = "optimal" if best_status == "optimal" else "feasible"
    if unplaced:
        result_status = "partial"
    if hard:
        result_status = "invalid"
    if explicit:
        msgs.append("Used exact hall choice.")
    return SolveResult(
        status=result_status,
        entries=entries,
        unplaced=unplaced,
        objective=objective,
        messages=msgs + mdl.messages,
        seconds=round(time.time() - t0, 1),
        moved=moved,
    )
