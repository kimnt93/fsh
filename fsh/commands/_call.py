"""What every command module uses: the parser, the declaration of a command, and the state of one call."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

from fsh.commands import _late
from fsh.commands._help import PlainHelp
from fsh.core import config
from fsh.core.db import Connection, OperationalError, files, has, tables
from fsh.core.output import CliError, Result

if TYPE_CHECKING:
    from fsh.core.server import Server
    from fsh.run import Ctx, Vectors

_late.install()  # every group imports this file first, so also a caller that imports a group without `fsh.run` loads `embed` late


# They work on the file as a whole and print names and numbers, so they need no lock and could not work with one.
WHOLE_FILE = {("init",), ("migrate",), ("backup",), ("doctor",), ("prune",)}


# They answer with nothing but the words of one text, so for a text that the caller does not see they say so instead of answering with empty lines.
WORDS_OF = {("content", "view"), ("content", "chunks"), ("translate", "get")}


class HelpAsked(Exception):
    """`--help` was given; the text is the answer."""


class Parser(argparse.ArgumentParser):
    """Raises instead of printing and leaving the process; `width` is that of the caller's terminal."""

    def __init__(self, *args: Any, width: int = 80, **kw: Any) -> None:
        super().__init__(*args, formatter_class=lambda prog: PlainHelp(prog, width=width - 2), **kw)

    def error(self, message: str):  # type: ignore[override]
        raise CliError("USAGE", message)

    def print_help(self, file: Any = None) -> None:
        raise HelpAsked(self.format_help())


class Call:
    """One call of a command: its arguments, its caller, and the connection it opens when it needs one."""

    def __init__(self, args: argparse.Namespace, ctx: Ctx, vectors: Vectors | None, reads: bool) -> None:
        self.args = args
        self.ctx = ctx
        self.vectors = vectors  # those of the helper process; None: the ones of this process, loaded when they are needed
        self._reads = reads
        self._conn: Connection | None = None

    @property
    def db(self) -> Path | Server:
        """`--db`, else the database of the caller. The client has made a relative `--db` absolute; for others it counts as in `find_db`."""
        if not self.args.db:
            return config.db_at(self.ctx.db)
        return config.find_db(self.args.db, {"FSH_HOME": self.ctx.home}, config.CHECKOUT, Path(self.ctx.home)).path

    def conn(self, create: bool = False, require_v2: bool = True) -> Connection:
        if self._conn is None:
            if not create and not self.db.exists():
                raise CliError("NOT_FOUND", f"database {self.db} does not exist", "Create it with `fsh kb init`.")
            self._conn = self._open()
        if require_v2 and not create:
            if not has(self._conn, "agent_runs"):
                if not tables(self._conn) and not files(self._conn):
                    raise CliError("NOT_FOUND", f"there is no store of fsh on {self.db} yet", "Create it with `fsh kb init`.")
                raise CliError("CONFLICT", "database is not on the v2 schema",
                               "Run `fsh kb migrate` (a backup is taken first; confirm with the user for the real database).")
        return self._conn

    def _open(self) -> Connection:
        """For whoever asks (`ctx.caller`): an agent gets no word that the browser has read (AGT-R3)."""
        from fsh.core import outside
        if self._reads:
            return outside.opened_to_read(self.db, self.ctx.caller)
        if getattr(self.args, "words", ()) in WHOLE_FILE:
            from fsh.core.db import connect
            return connect(self.db)
        return outside.opened(self.db, self.ctx.caller)

    def withheld(self, content_id: str) -> bool:
        from fsh.core import outside
        return not outside.sees(self.ctx.caller) and outside.withheld(self.conn(), content_id)

    def run_id(self) -> int:
        from fsh.core import runs
        conn, rid = self.conn(), self.given_run()
        if rid is None:  # `resolve_run` would look into the environment of this process
            raise CliError("RUN_REQUIRED", "this command writes to the database and needs a run id",
                           "Start one with `fsh kb run start --skill <skill> --goal <goal>` and pass `--run <id>` (or set FSH_RUN_ID).")
        return runs.resolve_run(conn, rid)

    def given_run(self) -> int | None:
        return self.ctx.run_id if self.args.run is None else self.args.run

    def json(self, path: str | None) -> Any:
        """The JSON of a file, relative to the caller's folder, or of standard input (`-`)."""
        if not path:
            raise CliError("USAGE", "missing --file (use '-' for stdin)")
        try:
            if path == "-":
                text = (self.ctx.stdin or "").encode("utf-8", "surrogateescape").decode("utf-8")
            else:
                text = Path(self.ctx.cwd, path).read_text(encoding="utf-8")
            return json.loads(text)
        except FileNotFoundError:
            raise CliError("NOT_FOUND", f"file {path} not found")
        except ValueError as e:
            raise CliError("VALIDATION_ERROR", f"{path} is not valid JSON: {e}")

    def json_items(self, path: str | None) -> tuple[list[Any], bool]:
        """The items of a file that holds one or a list, and whether it was a list."""
        payload = self.json(path)
        return (payload, True) if isinstance(payload, list) else ([payload], False)

    def path(self, value: str) -> Path:
        """`data/…` in the caller's home folder, any other as `config.resolve_path` reads it."""
        p = Path(value)
        return Path(self.ctx.home, *p.parts[1:]) if p.parts[:1] == ("data",) else config.resolve_path(value)

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()


