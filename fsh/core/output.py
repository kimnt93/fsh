"""JSON envelope, exit codes and the command runner (specs/00-conventions.md §3).

`answer` runs a command and returns its text; it keeps nothing between calls, so several can run at a time in one process. `emit`, `fail`
and `run_command` print, for the scripts that are one command per process; only they use the state of this module."""

from __future__ import annotations

import json
import os
import re
import sys
import time
from typing import TYPE_CHECKING, Any, Callable, NamedTuple

from fsh.core import config

if TYPE_CHECKING:
    from rich.console import RenderableType

EXIT_CODES: dict[str, int] = {
    "INTERNAL": 1,
    "USAGE": 2,
    "RUN_REQUIRED": 2,
    "UNSUPPORTED": 2,
    "URL_REFUSED": 2,
    "CLICK_REFUSED": 2,
    "AGENT_REFUSED": 2,
    "TEXT_LOCKED": 2,
    "LOGIN_REQUIRED": 3,
    "LOGIN_EXPIRED": 3,
    "CHECKPOINT": 3,
    "WITH_USER": 3,
    "SITE_OFF": 3,
    "SITE_STOPPED": 3,
    "HANDOVER": 3,
    "RATE_LIMITED": 4,
    "BUDGET_EXHAUSTED": 4,
    "LIMIT_REACHED": 4,
    "SITE_BUSY": 4,
    "NOT_FOUND": 5,
    "GONE": 5,
    "VALIDATION_ERROR": 6,
    "VOCAB_UNKNOWN": 6,
    "QUOTE_NOT_FOUND": 6,
    "GRAMMAR_ERROR": 6,
    "REVIEW_INCOMPLETE": 6,
    "SKILL_INVALID": 6,
    "BLOCKED": 6,
    "LAYOUT_CHANGED": 6,
    "SESSION_VALUE": 6,
    "BROWSER_UNAVAILABLE": 7,
    "BROWSER_MISSING": 7,
    "AGENT_MISSING": 7,
    "GUARD_OFF": 7,
    "CONFLICT": 8,
}


class CliError(Exception):
    """Raised by commands; the runner turns it into a failure envelope."""

    def __init__(
        self,
        code: str,
        message: str,
        hint: str | None = None,
        retry_after_sec: int | None = None,
        details: list[dict[str, Any]] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.hint = hint
        self.retry_after_sec = retry_after_sec
        self.details = details


class Result:
    """What a command returns: data plus optional warnings and meta."""

    def __init__(self, data: Any = None, warnings: list[str] | None = None, meta: dict[str, Any] | None = None) -> None:
        self.data = data
        self.warnings = [] if warnings is None else warnings
        self.meta = {} if meta is None else meta


# --- the text of an answer ------------------------------------------------------------------------------

class Look(NamedTuple):
    """How an answer is written: `fmt` json or text (indented), or `ui`, drawn for a terminal of `width` columns (0: not known)."""

    fmt: str = "json"
    ui: bool = False
    width: int = 0


def _dump(obj: dict[str, Any], fmt: str) -> str:
    if fmt == "text":
        return json.dumps(obj, ensure_ascii=False, indent=2, default=str) + "\n"
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), default=str) + "\n"


def success(command: str, res: Result, look: Look, elapsed: int) -> str:
    if look.ui:
        return _draw(_success_parts(command, res.data, res.warnings, (res.meta or {"elapsed_ms": elapsed}).get("elapsed_ms")), look.width)
    return _dump({"ok": True, "command": command, "data": res.data, "warnings": res.warnings, "meta": {"elapsed_ms": elapsed, **res.meta}}, look.fmt)


def failure(command: str, e: CliError, look: Look, elapsed: int) -> str:
    from fsh.core.server import no_password  # an error can repeat what was typed, and that can be an address with its password (DB-7)
    e = CliError(e.code, no_password(e.message), e.hint and no_password(e.hint), e.retry_after_sec, e.details)
    if look.ui:
        return _draw(_failure_parts(command, e), look.width)
    error: dict[str, Any] = {"code": e.code, "message": e.message, "hint": e.hint, "retry_after_sec": e.retry_after_sec}
    if e.details is not None:
        error["details"] = e.details
    return _dump({"ok": False, "command": command, "error": error, "warnings": [], "meta": {"elapsed_ms": elapsed}}, look.fmt)


def _success_parts(command: str, data: Any, warnings: list[str], elapsed: int | None) -> list[RenderableType]:
    from rich.align import Align
    from rich.rule import Rule
    from rich.text import Text

    from fsh.core import ui
    listed = data.get("items") if isinstance(data, dict) else None
    of_platform = isinstance(listed, list) and listed and isinstance(listed[0], dict) and "ref" in listed[0]
    draw = ui.ROUTES.get(command) or (ui.r_items if of_platform else ui.r_generic)
    return [Rule(Text(f" {command} ", style="bold"), style="dim", align="left"), *draw(data), *[Text(f"! {w}", style="yellow") for w in warnings],
            *([Align.right(Text(f"{elapsed} ms", style="dim"))] if elapsed is not None else [])]


