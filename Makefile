# fsh Makefile
# Multi-Platform Financial Intelligence & Strategy Network

.PHONY: help verify install web-build docker-build docker-up docker-down docker-logs docker-restart docker-ps db-init db-stats db-doctor clean

SHELL := /bin/bash

# Default target
help:
	@echo "=================================================================="
	@echo "    fsh: Multi-Platform Intelligence & Strategy Stack       "
	@echo "=================================================================="
	@echo "Checks:"
	@echo "  make verify         - Lock file, all tests (PYTEST_JOBS=3 at a time) and the start time, as CI runs them"
	@echo ""
	@echo "Local Installation:"
	@echo "  make install        - Install Python CLI and register harnesses"
	@echo ""
	@echo "Dashboard (fsh dashboard):"
	@echo "  make web-build      - Build its page again after a change in web/ (needs Node; the built page is committed)"
	@echo ""
	@echo "Docker Stack:"
	@echo "  make docker-build   - Build container image (fsh:latest)"
	@echo "  make docker-up      - Start the container with the CLI in background via docker compose"
	@echo "  make docker-down    - Stop and remove containers"
	@echo "  make docker-logs    - Follow container logs"
	@echo "  make docker-restart - Restart the container stack"
	@echo "  make docker-ps      - Check status of running containers"
	@echo ""
	@echo "Database & Knowledge Engine:"
	@echo "  make db-init        - Make the database, or bring it up to date (fsh home shows which one)"
	@echo "  make db-stats       - Display database statistics and metrics"
	@echo "  make db-doctor      - Run database integrity and health check"
	@echo "  make clean          - Remove temporary caches and build artifacts"
	@echo "=================================================================="

# -------------------------------------------------------------
# Checks
# -------------------------------------------------------------

PYTEST_JOBS ?= 3

verify:
	uv lock --check
	uv run --locked pytest -n $(PYTEST_JOBS) --dist loadgroup
	uv run --locked python bench/cli_speed.py --check ci

# -------------------------------------------------------------
# Local Installation
# -------------------------------------------------------------

install:
	@echo "==> Running fsh installer..."
	./install.sh
	@echo "==> Local installation complete."

# -------------------------------------------------------------
# Dashboard
# -------------------------------------------------------------

web-build:
	$(MAKE) -C web build

# -------------------------------------------------------------
# Docker Operations
# -------------------------------------------------------------

docker-build:
	@echo "==> Building Docker image..."
	docker compose build

docker-up:
	@echo "==> Starting fsh stack in detached mode..."
	docker compose up -d
	@echo "==> Stack is up: docker compose exec worker uv run fsh stats"

docker-down:
	@echo "==> Stopping fsh stack..."
	docker compose down

docker-logs:
	docker compose logs -f

docker-restart:
	@echo "==> Restarting fsh stack..."
	docker compose restart

docker-ps:
	docker compose ps

# -------------------------------------------------------------
# Database & CLI
# -------------------------------------------------------------

db-init:
	@echo "==> Initializing SQLite knowledge base..."
	uv run fsh kb init

db-stats:
	@echo "==> Fetching database statistics..."
	uv run fsh kb stats

db-doctor:
	@echo "==> Running database doctor diagnostic check..."
	uv run fsh kb doctor

clean:
	@echo "==> Cleaning cache directories and build artifacts..."
	rm -rf web/.gallery web/test-results web/node_modules/.vite
	rm -rf __pycache__ fsh/__pycache__
	find . -type d -name "__pycache__" -exec rm -rf {} +
	@echo "==> Clean complete."
