"""Keep the data of a server without a permanent disk (Render free plan) in a private GitHub repository.

Set on the server:
    TT_BACKUP_REPO    owner/name of a PRIVATE repository, e.g. omkar381/pda-timetable-data
    TT_BACKUP_TOKEN   a fine-grained GitHub token with "Contents: Read and write" on that repository only
    TT_BACKUP_BRANCH  optional, default "main"

At start-up, before the database is opened, the last saved copy is downloaded and unpacked into the data
folder (only when the folder has no database yet). While the server runs, the database (a consistent SQLite
copy) and the leave documents are packed into one file, and pushed whenever something changed, at most
once every TT_BACKUP_EVERY seconds (default 60), and once more when the server shuts down. Each save
replaces the branch with a single commit, so the repository does not keep growing.
Secrets (.secret_key, first passwords) are never uploaded.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import sqlite3
import tarfile
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Optional

FILE = "data.tar.gz"
_lock = threading.Lock()
_last_hash: Optional[str] = None
_stop = threading.Event()
_status: dict = {"enabled": False, "restored": None, "last_save": None, "last_error": None}


def _cfg() -> Optional[tuple[str, str, str]]:
    repo = os.environ.get("TT_BACKUP_REPO", "").strip()
    token = os.environ.get("TT_BACKUP_TOKEN", "").strip()
    if not repo or not token or "/" not in repo:
        return None
    return repo, token, os.environ.get("TT_BACKUP_BRANCH", "main").strip() or "main"


def enabled() -> bool:
    return _cfg() is not None


def status() -> dict:
    return dict(_status, enabled=enabled())


def _api(method: str, path: str, body: Optional[dict] = None, raw: bool = False, ok404: bool = False):
    repo, token, _ = _cfg()
    req = urllib.request.Request(
        f"https://api.github.com/repos/{repo}{path}", method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github.raw" if raw else "application/vnd.github+json",
                 "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "pda-timetable-backup", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            data = r.read()
    except urllib.error.HTTPError as e:
        if ok404 and e.code in (404, 409):  # 409: the repository is still empty
            return None
        raise RuntimeError(f"GitHub {method} {path}: {e.code} {e.read()[:200]!r}") from None
    return data if raw else (json.loads(data) if data else {})


# ------------------------------------------------------------------ restore


def restore(data_dir: Path) -> bool:
    """Download the last copy into an empty data folder. Returns True when data was restored."""
    if not enabled():
        return False
    _status["enabled"] = True
    db = data_dir / "timetable.db"
    if db.exists() and db.stat().st_size > 0:
        _status["restored"] = "skipped: the data folder already has a database"
        return False
    _, _, branch = _cfg()
    try:
        blob = _api("GET", f"/contents/{FILE}?ref={branch}", raw=True, ok404=True)
    except Exception as e:  # start anyway; saving stays off so an empty database never overwrites the copy
        _status["last_error"] = f"restore failed: {e}"
        _status["restore_failed"] = True
        print(f"Backup: could not download the saved data ({e}). Saving is paused to protect the copy on GitHub.", flush=True)
        return False
    if not blob:
        _status["restored"] = "no saved copy yet"
        print("Backup: no saved copy on GitHub yet; starting with an empty database.", flush=True)
        return False
    data_dir.mkdir(parents=True, exist_ok=True)
    base = data_dir.resolve()
    with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as tf:
        for m in tf.getmembers():
            target = (data_dir / m.name).resolve()
            if not (m.isfile() or m.isdir()) or (target != base and base not in target.parents):
                continue  # only plain files inside the data folder
            if m.isdir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(tf.extractfile(m).read())
    global _last_hash
    _last_hash = None
    _status["restored"] = time.strftime("%Y-%m-%d %H:%M:%S")
    print(f"Backup: data restored from GitHub ({len(blob) // 1024} KB).", flush=True)
    return True


# ------------------------------------------------------------------ save


def _snapshot(data_dir: Path) -> tuple[bytes, str]:
    """A gzip of a consistent database copy + the leave documents, and a hash of their content."""
    h = hashlib.sha256()
    buf = io.BytesIO()
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "timetable.db"
        src = sqlite3.connect(data_dir / "timetable.db", timeout=30)
        dst = sqlite3.connect(copy)
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
        files = [("timetable.db", copy)]
        docs = data_dir / "leave_files"
        if docs.exists():
            files += sorted((p.relative_to(data_dir).as_posix(), p) for p in docs.rglob("*") if p.is_file())
        with tarfile.open(fileobj=buf, mode="w:gz") as tf:
            for name, p in files:
                content = p.read_bytes()
                h.update(name.encode() + b"\0" + content)
                info = tarfile.TarInfo(name)
                info.size, info.mtime = len(content), int(time.time())
                tf.addfile(info, io.BytesIO(content))
    return buf.getvalue(), h.hexdigest()


_repo_ok = False


def _check_repo(branch: str) -> None:
    """Never write into the wrong repository: saving replaces the branch, so it must be a private data-only repo."""
    global _repo_ok
    if _repo_ok:
        return
    info = _api("GET", "")
    if not info.get("private"):
        raise RuntimeError("TT_BACKUP_REPO must be a PRIVATE repository; saving is refused.")
    ref = _api("GET", f"/git/ref/heads/{branch}", ok404=True)
    if ref:
        tree = _api("GET", f"/git/trees/{branch}")
        extra = [t["path"] for t in tree.get("tree", []) if t["path"] not in (FILE, "README.md")]
        if extra:
            raise RuntimeError(f"TT_BACKUP_REPO holds other files ({', '.join(extra[:3])}); use an empty repository just for the data.")
    _repo_ok = True


def save(data_dir: Path, force: bool = False) -> bool:
    """Push the data when it changed since the last save. Returns True when a new copy was pushed."""
    global _last_hash
    if not enabled() or _status.get("restore_failed") or not (data_dir / "timetable.db").exists():
        return False
    with _lock:
        blob, digest = _snapshot(data_dir)
        if digest == _last_hash and not force:
            return False
        _, _, branch = _cfg()
        _check_repo(branch)
        if _api("GET", f"/git/ref/heads/{branch}", ok404=True) is None and _api("GET", "/commits?per_page=1", ok404=True) is None:
            # a brand-new empty repository accepts no git objects until it has a first file
            _api("PUT", "/contents/README.md", {"message": "Start", "branch": branch,
                                                "content": base64.b64encode(b"Data of the PDA timetable server.\n").decode()})
        b = _api("POST", "/git/blobs", {"content": base64.b64encode(blob).decode(), "encoding": "base64"})
        readme = _api("POST", "/git/blobs", {"content": "Data of the PDA timetable server, saved automatically. Do not edit.\n", "encoding": "utf-8"})
        tree = _api("POST", "/git/trees", {"tree": [{"path": FILE, "mode": "100644", "type": "blob", "sha": b["sha"]},
                                                    {"path": "README.md", "mode": "100644", "type": "blob", "sha": readme["sha"]}]})
        commit = _api("POST", "/git/commits", {"message": f"Data saved {time.strftime('%Y-%m-%d %H:%M:%S')} ({len(blob) // 1024} KB)",
                                                "tree": tree["sha"], "parents": []})
        ref = _api("GET", f"/git/ref/heads/{branch}", ok404=True)
        if ref:
            _api("PATCH", f"/git/refs/heads/{branch}", {"sha": commit["sha"], "force": True})
        else:
            _api("POST", "/git/refs", {"ref": f"refs/heads/{branch}", "sha": commit["sha"]})
        _last_hash = digest
        _status["last_save"] = time.strftime("%Y-%m-%d %H:%M:%S")
        _status["last_error"] = None
        return True


def _loop(data_dir: Path, every: int) -> None:
    while not _stop.wait(every):
        try:
            save(data_dir)
        except Exception as e:
            _status["last_error"] = str(e)
            print(f"Backup: save failed: {e}", flush=True)


def start(data_dir: Path) -> None:
    if not enabled():
        return
    every = max(15, int(os.environ.get("TT_BACKUP_EVERY", "60") or 60))
    threading.Thread(target=_loop, args=(data_dir, every), name="backup", daemon=True).start()
    print(f"Backup: saving changes to GitHub every {every} s.", flush=True)


def stop(data_dir: Path) -> None:
    """Final save when the server shuts down (Render stops a sleeping or redeployed service with SIGTERM)."""
    _stop.set()
    if enabled():
        try:
            if save(data_dir):
                print("Backup: final copy saved.", flush=True)
        except Exception as e:
            print(f"Backup: final save failed: {e}", flush=True)
