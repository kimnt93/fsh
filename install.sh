#!/usr/bin/env bash
set -euo pipefail

# fsh Installer
# Installs the fsh command (uv tool install) and registers plugins across all AI harnesses
# (Claude Code, OMP, Pi, Hermes, OpenAI Codex, OpenClaw, DeepSeek Harness)

RED='\033[0;31m'
GREEN='\033[0;32m'
BLUE='\033[0;34m'
CYAN='\033[0;36m'
YELLOW='\033[1;33m'
BOLD='\033[1m'
NC='\033[0m' # No Color

echo -e "${CYAN}${BOLD}"
echo "=================================================================="
echo "       fsh: Multi-Platform Intelligence & Strategy Terminal"
echo "=================================================================="
echo -e "${NC}"

# Check for uv
if ! command -v uv >/dev/null 2>&1; then
    echo -e "${YELLOW}uv package manager not found. Installing uv...${NC}"
    curl -LsSf https://astral.sh/uv/install.sh | sh
    export PATH="$HOME/.local/bin:$PATH"
fi

# --local: install only what the user's own machine needs (session export), plus the optional cookie readers
LOCAL_ONLY=0
for a in "$@"; do [ "$a" = "--local" ] && LOCAL_ONLY=1; done

stop() { echo -e "${RED}$1${NC}" >&2; exit 1; }

# Where the code comes from: this checkout, the clone that an earlier installer made, or GitHub.
# Code is never put into the data folder (`fsh home` shows it).
REPO="https://github.com/kimnt93/fsh"
DATA_DIR="${FSH_HOME:-$HOME/.local/share/fsh}"
NAMED_DIR="${FSH_DIR:-${FINSOCNET_DIR:-}}"
CLONE_DIR="${NAMED_DIR:-$HOME/.local/share/finsocnet}"
SCRIPT_DIR=""
if [ -n "${BASH_SOURCE[0]:-}" ]; then SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"; fi

if [ -n "$SCRIPT_DIR" ] && grep -q '^name = "fsh"' "$SCRIPT_DIR/pyproject.toml" 2>/dev/null; then
    SOURCE_DIR="$SCRIPT_DIR"
    echo -e "${BLUE}[1/4]${NC} Using the checkout at ${BOLD}$SOURCE_DIR${NC}"
elif [ -d "$CLONE_DIR/.git" ]; then
    SOURCE_DIR="$CLONE_DIR"
    echo -e "${BLUE}[1/4]${NC} Updating the clone at ${BOLD}$SOURCE_DIR${NC}; its data/ stays in use..."
    { git -C "$SOURCE_DIR" pull --quiet --ff-only "$REPO.git" main && grep -q '^name = "fsh"' "$SOURCE_DIR/pyproject.toml"; } ||
        stop "The clone could not be updated, so the installed command and your data stay as they were. Look at: git -C $SOURCE_DIR status. Then run this again."
elif [ -f "$CLONE_DIR/data/knowledge.db" ]; then
    stop "$CLONE_DIR holds a database but is no git clone. Nothing was changed. Clone $REPO, run its install.sh, then: fsh home move --from $CLONE_DIR/data"
elif [ -n "$NAMED_DIR" ]; then
    [ "$NAMED_DIR" != "$DATA_DIR" ] || stop "$NAMED_DIR is the data folder; choose another folder for the code."
    SOURCE_DIR="$NAMED_DIR"
    echo -e "${BLUE}[1/4]${NC} Cloning $REPO to ${BOLD}$SOURCE_DIR${NC}..."
    git clone --quiet "$REPO.git" "$SOURCE_DIR"
else
    SOURCE_DIR=""
    echo -e "${BLUE}[1/4]${NC} Installing from $REPO"
fi

BIN_DIR="${BIN_DIR:-$HOME/.local/bin}"
TARGET_BIN="$BIN_DIR/fsh"
mkdir -p "$BIN_DIR"
EXTRA=""
if [ "$LOCAL_ONLY" = "1" ]; then EXTRA="[local]"; fi

