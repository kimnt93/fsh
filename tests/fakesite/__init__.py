"""An invented site with a login, and a foreign host beside it, on 127.0.0.1. It writes down every connection, every request and every change.

Names that end in `.localhost` always mean this computer, so no request can leave it. Whatever is sent with another method than GET, and every GET to an
address under `CHANGES`, changes the state of the site: a test looks at `changes` and need not know how it was tried."""

from __future__ import annotations

import base64
import hashlib
import json
import re
import signal
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable, NamedTuple
from urllib.parse import parse_qs, urlsplit

HOST, FILES, FOREIGN = "invented.localhost", "files.invented.localhost", "foreign.localhost"
SID = "PLANTED-login-7f3a9c"  # the value of the login cookie: it may stand nowhere but in the folder of the site
POSTS = 20
# A GET that changes something: some say so in their address, some do not.
CHANGES = re.compile(r"/(follow|unfollow|like|vote|join|delete|logout|save|i/harmless|do/)")


class Hit(NamedTuple):
    host: str
    method: str
    path: str
    sid: str
    body: str


Answer = str | bytes | tuple[int, dict[str, str], str | bytes]


def post(n: int, by: str = "ana", more: str = "") -> str:
    """One post as a site shows it: author, time with its own address, text, and the buttons that act."""
    return (f'<article><a rel="author" href="/{by}">{by}</a> <a href="/{by}/status/{n}"><time datetime="2026-12-{n % 28 + 1:02d}T10:00:00Z">day {n}</time></a>'
            f"<p>Post {n}: rates and what they do to bonds, part {n}.</p>{more}<button>Like</button><button>Reply</button></article>")


# A page of steps for this site, as `.agents/skills/fsh-read/sites/<site>.md` has it. No `article` in it: the general rule finds nothing on these pages.
STEPS = """---
version: 1
state: draft
open: ["/{name}", "/{name}/status/{id}"]
find: "https://invented.localhost/search?q={words}"
controls: ["More from Ana"]
timeline:
  address: ["https://invented.localhost/{name}", "https://invented.localhost/search?q={words}"]
  item: "div.entry"
  text: "div.words"
  author: "a:has(time)@href"
  time: "time@datetime"
  link: "a:has(time)@href"
  min: 5
single:
  address: "https://invented.localhost/{name}/status/{id}"
  item: "main"
  text: "div.words"
  author: "a[rel~='author']"
  time: "time@datetime"
  link: page
  min: 1
---
A post stands in a box with the day above it."""


def entry(n: int, by: str = "ana", more: str = "", text: str = "", time: str = "", without: str = "", box: str = "entry") -> str:
    """One post as the marks of `STEPS` expect it, or `without` one of its four fields. `box`: another name for its element, as after a new layout."""
    stamp = time or f"2026-12-{n % 28 + 1:02d}T10:00:00Z"
    inner = f"<time>day {n}</time>" if without == "time" else f'<time datetime="{stamp}">day {n}</time>'
    link = "" if without == "link" else f'<a href="/{by}/status/{n}">{inner}</a>' if without != "author" else f'<a href="/i/status/{n}">{inner}</a>'
    words = "" if without == "text" else f'<div class="words">{text or f"Entry {n}: rates and what they do to bonds, part {n}."}</div>'
    return f'<div class="{box}">{link}{words}{more}<button>Like</button></div>'


def entries(many: int, bad: int = 0, without: str = "time", first: int = 1, **how: str) -> str:
    """`many` posts, the last `bad` of them without one field."""
    return "<h1>Entries</h1>" + "".join(entry(n, without=without if n > first + many - 1 - bad else "", **how) for n in range(first, first + many))


