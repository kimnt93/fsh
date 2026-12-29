"""Run one command of the database for a caller and return what it answers.

`run` prints nothing, reads no standard input and keeps nothing between calls, so several can run at a time in one process, each with its
own `Ctx` and its own connection."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, NamedTuple

from fsh.commands import _late

if TYPE_CHECKING:
    import argparse

    from fsh.core.embed import Vectors

# The client imports this file for `Ctx` and `READS` before it asks the helper process, so what only `run` needs is imported there.
_late.install()  # before anything imports `fsh.core.cards`, which imports `embed`


class Ctx(NamedTuple):
    """All a command knows of its caller; it reads no environment variable."""

    db: str  # the database file, absolute; `--db` in the command goes first
    home: str  # the home folder: `data/…` in a path
    cwd: str  # a relative `--file` counts from here
    provider: str  # embedding provider and model; "" is what config/embedding.yaml says
    model: str
    run_id: int | None  # the run of a write; `--run` goes first
    ui: bool  # drawn for a terminal, with colours, instead of JSON
    width: int  # columns of the caller's terminal, 0 when it has none
    now: str  # 2026-12-25T10:00:00Z
    stdin: str | None  # what `-` stands for; None when the command does not ask (`wants_stdin`)
    caller: str = "agent"  # who asks: `person`, `session`, and everything else is an agent (`fsh/core/outside.py`)


class Reply(NamedTuple):
    code: int
    out: str
    err: str


# The commands that change nothing. A command that is not here is a write; so is one that writes a file, hands out work or repairs.
READS: frozenset[tuple[str, ...]] = frozenset({
    ("stats",), ("audit",), ("query",), ("schema",), ("taxonomy",), ("search",), ("graph",), ("timeline",),
    ("run", "list"), ("lesson", "list"), ("feedback", "list"),
    ("source", "get"), ("source", "list"),
    ("content", "get"), ("content", "view"), ("content", "chunks"), ("content", "list"), ("content", "search"),
    ("vocab", "lookup"), ("vocab", "list"),
    ("card", "validate"), ("card", "candidates"), ("card", "search"), ("card", "get"), ("card", "list"),
    ("decision", "list"),
    ("person", "candidates"), ("person", "get"), ("person", "list"), ("person", "classes"), ("person", "coverage"), ("person", "cards"), ("person", "merges"),
    ("review", "list"),
    ("person", "link", "list"), ("person", "appearance", "list"), ("person", "avatar", "list"),
    ("rulebook", "get"), ("rulebook", "list"),
    ("queue", "list"), ("gap", "list"), ("history", "pending"),
    ("seen", "check"), ("seen", "list"), ("seen", "stats"),
    ("embed", "status"), ("embed", "query"),
    ("translate", "pending"), ("translate", "detect-pending"), ("translate", "get"),
})


def _named(argv: list[str]) -> list[str]:
    """The command without `kb`, and a person's rulebook by its new name: only behind `kb` does `skill` still mean it."""
    old = argv[:1] == ["kb"]
    words = argv[1:] if old else list(argv)
    return ["rulebook", *words[1:]] if old and words[:1] == ["skill"] else words


def reads(argv: list[str]) -> bool:
    """Is this command listed in `READS`?"""
    words = _named(argv)
    return any(tuple(words[:n]) in READS for n in (1, 2, 3))


def _parse(argv: list[str], width: int) -> argparse.Namespace:
    from fsh import commands
    from fsh.core.output import CliError
    words = _named(argv)
    if words[:1] == ["skill"]:
        raise CliError("USAGE", "unknown command 'skill'", "a person's rulebook is `fsh rulebook …`; `fsh skill list` stands alone")
    if words[:1] == ["rulebook"]:
        words[0] = "skill"  # the parser, its help and the answers keep the name
    if words and words[0] in commands.TABLE:
        return commands.parser_of(words[0], width).parse_args(words[1:])
    return commands.whole_parser(width, fill=words[:1] == ["--"]).parse_args(words)


def wants_stdin(argv: list[str]) -> bool:
    """Does the command read standard input? Only a `-` as the file of its JSON says so."""
    if not any(a == "-" or a.endswith("=-") for a in argv):
        return False
    from fsh.commands._call import HelpAsked
    from fsh.core.output import CliError
    try:
        args = _parse(argv, 80)
    except (CliError, HelpAsked):
        return False
    return "-" in (getattr(args, "file", None), getattr(args, "query_card", None)) and args.words != ("person", "avatar", "add")


def run(argv: list[str], ctx: Ctx, vectors: Vectors | None = None) -> Reply:
    """`argv` is the command with or without a leading `kb`."""
    started = time.monotonic()
    from fsh.commands._call import Call, HelpAsked, answered
    from fsh.core.output import EXIT_CODES, CliError, Look, answer, failure
    look = Look("text" if "--format" in argv and argv[argv.index("--format") + 1:][:1] == ["text"] else "json", ctx.ui, ctx.width)
    try:
        args = _parse(argv, ctx.width or 80)
    except HelpAsked as e:
        return Reply(0, str(e), "")
    except CliError as e:
        return Reply(EXIT_CODES[e.code], failure("kb", e, look, 0), "")
    call = Call(args, ctx, vectors, reads(argv))
    try:
        return Reply(*answer("kb." + ".".join(args.words), lambda: answered(args, call), look, started))
    finally:
        call.close()