def _failure_parts(command: str, e: CliError) -> list[RenderableType]:
    from rich.console import Group
    from rich.panel import Panel
    from rich.text import Text
    lines = [Text(e.message, style="bold red")]
    if e.hint:
        lines.append(Text(f"→ {e.hint}", style="yellow"))
    if e.retry_after_sec:
        lines.append(Text(f"retry after {e.retry_after_sec}s", style="dim"))
    lines += [Text(f"  {d.get('path', '')}  {d.get('problem', '')}", style="dim") for d in e.details or []]
    return [Panel(Group(*lines), title=f"{command} · {e.code}", border_style="red")]


def _draw(parts: list[RenderableType], width: int) -> str:
    """Always with colours, because only the process that prints knows whether they are wanted (`for_stdout`)."""
    from io import StringIO

    from rich.console import Console
    out = StringIO()
    console = Console(file=out, width=max(width or 120, 100), height=25, force_terminal=True, color_system="256", highlight=False, _environ={})
    for part in parts:
        console.print(part)
    return out.getvalue()


def answer(command: str, func: Callable[[], Result | Any], look: Look, started: float) -> tuple[int, str, str]:
    """Run `func`; its exit code, exactly one envelope (or its drawing), and what belongs on standard error."""
    def elapsed() -> int:
        return int((time.monotonic() - started) * 1000)

    try:
        res = func()
        return 0, success(command, res if isinstance(res, Result) else Result(res), look, elapsed()), ""
    except CliError as e:
        return EXIT_CODES.get(e.code, 1), failure(command, e, look, elapsed()), ""
    except Exception as e:  # noqa: BLE001 - last resort: still answer with an envelope
        import traceback

        from fsh.core.server import no_password
        internal = CliError("INTERNAL", f"{type(e).__name__}: {e}", "see traceback on stderr")
        return EXIT_CODES["INTERNAL"], failure(command, internal, look, elapsed()), no_password(traceback.format_exc())


# --- one command per process ----------------------------------------------------------------------------

_started = time.monotonic()
_UI = config.setting("UI") == "1"


def setup_logging(level: str = "INFO") -> None:
    import logging
    logging.basicConfig(
        stream=sys.stderr,
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(levelname)s %(name)s: %(message)s",
    )


def take_ui(argv: list[str]) -> list[str]:
    """Remove the global `--ui` flag from `argv` (and from sys.argv when it is that list) and switch terminal rendering on."""
    global _UI
    if "--ui" in argv:
        _UI = True
        argv = [a for a in argv if a != "--ui"]
    return argv


def ui_enabled() -> bool:
    return _UI


def begin() -> None:
    global _started
    _started = time.monotonic()
    if "--ui" in sys.argv[1:]:  # scripts run directly (platform skills): the flag is global, parsers never see it
        sys.argv[:] = [sys.argv[0], *take_ui(sys.argv[1:])]


def for_stdout(text: str) -> str:
    """The text of an answer as this process prints it: colours only on a terminal that shows them, or when `FSH_UI_COLOR` is set."""
    if "\x1b" not in text:
        return text
    shows = sys.stdout.isatty() and os.getenv("TERM", "").lower() not in ("dumb", "unknown") and not os.getenv("NO_COLOR")
    return text if shows or config.setting("UI_COLOR") else re.sub(r"\x1b\[[0-9;]*m", "", text)


def _look(fmt: str) -> Look:
    from fsh.commands._help import terminal_width
    return Look(fmt, _UI, terminal_width() if _UI else 0)


def _print(text: str) -> None:
    sys.stdout.write(for_stdout(text))
    sys.stdout.flush()


def emit(command: str, data: Any, warnings: list[str] | None = None, meta: dict[str, Any] | None = None, fmt: str = "json") -> None:
    """Print the success envelope (exactly one JSON object on stdout), or the `--ui` rendering of it."""
    _print(success(command, Result(data, warnings, meta), _look(fmt), int((time.monotonic() - _started) * 1000)))


def fail(
    command: str,
    code: str,
    message: str,
    hint: str | None = None,
    retry_after_sec: int | None = None,
    details: list[dict[str, Any]] | None = None,
    fmt: str = "json",
) -> "None":
    """Print the failure envelope and exit with the mapped code."""
    _print(failure(command, CliError(code, message, hint, retry_after_sec, details), _look(fmt), int((time.monotonic() - _started) * 1000)))
    sys.exit(EXIT_CODES.get(code, 1))


def run_command(command: str, func: Callable[[], Result | Any], fmt: str = "json") -> None:
    """Run `func`, emitting exactly one envelope; exits non-zero on failure."""
    code, out, err = answer(command, func, _look(fmt), _started)
    sys.stderr.write(err)
    _print(out)
    if code:
        sys.exit(code)
