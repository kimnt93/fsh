"""`make -C web live`: the built page on the real commands, in Chromium and Firefox.

The dashboards run on this computer as the owner runs them, each in a terminal of its own, over the invented and hostile store of `store.py`. The browsers
run in the pinned image and share the network of this computer, because a dashboard answers at 127.0.0.1 only. A small server beside them, at 127.0.0.1
too, does what a person does in the terminal: it starts a dashboard, presses Enter for a link, ends one, pastes a command of the page and types what it asks
for. It also reads a list of answers as the command does, and serves the foreign page of the tests.

    uv run python -m tests.dashboard.live --image mcr.microsoft.com/playwright:…   [what `playwright test` takes]"""

from __future__ import annotations

import argparse
import http.server
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlsplit

from fsh.core.output import CliError
from fsh.core.user_cli import answers_of, cards_of
from tests.dashboard import store
from tests.dashboard.serving import Client, free_port
from tests.integration.terminal import ROOT, Terminal

LINK = re.compile(r"http://127\.0\.0\.1:\d+/#code=[\w-]+")
SITES = """
from fsh.browser import steps
from fsh.core import sites
with sites.opened() as db:
    for name, until in (("reddit", 4e9), ("x", 4e9)):
        sites.keep_login(db, sites.find(name, {}), until, "invented")
    sites.end_login(db, sites.find("x", {}))
    for host in ("imported.example", "ended.example", "stopped.example"):
        site = sites.add(db, f"https://{host}/")
        sites.turn_on(db, site)
        sites.keep_login(db, site, 4e9, "invented")
        if host.startswith("ended"):
            sites.end_login(db, site)
        if host.startswith("stopped"):
            sites.stop(db, site, "it has shown a check")
    sites.turn_on(db, sites.find("substack", {}))
for page in "ab":
    steps.failed(steps.of("substack"), page, "2 of 9 posts are complete")
"""
# A shell reads the line as the owner has pasted it, and `fsh` in it is this checkout.
SHELL = "import os, sys; os.execvp('bash', ['bash', '-c', sys.argv[1]])"
FSH = f"""#!{sys.executable}
from fsh.cli import main
main()
"""


class Dashboards:
    """`fsh dashboard` in terminals, by the port: started by the owner, or below a program with the name of an agent."""

    def __init__(self, home: Path) -> None:
        self.home, self.running, self.lock = home, {}, threading.Lock()
        self.running: dict[int, tuple[Terminal, str]]
        self.envs: dict[int, dict[str, str]] = {}
        self.rows: dict[int, dict[str, Any]] = {}
        self.env = {"FSH_HOME": str(home / "fsh"), "FSH_EMBED_PROVIDER": "hashing", "SSH_CONNECTION": "", "TERM": "dumb", **{n: str(home / "xdg") for n in ("XDG_STATE_HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME")}}

    def start(self, who: str, port: int = 0) -> dict[str, Any]:
        """The program has no helper process, so both ways of an answer are tried. `new`: a person who has no store yet, and no helper. `own`: a person with a
        store for this dashboard alone, for a test that changes it."""
        port = port or free_port()
        below = self.home / "bin" / "claude" if who == "agent" else None
        env = {**self.env, "FSH_NO_DAEMON": "" if who == "person" else "1", **({"FSH_HOME": str(self.home / "new")} if who == "new" else {})}
        if who == "own":
            env |= {"FSH_HOME": str(self.home / f"own{port}"), "FSH_NO_DAEMON": ""}
            self.rows[port] = store.build(Path(env["FSH_HOME"]) / "knowledge.db")
        self.envs[port] = env
        t = Terminal(self.home, "dashboard", "--port", str(port), below=below, **env)
        t.wait_for("Ctrl-C ends")
        assert ("A program has started this dashboard" in t.text) == (who == "agent"), t.text
        self.running[port] = t, who
        return {"port": port, "link": LINK.findall(t.text)[-1]}

    def link(self, port: int) -> dict[str, Any]:
        t, _ = self.running[port]
        before = len(LINK.findall(t.text))
        t.type("\n")
        while len(found := LINK.findall(t.text)) == before:
            assert t.hear(30), "the dashboard has ended"
        return {"port": port, "link": found[-1]}

    def key(self, who: str) -> dict[str, Any]:
        """One that is open already: its key, for the tests that are not about the link."""
        made = self.start(who)
        return {**made, "key": Client(made["link"]).key, "rows": self.rows.get(made["port"])}

    def paste(self, port: int, line: str, word: str) -> dict[str, Any]:
        """Into another terminal of the same computer, and the word behind it when the command asks for one."""
        path = self.home / "path" / "fsh"
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(FSH, encoding="utf-8")
            path.chmod(0o755)
        with Terminal(self.home, line, code=SHELL, **{**self.envs[port], "PATH": f"{path.parent}:{os.environ['PATH']}"}) as t:
            while "to go on" not in t.text and t.hear():
                pass
            if "to go on" in t.text:
                t.type(f"{word}\n")
            code, text = t.end()
        return {"exit": code, "text": text}

    def read_list(self, text: str, about: str = "person") -> dict[str, Any]:
        try:
            if about == "sample":
                return {"answers": [{"type": "sample", "id": a.number, "mark": a.mark, "as": a.answer, "cause": a.cause, "seconds": a.seconds} for a in cards_of(text)]}
            return {"answers": [{"type": "person", "id": a.review_id, "mark": a.mark, "as": a.answer, "person": a.person, "seconds": a.seconds} for a in answers_of(text)]}
        except CliError as e:
            return {"code": e.code}

    def stop(self, port: int) -> dict[str, Any]:
        t, who = self.running.pop(port)
        t.type("\x03")
        code, _ = t.end(30, press=b"\x03")
        t.__exit__()
        if who == "own":
            stop_helper({**self.envs[port], "HOME": str(self.home)})
        return {"exit": code}


