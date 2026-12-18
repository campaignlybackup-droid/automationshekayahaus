from __future__ import annotations

import calendar
import datetime as dt
import json
from typing import Any

from mcp.server.fastmcp import FastMCP

from .. import crmsql, store

mcp = FastMCP("hh-ops", log_level="WARNING", instructions=(
    "Workflow 2 Operations Head. If it is not in the CRM with an owner, a due date and a status, it does not exist. "
    "Read team and client WhatsApp through the CRM's chat tools, create CRM tasks, confirm back 'Logged. Owner: X. Due: Y.' "
    "Never make up a deadline, owner or status. Never send a new invoice or negotiate payment."))


def _add_months(d: dt.date, months: int) -> dt.date:
    m = d.month - 1 + months
    y = d.year + m // 12
    m = m % 12 + 1
    return dt.date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def _payment_date(year: int, month: int, day: int) -> dt.date:
    return dt.date(year, month, min(day, calendar.monthrange(year, month)[1]))


@mcp.tool()
def agreement_set(client_id: str, client_name: str, start_date: str, months: int, payment_day: int,
                  deliverables: list[str] | None = None) -> dict[str, Any]:
    """Record a recurring-service agreement: start (YYYY-MM-DD), length in months, payment day of month (1-31)
    and the monthly deliverables. The payment date is the deadline for that month's work."""
    dt.date.fromisoformat(start_date)
    if not 1 <= int(payment_day) <= 31 or int(months) < 1:
        return {"ok": False, "reason": "payment_day 1-31 and months >= 1"}
    with store.tx() as c:
        c.execute("INSERT OR REPLACE INTO agreements(client_id, client_name, start_date, months, payment_day, deliverables, updated_at)"
                  " VALUES (?,?,?,?,?,?,?)", (str(client_id), client_name, start_date, int(months), int(payment_day),
                                               json.dumps(deliverables or []), store.now()))
    end = _add_months(dt.date.fromisoformat(start_date), int(months))
    return {"ok": True, "ends": end.isoformat(), "renewal_reminder": (end - dt.timedelta(days=30)).isoformat()}


@mcp.tool()
def agreement_list() -> list[dict[str, Any]]:
    """All recorded agreements with their end date."""
    out = []
    for r in store.rows("SELECT * FROM agreements ORDER BY client_name"):
        r["deliverables"] = json.loads(r["deliverables"] or "[]")
        r["ends"] = _add_months(dt.date.fromisoformat(r["start_date"]), r["months"]).isoformat()
        out.append(r)
    return out


@mcp.tool()
def reminders_due(on_date: str = "") -> dict[str, Any]:
    """Payment and renewal reminders due on a date (default today): 7, 3, 1 and 0 days before each payment date,
    and 30 days before an agreement ends. Reminders about agreed dates are automatic (purpose 'reminder')."""
    today = dt.date.fromisoformat(on_date) if on_date else dt.date.today()
    out = []
    for a in agreement_list():
        start = dt.date.fromisoformat(a["start_date"])
        end = dt.date.fromisoformat(a["ends"])
        for offset in (0, 1):
            y, m = (today.year, today.month) if offset == 0 else ((today.year + (today.month // 12)), today.month % 12 + 1)
            pay = _payment_date(y, m, a["payment_day"])
            if not (start <= pay <= end):
                continue
            days = (pay - today).days
            if days in (7, 3, 1, 0):
                out.append({"client_id": a["client_id"], "client": a["client_name"], "type": "payment_and_delivery",
                            "payment_date": pay.isoformat(), "days_before": days,
                            "deliverables": a["deliverables"]})
        if (end - today).days == 30:
            out.append({"client_id": a["client_id"], "client": a["client_name"], "type": "renewal",
                        "agreement_ends": end.isoformat(), "days_before": 30})
    return {"date": today.isoformat(), "reminders": out,
            "note": "Internal reminders go to the team; client reminders go through clear_send (purpose 'reminder')."}


@mcp.tool()
def task_reminder_plan(deadline: str) -> dict[str, Any]:
    """When to remind about a task: 24 hours before, on the day, and the morning after if overdue.
    Escalate to the team lead after one missed deadline; to Alex/Nimit only if a client deadline is at risk."""
    d = dt.datetime.fromisoformat(deadline)
    return {"remind_at": [(d - dt.timedelta(hours=24)).isoformat(timespec="minutes"),
                          d.replace(hour=9, minute=0).isoformat(timespec="minutes"),
                          (d + dt.timedelta(days=1)).replace(hour=9, minute=0).isoformat(timespec="minutes")],
            "escalate": "team lead after one miss; founder only if a client deadline is at risk"}


@mcp.tool()
def tasks_due_sql(days: int = 2) -> dict[str, Any]:
    """SQL: open CRM tasks due within N days (and overdue ones)."""
    return {"sql": crmsql.tasks_due(days)}


@mcp.tool()
def team_log_prompt(name: str) -> dict[str, Any]:
    """The 18:00 three-question log prompt for one team member (send via crm_send_whatsapp_message, internal)."""
    return {"text": f"Hi {name}, quick end-of-day log for HekayaHaus (from the HekayaHaus assistant):\n"
                    "1. Done today?\n2. Blocked on anything?\n3. Next up tomorrow?\nOne line each is fine.",
            "record_with": "crm_submit_daily_report with that person's user_id"}


@mcp.tool()
def call_sheet(client: str, shoot_date: str, location: str, call_time: str, shots: list[str],
               talent: list[str] | None = None, crew: list[str] | None = None, props: list[str] | None = None,
               calendar_items: list[str] | None = None, notes: str = "") -> dict[str, Any]:
    """Shoot brief and call sheet from the approved calendar. Physical items (equipment, crew, transport,
    permits) must also become human tasks with due dates."""
    dt.date.fromisoformat(shoot_date)
    lines = [f"# Call sheet · {client} · {shoot_date}", f"**Location:** {location}", f"**Call time:** {call_time}", ""]
    if calendar_items:
        lines += ["## Calendar items covered", *[f"- {x}" for x in calendar_items], ""]
    lines += ["## Shot list", *[f"{i}. {s}" for i, s in enumerate(shots, 1)], ""]
    for title, items in (("Talent", talent), ("Crew and roles", crew), ("Props", props)):
        if items:
            lines += [f"## {title}", *[f"- {x}" for x in items], ""]
    if notes:
        lines += ["## Notes", notes]
    human_tasks = [f"Confirm crew for {client} shoot {shoot_date}", f"Pack equipment for {client} shoot {shoot_date}",
                   f"Transport for {client} shoot {shoot_date}"]
    if props:
        human_tasks.append(f"Source props for {client} shoot {shoot_date}")
    return {"markdown": "\n".join(lines), "human_tasks_to_create": human_tasks}
