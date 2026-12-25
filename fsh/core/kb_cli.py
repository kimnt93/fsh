"""The old door to the commands of the database, for callers that import it. The code is in `fsh/commands/`."""

from __future__ import annotations

import sys

from fsh.commands.db import load_seed

__all__ = ["load_seed", "main"]


def main(argv: list[str] | None = None) -> None:
    from fsh.cli import kb
    kb(["kb", *(sys.argv[1:] if argv is None else argv)])
