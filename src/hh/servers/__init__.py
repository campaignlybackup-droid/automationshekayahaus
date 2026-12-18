"""One MCP tool server per workflow. Start one with `hh serve <name>`."""
SERVERS = {
    "core": "Shared brain: handoffs, approvals (Needs Nimit), Do-Not-Contact, CRM log, daily numbers",
    "sales": "Workflow 1A Lead Engine (Maya): verification, grading, sequences, send guard, email",
    "coach": "Workflow 1B Sales Coach (Sami): tests, sample-size gate, objection cards, pipeline doctor",
    "ops": "Workflow 2 Operations Head (Nova): agreements, payment and renewal reminders, tasks, call sheets",
    "editing": "Workflow 3 Editing Head (Leo): media intake, spec checks, naming and versions",
    "social": "Workflow 4 Social and Paid (Aria): routing, captions, cadence, calendar, campaign stop rules",
    "visibility": "Workflow 5 Visibility Head (Orion): business facts consistency, pitches, review policy",
    "dev": "Workflow 6 Automation and Development (Kai): job health, kill switches, system checks",
}
