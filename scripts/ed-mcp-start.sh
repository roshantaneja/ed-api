#!/usr/bin/env bash
# Start the Ed MCP server from the repo root. Intended for systemd on Linux or manual SSH sessions.
# Install deps once on the server: python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
#
# For systemd, set ED_MCP_TRANSPORT=streamable-http (or sse) in the unit file and prefer
# EnvironmentFile=/path/to/.env for ED_API_KEY. Bind to 127.0.0.1 and use SSH -L to reach it.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
cd "$REPO_ROOT"

PYTHON="${REPO_ROOT}/.venv/bin/python"
if [[ ! -x "$PYTHON" ]]; then
  echo "ed-mcp-start: missing interpreter at $PYTHON" >&2
  echo "On the server run: cd \"$REPO_ROOT\" && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt" >&2
  exit 1
fi

# Optional: load .env when not using systemd EnvironmentFile (e.g. manual start over SSH)
if [[ -f "${REPO_ROOT}/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "${REPO_ROOT}/.env"
  set +a
fi

# Sensible defaults for a headless server deployment (override in systemd or export before run)
export ED_MCP_HOST="${ED_MCP_HOST:-127.0.0.1}"
export ED_MCP_PORT="${ED_MCP_PORT:-8787}"

exec "$PYTHON" "${REPO_ROOT}/ed_mcp_server.py" "$@"
