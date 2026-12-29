"""The client of the helper process, the daemon, which keeps the model and the vectors in memory (contract C2). Its other half is
`fsh/commands/daemon.py`.

`ask` is part of every reading command, so this file imports next to nothing. Whatever is not as it should be (no daemon, another user's,
too slow, a broken answer) gives None: the caller runs the command itself and says nothing about it.

    <home>/run/fsh.sock     folder 0700, socket 0600; one request per connection, one JSON line each way
    {"v":1,"code_id":"…","argv":["card","get","1"],"ctx":{…}}  ->  {"code":0,"out":"…","err":""}  or  {"busy":"loading"}, {"busy":"stale"}
    <home>/run/fsh.lock     locked while a daemon lives, so there is only one
    <home>/run/fsh.start    when the last one was started: at most one try in 30 s

A database on a server has a daemon of its own, `fsh-<number>.sock`, `.lock` and `.start`. The number is made from the address without the password. The
request then has one more field, `settings`: a hash that only settings with the same password give. Another one gets no answer from this daemon."""

from __future__ import annotations

import _socket  # what `socket` wraps; that one also loads `selectors` and costs a tenth of the time a warm answer may take
import json
import os
import re
import stat
import sys
import time
from typing import TYPE_CHECKING, Any, Callable

if TYPE_CHECKING:
    from fsh.run import Ctx, Reply

VERSION = 1
CONNECT_SEC = 0.1
ANSWER_SEC = 10.0  # for sending the request and reading the whole answer together
START_EVERY_SEC = 30
MAX_PATH = 100  # bytes; the system allows 104 to 108
MAX_REQUEST = 8 << 20
MAX_REPLY = 64 << 20
SOCKET, LOCK, STARTED = "fsh.sock", "fsh.lock", "fsh.start"


# --- which commands run without the daemon, though they only read ---------------------------------------------------------
# The daemon has another environment, folder and clock reading than the caller. It must give the same answer, so all that can change an answer
# either reaches it or is named here. A test holds the full list of what the reading commands take from their process.

FIELDS = {  # how the daemon uses each field of `Ctx`
    "db": "a file is opened for this one request, and a server only when it is the one of this daemon", "home": "one daemon per home folder; it refuses any other", "cwd": "a relative `--file` counts from it",
    "provider": "picks the vectors", "model": "picks the vectors", "run_id": "handed on", "ui": "handed on", "width": "handed on",
    "now": "not handed on by `ids.parse_since`: see `alone`", "stdin": "handed on", "caller": "handed on; whatever is not `person` or `session` sees no word from outside",
}
_AGO = re.compile(r"(--[a-z-]+=)?\s*\d+\s*[hdw]\s*", re.I)  # `--since 7d`
_CLOCK = re.compile(r"\b(current_date|current_time|current_timestamp|date|time|datetime|julianday|unixepoch|strftime|timediff)\b", re.I)


def alone(argv: list[str], ctx: Ctx) -> str | None:
    """Why this command runs without the daemon; None when it may ask."""
    from fsh.core import config
    from fsh.run import reads
    words = argv[1:] if argv[:1] == ["kb"] else argv
    if not reads(argv):
        return "it may write"
    if config._root() != config.CHECKOUT:
        return "an old setting moves the files of the package, and `Ctx` does not say so"
    if any(_AGO.fullmatch(a) for a in words):
        return "a time such as `7d` counts from the clock, not from `now`"
    if words[:1] == ["query"] and any(_CLOCK.search(a) for a in words):
        return "SQL can read the clock and the time zone of its process"
    if any(a.split("=", 1)[0] == "--d" for a in words):
        return "`--db` was shortened, so its path is not a full one yet, and `~` depends on the process"
    if not ((os.path.isabs(ctx.db) or server_of(ctx.db)) and os.path.isabs(ctx.home) and os.path.isabs(ctx.cwd)) or sys.getfilesystemencoding() != "utf-8":
        return "a path could mean something else in another process"
    return None


# --- which code answers ---------------------------------------------------------------------------------------------------

