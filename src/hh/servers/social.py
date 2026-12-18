from __future__ import annotations

import datetime as dt
from typing import Any

from mcp.server.fastmcp import FastMCP

from .. import approvals, config, crmsql, rules, store

mcp = FastMCP("hh-social", log_level="WARNING", instructions=(
    "Workflow 4 Social Media and Paid. Nothing posts without approval (Nimit for company and personal accounts, "
    "the client for theirs). No fake engagement, bought followers or bots. Ad spend never starts without an approved "
    "budget, and every campaign has a written stop rule."))


@mcp.tool()
def route_personal_post(content: str, kinds: list[str] | None = None) -> dict[str, Any]:
    """Which account gets it: crew, explanations, work and BTS -> @nimitthawranii; funny and everything else ->
    @lifeofnimit; camera BTS can also go to @hekayahaus. Anything in Nimit's name needs his approval of the exact text."""
    return rules.route_personal_post(content, kinds)


@mcp.tool()
def lint_caption(text: str, platform: str = "instagram") -> dict[str, Any]:
    """Caption check: banned stock-AI phrasing, emoji walls, hashtag overload. Read it aloud before queueing."""
    return rules.lint_copy(text, platform=platform)


@mcp.tool()
def cadence_check(account: str, planned_posts_this_week: int) -> dict[str, Any]:
    """Is the week's plan inside the agreed cadence? hekayahaus 1-3 posts, hekayacrew 5-20."""
    cad = config.get("social.cadence", {})
    key = account.lower().lstrip("@")
    if key not in cad:
        return {"ok": True, "note": f"No cadence set for {account}."}
    lo, hi = cad[key]
    ok = lo <= planned_posts_this_week <= hi
    return {"ok": ok, "range": [lo, hi], "planned": planned_posts_this_week,
            "note": "Within cadence." if ok else f"Plan {lo}-{hi} posts this week."}


@mcp.tool()
def calendar_item_sql(client_id: int, post_date: str, title: str, content: str, content_type: str,
                      status: str = "pending_approval", assigned_to: int | None = None, drive_link: str = "") -> dict[str, Any]:
    """INSERT for the CRM content_calendar. content holds platform, pillar, hook, caption draft and edit owner.
    Status starts pending_approval; only approved items move to scheduled."""
    lint = rules.lint_copy(content)
    if not lint["ok"]:
        return {"ok": False, "reason": " ".join(lint["issues"])}
    try:
        return {"ok": True, "sql": crmsql.content_calendar_insert(
            client_id=client_id, post_date=post_date, title=title, content=content, content_type=content_type,
            created_by=int(config.get("crm.agent_user_id", 1)), status=status, assigned_to=assigned_to,
            drive_link=drive_link or None)}
    except ValueError as e:
        return {"ok": False, "reason": str(e)}


@mcp.tool()
def campaign_create(client: str, name: str, platform: str, goal: str, daily_budget_aed: float, max_cpl_aed: float,
                    max_frequency: float = 3.0, min_leads_after_aed: float = 0.0) -> dict[str, Any]:
    """Draft a paid campaign with its written stop rule. goal: all_leads, funnel, qualified_leads, appointments.
    Pause if cost per lead > max_cpl_aed, frequency > max_frequency, or zero leads after min_leads_after_aed spent.
    It stays a draft until campaign_activate with an approved ad_spend approval."""
    if goal not in ("all_leads", "funnel", "qualified_leads", "appointments"):
        return {"ok": False, "reason": "goal: all_leads, funnel, qualified_leads or appointments"}
    if daily_budget_aed <= 0 or max_cpl_aed <= 0:
        return {"ok": False, "reason": "Budget and max cost per lead must be above zero."}
    min_spend = min_leads_after_aed or round(max_cpl_aed * 2, 2)
    with store.tx() as c:
        cur = c.execute("INSERT INTO campaigns(client, name, platform, goal, daily_budget_aed, max_cpl_aed, max_frequency,"
                        " min_leads_after_aed, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (client, name, platform, goal, daily_budget_aed, max_cpl_aed, max_frequency, min_spend,
                         store.now(), store.now()))
    return {"ok": True, "campaign_id": cur.lastrowid, "status": "draft",
            "stop_rule": f"Pause if CPL > AED {max_cpl_aed}, frequency > {max_frequency}, or 0 leads after AED {min_spend}.",
            "next": "approval_request(kind='ad_spend') with concept, audience, budget and stop rule; then campaign_activate."}


@mcp.tool()
def campaign_activate(campaign_id: int, approval_id: int) -> dict[str, Any]:
    """Mark a campaign approved to run. Needs an approved ad_spend approval. Launch it in the ad platform afterwards."""
    a = approvals.get(approval_id)
    if not a or a["status"] != "approved" or a["kind"] != "ad_spend":
        return {"ok": False, "reason": f"Approval #{approval_id} is not an approved ad_spend approval."}
    with store.tx() as c:
        n = c.execute("UPDATE campaigns SET status='approved', approval_id=?, updated_at=? WHERE id=?",
                      (approval_id, store.now(), campaign_id)).rowcount
    return {"ok": bool(n), "status": "approved"}


@mcp.tool()
def campaign_check(campaign_id: int, spend_aed: float, leads: int, frequency: float = 0.0) -> dict[str, Any]:
    """Daily stop-rule check with real numbers from the ad platform. Returns pause=True when a rule breaks:
    pause it in the platform, then tell Nimit."""
    r = store.rows("SELECT * FROM campaigns WHERE id=?", (campaign_id,))
    if not r:
        return {"ok": False, "reason": "No such campaign."}
    cpn = r[0]
    reasons = []
    cpl = spend_aed / leads if leads else None
    if cpl is not None and cpl > cpn["max_cpl_aed"]:
        reasons.append(f"CPL AED {cpl:.2f} > {cpn['max_cpl_aed']}")
    if frequency and frequency > cpn["max_frequency"]:
        reasons.append(f"Frequency {frequency} > {cpn['max_frequency']}")
    if leads == 0 and spend_aed >= cpn["min_leads_after_aed"]:
        reasons.append(f"0 leads after AED {spend_aed:.2f}")
    if spend_aed > cpn["daily_budget_aed"] * 1.2 and cpn["status"] == "approved":
        reasons.append(f"Spend AED {spend_aed:.2f} is over the approved daily budget {cpn['daily_budget_aed']}")
    if cpn["status"] != "approved":
        reasons.append("Campaign is not approved: it should not be running.")
    if reasons:
        with store.tx() as c:
            c.execute("UPDATE campaigns SET status='paused', updated_at=? WHERE id=?", (store.now(), campaign_id))
    return {"campaign": cpn["name"], "cpl_aed": round(cpl, 2) if cpl else None, "pause": bool(reasons), "reasons": reasons,
            "checked_at": dt.datetime.now().isoformat(timespec="minutes")}


@mcp.tool()
def campaign_list(status: str = "") -> list[dict[str, Any]]:
    """Campaigns and their stop rules. status: draft, approved, paused (empty = all)."""
    if status:
        return store.rows("SELECT * FROM campaigns WHERE status=? ORDER BY id DESC", (status,))
    return store.rows("SELECT * FROM campaigns ORDER BY id DESC")
