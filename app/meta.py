"""Small named values kept in the database (they survive a restart on a server without a permanent disk) and the server's clock."""
from __future__ import annotations

import os
import time
from typing import Optional

from . import store


def use_india_time() -> None:
    """Hosting servers run on UTC, where "today" starts at 5:30 in the morning here. Dates and the morning mail follow Indian time.
    A TZ that somebody set on purpose is kept; Windows computers use their own clock."""
    if hasattr(time, "tzset") and not os.environ.get("TZ"):
        os.environ["TZ"] = "IST-5:30"
        time.tzset()


def init() -> None:
    with store.conn() as c:
        c.execute("CREATE TABLE IF NOT EXISTS app_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")


def get(key: str) -> Optional[str]:
    with store.conn() as c:
        r = c.execute("SELECT value FROM app_meta WHERE key=?", (key,)).fetchone()
    return r["value"] if r else None


def put(key: str, value: str) -> None:
    with store.conn() as c:
        c.execute("INSERT INTO app_meta(key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))


def claim(key: str, value: str) -> bool:
    """Set the value; False when it already was that value (so a daily job runs once a day)."""
    with store.conn() as c:
        r = c.execute("SELECT value FROM app_meta WHERE key=?", (key,)).fetchone()
        if r and r["value"] == value:
            return False
        c.execute("INSERT INTO app_meta(key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))
        return True


def first(key: str, value: str) -> str:
    """The stored value; `value` is stored when there is none yet."""
    with store.conn() as c:
        c.execute("INSERT OR IGNORE INTO app_meta(key, value) VALUES (?,?)", (key, value))
        return c.execute("SELECT value FROM app_meta WHERE key=?", (key,)).fetchone()["value"]
