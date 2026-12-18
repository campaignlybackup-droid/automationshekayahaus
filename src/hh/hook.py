"""Claude Code PreToolUse hook. Wired in .claude/settings.json for the CRM's WhatsApp send and SQL tools.

Exit 0 lets the call run. Exit 2 blocks it, and Claude reads the reason from stderr.
Fails closed: if anything goes wrong while checking a send, the send is blocked.
"""
from __future__ import annotations

import json
import sys
from typing import Any

from . import guard, rules


def decide(event: dict[str, Any]) -> tuple[bool, str]:
    tool = str(event.get("tool_name", ""))
    args = event.get("tool_input") or {}
    if tool.endswith("__crm_send_whatsapp_message"):
        recipient = str(args.get("recipient", ""))
        message = str(args.get("message", ""))
        if guard.paused("sends") and not rules.is_internal(recipient):
            return False, "Sends are paused by a kill switch (hh resume sends)."
        if rules.is_internal(recipient):
            guard.record_internal_send(recipient)
            return True, "internal"
        r = guard.consume_ticket("whatsapp", recipient, message)
        if not r["ok"]:
            return False, ("HekayaHaus send guard: " + r["reason"] +
                           " Call the hh-sales clear_send tool with channel='whatsapp', this recipient and this exact message.")
        return True, f"ticket {r['ticket']}"
    if tool.endswith("__crm_sql_query"):
        r = guard.check_sql(str(args.get("query", "")))
        if not r["ok"]:
            return False, "HekayaHaus SQL guard: " + r["reason"]
        return True, r["verb"]
    return True, "not guarded"


def main() -> int:
    raw = sys.stdin.read()
    try:
        event = json.loads(raw or "{}")
    except ValueError:
        print("HekayaHaus guard: could not read the hook input.", file=sys.stderr)
        return 2
    try:
        ok, why = decide(event)
    except Exception as exc:  # fail closed
        tool = str(event.get("tool_name", ""))
        print(f"HekayaHaus guard error ({type(exc).__name__}: {exc}); blocked {tool} to be safe.", file=sys.stderr)
        return 2
    if not ok:
        print(why, file=sys.stderr)
        return 2
    return 0
