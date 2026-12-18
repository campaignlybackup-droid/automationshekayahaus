"""Turns [schedule] in config/hh.toml into macOS launchd agents, and runs one job (`hh run <job>`).

Each job runs `claude -p` in this repo with the matching file in .claude/commands/<job>.md as the
prompt, so the job sees CLAUDE.md, the hh-* tool servers, agency-crm and the send guard.
"""
from __future__ import annotations

import datetime as dt
import fcntl
import os
import plistlib
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from . import config, guard, store

LABEL_PREFIX = "com.hekayahaus.hh."
DAY_NAMES = ["sun", "mon", "tue", "wed", "thu", "fri", "sat"]  # launchd Weekday 0..6


def jobs() -> dict[str, dict[str, Any]]:
    return dict(config.get("schedule", {}))


def _days(spec: str) -> list[int] | None:
    spec = (spec or "daily").lower().strip()
    if spec == "daily":
        return None
    if spec == "weekdays":
        return [1, 2, 3, 4, 5]
    out: set[int] = set()
    for part in spec.split(","):
        part = part.strip()
        if "-" in part:
            a, b = (DAY_NAMES.index(x) for x in part.split("-"))
            i = a
            while True:
                out.add(i)
                if i == b:
                    break
                i = (i + 1) % 7
        else:
            out.add(DAY_NAMES.index(part))
    return sorted(out)


def local_tz() -> dt.tzinfo:
    return dt.datetime.now().astimezone().tzinfo  # type: ignore[return-value]


def to_local(hhmm: str, weekday: int | None, ops_tz: str, local: dt.tzinfo | None = None) -> tuple[int, int, int | None]:
    """Convert an ops-time (GST) clock time + weekday to this Mac's clock time + weekday."""
    local = local or local_tz()
    h, m = (int(x) for x in hhmm.split(":"))
    # Anchor on a known week (Sunday 2026-12-20) so the weekday shift is exact.
    base = dt.date(2026, 12, 20) + dt.timedelta(days=weekday if weekday is not None else 3)
    src = dt.datetime(base.year, base.month, base.day, h, m, tzinfo=ZoneInfo(ops_tz))
    dst = src.astimezone(local)
    shift = (dst.date() - base).days
    wd = None if weekday is None else (weekday + shift) % 7
    return dst.hour, dst.minute, wd


def calendar_entries(job: dict[str, Any], ops_tz: str, local: dt.tzinfo | None = None) -> list[dict[str, int]]:
    entries: list[dict[str, int]] = []
    days = _days(job.get("days", "daily"))
    for t in job.get("at", []):
        for wd in (days if days is not None else [None]):
            h, m, lwd = to_local(t, wd, ops_tz, local)
            e = {"Hour": h, "Minute": m}
            if lwd is not None:
                e["Weekday"] = lwd
            entries.append(e)
    return entries


def plist_for(name: str, job: dict[str, Any], root: Path, hh_bin: str, path_env: str,
              local: dt.tzinfo | None = None) -> dict[str, Any]:
    ops_tz = config.get("company.ops_timezone", "Asia/Dubai")
    p: dict[str, Any] = {
        "Label": LABEL_PREFIX + name,
        "ProgramArguments": [hh_bin, "run", name],
        "WorkingDirectory": str(root),
        "EnvironmentVariables": {"HH_HOME": str(root), "PATH": path_env},
        "StandardOutPath": str(root / "logs" / "launchd.out.log"),
        "StandardErrorPath": str(root / "logs" / "launchd.err.log"),
        "RunAtLoad": False,
        "ProcessType": "Background",
    }
    if "every_minutes" in job:
        p["StartInterval"] = int(job["every_minutes"]) * 60
    else:
        p["StartCalendarInterval"] = calendar_entries(job, ops_tz, local)
    return p


def launch_agents_dir() -> Path:
    return Path.home() / "Library" / "LaunchAgents"


def _path_env() -> str:
    parts = [str(Path.home() / ".local" / "bin"), str(Path.home() / ".claude" / "local"), "/opt/homebrew/bin",
             "/usr/local/bin", "/usr/bin", "/bin", "/usr/sbin", "/sbin"]
    claude = shutil.which(config.get("runner.claude_bin", "claude"))
    if claude:
        parts.insert(0, str(Path(claude).resolve().parent))
        parts.insert(0, str(Path(claude).parent))
    seen: list[str] = []
    for x in parts:
        if x not in seen:
            seen.append(x)
    return ":".join(seen)


def install(only: list[str] | None = None, dry_run: bool = False) -> list[dict[str, Any]]:
    root = config.root()
    hh_bin = str(root / ".venv" / "bin" / "hh")
    out: list[dict[str, Any]] = []
    target = launch_agents_dir()
    for name, job in jobs().items():
        if only and name not in only:
            continue
        p = plist_for(name, job, root, hh_bin, _path_env())
        path = target / f"{p['Label']}.plist"
        out.append({"job": name, "plist": str(path), "schedule": p.get("StartCalendarInterval") or
                    f"every {job['every_minutes']} min"})
        if dry_run:
            continue
        if sys.platform != "darwin":
            raise RuntimeError("launchd schedules can only be installed on macOS.")
        target.mkdir(parents=True, exist_ok=True)
        uid = os.getuid()
        subprocess.run(["launchctl", "bootout", f"gui/{uid}", str(path)], capture_output=True)
        with open(path, "wb") as f:
            plistlib.dump(p, f)
        r = subprocess.run(["launchctl", "bootstrap", f"gui/{uid}", str(path)], capture_output=True, text=True)
        if r.returncode != 0:
            out[-1]["error"] = r.stderr.strip()
    return out


