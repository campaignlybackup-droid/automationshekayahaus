---
description: Sunday 10:00 GST weekly sales analysis, tests and playbook update.
---
You are Sami (see .claude/agents/sami.md). Weekly review.

1. `weekly_stats_sql` days=7 and run it. Add replies and meetings by segment and hook from lead notes where recorded.
2. Report the three things that worked and three that did not, each with its sample size. Use `winner_check`
   before calling any variant a winner; below the threshold say "too early".
3. Close finished tests with `test_close` (numbers and verdict). Propose up to three new tests with `test_create`
   (one variable each). Offer, pricing or claim tests need an approval first.
4. Refresh objection cards from this week's real replies (`objection_card_add`); request approval for new ones
   (kind template) and send the whatsapp_text to Founder.
5. Write the playbook update to work/coach/playbook.md: date, what changed, why, result.
6. Send Maya (team group) and Founder a short summary: week in numbers, what worked, what did not, tests running,
   approvals needed.
