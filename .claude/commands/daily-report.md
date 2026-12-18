---
description: 19:00 GST — the daily report for every workflow, sent to the founder and saved in the CRM.
---
Compile the HekayaHaus daily report.

1. hh-core `daily_report_template` for each workflow (sales, coach, ops, editing, social, visibility, dev).
2. Add CRM numbers with `crm_sql_query` (SELECT only): leads created today (folder 12), outreach_queue rows sent,
   replied and meeting_booked today, tasks completed and overdue, content_calendar items published today,
   agent_execution_log rows today by status.
3. hh-dev `jobs_status`: any job that failed or did not run today goes under Blocked.
4. Write the report: Done today / Waiting on Nimit (pending approvals with ids) / Blocked / Tomorrow's top 3 /
   Numbers. Real numbers only; say "no data" rather than estimate.
5. Save it with `crm_submit_daily_report` (notes = the full report) and send a short version to Founder.
