"""Who asks: the person at this computer, a locked session of fsh, or an agent program (contract C9; IMP-R2).

A person sits at a terminal, and no agent program stands above the command. Three things are looked at: the marks that agent programs put into the
environment of the shells they open, the processes above this one up to the first, and the terminal. Whatever cannot be read counts as an agent.

What this sees and what not. With ssh and in a terminal window the way leads through the shell to the program that opened it. In tmux it ends at the
server of tmux: a server that an agent has started carries the mark of that agent, and so counts as one. A program that runs under the same user name
can take the marks away and imitate a terminal, or type into the tmux of the user; this is no lock against it (ADR-007)."""

from __future__ import annotations

import os
import re
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Iterator, Literal, Mapping, NamedTuple, Sequence

Caller = Literal["person", "session", "agent"]

MARKS = ("CLAUDECODE", "CODEX_THREAD_ID", "PI_CODING_AGENT", "OMPCODE", "OPENCLAW_SHELL", "HERMES_SESSION_ID")
# How the programs are called, and the folders in which their packages lie. A folder can have any name, so only names that nobody else uses are here.
PROGRAMS = frozenset("claude claude-code codex pi omp openclaw hermes hermes-agent".split())
PACKAGES = frozenset("claude-code codex-cli pi-coding-agent oh-my-pi openclaw hermes-agent".split())
# These run a program that is a file or a module: that one counts, not they.
RUNNERS = re.compile(r"(?:node|nodejs|bun|deno|python|pypy|ruby|perl|uv|uvx|npx|bunx|tsx|env|sh|bash|dash|zsh|fish|ksh)[\d.]*")
WITH_VALUE = frozenset(("-r", "--require", "--import", "--loader", "--experimental-loader", "--env-file", "-X", "-W", "--conditions", "-C", "--project", "--directory"))
NO_SCRIPT = frozenset(("-c", "-e", "-p", "--eval", "--print"))  # a text follows: no word of it is a program

_session: ContextVar[bool] = ContextVar("fsh_locked_session", default=False)


class Process(NamedTuple):
    parent: int
    comm: str  # the short name
    args: tuple[str, ...]
    exe: str  # "": it belongs to another user


class Seen(NamedTuple):
    """What is known of the caller. `above` is None when the way up could not be followed to its end."""

    marks: tuple[str, ...]
    above: Sequence[Process] | None
    leader_above: bool  # the shell that opened this terminal still stands above
    terminal: bool


@contextmanager
def locked_session() -> Iterator[None]:
    """Only the part of fsh that serves the tools of a locked session enters this, in its own process. No setting and no command does."""
    token = _session.set(True)
    try:
        yield
    finally:
        _session.reset(token)


def _name(path: str) -> str:
    return re.sub(r"\.(?:js|mjs|cjs|ts|py|exe|sh)$", "", path.rstrip("/").rpartition("/")[2].lower())


def _is_agent(path: str) -> bool:
    folders = path.lower().split("/")[:-1]
    if len(folders) > 2 and folders[1] in ("home", "users"):  # a user can be called anything
        folders = folders[3:]
    return _name(path) in PROGRAMS or any(f in PACKAGES for f in folders)


def _script(args: Sequence[str]) -> str:
    """The file or module that `node …`, `python …` or `sh …` runs, or ""."""
    rest = iter(args[1:])
    for a in rest:
        if a in NO_SCRIPT:
            return ""
        if a in ("-m", "--module"):
            return next(rest, "").replace(".", "/")
        if a in WITH_VALUE:
            next(rest, "")
        elif not a.startswith("-") and not re.fullmatch(r"\w+=.*", a) and a not in ("run", "x", "exec", "tool"):
            return a
    return ""


def agent_program(p: Process) -> bool:
    """Is this process an agent program? The program that runs counts, not a word on its command line: `vim claude-notes.txt` is none."""
    first = p.args[0] if p.args else ""
    if p.comm.lower() in PROGRAMS or _is_agent(p.exe) or _is_agent(first.split(" ")[0].lstrip("-")):
        return True
    runs = _name(p.exe) if p.exe else _name(first.lstrip("-"))
    if RUNNERS.fullmatch(runs) or RUNNERS.fullmatch(_name(first.lstrip("-"))):
        script = _script(p.args)
        if not _is_agent(script) and script:  # a link in a folder of programs can have any name
            script = os.path.realpath(script) if "/" in script else script
        return bool(script) and _is_agent(script)
    return False


def judge(seen: Seen, session: bool = False) -> tuple[Caller, str]:
    """Pure. Who it is, and why it is no person."""
    if session:
        return "session", "this is a locked session of fsh"
    if seen.marks:
        return "agent", f"an agent program has opened this shell ({seen.marks[0]} is set)"
    if seen.above is None:
        return "agent", "the programs above this command cannot be read"
    if any(agent_program(p) for p in seen.above):
        return "agent", "an agent program stands above this command"
    if not seen.terminal:
        return "agent", "this is no terminal"
    if not seen.leader_above:
        return "agent", "the shell that opened this terminal does not stand above this command"
    return "person", ""


def _process(pid: int) -> Process | None:
    at = Path("/proc", str(pid))
    try:
        stat = (at / "stat").read_text(encoding="utf-8", errors="replace")
        args = tuple(os.fsdecode(a) for a in (at / "cmdline").read_bytes().split(b"\0") if a)
    except OSError:
        return None
    try:
        exe = os.readlink(at / "exe").removesuffix(" (deleted)")
    except OSError:
        exe = ""
    comm, _, rest = stat.partition("(")[2].rpartition(")")
    return Process(int(rest.split()[1]), comm, args, exe)


def _above(pid: int) -> tuple[list[int], list[Process]] | None:
    """The processes above this one, up to the first of the computer."""
    pids: list[int] = []
    found: list[Process] = []
    own = _process(pid)
    at = own.parent if own else 0
    while True:
        if at <= 0 or at in pids or len(pids) > 200 or (p := _process(at)) is None:
            return None  # a parent in another world of processes, a circle, or one that has just ended
        pids.append(at)
        found.append(p)
        if at == 1:
            return pids, found
        at = p.parent


def look(environment: Mapping[str, str] | None = None) -> Seen:
    env = os.environ if environment is None else environment
    way = _above(os.getpid())
    try:
        os.close(os.open("/dev/tty", os.O_RDWR | os.O_NOCTTY | os.O_CLOEXEC))
        terminal = True
    except OSError:
        terminal = False
    leader = os.getsid(0)
    return Seen(tuple(m for m in MARKS if env.get(m)), way[1] if way else None, bool(way) and (leader in way[0] or leader == os.getpid() and way[0][0] != 1), terminal)


def who() -> tuple[Caller, str]:
    """`caller()` with the reason, for an error."""
    return judge(look(), _session.get())


def caller() -> Caller:
    """Who asks: `person` at a terminal, `session` inside a locked session of fsh, else `agent`; also whenever something cannot be read."""
    return who()[0]
