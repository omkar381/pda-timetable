"""Accounts, roles, password hashing, login tokens and throttling.

Roles (highest first):
  superadmin  system owner; manages every account, including the HOD's
  admin       HOD; approves timetables as Final, manages editors / viewers
  editor      prepares data and timetables
  viewer      views and prints
  principal   approves leave that needs the principal; leave reports; views timetables like a viewer
  faculty     a teacher: sees only their own timetable, CIE duties and own leave
"""
from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
import threading
import time
from collections import defaultdict, deque
from typing import Optional

from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from . import store

ROLES = ("superadmin", "admin", "principal", "editor", "viewer", "faculty")
RANK = {"faculty": -1, "viewer": 0, "principal": 0, "editor": 1, "admin": 2, "superadmin": 3}
TOKEN_AGE = 12 * 3600

# Default accounts created on a brand-new installation (change them after the first login;
# for an internet deployment set TT_SUPERADMIN_PASSWORD / TT_ADMIN_PASSWORD instead).
DEFAULT_SUPERADMIN = ("omkar", "omkarpada@123")
DEFAULT_ADMIN = ("hod_cse", "pdacek@1956")


# One password check needs 16 MB for a moment. When the whole department logs in at nine o'clock, they take turns, so a small server
# does not run out of memory.
_turn = threading.BoundedSemaphore(2)


def hash_password(pw: str) -> str:
    salt = secrets.token_bytes(16)
    n, r, p = 2**14, 8, 1
    with _turn:
        dk = hashlib.scrypt(pw.encode("utf-8"), salt=salt, n=n, r=r, p=p, dklen=32)
    return f"scrypt${n}${r}${p}${salt.hex()}${dk.hex()}"


def verify_password(pw: str, stored: str) -> bool:
    try:
        algo, n, r, p, salt, dk = stored.split("$")
        if algo != "scrypt":
            return False
        with _turn:
            got = hashlib.scrypt(pw.encode("utf-8"), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p), dklen=len(dk) // 2)
        return hmac.compare_digest(got.hex(), dk)
    except Exception:
        return False


def check_password_rules(pw: str) -> None:
    if len(pw) < 8:
        raise ValueError("Password must have at least 8 characters.")


def ensure_accounts() -> Optional[str]:
    """Create the super admin and HOD accounts on a new installation."""
    if store.user_count() > 0:
        return None
    su_user = os.environ.get("TT_SUPERADMIN_USER", DEFAULT_SUPERADMIN[0]).strip() or DEFAULT_SUPERADMIN[0]
    su_pw = os.environ.get("TT_SUPERADMIN_PASSWORD", "").strip() or DEFAULT_SUPERADMIN[1]
    ad_user = os.environ.get("TT_ADMIN_USER", DEFAULT_ADMIN[0]).strip() or DEFAULT_ADMIN[0]
    ad_pw = os.environ.get("TT_ADMIN_PASSWORD", "").strip() or DEFAULT_ADMIN[1]
    # a built-in default password must be changed at the first login; one given through the environment is the owner's own choice
    store.create_user(su_user, hash_password(su_pw), "superadmin", must_change=not os.environ.get("TT_SUPERADMIN_PASSWORD", "").strip())
    if ad_user.lower() != su_user.lower():
        store.create_user(ad_user, hash_password(ad_pw), "admin", must_change=not os.environ.get("TT_ADMIN_PASSWORD", "").strip())
    return f"Created accounts: super admin '{su_user}', HOD admin '{ad_user}'."


def faculty_username(short: str, name: str = "") -> str:
    """Login name for a teacher: the short name in lower case ("Radha B" -> "radha_b")."""
    base = (short or name or "").strip().lower()
    base = re.sub(r"^(dr|prof|mr|mrs|ms|miss|sri|smt)\.?\s+", "", base)
    base = re.sub(r"[^a-z0-9]+", "_", base).strip("_")
    return base[:40] or "faculty"


def secret_key() -> str:
    env = os.environ.get("TT_SECRET_KEY")
    if env:
        return env
    f = store.DATA_DIR / ".secret_key"
    if f.exists():
        return f.read_text().strip()
    key = secrets.token_hex(32)
    f.write_text(key)
    return key


def _serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(secret_key(), salt="tt-login")


def password_mark(user: dict) -> str:
    """Goes into the login cookie, so that a reset or changed password ends the other sessions. (Not a part of the password's hash itself.)"""
    return hashlib.sha256(user["pw_hash"].encode()).hexdigest()[:16]


def make_token(user: dict) -> str:
    # the last characters of the password hash bind the token to the current password
    return _serializer().dumps({"uid": user["id"], "pw": user["pw_hash"][-16:]})


def user_from_token(token: str) -> Optional[dict]:
    try:
        data = _serializer().loads(token, max_age=TOKEN_AGE)
    except (BadSignature, SignatureExpired):
        return None
    user = store.get_user_by_id(int(data.get("uid", 0)))
    if not user or user["pw_hash"][-16:] != data.get("pw"):
        return None
    return user


def can_manage(actor: dict, target_role: str) -> bool:
    """Who may create / change / delete an account of a given role."""
    if actor["role"] == "superadmin":
        return True
    if actor["role"] == "admin":
        return target_role in ("editor", "viewer", "faculty")
    return False


class Throttle:
    """At most 10 failed logins per 10 minutes per IP + username."""

    def __init__(self, limit: int = 10, window: float = 600):
        self.limit, self.window = limit, window
        self.fails: dict[str, deque] = defaultdict(deque)
        self.lock = threading.Lock()

    def _trim(self, q: deque) -> None:
        now = time.time()
        while q and now - q[0] > self.window:
            q.popleft()

    def blocked(self, key: str) -> bool:
        with self.lock:
            q = self.fails[key]
            self._trim(q)
            return len(q) >= self.limit

    def fail(self, key: str) -> None:
        with self.lock:
            self.fails[key].append(time.time())

    def ok(self, key: str) -> None:
        with self.lock:
            self.fails.pop(key, None)
