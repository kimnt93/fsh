"""`fsh forget content:<id>` and `fsh forget person:<id>`: the one command that deletes a text, for when somebody asks for it.

Only the user does this: standard input and output must be a terminal, and the user types the id again after seeing what goes. No option, setting, pipe
or file takes the place of that. It answers in a process of its own, never in the helper process, which it ends first: that one holds vectors in memory."""

from __future__ import annotations

import argparse
import sys
from contextlib import closing
from typing import Any

from fsh.commands._script import _Parser, _run
from fsh.core.output import CliError, Result


def _some(ids: list[str], what: str) -> str:
    return f"{len(ids)} {what}" + (f": {', '.join(ids[:10])}{', …' if len(ids) > 10 else ''}" if ids else "")


def _question(it: Any, there: dict[str, Any], held: list[str]) -> str:
    """What goes and what stays, before the user types the id."""
    n = len(there["texts"])
    lines = [f"This deletes for good: {it.kind}:{it.id}"]
    if there["people"]:
        lines += [f"  {_some(there['people'], 'record(s) of this person')}, with names, rulebooks, pictures, decisions about them", f"  {_some(there['accounts'], 'account(s)')}", f"  {_some(there['sources'], 'source(s)')}",
                  f"  {there['parts_in_texts_of_others']} part(s) that they wrote or said in texts of others"]
    lines += [f"  {_some(there['texts'], 'text(s)')}", *(f"    \"{t}\"" for t in there["titles"]), *(["    (the same text under another address goes, too)"] if it.kind == "content" and n > 1 else []),
              f"  {there['quotes']} quote(s); {there['cards_without_a_quote_then']} card(s) lose their last one: they are suspended and lose their text", f"  {there['files']} file(s)",
              "It is not read again. Words that no other text has also go from notes, logs, cards and decisions.",
              "It stays: what others have written, also where it names this person or repeats these words." + (f" {_some(there['written_with_others'], 'text(s) written with others')} stay." if there["written_with_others"] else "")]
    if held:
        lines += ["Copies that fsh does not change, delete them yourself:", *(f"  {p}" for p in held)]
    return "\n".join([*lines, "There is no undo. It takes minutes on a large database, and other commands that write have to wait."])


def run(given: str) -> Result:
    if not (sys.stdin and sys.stdout and sys.stdin.isatty() and sys.stdout.isatty()):
        raise CliError("USAGE", "only the user does this, in a terminal, and types the id again", "ask the user to type this command")
    from fsh.commands.daemon import stop
    from fsh.commands.site import typed
    from fsh.core import config, forget
    from fsh.core.db import connect
    it = forget.item(given)
    if not config.db_path().is_file():
        raise CliError("NOT_FOUND", "there is no database yet")
    with closing(connect(config.db_path())) as conn:
        state = forget.begun(conn, it)
        if state:
            raise CliError("GONE", f"{given} was forgotten before", "nothing is left to do")
        if state is None:
            there = forget.look(conn, it)
            beside = [f for f in forget.backups(conn) if f not in forget.database_files(conn)]
            before = _question(it, there, forget.holding(beside, [*there["texts"], *there["people"]]))
        else:
            before = f"An earlier `fsh forget {given}` was interrupted. It is out of the tables already; this finishes the rest."
        typed(given, before)
        stop()
        done = forget.forget(conn, it)
    left = [f"{len(done[k])} {what}" for k, what in (("backups_that_still_hold_it", "backup(s) still hold it: delete them yourself, or keep them and know it"),
                                                     ("files_that_still_hold_it", "file(s) that readers or agents wrote still name it"), ("left_in_texts_of_others", "text(s) of others name it: `fsh forget content:<id>` takes one away")) if done[k]]
    return Result(done, left)


def main(argv: list[str] | None = None) -> None:
    p = _Parser(prog="fsh forget", description="Delete a text, or a person with their texts, for good, and never read them again. Only the user does this, in a terminal.")
    p.add_argument("what", metavar="content:<id>|person:<id>")
    p.set_defaults(cmd="run")
    _run("forget", p, list(sys.argv[1:] if argv is None else argv), lambda a: run(a.what))