def answered(args: argparse.Namespace, call: Call) -> Any:
    """What the command answers. When a table or a column is missing because the database is older than this version, it says what to run."""
    try:
        if args.words in WORDS_OF and call._reads and call.withheld(getattr(args, "id", None) or args.content):
            from fsh.core import outside
            raise outside.error()
        return args.answer(call)
    except OperationalError as e:
        if not str(e).startswith(("no such table", "no such column")) or call._conn is None:
            raise
        from fsh.core import migrations
        if not (missing := migrations.pending(call._conn)):
            raise
        raise CliError("CONFLICT", f"the database is older than this version of fsh: {len(missing)} migration(s) are missing", "Run `fsh kb migrate` (a backup is taken first; confirm with the user for the real database).") from None


Handler = Callable[[Call], "Result | Any"]


class Leaves:
    """Declares the commands of one group. The parsed arguments name the function that answers (`answer`) and the words of the command (`words`)."""

    def __init__(self, parser: argparse.ArgumentParser, name: str, width: int) -> None:
        self._parser, self._words, self._width = parser, (name,), width
        self._verbs: Any = None

    def _add(self, name: str, dest: str, **kw: Any) -> Any:
        if self._verbs is None:
            self._verbs = self._parser.add_subparsers(dest=dest, required=True, parser_class=Parser)
        return self._verbs.add_parser(name, width=self._width, **kw)

    def leaf(self, name: str, answer: Handler, help_: str = "") -> argparse.ArgumentParser:
        p = self._add(name, "cmd" if len(self._words) == 1 else "sub", **({"help": help_} if help_ is not None else {}))
        return _common(p, answer, (*self._words, name))

    def group(self, name: str, help_: str) -> Leaves:
        """A noun below the group, such as `person link`."""
        inner = Leaves(self._add(name, "cmd", help=help_), name, self._width)
        inner._words = (*self._words, name)
        return inner

    def single(self, answer: Handler) -> argparse.ArgumentParser:
        """The group is itself the command, such as `stats`."""
        return _common(self._parser, answer, self._words)


def _common(p: argparse.ArgumentParser, answer: Handler, words: tuple[str, ...]) -> argparse.ArgumentParser:
    p.add_argument("--db", help="a database file, before every setting (`fsh home` shows which one is used, and why)")
    p.add_argument("--run", type=int, help="run id (or env FSH_RUN_ID); required by write commands")
    p.add_argument("--format", choices=["json", "text"], default="json")
    p.set_defaults(answer=answer, words=words)
    return p


def parse_json(text: str | None, what: str) -> Any:
    if text is None:
        return None
    try:
        return json.loads(text)
    except ValueError as e:
        raise CliError("USAGE", f"{what} must be valid JSON: {e}")