def _files(folder: str, out: list[str]) -> None:
    try:
        with os.scandir(folder) as entries:
            for e in entries:
                if e.is_dir(follow_symlinks=False):
                    if e.name not in ("__pycache__", "_bundle"):
                        _files(e.path, out)
                elif not e.name.endswith((".pyc", ".md")):
                    s = e.stat()
                    out.append(f"{e.path} {s.st_size} {s.st_mtime_ns} {s.st_ino}")
    except OSError as e:
        out.append(f"{folder} {e.errno}")


def code_id() -> str:
    """A hash of what makes an answer besides the request: every file of the code, its settings, schemas and migrations (by size, time and
    number, which costs half a millisecond; reading them costs ten), the version of Python and those of the installed packages."""
    from _blake2 import blake2b  # what `hashlib` wraps

    from fsh.core import config
    seen: list[str] = []
    for folder in (os.path.dirname(os.path.abspath(__file__)), os.path.join(config.PACKAGE_ROOT, "config"), os.path.join(config.PACKAGE_ROOT, "migrations")):
        _files(folder, seen)
    for folder in sys.path:
        if folder.endswith("site-packages"):
            try:
                seen += [f"{folder} {n}" for n in os.listdir(folder) if n.endswith(".dist-info")]
            except OSError:
                pass
    return blake2b("\n".join([str(VERSION), sys.version, sys.prefix, *sorted(seen)]).encode("utf-8", "surrogateescape"), digest_size=16).hexdigest()


# --- the folder and the socket ----------------------------------------------------------------------------------------------

def folder_of(home: str) -> str:
    return os.path.join(home, "run")


def server_of(db: str) -> str:
    """The address of the server that holds this database, without a password; "" for a file."""
    from fsh.core import config
    return db if db.startswith(config.SERVER) else ""


def name_of(name: str, server: str) -> str:
    """One daemon per home folder for all files, and one for each server."""
    from _blake2 import blake2b
    stem, dot, kind = name.partition(".")
    return f"{stem}-{blake2b(server.encode('utf-8', 'surrogateescape'), digest_size=4).hexdigest()}{dot}{kind}" if server else name


def settings_of(server: str, code: str) -> str:
    """Two commands with the same address can still mean two logins, by the password or by an option of the driver. "" for a file."""
    if not server:
        return ""
    from _blake2 import blake2b

    from fsh.core.server import settings
    said = repr((sorted(settings(os.environ).given.items()), sorted((k, v) for k, v in os.environ.items() if k.startswith(DRIVER))))
    return blake2b(said.encode("utf-8", "surrogateescape"), key=code.encode()[:64], digest_size=32).hexdigest()


def _user() -> int:
    return os.geteuid() if hasattr(os, "geteuid") else -1


def is_private(folder: str, user: int) -> bool:
    """A real folder of this user that nobody else can look into. Never repaired: who opened it to others may have put something there."""
    try:
        s = os.lstat(folder)
    except OSError:
        return False
    return stat.S_ISDIR(s.st_mode) and s.st_uid == user and not s.st_mode & 0o077


def peer_of(sock: Any) -> tuple[int, int] | None:
    """Process and user at the other end, as the system says; None where it does not (only Linux has this way)."""
    if not hasattr(_socket, "SO_PEERCRED"):
        return None
    said = sock.getsockopt(_socket.SOL_SOCKET, _socket.SO_PEERCRED, 12)
    return int.from_bytes(said[:4], sys.byteorder), int.from_bytes(said[4:8], sys.byteorder)


def same_user(sock: Any, user: int) -> bool:
    """DMN-R4, asked by both sides, whatever the mode of the socket is."""
    peer = peer_of(sock)
    return peer is not None and peer[1] == user


class Gone(Exception):
    """Whoever wanted the answer has left. The helper ends its work when this side closes the connection."""


def _left(gone: int) -> Any:
    """Watches for the end of that connection alone: more bytes on it are no reason to stop."""
    import select
    watch = select.poll()
    watch.register(gone, getattr(select, "POLLRDHUP", 0))  # an error and a full end are told always
    return watch


def is_gone(gone: int) -> bool:
    import select
    return hasattr(select, "poll") and bool(_left(gone).poll(0))