def stop_helper(env: dict[str, str]) -> None:
    subprocess.run([sys.executable, "-c", "from fsh.cli import main; main()", "daemon", "stop"], env={**os.environ, "PYTHONPATH": str(ROOT), **env, "FSH_NO_DAEMON": ""}, check=False, stdout=subprocess.DEVNULL)


def control(boards: Dashboards, port: int) -> http.server.ThreadingHTTPServer:
    class Control(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            url = urlsplit(self.path)
            asked: dict[str, Any] = {k: int(v) if k == "port" else v for k, v in parse_qsl(url.query, keep_blank_values=True)}
            if url.path not in ("/start", "/link", "/key", "/stop", "/paste", "/read_list", "/foreign"):  # a browser asks for an icon
                return self.send_error(404)
            if url.path == "/foreign":
                kind, body = "text/html", b"<!doctype html><title>foreign</title><p>a foreign page"
            else:
                with boards.lock:
                    body, kind = json.dumps(getattr(boards, url.path[1:])(**asked)).encode(), "application/json"
            self.send_response(200)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a: object) -> None:
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", port), Control)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--image", required=True)
    args, more = p.parse_known_args()
    folder = Path(tempfile.mkdtemp(prefix="fsh-live-"))
    home = folder / "h"
    boards = Dashboards(home)
    fsh = {**os.environ, "HOME": str(home), "PYTHONPATH": str(ROOT), **boards.env}
    server = None
    try:
        rows = store.build(home / "fsh" / "knowledge.db")
        subprocess.run([sys.executable, "-c", SITES], env=fsh, check=True)
        person, agent = ([boards.key(who) for _ in range(2)] for who in ("person", "agent"))
        server = control(boards, free_port())
        live = {"control": f"http://127.0.0.1:{server.server_address[1]}", "person": person, "agent": agent, "rows": rows, "hidden": store.HIDDEN, "ran": store.RAN}
        return subprocess.run(["docker", "run", *shlex.split(os.environ.get("DOCKER_ARGS", "")), "--rm", "--init", "--ipc=host", "--network", "host", "--user", f"{os.getuid()}:{os.getgid()}",
                               "-e", "HOME=/tmp", "-e", "CI", "-e", f"LIVE={json.dumps(live)}", "-v", f"{ROOT / 'web'}:/work", "-w", "/work",
                               args.image, "npx", "playwright", "test", "--config", "live/playwright.config.ts", *more]).returncode
    finally:
        for port in list(boards.running):
            boards.stop(port)
        if server:
            server.shutdown()
        stop_helper(fsh)
        shutil.rmtree(folder, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
