"""Email through the existing mailbox (SMTP to send, IMAP to read replies).

The password is read from the macOS Keychain (service `hh-mail`), never from a file:
    security add-generic-password -s hh-mail -a "you@hekayahaus.com" -w
HH_MAIL_PASSWORD overrides it (tests only).
"""
from __future__ import annotations

import email
import email.utils
import imaplib
import os
import shutil
import smtplib
import ssl
import subprocess
from email.header import decode_header, make_header
from email.message import EmailMessage
from typing import Any

from . import config


def _password() -> str:
    env = os.environ.get("HH_MAIL_PASSWORD")
    if env:
        return env
    user = config.get("mail.username", "")
    service = config.get("mail.keychain_service", "hh-mail")
    if not shutil.which("security"):
        raise RuntimeError("macOS Keychain not available here; set the mail password in the Keychain on the Mac.")
    r = subprocess.run(["security", "find-generic-password", "-s", service, "-a", user, "-w"],
                       capture_output=True, text=True, timeout=10)
    if r.returncode != 0:
        raise RuntimeError(f"No Keychain item '{service}' for {user}. Run: security add-generic-password -s {service} -a {user} -w")
    return r.stdout.strip()


def configured() -> dict[str, Any]:
    missing = [k for k in ("smtp_host", "username") if not config.get(f"mail.{k}")]
    return {"ok": not missing, "missing": missing}


def send(to: str, subject: str, body: str, reply_to: str | None = None) -> dict[str, Any]:
    st = configured()
    if not st["ok"]:
        raise RuntimeError("Mail is not set up in config/hh.toml: " + ", ".join(st["missing"]))
    host = config.get("mail.smtp_host")
    port = int(config.get("mail.smtp_port", 587))
    user = config.get("mail.username")
    msg = EmailMessage()
    msg["From"] = email.utils.formataddr((config.get("mail.from_name", "HekayaHaus"), user))
    msg["To"] = to
    msg["Subject"] = subject
    msg["Date"] = email.utils.formatdate(localtime=True)
    msg["Message-ID"] = email.utils.make_msgid(domain=user.split("@")[-1])
    if reply_to:
        msg["Reply-To"] = reply_to
    msg.set_content(body)
    use_tls = bool(config.get("mail.starttls", True))
    password = _password()
    if port == 465:
        with smtplib.SMTP_SSL(host, port, context=ssl.create_default_context(), timeout=30) as s:
            s.login(user, password)
            s.send_message(msg)
    else:
        with smtplib.SMTP(host, port, timeout=30) as s:
            if use_tls:
                s.starttls(context=ssl.create_default_context())
                s.ehlo()
            s.ehlo()
            if password and s.has_extn("auth"):
                s.login(user, password)
            s.send_message(msg)
    return {"sent": True, "message_id": msg["Message-ID"], "to": to}


def _dec(v: str | None) -> str:
    if not v:
        return ""
    try:
        return str(make_header(decode_header(v)))
    except Exception:
        return v


def _text_of(m: email.message.Message) -> str:
    if m.is_multipart():
        for part in m.walk():
            if part.get_content_type() == "text/plain" and "attachment" not in str(part.get("Content-Disposition", "")):
                payload = part.get_payload(decode=True) or b""
                return payload.decode(part.get_content_charset() or "utf-8", "replace")
        return ""
    payload = m.get_payload(decode=True) or b""
    return payload.decode(m.get_content_charset() or "utf-8", "replace")


def fetch_replies(since_days: int = 2, limit: int = 50) -> list[dict[str, Any]]:
    host = config.get("mail.imap_host")
    if not host:
        raise RuntimeError("mail.imap_host is empty in config/hh.toml")
    import datetime as dt

    since = (dt.date.today() - dt.timedelta(days=since_days)).strftime("%d-%b-%Y")
    out: list[dict[str, Any]] = []
    with imaplib.IMAP4_SSL(host, int(config.get("mail.imap_port", 993))) as im:
        im.login(config.get("mail.username"), _password())
        im.select("INBOX", readonly=True)
        typ, data = im.search(None, "SINCE", since)
        ids = (data[0] or b"").split()[-limit:]
        for i in reversed(ids):
            typ, msg_data = im.fetch(i, "(BODY.PEEK[])")
            if not msg_data or not isinstance(msg_data[0], tuple):
                continue
            m = email.message_from_bytes(msg_data[0][1])
            body = _text_of(m)
            out.append({
                "from": email.utils.parseaddr(_dec(m.get("From")))[1].lower(),
                "from_name": email.utils.parseaddr(_dec(m.get("From")))[0],
                "subject": _dec(m.get("Subject")), "date": m.get("Date"),
                "in_reply_to": m.get("In-Reply-To"), "snippet": body.strip()[:1200],
            })
    return out