def _wait(sock: Any, gone: int, seconds: float) -> None:
    """Until the helper has said something or the time is over; raises Gone when the other connection ends first."""
    import select
    watch = _left(gone)
    watch.register(sock.fileno(), select.POLLIN)
    if any(fd == gone for fd, _ in watch.poll(seconds * 1000)):
        raise Gone


def exchange(sock: Any, line: bytes, clock: Callable[[], float] = time.monotonic, gone: int | None = None) -> bytes | None:
    """Sends the request and reads the one line of the answer, in 10 s altogether (DMN-R2): a peer that sends byte after byte gets no more time.
    `gone` is the connection of somebody who waits for it; when that one ends, nobody does."""
    end = clock() + ANSWER_SEC
    sock.settimeout(ANSWER_SEC)
    sock.sendall(line, getattr(_socket, "MSG_NOSIGNAL", 0))  # `fsh` leaves SIGPIPE to the system, which would end the command here
    parts, size = [], 0
    while (left := end - clock()) > 0:
        if gone is not None:
            _wait(sock, gone, left)
        sock.settimeout(left)
        part = sock.recv(1 << 18)
        if not part or clock() > end:
            return None
        parts.append(part)
        size += len(part)
        if b"\n" in part:
            return b"".join(parts) if part.index(b"\n") == len(part) - 1 else None
        if size > MAX_REPLY:
            return None
    return None


def _connect(home: str, user: int, server: str = "") -> Any:
    """A connection to this user's daemon. FileNotFoundError or ConnectionRefusedError: there is none."""
    folder = folder_of(home)
    path = os.path.join(folder, name_of(SOCKET, server))
    if not os.path.lexists(folder):
        raise FileNotFoundError(folder)
    if len(os.fsencode(path)) > MAX_PATH or not is_private(folder, user) or not hasattr(_socket, "AF_UNIX"):
        raise PermissionError(folder)
    sock = _socket.socket(_socket.AF_UNIX, _socket.SOCK_STREAM)
    try:
        sock.settimeout(CONNECT_SEC)
        sock.connect(path)
        if not same_user(sock, user):
            raise PermissionError(path)
    except BaseException:
        sock.close()
        raise
    return sock


def request(home: str, argv: list[str], ctx: dict[str, Any], code: str, gone: int | None = None, server: str = "") -> dict[str, Any] | None:
    """One question to the daemon; None: no usable answer. Raises FileNotFoundError or ConnectionRefusedError when there is no daemon."""
    line = json.dumps({"v": VERSION, "code_id": code, "argv": argv, "ctx": ctx, **({"settings": settings_of(server, code)} if server else {})}).encode() + b"\n"
    if len(line) > MAX_REQUEST:
        return None
    sock = _connect(home, _user(), server)
    try:
        said = exchange(sock, line, gone=gone)
        got = json.loads(said) if said else None
    except (OSError, ValueError, RecursionError):
        return None
    finally:
        sock.close()
    return got if isinstance(got, dict) else None


def _reply(got: dict[str, Any] | None) -> Reply | None:
    """Only an answer of exactly the agreed form counts."""
    from fsh.run import Reply
    if got is None or set(got) != set(Reply._fields) or type(got["code"]) is not int or not (isinstance(got["out"], str) and isinstance(got["err"], str)):
        return None
    return Reply(**got)


# --- the start ----------------------------------------------------------------------------------------------------------------

