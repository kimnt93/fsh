#!/usr/bin/env bash
set -e

# Create or migrate the knowledge base (idempotent; migrations back it up first).
mkdir -p /app/data/backups
uv run fsh kb init >/dev/null 2>&1 || uv run fsh kb migrate >/dev/null

# The web UI talks to a warm local runner (python + embedding model stay loaded: ~50 ms per call instead of 1+ s).
if [ "$1" = "npm" ] && [ "${FSH_SERVE:-${FINSOCNET_SERVE:-1}}" = "1" ]; then
    fsh serve --port 8787 >/tmp/fsh-serve.log 2>&1 &
fi

exec "$@"
