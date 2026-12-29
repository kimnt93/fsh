#!/usr/bin/env bash
set -e

# Create or migrate the knowledge base (idempotent; migrations back it up first). What both say goes to the error stream: `docker compose logs`
# shows it, and the output is that of the command alone. When both fail, the command does not start.
mkdir -p /app/data/backups
uv run fsh kb init >&2 || uv run fsh kb migrate >&2

exec "$@"
