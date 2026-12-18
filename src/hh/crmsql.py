"""SQL for the agency-crm MySQL database, built with correct quoting.

The tool servers cannot reach the CRM directly. They return a statement; the agent runs it with
the CRM's `crm_sql_query` tool, and the PreToolUse hook checks it again before it runs.
Table and column names below match the live CRM schema (checked 2026-12-18).
"""
from __future__ import annotations

import datetime as dt
from typing import Any

_ESCAPES = {"\0": "\\0", "\n": "\\n", "\r": "\\r", "\x1a": "\\Z", "'": "\\'", '"': '\\"', "\\": "\\\\"}


def q(value: Any) -> str:
    """Quote one value as a MySQL literal."""
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return repr(value)
    if isinstance(value, (dt.date, dt.datetime)):
        value = value.isoformat(sep=" ") if isinstance(value, dt.datetime) else value.isoformat()
    s = str(value)
    return "'" + "".join(_ESCAPES.get(ch, ch) for ch in s) + "'"


def _int(v: Any, name: str) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a whole number, got {v!r}")


def insert(table: str, row: dict[str, Any]) -> str:
    cols = [k for k, v in row.items() if v is not None]
    return (f"INSERT INTO {table} (" + ", ".join(cols) + ") VALUES ("
            + ", ".join(q(row[c]) for c in cols) + ")")


# ------------------------------------------------------------------ outreach_queue

OUTREACH_STATUSES = ("pending_approval", "approved", "rejected", "sent", "replied", "meeting_booked",
                     "opted_out", "no_response")


def outreach_insert(*, lead_id: int, channel: str, recipient: str, message: str, sequence_step: int,
                    desk: str = "Maya · new leads", signal_summary: str = "", score: int | None = None,
                    status: str = "pending_approval", next_followup_date: str | None = None,
                    agent: str = "Maya (research)") -> str:
    if status not in OUTREACH_STATUSES:
        raise ValueError(f"status must be one of {OUTREACH_STATUSES}")
    return insert("outreach_queue", {
        "lead_id": _int(lead_id, "lead_id"), "channel": channel[:20], "desk": desk[:40],
        "recipient": recipient[:190], "message": message, "signal_summary": (signal_summary or "")[:500],
        "score": score, "sequence_step": _int(sequence_step, "sequence_step"), "status": status,
        "next_followup_date": next_followup_date, "created_by_agent": agent[:60],
        "created_at": dt.datetime.now().replace(microsecond=0), "updated_at": dt.datetime.now().replace(microsecond=0),
    })


def outreach_mark(queue_id: int, status: str, next_followup_date: str | None = None) -> str:
    if status not in OUTREACH_STATUSES:
        raise ValueError(f"status must be one of {OUTREACH_STATUSES}")
    sets = [f"status = {q(status)}", "updated_at = NOW()"]
    if status == "sent":
        sets.append("sent_at = NOW()")
    if next_followup_date:
        sets.append(f"next_followup_date = {q(next_followup_date)}")
    return f"UPDATE outreach_queue SET {', '.join(sets)} WHERE id = {_int(queue_id, 'queue_id')}"


# ------------------------------------------------------------------ agent_execution_log (Rule 9)

LOG_STATUSES = ("done", "failed", "waiting_approval", "blocked")


def agent_log(*, department: str, agent: str, task: str, action: str, result: str, status: str = "done",
              outcome_count: int | None = None, next_action: str | None = None,
              related_type: str | None = None, related_id: int | None = None,
              time_spent_sec: int | None = None) -> str:
    if status not in LOG_STATUSES:
        raise ValueError(f"status must be one of {LOG_STATUSES}")
    return insert("agent_execution_log", {
        "created_at": dt.datetime.now().replace(microsecond=0), "department": department[:40], "agent": agent[:60],
        "level": "junior", "task_identified": task[:500], "action_taken": action, "result": result,
        "outcome_count": outcome_count, "time_spent_sec": time_spent_sec, "next_action": (next_action or None),
        "status": status, "related_type": related_type, "related_id": related_id,
    })


# ------------------------------------------------------------------ lead stage changes

# Folders have their own status lists (Sheets 1-7 use 'lost'; the global list uses 'dead').
STAGE_SLUGS = {
    "new": ["new-leads"],
    "contacted": ["contacted", "cold-lead"],
    "replied": ["in-discussion", "warm-lead"],
    "follow_up": ["follow-up"],
    "meeting": ["meeting-scheduled", "call-scheduled", "meet"],
    "almost_closed": ["almost-closed"],
    "won": ["closed"],
    "dead": ["lost", "dead"],
    "nurture": ["long-nurture", "follow-up"],
}


def lead_status_lookup(lead_id: int, stage: str) -> str:
    """SELECT that returns the right status_id for this lead's folder (folder list first, then global)."""
    if stage not in STAGE_SLUGS:
        raise ValueError(f"stage must be one of {sorted(STAGE_SLUGS)}")
    lid = _int(lead_id, "lead_id")
    slugs = STAGE_SLUGS[stage]
    slug_list = ", ".join(q(s) for s in slugs)
    return (
        "SELECT s.id FROM lead_statuses s "
        f"JOIN (SELECT folder_id FROM leads WHERE id = {lid}) l "
        "ON (s.folder_id = l.folder_id OR s.folder_id IS NULL) "
        f"WHERE s.slug IN ({slug_list}) "
        f"ORDER BY (s.folder_id IS NULL), FIELD(s.slug, {slug_list}) LIMIT 1"
    )


