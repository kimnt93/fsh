"""One locked session: starts an agent program with fsh's tools and nothing else, answers its calls, and ends it with everything it has started.

Three rules stand here (`logic.json`): the program and its tool server get only the listed variables (AGT-R2), a call that differs from the fixed form
does nothing (AGT-R4), and a session ends after 40 calls or 15 minutes and leaves no process (AGT-R5). Which programs may start is decided in `check.py`.

    fsh ── keeper ── the agent program ── relay.py (for Pi: pi.ts)
     └──────────── socket in a private folder ────────┘

The keeper is this file, run by a Python of its own. Whatever the program starts and lets go falls to it (`PR_SET_CHILD_SUBREAPER`), so nothing gets away,
and the browser of fsh, which is no child of the keeper, is never meant. It ends all of it when fsh says so, when the time is up, or when fsh is gone.

At the top stand only modules of Python, because the keeper has no other."""

from __future__ import annotations

import ctypes
import json
import os
import re
import select
import signal
import subprocess
import sys
import time
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any, Callable, Iterator, Mapping, NamedTuple, Protocol, Sequence

if TYPE_CHECKING:
    from pathlib import Path

CALLS, SECONDS = 40, 15 * 60
GRACE = 2.0  # seconds for the program to put its own files in order, before it is ended
GONE = 5.0  # after the end of a session no process is there for longer
LINE = 1 << 20  # bytes of one message
LINES = 2_000  # messages of a session that are no calls, such as asking for the list of tools
PROTOCOLS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")


# --- AGT-R2: what the program learns of the caller --------------------------------------------------------

LISTED = ("PATH", "HOME", "USER", "LANG")
KEY = re.compile(r"[A-Z][A-Z0-9_]*_(?:API_KEY|AUTH_TOKEN|OAUTH_TOKEN)")


def environment(given: Mapping[str, str], tmp: str, folder: str = "", key: str = "", fixed: Mapping[str, str] | None = None) -> dict[str, str]:
    """All that the program gets: the listed variables, `folder` (the one that names its own folder), `key` (the one that the owner has named), and
    `fixed`, which fsh itself sets to switch updates and usage data off."""
    names = [*LISTED, *(n for n in (folder, key) if n)]
    return {"LANG": "C.UTF-8", **{n: given[n] for n in names if given.get(n)}, "TMPDIR": tmp, **(fixed or {})}


# --- AGT-R4: the fixed form -------------------------------------------------------------------------------

class Tools(Protocol):
    """What a session serves: `fsh.browser.reader.Reader` or `fsh.agent.cards.Cards`."""

    TOOLS: dict[str, dict[str, Any]]

    def call(self, name: str, args: dict[str, Any]) -> str: ...
    def report(self) -> dict[str, Any]: ...


def _pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out = dict(pairs)
    if len(out) != len(pairs):
        raise ValueError("a name twice")
    return out


def _no_number(name: str) -> Any:
    raise ValueError(name)


def message(line: bytes) -> Any:
    """One line as JSON. ValueError for anything that two readers could understand in two ways."""
    return json.loads(line.decode("utf-8"), object_pairs_hook=_pairs, parse_constant=_no_number)


