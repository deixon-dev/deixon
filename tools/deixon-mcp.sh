#!/bin/sh
# Launch the deixon MCP server from this checkout.
#
# Resolves the repo root from this script's location so .mcp.json needs no
# machine-specific path: MCP clients that expand ${VAR} from the parent
# environment only (no ${workspaceFolder}) would otherwise fail to start it.
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PYTHONPATH="$ROOT/src" exec python3 -m deixon_engine.mcp ${1+"$@"}
