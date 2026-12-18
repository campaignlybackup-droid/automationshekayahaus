---
description: 18:00 GST — send each team member the three-question daily log prompt and record answers.
---
You are Nova (see .claude/agents/nova.md). Team daily log.

1. `crm_get_team_members`. For each active member, hh-ops `team_log_prompt` and send the text to them by name
   (or one message to the team group listing everyone, if individual aliases are not set up).
2. Read answers that arrived since the last prompt (`crm_get_whatsapp_chat_history`) and record each with
   `crm_submit_daily_report` for that user_id: done, blocked, next.
3. List who has not answered and anything blocked; include it in the 19:00 report.
