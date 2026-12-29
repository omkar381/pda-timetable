"""Outgoing e-mail (leave applications to the HOD, decisions to teachers, class arrangements to substitutes).

Settings live in ``<data dir>/mail.json`` (outside the database, so the Gmail app password never reaches the
cloud backup); environment variables TT_SMTP_HOST / _PORT / _SECURITY / _USER / _PASSWORD / _FROM and
TT_PUBLIC_URL override the file. A mail that cannot be sent never breaks the leave workflow: every attempt is
written to ``mail_log`` and the page "Mail" shows it.

The Approve / Reject links in a mail to the HOD carry a signed token for one account and one version of one
application. It stops working as soon as the application changes, and it expires after 7 days.
"""
from __future__ import annotations

import html
import json
import os
import re
import smtplib
import ssl
import threading
import time
from email.message import EmailMessage
from email.utils import formataddr
from typing import Callable, Literal, Optional

from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from pydantic import BaseModel, Field

from . import auth, store

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+'-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
TOKEN_AGE = 7 * 24 * 3600


class MailConfig(BaseModel):
    enabled: bool = False
    host: str = Field("smtp.gmail.com", max_length=120)
    port: int = Field(587, ge=1, le=65535)
    security: Literal["starttls", "ssl", "none"] = "starttls"
    username: str = Field("", max_length=160)
    password: str = Field("", max_length=200)
    sender: str = Field("", max_length=160)  # From address; the username when empty
    sender_name: str = Field("PDA Timetable", max_length=80)
    public_url: str = Field("", max_length=200)  # address of this website, used in the Approve / Reject links


# tests (and nothing else) replace this to capture mails: callable(EmailMessage, MailConfig)
_transport: Optional[Callable[[EmailMessage, MailConfig], None]] = None


def _file():
    return store.DATA_DIR / "mail.json"


