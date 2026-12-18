"""Each tool server over real MCP stdio, the way Claude Code talks to it, plus tool logic per workflow."""
import asyncio
import datetime as dt
import json
import os
import sys
import threading
import urllib.parse
import urllib.request
from pathlib import Path

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from hh import approvals
from hh.servers import SERVERS

ROOT = Path(__file__).resolve().parents[1]


async def _call(server, tool=None, args=None):
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
    params = StdioServerParameters(command=sys.executable, args=["-m", "hh.cli", "serve", server], env=env)
    async with stdio_client(params) as (r, w):
        async with ClientSession(r, w) as s:
            await s.initialize()
            names = [t.name for t in (await s.list_tools()).tools]
            if not tool:
                return names
            res = await s.call_tool(tool, args or {})
            assert not res.isError, res.content
            return json.loads(res.content[0].text)


def call(server, tool=None, args=None):
    return asyncio.run(_call(server, tool, args))


def test_every_server_starts_and_lists_tools():
    for name in SERVERS:
        tools = call(name)
        assert len(tools) >= 6, (name, tools)


def test_core_over_mcp_and_shared_state():
    a = call("core", "approval_request", {"kind": "template", "title": "Day-0 email v1", "detail": "Hi {name}..."})
    assert a["approval_id"] == 1
    approvals.decide(1, True, "Nimit")                       # decided outside the server process
    assert call("core", "approval_get", {"approval_id": 1})["status"] == "approved"
    h = call("core", "handoff_create", {"from_workflow": "sales", "to_workflow": "editing", "task": "Sample reel for Kovalam",
                                        "due": "2026-12-22"})
    assert h["ok"]


def test_sales_clear_send_over_mcp():
    r = call("sales", "clear_send", {"channel": "whatsapp", "recipient": "04 333 4444", "message": "x", "purpose": "inbound_reply"})
    assert r["cleared"] is False and "landline" in r["reason"]
    v = call("sales", "verify_lead", {"lead_id": "2804", "business_listing_url": "https://maps.google.com/?cid=1",
                                      "phone": "+971 55 000 1111", "decision_maker": "Sara", "decision_maker_role": "Owner",
                                      "last_social_post_date": dt.date.today().isoformat()})
    assert v["grade"] == "B" and "Grade B" in v["crm_note"]


def test_coach_ops_social_visibility_logic():
    from hh.servers import coach, ops, social, visibility

    assert coach.winner_check("email", 60, 6, 60, 1)["verdict"] == "too early"
    w = coach.winner_check("email", 200, 30, 200, 10)
    assert w["verdict"] == "A wins" and w["p_value"] < 0.05

    today = dt.date.today()
    pay_day = (today + dt.timedelta(days=3)).day
    ops.agreement_set("12", "Kovalam", (today - dt.timedelta(days=40)).isoformat(), 6, pay_day, ["8 reels", "12 posts"])
    due = ops.reminders_due()
    assert any(r["type"] == "payment_and_delivery" and r["days_before"] == 3 for r in due["reminders"])

    c = social.campaign_create("Kovalam", "Lunch leads", "meta", "all_leads", 50, 25, 3.0)
    assert social.campaign_activate(c["campaign_id"], 999)["ok"] is False
    aid = approvals.request("ad_spend", "Kovalam AED 50/day", "concept, audience, stop rule")["approval_id"]
    approvals.decide(aid, True, "Nimit")
    assert social.campaign_activate(c["campaign_id"], aid)["ok"]
    assert social.campaign_check(c["campaign_id"], 60, 1, 2.0)["pause"] is True   # CPL 60 > 25
    assert social.cadence_check("hekayacrew", 3)["ok"] is False

    assert visibility.review_reply_rule(2, "late and rude")["needs_approval"] is True
    assert visibility.pitch_add("Gulf News", "angle", "short")["ok"] is False


def test_console_approve_roundtrip():
    from hh import console

    aid = approvals.request("purchase", "Canva Pro seat", "AED 50/month")["approval_id"]
    srv = console.serve(0)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        page = urllib.request.urlopen(f"http://127.0.0.1:{port}/").read().decode()
        assert "Canva Pro seat" in page and "Needs Nimit" in page
        data = urllib.parse.urlencode({"t": console.TOKEN, "id": aid, "d": "approve", "note": "ok"}).encode()
        urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}/decide", data=data))
        assert approvals.get(aid)["status"] == "approved"
        for path in ("/today", "/handoffs", "/jobs"):
            assert urllib.request.urlopen(f"http://127.0.0.1:{port}{path}").status == 200
    finally:
        srv.shutdown()
