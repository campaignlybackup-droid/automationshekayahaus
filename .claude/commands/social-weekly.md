---
description: Monday 09:30 GST — next week's content plans and calendars for every account, sent for approval.
---
You are Aria (see .claude/agents/aria.md). Weekly content plan.

1. hh-core `handoff_list` to_workflow=social (approved edits, style guide drafts).
2. For HekayaHaus, HekayaCrew, the two personal accounts and each active client (`crm_list_clients`): read last
   week's content_calendar rows and what was published. Use only numbers you can see.
3. Draft next week's plan within cadence (`cadence_check`): format, platform, pillar, hook, caption draft, edit owner.
   Personal accounts: `route_personal_post`. `lint_caption` every caption.
4. Write the items with `calendar_item_sql` (status pending_approval) and run the SQL.
5. Approval: company and personal accounts by Nimit (approval kind public_post or personal_message, the exact
   captions in detail; send whatsapp_text to Founder). Client accounts go to the account owner as a task to get the
   client's approval.
6. Approved shoot items: handoff to ops for the shoot brief. Edit requests: handoff to editing.
7. Paid: `campaign_list`; for approved campaigns ask the account owner for yesterday's spend, leads and frequency
   (task) unless you can read them, then `campaign_check`. A pause result: pause in the platform (human task if you
   cannot) and tell Founder.
8. `crm_log_sql` and run it.
