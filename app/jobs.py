"""Background solver jobs (generation and repair run for up to a few minutes)."""
from __future__ import annotations

import threading
import time
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Callable, Optional

_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="solver")
_jobs: dict[str, dict] = {}
_lock = threading.Lock()


def submit(kind: str, term_id: int, fn: Callable[[Callable, threading.Event], dict], user: Optional[str]) -> str:
    with _lock:
        for j in _jobs.values():
            if j["term_id"] == term_id and j["state"] in ("queued", "running"):
                raise RuntimeError("A generation is already running for this term. Wait or cancel it.")
        jid = uuid.uuid4().hex[:12]
        stop = threading.Event()
        job = {
            "id": jid,
            "kind": kind,
            "term_id": term_id,
            "state": "queued",
            "progress": {},
            "result": None,
            "error": None,
            "user": user,
            "started": time.time(),
            "_stop": stop,
        }
        _jobs[jid] = job
        # forget old finished jobs
        old = [k for k, v in _jobs.items() if v["state"] in ("done", "failed", "cancelled") and time.time() - v["started"] > 3600]
        for k in old:
            _jobs.pop(k, None)

    def progress(p: dict):
        job["progress"] = p

    def run():
        job["state"] = "running"
        try:
            job["result"] = fn(progress, stop)
            job["state"] = "cancelled" if stop.is_set() and not job["result"].get("timetable_id") else "done"
        except Exception as e:  # noqa: BLE001
            job["state"] = "failed"
            job["error"] = f"{type(e).__name__}: {e}"
            traceback.print_exc()

    _pool.submit(run)
    return jid


def get(jid: str) -> Optional[dict]:
    j = _jobs.get(jid)
    if not j:
        return None
    return {k: v for k, v in j.items() if not k.startswith("_")} | {"elapsed": round(time.time() - j["started"], 1)}


def cancel(jid: str) -> bool:
    j = _jobs.get(jid)
    if not j or j["state"] not in ("queued", "running"):
        return False
    j["_stop"].set()
    return True


def active_for_term(term_id: int) -> Optional[dict]:
    for j in _jobs.values():
        if j["term_id"] == term_id and j["state"] in ("queued", "running"):
            return get(j["id"])
    return None
