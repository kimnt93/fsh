#!/usr/bin/env python3
"""LinkedIn adapter CLI (specs/05-platform-skills.md)."""

from fsh.adapters.social import LinkedIn
from fsh.core.platform import run_platform_cli

if __name__ == "__main__":
    run_platform_cli(LinkedIn())
