from __future__ import annotations

import datetime as dt
import json
from typing import Any

from mcp.server.fastmcp import FastMCP

from .. import config, crmsql, guard, mailer, rules, store

mcp = FastMCP("hh-sales", log_level="WARNING", instructions=(
    "Workflow 1A Lead Engine. Verify before contact (verify_lead), grade A/B/C, contact only A and B. "
    "Every outside WhatsApp or email needs clear_send first: it enforces landline, Do-Not-Contact, caps, "
    "the four-touch sequence, AI disclosure and banned phrasing. DMs and LinkedIn are human tasks, never sent by agents. "
    "CRM writes: these tools return SQL; run it with the CRM's crm_sql_query."))


@mcp.tool()
def check_phone(phone: str) -> dict[str, Any]:
    """Normalise a phone number and say if it may be contacted (UAE landlines never; allowed mobile prefixes only)."""
    return rules.classify_phone(phone)


@mcp.tool()
def check_email(email: str, check_mx: bool = True) -> dict[str, Any]:
    """Email syntax and MX record, plus free-mail and role-address flags. Mailbox existence is not verifiable."""
    return rules.check_email(email, check_mx=check_mx)


@mcp.tool()
def check_website(url: str) -> dict[str, Any]:
    """Does the business website load?"""
    return rules.check_website(url)


@mcp.tool()
def verify_lead(lead_id: str = "", business_name: str = "", business_listing_url: str = "", website: str = "",
                email: str = "", phone: str = "", decision_maker: str = "", decision_maker_role: str = "",
                last_social_post_date: str = "", evidence: str = "") -> dict[str, Any]:
    """Run the Master Brief verification and grade the lead A, B or C.
    business_listing_url: Google Maps / 2GIS / public listing proving the business exists.
    last_social_post_date: YYYY-MM-DD of the latest post you saw. Only A and B may be contacted.
    Returns the grade, evidence and the text to write into the CRM lead notes."""
    em = rules.check_email(email) if email else {"valid": False, "reason": "no email"}
    ph = rules.classify_phone(phone) if phone else {"kind": "none", "contactable": False, "reason": "no phone"}
    web = rules.check_website(website) if website else {"reachable": False, "reason": "no website"}
    exists = bool(business_listing_url) or bool(web.get("reachable"))
    g = rules.grade_lead(business_exists=exists, email_valid=bool(em.get("valid")),
                         phone_mobile=ph.get("kind") == "mobile",
                         decision_maker_named=bool(decision_maker.strip() and decision_maker_role.strip()),
                         last_social_post=last_social_post_date or None)
    if guard.is_dnc("email", email) if email else False:
        g.update(grade="C", contact_allowed=False, dnc=True)
    if phone and guard.is_dnc("whatsapp", phone):
        g.update(grade="C", contact_allowed=False, dnc=True)
    note = (f"[Verified {dt.date.today().isoformat()}] Grade {g['grade']} ({g['passed']}/5). "
            f"Exists: {'listing ' + business_listing_url if business_listing_url else ('website loads' if web.get('reachable') else 'NOT proven')}. "
            f"Email: {email or '-'} ({em.get('reason')}). Phone: {ph.get('e164') or phone or '-'} ({ph.get('kind')}). "
            f"Decision-maker: {decision_maker or '-'} {('(' + decision_maker_role + ')') if decision_maker_role else ''}. "
            f"Last post: {last_social_post_date or 'unknown'}. {evidence}".strip())
    if lead_id:
        with store.tx() as c:
            c.execute("INSERT OR REPLACE INTO lead_checks(lead_id, grade, checks, at) VALUES (?,?,?,?)",
                      (str(lead_id), g["grade"], json.dumps({**g["checks"], "phone_e164": ph.get("e164")}), store.now()))
    return {**g, "email": em, "phone": ph, "website": web, "crm_note": note,
            "next": "Write crm_note into the lead (crm_update_lead notes). Grade C: do not contact; move on."}


@mcp.tool()
def lint_copy(text: str, platform: str = "") -> dict[str, Any]:
    """Check outreach or caption copy for banned stock-AI phrasing, emoji walls and hashtag overload."""
    return rules.lint_copy(text, platform=platform or None)


