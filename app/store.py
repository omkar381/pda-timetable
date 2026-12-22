"""SQLite storage. Each term's data is one JSON document with a revision number,
so two people editing at once can never silently overwrite each other."""
from __future__ import annotations

import json
import os
import secrets
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Optional

DATA_DIR = Path(os.environ.get("TT_DATA_DIR", Path(__file__).resolve().parents[1] / "data"))
DB_PATH = DATA_DIR / "timetable.db"

_lock = threading.RLock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  username TEXT UNIQUE NOT NULL COLLATE NOCASE,
  pw_hash TEXT NOT NULL,
  role TEXT NOT NULL DEFAULT 'editor',
  created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS terms (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  data TEXT NOT NULL,
  revision INTEGER NOT NULL DEFAULT 1,
  created_at REAL NOT NULL,
  updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS timetables (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  term_id INTEGER NOT NULL REFERENCES terms(id) ON DELETE CASCADE,
  name TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'draft',
  kind TEXT NOT NULL DEFAULT 'generated',
  entries TEXT NOT NULL DEFAULT '[]',
  raw TEXT NOT NULL DEFAULT '[]',
  meta TEXT NOT NULL DEFAULT '{}',
  snapshot TEXT,
  public_token TEXT UNIQUE,
  published INTEGER NOT NULL DEFAULT 0,
  revision INTEGER NOT NULL DEFAULT 1,
  created_at REAL NOT NULL,
  updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS audit (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts REAL NOT NULL,
  username TEXT,
  action TEXT NOT NULL,
  detail TEXT
);
CREATE INDEX IF NOT EXISTS idx_tt_term ON timetables(term_id);
CREATE TABLE IF NOT EXISTS tests (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  term_id INTEGER NOT NULL REFERENCES terms(id) ON DELETE CASCADE,
  name TEXT NOT NULL,
  plan TEXT NOT NULL,
  revision INTEGER NOT NULL DEFAULT 1,
  created_at REAL NOT NULL,
  updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_tests_term ON tests(term_id);
"""

# columns added after the first release (old databases are upgraded on start)
MIGRATIONS = {
    "users": {"teacher": "TEXT", "must_change": "INTEGER NOT NULL DEFAULT 0", "departments": "TEXT NOT NULL DEFAULT '[]'",
              "email": "TEXT NOT NULL DEFAULT ''", "active": "INTEGER NOT NULL DEFAULT 1"},
    "terms": {"effective_from": "TEXT", "effective_to": "TEXT"},
}


class Conflict(Exception):
    """Raised when someone saved a newer version first."""


def init(path: Optional[Path] = None) -> None:
    global DB_PATH, DATA_DIR
    if path is not None:
        DB_PATH = Path(path)
        DATA_DIR = DB_PATH.parent
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    _c = sqlite3.connect(DB_PATH, timeout=30)
    _c.execute("PRAGMA journal_mode=WAL")  # persistent: set once, not on every connection
    _c.close()
    with conn() as c:
        c.executescript(SCHEMA)
        for table, cols in MIGRATIONS.items():
            have = {r["name"] for r in c.execute(f"PRAGMA table_info({table})").fetchall()}
            for col, decl in cols.items():
                if col not in have:
                    c.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")


@contextmanager
def conn():
    with _lock:
        c = sqlite3.connect(DB_PATH, timeout=30)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA foreign_keys=ON")
        try:
            yield c
            c.commit()
        except Exception:
            c.rollback()
            raise
        finally:
            c.close()


def audit(username: Optional[str], action: str, detail: Any = None) -> None:
    with conn() as c:
        c.execute(
            "INSERT INTO audit(ts, username, action, detail) VALUES (?,?,?,?)",
            (time.time(), username, action, json.dumps(detail) if detail is not None else None),
        )


def recent_audit(limit: int = 200) -> list[dict]:
    with conn() as c:
        rows = c.execute("SELECT * FROM audit ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


# ------------------------------------------------------------------ users


def user_count() -> int:
    with conn() as c:
        return c.execute("SELECT COUNT(*) FROM users").fetchone()[0]


def get_user(username: str) -> Optional[dict]:
    with conn() as c:
        r = c.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
    return dict(r) if r else None


def get_user_by_id(uid: int) -> Optional[dict]:
    with conn() as c:
        r = c.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
    return dict(r) if r else None


def list_users() -> list[dict]:
    with conn() as c:
        rows = c.execute("SELECT id, username, role, teacher, must_change, created_at, departments, email, active FROM users ORDER BY role='faculty', username").fetchall()
    return [dict(r) for r in rows]


def list_users_full() -> list[dict]:
    with conn() as c:
        rows = c.execute("SELECT * FROM users").fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d.pop("pw_hash", None)
        out.append(d)
    return out


def set_departments(uid: int, departments: list[str]) -> None:
    with conn() as c:
        c.execute("UPDATE users SET departments=? WHERE id=?", (json.dumps(departments), uid))


def create_user(username: str, pw_hash: str, role: str, teacher: Optional[str] = None, must_change: bool = False) -> int:
    with conn() as c:
        cur = c.execute(
            "INSERT INTO users(username, pw_hash, role, teacher, must_change, created_at) VALUES (?,?,?,?,?,?)",
            (username, pw_hash, role, teacher, 1 if must_change else 0, time.time()),
        )
        return cur.lastrowid


def set_password(uid: int, pw_hash: str, must_change: bool = False) -> None:
    with conn() as c:
        c.execute("UPDATE users SET pw_hash=?, must_change=? WHERE id=?", (pw_hash, 1 if must_change else 0, uid))


def set_email(uid: int, email: str) -> None:
    with conn() as c:
        c.execute("UPDATE users SET email=? WHERE id=?", ((email or "").strip(), uid))


def set_teacher(uid: int, teacher: Optional[str]) -> None:
    with conn() as c:
        c.execute("UPDATE users SET teacher=? WHERE id=?", (teacher, uid))


def set_role(uid: int, role: str) -> None:
    with conn() as c:
        c.execute("UPDATE users SET role=? WHERE id=?", (role, uid))


def delete_user(uid: int) -> None:
    with conn() as c:
        c.execute("DELETE FROM users WHERE id=?", (uid,))


def admin_count() -> int:
    return role_count("admin")


def role_count(role: str) -> int:
    with conn() as c:
        return c.execute("SELECT COUNT(*) FROM users WHERE role=? AND active=1", (role,)).fetchone()[0]


def set_username(uid: int, username: str) -> None:
    with conn() as c:
        c.execute("UPDATE users SET username=? WHERE id=?", (username, uid))


# ------------------------------------------------------------------ terms


def list_terms() -> list[dict]:
    with conn() as c:
        rows = c.execute(
            "SELECT t.id, t.name, t.revision, t.created_at, t.updated_at, t.effective_from, t.effective_to, "
            "(SELECT COUNT(*) FROM timetables x WHERE x.term_id=t.id) AS timetables "
            "FROM terms t ORDER BY t.updated_at DESC"
        ).fetchall()
    return [dict(r) for r in rows]


def create_term(name: str, data: dict) -> int:
    now = time.time()
    with conn() as c:
        cur = c.execute(
            "INSERT INTO terms(name, data, revision, created_at, updated_at) VALUES (?,?,1,?,?)",
            (name, json.dumps(data), now, now),
        )
        return cur.lastrowid


def get_term(tid: int) -> Optional[dict]:
    with conn() as c:
        r = c.execute("SELECT * FROM terms WHERE id=?", (tid,)).fetchone()
    if not r:
        return None
    d = dict(r)
    d["data"] = json.loads(d["data"])
    return d


def save_term_data(tid: int, data: dict, revision: int) -> int:
    with conn() as c:
        cur = c.execute(
            "UPDATE terms SET data=?, revision=revision+1, updated_at=? WHERE id=? AND revision=?",
            (json.dumps(data), time.time(), tid, revision),
        )
        if cur.rowcount != 1:
            raise Conflict("This term was changed by someone else. Reload and try again.")
        return revision + 1


def set_term_dates(tid: int, start: Optional[str], end: Optional[str]) -> None:
    """The dates a term's timetable is in force (both optional). Does not touch updated_at."""
    with conn() as c:
        c.execute("UPDATE terms SET effective_from=?, effective_to=? WHERE id=?", (start or None, end or None, tid))


def set_user_active(uid: int, active: bool) -> None:
    with conn() as c:
        c.execute("UPDATE users SET active=? WHERE id=?", (1 if active else 0, uid))


def rename_term(tid: int, name: str) -> None:
    with conn() as c:
        c.execute("UPDATE terms SET name=?, updated_at=? WHERE id=?", (name, time.time(), tid))


def delete_term(tid: int) -> None:
    with conn() as c:
        c.execute("DELETE FROM timetables WHERE term_id=?", (tid,))
        c.execute("DELETE FROM terms WHERE id=?", (tid,))


# ------------------------------------------------------------ timetables

_TT_JSON = ("entries", "raw", "meta", "snapshot")


def _tt(r) -> dict:
    d = dict(r)
    for k in _TT_JSON:
        if d.get(k) is not None:
            d[k] = json.loads(d[k])
    d["published"] = bool(d["published"])
    return d


def list_timetables(term_id: int) -> list[dict]:
    with conn() as c:
        rows = c.execute(
            "SELECT id, term_id, name, status, kind, published, public_token, revision, created_at, updated_at, meta "
            "FROM timetables WHERE term_id=? ORDER BY created_at DESC",
            (term_id,),
        ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["meta"] = json.loads(d["meta"])
        d["published"] = bool(d["published"])
        out.append(d)
    return out


def in_force(tts: list[dict]) -> Optional[dict]:
    """The timetable people follow: the Final one, else a published one. A published timetable that a later Final has superseded does not
    come back when that Final is withdrawn for editing (it would silently switch everybody to an old version)."""
    ids = {t["id"] for t in tts}
    return next((t for t in tts if t["status"] == "final"), None) or next(
        (t for t in tts if t["published"] and (t["meta"] or {}).get("superseded_by") not in ids), None)


def create_timetable(term_id: int, name: str, kind: str, entries: list, raw: list, meta: dict, status: str = "draft") -> int:
    now = time.time()
    with conn() as c:
        cur = c.execute(
            "INSERT INTO timetables(term_id, name, status, kind, entries, raw, meta, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            (term_id, name, status, kind, json.dumps(entries), json.dumps(raw), json.dumps(meta), now, now),
        )
        return cur.lastrowid


def get_timetable(ttid: int) -> Optional[dict]:
    with conn() as c:
        r = c.execute("SELECT * FROM timetables WHERE id=?", (ttid,)).fetchone()
    return _tt(r) if r else None


def get_timetable_by_token(token: str) -> Optional[dict]:
    with conn() as c:
        r = c.execute("SELECT * FROM timetables WHERE public_token=? AND published=1", (token,)).fetchone()
    return _tt(r) if r else None


def update_timetable(ttid: int, revision: int, **fields) -> int:
    sets, vals = [], []
    for k, v in fields.items():
        if k not in ("name", "status", "entries", "raw", "meta", "snapshot", "published", "public_token"):
            raise ValueError(k)
        sets.append(f"{k}=?")
        vals.append(json.dumps(v) if k in _TT_JSON and v is not None else v)
    sets.append("revision=revision+1")
    sets.append("updated_at=?")
    vals.append(time.time())
    with conn() as c:
        cur = c.execute(
            f"UPDATE timetables SET {', '.join(sets)} WHERE id=? AND revision=?",
            (*vals, ttid, revision),
        )
        if cur.rowcount != 1:
            raise Conflict("This timetable was changed by someone else. Reload and try again.")
    return revision + 1


def set_snapshot(ttid: int, snapshot: dict) -> None:
    """Refresh the public copy. Not an edit: the revision stays, so an open editor is not told that somebody else changed the timetable."""
    with conn() as c:
        c.execute("UPDATE timetables SET snapshot=? WHERE id=?", (json.dumps(snapshot), ttid))


def delete_timetable(ttid: int) -> None:
    with conn() as c:
        c.execute("DELETE FROM timetables WHERE id=?", (ttid,))


# ------------------------------------------------------------- CIE tests


def list_tests(term_id: int) -> list[dict]:
    with conn() as c:
        rows = c.execute("SELECT id, term_id, name, plan, revision, created_at, updated_at FROM tests WHERE term_id=? ORDER BY created_at DESC", (term_id,)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["plan"] = json.loads(d["plan"])
        out.append(d)
    return out


def create_test(term_id: int, name: str, plan: dict) -> int:
    now = time.time()
    with conn() as c:
        cur = c.execute("INSERT INTO tests(term_id, name, plan, created_at, updated_at) VALUES (?,?,?,?,?)", (term_id, name, json.dumps(plan), now, now))
        return cur.lastrowid


def get_test(test_id: int) -> Optional[dict]:
    with conn() as c:
        r = c.execute("SELECT * FROM tests WHERE id=?", (test_id,)).fetchone()
    if not r:
        return None
    d = dict(r)
    d["plan"] = json.loads(d["plan"])
    return d


def save_test(test_id: int, revision: int, name: str, plan: dict) -> int:
    with conn() as c:
        cur = c.execute("UPDATE tests SET name=?, plan=?, revision=revision+1, updated_at=? WHERE id=? AND revision=?",
                        (name, json.dumps(plan), time.time(), test_id, revision))
        if cur.rowcount != 1:
            raise Conflict("This test timetable was changed by someone else. Reload and try again.")
    return revision + 1


def delete_test(test_id: int) -> None:
    with conn() as c:
        c.execute("DELETE FROM tests WHERE id=?", (test_id,))


def new_token() -> str:
    return secrets.token_urlsafe(12)
