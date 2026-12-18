from __future__ import annotations

import datetime as dt
import math
from typing import Any

from mcp.server.fastmcp import FastMCP

from .. import approvals, crmsql, store

mcp = FastMCP("hh-coach", log_level="WARNING", instructions=(
    "Workflow 1B Sales Coach. Measure, never guess: no winner below 100 sends (email/WhatsApp) or 30 calls per "
    "variant. One variable per test. Honest persuasion only: no fake scarcity, false urgency or invented proof."))

MIN_SAMPLE = {"email": 100, "whatsapp": 100, "call": 30}


def _p_value(a_n: int, a_k: int, b_n: int, b_k: int) -> float | None:
    if min(a_n, b_n) == 0:
        return None
    p = (a_k + b_k) / (a_n + b_n)
    se = math.sqrt(p * (1 - p) * (1 / a_n + 1 / b_n))
    if se == 0:
        return 1.0
    z = abs(a_k / a_n - b_k / b_n) / se
    return math.erfc(z / math.sqrt(2))


@mcp.tool()
def winner_check(kind: str, a_sends: int, a_successes: int, b_sends: int, b_successes: int) -> dict[str, Any]:
    """Can we call a winner? kind: email | whatsapp | call. Successes = replies (or meetings for calls).
    Applies the sample-size gate, then a two-proportion z-test (p < 0.05)."""
    need = MIN_SAMPLE.get(kind)
    if need is None:
        return {"ok": False, "reason": "kind must be email, whatsapp or call"}
    if a_successes > a_sends or b_successes > b_sends:
        return {"ok": False, "reason": "successes cannot exceed sends"}
    ra = a_successes / a_sends if a_sends else 0.0
    rb = b_successes / b_sends if b_sends else 0.0
    out = {"rate_a": round(ra, 4), "rate_b": round(rb, 4), "min_sample_per_variant": need}
    if min(a_sends, b_sends) < need:
        return {**out, "verdict": "too early", "reason": f"Each variant needs {need}; have {a_sends} and {b_sends}."}
    p = _p_value(a_sends, a_successes, b_sends, b_successes)
    if p is not None and p < 0.05:
        return {**out, "verdict": "A wins" if ra > rb else "B wins", "p_value": round(p, 4)}
    return {**out, "verdict": "no clear difference", "p_value": round(p, 4) if p is not None else None,
            "reason": "Keep running to the stop rule or call it a tie."}


@mcp.tool()
def test_create(hypothesis: str, variable: str, variant_a: str, variant_b: str, stop_rule: str,
                start_date: str = "", approval_id: int | None = None) -> dict[str, Any]:
    """Write a test into the playbook register: one variable (hook, offer, subject_line, channel, send_time,
    opener, cta, segment). Offer tests change pricing or claims and need approval_id of an approved approval."""
    allowed = {"hook", "offer", "subject_line", "channel", "send_time", "opener", "cta", "segment"}
    if variable not in allowed:
        return {"ok": False, "reason": f"One variable at a time: {sorted(allowed)}"}
    if variable == "offer":
        a = approvals.get(approval_id) if approval_id else None
        if not a or a["status"] != "approved":
            return {"ok": False, "reason": "Offer tests change pricing or claims: request approval (kind 'template') "
                                           "and pass the approved approval_id."}
    start = start_date or dt.date.today().isoformat()
    with store.tx() as c:
        cur = c.execute("INSERT INTO tests(hypothesis, variable, variant_a, variant_b, start_date, stop_rule) VALUES (?,?,?,?,?,?)",
                        (hypothesis, variable, variant_a, variant_b, start, stop_rule))
    return {"ok": True, "test_id": cur.lastrowid}


@mcp.tool()
def test_list(status: str = "running") -> list[dict[str, Any]]:
    """Tests in the register. status: running | closed | all."""
    if status == "all":
        return store.rows("SELECT * FROM tests ORDER BY id DESC")
    return store.rows("SELECT * FROM tests WHERE status=? ORDER BY id DESC", (status,))


@mcp.tool()
def test_close(test_id: int, result: str) -> dict[str, Any]:
    """Close a test with its measured result (numbers and the winner_check verdict)."""
    with store.tx() as c:
        n = c.execute("UPDATE tests SET status='closed', result=? WHERE id=?", (result, test_id)).rowcount
    return {"ok": bool(n)}


@mcp.tool()
def objection_card_add(objection: str, reply: str, question: str, source: str) -> dict[str, Any]:
    """Add an objection card from a REAL reply (source = where it came from). Cards start unapproved;
    request approval (kind 'template') and pass the approval id to objection_card_approve."""
    with store.tx() as c:
        cur = c.execute("INSERT INTO objection_cards(objection, reply, question, source, created_at) VALUES (?,?,?,?,?)",
                        (objection, reply, question, source, store.now()))
    return {"ok": True, "card_id": cur.lastrowid, "approved": False}


@mcp.tool()
def objection_card_approve(card_id: int, approval_id: int) -> dict[str, Any]:
    """Mark a card usable once Nimit approved it (approval must be status approved)."""
    a = approvals.get(approval_id)
    if not a or a["status"] != "approved":
        return {"ok": False, "reason": f"Approval #{approval_id} is not approved."}
    with store.tx() as c:
        n = c.execute("UPDATE objection_cards SET approved=1 WHERE id=?", (card_id,)).rowcount
    return {"ok": bool(n)}


@mcp.tool()
def objection_cards(approved_only: bool = True) -> list[dict[str, Any]]:
    """The objection library. Replies to objections may only use approved cards."""
    if approved_only:
        return store.rows("SELECT * FROM objection_cards WHERE approved=1 ORDER BY id")
    return store.rows("SELECT * FROM objection_cards ORDER BY id")


@mcp.tool()
def weekly_stats_sql(days: int = 7) -> dict[str, Any]:
    """SQL: outreach by channel, desk and step with sends, replies, meetings and opt-outs (CRM outreach_queue)."""
    return {"sql": crmsql.outreach_stats(days)}


@mcp.tool()
def stuck_deals_sql(days: int = 7) -> dict[str, Any]:
    """SQL: open leads not updated for N days (pipeline doctor). Diagnose each: no next step, wrong contact,
    price concern or timing, and give one suggested action."""
    return {"sql": crmsql.stuck_leads(days)}
