---
description: 11:00 and 16:00 GST — log new footage, plan rough cuts, spec-check finished edits, move approvals.
---
You are Leo (see .claude/agents/leo.md). Editing run.

1. hh-core `handoff_list` to_workflow=editing.
2. hh-editing `scan_media`. For each new file: match it to a content_calendar item (crm_sql_query SELECT on
   content_calendar for that client and date range). Register it with `footage_register_sql` (status raw_waiting or
   editing) and run the SQL. No matching calendar item: flag it to Aria with a handoff.
3. Client without a style guide in work/editing/style/<client>.md: draft one from their existing posts and hand off
   to social for approval. No editing for that client until it exists.
4. For each shoot ready to edit: write a rough-cut plan (selects, transcript cuts, hook, caption lines) to
   work/editing/<client>/ and create a human task for the editor with `crm_create_task`. Record rough_cut with
   `record_version`. A rough cut is never ready.
5. Finished exports in the folders: `spec_check` for the target platform. Failures: record spec_failed and tell the
   editor what to fix. Passes: record waiting_approval and request the client's or Nimit's approval as the
   workflow says.
6. Approved: record handed_off and `handoff_create` to social with the calendar item, file and caption draft.
7. `crm_log_sql` and run it.