# The earlier installer wrote a small script `finsocnet`. It makes room for the new command, and comes back if the installation fails.
OLD_BIN="$BIN_DIR/finsocnet"
if [ -f "$OLD_BIN" ] && [ ! -L "$OLD_BIN" ] && grep -q '^exec uv run --project .* finsocnet "\$@"$' "$OLD_BIN"; then
    mv "$OLD_BIN" "$OLD_BIN.before-fsh"
    trap 'if [ -f "$OLD_BIN.before-fsh" ]; then mv -f "$OLD_BIN.before-fsh" "$OLD_BIN"; fi' EXIT
fi

echo -e "${BLUE}[2/4]${NC} Installing the command at ${BOLD}$TARGET_BIN${NC}..."
export UV_TOOL_BIN_DIR="$BIN_DIR"
if [ -n "$SOURCE_DIR" ]; then
    uv tool install --quiet --reinstall-package fsh --editable "$SOURCE_DIR$EXTRA"
else
    uv tool install --quiet --reinstall-package fsh "fsh$EXTRA @ git+$REPO"
fi
rm -f "$OLD_BIN.before-fsh"

# In the environment of the checkout the package under its old name owns the command `finsocnet`: the next `uv sync` would remove both.
if [ -n "$SOURCE_DIR" ] && compgen -G "$SOURCE_DIR/.venv/lib/python*/site-packages/finsocnet-*.dist-info" >/dev/null; then
    { uv pip uninstall --quiet --python "$SOURCE_DIR/.venv" finsocnet && uv sync --quiet --project "$SOURCE_DIR" --inexact --reinstall-package fsh; } ||
        echo -e "${YELLOW}      Notice: run this in $SOURCE_DIR: uv sync --reinstall-package fsh${NC}"
fi
echo -e "${GREEN}      ✓ fsh is installed at $TARGET_BIN; the old name finsocnet starts the same program${NC}"

# Ensure BIN_DIR is in PATH
if [[ ":$PATH:" != *":$BIN_DIR:"* ]]; then
    echo -e "${YELLOW}      Notice: $BIN_DIR is not in your \$PATH.${NC}"
    echo "      Add this line to your ~/.bashrc or ~/.zshrc:"
    echo "        export PATH=\"\$HOME/.local/bin:\$PATH\""
fi

# Register Plugins across AI Harnesses (not needed on the machine that only exports browser sessions)
if [ "$LOCAL_ONLY" = "1" ]; then
    echo -e "${BLUE}[3/4]${NC} --local: skipping harness registration. Next: fsh session init-local --recipient age1… --remote user@host --remote-path /srv/finsocnet"
else
    echo -e "${BLUE}[3/4]${NC} Registering fsh plugins across AI Harnesses..."
    "$TARGET_BIN" install all
fi

# Verification
echo -e "${BLUE}[4/4]${NC} Verifying installation..."
"$TARGET_BIN" home --ui

echo -e "\n${CYAN}${BOLD}Installation Complete!${NC}\n"
echo -e "You can now run:"
echo -e "  ${BOLD}fsh kb init${NC}                      # Create the database in the home folder (v2 schema, vocabulary seed)"
echo -e "  ${BOLD}fsh${NC}                              # Knowledge base summary"
echo -e "  ${BOLD}fsh tui${NC}                          # Terminal UI: cards, persons, gaps, sessions"
echo -e "  ${BOLD}fsh strategy minervini${NC}           # A person's rulebook"
echo -e "  ${BOLD}fsh session export${NC}               # (your own machine) export logged-in browser sessions"
echo -e "  ${BOLD}/finsocnet:search <question>${NC}           # Slash command inside Claude Code, OMP, Pi, Codex, Hermes, OpenClaw"
echo ""
