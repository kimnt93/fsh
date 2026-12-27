"""A dashboard of the real code on a free port, over an invented store and a page of three small files, and a client that sends exactly the bytes it is told."""

from __future__ import annotations

import http.client
import json
import re
import socket
import threading
from pathlib import Path
from typing import Any, NamedTuple

from fsh.commands import dashboard
from fsh.run import Ctx

PAGE = {"index.html": "<!doctype html><title>fsh</title><script type=module src=/assets/page.js></script>", "assets/page.js": "document.title", "assets/page.css": "a{}"}


class Said(NamedTuple):
    status: int
    headers: dict[str, str]
    body: bytes

    @property
    def data(self) -> Any:
        said = json.loads(self.body)
        assert said["ok"], said
        return said["data"]

    @property
    def code(self) -> str:
        return json.loads(self.body)["error"]["code"]


def parse(raw: bytes) -> list[Said]:
    """Every answer in these bytes; nothing may be left over."""
    out = []
    while raw:
        head, _, rest = raw.partition(b"\r\n\r\n")
        first, *lines = head.decode().split("\r\n")
        headers = {k.lower(): v for k, v in (line.split(": ", 1) for line in lines)}
        assert len(headers) == len(lines), "a header stands there twice"
        size = int(headers["content-length"])
        out.append(Said(int(first.split(" ")[1]), headers, rest[:size]))
        raw = rest[size:]
    return out


def page(folder: Path) -> dict[str, dashboard.File]:
    for name, text in PAGE.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text, encoding="utf-8")
    return dashboard.page_files(folder)


class Served:
    """`with Served(ctx, folder) as s: s.ask("card", id="1")`"""

    def __init__(self, ctx: Ctx, folder: Path, port: int = 0) -> None:
        self.server = dashboard.Dashboard(port, ctx, page(folder))
        self.port, self.key = self.server.server_address[1], self.server.key
        threading.Thread(target=self.server.serve_forever, args=(0.05,), daemon=True).start()

    def connect(self) -> socket.socket:
        return socket.create_connection(("127.0.0.1", self.port), 60)

    def send(self, raw: bytes) -> bytes:
        """Everything that comes back until the server ends the connection."""
        with self.connect() as s:
            s.sendall(raw)
            got = b""
            while part := s.recv(65536):
                got += part
            return got

    def raw(self, path: str, method: str = "GET", host: str | None = "", key: str | None = "", more: str = "", stays: bool = False) -> bytes:
        """`host` and `key`: "" stands for the right one, None for none."""
        lines = [f"{method} {path} HTTP/1.1", *([f"Host: {host or self.server.address}"] if host is not None else []), *([f"X-Fsh-Key: {key or self.key}"] if key is not None else []), *([] if stays else ["Connection: close"])]
        return ("\r\n".join(lines) + "\r\n" + more + "\r\n").encode("latin-1")

    def get(self, path: str, **how: Any) -> Said:
        said, = parse(self.send(self.raw(path, **how)))
        return said

    def ask(self, name: str, **values: str) -> Said:
        from urllib.parse import urlencode
        asked = {k.replace("_", "-"): v for k, v in values.items()}
        return self.get(f"/api/{name}{'?' + urlencode(asked) if asked else ''}")

    def open(self, code: str, host: str = "") -> Said:
        return self.get("/api/open", method="POST", host=host, key=None, more=f"X-Fsh-Code: {code}\r\n")

    def code(self) -> str:
        return self.server.new_link().partition("#code=")[2]

    def __enter__(self) -> Served:
        return self

    def __exit__(self, *a: object) -> None:
        self.server.shutdown()
        self.server.server_close()


def without_time(body: bytes) -> bytes:
    return re.sub(rb'"elapsed_ms":\d+', b"", body)


# `fsh` as it is, with the small page in the place of the built one. A test hands it in here; the product has no switch for it.
SMALL_PAGE = """
import sys
from pathlib import Path
from fsh.commands import dashboard
folder, real = Path(sys.argv.pop(1)), dashboard.page_files
dashboard.page_files = lambda _: real(folder)
from fsh.cli import main
main()
"""


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Client:
    """What a browser does with the last link that the terminal shows."""

    def __init__(self, text: str) -> None:
        self.port, self.code = re.findall(r"http://127\.0\.0\.1:(\d+)/#code=([\w-]+)", text)[-1]
        self.key = ""
        self.opened, _, said = self._send("POST", "/api/open", {"X-Fsh-Code": self.code})
        self.key = json.loads(said).get("key", "")

    def _send(self, method: str, path: str, headers: dict[str, str]) -> tuple[int, str | None, str]:
        c = http.client.HTTPConnection("127.0.0.1", int(self.port), timeout=60)
        try:
            c.request(method, path, headers=headers)
            r = c.getresponse()
            return r.status, r.headers.get("X-Fsh-Asks-As"), r.read().decode()
        finally:
            c.close()

    def __call__(self, what: str) -> tuple[int, str | None, str]:
        return self._send("GET", f"/api/{what}", {"X-Fsh-Key": self.key})