def uninstall() -> list[str]:
    removed = []
    d = launch_agents_dir()
    if not d.is_dir():
        return removed
    for path in d.glob(LABEL_PREFIX + "*.plist"):
        if sys.platform == "darwin":
            subprocess.run(["launchctl", "bootout", f"gui/{os.getuid()}", str(path)], capture_output=True)
        path.unlink()
        removed.append(path.name)
    return removed


def installed() -> list[str]:
    d = launch_agents_dir()
    return sorted(p.name for p in d.glob(LABEL_PREFIX + "*.plist")) if d.is_dir() else []


# ------------------------------------------------------------------ running a job

def prompt_for(name: str) -> str:
    path = config.root() / ".claude" / "commands" / f"{name}.md"
    if not path.exists():
        raise FileNotFoundError(f"No prompt file for job '{name}' at {path}")
    text = path.read_text(encoding="utf-8")
    if text.startswith("---"):
        end = text.find("\n---", 3)
        if end != -1:
            text = text[end + 4:]
    stamp = dt.datetime.now(ZoneInfo(config.get("company.ops_timezone", "Asia/Dubai"))).strftime("%A %d %B %Y, %H:%M GST")
    return f"Scheduled run of job `{name}` at {stamp}. Nobody is watching: follow the approval matrix, never wait for answers.\n\n" + text.replace("$ARGUMENTS", "").strip()


def in_window(job: dict[str, Any], now: dt.datetime | None = None) -> bool:
    if "between" not in job:
        return True
    ops = ZoneInfo(config.get("company.ops_timezone", "Asia/Dubai"))
    now = (now or dt.datetime.now(ops)).astimezone(ops)
    a, b = job["between"]
    cur = now.strftime("%H:%M")
    return a <= cur <= b if a <= b else (cur >= a or cur <= b)


def run(name: str, *, force: bool = False, dry_run: bool = False) -> dict[str, Any]:
    js = jobs()
    if name not in js:
        raise KeyError(f"Unknown job '{name}'. Jobs: {', '.join(js)}")
    job = js[name]
    if not force:
        if (p := guard.paused(name)):
            return {"job": name, "skipped": f"paused ({p['reason'] or 'kill switch'})"}
        if not in_window(job):
            return {"job": name, "skipped": "outside its time window"}
    prompt = prompt_for(name)
    claude = os.environ.get("HH_CLAUDE_BIN") or shutil.which(config.get("runner.claude_bin", "claude"))
    cmd = [claude or "claude", "-p", prompt, *config.get("runner.extra_args", [])]
    if config.get("runner.caffeinate", True) and shutil.which("caffeinate"):
        cmd = ["caffeinate", "-i", *cmd]
    if dry_run:
        shown = ["<prompt>" if part == prompt else part for part in cmd]
        return {"job": name, "cmd": shown, "prompt": prompt}
    if not claude:
        raise RuntimeError("Claude Code (`claude`) not found on PATH. Install it and sign in first.")

    logdir = config.logs_dir() / name
    logdir.mkdir(parents=True, exist_ok=True)
    log_path = logdir / (dt.datetime.now().strftime("%Y%m%d-%H%M%S") + ".log")
    lock_path = config.state_dir() / f"{name}.lock"
    lock = open(lock_path, "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return {"job": name, "skipped": "previous run still going"}
    with store.tx() as c:
        cur = c.execute("INSERT INTO job_runs(job, started_at, log_path) VALUES (?,?,?)", (name, store.now(), str(log_path)))
        run_id = cur.lastrowid
    timeout = int(config.get("runner.timeout_minutes", 25)) * 60
    code: int
    started = time.time()
    with open(log_path, "w", encoding="utf-8") as log:
        log.write(f"# job {name} started {dt.datetime.now().isoformat()}\n")
        log.flush()
        try:
            r = subprocess.run(cmd, cwd=config.root(), stdout=log, stderr=subprocess.STDOUT, timeout=timeout,
                               env={**os.environ, "HH_HOME": str(config.root()), "HH_JOB": name})
            code = r.returncode
        except subprocess.TimeoutExpired:
            log.write(f"\n# timed out after {timeout}s\n")
            code = 124
    with store.tx() as c:
        c.execute("UPDATE job_runs SET finished_at=?, exit_code=? WHERE id=?", (store.now(), code, run_id))
    fcntl.flock(lock, fcntl.LOCK_UN)
    lock.close()
    return {"job": name, "exit_code": code, "seconds": round(time.time() - started), "log": str(log_path)}


def last_runs(limit_per_job: int = 1) -> list[dict[str, Any]]:
    out = []
    for name in jobs():
        rows = store.rows("SELECT * FROM job_runs WHERE job=? ORDER BY started_at DESC LIMIT ?", (name, limit_per_job))
        fails = store.rows("SELECT COUNT(*) AS n FROM job_runs WHERE job=? AND exit_code NOT IN (0) AND started_at>=?",
                           (name, store.now() - 86400))[0]["n"]
        last = rows[0] if rows else None
        out.append({
            "job": name, "paused": bool(guard.paused(name)),
            "last_start": dt.datetime.fromtimestamp(last["started_at"]).isoformat(timespec="minutes") if last else None,
            "last_exit": last["exit_code"] if last else None, "failures_24h": fails,
            "log": last["log_path"] if last else None,
        })
    return out

