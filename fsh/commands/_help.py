"""The help text of argparse without colours."""

from __future__ import annotations

import argparse


class _NoColours:
    def __getattr__(self, name: str) -> str:
        return ""


class PlainHelp(argparse.HelpFormatter):
    """Python 3.14 colours help as the environment of the process says, and loads `dataclasses` and `inspect` for it even without colours."""

    def _set_color(self, color: bool) -> None:
        self._theme, self._decolor = _NoColours(), lambda text: text
