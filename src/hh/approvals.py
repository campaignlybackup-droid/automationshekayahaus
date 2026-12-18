"""The 'Needs Nimit' inbox: approval requests, decisions by WhatsApp reply or the local console."""
from __future__ import annotations

import datetime as dt
import json
import re
from typing import Any

from . import config, rules, store

KINDS = {
    "template": "New outreach message template or offer",
    "outreach_batch": "A batch of outreach messages",
    "proposal": "Proposal, quote, price or contract",
    "invoice": "Invoice to send",
    "ad_spend": "Ad spend or budget change",
    "purchase": "Domain, tool, freelancer or other purchase",
    "hiring": "Hiring",
    "pr_pitch": "PR pitch to media, award or podcast",
    "complaint_reply": "Reply to a complaint, refund request or negative review",
    "out_of_scope": "Work outside Production, Marketing, Performance",
    "public_post": "Company or personal post not on the approved calendar",
    "personal_message": "Message or post in Nimit's name",
    "automation_change": "Change to a live automation touching clients or money",
    "creative_concept": "Creative concept going into production",
    "other": "Anything else in the approval matrix",
}

DECISION_RE = re.compile(r"^\s*(approve[d]?|yes|ok|go|decline[d]?|reject(?:ed)?|no)\s*#?\s*(\d+)\b[\s:,.-]*(.*)$",
                         re.I | re.S)


def _fmt(row: dict[str, Any]) -> dict[str, Any]:
    row = dict(row)
    for k in ("created_at", "decided_at"):
        if row.get(k):
            row[k] = dt.datetime.fromtimestamp(row[k]).isoformat(timespec="minutes")
    if row.get("payload"):
        try:
            row["payload"] = json.loads(row["payload"])
        except ValueError:
            pass
    return row


def request(kind: str, title: str, detail: str, payload: dict | None = None, requested_by: str = "") -> dict[str, Any]:
    if kind not in KINDS:
        raise ValueError(f"kind must be one of: {', '.join(KINDS)}")
    with store.tx() as c:
        cur = c.execute("INSERT INTO approvals(kind, title, detail, payload, requested_by, created_at) VALUES (?,?,?,?,?,?)",
                        (kind, title.strip(), detail.strip(), json.dumps(payload or {}, ensure_ascii=False),
                         requested_by, store.now()))
        aid = cur.lastrowid
    body = detail.strip()
    if len(body) > 1400:
        body = body[:1400] + "… (full text in the console)"
    msg = (f"HekayaHaus approval #{aid} · {KINDS[kind]}\n*{title.strip()}*\n\n{body}\n\n"
           f"Reply *approve {aid}* or *decline {aid} <reason>*.")
    return {"approval_id": aid, "status": "pending", "whatsapp_to": config.get("crm.approver_recipient", "Founder"),
            "whatsapp_text": msg,
            "next": "Send whatsapp_text to whatsapp_to with crm_send_whatsapp_message (internal, no ticket needed). "
                    "Do not act until the status is approved."}


def get(aid: int) -> dict[str, Any] | None:
    r = store.rows("SELECT * FROM approvals WHERE id=?", (int(aid),))
    return _fmt(r[0]) if r else None


def listing(status: str | None = "pending", limit: int = 50) -> list[dict[str, Any]]:
    if status:
        rows = store.rows("SELECT * FROM approvals WHERE status=? ORDER BY id DESC LIMIT ?", (status, limit))
    else:
        rows = store.rows("SELECT * FROM approvals ORDER BY id DESC LIMIT ?", (limit,))
    return [_fmt(r) for r in rows]


def decide(aid: int, approve: bool, by: str, note: str = "") -> dict[str, Any]:
    row = get(aid)
    if not row:
        return {"ok": False, "reason": f"No approval #{aid}."}
    if row["status"] != "pending":
        return {"ok": False, "reason": f"Approval #{aid} is already {row['status']}."}
    with store.tx() as c:
        c.execute("UPDATE approvals SET status=?, decided_by=?, decision_note=?, decided_at=? WHERE id=?",
                  ("approved" if approve else "declined", by, note.strip(), store.now(), int(aid)))
    return {"ok": True, "approval": get(aid)}


def _is_approver(sender: str) -> bool:
    names = [n.lower() for n in config.get("crm.approver_sender_names", [])]
    s = (sender or "").strip().lower()
    if s and any(s == n or s.startswith(n + " ") for n in names):
        return True
    nums = {rules.phone_key(n) for n in config.get("crm.approver_numbers", [])}
    return bool(nums) and rules.phone_key(sender) in nums


def apply_replies(messages: list[dict[str, Any]]) -> dict[str, Any]:
    """Read WhatsApp messages (sender + text) and apply 'approve 12' / 'decline 12 reason' from approvers."""
    applied, ignored = [], []
    for m in messages:
        sender = str(m.get("sender") or m.get("sender_name") or m.get("from") or "")
        text = str(m.get("text") or m.get("message") or "")
        match = DECISION_RE.match(text)
        if not match:
            continue
        if not _is_approver(sender) and not _is_approver(str(m.get("sender_phone") or "")):
            ignored.append({"sender": sender, "text": text[:80], "why": "not an approver"})
            continue
        verb, aid, note = match.group(1).lower(), int(match.group(2)), match.group(3).strip()
        approve = verb.startswith(("approve", "yes", "ok", "go"))
        r = decide(aid, approve, by=sender, note=note)
        (applied if r["ok"] else ignored).append({"approval_id": aid, "approve": approve, "sender": sender,
                                                   **({} if r["ok"] else {"why": r["reason"]})})
    return {"applied": applied, "ignored": ignored, "pending": len(listing("pending"))}