def _texts(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for k, v in value.items():
            yield k
            yield from _texts(v)
    elif isinstance(value, list):
        for v in value:
            yield from _texts(v)


def wrong_form(tools: Mapping[str, dict[str, Any]], name: Any, args: Any) -> str | None:
    """Why this call does nothing, or None. It says what is wrong, never what stood there."""
    from jsonschema import Draft202012Validator
    if not isinstance(name, str) or name not in tools:
        return f"there is no such tool; there are {', '.join(tools)}"
    if any("\ud800" <= c <= "\udfff" for t in _texts(args) for c in t):
        return f"the arguments of {name} are no text"
    if bad := next(Draft202012Validator(tools[name]).iter_errors(args), None):
        where = "/".join(str(p) for p in bad.schema_path if isinstance(p, str) and p in tools[name].get("properties", {}))
        return f"the arguments of {name} do not have the right form ({f'{where}: ' if where else ''}{bad.validator})"
    return None


# --- the messages (Model Context Protocol, one JSON object in each line) ----------------------------------

class Session:
    """Counts and answers. It knows no socket and no process; `clock` tells the seconds."""

    def __init__(self, tools: Tools, calls: int = CALLS, seconds: float = SECONDS, clock: Callable[[], float] | None = None) -> None:
        self.tools, self.most, self.clock = tools, calls, clock or _clock
        self.until = self.clock() + seconds
        self.calls = self.refused = self._lines = 0
        self.asked: list[str] = []  # the names of the tools in the order of the calls, for the check of a program

    @property
    def over(self) -> str | None:
        """Why the session has ended: `done`, `calls` or `time`."""
        if self.tools.report()["result"] is not None:
            return "done"
        if self.calls >= self.most:
            return "calls"
        if self.clock() >= self.until or self._lines > LINES:
            return "time"
        return None

    def answer(self, line: bytes) -> bytes | None:
        """The answer to one line, or None when there is none to give."""
        self._lines += 1
        try:
            m = message(line)
        except (ValueError, RecursionError):
            return _error(None, -32700, "this is no JSON")
        if not isinstance(m, dict) or m.get("jsonrpc") != "2.0" or not isinstance(m.get("method"), str):
            return _error(None, -32600, "this is no request")
        if "id" not in m:
            return None  # a notice
        number, method, params = m["id"], m["method"], m.get("params", {})
        if isinstance(number, bool) or not isinstance(number, (int, str)):
            return _error(None, -32600, "this is no request")
        if method == "initialize":
            wants = params.get("protocolVersion") if isinstance(params, dict) else None
            return _result(number, {"protocolVersion": wants if wants in PROTOCOLS else PROTOCOLS[0], "capabilities": {"tools": {}}, "serverInfo": {"name": "fsh", "version": "1"}})
        if method == "ping":
            return _result(number, {})
        if method == "tools/list":
            return _result(number, {"tools": [{"name": n, "description": form["description"], "inputSchema": {k: v for k, v in form.items() if k != "description"}} for n, form in self.tools.TOOLS.items()]})
        if method != "tools/call":
            return _error(number, -32601, "fsh has only tools")
        said = self.call(params)
        return _result(number, {"content": [{"type": "text", "text": said}], "isError": said.startswith("REFUSED")})

    def call(self, params: Any) -> str:
        """One call of a tool. Every one counts, also one that does nothing."""
        if self.over:
            self.refused += 1
            return "REFUSED USAGE: the session is over"
        self.calls += 1
        why = "a call has a name and arguments, and nothing else" if not isinstance(params, dict) or not params.keys() <= {"name", "arguments", "_meta"} else \
            wrong_form(self.tools.TOOLS, params.get("name"), params.get("arguments", {}))
        if why is None:
            self.asked.append(params["name"])
        said = f"REFUSED USAGE: {why}" if why else self.tools.call(params["name"], params.get("arguments", {}))
        self.refused += said.startswith("REFUSED")
        return f"{said}\ncall {self.calls} of {self.most}"


def _clock() -> float:
    return time.clock_gettime(time.CLOCK_BOOTTIME)  # goes on while the computer sleeps


def _dump(m: dict[str, Any]) -> bytes:
    return json.dumps({"jsonrpc": "2.0", **m}, ensure_ascii=False).encode("utf-8", "replace") + b"\n"


def _result(number: Any, result: dict[str, Any]) -> bytes:
    return _dump({"id": number, "result": result})


def _error(number: Any, code: int, why: str) -> bytes:
    return _dump({"id": number, "error": {"code": code, "message": why}})


# --- the folder of a session ------------------------------------------------------------------------------

def state_folder() -> Path:
    """Where the sessions run and what is known of the programs: a folder of the user alone, outside fsh's home folder and any checkout."""
    from pathlib import Path

    from fsh.core import config, sites
    from fsh.core.output import CliError
    folder = Path.home() / ".local" / "state" / "fsh" / "agent"
    why = sites.unsafe_place(folder, config.data_dir())
    if why is None:
        folder.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        folder.mkdir(mode=0o700, exist_ok=True)
        why = sites.unsafe_folder(os.lstat(folder), os.geteuid())
    if why:
        raise CliError("UNSUPPORTED", f"the folder {folder} is not safe for a session: {why}", "correct this by hand; fsh changes nothing there")
    return folder.resolve()


class Room:
    """`with Room() as r:` the private folder of one session: the socket `r.socket`, the empty folder `r.work` in which the program starts, and `r.tmp`.
    What a killed fsh has left behind goes first."""

    def __init__(self) -> None:
        import fcntl
        import secrets
        rooms = state_folder() / "run"
        rooms.mkdir(mode=0o700, exist_ok=True)
        with open(rooms / "door", "a") as turn:  # else another session could take this one, which has no lock yet, for one that was killed
            fcntl.flock(turn, fcntl.LOCK_EX)
            for old in rooms.glob("*.lock"):
                _clear(old)
            self.folder = rooms / secrets.token_hex(6)
            self._lock = os.open(self.folder.with_suffix(".lock"), os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC, 0o600)
            fcntl.flock(self._lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.folder.mkdir(mode=0o700)
        self.work, self.tmp, self.socket = self.folder / "work", self.folder / "tmp", self.folder / "s"
        for p in (self.work, self.tmp):
            p.mkdir(mode=0o700)

    def __enter__(self) -> Room:
        return self

    def __exit__(self, *a: object) -> None:
        import shutil
        shutil.rmtree(self.folder, ignore_errors=True)
        self.folder.with_suffix(".lock").unlink(missing_ok=True)
        os.close(self._lock)


def _clear(found: Path) -> None:
    """A lock without a holder: its session was killed. Its processes are known by the folder that only they have as `TMPDIR`."""
    import fcntl
    import shutil
    try:
        lock = os.open(found, os.O_RDWR | os.O_CLOEXEC | os.O_NOFOLLOW)
    except OSError:
        return
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        folder = found.with_suffix("")
        end_all(lambda: _marked(str(folder / "tmp")))
        shutil.rmtree(folder, ignore_errors=True)
        found.unlink(missing_ok=True)
    except BlockingIOError:
        pass
    finally:
        os.close(lock)


# --- the processes ----------------------------------------------------------------------------------------

def _pids() -> list[int]:
    return [int(n) for n in os.listdir("/proc") if n.isdigit()]


def _read(pid: int, what: str) -> bytes:
    try:
        with open(f"/proc/{pid}/{what}", "rb") as f:
            return f.read()
    except OSError:  # it has ended, or it belongs to somebody else
        return b""


def _family(pid: int) -> list[int]:
    """The process and everything below it that still runs."""
    below: dict[int, list[int]] = {}
    for p in _pids():
        rest = _read(p, "stat").rpartition(b")")[2].split()
        if rest and rest[0] != b"Z":
            below.setdefault(int(rest[1]), []).append(p)
    out = [pid]
    for p in out:
        out += below.get(p, [])
    return out


def _marked(tmp: str) -> list[int]:
    """The processes that have this folder of a session as `TMPDIR`, and what stands below them."""
    mark = b"TMPDIR=" + os.fsencode(tmp)
    return [q for p in _pids() if mark in _read(p, "environ").split(b"\0") for q in _family(p)]


def end_all(alive: Callable[[], Sequence[int]], seconds: float = GONE - GRACE) -> bool:
    """Ends these processes, and asks again until none is there: one that is just being ended can still start another. False: something is left."""
    until = time.monotonic() + seconds
    while found := alive():
        if time.monotonic() > until:
            return False
        for p in found:
            try:
                os.kill(p, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
        time.sleep(0.02)
    return True


def keep() -> int:
    """The keeper. It reads one line, `{argv, env, cwd, seconds, out}`, starts the program and stays until everything below it has ended. `out` names a file
    for what the program prints; without it that is thrown away."""
    ctypes.CDLL(None, use_errno=True).prctl(36, 1, 0, 0, 0)  # PR_SET_CHILD_SUBREAPER
    for s in (signal.SIGINT, signal.SIGHUP, signal.SIGTERM):
        signal.signal(s, signal.SIG_IGN)
    signal.signal(signal.SIGCHLD, signal.SIG_DFL)  # it waits for children of its own, whatever fsh has handed on
    how = json.loads(sys.stdin.buffer.readline())
    me, until = os.getpid(), time.clock_gettime(time.CLOCK_BOOTTIME) + how["seconds"]
    out = open(how["out"] or os.devnull, "wb")
    try:
        program = subprocess.Popen(how["argv"], env=how["env"], cwd=how["cwd"], stdin=subprocess.DEVNULL, stdout=out, stderr=out, start_new_session=True, preexec_fn=_as_usual)
    except OSError:
        return 1
    asked = False
    while program.poll() is None and time.clock_gettime(time.CLOCK_BOOTTIME) < until:
        if select.select([0], [], [], 0.05)[0]:  # a word of fsh, or fsh is gone
            asked = bool(os.read(0, 1))
            break
        _reap(program.pid)
    try:
        os.write(1, b"over")
    except OSError:  # nobody listens: fsh is gone
        pass
    if program.poll() is None and asked:
        program.terminate()
        try:
            program.wait(GRACE)
        except subprocess.TimeoutExpired:
            pass

    def alive() -> list[int]:
        program.poll()
        _reap(program.pid)
        return _family(me)[1:]
    return 0 if end_all(alive) else 2


def _as_usual() -> None:
    """What a process ignores, its program would ignore, too."""
    for s in (signal.SIGINT, signal.SIGHUP, signal.SIGTERM):
        signal.signal(s, signal.SIG_DFL)


def _reap(but: int) -> None:
    """Takes in what the program has let go and what has ended since."""
    for p in _children():
        if p != but:
            try:
                os.waitpid(p, os.WNOHANG)
            except ChildProcessError:
                pass


def _children() -> list[int]:
    me = os.getpid()
    return [p for p in _pids() if (rest := _read(p, "stat").rpartition(b")")[2].split()) and int(rest[1]) == me]


def _hears_children() -> bool:
    """Whoever started fsh may have ignored SIGCHLD, and that is handed on. Then the system keeps no exit code, and `Popen.wait` says 0 for every child, a
    killed one too. Python sets a signal in the main thread only. False: this is another one, so nobody knows how the keeper ends, and no session is clean."""
    if signal.getsignal(signal.SIGCHLD) is signal.SIG_IGN:
        try:
            signal.signal(signal.SIGCHLD, signal.SIG_DFL)
        except ValueError:
            return False
    return True


@contextmanager
def _outlives() -> Iterator[None]:
    """`fsh.cli` leaves SIGPIPE to the system: a word to a keeper or a relay that is gone would then end fsh, without an answer."""
    import threading
    pipe = signal.signal(signal.SIGPIPE, signal.SIG_IGN) if threading.current_thread() is threading.main_thread() else None
    try:
        yield
    finally:
        if pipe is not None:
            signal.signal(signal.SIGPIPE, pipe)


class Kept:
    """The program and its keeper, seen from fsh."""

    def __init__(self, argv: Sequence[str], env: Mapping[str, str], cwd: Path, seconds: float, out: Path | None = None) -> None:
        self._hears = _hears_children()
        self._p = subprocess.Popen([sys.executable, "-I", os.path.abspath(__file__)], env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "TMPDIR": env.get("TMPDIR", "")}, cwd=cwd,
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=True)
        assert self._p.stdin and self._p.stdout
        self._tmp = env.get("TMPDIR", "")
        try:
            with _outlives():
                self._p.stdin.write(json.dumps({"argv": list(argv), "env": dict(env), "cwd": str(cwd), "seconds": seconds, "out": str(out) if out else ""}).encode() + b"\n")
                self._p.stdin.flush()
        except BrokenPipeError:
            pass
        self.word = self._p.stdout.fileno()  # can be read as soon as the program has ended

    def wait(self, seconds: float) -> bool:
        """Until the program has ended by itself."""
        return bool(select.select([self.word], [], [], seconds)[0])

    def end(self) -> bool:
        """Ends everything. False: a process is left that nobody can end, or the keeper has not ended in good order. Then the program may have ended or
        stopped it, and nobody knows for certain what it has let go: what can be found is ended here."""
        assert self._p.stdin and self._p.stdout
        try:
            with _outlives():
                self._p.stdin.write(b"e")
                self._p.stdin.close()
        except OSError:
            pass
        try:
            clean = self._p.wait(GONE + 5) == 0 and self._hears
        except subprocess.TimeoutExpired:
            clean = False
            end_all(lambda: [p for p in _family(self._p.pid) if self._p.poll() is None or p != self._p.pid])
        self._p.stdout.close()
        if not clean and self._tmp:
            end_all(lambda: _marked(self._tmp))
        return clean


# --- the session as a whole -------------------------------------------------------------------------------

class Ended(NamedTuple):
    why: str  # done, calls, time, program: the last means that the program ended before it said `done`
    calls: int
    refused: int
    clean: bool  # the keeper has ended every process and then itself


def run(tools: Tools, argv: Callable[[str], Sequence[str]], env: Callable[[str], Mapping[str, str]], calls: int = CALLS, seconds: float = SECONDS, out: Path | None = None,
        clock: Callable[[], float] | None = None, session: Session | None = None) -> Ended:
    """Starts the program and answers it until the session is over. `argv` and `env` get the address of the socket and the folder for passing files. The tools
    are called in this thread; whoever serves a browser ends a page that hangs by itself."""
    import socket

    from fsh.core.caller import locked_session
    session = session or Session(tools, calls, seconds, clock)
    with _outlives(), Room() as room, socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as door:
        _bind(door, room.socket)
        door.listen(4)
        kept = Kept(argv(str(room.socket)), env(str(room.tmp)), room.work, max(0.0, session.until - session.clock()), out)
        why = "program"
        try:
            with locked_session():
                why = _serve(session, door, kept)
        finally:
            door.close()
            clean = kept.end()
    return Ended(why, session.calls, session.refused, clean)


def _bind(door: Any, path: Path) -> None:
    from fsh.core.output import CliError
    if len(os.fsencode(path)) > 107:
        raise CliError("UNSUPPORTED", "the path of your home folder is too long for a session", "the socket of a session lies in ~/.local/state/fsh/agent and may have 107 letters")
    door.bind(str(path))
    os.chmod(path, 0o600)


def _serve(session: Session, door: Any, kept: Kept) -> str:
    """Until the end of the session. One client at a time: another one that comes meanwhile is sent away."""
    client, buffer = None, b""
    try:
        while not (why := session.over):
            ready = select.select([door, kept.word, *([client] if client else [])], [], [], min(0.5, max(0.0, session.until - session.clock())))[0]
            if door in ready:
                new, _ = door.accept()
                if client is None:
                    client, buffer = new, b""
                    client.settimeout(10)
                else:
                    new.close()
            if client and client in ready:
                try:
                    data = client.recv(65536)
                except OSError:
                    data = b""
                buffer += data
                while client and b"\n" in buffer and not session.over:
                    line, _, buffer = buffer.partition(b"\n")
                    if line.strip() and (said := session.answer(line)) is not None:
                        try:
                            client.sendall(said)
                        except OSError:  # it reads nothing, or it is gone
                            data = b""
                            break
                if not data or len(buffer) > LINE:
                    client.close()
                    client = None
            elif kept.word in ready:  # only when nothing is left to answer
                return session.over or "program"  # the keeper ends the program when the time is up, and fsh may wake later
        return why
    finally:
        if client:
            client.close()


if __name__ == "__main__":
    sys.exit(keep())
