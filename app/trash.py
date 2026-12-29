"""Work that was deleted by mistake: terms, timetables, examinations and seating plans are kept for a month and come back whole."""
from __future__ import annotations

import json
import time
from typing import Callable, Optional

from fastapi import APIRouter, Depends, HTTPException

from . import auth, store

KEEP_DAYS = 30
TABLE = {"timetable": "timetables", "test": "tests", "seating": "seatings"}
WORD = {"term": "term", "timetable": "timetable", "test": "examination", "seating": "seating plan"}


def init() -> None:
    with store.conn() as c:
        c.execute("CREATE TABLE IF NOT EXISTS trash (id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, name TEXT NOT NULL, term_id INTEGER, rows TEXT NOT NULL, "
                  "deleted_at REAL NOT NULL, deleted_by TEXT NOT NULL DEFAULT '')")


def _purge(c) -> None:
    c.execute("DELETE FROM trash WHERE deleted_at<?", (time.time() - KEEP_DAYS * 86400,))


def remove(kind: str, xid: int, by: str) -> None:
    """Delete, and keep what is needed to bring it back. One step: never deleted without the copy."""
    with store.conn() as c:
        _purge(c)
        take = lambda table, col, v: [dict(r) for r in c.execute(f"SELECT * FROM {table} WHERE {col}=?", (v,))]
        if kind == "term":
            rows = {"terms": take("terms", "id", xid)} | {t: take(t, "term_id", xid) for t in TABLE.values()}
            head = rows["terms"][0] if rows["terms"] else None
        else:
            rows = {TABLE[kind]: take(TABLE[kind], "id", xid)}
            head = rows[TABLE[kind]][0] if rows[TABLE[kind]] else None
        if not head:
            raise HTTPException(404, "It was deleted already.")
        c.execute("INSERT INTO trash(kind, name, term_id, rows, deleted_at, deleted_by) VALUES (?,?,?,?,?,?)",
                  (kind, head.get("name") or head.get("title") or "", xid if kind == "term" else head["term_id"], json.dumps(rows), time.time(), by))
        for t in reversed(list(rows)):  # what belongs to the term first
            c.executemany(f"DELETE FROM {t} WHERE id=?", [(r["id"],) for r in rows[t]])


def items() -> list[dict]:
    now = time.time()
    with store.conn() as c:
        _purge(c)
        got = [dict(r) for r in c.execute("SELECT t.id, t.kind, t.name, t.term_id, t.deleted_at, t.deleted_by, x.name AS term_name FROM trash t LEFT JOIN terms x ON x.id=t.term_id ORDER BY t.id DESC")]
    return [{**r, "days_left": max(1, KEEP_DAYS - int((now - r["deleted_at"]) // 86400))} for r in got]


def restore(tid: int, by_rank: int) -> dict:
    with store.conn() as c:
        x = c.execute("SELECT * FROM trash WHERE id=?", (tid,)).fetchone()
        if not x:
            raise HTTPException(404, "It is not here any more.")
        if x["kind"] == "term" and by_rank < auth.RANK["admin"]:
            raise HTTPException(403, "Only the HOD (admin) can bring back a term.")
        if x["kind"] != "term" and not c.execute("SELECT 1 FROM terms WHERE id=?", (x["term_id"],)).fetchone():
            raise HTTPException(409, "The term it belongs to was deleted too. Bring back the term first.")
        rows, note = json.loads(x["rows"]), ""
        newer = x["kind"] == "term" and any((json.loads(r["meta"] or "{}").get("approved_at") or 0) > x["deleted_at"] for r in c.execute("SELECT meta FROM timetables WHERE status='final'"))
        for table, rs in rows.items():
            have = {r["name"] for r in c.execute(f"PRAGMA table_info({table})")}
            for r in rs:
                if newer and table == "timetables" and r["status"] == "final":  # the college has gone on with another one
                    r["status"], r["published"] = "tentative", 0
                    r["meta"] = json.dumps({k: v for k, v in json.loads(r["meta"] or "{}").items() if k not in ("approved_by", "approved_at")})
                    note = "Another timetable was approved in the meantime. The Final timetable of this term came back as Tentative; approve it again if it is to be used."
                cols = [k for k in r if k in have]
                c.execute(f"INSERT INTO {table}({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", [r[k] for k in cols])
        c.execute("DELETE FROM trash WHERE id=?", (tid,))
    return {"kind": x["kind"], "name": x["name"], "term_id": x["term_id"], "id": next(iter(rows.values()))[0]["id"], "note": note}


def build_router(need: Callable, reconcile: Callable[[Optional[int], str], object]) -> APIRouter:
    r = APIRouter()

    @r.get("/api/trash")
    def deleted(_: dict = Depends(need("editor"))):
        return {"items": items(), "days": KEEP_DAYS}

    @r.post("/api/trash/{tid}/restore")
    def bring_back(tid: int, user: dict = Depends(need("editor"))):
        out = restore(tid, auth.RANK.get(user["role"], 0))
        store.audit(user["username"], f"{'test' if out['kind'] == 'test' else out['kind']}_restored", {k: out[k] for k in ("id", "name")})
        reconcile(out["term_id"], user["username"])
        return out

    return r
