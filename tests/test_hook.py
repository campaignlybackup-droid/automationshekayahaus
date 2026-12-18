"""The PreToolUse hook as Claude Code runs it: a separate process reading JSON on stdin."""
import json
import os
import subprocess
import sys
from pathlib import Path

from hh import guard

ROOT = Path(__file__).resolve().parents[1]
HH = [sys.executable, "-m", "hh.cli"]
MSG = "Hi, this is the HekayaHaus assistant (AI). Thanks for messaging us about reels for the cafe."


def run_hook(tool, tool_input):
    event = {"session_id": "t", "hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": tool_input,
             "cwd": str(ROOT)}
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
    return subprocess.run(HH + ["hook", "pre-tool"], input=json.dumps(event), capture_output=True, text=True, env=env)


SEND = "mcp__agency-crm__crm_send_whatsapp_message"
SQL = "mcp__agency-crm__crm_sql_query"


def test_blocks_outside_send_without_ticket():
    r = run_hook(SEND, {"recipient": "971501234567", "message": MSG})
    assert r.returncode == 2 and "clear_send" in r.stderr


def test_allows_internal_alias():
    r = run_hook(SEND, {"recipient": "group", "message": "Logged. Owner: Areej. Due: 20 Dec."})
    assert r.returncode == 0, r.stderr


def test_allows_once_with_ticket():
    assert guard.clear_send("whatsapp", "+971 50 123 4567", MSG, "inbound_reply")["cleared"]
    r = run_hook(SEND, {"recipient": "971501234567", "message": MSG})
    assert r.returncode == 0, r.stderr
    r2 = run_hook(SEND, {"recipient": "971501234567", "message": MSG})
    assert r2.returncode == 2


def test_blocks_landline_even_if_someone_tries():
    r = run_hook(SEND, {"recipient": "97143334444", "message": MSG})
    assert r.returncode == 2


def test_sql_guard_in_hook():
    assert run_hook(SQL, {"query": "SELECT id FROM leads LIMIT 1"}).returncode == 0
    r = run_hook(SQL, {"query": "DELETE FROM leads WHERE id=1"})
    assert r.returncode == 2 and "never delete" in r.stderr


def test_other_tools_pass_and_bad_input_blocks():
    assert run_hook("mcp__agency-crm__crm_list_leads", {}).returncode == 0
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
    r = subprocess.run(HH + ["hook", "pre-tool"], input="not json", capture_output=True, text=True, env=env)
    assert r.returncode == 2
