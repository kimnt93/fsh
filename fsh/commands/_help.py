"""The help text of argparse without colours, and the width of the terminal. `fsh --help` loads this, so it imports next to nothing."""

from __future__ import annotations

import argparse
import os
import sys

TYPE_CHECKING = False  # as in `typing`, which `fsh --help` does without
if TYPE_CHECKING:
    from typing import NoReturn


def terminal_width() -> int:
    """`COLUMNS`, else the width of the terminal, else 0."""
    try:
        if (given := int(os.getenv("COLUMNS") or 0)) > 0:
            return given
        return os.get_terminal_size(sys.__stdout__.fileno()).columns if sys.__stdout__ else 0
    except (ValueError, OSError):
        return 0


class _NoColours:
    def __getattr__(self, name: str) -> str:
        return ""


class PlainHelp(argparse.HelpFormatter):
    """Python 3.14 colours help as the environment of the process says, and loads `dataclasses` and `inspect` for it even without colours."""

    def _set_color(self, color: bool) -> None:
        self._theme, self._decolor = _NoColours(), lambda text: text


class Parser(argparse.ArgumentParser):
    """For a command that says what was typed wrong in the words of argparse. An address in them loses its password (DB-7)."""

    def error(self, message: str) -> NoReturn:
        from fsh.core.server import no_password
        super().error(no_password(message))
