"""Local state on this Mac (SQLite). The CRM stays the master record; this file only holds
what the guards need to work offline and fast: send tickets, sends, the Do-Not-Contact cache,
job runs, media scans and small registries."""
from __future__ import annotations

import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS tickets (
    id TEXT PRIMARY KEY,
    channel TEXT NOT NULL,
    recipient TEXT NOT NULL,
    text_hash TEXT NOT NULL,
    purpose TEXT NOT NULL,
    lead_id TEXT,
    approval_ref TEXT,
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL,
    used_at REAL
);
CREATE TABLE IF NOT EXISTS sends (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    channel TEXT NOT NULL,
    recipient TEXT NOT NULL,
    purpose TEXT NOT NULL,
    lead_id TEXT,
    ticket_id TEXT,
    ok INTEGER NOT NULL DEFAULT 1,
    detail TEXT,
    at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS sends_recipient ON sends(recipient, at);
CREATE TABLE IF NOT EXISTS dnc (
    value TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    reason TEXT,
    added_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS blocked (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    channel TEXT, recipient TEXT, reason TEXT, at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS job_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job TEXT NOT NULL,
    started_at REAL NOT NULL,
    finished_at REAL,
    exit_code INTEGER,
    log_path TEXT,
    note TEXT
);
CREATE TABLE IF NOT EXISTS media_seen (
    path TEXT PRIMARY KEY,
    size INTEGER,
    mtime REAL,
    client TEXT,
    first_seen REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS edit_versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    client TEXT NOT NULL,
    file_name TEXT NOT NULL,
    calendar_ref TEXT,
    status TEXT NOT NULL,
    note TEXT,
    at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS agreements (
    client_id TEXT PRIMARY KEY,
    client_name TEXT NOT NULL,
    start_date TEXT NOT NULL,
    months INTEGER NOT NULL,
    payment_day INTEGER NOT NULL,
    deliverables TEXT,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS tests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hypothesis TEXT NOT NULL,
    variable TEXT NOT NULL,
    variant_a TEXT NOT NULL,
    variant_b TEXT NOT NULL,
    start_date TEXT NOT NULL,
    stop_rule TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'running',
    result TEXT
);
CREATE TABLE IF NOT EXISTS approvals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    title TEXT NOT NULL,
    detail TEXT,
    payload TEXT,
    requested_by TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    decided_by TEXT,
    decision_note TEXT,
    created_at REAL NOT NULL,
    decided_at REAL
);
CREATE TABLE IF NOT EXISTS handoffs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    from_workflow TEXT NOT NULL,
    to_workflow TEXT NOT NULL,
    task TEXT NOT NULL,
    client_id TEXT,
    owner TEXT,
    due TEXT,
    status TEXT NOT NULL DEFAULT 'open',
    result TEXT,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS touches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lead_id TEXT NOT NULL,
    channel TEXT NOT NULL,
    purpose TEXT NOT NULL,
    at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS touches_lead ON touches(lead_id, at);
CREATE TABLE IF NOT EXISTS lead_checks (
    lead_id TEXT PRIMARY KEY,
    grade TEXT NOT NULL,
    checks TEXT NOT NULL,
    at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS replies (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lead_id TEXT,
    channel TEXT,
    classification TEXT NOT NULL,
    note TEXT,
    at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS objection_cards (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    objection TEXT NOT NULL,
    reply TEXT NOT NULL,
    question TEXT NOT NULL,
    source TEXT,
    approved INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS kill_switches (
    job TEXT PRIMARY KEY,
    reason TEXT,
    at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS campaigns (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    client TEXT NOT NULL,
    name TEXT NOT NULL,
    platform TEXT NOT NULL,
    goal TEXT NOT NULL,
    daily_budget_aed REAL NOT NULL,
    max_cpl_aed REAL NOT NULL,
    max_frequency REAL NOT NULL,
    min_leads_after_aed REAL NOT NULL,
    approval_id INTEGER,
    status TEXT NOT NULL DEFAULT 'draft',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS pitches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    outlet TEXT NOT NULL,
    contact TEXT,
    angle TEXT NOT NULL,
    evidence TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'draft',
    approval_id INTEGER,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
"""


def db_path() -> Path:
    return config.state_dir() / "hh.db"


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(db_path(), timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(SCHEMA)
    return conn


@contextmanager
def tx() -> Iterator[sqlite3.Connection]:
    conn = connect()
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def now() -> float:
    return time.time()


def rows(sql: str, params: tuple = ()) -> list[dict]:
    with tx() as c:
        return [dict(r) for r in c.execute(sql, params).fetchall()]
