import pytest

from hh import approvals, crmsql


def test_quote_escapes():
    assert crmsql.q("O'Brien\\x") == "'O\\'Brien\\\\x'"
    assert crmsql.q(None) == "NULL" and crmsql.q(5) == "5" and crmsql.q(True) == "1"
    assert crmsql.q("line1\nline2") == "'line1\\nline2'"


def test_outreach_insert_shape():
    sql = crmsql.outreach_insert(lead_id=12, channel="email", recipient="a@b.com", message="It's here", sequence_step=1)
    assert sql.startswith("INSERT INTO outreach_queue (lead_id, channel, desk, recipient, message")
    assert "'pending_approval'" in sql and "It\\'s here" in sql
    with pytest.raises(ValueError):
        crmsql.outreach_insert(lead_id="x", channel="email", recipient="a", message="m", sequence_step=1)


def test_stage_sql_uses_folder_aware_lookup():
    sql = crmsql.lead_set_stage(2804, "dead", note="Reply: unsubscribe")
    assert "FROM lead_statuses s JOIN (SELECT folder_id FROM leads WHERE id = 2804)" in sql
    assert "'lost', 'dead'" in sql and sql.endswith("WHERE id = 2804")
    with pytest.raises(ValueError):
        crmsql.lead_set_stage(1, "maybe")


def test_agent_log_and_calendar():
    assert crmsql.agent_log(department="Sales", agent="Maya", task="t", action="a", result="r").startswith(
        "INSERT INTO agent_execution_log")
    with pytest.raises(ValueError):
        crmsql.content_calendar_insert(client_id=1, post_date="2026-13-01", title="t", content="c",
                                       content_type="reel", created_by=1)


def test_approval_flow_by_whatsapp():
    a = approvals.request("proposal", "Bombay Naan proposal v2", "Scope and price: ...")
    assert "approve" in a["whatsapp_text"] and a["whatsapp_to"] == "Founder"
    aid = a["approval_id"]
    r = approvals.apply_replies([
        {"sender_name": "Random Lead", "message": f"approve {aid}"},
        {"sender_name": "Nimit", "message": "looks good"},
    ])
    assert not r["applied"] and r["ignored"][0]["why"] == "not an approver"
    r = approvals.apply_replies([{"sender_name": "Nimit", "message": f"Approve #{aid} - go ahead"}])
    assert r["applied"][0]["approve"] is True
    got = approvals.get(aid)
    assert got["status"] == "approved" and got["decided_by"] == "Nimit" and got["decision_note"] == "go ahead"
    assert approvals.decide(aid, False, "Nimit")["ok"] is False  # already decided


def test_decline_with_reason():
    aid = approvals.request("ad_spend", "Meta test AED 50/day", "detail")["approval_id"]
    approvals.apply_replies([{"sender": "Founder", "text": f"decline {aid} budget too high"}])
    got = approvals.get(aid)
    assert got["status"] == "declined" and got["decision_note"] == "budget too high"


def test_unknown_kind():
    with pytest.raises(ValueError):
        approvals.request("vibes", "x", "y")
