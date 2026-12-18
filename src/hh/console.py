"""Local console: http://127.0.0.1:8787 — Needs Nimit inbox, today, handoffs, jobs, kill switches.

Runs only on this Mac (bound to 127.0.0.1). Approvals made here are logged with decided_by='console'.
"""
from __future__ import annotations

import datetime as dt
import html
import secrets
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from . import approvals, guard, schedule, store

TOKEN = secrets.token_urlsafe(16)

CSS = """
:root{--bg:#080808;--panel:#111111;--line:#222222;--gold:#D4AF37;--bronze:#8C7355;--ivory:#FDFBF7;--mute:#E6E4D7}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ivory);font:15px/1.5 "Helvetica Neue",Helvetica,Arial,sans-serif}
header{padding:28px 40px 12px;border-bottom:1px solid var(--line)}h1{font-weight:400;letter-spacing:.04em;margin:0;font-size:22px}
h1 b{color:var(--gold);font-weight:500}nav a{color:var(--mute);margin-right:18px;text-decoration:none;font-size:13px;letter-spacing:.06em;text-transform:uppercase}
nav{margin-top:10px}main{padding:24px 40px;max-width:1200px}h2{font-weight:400;color:var(--gold);font-size:17px;margin:28px 0 10px}
.card{background:var(--panel);border:1px solid var(--line);border-radius:6px;padding:16px 18px;margin-bottom:12px}
.k{color:var(--bronze);font-size:12px;text-transform:uppercase;letter-spacing:.08em}pre{white-space:pre-wrap;margin:8px 0;color:var(--mute);font:13px/1.5 Menlo,monospace}
table{width:100%;border-collapse:collapse}td,th{padding:7px 8px;border-bottom:1px solid var(--line);text-align:left;font-size:13px}th{color:var(--bronze);font-weight:500}
button{background:transparent;border:1px solid var(--gold);color:var(--gold);padding:6px 14px;border-radius:4px;cursor:pointer;margin-right:8px}
button.no{border-color:var(--bronze);color:var(--bronze)}input[type=text]{background:#000;border:1px solid var(--line);color:var(--ivory);padding:6px;width:320px}
.n{font-size:28px;color:var(--ivory)}.grid{display:grid;grid-template-columns:repeat(4,1fr);gap:12px}.bad{color:#e07a5f}
"""


def _e(v: Any) -> str:
    return html.escape("" if v is None else str(v))


def _when(ts: float | None) -> str:
    return dt.datetime.fromtimestamp(ts).strftime("%d %b %H:%M") if ts else ""


def page(body: str) -> bytes:
    return (f"<!doctype html><html><head><meta charset=utf-8><title>HekayaHaus console</title><style>{CSS}</style></head>"
            f"<body><header><h1>HEKAYAHAUS <b>console</b></h1><nav><a href='/'>Needs Nimit</a><a href='/today'>Today</a>"
            f"<a href='/handoffs'>Handoffs</a><a href='/jobs'>Jobs</a></nav></header><main>{body}</main></body></html>").encode()


def needs_nimit() -> str:
    rows = approvals.listing("pending")
    out = [f"<h2>Needs Nimit · {len(rows)} pending</h2>"]
    if not rows:
        out.append("<div class=card>Nothing waiting.</div>")
    for a in rows:
        out.append(
            f"<div class=card><div class=k>#{a['id']} · {_e(approvals.KINDS.get(a['kind'], a['kind']))} · {_e(a['created_at'])}"
            f" · {_e(a['requested_by'])}</div><div><b>{_e(a['title'])}</b></div><pre>{_e(a['detail'])}</pre>"
            f"<form method=post action='/decide'><input type=hidden name=t value='{TOKEN}'><input type=hidden name=id value='{a['id']}'>"
            f"<input type=text name=note placeholder='Note (optional)'> <button name=d value=approve>Approve</button>"
            f"<button class=no name=d value=decline>Decline</button></form></div>")
    recent = approvals.listing("approved", 10) + approvals.listing("declined", 10)
    if recent:
        out.append("<h2>Recently decided</h2><table><tr><th>#</th><th>Title</th><th>Decision</th><th>By</th><th>Note</th></tr>")
        for a in sorted(recent, key=lambda r: r["id"], reverse=True)[:15]:
            out.append(f"<tr><td>{a['id']}</td><td>{_e(a['title'])}</td><td>{_e(a['status'])}</td><td>{_e(a['decided_by'])}</td>"
                       f"<td>{_e(a['decision_note'])}</td></tr>")
        out.append("</table>")
    return "".join(out)


