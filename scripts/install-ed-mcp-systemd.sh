#!/usr/bin/env bash
# Install/update systemd service for Ed MCP. Run ON THE SERVER (often after rsync/scp over SSH).
#
# Usage:
#   sudo ./scripts/install-ed-mcp-systemd.sh /opt/ed-api [service-user]
#
# Example:
#   rsync -avz ./ed-api/ server:/opt/ed-api/
#   ssh server 'cd /opt/ed-api && sudo ./scripts/install-ed-mcp-systemd.sh /opt/ed-api $USER'

set -euo pipefail

REPO="${1:?Usage: $0 /path/to/ed-api [linux-user]}"
RUN_AS="${2:-www-data}"

if [[ "$(uname -s)" != "Linux" ]]; then
  echo "This script only configures systemd (Linux)." >&2
  exit 1
fi

THIS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SRC_UNIT="${THIS_DIR}/../deploy/ed-mcp.service"
DST_UNIT="/etc/systemd/system/ed-mcp.service"

if [[ ! -f "$SRC_UNIT" ]]; then
  echo "Missing unit template: $SRC_UNIT" >&2
  exit 1
fi

if [[ "${EUID:-0}" -ne 0 ]]; then
  echo "Run with sudo." >&2
  exit 1
fi

TMP="$(mktemp)"
sed -e "s|WorkingDirectory=/opt/ed-api|WorkingDirectory=${REPO}|g" \
    -e "s|EnvironmentFile=-/opt/ed-api/.env|EnvironmentFile=-${REPO}/.env|g" \
    -e "s|ExecStart=/opt/ed-api/scripts/ed-mcp-start.sh|ExecStart=${REPO}/scripts/ed-mcp-start.sh|g" \
    -e "s|^User=.*|User=${RUN_AS}|" \
    -e "s|^Group=.*|Group=${RUN_AS}|" \
    "$SRC_UNIT" >"$TMP"
install -m 0644 "$TMP" "$DST_UNIT"
rm -f "$TMP"

chmod +x "${REPO}/scripts/ed-mcp-start.sh" || true

systemctl daemon-reload
systemctl enable ed-mcp.service
systemctl restart ed-mcp.service

echo "Installed ${DST_UNIT}"
systemctl --no-pager status ed-mcp.service
