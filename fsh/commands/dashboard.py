"""`fsh dashboard`: the page of the owner on this computer (contract C14, ADR-016). It only shows; no request of it changes anything.

A program with a shell can ask a local server, and so can a foreign page in the owner's browser. Both get nothing: each request names the exact address of
this server (DSH-R2), and each question carries a key that only the browser has that opened the link from the terminal (DSH-R3, DSH-R4). Who has started the
dashboard is asked once, and goes along with each question, so a program that starts one sees what a program sees (DSH-R7).

A question is a name of the list below with checked values. It becomes a reading command of fsh, which the helper process answers, else this process (DSH-R1,
DSH-R5). No request is written anywhere, errors included: an address holds what the owner searches for."""

from __future__ import annotations

import argparse
import contextlib
import functools
import hmac
import json
import os
import re
import secrets
import signal
import socket
import socketserver
import sys
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Iterator, NamedTuple
from urllib.parse import unquote_to_bytes

from fsh import daemon
from fsh.core import output, taxonomy
from fsh.core.output import CliError, Look, Result

if TYPE_CHECKING:
    from fsh.run import Ctx, Reply

HOST, PORT = "127.0.0.1", 9878
CONNECTIONS = 32  # a browser opens six to twelve; when none of them rests, one more is closed at once, without an answer
SILENT_SEC = 30.0  # for a whole request to arrive, and for an answer to be taken
MAX_LINE, MAX_HEAD, MAX_HEADERS = 8192, 65536, 100
METHODS = ("GET", "POST", "HEAD", "PUT", "DELETE", "PATCH", "OPTIONS", "TRACE", "CONNECT")

# The policy: scripts, styles, fonts and requests only from this server, nothing inline, no text that becomes HTML, no frame around the page.
HEADERS = {
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; img-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; "
                               "frame-ancestors 'none'; require-trusted-types-for 'script'; trusted-types 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Cache-Control": "no-store",
}
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".woff2": "font/woff2", ".svg": "image/svg+xml", ".txt": "text/plain; charset=utf-8"}
REASONS = {200: "OK", 400: "Bad Request", 403: "Forbidden", 404: "Not Found", 405: "Method Not Allowed", 409: "Conflict", 414: "URI Too Long", 421: "Misdirected Request",
           431: "Request Header Fields Too Large", 500: "Internal Server Error", 501: "Not Implemented"}


# --- the questions --------------------------------------------------------------------------------------------------------

def _one_of(*words: str) -> str:
    return "|".join(re.escape(w) for w in words)


# Each value passes its pattern as a whole before a command sees it. A number has at most 18 digits, which SQLite can hold.
NUMBER, COUNT, DAY = "[1-9][0-9]{0,17}", "[1-9][0-9]{0,3}", "[0-9]{4}-[0-9]{2}-[0-9]{2}"
PERSON = "[a-z0-9]+(?:-[a-z0-9]+)*"
WORDS = "[^\0\ud800-\udfff]"
FLAG = "yes"  # `blind=yes` is `--blind`
NODE = f"card:{NUMBER}|person:{PERSON}|(?:term|content):[^\0-\x1f\x7f\ud800-\udfff]{{1,500}}"


class Question(NamedTuple):
    words: tuple[str, ...]  # the command, with what is fixed
    values: dict[str, str] = {}  # what may be asked for, each with its pattern
    needs: str = ""  # the value without which it is no question; it stands last, behind `--`


