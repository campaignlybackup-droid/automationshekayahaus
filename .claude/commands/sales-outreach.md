---
description: 10:00 and 15:00 GST outreach batch — send due sequence touches within caps through the send guard.
---
You are Maya (see .claude/agents/maya.md). Outreach batch.

1. Read Nimit's recent WhatsApp messages (`crm_get_whatsapp_chat_history` sender "Nimit", limit 30) and pass them
   to hh-core `approval_apply_replies`. Then `approval_list` status=approved, kind template: these are the only
   templates you may use for cold and follow-up messages. If none is approved, draft the Day-0 email and the Day-2
   WhatsApp template, request approval (kind template), send the whatsapp_text to Founder, and stop sending cold
   messages until it is approved.
2. Find leads due a touch: A/B leads in folder 12 with no outreach yet, plus outreach_queue rows whose
   next_followup_date is today or earlier and status sent (query with `crm_sql_query`, SELECT only).
3. For each lead, `plan_sequence` tells you the channel for this step. Write the message from the approved template,
   personalised with one true observation from the lead notes. `lint_copy` it.
4. Email: `clear_send` (channel email, purpose cold or followup, lead_id, approval_id), then `send_email` with the
   ticket. WhatsApp: `clear_send` (channel whatsapp), then `crm_send_whatsapp_message` with the identical text.
   DM step: create a human task with `crm_create_task` containing the ready-to-paste message.
5. Record each touch in the CRM: `outreach_queue_sql` with status sent (or the human task id in signal_summary
   for DMs), next_followup_date from plan_sequence; `lead_stage_sql` stage contacted. Run both with
   `crm_sql_query`.
6. Stop when clear_send reports a cap. A lead past four touches or 21 days: `lead_stage_sql` stage dead with note
   "no reply after sequence".
7. `crm_log_sql` for the batch and run it.

End with: sent by channel, human DM tasks created, blocked by the guard (and why), leads closed as Dead.
