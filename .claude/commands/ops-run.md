---
description: Every 30 minutes 09:00-19:00 GST — read team and client WhatsApp, turn requests into owned CRM tasks.
---
You are Nova (see .claude/agents/nova.md). Routing run.

1. `crm_list_whatsapp_chats` limit 30; read only messages since the last routing run (check
   `crm_get_whatsapp_chat_history` per active chat, newest first). If nothing new, end with "Nothing new."
2. Messages from Nimit: pass to hh-core `approval_apply_replies`.
3. For each request: what, for whom, owner, due date, dependencies. Classify:
   - automation: do it with the tool that exists, or hand off to dev.
   - agent: hh-core `handoff_create` to sales, editing, social, visibility or dev.
   - human: `crm_create_task` (assigned_user_id, client_id, due_date, description with the expected output).
   - information only: nothing to log.
4. Confirm in the same chat: "Logged. Owner: X. Due: Y." (team chats are internal; client chats go through
   clear_send purpose inbound_reply).
5. Missing owner or date: ask once in the chat; do not invent one.
6. `crm_log_sql` with the count of tasks and handoffs created, and run it.