def lead_set_stage(lead_id: int, stage: str, next_step: str | None = None, followup_date: str | None = None,
                   note: str | None = None) -> str:
    lid = _int(lead_id, "lead_id")
    # The lookup sits in a derived table with LIMIT, so MySQL materialises it (avoids error 1093).
    sets = [f"status_id = (SELECT id FROM ({lead_status_lookup(lid, stage)}) pick)"]
    if next_step:
        sets.append(f"next_step = {q(next_step[:255])}")
    if followup_date:
        sets.append(f"next_followup_date = {q(followup_date)}")
    if note:
        sets.append(f"notes = CONCAT(COALESCE(notes, ''), {q(chr(10) + note)})")
    sets.append("updated_at = NOW()")
    return f"UPDATE leads SET {', '.join(sets)} WHERE id = {lid}"


# ------------------------------------------------------------------ reads used by the coach and ops

def outreach_stats(days: int = 7) -> str:
    d = _int(days, "days")
    return (
        "SELECT channel, desk, sequence_step, COUNT(*) AS total, "
        "SUM(status IN ('sent','replied','meeting_booked','no_response','opted_out')) AS sent, "
        "SUM(status IN ('replied','meeting_booked')) AS replies, SUM(status = 'meeting_booked') AS meetings, "
        "SUM(status = 'opted_out') AS opted_out "
        f"FROM outreach_queue WHERE created_at >= NOW() - INTERVAL {d} DAY "
        "GROUP BY channel, desk, sequence_step ORDER BY channel, desk, sequence_step"
    )


def stuck_leads(days: int = 7, limit: int = 50) -> str:
    d, n = _int(days, "days"), _int(limit, "limit")
    return (
        "SELECT l.id, l.name, l.company, s.name AS status, l.next_step, l.next_followup_date, l.updated_at "
        "FROM leads l JOIN lead_statuses s ON s.id = l.status_id "
        f"WHERE l.deleted_at IS NULL AND s.is_won = 0 AND s.is_lost = 0 AND l.updated_at < NOW() - INTERVAL {d} DAY "
        "AND s.slug NOT IN ('new-leads','dead','lost','closed') "
        f"ORDER BY l.updated_at ASC LIMIT {n}"
    )


def tasks_due(days: int = 2) -> str:
    d = _int(days, "days")
    return (
        "SELECT t.id, t.task_code, t.title, t.assigned_user_id, t.client_id, t.priority, t.status, t.deadline "
        "FROM tasks t WHERE t.deleted_at IS NULL AND t.status NOT IN ('completed','cancelled') "
        f"AND t.deadline IS NOT NULL AND t.deadline < NOW() + INTERVAL {d} DAY ORDER BY t.deadline ASC"
    )


def content_calendar_insert(*, client_id: int, post_date: str, title: str, content: str, content_type: str,
                            created_by: int, status: str = "pending_approval", assigned_to: int | None = None,
                            drive_link: str | None = None) -> str:
    if status not in ("draft", "pending_approval", "scheduled", "published"):
        raise ValueError("status must be draft, pending_approval, scheduled or published")
    dt.date.fromisoformat(post_date)
    now = dt.datetime.now().replace(microsecond=0)
    return insert("content_calendar", {
        "client_id": _int(client_id, "client_id"), "post_date": post_date, "title": title[:255], "content": content,
        "status": status, "assigned_to": assigned_to, "created_by": _int(created_by, "created_by"),
        "content_type": content_type[:50], "drive_link": drive_link, "created_at": now, "updated_at": now,
    })


FOOTAGE_STATUSES = ("raw_waiting", "editing", "qc", "edited", "posted", "missing_info")


def footage_upsert(*, client: str, shoot: str, status: str, client_id: int | None = None, raw_files: int | None = None,
                   edited_files: int | None = None, drive_url: str | None = None, notes: str | None = None,
                   footage_id: int | None = None) -> str:
    if status not in FOOTAGE_STATUSES:
        raise ValueError(f"status must be one of {FOOTAGE_STATUSES}")
    if footage_id:
        sets = [f"status = {q(status)}", "updated_at = NOW()"]
        for col, val in (("raw_files", raw_files), ("edited_files", edited_files), ("drive_url", drive_url),
                         ("notes", notes)):
            if val is not None:
                sets.append(f"{col} = {q(val)}")
        return f"UPDATE footage_register SET {', '.join(sets)} WHERE id = {_int(footage_id, 'footage_id')}"
    return insert("footage_register", {
        "client": client[:120], "client_id": client_id, "shoot": shoot[:120], "raw_files": raw_files,
        "edited_files": edited_files, "drive_url": drive_url, "uploaded": dt.date.today(), "status": status,
        "notes": (notes or None), "updated_at": dt.datetime.now().replace(microsecond=0),
    })
