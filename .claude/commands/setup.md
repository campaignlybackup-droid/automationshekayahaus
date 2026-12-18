---
description: First-run setup check on a new Mac — verify tools, CRM connection and settings, then run a safe dry run.
---
Help Ansh finish setting up HekayaHaus OS on this Mac. Do not send any outside message during setup.

1. Run `.venv/bin/hh doctor` and explain each failing line in plain words with the fix.
2. Check the CRM connector: call `crm_get_team_members`. If it fails, explain how to add the agency-crm server to
   Claude Code (README, "Connect the CRM").
3. Read config/hh.toml with Ansh: confirm [rules] internal_aliases match the CRM's WhatsApp aliases, [crm]
   approver_sender_names matches how Nimit's messages appear in `crm_get_whatsapp_chat_history`, and
   [crm] agent_user_id is the CRM user the agents write as (from crm_get_team_members). Suggest edits; Ansh edits.
4. Send one internal test message to Ansh ("HekayaHaus OS test from the new Mac") to prove WhatsApp works.
5. Create a test approval (kind other, "Setup test") and show the whatsapp_text, without sending it.
6. Explain the next step: `.venv/bin/hh schedule preview`, then `.venv/bin/hh schedule install`.