QUESTIONS: dict[str, Question] = {
    "stats": Question(("stats", "--support")),
    "runs": Question(("run", "list", "--limit=5")),
    "gaps": Question(("gap", "list")),
    "queue": Question(("queue", "list", "--limit=200")),
    "people": Question(("person", "list", "--limit=5000")),
    "search": Question(("search",), {"q": WORDS + "{1,500}", "types": _one_of("cards", "contents", "persons", "skills"), "kind": _one_of(*(x["id"] for x in taxonomy.CARD_KIND)),
                                     "category": _one_of(*(x["id"] for x in taxonomy.CARD_CATEGORY)), "evidence-min": _one_of(*(x["id"] for x in taxonomy.CARD_EVIDENCE)),
                                     "min-persons": COUNT, "limit": COUNT}, "q"),
    "card": Question(("card", "get", "--why", "--links"), {"id": NUMBER}, "id"),
    "timeline": Question(("timeline",), {"node": NODE}, "node"),
    "graph": Question(("graph",), {"node": NODE, "depth": "[12]", "from": DAY, "to": DAY, "limit": COUNT}, "node"),
    "person": Question(("person", "get", "--blind"), {"id": PERSON}, "id"),
    "cards-of": Question(("person", "cards", "--short"), {"id": PERSON}, "id"),
    "rulebook": Question(("rulebook", "get"), {"id": PERSON}, "id"),
    "questions": Question(("review", "list", "--type=person"), {"status": _one_of("open", "owner", "settled"), "person": PERSON, "by": "owner", "blind": FLAG, "limit": COUNT}),
    "samples": Question(("review", "list", "--type=sample", "--blind"), {"status": _one_of("open", "settled"), "limit": COUNT}),
    "contradictions": Question(("review", "list", "--type=contradiction"), {"status": _one_of("open", "explained", "withdrawn", "any"), "card": NUMBER, "limit": COUNT}),
}


def _helper(_: str) -> Result:
    from fsh.commands import daemon as command
    return command.status()


def _sites(_: str) -> Result:
    from fsh.commands import site
    return site.show_list()


def _sessions(who: str) -> Result:
    from fsh.commands import agent
    return agent.sessions(argparse.Namespace(limit=20), who)


def _improvement(who: str) -> Result:
    from fsh.commands import improve
    return improve.status(who)


# These have a parser of their own and never go to the helper process, so the function behind the command answers.
OWN: dict[str, tuple[str, Callable[[str], Result]]] = {"helper": ("daemon.status", _helper), "sites": ("site.list", _sites), "sessions": ("agent.sessions", _sessions), "improvement": ("improve.status", _improvement)}


def _text(raw: str) -> str:
    """One name or value of an address. Python's own reading passes over a broken `%` and over bytes that are no text."""
    if re.search("%(?![0-9A-Fa-f]{2})", raw):
        raise CliError("USAGE", "the address holds a broken % sign")
    try:
        return unquote_to_bytes(raw.replace("+", " ")).decode("utf-8")
    except UnicodeDecodeError:
        raise CliError("USAGE", "the address holds bytes that are no text") from None


def values_of(query: str) -> dict[str, str]:
    """`a=1&b=2`; each name once."""
    found: dict[str, str] = {}
    for part in query.split("&") if query else ():
        name, equals, value = part.partition("=")
        name = _text(name)
        if not equals or name in found:
            raise CliError("USAGE", "each value of the address has a name and stands there once")
        found[name] = _text(value)
    return found


def command_of(name: str, query: str) -> list[str]:
    """The command that answers this question. A value stands behind `=`, or last behind `--`, so it is never read as an option (DSH-R5)."""
    q = QUESTIONS[name]
    given = values_of(query)
    for key, value in given.items():
        if key not in q.values:
            raise CliError("USAGE", f"`{name}` does not know one of these values", f"it knows: {', '.join(q.values) or 'none'}")
        if not re.fullmatch(q.values[key], value):
            raise CliError("USAGE", f"`{key}` is not in its form")
    if q.needs and q.needs not in given:
        raise CliError("USAGE", f"`{name}` needs `{q.needs}`")
    last = ["--", given.pop(q.needs)] if q.needs else []
    return [*q.words, *(f"--{key}" if q.values[key] == FLAG else f"--{key}={value}" for key, value in given.items()), *last]


