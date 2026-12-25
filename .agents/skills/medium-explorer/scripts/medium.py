#!/usr/bin/env python3
"""Medium adapter CLI (specs/05-platform-skills.md)."""

from fsh.adapters.medium import Medium
from fsh.core.platform import run_platform_cli

if __name__ == "__main__":
    run_platform_cli(Medium())
