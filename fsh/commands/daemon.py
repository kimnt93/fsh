"""The helper process of `fsh/daemon.py`, and `fsh daemon status` and `fsh daemon stop`.

One thread holds the socket: it reads the requests, answers `status` and `stop`, and notices who has gone away. Four others run the
commands, each with a read-only connection that lives as long as the request. One more keeps the vectors of the database of the home folder up to
date, and one loads the model. The daemon never creates or migrates a database, and it opens no connection to anywhere: what needs the
network, or a model that is not in memory, the caller does itself (`{"busy":"loading"}`)."""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import selectors
import signal
import socket
import stat
import sys
import threading
import time
from collections import OrderedDict
from concurrent.futures import Future, ThreadPoolExecutor
from functools import lru_cache
from typing import TYPE_CHECKING, Any

from fsh import daemon as client
from fsh.core import db
from fsh.core.db import Connection, Error, OperationalError
from fsh.core.output import CliError, Result

if TYPE_CHECKING:
    import numpy as np

    from fsh.core.embed import Vectors
    from fsh.run import Ctx

PLACES = 4  # requests that run at a time
CONNECTIONS = 32  # open ones; what comes on top is closed at once
READ_SEC = 2.0  # for a client to send its request
WAIT_SEC = 1.0  # for a free place; then the client is told nothing and runs the command itself
IDLE_SEC = 1800.0
START_SEC = 5.0  # it loads the commands before it listens
TICK = 0.5
KINDS = ("card", "person", "skill")  # what the daemon embeds; vectors for text segments stay the user's choice (`embed sync --kinds segment`)
ALL_KINDS = (*KINDS, "segment")
MODELS = 2  # pairs of provider and model that are kept in memory


class NotHere(BaseException):
    """The caller has to run this command itself. No `Exception`: a command turns those into an answer."""


# --- the files: one daemon per home folder ------------------------------------------------------------------------------------

