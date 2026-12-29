"""For the commands that have a parser of their own and are one per process: `fsh home`, `fsh explore`, `fsh browser` and the like."""

from __future__ import annotations

import argparse
from typing import Any, Callable

from fsh.core import config, output
from fsh.core.caller import caller
from fsh.core.output import CliError, Result


class _Parser(argparse.ArgumentParser):
    def error(self, message: str):  # type: ignore[override]
        raise CliError("USAGE", message)


def _run(command: str, parser: argparse.ArgumentParser, argv: list[str], handler: Callable[[argparse.Namespace], Result | Any]) -> None:
    output.begin()
    output.setup_logging(config.log_level() if caller() != "agent" else "ERROR")  # a log line may hold an address that a page has named
    try:
        args = parser.parse_args(argv)
    except CliError as e:
        output.fail(command, e.code, e.message, e.hint)
        return
    output.run_command(f"{command}.{args.cmd}", lambda: handler(args), getattr(args, "format", "json"))
