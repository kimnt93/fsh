"""The helper process that keeps the model and the vectors in memory. It does not exist yet (FSH-04)."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from fsh.run import Ctx, Reply


def ask(argv: list[str], ctx: Ctx) -> Reply | None:
    """The answer of the helper process; None: run the command in this process."""
    return None