class Place:
    """Lock and socket of one home folder, and there of the files or of one server. The system frees the lock when the process dies, however it dies, so the socket file of a dead
    daemon is known by the lock being free. Only who holds the lock touches the socket file; the lock file always stays."""

    def __init__(self, home: str, server: str = "") -> None:
        self.folder = client.folder_of(home)
        self.socket_path, self.lock_path = (os.path.join(self.folder, client.name_of(n, server)) for n in (client.SOCKET, client.LOCK))
        self._lock: int | None = None
        self._socket: tuple[int, int] | None = None

    def lock(self) -> bool:
        if not client.is_private(self.folder, client._user()):
            return False
        fd = os.open(self.lock_path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(fd)
            return False
        self._lock = fd
        if not self._same(self.lock_path, os.fstat(fd)):  # the folder was deleted in between: this lock guards nothing
            self.unlock()
            return False
        try:
            os.ftruncate(fd, 0)
            os.pwrite(fd, f"{os.getpid()}\n".encode(), 0)
        except OSError:  # a full disk; the number only helps `fsh daemon stop`
            pass
        return True

    def listen(self) -> socket.socket:
        assert self._lock is not None
        try:
            os.unlink(self.socket_path)  # of a daemon that was killed
        except FileNotFoundError:
            pass
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            before = os.umask(0o177)
            try:
                sock.bind(self.socket_path)
            finally:
                os.umask(before)
            s = os.lstat(self.socket_path)
            self._socket = (s.st_dev, s.st_ino)
            sock.listen(CONNECTIONS)
            sock.setblocking(False)
        except BaseException:
            sock.close()
            raise
        return sock

    @staticmethod
    def _same(path: str, s: os.stat_result) -> bool:
        try:
            now = os.lstat(path)
        except OSError:
            return False
        return (now.st_dev, now.st_ino) == (s.st_dev, s.st_ino)

    def is_ours(self) -> bool:
        """False when the folder was deleted, moved or replaced, or the socket file was."""
        try:
            s = os.lstat(self.socket_path)
        except OSError:
            return False
        return self._lock is not None and (s.st_dev, s.st_ino) == self._socket and self._same(self.lock_path, os.fstat(self._lock))

    def leave(self) -> None:
        """No new client finds this daemon. Before `unlock`: afterwards the socket file could be that of the next one."""
        if self.is_ours():
            os.unlink(self.socket_path)
        self._socket = None

    def unlock(self) -> None:
        if self._lock is not None:
            os.close(self._lock)
            self._lock = None


def holder(home: str, server: str = "") -> int | None:
    """The process that holds the lock, 0 when its number is not known; None: no daemon lives."""
    try:
        fd = os.open(os.path.join(client.folder_of(home), client.name_of(client.LOCK, server)), os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except OSError:
        return None
    try:
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        return None
    except OSError:
        said = os.pread(fd, 32, 0).strip()
        return int(said) if said.isdigit() else 0
    finally:
        os.close(fd)


# --- the model and the vectors ---------------------------------------------------------------------------------------------------

def _is_current(conn: Connection) -> bool:
    """Does the database have exactly the migrations of this code? Into any other the daemon writes nothing."""
    from fsh.core import migrations
    try:
        have = {r[0] for r in conn.execute("SELECT version FROM schema_migrations")}
    except OperationalError:
        return False
    return have == {version for version, _, _ in migrations.discover(conn)}


class Model:
    """The `Vectors` of one provider and model, for requests only after a thread of its own has loaded the model and the vectors. It never
    fetches a model: the audit hook of the process refuses every connection."""

    def __init__(self, server: Server, provider: str, model: str, cache_dir: str, db: str) -> None:
        from fsh.core import config, embed
        ready, keeper = threading.Event(), threading.local()
        self.ready, self.keeper, self.server, self.problem = ready, keeper, server, ""
        self._cache, self._tried = config.resolve_path(cache_dir), None
        self._db, self._loading = db, threading.Lock()

        class Warm(embed.Vectors):
            def search(self, *args: Any, **kw: Any) -> list[dict[str, Any]]:
                if not ready.is_set():
                    raise NotHere("the model is not loaded")
                return super().search(*args, **kw)

            def embed(self, texts: list[str], *, query: bool = False) -> np.ndarray:
                if not getattr(keeper, "db", None):
                    return super().embed(texts, query=query)
                import numpy
                parts = []
                for i in range(0, len(texts), 32):  # in small steps, so that requests go first and the end does not wait
                    server.give_way(keeper.db)
                    parts.append(super().embed(texts[i:i + 32], query=query))
                return numpy.concatenate(parts) if parts else super().embed(texts, query=query)

        self.vectors: Vectors = Warm(provider, model, cache_dir)
        self._load_text = lambda conn: embed.Vectors.search(self.vectors, conn, "a", ALL_KINDS, 1)

    def load(self) -> None:
        """In a thread of its own, once at a time; again only when something else lies in the folder of the models."""
        if not self.ready.is_set() and self._loading.acquire(blocking=False):
            threading.Thread(target=self._load, daemon=True).start()

    def _load(self) -> None:
        try:
            if self.vectors.provider != "hashing":
                try:
                    stored = sorted(os.listdir(self._cache))
                except OSError:
                    stored = []
                stored = [n for n in stored if not n.startswith(".")]
                if not stored or stored == self._tried:
                    self.problem = self.problem or "no model is stored yet"
                    return
                self._tried = stored
            self.vectors.embed(["a"], query=True)
            try:
                conn = db.helper(self._db, 1.0, True)
                try:
                    self._load_text(conn)
                finally:
                    conn.close()
            except Error:  # no database, or none with vectors: the first search sees for itself
                pass
            self.problem = ""
            self.ready.set()
            self.server.wake()
        except NotHere:
            self.problem = "the model is not stored, and the helper process fetches none"
        except Exception as e:  # noqa: BLE001 - whatever is wrong with the model, the commands answer without the daemon
            self.problem = type(e).__name__
        finally:
            self._loading.release()


# --- the server -----------------------------------------------------------------------------------------------------------------

class Asking:
    """One connection, from its first byte to its answer."""

    def __init__(self, sock: socket.socket, now: float) -> None:
        self.sock, self.since = sock, now
        self.got = bytearray()
        self.request: dict[str, Any] | None = None
        self.place: Future[None] | None = None
        self.gone = False  # nobody waits for the answer any more
        self.opened: list[Connection] = []


class Server:
    def __init__(self, home: str, db: str, provider: str, model: str, code: str, idle_sec: float = IDLE_SEC, own_db: str = "") -> None:
        self.home, self.code, self.idle_sec = home, code, idle_sec
        self.own_db = own_db or os.path.join(home, "knowledge.db")
        self.server = client.server_of(db)
        self.settings = client.settings_of(self.server, code)
        self.place = Place(home, self.server)
        self.started = self.last = time.monotonic()
        self.answered = self.sent_back = self.refused = self.embedded = 0
        self.ending = ""  # why
        self._first = (db, provider, model)
        self._models: OrderedDict[tuple[str, str], Model] = OrderedDict()
        self._models_lock = threading.Lock()
        self._asked: tuple[str, str] | None = None
        self._open: dict[int, Asking] = {}
        self._now = threading.local()  # which request this thread answers
        self._ear, self._bell = os.pipe2(os.O_CLOEXEC | os.O_NONBLOCK)
        self._pool = ThreadPoolExecutor(PLACES, "fsh-answer")
        self._keeper = threading.Thread(target=self._keep, daemon=True)
        sys.addaudithook(self._watch)

    # --- what happens in this process ---

    def _watch(self, event: str, args: tuple[Any, ...]) -> None:
        """Python reports here what its libraries are about to do. Each connection to a database is noted, so that it can be interrupted
        whoever opened it, and none to a network is made."""
        if event in ("sqlite3.connect/handle", "fsh.connect"):
            if asking := getattr(self._now, "asking", None):
                asking.opened.append(args[0])
        elif event == "fsh.server":  # `fsh/core/pg.py` is about to open the store
            self._now.hosts = args
        elif event == "socket.getaddrinfo" and args[0] in getattr(self._now, "hosts", ()):
            return
        elif event in ("socket.connect", "socket.getaddrinfo", "socket.gethostbyname", "socket.sendto", "socket.sendmsg"):
            raise NotHere("no network")

    def wake(self) -> None:
        try:
            os.write(self._bell, b"!")
        except OSError:  # full: it rings already
            pass

    def busy(self) -> bool:
        return any(a.request is not None for a in list(self._open.values()))

    # --- life ---

    def run(self) -> None:
        for _ in range(20):  # the one before may be giving its last answers
            if self.place.lock():
                break
            time.sleep(0.1)
        else:
            return
        listener = None
        try:
            for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
                signal.signal(s, lambda *_: self.end("signal"))
            signal.pthread_sigmask(signal.SIG_SETMASK, [])
            if self.server and db.identity(self.server) is None:  # nothing to answer from, or a wrong password
                return
            self._warm()
            listener = self.place.listen()  # only now: whoever came earlier would have to wait for the loading
            if client.code_id() != self.code:  # changed while this process was loading it
                self.end("the code changed")
            self._serve(listener)
        finally:
            self.place.leave()
            if listener is not None:
                listener.close()
            self._last_answers()
            self.place.unlock()

    def end(self, why: str) -> None:
        self.ending = self.ending or why
        self.wake()

    def _warm(self) -> None:
        """Load the code of all commands now: later it could be that of another version."""
        from importlib import import_module

        from fsh import commands, run  # noqa: F401
        from fsh.core import audit, classes, embed, migrations, runs, taxonomy, translate, ui, vocab  # noqa: F401
        for name, _ in commands.TABLE.values():
            import_module(f"fsh.commands.{name}")
        embed.KINDS  # noqa: B018 - this runs the module (`_late.py`)
        key = vocab.surface_key  # a search asks for the key of every word of the vocabulary, a quarter of its time; it depends on the text alone
        kept = lru_cache(maxsize=50_000)(key)
        vocab.surface_key = lambda text: kept(text) if len(text) <= 200 else key(text)
        db, provider, model = self._first
        self._model(provider, model, db).load()
        self._keeper.start()

    def _serve(self, listener: socket.socket) -> None:
        with selectors.DefaultSelector() as events:
            self._events = events
            events.register(listener, selectors.EVENT_READ)
            events.register(self._ear, selectors.EVENT_READ)
            checked = time.monotonic()
            while not self.ending:
                for key, _ in events.select(0.02 if any(a.gone for a in self._open.values()) else TICK):
                    if key.fileobj is listener:
                        self._welcome(listener)
                    elif key.fileobj == self._ear:
                        self._drain()
                    elif isinstance(key.data, Asking):
                        self._hear(key.data)
                now = time.monotonic()
                self._look_after(now)
                if now - checked >= TICK:
                    checked = now
                    if not self.place.is_ours():
                        self.end("the folder is gone")
                    elif now - self.last > self.idle_sec and not self.busy():
                        self.end("idle")

    def _drain(self) -> None:
        try:
            while os.read(self._ear, 512):
                pass
        except BlockingIOError:
            pass

    def _last_answers(self) -> None:
        """Requests that were read are answered; who has not sent one yet runs the command itself."""
        for a in list(self._open.values()):
            if a.request is None:
                self._close(a)
        until = time.monotonic() + client.ANSWER_SEC
        while self._open and time.monotonic() < until:
            self._look_after(time.monotonic())
            time.sleep(0.01)

    # --- connections ---

    def _welcome(self, listener: socket.socket) -> None:
        while True:
            try:
                sock, _ = listener.accept()
            except BlockingIOError:
                return
            except OSError:  # too many open files, or the client has gone already
                time.sleep(0.01)
                return
            if not client.same_user(sock, client._user()) or len(self._open) >= CONNECTIONS:
                self.refused += 1
                sock.close()
                continue
            sock.setblocking(False)
            a = Asking(sock, time.monotonic())
            self._open[id(a)] = a
            self._events.register(sock, selectors.EVENT_READ, a)

    def _hear(self, a: Asking) -> None:
        try:
            part = a.sock.recv(1 << 18)
        except BlockingIOError:
            return
        except OSError:
            part = b""
        if a.request is not None:  # nothing may follow a request: the client has closed it, or it is none of ours
            a.gone = True
            self._events.unregister(a.sock)
            return
        a.got += part
        if not part or len(a.got) > client.MAX_REQUEST:
            return self._close(a)
        if b"\n" in part:
            self._ask(a)

    def _ask(self, a: Asking) -> None:
        try:
            got = json.loads(a.got)
        except (ValueError, RecursionError):
            got = None
        a.got = bytearray()
        if not isinstance(got, dict) or not isinstance(got.get("argv"), list) or not all(isinstance(w, str) for w in got["argv"]):
            return self._close(a)
        a.request = got
        if got["argv"] == ["daemon", "status"]:
            return self._send_and_close(a, {"code": 0, "out": json.dumps(self.status()), "err": ""})
        if got["argv"] == ["daemon", "stop"]:
            self._send_and_close(a, {"code": 0, "out": "{}", "err": ""})
            return self.end("stopped")
        if got.get("v") != client.VERSION or got.get("code_id") != self.code:
            self._send_and_close(a, {"busy": "stale"})
            if client.code_id() != self.code:  # not only another installation of fsh that uses the same home folder
                self.end("the code changed")
            return
        if got.get("settings", "") != self.settings:  # another password: the one of this process is the old one
            self._send_and_close(a, {"busy": "stale"})
            return self.end("the settings changed")
        self.last = time.monotonic()
        a.place = self._pool.submit(self._answer, a)
        a.place.add_done_callback(lambda _: self.wake())

    def _look_after(self, now: float) -> None:
        """Nobody holds a connection or a place for ever."""
        for a in list(self._open.values()):
            if a.place is None:
                if now - a.since > READ_SEC:
                    self._close(a)
            elif a.place.done():
                self._close(a)
            elif now - a.since > WAIT_SEC and a.place.cancel():  # still waiting for a place
                self._close(a)
            elif a.gone or now - a.since > client.ANSWER_SEC:
                a.gone = True
                for conn in list(a.opened):  # again and again: the command may be between two queries
                    try:
                        conn.interrupt()
                    except Error:  # closed
                        pass

    def _close(self, a: Asking) -> None:
        if self._open.pop(id(a), None) is not None:
            try:
                self._events.unregister(a.sock)
            except (KeyError, ValueError):
                pass
            a.sock.close()

    def _send_and_close(self, a: Asking, said: dict[str, Any]) -> None:
        self._send(a, said, 0.1)
        self._close(a)

    @staticmethod
    def _send(a: Asking, said: dict[str, Any], wait: float) -> bool:
        try:
            a.sock.settimeout(wait)
            a.sock.sendall(json.dumps(said).encode() + b"\n", socket.MSG_NOSIGNAL)
            return True
        except OSError:
            return False

    # --- answers ---

    def _answer(self, a: Asking) -> None:
        """In one of the four threads."""
        assert a.request is not None
        self._now.asking = a
        try:
            said: dict[str, Any] = self._run(a, a.request["argv"], a.request.get("ctx"))
        except NotHere:
            said = {"busy": "loading"}
        except BaseException:  # noqa: BLE001 - the caller finds out by running the command itself
            said = {"busy": "loading"}
        finally:
            self._now.asking = None
            a.opened.clear()
        left = client.ANSWER_SEC - (time.monotonic() - a.since)
        if not a.gone and left > 0 and self._send(a, said, left) and "code" in said:
            self.answered += 1
        else:
            self.sent_back += 1
        self.last = time.monotonic()

    def _run(self, a: Asking, argv: list[str], given: Any) -> dict[str, Any]:
        from fsh.run import Ctx, reads, run
        ctx = _checked(given, Ctx)
        if ctx is None or not reads(argv) or ctx.home != self.home or client.server_of(ctx.db) != self.server or not _same_view(a.sock):
            raise NotHere("not a request for this daemon")
        model = self._model(ctx.provider, ctx.model, ctx.db)
        if not model.ready.is_set():
            model.load()
        reply = run(argv, ctx, model.vectors)
        if reply.code == 1:  # an error inside fsh may be one of this process alone
            raise NotHere("internal error")
        return reply._asdict()

    def _model(self, provider: str, model: str, db: str) -> Model:
        """Callers with another provider or model never share vectors. What they leave open says config/embedding.yaml."""
        from fsh.core import embed
        s = embed.settings()  # without any setting of the environment: `serve` has taken them out
        key = (provider or s["provider"], model or s["model"])
        with self._models_lock:
            if key not in self._models:
                self._models[key] = Model(self, *key, s["cache_dir"], db)
                while len(self._models) > MODELS:
                    self._models.popitem(last=False)
            self._models.move_to_end(key)
            self._asked = key
            return self._models[key]

    def status(self) -> dict[str, Any]:
        now = time.monotonic()
        with self._models_lock:
            models = [{"provider": p, "model": m.vectors.model, "ready": m.ready.is_set(), **({"problem": m.problem} if m.problem else {})} for (p, _), m in self._models.items()]
        return {"pid": os.getpid(), "code_id": self.code, "up_sec": round(now - self.started, 1), "ends_in_sec": max(0, round(self.idle_sec - (now - self.last))),
                "answered": self.answered, "sent_back": self.sent_back, "refused": self.refused, "embedded": self.embedded, "memory_mb": _memory_mb(), "models": models}

    # --- vectors of new cards ---

    def give_way(self, of: tuple[str, Any]) -> None:
        """Called between small steps of the embedding: requests go first, and a database that was replaced is left alone."""
        for _ in range(20):
            if self.ending or db.identity(of[0]) != of[1]:
                raise NotHere("the database was replaced, or the daemon ends")
            if not self.busy():
                return
            time.sleep(0.05)

    def _keep(self) -> None:
        """Embeds new and changed cards of the database that belongs to the home folder, and counts the common words again when that is due."""
        done = seen = None
        rest = 1.0
        while not self.ending:
            time.sleep(rest)
            state, rest = db.state(self.own_db), 1.0
            if state == done or state is None:
                continue
            if state != seen:  # written within the last second; more may come
                seen = state
                continue
            started = time.monotonic()
            with self._models_lock:
                model = self._models.get(self._asked) if self._asked else None
            if model is None or not model.ready.is_set():
                continue
            ok = self._sync(model)
            rest = max(1.0, min(300.0, 10 * (time.monotonic() - started)) if ok else 5.0)  # at most a tenth of the time
            done = state if ok else None  # its own writes change the state too; then the next round finds nothing to do

    def _sync(self, model: Model) -> bool:
        try:
            conn = db.helper(self.own_db, 0.2, False)  # it does not wait for a command that writes, but comes back later
        except Error:
            return False
        try:
            if not _is_current(conn):
                return True
            model.keeper.db = (self.own_db, db.identity(self.own_db))
            report = model.vectors.sync(conn, KINDS)
            self.embedded += sum(k["embedded"] for k in report["kinds"].values())
            return True
        except (NotHere, Error, OSError, CliError):
            return False
        finally:
            model.keeper.db = None
            conn.close()


def _checked(given: Any, ctx: type[Ctx]) -> Ctx | None:
    """The caller's `Ctx`, when each field has its type."""
    types = {"db": str, "home": str, "cwd": str, "provider": str, "model": str, "run_id": (int, type(None)), "ui": bool, "width": int, "now": str, "stdin": (str, type(None))}
    if not isinstance(given, dict) or set(given) != set(ctx._fields) or not all(isinstance(given[k], t) for k, t in types.items()):  # type: ignore[arg-type]
        return None
    return ctx(**given)


def _same_view(sock: socket.socket) -> bool:
    """Does the caller see the same files under the same paths? A sandbox or a container may show it others, such as a `/tmp` of its own."""
    peer = client.peer_of(sock)
    try:
        return peer is not None and all(os.readlink(f"/proc/{peer[0]}/{what}") == os.readlink(f"/proc/self/{what}") for what in ("ns/mnt", "root"))
    except OSError:
        return False


def _memory_mb() -> int | None:
    try:
        with open("/proc/self/statm", encoding="ascii") as f:
            return int(f.read().split()[1]) * os.sysconf("SC_PAGE_SIZE") >> 20
    except (OSError, ValueError, IndexError):
        return None


def serve() -> None:
    """The process that `fsh/daemon.py` starts. Everything it needs to know stands in its environment, which only this user can read."""
    env = os.environ
    home, db, provider, model = (env.get(k, "") for k in ("FSH_HOME", "FSH_DB", "FSH_EMBED_PROVIDER", "FSH_EMBED_MODEL"))
    code, idle = env.get("FSH_DAEMON_CODE", ""), env.get("FSH_DAEMON_IDLE_SEC", "")
    idle_sec = float(idle) if idle.replace(".", "", 1).isdigit() else IDLE_SEC
    env.update({"FSH_DB": "", "FSH_EMBED_PROVIDER": "", "FSH_EMBED_MODEL": ""})  # each request brings its own
    os.umask(0o077)
    try:
        if home and code and client.code_id() == code:
            Server(home, db, provider, model, code, idle_sec, env.get("FSH_DAEMON_DB", "")).run()
    finally:
        os._exit(0)  # a thread may still embed or load


# --- `fsh daemon …` ---------------------------------------------------------------------------------------------------------------

def _tell(home: str, what: str, server: str = "") -> dict[str, Any] | None:
    try:
        got = client.request(home, ["daemon", what], {}, "", server=server)
    except OSError:
        return None
    try:
        return json.loads(got["out"]) if got and got.get("code") == 0 else None
    except (KeyError, TypeError, ValueError):
        return None


def _why_not(home: str, server: str = "") -> str:
    folder = client.folder_of(home)
    if client.is_off():
        return "FSH_NO_DAEMON switches it off"
    if not hasattr(socket, "SO_PEERCRED"):
        return "this system does not say which user asks, so there is no helper process here"
    if len(os.fsencode(os.path.join(folder, client.name_of(client.SOCKET, server)))) > client.MAX_PATH:
        return f"the path of its socket would be longer than {client.MAX_PATH} bytes"
    if os.path.lexists(folder) and not client.is_private(folder, client._user()):
        mode = stat.S_IMODE(os.lstat(folder).st_mode)
        return f"{folder} (mode {mode:04o}) is not a folder of yours alone; if you know why, delete it or run `chmod 700` on it"
    return "the next reading command starts it"


def status() -> Result:
    from fsh.core import config
    home, server = str(config.data_dir()), client.server_of(str(config.db_path()))
    until = time.monotonic() + START_SEC
    while (said := _tell(home, "status", server)) is None and holder(home, server) is not None and time.monotonic() < until:
        time.sleep(0.05)
    if said is None and (pid := holder(home, server)) is not None:
        raise CliError("CONFLICT", f"the helper process {pid or ''} lives and does not answer".replace("  ", " "), "`fsh daemon stop` ends it; commands run without it meanwhile")
    return Result({"running": said is not None, "home": home, **(said or {"why": _why_not(home, server)})})


def stop() -> Result:
    """Ends it after the answers it is giving. The next reading command starts a new one, unless FSH_NO_DAEMON=1 is set."""
    from fsh.core import config
    home, server = str(config.data_dir()), client.server_of(str(config.db_path()))
    pid = holder(home, server)
    if pid is None:
        return Result({"stopped": False, "running": False})
    if _tell(home, "stop", server) is None and pid:
        os.kill(pid, signal.SIGTERM)  # it holds the lock, so the number is still its own
    until = time.monotonic() + client.ANSWER_SEC + 5
    while time.monotonic() < until:
        if holder(home, server) != pid:
            return Result({"stopped": True, "running": False, "pid": pid})
        time.sleep(0.02)
    raise CliError("CONFLICT", f"the helper process {pid} does not end", f"look at it with `ps {pid}`, then `kill -9 {pid}`: it holds no data that could be lost")


def main(argv: list[str] | None = None) -> None:
    from fsh.commands._script import _Parser, _run
    p = _Parser(prog="fsh daemon", description="The helper process that answers reading commands fast. The first of them starts it; it ends after 30 minutes without one.")
    sub = p.add_subparsers(dest="cmd", required=True, parser_class=_Parser)
    for name, help_ in (("status", "does it run, what it has answered, how much memory it uses"), ("stop", "end it, after the answers it is giving")):
        c: argparse.ArgumentParser = sub.add_parser(name, help=help_)
        c.add_argument("--format", choices=["json", "text"], default="json")
    _run("daemon", p, list(sys.argv[1:] if argv is None else argv), lambda args: status() if args.cmd == "status" else stop())
