"""A temporary home folder with invented data and a real helper process, started by a command as for a user (FSH-04)."""

from __future__ import annotations

import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from fsh import daemon as client
from fsh.commands import daemon as server
from fsh.core import db, migrations
from fsh.run import Ctx
from tests import as_person, stores
from tests.integration import kb_cases as kb

FSH = str(Path(sys.executable).parent / "fsh")
CODE = client.code_id()
NOW = "2026-12-26T10:00:00Z"


class Home:
    """The path is short on purpose: below pytest's own folders the socket would be longer than 100 bytes and no daemon would start."""

    def __init__(self, scenario: str = "card", current: bool = True) -> None:
        self.folder = Path(tempfile.mkdtemp(prefix="fsh-d-", dir="/tmp"))
        self.home, self.db = str(self.folder / "home"), str(self.folder / "home/knowledge.db")
        kb.prepare(self.folder, scenario)
        if current:
            conn = db.helper(self.db, 5, False)
            migrations.migrate(conn, kb.ROOT / "migrations")
            conn.close()

        self.name = str(stores.database(self.db)) if stores.POSTGRES else self.db  # as the commands know it
        self.server = client.server_of(self.name)

    def file(self, kind: str) -> str:
        """`sock`, `lock` or `start` of this store."""
        return f"{self.home}/run/{client.name_of(f'fsh.{kind}', self.server)}"

    def env(self, **more: str) -> dict[str, str]:
        return kb.environment(self.folder, {"FSH_NO_DAEMON": "", **more})

    def fsh(self, *argv: str, alone: bool = False, stdin: str | None = None, timeout: float = 60, person: bool = False, **env: str) -> subprocess.CompletedProcess[str]:
        given: dict[str, Any] = {"stdin": subprocess.DEVNULL} if stdin is None else {"input": stdin}
        return subprocess.run([*([sys.executable, "-c", as_person.MAIN] if person else [FSH]), *argv], capture_output=True, text=True, cwd=self.folder, env=self.env(**({"FSH_NO_DAEMON": "1"} if alone else {}), **env), timeout=timeout, **given)

    def ctx(self, **over: Any) -> Ctx:
        return Ctx(self.name, self.home, str(self.folder), "hashing", "", None, False, 0, NOW, None)._replace(**over)

    def pid(self) -> int | None:
        return server.holder(self.home, self.server)

    def status(self) -> dict[str, Any]:
        """What `fsh daemon status` says, without a process for it."""
        try:
            with stores.meant(self.db):
                said = client.request(self.home, ["daemon", "status"], {}, "", server=self.server)
        except OSError:
            said = None
        return json.loads(said["out"]) if said else {}

    def up(self, **env: str) -> Home:
        """Start it the way it always starts, and wait until it answers also what needs the vectors."""
        Path(self.file("start")).unlink(missing_ok=True)  # else at most one try in 30 s
        self.fsh("person", "classes", **env)
        self.until(lambda: any(m["ready"] for m in self.status().get("models", [])), "it is not ready")
        return self

    @staticmethod
    def until(said: Any, what: str, sec: float = 30) -> None:
        end = time.monotonic() + sec
        while not said():
            assert time.monotonic() < end, what
            time.sleep(0.05)

    def ask(self, argv: list[str], ctx: Ctx | None = None, **over: Any) -> dict[str, Any] | None:
        """One raw request, without the checks of the client."""
        with stores.meant(self.db):
            return client.request(self.home, argv, {**(ctx or self.ctx())._asdict(), **over}, CODE, server=self.server)

    def helper_env(self) -> dict[str, str]:
        """As a command starts the helper process (`client._start`)."""
        return {**self.env(FSH_NO_DAEMON="1", FSH_DAEMON_CODE=CODE), "FSH_DB": self.name}

    def connect(self) -> socket.socket:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(20)
        s.connect(self.file("sock"))
        return s

    def line(self, argv: list[str], over: dict[str, Any] | None = None) -> bytes:
        with stores.meant(self.db):
            mine = {"settings": client.settings_of(self.server, CODE)} if self.server else {}
        return json.dumps({"v": 1, "code_id": CODE, "argv": argv, "ctx": self.ctx()._asdict(), **mine} | (over or {})).encode() + b"\n"

    def close(self) -> None:
        """Ends the daemon of this home, however it is doing, and only that one."""
        pid = self.pid()
        if pid:
            os.kill(pid, signal.SIGCONT)
            os.kill(pid, signal.SIGTERM)
            try:
                self.until(lambda: self.pid() is None, "it does not end", 15)
            except AssertionError:
                os.kill(pid, signal.SIGKILL)
                raise
        shutil.rmtree(self.folder, ignore_errors=True)