def today() -> str:
    start = guard._day_start()
    sends = store.rows("SELECT channel, purpose, COUNT(*) n FROM sends WHERE ok=1 AND at>=? GROUP BY channel, purpose", (start,))
    blocked = store.rows("SELECT channel, recipient, reason, at FROM blocked WHERE at>=? ORDER BY at DESC LIMIT 50", (start,))
    email_used = guard.sends_today("email")
    wa = guard.sends_today("whatsapp", guard.CAPPED_WHATSAPP)
    out = ["<h2>Today (GST)</h2><div class=grid>",
           f"<div class=card><div class=k>Emails sent</div><div class=n>{email_used}</div></div>",
           f"<div class=card><div class=k>Outbound WhatsApp</div><div class=n>{wa}</div></div>",
           f"<div class=card><div class=k>Blocked by guard</div><div class=n>{len(blocked)}</div></div>",
           f"<div class=card><div class=k>Approvals pending</div><div class=n>{len(approvals.listing('pending'))}</div></div></div>",
           "<h2>Sends</h2><table><tr><th>Channel</th><th>Purpose</th><th>Count</th></tr>"]
    out += [f"<tr><td>{_e(s['channel'])}</td><td>{_e(s['purpose'])}</td><td>{s['n']}</td></tr>" for s in sends]
    out.append("</table><h2>Blocked</h2><table><tr><th>When</th><th>Channel</th><th>Recipient</th><th>Reason</th></tr>")
    out += [f"<tr><td>{_when(b['at'])}</td><td>{_e(b['channel'])}</td><td>{_e(b['recipient'])}</td><td>{_e(b['reason'])}</td></tr>"
            for b in blocked]
    return "".join(out) + "</table>"


def handoffs() -> str:
    rows = store.rows("SELECT * FROM handoffs WHERE status IN ('open','claimed','blocked') ORDER BY COALESCE(due,'9999'), id")
    out = ["<h2>Open handoffs</h2><table><tr><th>#</th><th>From</th><th>To</th><th>Task</th><th>Owner</th><th>Due</th><th>Status</th></tr>"]
    out += [f"<tr><td>{h['id']}</td><td>{_e(h['from_workflow'])}</td><td>{_e(h['to_workflow'])}</td><td>{_e(h['task'])}</td>"
            f"<td>{_e(h['owner'])}</td><td>{_e(h['due'])}</td><td>{_e(h['status'])}</td></tr>" for h in rows]
    return "".join(out) + "</table>"


def jobs() -> str:
    out = ["<h2>Jobs</h2><table><tr><th>Job</th><th>Last run</th><th>Exit</th><th>Failures 24h</th><th>State</th><th></th></tr>"]
    for j in schedule.last_runs():
        action = "resume" if j["paused"] else "pause"
        cls = " class=bad" if (j["last_exit"] not in (0, None) or j["failures_24h"]) else ""
        out.append(f"<tr><td>{_e(j['job'])}</td><td>{_e(j['last_start'])}</td><td{cls}>{_e(j['last_exit'])}</td>"
                   f"<td{cls}>{j['failures_24h']}</td><td>{'paused' if j['paused'] else 'on'}</td>"
                   f"<td><form method=post action='/switch'><input type=hidden name=t value='{TOKEN}'>"
                   f"<input type=hidden name=job value='{_e(j['job'])}'><button name=a value={action}>{action}</button></form></td></tr>")
    sends_paused = guard.paused("sends")
    out.append("</table><h2>Kill switch for all outside sends</h2><div class=card>"
               f"<form method=post action='/switch'><input type=hidden name=t value='{TOKEN}'><input type=hidden name=job value='sends'>"
               f"<button name=a value={'resume' if sends_paused else 'pause'}>{'Resume sends' if sends_paused else 'Pause all sends'}</button>"
               f"</form></div>")
    return "".join(out)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a: Any) -> None:  # quiet
        pass

    def _send(self, body: bytes, code: int = 200) -> None:
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _redirect(self, to: str) -> None:
        self.send_response(303)
        self.send_header("Location", to)
        self.end_headers()

    def do_GET(self) -> None:
        routes = {"/": needs_nimit, "/today": today, "/handoffs": handoffs, "/jobs": jobs}
        fn = routes.get(urllib.parse.urlparse(self.path).path)
        if not fn:
            return self._send(page("<h2>Not found</h2>"), 404)
        self._send(page(fn()))

    def do_POST(self) -> None:
        n = int(self.headers.get("Content-Length", 0))
        form = {k: v[0] for k, v in urllib.parse.parse_qs(self.rfile.read(n).decode()).items()}
        if form.get("t") != TOKEN:
            return self._send(page("<h2>Expired form. Reload the page.</h2>"), 403)
        path = urllib.parse.urlparse(self.path).path
        if path == "/decide":
            approvals.decide(int(form["id"]), form.get("d") == "approve", by="console", note=form.get("note", ""))
            return self._redirect("/")
        if path == "/switch":
            job = form.get("job", "")
            if form.get("a") == "pause":
                guard.kill(job, "paused from console")
            else:
                guard.resume(job)
            return self._redirect("/jobs")
        self._send(page("<h2>Not found</h2>"), 404)


def serve(port: int = 8787) -> ThreadingHTTPServer:
    return ThreadingHTTPServer(("127.0.0.1", port), Handler)
