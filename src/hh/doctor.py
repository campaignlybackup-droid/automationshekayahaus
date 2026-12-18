"""`hh doctor`: checks that everything this Mac needs is in place, and says how to fix what is not."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from typing import Any

from . import config, media, schedule, store


def _check(name: str, ok: bool, detail: str = "", fix: str = "", required: bool = True) -> dict[str, Any]:
    return {"check": name, "ok": ok, "detail": detail, "fix": "" if ok else fix, "required": required}


def _registration_check(root) -> dict[str, Any]:
    """hh servers registered for this folder (Claude Code local scope in ~/.claude.json, or a .mcp.json)."""
    from pathlib import Path

    from .servers import SERVERS

    want = {f"hh-{n}" for n in SERVERS}
    found: dict[str, Any] = {}
    cj = Path.home() / ".claude.json"
    if cj.exists():
        try:
            proj = json.loads(cj.read_text()).get("projects", {}).get(str(root), {})
            found.update(proj.get("mcpServers", {}))
        except ValueError:
            pass
    mj = root / ".mcp.json"
    if mj.exists():
        try:
            found.update(json.loads(mj.read_text()).get("mcpServers", {}))
        except ValueError:
            pass
    have = want & set(found)
    bad = [k for k in have if not Path(found[k].get("command", "")).exists()]
    ok = have == want and not bad
    detail = f"{len(have)} of {len(want)} registered" + (f"; command missing for {sorted(bad)}" if bad else "")
    return _check("tool servers registered", ok, detail, "Run `.venv/bin/hh init` (after installing Claude Code).")


def run(quick: bool = False) -> dict[str, Any]:
    root = config.root()
    out: list[dict[str, Any]] = []
    out.append(_check("python", sys.version_info >= (3, 11), sys.version.split()[0], "Run ./install.sh (uv installs Python 3.12)."))
    try:
        config.reload()
        out.append(_check("config", True, str(config.config_path())))
    except Exception as e:
        out.append(_check("config", False, str(e), "Fix the TOML syntax in config/hh.toml."))
    try:
        with store.tx() as c:
            c.execute("SELECT 1")
        out.append(_check("database", True, str(store.db_path())))
    except Exception as e:
        out.append(_check("database", False, str(e), "Check that state/ is writable."))

    out.append(_registration_check(root))
    trusted = False
    try:
        from pathlib import Path as _P

        cj = _P.home() / ".claude.json"
        if cj.exists():
            trusted = bool(json.loads(cj.read_text()).get("projects", {}).get(str(root), {}).get("hasTrustDialogAccepted"))
    except ValueError:
        pass
    out.append(_check("folder trusted in Claude Code", trusted, str(root),
                      "Run `claude` in this folder once and accept the trust prompt (connectors and hooks need it)."))

    settings = root / ".claude" / "settings.json"
    hooked = settings.exists() and "hh hook pre-tool" in settings.read_text()
    out.append(_check("send guard hook", hooked, ".claude/settings.json", "Restore .claude/settings.json from the repo."))

    claude = shutil.which(config.get("runner.claude_bin", "claude"))
    ver = ""
    if claude:
        try:
            ver = subprocess.run([claude, "--version"], capture_output=True, text=True, timeout=20).stdout.strip()
        except Exception as e:
            ver = f"error: {e}"
    out.append(_check("claude code", bool(claude), ver or "not found",
                      "Install Claude Code (curl -fsSL https://claude.ai/install.sh | bash), then run `claude` once to sign in."))

    if claude and not quick:
        crm = config.get("crm.server_name", "agency-crm")
        try:
            r = subprocess.run([claude, "mcp", "list"], capture_output=True, text=True, timeout=120, cwd=root)
            listed = r.stdout + r.stderr
            found = any(line.split(":")[0].strip() == crm for line in listed.splitlines())
            out.append(_check(f"CRM connector ({crm})", found, "listed by `claude mcp list`" if found else "not listed",
                              "Add the agency-crm server to Claude Code on this Mac (see README, 'Connect the CRM')."))
            from .servers import SERVERS

            lines = {ln.split(":")[0].strip(): ln for ln in listed.splitlines() if ":" in ln}
            down = [f"hh-{n}" for n in SERVERS if "Connected" not in lines.get(f"hh-{n}", "")]
            out.append(_check("hh servers connect in Claude Code", not down,
                              "all connected" if not down else f"not connected: {', '.join(down)}",
                              "Run `.venv/bin/hh init`, then `claude mcp list` to see the error."))
        except Exception as e:
            out.append(_check(f"CRM connector ({crm})", False, str(e), "Run `claude mcp list` yourself to see the error."))

    t = media.tools()
    out.append(_check("ffmpeg / ffprobe", all(t.values()), str(t), "brew install ffmpeg", required=False))

    user = config.get("mail.username", "")
    if user and config.get("mail.smtp_host"):
        has_item = False
        if shutil.which("security"):
            r = subprocess.run(["security", "find-generic-password", "-s", config.get("mail.keychain_service", "hh-mail"),
                                "-a", user], capture_output=True, text=True)
            has_item = r.returncode == 0
        out.append(_check("mail password in Keychain", has_item, user,
                          f"security add-generic-password -s {config.get('mail.keychain_service', 'hh-mail')} -a {user} -w",
                          required=False))
    else:
        out.append(_check("mail settings", False, "smtp_host / username empty",
                          "Fill [mail] in config/hh.toml to let agents send email (WhatsApp works without it).",
                          required=False))

    if sys.platform == "darwin":
        inst = schedule.installed()
        out.append(_check("schedules (launchd)", bool(inst), f"{len(inst)} of {len(schedule.jobs())} jobs installed",
                          "Run `.venv/bin/hh schedule install` when you are ready for runs to fire.", required=False))
    healthy = all(c["ok"] for c in out if c["required"])
    return {"healthy": healthy, "checks": out}
