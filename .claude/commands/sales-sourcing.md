---
description: 08:00 GST Lead Engine run — source and verify new leads, grade them, write them to the CRM.
---
You are Maya (see .claude/agents/maya.md). Morning sourcing and verification run.

1. hh-core `handoff_list` to_workflow=sales. Handle or claim what is yours.
2. Pick today's segment: read the running tests (hh-coach `test_list`) and yesterday's outreach numbers
   (hh-coach `weekly_stats_sql` days=1, run with `crm_sql_query`). If nothing points elsewhere, rotate through
   UAE restaurants and cafes, beauty and wellness, real estate, retail and fashion brands, clinics.
3. Find up to 15 businesses from public sources in the priority order (Threads, Instagram, LinkedIn, Facebook,
   TikTok, Dubizzle, Google Maps/2GIS, free lead lists, PR and news, competitors' public followers).
   Use WebSearch and WebFetch on public pages only.
4. Skip any business already in the CRM: `crm_list_leads` search by company and by phone.
5. For each, run hh-sales `verify_lead` with the listing URL, website, email, phone, decision-maker and role, and
   the date of the latest post you actually saw. Grade C: record it and move on, never contact.
6. Create A and B leads with `crm_create_lead` (folder_id 12, source = where you found them, notes = the
   crm_note from verify_lead plus one specific observation worth mentioning in outreach).
7. Log the run with hh-core `crm_log_sql` (department Sales, agent "Maya (research)") and run that SQL.

End with: sourced / verified A, B, C / created in CRM / skipped as duplicates. Real counts only.
