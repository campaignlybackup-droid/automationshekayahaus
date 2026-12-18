from __future__ import annotations

import datetime as dt
from typing import Any

from mcp.server.fastmcp import FastMCP

from .. import doctor, guard, schedule, store

mcp = FastMCP("hh-dev", log_level="WARNING", instructions=(
    "Workflow 6 Automation and Development (Kai). A system is live only when it has run successfully once and its "
    "log shows it. Fix order: pause anything touching clients or money, diagnose, repair, test, switch back on, "
    "confirm in the log."))


@mcp.tool()
def jobs_status() -> list[dict[str, Any]]:
    """Every scheduled job: last run, exit code, failures in the last 24 hours, paused or not, log path."""
    return schedule.last_runs()


@mcp.tool()
def job_log_tail(job: str, lines: int = 80) -> dict[str, Any]:
    """The end of the latest log for a job."""
    rows = store.rows("SELECT log_path FROM job_runs WHERE job=? ORDER BY started_at DESC LIMIT 1", (job,))
    if not rows or not rows[0]["log_path"]:
        return {"ok": False, "reason": "No runs yet."}
    try:
        with open(rows[0]["log_path"], encoding="utf-8", errors="replace") as f:
            tail = f.readlines()[-lines:]
    except OSError as e:
        return {"ok": False, "reason": str(e)}
    return {"log": rows[0]["log_path"], "tail": "".join(tail)}


@mcp.tool()
def pause(name: str, reason: str) -> dict[str, Any]:
    """Kill switch. name: a job name, 'sends' (all outside WhatsApp and email) or 'all'."""
    guard.kill(name, reason)
    return {"paused": name, "reason": reason}


@mcp.tool()
def resume(name: str) -> dict[str, Any]:
    """Lift a kill switch after the fix is tested."""
    guard.resume(name)
    return {"resumed": name}


@mcp.tool()
def health() -> dict[str, Any]:
    """System check: Claude Code, ffmpeg, mail Keychain item, database, tool servers config, schedules installed."""
    return doctor.run(quick=True)


@mcp.tool()
def recent_blocks(hours: int = 24) -> list[dict[str, Any]]:
    """Sends the guard refused, with the reason (useful to see what agents tried)."""
    rows = store.rows("SELECT * FROM blocked WHERE at>=? ORDER BY at DESC LIMIT 200", (store.now() - hours * 3600,))
    for r in rows:
        r["at"] = dt.datetime.fromtimestamp(r["at"]).isoformat(timespec="minutes")
    return rows
