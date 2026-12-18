#!/usr/bin/env bash
# HekayaHaus OS installer for macOS. Safe to run again.
#   ./install.sh          install or update
#   ./install.sh --test   also install test tools and run the test suite
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(pwd)"

say() { printf "\n\033[1m%s\033[0m\n" "$*"; }

[[ "$(uname)" == "Darwin" ]] || echo "Note: this is built for macOS. Scheduling (launchd) works only on a Mac."

say "1/5  uv (Python manager)"
if ! command -v uv >/dev/null 2>&1; then
  if command -v brew >/dev/null 2>&1; then brew install uv
  else curl -LsSf https://astral.sh/uv/install.sh | sh; export PATH="$HOME/.local/bin:$PATH"; fi
fi
uv --version

say "2/5  Python environment and packages"
if [[ "${1:-}" == "--test" ]]; then uv sync --frozen --extra dev; else uv sync --frozen; fi

say "3/5  ffmpeg (for the editing spec checks)"
if ! command -v ffmpeg >/dev/null 2>&1; then
  if command -v brew >/dev/null 2>&1; then brew install ffmpeg || echo "ffmpeg install failed: editing checks will be off."
  else echo "ffmpeg not found. Install Homebrew (https://brew.sh) then: brew install ffmpeg"; fi
else ffmpeg -version | head -1; fi

say "4/5  Claude Code"
if command -v claude >/dev/null 2>&1; then claude --version
else
  echo "Claude Code is not installed. Install it, sign in, then run ./install.sh again:"
  echo "    curl -fsSL https://claude.ai/install.sh | bash"
  echo "    claude        # sign in once, then /exit"
fi

say "5/5  Database and tool servers"
mkdir -p state logs work
"$ROOT/.venv/bin/hh" init

if [[ "${1:-}" == "--test" ]]; then
  say "Running tests"
  "$ROOT/.venv/bin/pytest" -q
fi

say "Check"
"$ROOT/.venv/bin/hh" doctor || true

cat <<'NEXT'

Next steps (README has the details):
  1. Connect the CRM to Claude Code on this Mac (README: "Connect the CRM").
  2. Edit config/hh.toml: [mail], [company] facts, [rules] internal_aliases, [crm] approver names.
  3. Run `claude` in this folder, accept the folder trust prompt, then type /setup
  4. When the dry runs look right:  .venv/bin/hh schedule install
  5. Console:  .venv/bin/hh console   ->  http://127.0.0.1:8787
NEXT
