# HekayaHaus OS

The six-workflow operating system from the HekayaHaus build pack, running locally on a Mac with Claude Code.
Each workflow is a local tool server (MCP). Claude Code calls those tools, and so do scheduled runs.
Everything shares one CRM (agency-crm) and one local store (`state/hh.db`).
The hard rules from the Master Brief are enforced in code, not left to prompts.

```
launchd schedule ──> hh run <job> ──> claude -p "<.claude/commands/job.md>"
                                         │
     you, in `claude` ───────────────────┤
                                         ▼
          hh-core  hh-sales  hh-coach  hh-ops  hh-editing  hh-social  hh-visibility  hh-dev   agency-crm
                     │                                                                         ▲
                     └── clear_send ticket ──> PreToolUse hook (hh hook pre-tool) ─────────────┘
                                                (no ticket = WhatsApp send blocked; risky SQL blocked)
```

## What each piece does

| Workflow | Agent | Tool server | What it does |
|---|---|---|---|
| 1A Lead Engine | Maya | `hh-sales` | Verifies and grades leads A/B/C (listing, MX, mobile prefix, decision-maker, socials in 60 days). Plans the 4-touch, 21-day sequence. Clears every send with `clear_send`. Sends email through your mailbox. Classifies replies. Writes CRM SQL for the outreach queue and lead stages. Builds the call list. |
| 1B Coach | Sami | `hh-coach` | Gates winners on sample size (100 sends, 30 calls) and a significance test. Keeps the test register and objection cards (approval needed before use). Writes the weekly stats and stuck-deal SQL. |
| 2 Operations | Nova | `hh-ops` | Turns team and client WhatsApp into owned CRM tasks. Tracks agreements, payment dates, renewals and task reminders. Builds call sheets. Sends the 18:00 team log prompt. |
| 3 Editing | Leo | `hh-editing` | Scans raw-footage folders. Runs ffprobe/ffmpeg spec checks (aspect, length, loudness, naming). Versions files as `CLIENT_YYYYMMDD_Format_NN_vX`. Writes footage register SQL. |
| 4 Social and Paid | Aria | `hh-social` | Routes posts between Nimit's personal accounts. Lints captions and checks posting cadence. Writes content calendar SQL. Paid campaigns stay drafts until an `ad_spend` approval, with daily stop-rule checks. |
| 5 Visibility | Orion | `hh-visibility` | Keeps business facts identical across listings. Tracks pitches (each must rest on real work and needs approval). Applies the review-reply policy. |
| 6 Automation | Kai | `hh-dev` | Shows job health and logs. Runs the kill switches (per job, `sends`, `all`) and the system check. |
| Shared | all | `hh-core` | Handoffs between workflows. The "Needs Nimit" approval inbox: WhatsApp "approve 12" or the console. Do-Not-Contact list. CRM action-log SQL. Today's real numbers. |

## Guarantees enforced in code

- **No WhatsApp to an outside number without a ticket.** `clear_send` refuses landlines (02/03/04/06/07/09),
  disallowed prefixes, Do-Not-Contact numbers and domains, banned stock-AI phrasing, and a missing "HekayaHaus
  assistant" disclosure on the first message in 30 days. It also refuses over-cap sends (60 emails a day, 20 kept
  for PR; 20 outbound WhatsApp a day), a fifth touch or a touch after 21 days, and cold or follow-up messages
  without an approved template. The Claude Code hook then refuses any WhatsApp send that has no matching ticket.
  A ticket is single-use and matches the exact text.
- **The CRM is never damaged.** The hook blocks DELETE, schema changes, UPDATE without WHERE, admin tables and
  credential columns.
- **Approvals are Nimit's.** Agents can request an approval but cannot decide one. Decisions come from his
  WhatsApp reply or the local console.
- **Kill switches.** `hh pause sends` stops every outside message at once. `hh pause <job>` stops one job.
- **No secrets in files.** The mail password lives in the macOS Keychain.

## Install on the Mac

```bash
git clone https://github.com/automationshekayahaus/automations.git ~/hekayahaus-os
cd ~/hekayahaus-os
./install.sh --test        # installs uv, Python 3.12, packages, ffmpeg; registers tool servers; runs 61 tests
```

If Claude Code is not installed yet, `install.sh` stops at step 4 and shows what to run:
`curl -fsSL https://claude.ai/install.sh | bash`, then `claude` to sign in. Then run `./install.sh` again.

### Connect the CRM

The agents need the same `agency-crm` connector you use today, registered in Claude Code under the name
`agency-crm`.

Run these inside the repo folder, so the connector is registered for this folder (local scope):

- If the Claude desktop app on this Mac already has it: `claude mcp add-from-claude-desktop`, then pick agency-crm.
- Otherwise, copy its entry from the old Mac (`~/Library/Application Support/Claude/claude_desktop_config.json`,
  under `mcpServers.agency-crm`) and add it:
  `claude mcp add-json agency-crm '<that JSON block>'`

Then run `claude` here once and accept the folder trust prompt (Claude Code does not start connectors in an
untrusted folder). Check with `claude mcp list`: agency-crm and the eight hh-* servers should say Connected.
If you name it differently, change `[crm] server_name` in `config/hh.toml` and the `mcp__agency-crm` line in
`.claude/settings.json`.

### Configure (`config/hh.toml`)

