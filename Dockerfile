# syntax=docker/dockerfile:1
#
# One image with the fsh CLI (Python, uv) and the skills (ffmpeg). Nothing in it listens to the network: `fsh dashboard`
# runs on the computer itself (docs/dashboard.md). Runtime data (data/) is never copied in: it is a volume.

# -----------------------------------------------------------
# Stage 1: Python environment (locked, no dev extras)
# -----------------------------------------------------------
FROM python:3.12-slim-bookworm AS py-builder

ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/app/.venv
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/
WORKDIR /app

COPY pyproject.toml uv.lock README.md LICENSE ./
RUN uv sync --frozen --no-dev --no-install-project
COPY fsh/ ./fsh/
RUN uv sync --frozen --no-dev

# -----------------------------------------------------------
# Stage 2: Runtime
# -----------------------------------------------------------
FROM python:3.12-slim-bookworm AS runner

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    FINSOCNET_HOME=/app \
    FSH_HOME=/app/data \
    UV_PROJECT_ENVIRONMENT=/app/.venv \
    UV_NO_SYNC=1 \
    PATH="/app/.venv/bin:$PATH"

RUN apt-get update && apt-get install -y --no-install-recommends \
        curl ca-certificates git sqlite3 ffmpeg \
    && apt-get clean && rm -rf /var/lib/apt/lists/*
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

WORKDIR /app
COPY --from=py-builder /app/.venv ./.venv
COPY pyproject.toml uv.lock README.md LICENSE AGENTS.md ./
COPY fsh/ ./fsh/
COPY migrations/ ./migrations/
COPY config/ ./config/
COPY commands/ ./commands/
COPY evals/ ./evals/
COPY assets/ ./assets/
COPY specs/ ./specs/
COPY docs/ ./docs/
COPY .agents/ ./.agents/
COPY web/dist/ ./web/dist/

COPY --chmod=0755 docker-entrypoint.sh /app/docker-entrypoint.sh
# The stack runs as the host user (compose `user:`), so everything must be readable by anyone whatever the host file modes are.
RUN mkdir -p /app/data && chmod -R a+rX /app

ENTRYPOINT ["/app/docker-entrypoint.sh"]
CMD ["sleep", "infinity"]
