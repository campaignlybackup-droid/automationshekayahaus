from __future__ import annotations

import datetime as dt
from typing import Any

from mcp.server.fastmcp import FastMCP

from .. import approvals, config, crmsql, guard, store

mcp = FastMCP("hh-core", log_level="WARNING", instructions=(
    "HekayaHaus shared brain. Handoffs are the only way workflows talk to each other. "
    "Approvals are the 'Needs Nimit' inbox: request one, send its whatsapp_text to the founder, and act only once it "
    "is approved. Only Nimit decides (by WhatsApp reply or the local console); agents never decide approvals."))

WORKFLOWS = ["sales", "coach", "ops", "editing", "social", "visibility", "dev"]


def _ts(v: float | None) -> str | None:
    return dt.datetime.fromtimestamp(v).isoformat(timespec="minutes") if v else None


@mcp.tool()
def handoff_create(from_workflow: str, to_workflow: str, task: str, owner: str = "", due: str = "",
                   client_id: str = "") -> dict[str, Any]:
    """Drop a handoff for another workflow. due is YYYY-MM-DD. Workflows: sales, coach, ops, editing, social, visibility, dev."""
    for w in (from_workflow, to_workflow):
        if w not in WORKFLOWS:
            return {"ok": False, "reason": f"Unknown workflow '{w}'. Use one of {WORKFLOWS}."}
    if due:
        dt.date.fromisoformat(due)
    with store.tx() as c:
        cur = c.execute("INSERT INTO handoffs(from_workflow, to_workflow, task, client_id, owner, due, created_at, updated_at)"
                        " VALUES (?,?,?,?,?,?,?,?)",
                        (from_workflow, to_workflow, task, client_id or None, owner or None, due or None,
                         store.now(), store.now()))
    return {"ok": True, "handoff_id": cur.lastrowid}


@mcp.tool()
def handoff_list(to_workflow: str = "", from_workflow: str = "", status: str = "open") -> list[dict[str, Any]]:
    """List handoffs. status: open | claimed | done | blocked | all. Check your own at the start of every run."""
    sql, params = "SELECT * FROM handoffs WHERE 1=1", []
    if to_workflow:
        sql += " AND to_workflow=?"
        params.append(to_workflow)
    if from_workflow:
        sql += " AND from_workflow=?"
        params.append(from_workflow)
    if status != "all":
        sql += " AND status=?"
        params.append(status)
    rows = store.rows(sql + " ORDER BY COALESCE(due, '9999') ASC, id ASC", tuple(params))
    for r in rows:
        r["created_at"], r["updated_at"] = _ts(r["created_at"]), _ts(r["updated_at"])
    return rows


@mcp.tool()
def handoff_update(handoff_id: int, status: str, result: str = "") -> dict[str, Any]:
    """Move a handoff to claimed, done or blocked, with what was actually done (or why it is blocked)."""
    if status not in ("open", "claimed", "done", "blocked"):
        return {"ok": False, "reason": "status must be open, claimed, done or blocked"}
    if status in ("done", "blocked") and not result.strip():
        return {"ok": False, "reason": "Say what was done (or what blocks it) in result."}
    with store.tx() as c:
        n = c.execute("UPDATE handoffs SET status=?, result=COALESCE(NULLIF(?, ''), result), updated_at=? WHERE id=?",
                      (status, result, store.now(), handoff_id)).rowcount
    return {"ok": bool(n), "handoff_id": handoff_id, "status": status}


@mcp.tool()
def approval_request(kind: str, title: str, detail: str, requested_by: str = "", payload: dict | None = None) -> dict[str, Any]:
    """Ask Nimit to approve something in the approval matrix. kind: template, outreach_batch, proposal, invoice,
    ad_spend, purchase, hiring, pr_pitch, complaint_reply, out_of_scope, public_post, personal_message,
    automation_change, creative_concept, other. Put the exact text or numbers to approve in detail.
    Returns whatsapp_text to send to the founder alias."""
    try:
        return approvals.request(kind, title, detail, payload, requested_by)
    except ValueError as e:
        return {"ok": False, "reason": str(e)}


@mcp.tool()
def approval_list(status: str = "pending") -> list[dict[str, Any]]:
    """List approvals. status: pending | approved | declined | all."""
    return approvals.listing(None if status == "all" else status)


@mcp.tool()
def approval_get(approval_id: int) -> dict[str, Any]:
    """One approval with its decision and Nimit's note."""
    return approvals.get(approval_id) or {"ok": False, "reason": "not found"}


