"""Messages on phones and computers, also while the app is closed (Web Push).

Every notification of the app (leave.notify) also goes to the devices on which its owner pressed "Turn on". The message
is encrypted for that one device (RFC 8291, aes128gcm); the push service of Google / Apple / Mozilla / Microsoft only
carries it. The server proves who it is with its own key pair (VAPID, RFC 8292), made once and kept in the database: with
a new pair every device would have to be turned on again.

A message that cannot be delivered never disturbs the work that caused it. A device that is gone (404 / 410) is forgotten.
"""
from __future__ import annotations

import base64
import http.client
import json
import os
import queue
import re
import ssl
import struct
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Callable, Optional
from urllib.parse import urlsplit

from . import meta, store

SCHEMA = """
CREATE TABLE IF NOT EXISTS push_devices (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  endpoint TEXT NOT NULL UNIQUE,
  p256dh TEXT NOT NULL,
  auth TEXT NOT NULL,
  label TEXT NOT NULL DEFAULT '',
  created_at REAL NOT NULL,
  last_ok REAL
);
CREATE INDEX IF NOT EXISTS idx_push_user ON push_devices(user_id);
"""
MAX_DEVICES = 8  # for one person; the oldest is dropped
KEEP = 24 * 3600  # how long the push service keeps a message for a phone that is off
# The address of a device comes from the browser. The server sends only to the known push services, never to any other address.
SERVICES = ("fcm.googleapis.com", ".push.services.mozilla.com", ".push.apple.com", ".notify.windows.com")

# tests (and nothing else) replace this: callable(endpoint, headers, body) -> status code
_transport: Optional[Callable[[str, dict, bytes], int]] = None
_jobs: "queue.Queue[tuple]" = queue.Queue(maxsize=5000)
_worker: Optional[threading.Thread] = None
_start = threading.Lock()


def init() -> None:
    meta.init()
    with store.conn() as c:
        c.executescript(SCHEMA)


def b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


# ------------------------------------------------------------------ encryption


def available() -> bool:
    try:
        import cryptography.hazmat.primitives.asymmetric.ec  # noqa: F401
        return True
    except Exception:  # an installation without the library works, only without phone messages
        return False


def _hkdf(salt: bytes, key: bytes, info: bytes, length: int) -> bytes:
    from cryptography.hazmat.primitives.hashes import SHA256
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    return HKDF(algorithm=SHA256(), length=length, salt=salt, info=info).derive(key)


def _public_bytes(key) -> bytes:
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
    return key.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)


def encrypt(message: bytes, p256dh: bytes, auth: bytes, salt: Optional[bytes] = None, own=None) -> bytes:
    """The body of a push message for one device. `salt` and `own` are given only by the test of the RFC's example."""
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    salt = salt or os.urandom(16)
    own = own or ec.generate_private_key(ec.SECP256R1())
    device = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), p256dh)
    mine = _public_bytes(own.public_key())
    key = _hkdf(auth, own.exchange(ec.ECDH(), device), b"WebPush: info\0" + p256dh + mine, 32)
    cek = _hkdf(salt, key, b"Content-Encoding: aes128gcm\0", 16)
    nonce = _hkdf(salt, key, b"Content-Encoding: nonce\0", 12)
    return salt + struct.pack("!IB", 4096, len(mine)) + mine + AESGCM(cek).encrypt(nonce, message + b"\x02", None)


def _own_key():
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat, load_pem_private_key
    pem = meta.get("push_key")
    if not pem:
        new = ec.generate_private_key(ec.SECP256R1())
        pem = meta.first("push_key", new.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()).decode())
    return load_pem_private_key(pem.encode(), None)


def public_key() -> str:
    return b64(_public_bytes(_own_key().public_key()))


def _authorization(endpoint: str) -> str:
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
    from cryptography.hazmat.primitives.hashes import SHA256
    u = urlsplit(endpoint)
    key = _own_key()
    claims = {"aud": f"{u.scheme}://{u.netloc}", "exp": int(time.time()) + 12 * 3600, "sub": meta.get("push_site") or "https://localhost"}
    head = b64(json.dumps({"typ": "JWT", "alg": "ES256"}).encode()) + "." + b64(json.dumps(claims).encode())
    r, s = decode_dss_signature(key.sign(head.encode(), ec.ECDSA(SHA256())))
    return f"vapid t={head}.{b64(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}, k={b64(_public_bytes(key.public_key()))}"


# ------------------------------------------------------------------ devices


def allowed(endpoint: str) -> bool:
    try:
        u = urlsplit(endpoint)
        host, port = (u.hostname or "").lower(), u.port
    except ValueError:
        return False
    return (u.scheme == "https" and port in (None, 443) and not u.username and len(endpoint) <= 1000
            and any(host == s or (s[0] == "." and host.endswith(s)) for s in SERVICES))


