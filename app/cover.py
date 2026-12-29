"""Class requests: before applying for leave, a teacher asks free colleagues to take the classes that would be missed.

A request is about one class (or exam duty) on one date and goes to one colleague. Several colleagues may be asked for the
same class; the first who agrees gets it and the other requests are closed. An agreement is a promise: from then on the
colleague counts as busy at that time for everybody else. When the teacher applies, the agreed requests are tied to the
application and become its substitutes.

This module only stores and reads; the rules (who is free, who is told) are in leave_api.py.
"""
from __future__ import annotations

import json
import time
from typing import Iterable, Optional

from . import store

SCHEMA = """
CREATE TABLE IF NOT EXISTS cover_requests (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  asker_key TEXT NOT NULL COLLATE NOCASE,
  asker_name TEXT NOT NULL,
  colleague_key TEXT NOT NULL COLLATE NOCASE,
  colleague_name TEXT NOT NULL,
  date TEXT NOT NULL,
  period INTEGER NOT NULL,
  duration INTEGER NOT NULL DEFAULT 1,
  kind TEXT NOT NULL DEFAULT 'class',
  start_min INTEGER NOT NULL,
  end_min INTEGER NOT NULL,
  label TEXT NOT NULL DEFAULT '',
  sections TEXT NOT NULL DEFAULT '',
  info TEXT NOT NULL DEFAULT '{}',
  message TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'asked',
  reply TEXT NOT NULL DEFAULT '',
  app_id INTEGER,
  created_at REAL NOT NULL,
  answered_at REAL
);
CREATE INDEX IF NOT EXISTS idx_cr_asker ON cover_requests(asker_key, date);
CREATE INDEX IF NOT EXISTS idx_cr_coll ON cover_requests(colleague_key, date);
CREATE UNIQUE INDEX IF NOT EXISTS idx_cr_one_yes ON cover_requests(asker_key, date, start_min, COALESCE(app_id, 0)) WHERE status = 'accepted';
"""
# asked -> accepted | declined | closed (taken by somebody else, or not needed any more)
LIVE = ("asked", "accepted")


def init() -> None:
    with store.conn() as c:
        c.executescript(SCHEMA)


def _row(r) -> dict:
    d = dict(r)
    d["info"] = json.loads(d.get("info") or "{}")
    return d


def _all(sql: str, args: Iterable = ()) -> list[dict]:
    with store.conn() as c:
        return [_row(r) for r in c.execute(sql, tuple(args)).fetchall()]


def get(rid: int) -> Optional[dict]:
    rows = _all("SELECT * FROM cover_requests WHERE id=?", (rid,))
    return rows[0] if rows else None


def add(asker: dict, colleague: dict, sl, message: str) -> int:
    with store.conn() as c:
        return c.execute(
            "INSERT INTO cover_requests(asker_key, asker_name, colleague_key, colleague_name, date, period, duration, kind, start_min, end_min, label, sections, info, message, created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (asker["key"], asker["name"], colleague["key"], colleague["name"], sl.date, sl.period, sl.duration, sl.kind, sl.start, sl.end, sl.label, sl.sections_text,
             json.dumps(sl.info()), message[:300], time.time())).lastrowid


def set_status(rid: int, status: str, reply: str = "", frm: Iterable[str] = LIVE) -> bool:
    frm = tuple(frm)
    with store.conn() as c:
        cur = c.execute(f"UPDATE cover_requests SET status=?, reply=?, answered_at=? WHERE id=? AND status IN ({','.join('?' * len(frm))})",
                        (status, reply[:300], time.time(), rid, *frm))
        return cur.rowcount == 1


def of_asker(key: str, start: str, end: str, app_id: Optional[int] = None) -> list[dict]:
    """Requests that count for a new application (tied to none) or for the given one. Oldest first."""
    return _all("SELECT * FROM cover_requests WHERE asker_key=? AND date BETWEEN ? AND ? AND (app_id IS NULL OR app_id=?) ORDER BY id", (key, start, end, app_id or 0))


