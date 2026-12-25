#!/usr/bin/env python3
"""Google adapter CLI (specs/05-platform-skills.md)."""

from fsh.adapters.google import Google
from fsh.core.platform import run_platform_cli

if __name__ == "__main__":
    run_platform_cli(Google())
