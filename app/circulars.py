"""Circulars: a text (and perhaps the signed PDF) from the HOD or the principal to the teachers, who confirm that they have read it.

The people are fixed when the circular is sent, with their names, so the record stays true when somebody leaves later.
This module only stores and reads; who may send and who is told is in inbox_api.py.
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Optional

from . import store

SCHEMA = """
CREATE TABLE IF NOT EXISTS circulars (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  title TEXT NOT NULL,
  body TEXT NOT NULL,
  author_id INTEGER NOT NULL,
  author TEXT NOT NULL,
  author_role TEXT NOT NULL,
  audience TEXT NOT NULL,
  no_login TEXT NOT NULL DEFAULT '[]',
  file_name TEXT, file_mime TEXT, file_path TEXT, file_size INTEGER,
  created_at REAL NOT NULL,
  reminded_at REAL,
  withdrawn_at REAL
);
CREATE TABLE IF NOT EXISTS circular_people (
  circular_id INTEGER NOT NULL REFERENCES circulars(id) ON DELETE CASCADE,
  user_id INTEGER NOT NULL,
  name TEXT NOT NULL,
  department TEXT NOT NULL DEFAULT '',
  read_at REAL,
  PRIMARY KEY (circular_id, user_id)
);
CREATE INDEX IF NOT EXISTS idx_cp_user ON circular_people(user_id, read_at);
"""


def init() -> None:
    with store.conn() as c:
        c.executescript(SCHEMA)


def _row(r) -> dict:
    d = dict(r)
    d["no_login"] = json.loads(d.get("no_login") or "[]")
    d.pop("file_path", None)
    return d


def create(title: str, body: str, author: dict, audience: str, people: list[dict], no_login: list[str], file: Optional[tuple[str, bytes, str]] = None) -> int:
    """`people`: [{user_id, name, department}]"""
    with store.conn() as c:
        cid = c.execute("INSERT INTO circulars(title, body, author_id, author, author_role, audience, no_login, created_at) VALUES (?,?,?,?,?,?,?,?)",
                        (title, body, author["id"], author["username"], author["role"], audience[:300], json.dumps(no_login), time.time())).lastrowid
        c.executemany("INSERT OR IGNORE INTO circular_people(circular_id, user_id, name, department) VALUES (?,?,?,?)", [(cid, p["user_id"], p["name"], p.get("department", "")) for p in people])
        if file:
            name, content, mime = file
            ext = {"application/pdf": ".pdf", "image/png": ".png"}.get(mime, ".jpg")
            rel = f"leave_files/circulars/{cid}{ext}"  # this folder is part of the cloud backup
            path = store.DATA_DIR / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
            c.execute("UPDATE circulars SET file_name=?, file_mime=?, file_path=?, file_size=? WHERE id=?", (Path(name).name[:120].replace('"', ""), mime, rel, len(content), cid))
    return cid


COUNTS = "(SELECT COUNT(*) FROM circular_people p WHERE p.circular_id=c.id) AS total, (SELECT COUNT(*) FROM circular_people p WHERE p.circular_id=c.id AND p.read_at IS NOT NULL) AS read_count"


def get(cid: int) -> Optional[dict]:
    with store.conn() as c:
        r = c.execute(f"SELECT c.*, {COUNTS} FROM circulars c WHERE c.id=?", (cid,)).fetchone()
    return _row(r) if r else None


def sent(author_id: Optional[int] = None, limit: int = 200) -> list[dict]:
    """Newest first; `author_id` None: everybody's."""
    with store.conn() as c:
        rows = c.execute(f"SELECT c.*, {COUNTS} FROM circulars c WHERE ? IS NULL OR c.author_id=? ORDER BY c.id DESC LIMIT ?", (author_id, author_id, limit)).fetchall()
    return [_row(r) for r in rows]


def people(cid: int) -> list[dict]:
    with store.conn() as c:
        return [dict(r) for r in c.execute("SELECT user_id, name, department, read_at FROM circular_people WHERE circular_id=? ORDER BY name", (cid,)).fetchall()]


def received(user_id: int, unread_only: bool = False, limit: int = 200) -> list[dict]:
    with store.conn() as c:
        rows = c.execute("SELECT c.*, p.read_at FROM circulars c JOIN circular_people p ON p.circular_id=c.id WHERE p.user_id=? AND c.withdrawn_at IS NULL"
                         + (" AND p.read_at IS NULL" if unread_only else "") + " ORDER BY p.read_at IS NOT NULL, c.id DESC LIMIT ?", (user_id, limit)).fetchall()
    return [{k: v for k, v in _row(r).items() if k not in ("no_login", "reminded_at", "withdrawn_at", "author_id")} for r in rows]


def mark_read(cid: int, user_id: int) -> bool:
    """True when this person received the circular. The first time counts."""
    with store.conn() as c:
        c.execute("UPDATE circular_people SET read_at=? WHERE circular_id=? AND user_id=? AND read_at IS NULL", (time.time(), cid, user_id))
        return c.execute("SELECT 1 FROM circular_people p JOIN circulars c ON c.id=p.circular_id WHERE p.circular_id=? AND p.user_id=? AND c.withdrawn_at IS NULL", (cid, user_id)).fetchone() is not None


def claim_reminder(cid: int, gap: float) -> bool:
    now = time.time()
    with store.conn() as c:
        return c.execute("UPDATE circulars SET reminded_at=? WHERE id=? AND withdrawn_at IS NULL AND (reminded_at IS NULL OR reminded_at<?)", (now, cid, now - gap)).rowcount == 1


def withdraw(cid: int) -> None:
    with store.conn() as c:
        c.execute("UPDATE circulars SET withdrawn_at=? WHERE id=? AND withdrawn_at IS NULL", (time.time(), cid))


def file_of(cid: int) -> Optional[tuple[bytes, str, str]]:
    with store.conn() as c:
        r = c.execute("SELECT file_name, file_mime, file_path FROM circulars WHERE id=?", (cid,)).fetchone()
    if not r or not r["file_path"]:
        return None
    path = store.DATA_DIR / r["file_path"]
    return (path.read_bytes(), r["file_name"], r["file_mime"]) if path.exists() else None