@mcp.tool()
def approval_apply_replies(messages: list[dict[str, Any]]) -> dict[str, Any]:
    """Apply decisions from WhatsApp. Pass the founder's recent messages from crm_get_whatsapp_chat_history
    (each with sender_name/sender and message/text). Only messages like 'approve 12' or 'decline 12 reason'
    from configured approvers count."""
    return approvals.apply_replies(messages)


@mcp.tool()
def dnc_add(value: str, reason: str) -> dict[str, Any]:
    """Mark a phone, email or @domain Do-Not-Contact (opt-out, complaint, asked to stop). Also set the CRM lead to Dead."""
    return guard.add_dnc(value, reason)


@mcp.tool()
def dnc_check(value: str) -> dict[str, Any]:
    """Is this phone or email on the Do-Not-Contact list?"""
    ch = "email" if "@" in value else "whatsapp"
    hit = guard.is_dnc(ch, value)
    return {"dnc": bool(hit), "entry": hit}


@mcp.tool()
def crm_log_sql(agent: str, department: str, task: str, action: str, result: str, status: str = "done",
                outcome_count: int | None = None, next_action: str = "", related_type: str = "",
                related_id: int | None = None) -> dict[str, Any]:
    """SQL that logs an action in the CRM agent_execution_log (Rule 9). Run it with crm_sql_query.
    status: done | failed | waiting_approval | blocked."""
    try:
        return {"sql": crmsql.agent_log(department=department, agent=agent, task=task, action=action, result=result,
                                        status=status, outcome_count=outcome_count, next_action=next_action or None,
                                        related_type=related_type or None, related_id=related_id)}
    except ValueError as e:
        return {"ok": False, "reason": str(e)}


@mcp.tool()
def today_numbers() -> dict[str, Any]:
    """Real numbers from this Mac for today (GST): sends by channel and purpose, blocked sends, approvals, handoffs, job runs."""
    start = guard._day_start()
    sends = store.rows("SELECT channel, purpose, COUNT(*) AS n FROM sends WHERE ok=1 AND at>=? GROUP BY channel, purpose", (start,))
    blocked = store.rows("SELECT channel, reason, COUNT(*) AS n FROM blocked WHERE at>=? GROUP BY channel, reason", (start,))
    runs = store.rows("SELECT job, exit_code FROM job_runs WHERE started_at>=?", (start,))
    return {
        "date": dt.datetime.fromtimestamp(start).date().isoformat(),
        "sends": sends,
        "email_used": guard.sends_today("email"), "email_cap": config.get("caps.email_daily_total", 60),
        "whatsapp_outbound_used": guard.sends_today("whatsapp", guard.CAPPED_WHATSAPP),
        "whatsapp_outbound_cap": config.get("caps.whatsapp_outbound_daily", 20),
        "blocked": blocked,
        "approvals_pending": len(approvals.listing("pending")),
        "approvals_decided_today": store.rows("SELECT status, COUNT(*) AS n FROM approvals WHERE decided_at>=? GROUP BY status", (start,)),
        "handoffs_open": store.rows("SELECT to_workflow, COUNT(*) AS n FROM handoffs WHERE status IN ('open','claimed') GROUP BY to_workflow"),
        "job_runs": {"total": len(runs), "failed": sum(1 for r in runs if r["exit_code"] not in (0, None))},
        "replies_logged": store.rows("SELECT classification, COUNT(*) AS n FROM replies WHERE at>=? GROUP BY classification", (start,)),
    }


@mcp.tool()
def daily_report_template(workflow: str) -> dict[str, Any]:
    """The 19:00 GST report format every workflow uses, with today's local numbers filled in."""
    nums = today_numbers()
    return {
        "format": ["Done today", "Waiting on Nimit", "Blocked", "Tomorrow's top 3", "Numbers (real only)"],
        "workflow": workflow,
        "numbers_from_this_mac": nums,
        "pending_approvals": [{"id": a["id"], "kind": a["kind"], "title": a["title"]} for a in approvals.listing("pending")],
        "open_handoffs_to_you": handoff_list(to_workflow=workflow) if workflow in WORKFLOWS else [],
        "rule": "Report what was actually sent, published, booked or built. Planning is not completion. "
                "Add CRM numbers from crm_sql_query; never estimate.",
        "submit_with": "crm_submit_daily_report (CRM) and a short WhatsApp to the founder alias.",
    }