@mcp.tool()
def plan_sequence(start_date: str = "", has_email: bool = True, has_mobile: bool = True) -> dict[str, Any]:
    """The four-touch, 21-day sequence with real dates. Days: 0 email, 2 WhatsApp template or call task,
    4 human DM task, 7 value piece, 12 close-the-loop. Only four touches are sent; then Dead ('no reply after sequence')."""
    start = dt.date.fromisoformat(start_date) if start_date else dt.date.today()
    max_t = int(config.get("sequence.max_touches", 4))
    plan = []
    for step in config.get("sequence.steps", []):
        ch = step["channel"]
        if ch == "email" and not has_email:
            continue
        if ch == "whatsapp_or_call" and not has_mobile:
            continue
        if ch == "dm_human" and has_email and has_mobile:
            continue  # DM step only when a channel is missing
        plan.append({"day": step["day"], "date": (start + dt.timedelta(days=step["day"])).isoformat(),
                     "channel": ch, "kind": step["kind"],
                     "who": "human (task with ready-to-paste text)" if ch in ("dm_human",) else "agent via clear_send"})
    plan = plan[:max_t]
    return {"touches": plan, "max_touches": max_t, "window_days": config.get("sequence.window_days", 21),
            "after": "Mark Dead with reason 'no reply after sequence'."}


@mcp.tool()
def clear_send(channel: str, recipient: str, message: str, purpose: str, lead_id: str = "",
               approval_id: int | None = None) -> dict[str, Any]:
    """Clear ONE outside message before sending it. channel: whatsapp | email.
    purpose: inbound_reply (they messaged first), cold, followup, reminder (agreed deliverable/payment date),
    approved_message, visibility. cold/followup/approved_message/visibility need approval_id of an APPROVED
    approval (e.g. the approved template). Returns a ticket valid 15 minutes for this exact text.
    WhatsApp: then call crm_send_whatsapp_message with the same recipient and text. Email: call send_email."""
    return guard.clear_send(channel, recipient, message, purpose, lead_id or None, approval_id)


@mcp.tool()
def send_email(ticket: str, to: str, subject: str, body: str) -> dict[str, Any]:
    """Send one email through the existing mailbox. Needs a ticket from clear_send for this exact body."""
    r = guard.consume_ticket("email", to, body, ticket_id=ticket)
    if not r["ok"]:
        return {"sent": False, "reason": r["reason"]}
    try:
        res = mailer.send(to, subject, body)
    except Exception as exc:
        with store.tx() as c:
            c.execute("UPDATE sends SET ok=0, detail=? WHERE ticket_id=?", (f"{type(exc).__name__}: {exc}"[:300], ticket))
        return {"sent": False, "reason": f"Mail error: {exc}"}
    return res


@mcp.tool()
def fetch_email_replies(since_days: int = 2) -> dict[str, Any]:
    """Read recent inbox messages (read-only) so replies can be classified."""
    try:
        return {"messages": mailer.fetch_replies(since_days)}
    except Exception as exc:
        return {"messages": [], "error": str(exc)}


REPLY_ACTIONS = {
    "interested": ("replied", "Offer 3 slots from Google Calendar; book on confirmation; build the meeting pack."),
    "wants_info": ("replied", "Send the one-page brief from the Sales Doc Builder. A proposal needs approval first."),
    "not_now": ("nurture", "Thank them; set next_followup_date about 60 days out. No more sequence touches."),
    "objection": ("replied", "Pass to the coach for a suggested reply; send only if it uses an approved objection card."),
    "wrong_person": ("replied", "Ask politely who handles marketing; update the decision-maker."),
    "unsubscribe": ("dead", "Do-Not-Contact now (done by this tool). Never contact again."),
    "meeting_booked": ("meeting", "Build the meeting pack, store in Drive, link in CRM, notify the closer."),
    "other": ("replied", "Read it yourself and decide; log the reason."),
}


