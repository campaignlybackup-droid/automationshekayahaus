from hh import guard, store

DISCLOSED = "Hi Sara, this is the HekayaHaus assistant (AI). Saw the new branch opening in JVC; congrats."


def test_internal_whatsapp_needs_no_ticket():
    r = guard.clear_send("whatsapp", "Founder", "Approval #1 waiting", "reminder")
    assert r["cleared"] and r["internal"] and r["ticket"] is None


def test_landline_blocked_and_logged():
    r = guard.clear_send("whatsapp", "+971 4 123 4567", DISCLOSED, "inbound_reply")
    assert not r["cleared"] and "landline" in r["reason"]
    assert store.rows("SELECT COUNT(*) n FROM blocked")[0]["n"] == 1


def test_dnc_blocks_phone_and_email_domain():
    guard.add_dnc("050 111 2222", "asked to stop")
    guard.add_dnc("@spam.ae", "complaint")
    assert not guard.clear_send("whatsapp", "+971501112222", DISCLOSED, "inbound_reply")["cleared"]
    assert not guard.clear_send("email", "x@spam.ae", DISCLOSED, "inbound_reply")["cleared"]


def test_banned_phrase_and_disclosure():
    r = guard.clear_send("whatsapp", "0501234567", "HekayaHaus assistant here. A game-changer offer!", "inbound_reply")
    assert not r["cleared"] and "Rewrite" in r["reason"]
    r = guard.clear_send("whatsapp", "0501234567", "Hi Sara, saw your opening.", "inbound_reply")
    assert not r["cleared"] and "HekayaHaus assistant" in r["reason"]


def test_cold_needs_approved_approval(approved):
    r = guard.clear_send("email", "sara@example.com", DISCLOSED, "cold", lead_id="10")
    assert not r["cleared"] and "approval" in r["reason"]
    aid = approved()
    r = guard.clear_send("email", "sara@example.com", DISCLOSED, "cold", lead_id="10", approval_id=aid)
    assert r["cleared"] and r["ticket"].startswith("t_")


def test_ticket_is_single_use_and_text_exact(approved):
    aid = approved()
    r = guard.clear_send("whatsapp", "+971 50 123 4567", DISCLOSED, "cold", lead_id="7", approval_id=aid)
    assert r["cleared"]
    assert not guard.consume_ticket("whatsapp", "0501234567", DISCLOSED + " extra")["ok"]
    assert guard.consume_ticket("whatsapp", "0501234567", DISCLOSED)["ok"]      # other format, same number
    assert not guard.consume_ticket("whatsapp", "0501234567", DISCLOSED)["ok"]  # burnt
    assert store.rows("SELECT COUNT(*) n FROM touches WHERE lead_id='7'")[0]["n"] == 1


def test_disclosure_only_needed_once_per_window():
    assert guard.clear_send("whatsapp", "0501234567", DISCLOSED, "inbound_reply")["cleared"]
    guard.consume_ticket("whatsapp", "0501234567", DISCLOSED)
    r = guard.clear_send("whatsapp", "0501234567", "Thursday 3pm works. I'll send the invite.", "inbound_reply")
    assert r["cleared"]


def test_email_caps_keep_visibility_reserve(setcfg, approved):
    setcfg("caps.email_daily_total", 3)
    setcfg("caps.email_reserved_visibility", 1)
    aid = approved()
    for i in range(2):
        r = guard.clear_send("email", f"p{i}@example.com", DISCLOSED, "cold", lead_id=str(i), approval_id=aid)
        assert r["cleared"]
        assert guard.consume_ticket("email", f"p{i}@example.com", DISCLOSED)["ok"]
    r = guard.clear_send("email", "p9@example.com", DISCLOSED, "cold", lead_id="9", approval_id=aid)
    assert not r["cleared"] and "General email cap" in r["reason"]
    vis = approved("pr_pitch", "Gulf News pitch")
    r = guard.clear_send("email", "editor@example.com", DISCLOSED, "visibility", approval_id=vis)
    assert r["cleared"]
    guard.consume_ticket("email", "editor@example.com", DISCLOSED)
    r = guard.clear_send("email", "editor2@example.com", DISCLOSED, "visibility", approval_id=vis)
    assert not r["cleared"] and "Daily email cap" in r["reason"]


def test_four_touch_limit(setcfg, approved):
    aid = approved()
    for i in range(4):
        msg = DISCLOSED + f" note {i}"
        assert guard.clear_send("email", "lead@example.com", msg, "followup", lead_id="55", approval_id=aid)["cleared"]
        assert guard.consume_ticket("email", "lead@example.com", msg)["ok"]
    r = guard.clear_send("email", "lead@example.com", DISCLOSED + " 5", "followup", lead_id="55", approval_id=aid)
    assert not r["cleared"] and "touches" in r["reason"]


def test_kill_switch_pauses_sends():
    guard.kill("sends", "test")
    assert not guard.clear_send("whatsapp", "0501234567", DISCLOSED, "inbound_reply")["cleared"]
    guard.resume("sends")
    assert guard.clear_send("whatsapp", "0501234567", DISCLOSED, "inbound_reply")["cleared"]


def test_dm_channels_refused():
    assert not guard.clear_send("instagram", "@someone", DISCLOSED, "cold")["cleared"]


def test_sql_guard():
    ok = guard.check_sql
    assert ok("SELECT id, name FROM leads WHERE id = 3")["ok"]
    assert ok("UPDATE leads SET next_step = 'Call; then email' WHERE id = 3")["ok"]  # ; inside a string is fine
    assert not ok("DELETE FROM leads WHERE id = 3")["ok"]
    assert not ok("UPDATE leads SET status_id = 9")["ok"]
    assert not ok("DROP TABLE leads")["ok"]
    assert not ok("SELECT 1; DELETE FROM leads")["ok"]
    assert not ok("UPDATE users SET name='x' WHERE id=1")["ok"]
    assert not ok("SELECT password FROM users")["ok"]
    assert ok("INSERT INTO outreach_queue (lead_id) VALUES (1)")["ok"]
    assert ok("EXPLAIN UPDATE leads SET next_step='x' WHERE id=1")["ok"]
