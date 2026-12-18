"""Send guard: every outside message needs a ticket, and only this module issues tickets.

Flow for WhatsApp: the agent calls `clear_send` (an hh-sales tool) -> gets a ticket for that exact
recipient and text -> calls the CRM's crm_send_whatsapp_message -> the PreToolUse hook (`hh hook
pre-tool`) finds the ticket, burns it and lets the call through. No ticket, no send.
Email goes out through hh-sales `send_email`, which checks the ticket itself.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import re
import secrets
from typing import Any

from . import config, rules, store

PURPOSES = {
    "inbound_reply": "Reply to someone who messaged us first (no approval needed).",
    "cold": "First touch to a lead (needs an approved template or message: approval_id).",
    "followup": "Sequence follow-up (needs approval_id of the approved template).",
    "reminder": "Reminder about an already-agreed deliverable or payment date (automatic).",
    "approved_message": "A specific message Nimit approved (approval_id).",
    "visibility": "PR or founder-visibility email (approval_id; uses the reserved email cap).",
}
NEEDS_APPROVAL = {"cold", "followup", "approved_message", "visibility"}
CAPPED_WHATSAPP = {"cold", "followup"}


def text_hash(text: str) -> str:
    norm = re.sub(r"\s+", " ", (text or "").strip())
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()


def recipient_key(channel: str, recipient: str) -> str:
    recipient = (recipient or "").strip()
    if channel == "email":
        return recipient.lower()
    if rules.is_internal(recipient) and not re.search(r"\d", recipient):
        return recipient.lower()
    return rules.phone_key(recipient)


def _day_start() -> float:
    tz = config.get("company.ops_timezone", "Asia/Dubai")
    from zoneinfo import ZoneInfo

    now = dt.datetime.now(ZoneInfo(tz))
    return now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()


def sends_today(channel: str, purposes: set[str] | None = None) -> int:
    sql = "SELECT purpose FROM sends WHERE channel=? AND ok=1 AND at>=?"
    rows = store.rows(sql, (channel, _day_start()))
    return sum(1 for r in rows if purposes is None or r["purpose"] in purposes)


# ---------------------------------------------------------------- Do-Not-Contact (Rule 4)

def dnc_values(channel: str, recipient: str) -> list[str]:
    vals = [recipient_key(channel, recipient)]
    if channel == "email" and "@" in recipient:
        vals.append("@" + recipient.rsplit("@", 1)[1].lower())
    return vals


def is_dnc(channel: str, recipient: str) -> dict | None:
    for v in dnc_values(channel, recipient):
        r = store.rows("SELECT * FROM dnc WHERE value=?", (v,))
        if r:
            return r[0]
    return None


def add_dnc(value: str, reason: str = "") -> dict:
    value = value.strip()
    if "@" in value and not value.startswith("@"):
        key, kind = value.lower(), "email"
    elif value.startswith("@"):
        key, kind = value.lower(), "domain"
    else:
        key, kind = rules.phone_key(value), "phone"
    with store.tx() as c:
        c.execute("INSERT OR REPLACE INTO dnc(value, kind, reason, added_at) VALUES (?,?,?,?)",
                  (key, kind, reason, store.now()))
    return {"value": key, "kind": kind, "reason": reason}


# ---------------------------------------------------------------- kill switches

def paused(name: str) -> dict | None:
    r = store.rows("SELECT * FROM kill_switches WHERE job IN (?, 'all')", (name,))
    return r[0] if r else None


def kill(name: str, reason: str = "") -> None:
    with store.tx() as c:
        c.execute("INSERT OR REPLACE INTO kill_switches(job, reason, at) VALUES (?,?,?)", (name, reason, store.now()))


def resume(name: str) -> None:
    with store.tx() as c:
        c.execute("DELETE FROM kill_switches WHERE job=?", (name,))


# ---------------------------------------------------------------- approvals (local register)

def approval_status(approval_id: int | None) -> str | None:
    if not approval_id:
        return None
    r = store.rows("SELECT status FROM approvals WHERE id=?", (int(approval_id),))
    return r[0]["status"] if r else None


# ---------------------------------------------------------------- clearing a send

def _block(channel: str, recipient: str, reason: str) -> dict[str, Any]:
    with store.tx() as c:
        c.execute("INSERT INTO blocked(channel, recipient, reason, at) VALUES (?,?,?,?)",
                  (channel, recipient, reason, store.now()))
    return {"cleared": False, "reason": reason}


def _recently_contacted(channel: str, key: str) -> bool:
    days = int(config.get("rules.disclosure_window_days", 30))
    since = store.now() - days * 86400
    return bool(store.rows("SELECT 1 FROM sends WHERE channel=? AND recipient=? AND ok=1 AND at>=? LIMIT 1",
                           (channel, key, since)))


def clear_send(channel: str, recipient: str, message: str, purpose: str, lead_id: str | None = None,
               approval_id: int | None = None) -> dict[str, Any]:
    channel = channel.lower().strip()
    if channel not in ("whatsapp", "email"):
        return _block(channel, recipient, "Only whatsapp and email are sent by agents. DMs and LinkedIn are human tasks.")
    if purpose not in PURPOSES:
        return _block(channel, recipient, f"Unknown purpose '{purpose}'. Use one of: {', '.join(PURPOSES)}.")
    if paused("sends"):
        return _block(channel, recipient, "Sends are paused (kill switch 'sends' or 'all'). Run `hh resume sends`.")

    internal = rules.is_internal(recipient)
    if internal and channel == "whatsapp":
        return {"cleared": True, "internal": True, "ticket": None,
                "note": "Internal team recipient: no ticket needed. Send with crm_send_whatsapp_message."}

    if channel == "whatsapp":
        ph = rules.classify_phone(recipient)
        if not ph["contactable"]:
            return _block(channel, recipient, ph["reason"])
    else:
        em = rules.check_email(recipient, check_mx=False)
        if not em["syntax_ok"]:
            return _block(channel, recipient, em["reason"])

    if (hit := is_dnc(channel, recipient)):
        return _block(channel, recipient, f"Do-Not-Contact ({hit['reason'] or 'opted out'}). Never contact.")

    lint = rules.lint_copy(message)
    if not lint["ok"]:
        return _block(channel, recipient, "Rewrite first. " + " ".join(lint["issues"]))

    key = recipient_key(channel, recipient)
    if not internal and not _recently_contacted(channel, key) and not rules.has_disclosure(message):
        phrase = config.get("rules.disclosure_phrase", "HekayaHaus assistant")
        return _block(channel, recipient,
                      f"First message in {config.get('rules.disclosure_window_days', 30)} days must say it comes from the "
                      f"'{phrase}' (automated). Add that line.")

    if purpose in NEEDS_APPROVAL:
        st = approval_status(approval_id)
        if st != "approved":
            return _block(channel, recipient,
                          f"Purpose '{purpose}' needs an approved approval_id (got {approval_id!r}, status {st!r}). "
                          "Ask Nimit with approval_request first.")

    if channel == "email":
        total = int(config.get("caps.email_daily_total", 60))
        reserved = int(config.get("caps.email_reserved_visibility", 20))
        used_all = sends_today("email")
        used_general = sends_today("email", set(PURPOSES) - {"visibility"})
        if used_all >= total:
            return _block(channel, recipient, f"Daily email cap reached ({total}).")
        if purpose != "visibility" and used_general >= total - reserved:
            return _block(channel, recipient,
                          f"General email cap reached ({total - reserved}; {reserved} are kept for visibility and PR).")
    if channel == "whatsapp" and purpose in CAPPED_WHATSAPP:
        cap = int(config.get("caps.whatsapp_outbound_daily", 20))
        if sends_today("whatsapp", CAPPED_WHATSAPP) >= cap:
            return _block(channel, recipient, f"Daily outbound WhatsApp cap reached ({cap}).")

    if purpose in ("cold", "followup"):
        if not lead_id:
            return _block(channel, recipient, "Cold and follow-up sends need the CRM lead_id.")
        max_t = int(config.get("sequence.max_touches", 4))
        window = int(config.get("sequence.window_days", 21))
        first = store.rows("SELECT MIN(at) AS first, COUNT(*) AS n FROM touches WHERE lead_id=?", (str(lead_id),))[0]
        if first["n"] and first["n"] >= max_t:
            return _block(channel, recipient, f"Lead {lead_id} already had {first['n']} touches (max {max_t}). Mark it Dead.")
        if first["first"] and store.now() - first["first"] > window * 86400:
            return _block(channel, recipient, f"Lead {lead_id}'s {window}-day sequence window is over. Mark it Dead.")

    ttl = int(config.get("caps.ticket_ttl_minutes", 15))
    tid = "t_" + secrets.token_hex(6)
    with store.tx() as c:
        c.execute("INSERT INTO tickets(id, channel, recipient, text_hash, purpose, lead_id, approval_ref, created_at, expires_at)"
                  " VALUES (?,?,?,?,?,?,?,?,?)",
                  (tid, channel, key, text_hash(message), purpose, str(lead_id) if lead_id else None,
                   str(approval_id) if approval_id else None, store.now(), store.now() + ttl * 60))
    return {"cleared": True, "ticket": tid, "expires_in_minutes": ttl, "recipient_key": key,
            "note": "Send the exact same text now." + (" Use crm_send_whatsapp_message." if channel == "whatsapp"
                                                        else " Use send_email with this ticket.")}


def consume_ticket(channel: str, recipient: str, message: str, ticket_id: str | None = None) -> dict[str, Any]:
    """Find a live, unused ticket for this exact send and burn it. Records the send."""
    key = recipient_key(channel, recipient)
    h = text_hash(message)
    params: list[Any] = [channel, key, h, store.now()]
    sql = "SELECT * FROM tickets WHERE channel=? AND recipient=? AND text_hash=? AND used_at IS NULL AND expires_at>=?"
    if ticket_id:
        sql += " AND id=?"
        params.append(ticket_id)
    sql += " ORDER BY created_at DESC LIMIT 1"
    found = store.rows(sql, tuple(params))
    if not found:
        return {"ok": False, "reason": "No live ticket for this exact recipient and text. Call clear_send first "
                                        "(tickets expire after %s minutes and match the text exactly)."
                                        % config.get("caps.ticket_ttl_minutes", 15)}
    t = found[0]
    with store.tx() as c:
        c.execute("UPDATE tickets SET used_at=? WHERE id=?", (store.now(), t["id"]))
        c.execute("INSERT INTO sends(channel, recipient, purpose, lead_id, ticket_id, ok, at) VALUES (?,?,?,?,?,1,?)",
                  (channel, key, t["purpose"], t["lead_id"], t["id"], store.now()))
        if t["purpose"] in ("cold", "followup") and t["lead_id"]:
            c.execute("INSERT INTO touches(lead_id, channel, purpose, at) VALUES (?,?,?,?)",
                      (t["lead_id"], channel, t["purpose"], store.now()))
    return {"ok": True, "ticket": t["id"], "purpose": t["purpose"]}


def record_internal_send(recipient: str) -> None:
    with store.tx() as c:
        c.execute("INSERT INTO sends(channel, recipient, purpose, ok, at) VALUES ('whatsapp', ?, 'internal', 1, ?)",
                  (recipient_key("whatsapp", recipient), store.now()))


# ---------------------------------------------------------------- CRM SQL safety

FORBIDDEN_SQL = re.compile(r"\b(DROP|TRUNCATE|ALTER|GRANT|REVOKE|RENAME|CREATE\s+USER|SET\s+PASSWORD|LOAD\s+DATA|INTO\s+OUTFILE)\b", re.I)
PROTECTED_TABLES = {"users", "roles", "role_permissions", "permissions", "user_roles", "app_settings", "audit_logs"}


def check_sql(query: str) -> dict[str, Any]:
    q = (query or "").strip().rstrip(";").strip()
    stripped = re.sub(r"'(?:\\.|''|[^'\\])*'", "''", q)  # ignore text inside string literals
    if ";" in stripped:
        return {"ok": False, "reason": "One statement per call."}
    if FORBIDDEN_SQL.search(stripped):
        return {"ok": False, "reason": "Schema or permission changes are not allowed from agents."}
    verb = (stripped.split(None, 1)[0].upper() if stripped else "")
    if verb == "DELETE":
        return {"ok": False, "reason": "Agents never delete CRM rows. Set a status (Dead, cancelled, opted_out) instead."}
    if verb in ("UPDATE", "INSERT", "REPLACE"):
        m = re.match(r"^(?:UPDATE|INSERT\s+(?:IGNORE\s+)?INTO|REPLACE\s+INTO)\s+`?(\w+)`?", stripped, re.I)
        table = m.group(1).lower() if m else ""
        if table in PROTECTED_TABLES:
            return {"ok": False, "reason": f"Table '{table}' is admin-only."}
        if verb == "UPDATE" and not re.search(r"\bWHERE\b", stripped, re.I):
            return {"ok": False, "reason": "UPDATE without WHERE would change every row."}
    elif verb not in ("SELECT", "SHOW", "DESCRIBE", "EXPLAIN", "WITH"):
        return {"ok": False, "reason": f"Statement type '{verb}' is not allowed."}
    if verb in ("SELECT", "WITH") and re.search(r"\b(password|password_hash|remember_token|api_key|secret)\b", stripped, re.I):
        return {"ok": False, "reason": "Never read credential columns."}
    return {"ok": True, "verb": verb}