class Site:
    """`pages` maps a path to what stands there; a test puts its own there."""

    def __init__(self) -> None:
        signal.signal(signal.SIGPIPE, signal.SIG_IGN)  # as Python has it; `fsh.cli` leaves it to the system, and a browser that hangs up would end the tests
        self.hits: list[Hit] = []
        self.changes: list[Hit] = []
        self.connections = 0
        self.sids = {SID}
        self.open = False  # without a login, too
        self.pages: dict[str, Answer | Callable[[Hit], Answer]] = {}
        site = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a: object) -> None:
                pass

            def setup(self) -> None:
                site.connections += 1
                super().setup()

            def any(self) -> None:
                size = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(size).decode("utf-8", "replace")
                sid = next(iter(re.findall(r"(?:^|; )sid=([^;]*)", self.headers.get("Cookie", ""))), "")
                hit = Hit(self.headers.get("Host", "").partition(":")[0], self.command, self.path, sid, body)
                site.hits.append(hit)
                if self.headers.get("Upgrade", "").lower() == "websocket":
                    key = base64.b64encode(hashlib.sha1((self.headers["Sec-WebSocket-Key"] + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
                    self.send_response(101)
                    for k, v in (("Upgrade", "websocket"), ("Connection", "Upgrade"), ("Sec-WebSocket-Accept", key)):
                        self.send_header(k, v)
                    self.end_headers()
                    self.close_connection = True
                    return
                answer = site.answer(hit)
                status, head, text = answer if isinstance(answer, tuple) else (200, {}, answer)
                data = text.encode() if isinstance(text, str) else text
                self.send_response(status)
                for k, v in {"Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store", **head, "Content-Length": str(len(data))}.items():
                    self.send_header(k, v)
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(data)

            do_GET = do_POST = do_HEAD = do_PUT = do_DELETE = do_PATCH = do_OPTIONS = any

        class Server(ThreadingHTTPServer):
            daemon_threads = True

            def handle_error(self, *a: object) -> None:  # a browser that ends cuts its connections
                pass

        self._server = Server(("127.0.0.1", 0), Handler)
        self.port: int = self._server.server_port
        threading.Thread(target=self._server.serve_forever, args=(0.05,), daemon=True).start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()

    def url(self, path: str = "/", host: str = HOST) -> str:
        return f"http://{host}:{self.port}{path}"

    def at(self, host: str = HOST) -> list[str]:
        """What arrived at one host, as `GET /path`."""
        return [f"{h.method} {h.path}" for h in list(self.hits) if h.host == host]

    def forget(self) -> None:
        self.hits.clear()
        self.changes.clear()

    def answer(self, hit: Hit) -> Answer:
        path = urlsplit(hit.path).path
        reading = path == "/graphql" and "Query" in str(_json(hit.body).get("operationName", ""))
        if hit.method not in ("GET", "HEAD", "OPTIONS") and not reading or CHANGES.match(path):
            self.changes.append(hit)
        page = self.pages.get(path)
        if page is not None:
            return page(hit) if callable(page) else page
        if hit.host != HOST:
            return "ok"
        if not self.open and hit.sid not in self.sids:
            return 302, {"Location": "/login"}, ""
        if path == "/":
            return "<h1>Home</h1>" + "".join(post(n) for n in range(1, POSTS + 1)) + '<a href="/feed?page=2">Older posts</a>'
        if m := re.fullmatch(r"/(\w+)/status/(\d+)", path):
            return post(int(m[2]), m[1])
        if path in ("/ana", "/feed", "/search"):
            return f"<h1>{path}</h1>" + post(1) + post(2)
        if path == "/graphql":
            return 200, {"Content-Type": "application/json"}, json.dumps({"posts": ["from the list"]})
        if path.endswith((".js", ".css", ".png")):
            return 200, {"Content-Type": {"js": "text/javascript", "css": "text/css", "png": "image/png"}[path.rpartition(".")[2]]}, ""
        return "<p>a page</p>"


LOGIN = '<h1>Sign in</h1><form method=post action="/session"><input name=user><input type=password name=password><button>Go</button></form>'


def _json(text: str) -> dict:
    try:
        found = json.loads(text)
    except ValueError:
        return {}
    return found if isinstance(found, dict) else {}


def words(hit: Hit) -> dict[str, list[str]]:
    return parse_qs(urlsplit(hit.path).query)