def load() -> MailConfig:
    data = {}
    try:
        data = json.loads(_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    env = {"host": "TT_SMTP_HOST", "port": "TT_SMTP_PORT", "security": "TT_SMTP_SECURITY", "username": "TT_SMTP_USER",
           "password": "TT_SMTP_PASSWORD", "sender": "TT_SMTP_FROM", "public_url": "TT_PUBLIC_URL"}
    for k, name in env.items():
        if os.environ.get(name):
            data[k] = os.environ[name]
    if os.environ.get("TT_SMTP_HOST") and "enabled" not in data:
        data["enabled"] = True
    if not data.get("public_url") and os.environ.get("RENDER_EXTERNAL_URL"):
        data["public_url"] = os.environ["RENDER_EXTERNAL_URL"]
    try:
        return MailConfig.model_validate(data)
    except ValueError:
        return MailConfig()


def save(cfg: MailConfig, keep_password: bool = True) -> MailConfig:
    old = load()
    if keep_password and not cfg.password:
        cfg = cfg.model_copy(update={"password": old.password})
    cfg = cfg.model_copy(update={"public_url": cfg.public_url.strip().rstrip("/")})
    store.DATA_DIR.mkdir(parents=True, exist_ok=True)
    f = _file()
    f.write_text(cfg.model_dump_json(indent=1), encoding="utf-8")
    try:
        os.chmod(f, 0o600)
    except OSError:
        pass
    return cfg


def public(cfg: Optional[MailConfig] = None) -> dict:
    """The settings as the page may see them: never the password."""
    cfg = cfg or load()
    d = cfg.model_dump()
    d["has_password"] = bool(d.pop("password"))
    d["configured"] = configured(cfg)
    return d


def configured(cfg: Optional[MailConfig] = None) -> bool:
    if _transport is not None:
        return True
    cfg = cfg or load()
    return bool(cfg.enabled and cfg.host and (cfg.sender or cfg.username))


def valid_address(a: str) -> bool:
    return bool(EMAIL_RE.match((a or "").strip()))


# ------------------------------------------------------------------ signed links


def _ser() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(auth.secret_key(), salt="tt-leave-mail")


def action_token(app_id: int, user_id: int, revision: int, action: str) -> str:
    return _ser().dumps({"a": app_id, "u": user_id, "r": revision, "k": action})


def read_action_token(token: str) -> Optional[dict]:
    try:
        d = _ser().loads(token, max_age=TOKEN_AGE)
    except (BadSignature, SignatureExpired):
        return None
    return d if isinstance(d, dict) and {"a", "u", "r", "k"} <= set(d) and d["k"] in ("approve", "reject") else None


def _cover_ser() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(auth.secret_key(), salt="tt-cover-mail")


def cover_token(ids: list[int], teacher_key: str) -> str:
    """Lets one colleague answer these class requests from the mail."""
    return _cover_ser().dumps({"c": ids, "t": teacher_key})


def read_cover_token(token: str) -> Optional[dict]:
    try:
        d = _cover_ser().loads(token, max_age=TOKEN_AGE)
    except (BadSignature, SignatureExpired):
        return None
    return d if isinstance(d, dict) and {"c", "t"} <= set(d) else None


def link(cfg: MailConfig, path: str) -> str:
    return f"{cfg.public_url}{path}" if cfg.public_url else ""


# ------------------------------------------------------------------ the message


def render(heading: str, lines: list[str], facts: list[tuple[str, str]], actions: list[tuple[str, str]], institution: str = "") -> tuple[str, str]:
    """Plain text and HTML of one mail. Conservative layout: a heading, short paragraphs, a table of facts, buttons."""
    text = [heading, ""] + lines + ([""] if facts else []) + [f"{k}: {v}" for k, v in facts]
    for label, url in actions:
        text += ["", f"{label}: {url}"]
    text += ["", "-- ", institution or "PDA Timetable (automatic message; do not reply)"]
    e = html.escape
    rows = "".join(f'<tr><td style="padding:5px 14px 5px 0;color:#555;vertical-align:top">{e(k)}</td><td style="padding:5px 0"><b>{e(v)}</b></td></tr>' for k, v in facts)
    btns = "".join(
        f'<a href="{e(u)}" style="display:inline-block;margin:6px 10px 0 0;padding:9px 20px;background:{"#1f3b66" if i == 0 else "#ffffff"};'
        f'color:{"#ffffff" if i == 0 else "#1f3b66"};border:1px solid #1f3b66;text-decoration:none;font-size:14px">{e(l)}</a>' for i, (l, u) in enumerate(actions) if u)
    body = (f'<div style="font-family:Segoe UI,Arial,sans-serif;font-size:14px;color:#222;max-width:620px">'
            f'<div style="background:#1f3b66;color:#fff;padding:12px 18px;font-size:16px">{e(institution or "PDA Timetable")}</div>'
            f'<div style="border:1px solid #d5dbe3;border-top:0;padding:18px">'
            f'<h2 style="margin:0 0 12px;font-size:17px;color:#1f3b66">{e(heading)}</h2>'
            + "".join(f'<p style="margin:0 0 10px;line-height:1.5">{e(l)}</p>' for l in lines)
            + (f'<table style="border-collapse:collapse;margin:8px 0 12px">{rows}</table>' if rows else "")
            + (f"<div>{btns}</div>" if btns else "")
            + '<p style="margin:18px 0 0;color:#777;font-size:12px">This is an automatic message from the timetable system. Please do not reply to it.</p>'
            '</div></div>')
    return "\n".join(text), body


# ------------------------------------------------------------------ sending


def _log(to: str, subject: str, kind: str, app_id: Optional[int], status: str, error: str = "") -> int:
    with store.conn() as c:
        return c.execute("INSERT INTO mail_log(ts, to_addr, subject, kind, app_id, status, error) VALUES (?,?,?,?,?,?,?)",
                         (time.time(), to, subject[:200], kind, app_id, status, error[:300])).lastrowid


def _set(log_id: int, status: str, error: str = "") -> None:
    with store.conn() as c:
        c.execute("UPDATE mail_log SET status=?, error=?, ts=? WHERE id=?", (status, error[:300], time.time(), log_id))


def _deliver(msg: EmailMessage, cfg: MailConfig) -> None:
    if _transport is not None:
        _transport(msg, cfg)
        return
    ctx = ssl.create_default_context()
    if cfg.security == "ssl":
        s = smtplib.SMTP_SSL(cfg.host, cfg.port, timeout=25, context=ctx)
    else:
        s = smtplib.SMTP(cfg.host, cfg.port, timeout=25)
    try:
        s.ehlo()
        if cfg.security == "starttls":
            s.starttls(context=ctx)
            s.ehlo()
        if cfg.username:
            s.login(cfg.username, cfg.password)
        s.send_message(msg)
    finally:
        try:
            s.quit()
        except Exception:
            pass


def send(to: list[str], subject: str, text: str, html_body: Optional[str] = None, kind: str = "", app_id: Optional[int] = None, wait: bool = False) -> int:
    """Queue one mail to each valid, distinct address. Returns how many were queued. Never raises. `wait`: send here, for a caller that is itself in the background."""
    try:
        cfg = load()
        addrs = list(dict.fromkeys(a.strip() for a in to if valid_address(a)))
        if not addrs:
            return 0
        ok = configured(cfg)
        jobs = []
        for a in addrs:
            lid = _log(a, subject, kind, app_id, "queued" if ok else "not configured")
            if ok:
                msg = EmailMessage()
                msg["Subject"] = subject
                msg["From"] = formataddr((cfg.sender_name, cfg.sender or cfg.username))
                msg["To"] = a
                msg.set_content(text)
                if html_body:
                    msg.add_alternative(html_body, subtype="html")
                jobs.append((lid, msg))
        if not jobs:
            return 0

        def run() -> None:
            for lid, msg in jobs:
                try:
                    _deliver(msg, cfg)
                    _set(lid, "sent")
                except Exception as e:  # network, login, refused address ...
                    _set(lid, "failed", f"{type(e).__name__}: {e}")

        if _transport is not None or wait:
            run()
        else:
            threading.Thread(target=run, daemon=True, name="mail").start()
        return len(jobs)
    except Exception:
        return 0


def send_personal(to: str, subject: str, heading: str, lines: list[str], facts: Optional[list[tuple[str, str]]] = None,
                  actions: Optional[list[tuple[str, str]]] = None, kind: str = "", app_id: Optional[int] = None, institution: str = "", wait: bool = False) -> int:
    text, body = render(heading, lines, facts or [], actions or [], institution)
    return send([to], subject, text, body, kind, app_id, wait)


def recent(limit: int = 100) -> list[dict]:
    with store.conn() as c:
        return [dict(r) for r in c.execute("SELECT * FROM mail_log ORDER BY id DESC LIMIT ?", (limit,)).fetchall()]


def test_message(to: str) -> tuple[bool, str]:
    """Send a test mail now (not in the background) and say what happened."""
    cfg = load()
    if not valid_address(to):
        return False, "That is not an e-mail address."
    if not configured(cfg):
        return False, "Mail is not switched on or the server / sender is missing."
    text, body = render("Test message", ["This is a test of the leave-mail settings. If you can read it, mail works."], [], [])
    msg = EmailMessage()
    msg["Subject"] = "Test message from the timetable system"
    msg["From"] = formataddr((cfg.sender_name, cfg.sender or cfg.username))
    msg["To"] = to
    msg.set_content(text)
    msg.add_alternative(body, subtype="html")
    lid = _log(to, "Test message", "test", None, "queued")
    try:
        _deliver(msg, cfg)
        _set(lid, "sent")
        return True, f"Sent to {to}."
    except Exception as e:
        _set(lid, "failed", f"{type(e).__name__}: {e}")
        return False, f"Could not send: {type(e).__name__}: {e}"