# --- the page ---------------------------------------------------------------------------------------------------------------

class File(NamedTuple):
    type: str
    body: bytes


def page_files(folder: Path) -> dict[str, File]:
    """The built page, by address. It is read once, so no address of a request ever leads to a file."""
    files = {f"/{p.relative_to(folder).as_posix()}": File(TYPES.get(p.suffix, "application/octet-stream"), p.read_bytes()) for p in sorted(folder.rglob("*")) if p.is_file()}
    if "/index.html" not in files:
        raise CliError("NOT_FOUND", f"the built page is missing in {folder}", "install fsh again; in a checkout `make web-build` builds it")
    return files


# --- the server --------------------------------------------------------------------------------------------------------------

class Refused(Exception):
    """An answer without a command behind it."""

    def __init__(self, status: int, code: str, message: str, hint: str | None = None) -> None:
        super().__init__(message)
        self.status, self.error = status, CliError(code, message, hint)


class Request(NamedTuple):
    method: str
    path: str
    query: str
    headers: dict[str, list[str]]  # by the name in small letters
    stays: bool  # the connection takes another request


class Reader:
    """The bytes of one connection, in lines. A whole request has 30 s, however its bytes arrive; what follows it stays for the next one."""

    def __init__(self, sock: socket.socket, clock: Callable[[], float] = time.monotonic) -> None:
        self.sock, self.clock, self.kept, self.until = sock, clock, b"", 0.0

    def start(self, rests: contextlib.AbstractContextManager[Any]) -> None:
        """Waits for the first bytes of a request, in `rests`."""
        self.until = self.clock() + SILENT_SEC
        if not self.kept:
            with rests:
                self._more()

    def _more(self) -> None:
        left = self.until - self.clock()
        if left <= 0:
            raise TimeoutError
        self.sock.settimeout(left)
        part = self.sock.recv(65536)
        if not part:
            raise EOFError
        self.kept += part

    def line(self, limit: int) -> bytes | None:
        """Without its end; None: longer than `limit`. Raises EOFError at the end of the connection and TimeoutError when the time is over."""
        while (at := self.kept.find(b"\n")) < 0:
            if len(self.kept) > limit:
                return None
            self._more()
        line, self.kept = self.kept[:at], self.kept[at + 1:]
        return line.removesuffix(b"\r") if len(line) <= limit else None


NO_REST = contextlib.nullcontext()
FIRST = re.compile(rb"([A-Za-z]{1,20}) (/[!-~]*) HTTP/1\.([01])")
HEADER = re.compile(rb"([!#$%&'*+.^_`|~0-9A-Za-z-]+):[ \t]*(.*?)[ \t]*", re.S)


def read_request(reader: Reader, rests: contextlib.AbstractContextManager[Any] = NO_REST) -> Request:
    """Stricter than `http.server`: that one answers half a first line without any headers, reads a folded header, and sends its own errors without the policy."""
    reader.start(rests)
    first = reader.line(MAX_LINE)
    if first is None:
        raise Refused(414, "USAGE", "the address is too long")
    m = FIRST.fullmatch(first)
    if not m:
        raise Refused(400, "USAGE", "this is no request of a browser")
    headers: dict[str, list[str]] = {}
    size = count = 0
    while (line := reader.line(MAX_HEAD)) != b"":
        size, count = size + len(line or b""), count + 1
        if line is None or size > MAX_HEAD or count > MAX_HEADERS:
            raise Refused(431, "USAGE", "the headers are too long")
        h = HEADER.fullmatch(line)
        if not h:
            raise Refused(400, "USAGE", "a header is not in its form")
        headers.setdefault(h[1].decode().lower(), []).append(h[2].decode("latin-1"))
    path, _, query = m[2].decode().partition("?")
    stays = m[3] == b"1" and "close" not in ",".join(headers.get("connection", [])).lower()
    return Request(m[1].decode(), path, query, headers, stays)