def add(user_id: int, endpoint: str, p256dh: str, auth: str, label: str = "") -> None:
    """Remember a device. A device used by somebody else before now belongs to the person who is logged in on it."""
    if not allowed(endpoint):
        raise ValueError("This browser uses a push service that is not known here.")
    try:
        from cryptography.hazmat.primitives.asymmetric import ec
        k, a = unb64(p256dh), unb64(auth)
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), k)
        if len(a) != 16:
            raise ValueError
    except Exception:
        raise ValueError("The browser sent an incomplete key. Turn messages off and on again.") from None
    with store.conn() as c:
        c.execute("INSERT INTO push_devices(user_id, endpoint, p256dh, auth, label, created_at) VALUES (?,?,?,?,?,?) "
                  "ON CONFLICT(endpoint) DO UPDATE SET user_id=excluded.user_id, p256dh=excluded.p256dh, auth=excluded.auth, label=excluded.label",
                  (user_id, endpoint, p256dh, auth, label[:60], time.time()))
        c.execute("DELETE FROM push_devices WHERE user_id=? AND id NOT IN (SELECT id FROM push_devices WHERE user_id=? ORDER BY id DESC LIMIT ?)", (user_id, user_id, MAX_DEVICES))


def remove(endpoint: str, user_id: Optional[int] = None) -> None:
    with store.conn() as c:
        if user_id is None:
            c.execute("DELETE FROM push_devices WHERE endpoint=?", (endpoint,))
        else:
            c.execute("DELETE FROM push_devices WHERE endpoint=? AND user_id=?", (endpoint, user_id))


def devices(user_ids: list[int]) -> list[dict]:
    if not user_ids:
        return []
    with store.conn() as c:
        rows = c.execute(f"SELECT d.* FROM push_devices d JOIN users u ON u.id = d.user_id WHERE u.active=1 AND d.user_id IN ({','.join('?' * len(user_ids))})", tuple(user_ids)).fetchall()
    return [dict(r) for r in rows]


# ------------------------------------------------------------------ sending

MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def plain_text(s: str) -> str:
    """The app's messages in everyday writing: "2027-02-22 to 2027-02-22 · 1 day(s)" becomes "22 Feb 2027 · 1 day". Same rules as plainText() in leave.js."""
    s = re.sub(r"(\d{4}-\d\d-\d\d) to \1", r"\1", s or "")
    s = re.sub(r"\b(\d{4})-(0[1-9]|1[0-2])-(\d\d)\b", lambda m: f"{int(m[3])} {MONTHS[int(m[2]) - 1]} {m[1]}", s)

    def count(m):
        one = m[1] == "1"
        return f"{m[1]} {m[2]}" + (("y" if one else "ies") if m[3][0] == "y" else "" if one else m[3][1:-1])
    return re.sub(r"\b(\d+(?:\.\d+)?) ([a-z]+?)(y\(ies\)|\(e?s\))", count, s)


def _post(endpoint: str, headers: dict, body: bytes) -> int:
    if _transport is not None:
        return _transport(endpoint, headers, body)
    u = urlsplit(endpoint)  # http.client follows no redirect, so nothing leaves for an address outside the list
    c = http.client.HTTPSConnection(u.hostname, timeout=15, context=ssl.create_default_context())
    try:
        c.request("POST", u.path + (f"?{u.query}" if u.query else ""), body, headers)
        r = c.getresponse()
        r.read(500)
        return r.status
    finally:
        c.close()


def deliver(device: dict, title: str, body: str, link: str, tries: int = 3) -> int:
    """Send one message to one device. Returns the answer of the push service (201 = accepted), 0 when it could not be reached."""
    if not allowed(device["endpoint"]):
        return 0
    text = json.dumps({"title": plain_text(title)[:120], "body": plain_text(body)[:300], "link": link}, ensure_ascii=False).encode()
    status = 0
    for turn in range(tries):
        try:
            status = _post(device["endpoint"], {"TTL": str(KEEP), "Urgency": "high", "Content-Encoding": "aes128gcm", "Content-Type": "application/octet-stream",
                                                "Authorization": _authorization(device["endpoint"])}, encrypt(text, unb64(device["p256dh"]), unb64(device["auth"])))
        except Exception:
            status = 0
        if status in (404, 410):
            remove(device["endpoint"])
        if status and status != 429 and status < 500:
            break
        if turn + 1 < tries and _transport is None:
            time.sleep(2 * 4 ** turn)
    if 200 <= status < 300:
        with store.conn() as c:
            c.execute("UPDATE push_devices SET last_ok=? WHERE id=?", (time.time(), device["id"]))
    return status


def _run() -> None:
    with ThreadPoolExecutor(4, thread_name_prefix="push") as pool:
        while True:
            pool.submit(deliver, *_jobs.get())


def send(user_ids: list[int], title: str, body: str = "", link: str = "") -> int:
    """Queue a message for every device of these people. Never raises. Returns how many devices."""
    global _worker
    try:
        ds = devices(sorted(set(user_ids)))
        if not ds or not available():
            return 0
        if _transport is not None:
            for d in ds:
                deliver(d, title, body, link)
            return len(ds)
        with _start:
            if _worker is None or not _worker.is_alive():
                _worker = threading.Thread(target=_run, daemon=True, name="push")
                _worker.start()
        for d in ds:
            _jobs.put_nowait((d, title, body, link))
        return len(ds)
    except Exception:
        return 0
