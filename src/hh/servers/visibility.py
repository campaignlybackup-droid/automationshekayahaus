from __future__ import annotations

import re
from typing import Any

from mcp.server.fastmcp import FastMCP

from .. import approvals, config, rules, store

mcp = FastMCP("hh-visibility", log_level="WARNING", instructions=(
    "Workflow 5 Company Visibility. Keep HekayaHaus facts identical everywhere. Never invent a press feature, award, "
    "client, testimonial or review; never buy reviews, followers or backlinks. Every pitch and every post in Nimit's "
    "name needs his approval of the exact text."))


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


@mcp.tool()
def facts() -> dict[str, Any]:
    """The canonical business facts (config [company]) that every listing must match."""
    keys = ("name", "services", "address", "phone", "website", "email")
    return {k: config.get(f"company.{k}") for k in keys}


@mcp.tool()
def nap_check(listings: list[dict[str, Any]]) -> dict[str, Any]:
    """Compare listings (each: source, name, phone, address, website) against the canonical facts.
    Returns every mismatch so it can be fixed at the source."""
    canon = facts()
    issues = []
    for ls in listings:
        src = ls.get("source", "?")
        for field in ("name", "address", "website"):
            want, got = canon.get(field), ls.get(field)
            if want and got and _norm(str(want).replace("https://", "").replace("www.", "")) != _norm(str(got).replace("https://", "").replace("www.", "")):
                issues.append({"source": src, "field": field, "listing": got, "canonical": want})
        if canon.get("phone") and ls.get("phone") and rules.phone_key(str(ls["phone"])) != rules.phone_key(str(canon["phone"])):
            issues.append({"source": src, "field": "phone", "listing": ls["phone"], "canonical": canon["phone"]})
    missing = [k for k, v in canon.items() if not v]
    return {"consistent": not issues, "issues": issues,
            "canonical_missing": missing, "note": "Fill [company] in config/hh.toml first." if missing else ""}


@mcp.tool()
def pitch_add(outlet: str, angle: str, evidence: str, contact: str = "") -> dict[str, Any]:
    """Log a press, award or podcast pitch idea. evidence must name the real work it rests on (project, date,
    approved numbers). It stays a draft until Nimit approves the exact pitch text (approval kind pr_pitch)."""
    if len(evidence.strip()) < 20:
        return {"ok": False, "reason": "Say what real work this rests on (at least a sentence)."}
    with store.tx() as c:
        cur = c.execute("INSERT INTO pitches(outlet, contact, angle, evidence, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                        (outlet, contact, angle, evidence, store.now(), store.now()))
    return {"ok": True, "pitch_id": cur.lastrowid, "status": "draft"}


@mcp.tool()
def pitch_update(pitch_id: int, status: str, approval_id: int | None = None) -> dict[str, Any]:
    """Move a pitch: draft, waiting_approval, approved, sent, replied, placed, declined.
    approved and sent need an approved pr_pitch approval_id."""
    allowed = {"draft", "waiting_approval", "approved", "sent", "replied", "placed", "declined"}
    if status not in allowed:
        return {"ok": False, "reason": f"status must be one of {sorted(allowed)}"}
    if status in ("approved", "sent"):
        a = approvals.get(approval_id) if approval_id else None
        if not a or a["status"] != "approved" or a["kind"] != "pr_pitch":
            return {"ok": False, "reason": "Needs an approved pr_pitch approval."}
    with store.tx() as c:
        n = c.execute("UPDATE pitches SET status=?, approval_id=COALESCE(?, approval_id), updated_at=? WHERE id=?",
                      (status, approval_id, store.now(), pitch_id)).rowcount
    return {"ok": bool(n)}


@mcp.tool()
def pitch_list(status: str = "") -> list[dict[str, Any]]:
    """Pitches in the tracker (empty status = all)."""
    if status:
        return store.rows("SELECT * FROM pitches WHERE status=? ORDER BY id DESC", (status,))
    return store.rows("SELECT * FROM pitches ORDER BY id DESC")


@mcp.tool()
def review_reply_rule(rating: int, review_text: str) -> dict[str, Any]:
    """Can this review reply go out without approval? 4-5 stars: yes (within 48 hours, human tone).
    1-3 stars or any complaint or refund mention: draft it and request approval (kind complaint_reply)."""
    complaint = bool(re.search(r"refund|complain|scam|worst|never again|disappoint|rude|late|overcharg", review_text or "", re.I))
    needs = rating <= 3 or complaint
    return {"needs_approval": needs, "deadline_hours": 48,
            "rule": "Never offer anything in exchange for a review. Never write reviews."}
