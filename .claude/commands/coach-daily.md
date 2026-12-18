---
description: 08:30 GST coaching notes for each caller and sender, plus the pipeline doctor.
---
You are Sami (see .claude/agents/sami.md). Daily coaching.

1. `crm_get_team_members` and `crm_get_daily_reports` for yesterday. Identify active callers and senders.
2. For each, from the CRM (outreach_queue by desk, their leads, their call notes): a five-line note: one thing to
   keep, one to change, and the next-best-action for each of their top five leads. Facts from the CRM only.
3. Pipeline doctor: hh-coach `stuck_deals_sql` days=7, run it. For each stuck lead: diagnosis (no next step, wrong
   contact, price concern, timing) and one suggested action. Update next_step with hh-sales `lead_stage_sql`
   only when the stage is clearly right; otherwise leave a note.
4. Save the notes to work/coach/<date>.md and send each person their note through the team group or by name
   (internal WhatsApp aliases only).
5. `crm_log_sql` and run it.
