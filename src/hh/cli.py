"""hh: command line for the HekayaHaus operating system.

  hh init [--mcp-json]    create the database and register the tool servers with Claude Code
  hh doctor [--quick]     check this Mac and say how to fix what is missing
  hh serve <server>       run one MCP tool server (Claude Code starts these itself)
  hh run <job> [--force] [--dry-run]   run one scheduled job now through `claude -p`
  hh schedule install|uninstall|status|preview
  hh console [--port N]   local web console (Needs Nimit inbox, today, handoffs, jobs)
  hh approvals [--all]    list approvals;  hh approve <id> [note];  hh decline <id> [note]
  hh pause <job|sends|all> [reason];  hh resume <job|sends|all>
  hh hook pre-tool        Claude Code PreToolUse hook (send and SQL guard)
"""
from __future__ import annotations

import argparse
import importlib
import json
import sys
from pathlib import Path

from . import approvals, config, guard, store


def _print(obj) -> None:
    print(json.dumps(obj, indent=2, ensure_ascii=False, default=str))


def _server_specs(root: Path) -> dict[str, dict]:
    from .servers import SERVERS

    hh_bin = root / ".venv" / "bin" / "hh"
    if not hh_bin.exists():
        hh_bin = Path(sys.argv[0]).resolve()
    return {f"hh-{name}": {"type": "stdio", "command": str(hh_bin), "args": ["serve", name],
                           "env": {"HH_HOME": str(root)}} for name in SERVERS}


def cmd_init(args: argparse.Namespace) -> int:
    import shutil
    import subprocess

    root = config.root()
    for d in ("state", "logs", "work"):
        (root / d).mkdir(exist_ok=True)
    with store.tx():
        pass
    print(f"Database: {store.db_path()}")
    specs = _server_specs(root)
    claude = shutil.which(config.get("runner.claude_bin", "claude"))
    if claude and not args.mcp_json:
        # Local scope: registered for this folder only, no approval prompt, works in scheduled `claude -p` runs.
        failed = []
        for name, spec in specs.items():
            subprocess.run([claude, "mcp", "remove", "-s", "local", name], cwd=root, capture_output=True, text=True)
            r = subprocess.run([claude, "mcp", "add-json", "-s", "local", name, json.dumps(spec)],
                               cwd=root, capture_output=True, text=True)
            if r.returncode != 0:
                failed.append(f"{name}: {(r.stderr or r.stdout).strip()}")
        if failed:
            print("Could not register:\n  " + "\n  ".join(failed))
            return 1
        print(f"Registered {len(specs)} hh tool servers with Claude Code (local scope, this folder).")
    else:
        mcp_path = root / ".mcp.json"
        mcp_path.write_text(json.dumps({"mcpServers": specs}, indent=2) + "\n")
        print(f"Wrote {mcp_path}. Claude Code will ask once to approve these servers when you run `claude` here."
              + ("" if claude else " (Claude Code not found: install it, then run `.venv/bin/hh init` again.)"))
    print("Next: .venv/bin/hh doctor")
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    from . import doctor

    r = doctor.run(quick=args.quick)
    for c in r["checks"]:
        mark = "OK " if c["ok"] else ("!! " if c["required"] else "-- ")
        line = f"{mark} {c['check']}: {c['detail']}"
        if c["fix"]:
            line += f"\n     fix: {c['fix']}"
        print(line)
    print("\nHealthy." if r["healthy"] else "\nNot ready: fix the !! lines above.")
    return 0 if r["healthy"] else 1


def cmd_serve(args: argparse.Namespace) -> int:
    from .servers import SERVERS

    if args.server not in SERVERS:
        print(f"Unknown server. Choose: {', '.join(SERVERS)}", file=sys.stderr)
        return 2
    mod = importlib.import_module(f"hh.servers.{args.server}")
    mod.mcp.run()
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    from . import schedule

    r = schedule.run(args.job, force=args.force, dry_run=args.dry_run)
    _print(r)
    return int(r.get("exit_code", 0) or 0)


def cmd_schedule(args: argparse.Namespace) -> int:
    from . import schedule

    if args.action == "install":
        _print(schedule.install(only=args.jobs or None))
    elif args.action == "preview":
        _print(schedule.install(only=args.jobs or None, dry_run=True))
    elif args.action == "uninstall":
        _print({"removed": schedule.uninstall()})
    else:
        _print({"installed": schedule.installed(), "jobs": schedule.last_runs()})
    return 0


def cmd_console(args: argparse.Namespace) -> int:
    from . import console

    srv = console.serve(args.port)
    print(f"HekayaHaus console on http://127.0.0.1:{args.port}  (Ctrl+C to stop)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


def cmd_approvals(args: argparse.Namespace) -> int:
    _print(approvals.listing(None if args.all else "pending"))
    return 0


def cmd_decide(args: argparse.Namespace) -> int:
    r = approvals.decide(args.id, args.cmd == "approve", by="cli", note=" ".join(args.note))
    _print(r)
    return 0 if r["ok"] else 1


def cmd_pause(args: argparse.Namespace) -> int:
    if args.cmd == "pause":
        guard.kill(args.name, " ".join(args.reason) or "paused from cli")
    else:
        guard.resume(args.name)
    _print({args.cmd: args.name})
    return 0


def cmd_hook(args: argparse.Namespace) -> int:
    from . import hook

    return hook.main()


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="hh", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    i = sub.add_parser("init")
    i.add_argument("--mcp-json", action="store_true", help="write .mcp.json instead of registering with Claude Code")
    i.set_defaults(fn=cmd_init)
    d = sub.add_parser("doctor")
    d.add_argument("--quick", action="store_true")
    d.set_defaults(fn=cmd_doctor)
    s = sub.add_parser("serve")
    s.add_argument("server")
    s.set_defaults(fn=cmd_serve)
    r = sub.add_parser("run")
    r.add_argument("job")
    r.add_argument("--force", action="store_true", help="ignore kill switch and time window")
    r.add_argument("--dry-run", action="store_true")
    r.set_defaults(fn=cmd_run)
    sc = sub.add_parser("schedule")
    sc.add_argument("action", choices=["install", "uninstall", "status", "preview"])
    sc.add_argument("jobs", nargs="*")
    sc.set_defaults(fn=cmd_schedule)
    c = sub.add_parser("console")
    c.add_argument("--port", type=int, default=8787)
    c.set_defaults(fn=cmd_console)
    a = sub.add_parser("approvals")
    a.add_argument("--all", action="store_true")
    a.set_defaults(fn=cmd_approvals)
    for verb in ("approve", "decline"):
        x = sub.add_parser(verb)
        x.add_argument("id", type=int)
        x.add_argument("note", nargs="*")
        x.set_defaults(fn=cmd_decide)
    for verb in ("pause", "resume"):
        x = sub.add_parser(verb)
        x.add_argument("name")
        if verb == "pause":
            x.add_argument("reason", nargs="*")
        x.set_defaults(fn=cmd_pause)
    h = sub.add_parser("hook")
    h.add_argument("event", choices=["pre-tool"])
    h.set_defaults(fn=cmd_hook)
    args = p.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    raise SystemExit(main())