@mcp.tool()
def record_reply(classification: str, lead_id: str = "", recipient: str = "", channel: str = "whatsapp",
                 note: str = "", outreach_queue_id: int | None = None) -> dict[str, Any]:
    """Log a classified reply and get the next action plus CRM SQL. classification: interested, wants_info,
    not_now, objection, wrong_person, unsubscribe, meeting_booked, other. unsubscribe adds Do-Not-Contact at once."""
    if classification not in REPLY_ACTIONS:
        return {"ok": False, "reason": f"Use one of {list(REPLY_ACTIONS)}"}
    stage, action = REPLY_ACTIONS[classification]
    with store.tx() as c:
        c.execute("INSERT INTO replies(lead_id, channel, classification, note, at) VALUES (?,?,?,?,?)",
                  (lead_id or None, channel, classification, note, store.now()))
    out: dict[str, Any] = {"ok": True, "next_action": action, "sql": []}
    if classification == "unsubscribe":
        if recipient:
            out["dnc"] = guard.add_dnc(recipient, "asked to stop")
        out["also"] = "Mark the CRM lead Do-Not-Contact in notes."
    if lead_id and str(lead_id).isdigit():
        out["sql"].append(crmsql.lead_set_stage(int(lead_id), stage, note=f"[{dt.date.today()}] Reply: {classification}. {note}".strip()))
    if outreach_queue_id:
        q_status = {"unsubscribe": "opted_out", "meeting_booked": "meeting_booked"}.get(classification, "replied")
        out["sql"].append(crmsql.outreach_mark(outreach_queue_id, q_status))
    return out


@mcp.tool()
def outreach_queue_sql(lead_id: int, channel: str, recipient: str, message: str, sequence_step: int,
                       desk: str = "Maya · new leads", signal_summary: str = "", score: int | None = None,
                       status: str = "pending_approval", next_followup_date: str = "") -> dict[str, Any]:
    """INSERT for the CRM outreach_queue (the founder console reviews pending_approval rows).
    Lint runs first: copy with banned phrasing is refused."""
    lint = rules.lint_copy(message)
    if not lint["ok"]:
        return {"ok": False, "reason": " ".join(lint["issues"])}
    if channel == "whatsapp":
        ph = rules.classify_phone(recipient)
        if not ph["contactable"]:
            return {"ok": False, "reason": ph["reason"]}
    if guard.is_dnc("email" if "@" in recipient else "whatsapp", recipient):
        return {"ok": False, "reason": "Do-Not-Contact."}
    try:
        return {"ok": True, "sql": crmsql.outreach_insert(lead_id=lead_id, channel=channel, recipient=recipient,
                                                          message=message, sequence_step=sequence_step, desk=desk,
                                                          signal_summary=signal_summary, score=score, status=status,
                                                          next_followup_date=next_followup_date or None)}
    except ValueError as e:
        return {"ok": False, "reason": str(e)}


@mcp.tool()
def outreach_mark_sql(queue_id: int, status: str, next_followup_date: str = "") -> dict[str, Any]:
    """UPDATE an outreach_queue row: sent, replied, meeting_booked, opted_out, no_response, rejected."""
    try:
        return {"sql": crmsql.outreach_mark(queue_id, status, next_followup_date or None)}
    except ValueError as e:
        return {"ok": False, "reason": str(e)}


@mcp.tool()
def lead_stage_sql(lead_id: int, stage: str, next_step: str = "", followup_date: str = "", note: str = "") -> dict[str, Any]:
    """UPDATE a CRM lead to a pipeline stage, picking the right status for its folder.
    stage: new, contacted, replied, follow_up, meeting, almost_closed, won, dead, nurture."""
    try:
        return {"sql": crmsql.lead_set_stage(lead_id, stage, next_step or None, followup_date or None, note or None)}
    except ValueError as e:
        return {"ok": False, "reason": str(e)}


@mcp.tool()
def call_list(leads: list[dict[str, Any]], size: int = 40) -> dict[str, Any]:
    """Build the Dubai call team's morning list. Pass leads with id, name, company, phone, grade (A/B/C) and
    optional score. Drops landlines, invalid numbers, C grades and Do-Not-Contact; A first, then score."""
    keep, dropped = [], []
    for ld in leads:
        ph = rules.classify_phone(str(ld.get("phone", "")))
        why = None
        if str(ld.get("grade", "")).upper() not in ("A", "B"):
            why = "grade C or ungraded"
        elif ph["kind"] != "mobile":
            why = ph["reason"]
        elif guard.is_dnc("whatsapp", str(ld.get("phone", ""))):
            why = "Do-Not-Contact"
        if why:
            dropped.append({"id": ld.get("id"), "why": why})
        else:
            keep.append({**ld, "phone": ph["e164"]})
    keep.sort(key=lambda x: (str(x.get("grade", "B")).upper() != "A", -(x.get("score") or 0)))
    return {"call_list": keep[:size], "dropped": dropped,
            "rule": "Log every call outcome in the CRM within 15 minutes."}