def _same(given: list[str] | None, secret: str) -> bool:
    """Exactly one, and this one. Compared as bytes: `compare_digest` takes no text beyond ASCII."""
    return given is not None and len(given) == 1 and hmac.compare_digest(given[0].encode("latin-1"), secret.encode())


STATUS = {0: 200, 2: 400, 6: 400, 5: 404, 8: 409}


class Dashboard(socketserver.ThreadingTCPServer):
    daemon_threads = True
    block_on_close = False
    allow_reuse_address = True  # a server that has just ended does not block the next one; one that lives does
    allow_reuse_port = False
    request_queue_size = 64

    def __init__(self, port: int, ctx: Ctx, files: dict[str, File]) -> None:
        self.ctx, self.files = ctx, files
        self.code_id = daemon.code_id()
        self.key = secrets.token_urlsafe(32)
        self._code: str | None = None
        self._lock = threading.Lock()
        self._places = threading.Semaphore(CONNECTIONS)
        self._resting: dict[Any, None] = {}  # connections that have had an answer and wait for the next request, the longest first
        try:
            super().__init__((HOST, port), Visit)
        except OSError as e:
            raise CliError("CONFLICT", f"port {port} cannot be used: {e.strerror}", "another dashboard may run already; `fsh dashboard --port 9879` takes another one") from None
        self.address = f"{HOST}:{self.server_address[1]}"

    # --- link, code and key ---

    def new_link(self) -> str:
        """Ends the code of the link before."""
        with self._lock:
            self._code = secrets.token_urlsafe(32)
            return f"http://{self.address}/#code={self._code}"

    def open(self, given: list[str] | None) -> str | None:
        """The key, for whoever brings the code first: it is gone before anybody gets an answer (DSH-R4)."""
        with self._lock:
            if self._code is None or not _same(given, self._code):
                return None
            self._code = None
        return self.key

    # --- connections ---

    @contextlib.contextmanager
    def rests(self, connection: Any) -> Iterator[None]:
        with self._lock:
            self._resting[connection] = None
        try:
            yield
        finally:
            with self._lock:
                self._resting.pop(connection, None)

    def _place(self) -> bool:
        """A browser keeps its connections open, Firefox twelve of them in a window. So one that rests gives way to a new one: a browser asks again by
        itself when an old connection has ended, and not when a new one has."""
        if self._places.acquire(blocking=False):
            return True
        with self._lock:
            if (longest := next(iter(self._resting), None)) is None:
                return False
            del self._resting[longest]
            with contextlib.suppress(OSError):
                longest.shutdown(socket.SHUT_RDWR)
        return self._places.acquire(timeout=1)

    def process_request(self, request: Any, client_address: Any) -> None:
        if not self._place():
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._places.release()
            raise

    def process_request_thread(self, request: Any, client_address: Any) -> None:
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._places.release()

    def handle_error(self, request: Any, client_address: Any) -> None:
        """Python would print the error here, with what the owner has asked for in it."""

    # --- answers ---

    def ask(self, name: str, query: str, gone: int) -> Reply:
        """The answer of the command, for whoever has started this dashboard. Raises `daemon.Gone` when nobody waits for a search any more."""
        from fsh.run import Reply, run
        if daemon.code_id() != self.code_id:
            raise CliError("CONFLICT", "fsh has changed: start the dashboard again", "Ctrl-C in its terminal, then `fsh dashboard`")
        if name in OWN:
            if query:
                raise CliError("USAGE", f"`{name}` takes no value")
            command, answer = OWN[name]
            return Reply(*output.answer(command, lambda: answer(self.ctx.caller), Look(), time.monotonic()))
        argv = command_of(name, query)
        ctx = self.ctx._replace(now=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
        if name != "search":
            return daemon.ask(argv, ctx) or run(argv, ctx)
        if (reply := daemon.ask(argv, ctx, gone)) is None:  # never the model or the vectors in this process
            if daemon.is_gone(gone):
                raise daemon.Gone
            reply = run([argv[0], "--mode=lexical", *argv[1:]], ctx)
        return reply


class Visit(socketserver.BaseRequestHandler):
    """One connection: a request, its answer, and the next one."""

    server: Dashboard

    def handle(self) -> None:
        reader = Reader(self.request)
        try:
            rests: contextlib.AbstractContextManager[None] = NO_REST  # until its first request it does not give way
            while self._one(reader, rests):
                rests = self.server.rests(self.request)
            self._let_go()
        except (OSError, EOFError, daemon.Gone):  # it has gone, or it was silent for too long
            pass

    def _let_go(self) -> None:
        """What is still unread would make the system end the connection hard, and the answer could be lost on its way: takes it away, 2 s and 1 MB at most."""
        until, left = time.monotonic() + 2, 1 << 20
        self.request.shutdown(socket.SHUT_WR)
        while left > 0 and (wait := until - time.monotonic()) > 0:
            self.request.settimeout(wait)
            part = self.request.recv(65536)
            if not part:
                return
            left -= len(part)

    def _one(self, reader: Reader, rests: contextlib.AbstractContextManager[None]) -> bool:
        """Answers one request. False: the connection ends."""
        asked = None
        try:
            asked = read_request(reader, rests)
            status, kind, body, more, stays = self._answer(asked)
        except Refused as e:
            status, kind, body, more, stays = e.status, "application/json", output.failure("dashboard", e.error, Look(), 0).encode(), {}, False
        except (OSError, EOFError, daemon.Gone):
            raise
        except Exception:  # noqa: BLE001 - said without a word of the request
            error = CliError("INTERNAL", "the dashboard could not answer", "ask again; when it stays so, start the dashboard again")
            status, kind, body, more, stays = 500, "application/json", output.failure("dashboard", error, Look(), 0).encode(), {}, False
        stays = stays and asked is not None and asked.stays
        head = [f"HTTP/1.1 {status} {REASONS[status]}", f"Content-Type: {kind}", f"Content-Length: {len(body)}", *(f"{k}: {v}" for k, v in {**HEADERS, **more}.items()),
                *([] if stays else ["Connection: close"])]
        self.request.settimeout(SILENT_SEC)
        self.request.sendall("\r\n".join([*head, "", ""]).encode() + (b"" if asked is not None and asked.method == "HEAD" else body))
        return stays

    def _answer(self, r: Request) -> tuple[int, str, bytes, dict[str, str], bool]:
        server = self.server
        if r.headers.get("host") != [server.address]:  # a foreign name that leads to this computer (DSH-R2)
            raise Refused(421, "URL_REFUSED", "this is not the address of the dashboard", f"open http://{server.address}/")
        if r.method not in METHODS:
            raise Refused(501, "UNSUPPORTED", "there is no such method")
        if r.method == "POST" and r.path == "/api/open":
            if (key := server.open(r.headers.get("x-fsh-code"))) is None:
                raise Refused(403, "LOGIN_REQUIRED", "this link was used already, or a newer one has taken its place", "press Enter in the terminal of `fsh dashboard` for a new link")
            return 200, "application/json", json.dumps({"key": key}).encode(), {}, False
        if r.method != "GET":
            raise Refused(405, "UNSUPPORTED", "the dashboard only shows")
        if "transfer-encoding" in r.headers or r.headers.get("content-length", ["0"]) != ["0"]:  # else the body would be read as the next request
            raise Refused(400, "USAGE", "a question has no body")
        if r.path != "/api" and not r.path.startswith("/api/"):
            file = server.files.get(r.path) or server.files["/index.html"]
            return 200, file.type, file.body, {}, True
        if not _same(r.headers.get("x-fsh-key"), server.key):
            raise Refused(403, "LOGIN_REQUIRED", "this page has no key", "press Enter in the terminal of `fsh dashboard` and open the new link")
        name = r.path.removeprefix("/api/")
        if name not in QUESTIONS and name not in OWN:
            raise Refused(404, "NOT_FOUND", "there is no such question")
        try:
            reply = server.ask(name, r.query, self.request.fileno())
            status, out = STATUS.get(reply.code, 500), reply.out
        except CliError as e:
            status, out = STATUS.get(output.EXIT_CODES[e.code], 500), output.failure("dashboard", e, Look(), 0)
        return status, "application/json", out.encode("utf-8", "backslashreplace"), {"X-Fsh-Asks-As": server.ctx.caller}, True


# --- the command ---------------------------------------------------------------------------------------------------------------

def _say(text: str) -> None:
    print(text, flush=True)


def _far(port: int) -> str | None:
    """For somebody who is logged in from another computer: the server never listens to the network."""
    return f"ssh -L {port}:{HOST}:{port} <server>" if os.environ.get("SSH_CONNECTION") else None


def _links_on_enter(server: Dashboard) -> None:
    """Until the end of the input. In the background, where the terminal is not ours to read, that is at once."""
    if hasattr(signal, "SIGTTIN"):
        signal.signal(signal.SIGTTIN, signal.SIG_IGN)
    try:
        while sys.stdin.readline():
            _say(f"  {server.new_link()}\n")
    except (OSError, ValueError):
        pass


def dashboard(port: int, files: dict[str, File]) -> None:
    """Serves until Ctrl-C."""
    from fsh import cli
    ctx = cli.caller([], False)._replace(run_id=None, width=0)  # who asks is found out here, once
    with Dashboard(port, ctx, files) as server:
        serving = threading.Thread(target=functools.partial(server.serve_forever, 0.1), daemon=True)
        serving.start()
        link, far, own = server.new_link(), _far(port), ctx.caller == "person"
        if not sys.stdout.isatty():
            output.emit("dashboard", {"link": link, "asks_as": ctx.caller, **({"from_afar": far} if far else {})})
        else:
            _say("\nThe dashboard runs on this computer. Open this link in your browser:\n\n"
                 f"  {link}\n")
            if not own:
                _say("A program has started this dashboard: words of pages stay hidden.\n")
            if far:
                _say(f"You are logged in from afar. Type this on your own computer first, with the name of this one:\n\n  {far}\n")
            _say(f"The link opens the page in one browser, once. {'Enter shows a new one. ' if sys.stdin and sys.stdin.isatty() else ''}Ctrl-C ends the dashboard.\n")
            if sys.stdin and sys.stdin.isatty():
                _links_on_enter(server)
        serving.join()


def main(argv: list[str] | None = None) -> None:
    from fsh.commands._script import _Parser
    from fsh.core import config
    output.begin()
    p = _Parser(prog="fsh dashboard", description="Your knowledge in the browser: overview, search, cards, people, graph, sources, and the questions that wait for you. The page runs on this computer alone, only shows, and opens with the link that this command prints.")
    p.add_argument("--port", type=int, default=PORT, help=f"on {HOST} (default: {PORT})")
    if hasattr(signal, "SIGPIPE"):  # `fsh.cli` leaves it to the system; a browser that goes away would then end the dashboard
        signal.signal(signal.SIGPIPE, signal.SIG_IGN)
    try:
        port = p.parse_args(sys.argv[1:] if argv is None else argv).port
        if not 1024 <= port <= 65535:
            raise CliError("USAGE", "--port is a number from 1024 to 65535")
        dashboard(port, page_files(config.PACKAGE_ROOT / "web" / "dist"))
    except CliError as e:
        output.fail("dashboard", e.code, e.message, e.hint)
    except KeyboardInterrupt:
        _say("")
    except BrokenPipeError:  # nobody has read the link
        os.dup2(os.open(os.devnull, os.O_WRONLY), 1)
        sys.exit(1)