def sent(key: str, since: str) -> list[dict]:
    return _all("SELECT * FROM cover_requests WHERE asker_key=? AND date>=? AND status != 'closed' ORDER BY date, start_min, id", (key, since))


def received(key: str, since: str) -> list[dict]:
    return _all("SELECT r.*, a.status AS app_status FROM cover_requests r LEFT JOIN leave_apps a ON a.id = r.app_id "
                "WHERE r.colleague_key=? AND r.date>=? AND r.status IN ('asked','accepted') ORDER BY r.status DESC, r.date, r.start_min", (key, since))


def answered(key: str, limit: int = 40) -> list[dict]:
    """What this teacher has answered (or what was settled without an answer), newest first."""
    return _all("SELECT r.*, a.status AS app_status FROM cover_requests r LEFT JOIN leave_apps a ON a.id = r.app_id "
                "WHERE r.colleague_key=? AND r.status != 'asked' ORDER BY COALESCE(r.answered_at, r.created_at) DESC, r.id DESC LIMIT ?", (key, limit))


def of_app(app_id: int) -> list[dict]:
    return _all("SELECT * FROM cover_requests WHERE app_id=? ORDER BY date, start_min, id", (app_id,))


def upcoming(since: str, limit: int = 1000) -> list[dict]:
    return _all("SELECT r.*, a.status AS app_status FROM cover_requests r LEFT JOIN leave_apps a ON a.id = r.app_id "
                "WHERE r.date>=? AND r.status != 'closed' AND (a.id IS NULL OR a.status IN ('pending','clarification')) ORDER BY r.date, r.start_min, r.asker_name, r.id LIMIT ?", (since, limit))


def siblings(r: dict) -> list[dict]:
    """Other open requests for the same class."""
    return _all("SELECT * FROM cover_requests WHERE asker_key=? AND date=? AND start_min=? AND id<>? AND status IN ('asked','accepted') AND COALESCE(app_id,0)=?",
                (r["asker_key"], r["date"], r["start_min"], r["id"], r["app_id"] or 0))


def promises(exclude_app=None) -> list[dict]:
    """Agreements that bind a colleague but are not yet a confirmed arrangement: not applied for, or the application is still open."""
    ex = {exclude_app} if isinstance(exclude_app, int) else set(exclude_app or ())
    rows = _all("SELECT r.*, a.status AS app_status FROM cover_requests r LEFT JOIN leave_apps a ON a.id = r.app_id "
                "WHERE r.status='accepted' AND (r.app_id IS NULL OR a.status IN ('pending','clarification'))")
    return [r for r in rows if r["app_id"] not in ex]


def tie(ids: list[int], app_id: int) -> None:
    if ids:
        with store.conn() as c:
            c.execute(f"UPDATE cover_requests SET app_id=? WHERE id IN ({','.join('?' * len(ids))})", (app_id, *ids))


def mark_agreed(app_id: int, agreed: list[dict]) -> None:
    """The substitute rows that rest on an agreement: kept by the automatic allotment as long as the colleague stays free."""
    with store.conn() as c:
        for r in agreed:
            c.execute("UPDATE leave_subs SET substitute_key=?, substitute_name=?, source='agreed', locked=1, reason=? WHERE app_id=? AND date=? AND start_min=?",
                      (r["colleague_key"], r["colleague_name"], f"{r['colleague_name']} agreed on {time.strftime('%d-%m-%Y', time.localtime(r['answered_at'] or time.time()))}",
                       app_id, r["date"], r["start_min"]))


def clear_sub(app_id: int, date: str, start_min: int, why: str) -> None:
    with store.conn() as c:
        c.execute("UPDATE leave_subs SET substitute_key=NULL, substitute_name=NULL, source='manual', locked=0, reason=? WHERE app_id=? AND date=? AND start_min=? AND status='proposed'",
                  (why[:200], app_id, date, start_min))