def _may_start(folder: str, now: float, server: str = "") -> bool:
    """At most one try in 30 s, also when many commands ask at once. False as well when nothing can be written."""
    import fcntl
    fd = os.open(os.path.join(folder, name_of(STARTED, server)), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        s = os.fstat(fd)
        if s.st_size and 0 <= now - s.st_mtime < START_EVERY_SEC:  # a time that lies ahead: somebody has set the clock back
            return False
        os.ftruncate(fd, 0)
        os.write(fd, b"started\n")
        os.utime(fd, (now, now))
        return True
    finally:
        os.close(fd)


KEPT = ("PATH", "HOME", "PYTHONHOME", "LD_LIBRARY_PATH", "TMPDIR")
DRIVER = "PG"  # how the variables begin that the driver of PostgreSQL reads by itself
EMPTY = ("FSH", "FINSOCNET", "KNOWLEDGE", "DATABASE", "POSTGRES")  # how the settings begin; those of this command do not count for the next, and an empty one also beats a `.env`


def _own_db(ctx: Ctx) -> str:
    """The database whose new cards the daemon embeds: the one that belongs to the home folder, not one that a setting of the caller names."""
    from pathlib import Path

    from fsh.core import config
    if server_of(ctx.db):
        return ctx.db
    env = {k: v for k, v in os.environ.items() if k not in ("FSH_DB", "KNOWLEDGE_DB_PATH", "DATABASE_DSN")}
    if os.environ.get("FSH_HOME") != ctx.home and str(config.data_dir()) != ctx.home:
        return ""
    return str(config.find_db(None, env, config.CHECKOUT, Path.home()).path)


def _start(ctx: Ctx, code: str) -> None:
    """Start the daemon of this home folder and do not wait for it. It keeps nothing of this command open: neither its output, its folder nor its terminal."""
    user, folder, server = _user(), folder_of(ctx.home), server_of(ctx.db)
    if len(os.fsencode(os.path.join(folder, name_of(SOCKET, server)))) > MAX_PATH or not sys.executable or not hasattr(_socket, "SO_PEERCRED"):
        return
    if os.stat(ctx.home).st_uid != user or not (server or os.path.exists(ctx.db)):  # root in another user's home, or nothing to answer from
        return
    try:
        os.mkdir(folder, 0o700)
    except FileExistsError:
        pass
    if not is_private(folder, user) or not _may_start(folder, time.time(), server):
        return
    import subprocess

    from fsh.core import config
    own = {k: v for k, v in os.environ.items() if k.startswith((DRIVER, "DATABASE", "POSTGRES"))} if server else {}  # it opens the server as this command does
    env = {**{k: os.environ[k] for k in KEPT if k in os.environ}, **{k: "" for k in os.environ if k.startswith(EMPTY)}, **own, "LANG": "C.UTF-8", "FSH_HOME": ctx.home, "FSH_DB": ctx.db,
           "FSH_EMBED_PROVIDER": ctx.provider, "FSH_EMBED_MODEL": ctx.model, "FSH_NO_DAEMON": "1", "FSH_DAEMON_CODE": code, "ORT_DISABLE_TELEMETRY": "1", "HF_HUB_OFFLINE": "1",
           "FSH_DAEMON_IDLE_SEC": config.setting("DAEMON_IDLE_SEC") or "", "FSH_DAEMON_DB": _own_db(ctx)}
    if os.environ.get("PYTHONPATH"):  # its folders may count from the one of this command
        env["PYTHONPATH"] = os.pathsep.join(os.path.abspath(p) for p in os.environ["PYTHONPATH"].split(os.pathsep))
    subprocess.Popen([sys.executable, "-P", "-c", "from fsh.commands.daemon import serve; serve()"], cwd="/", env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, close_fds=True, start_new_session=True)


def terminal_width() -> int:
    """`COLUMNS`, else the width of the terminal, else 0."""
    try:
        if (given := int(os.getenv("COLUMNS") or 0)) > 0:
            return given
        return os.get_terminal_size(sys.__stdout__.fileno()).columns if sys.__stdout__ else 0
    except (ValueError, OSError):
        return 0


def is_off() -> bool:
    from fsh.core import config
    return config.setting("NO_DAEMON", "0") != "0"


def ask(argv: list[str], ctx: Ctx, gone: int | None = None) -> Reply | None:
    """The answer of the daemon; None: run the command in this process. Starts a daemon when there is none. Raises Gone when `gone`, the connection of
    whoever waits for the answer, ends first."""
    if is_off() or alone(argv, ctx):
        return None
    code = code_id()
    try:
        return _reply(request(ctx.home, argv, ctx._asdict(), code, gone, server_of(ctx.db)))
    except (FileNotFoundError, ConnectionRefusedError):
        try:
            _start(ctx, code)
        except OSError:  # a full disk, a home folder that cannot be written
            pass
    except OSError:
        pass
    return None
