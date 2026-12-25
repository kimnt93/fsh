#!/usr/bin/env bash
set -e

# Create or migrate the knowledge base (idempotent; migrations back it up first).
mkdir -p /app/data/backups
uv run fsh kb init >/dev/null 2>&1 || uv run fsh kb migrate >/dev/null

exec "$@"
