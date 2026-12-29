"""Prepared timetables, kept in memory between requests.

Reading a term, its timetable and its examinations and working out who teaches when takes most of the time of a teacher's page. The result
only changes when a term, a timetable or an examination changes, so it is kept until then. What is kept is shared by all requests: read it,
never change it. (Pages that edit a term load their own copy with main.load_term.)
"""
from __future__ import annotations

import threading
from typing import Any, Callable

from . import store

_lock = threading.Lock()
_stamp: Any = None
_kept: dict = {}


def stamp() -> tuple:
    """Changes with every change of a term, a timetable or an examination."""
    with store.conn() as c:
        return (tuple(map(tuple, c.execute("SELECT id, name, revision, updated_at, effective_from, effective_to FROM terms ORDER BY id"))),
                tuple(map(tuple, c.execute("SELECT id, term_id, name, status, revision, published, updated_at FROM timetables ORDER BY id"))),
                tuple(map(tuple, c.execute("SELECT id, term_id, name, revision, updated_at FROM tests ORDER BY id"))))


def current() -> dict:
    """What is kept for the present state of the data. A request that began before a change goes on with the old one, which is then dropped."""
    global _stamp, _kept
    s = stamp()
    with _lock:
        if s != _stamp:
            _stamp, _kept = s, {}
        return _kept


def once(kept: dict, key: Any, make: Callable[[], Any]) -> Any:
    """The kept value, or make it now. No lock while making: a caller may be inside a database transaction that the maker of another value
    waits for. At worst two requests do the same work once."""
    if key not in kept:
        kept[key] = make()
    return kept[key]