| Section | Set |
|---|---|
| `[company]` | address, phone, email: the canonical facts every listing must match |
| `[crm]` | `approver_sender_names` (how Nimit appears in WhatsApp history), `agent_user_id` (CRM user the agents write as) |
| `[rules]` | `internal_aliases` (CRM WhatsApp aliases for the team), `team_numbers` |
| `[mail]` | smtp/imap host and username of the existing mailbox. Then store the password: `security add-generic-password -s hh-mail -a "you@domain" -w` |
| `[editing]` | `media_roots`: raw-footage folders, e.g. Google Drive for desktop folders |
| `[caps]`, `[sequence]` | already set to the brief (60/20 email, 20 WhatsApp, 4 touches in 21 days) |
| `[schedule]` | run times in Dubai time; the installer converts them to the Mac's clock |

### First run

```bash
claude            # in this folder; accept the folder trust prompt once
> /setup          # checks everything, sends one internal test message to Ansh
```

Try any job by hand before scheduling it. Each job is a slash command:
`/sales-sourcing`, `/sales-outreach`, `/inbound-check`, `/coach-daily`, `/coach-weekly`, `/ops-morning`, `/ops-run`,
`/ops-log-prompt`, `/editing-run`, `/social-weekly`, `/visibility-weekly`, `/daily-report`, `/status`.
Or headless, exactly as the schedule will run it: `.venv/bin/hh run sales-sourcing --force`.

### Turn on the schedule

```bash
.venv/bin/hh schedule preview     # shows each job's times on this Mac's clock
.venv/bin/hh schedule install     # launchd agents; survive restarts
.venv/bin/hh schedule status
```

| Job | Dubai time | Does |
|---|---|---|
| sales-sourcing | 08:00 Mon-Sat | source and verify up to 15 leads, A/B into CRM folder 12 |
| coach-daily | 08:30 Mon-Sat | coaching notes per caller and sender, pipeline doctor |
| ops-morning | 09:00 daily | due list (today and 48h), payment and renewal reminders |
| ops-run | every 30 min 09:00-19:00 | WhatsApp requests become CRM tasks and handoffs |
| sales-outreach | 10:00 and 15:00 Mon-Sat | due sequence touches within caps |
| inbound-check | every 5 min 08:00-23:00 | answer new inbound, classify replies, apply Nimit's approvals |
| editing-run | 11:00 and 16:00 Mon-Sat | footage intake, rough-cut plans, spec checks, approvals |
| ops-log-prompt | 18:00 Mon-Sat | three-question log to the team |
| daily-report | 19:00 daily | report to the CRM and to Nimit |
| coach-weekly | Sunday 10:00 | weekly analysis, tests, playbook, objection cards |
| social-weekly | Monday 09:30 | next week's calendars for every account, sent for approval |
| visibility-weekly | Monday 11:00 | SEO/AEO briefs, GBP, directories, pitches, founder ideas |

Each run uses your Claude plan. `inbound-check` runs about 180 times a day; if you hit usage limits, set
`every_minutes = 10` or `15` for it and run `hh schedule install` again.

## Daily use

- **Console:** `.venv/bin/hh console` opens http://127.0.0.1:8787 with the Needs Nimit inbox (approve/decline),
  today's sends and blocks, open handoffs, jobs with pause/resume, and the switch that pauses all sends.
- **Approvals by WhatsApp:** Nimit replies `approve 12` or `decline 12 reason` to the approval message.
- **CLI:** `hh approvals`, `hh approve 12 ok`, `hh pause sends "checking a complaint"`, `hh resume sends`,
  `hh schedule status`, `hh doctor`.
- **Ask in Claude Code:** "use the maya agent to verify these five leads", "use aria to draft next week for
  HekayaCrew", "/status".
- **Logs:** `logs/<job>/<timestamp>.log`. Every action is also in the CRM `agent_execution_log`.

## Limits to know

- **The Mac must be awake, online and have Claude Code signed in.** Scheduled runs keep the Mac awake while they
  work (`caffeinate`). A run missed while the Mac sleeps fires once when it wakes; runs missed while it is off
  are lost. Keep it plugged in, with System Settings > Battery > Options > *Prevent automatic sleeping on power
  adapter when the display is off* turned on.
- **Inbound reply speed is the schedule interval** (5 minutes by default), not instant.
- **The console is only on this Mac.** Nimit approves by WhatsApp from anywhere; the console is for you.
- **WhatsApp goes through the CRM's existing connection.** Confirm that it uses the official WhatsApp Business
  API before raising outbound volume: an unofficial bridge risks a ban on the number.
- **Email checks prove the domain accepts mail (MX), not that the mailbox exists.** Probing mailboxes harms the
  sending reputation.
- **The tools return SQL for the CRM; the agent runs it** through `crm_sql_query`, and the hook checks it first.
  Tables and columns match the live schema as of 18 Dec 2026.

## Development

```bash
uv sync --extra dev && .venv/bin/pytest -q     # 61 tests: rules, guard, hook, CRM SQL, approvals, media, mail, schedule, MCP servers, console
```

Layout: `src/hh/` (rules, guard, hook, crmsql, approvals, mailer, media, schedule, console, doctor, cli),
`src/hh/servers/` (one MCP server per workflow), `.claude/agents/` (Maya, Sami, Nova, Leo, Aria, Orion, Kai),
`.claude/commands/` (one prompt per job), `CLAUDE.md` (Master Brief and how the tools fit), `config/hh.toml`.
