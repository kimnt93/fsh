"""A command of fsh in a terminal of its own, for the ones that only the user may give: what is typed there, and what a pipe cannot do in its place.

An agent program may have started these tests, and fsh asks what stands above a command (IMP-R2). So the shell of this terminal is let go by its parent, as
the shell of a terminal window is: above it stand only the processes that take in orphans. `below` starts it under another name instead, to be an agent
program."""

from __future__ import annotations

import json
import os
import pty
import select
import signal
import subprocess
import sys
import time
from pathlib import Path

from fsh.core.caller import MARKS
from tests.conftest import clean_env

ROOT = Path(__file__).resolve().parents[2]
MAIN = "from fsh.cli import main; main()"
# The shell of the terminal: it starts one command and waits, tells how it ended, and passes a closed terminal on, as shells do.
SHELL = """
import json, os, signal, subprocess, sys
tty, report, stdin, stdout, argv = json.loads(sys.argv[1])
if tty:
    os.setsid()
    ends = [os.open(tty, os.O_RDWR)] * 3  # the first terminal that a new session opens is its own
    for n in (signal.SIGINT, signal.SIGQUIT):
        signal.signal(n, lambda *a: None)
else:
    ends = [os.open(os.devnull, os.O_RDWR)] * 3
p = subprocess.Popen(argv, stdin=ends[0] if stdin < 0 else stdin, stdout=ends[1] if stdout < 0 else stdout, stderr=ends[2] if stdout < 0 else subprocess.DEVNULL)
signal.signal(signal.SIGHUP, lambda *a: p.send_signal(signal.SIGHUP))
for fd in (stdin, stdout):
    if fd >= 0:
        os.close(fd)
os.write(report, b"%d\\n" % p.pid)
os.write(report, b"%d\\n" % p.wait())
"""
LET_GO = """
import os, sys, time
me = os.getpid()
if os.fork():
    os._exit(0)
while os.getppid() == me:
    time.sleep(0.001)
os.execv(sys.executable, [sys.executable, *sys.argv[1:]])
"""


class Terminal:
    """`with Terminal(home, "site", "on", "x") as t: t.wait_for("to go on"); t.type("x\\n"); t.end()`"""

    def __init__(self, home: Path, *argv: str, stdin: bool = True, stdout: bool = True, below: Path | None = None, code: str = MAIN, **env: str) -> None:
        self.ours, theirs = pty.openpty()
        report, told = os.pipe()
        self._report = os.fdopen(report)
        pipes = [os.pipe() if not end else (-1, -1) for end in (stdin, stdout)]
        (his_in, self.keys), (self.source, his_out) = pipes
        env = {k: v for k, v in clean_env(**{"HOME": str(home), "FSH_HOME": str(home), "PYTHONPATH": f"{clean_env()['PYTHONPATH']}:{ROOT}", **env}).items() if k not in MARKS or k in env}
        if below:
            below.parent.mkdir(parents=True, exist_ok=True)
            below.write_text(SHELL)
        how = json.dumps([os.ttyname(theirs), told, his_in, his_out, [sys.executable, "-c", code, *argv]])
        fds = [fd for fd in (told, his_in, his_out) if fd >= 0]
        subprocess.run([sys.executable, "-c", LET_GO, *([str(below)] if below else ["-c", SHELL]), how], env=env, pass_fds=fds, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
        for fd in fds:
            os.close(fd)
        self.source, self.keys = self.ours if stdout else self.source, self.ours if stdin else self.keys
        self._theirs = theirs  # held until the command has it, else the first look finds a terminal without anybody in it
        self.pid = int(self._report.readline())
        os.close(theirs)
        self.said, self._seen, self.exit = b"", 0, None

    def hear(self, seconds: float = 0.1) -> bool:
        """False: nothing more will come."""
        if select.select([self.source], [], [], seconds)[0]:
            try:
                part = os.read(self.source, 65536)
            except OSError:
                return False
            self.said += part
            return bool(part)
        return True

    @property
    def text(self) -> str:
        return self.said.decode("utf-8", "replace").replace("\r\n", "\n")

    def wait_for(self, words: str, seconds: float = 60, press: bytes = b"") -> None:
        """Until the terminal shows these words after what was typed last. `press`: this key again and again meanwhile."""
        until, last = time.monotonic() + seconds, time.monotonic()
        while (at := self.said.find(words.encode(), self._seen)) < 0:
            assert self.hear() and time.monotonic() < until, f"never came: {words}; it said: {self.text[-2000:]}"
            if press and time.monotonic() > last + 0.5:
                self.type(press)
                last = time.monotonic()
        self._seen = at + 1

    def type(self, keys: str | bytes) -> None:
        data = keys.encode() if isinstance(keys, str) else keys
        while data:
            data = data[os.write(self.keys, data[:2048]):]
            if self.keys == self.ours and self.source == self.ours:
                self.hear(0)

    def hang_up(self) -> None:
        os.close(self.ours)
        self.ours = -1

    def end(self, seconds: float = 60, press: bytes = b"") -> tuple[int, str]:
        """How it ended, and all that the terminal has shown. Python's `input` misses a Ctrl-C that comes between its question and its first look at the
        keys, and hears the next one: `press` is typed until the answer comes. One more while the program ends would end it by the signal."""
        until, last = time.monotonic() + seconds, time.monotonic()
        while self.ours >= 0 and time.monotonic() < until and self.hear() and not select.select([self._report], [], [], 0)[0]:
            if press and b'{"ok"' not in self.said and time.monotonic() > last + 0.5:
                try:
                    self.type(press)
                except OSError:
                    break
                last = time.monotonic()
        while self.ours >= 0 and select.select([self.source], [], [], 0)[0]:  # what it said last
            before = len(self.said)
            if not self.hear(0) or len(self.said) == before:
                break
        if select.select([self._report], [], [], max(0.0, until - time.monotonic()))[0]:
            self.exit = int(self._report.readline())
        assert self.exit is not None, f"it did not end; it said: {self.text[-2000:]}"
        return self.exit, self.text

    def __enter__(self) -> Terminal:
        return self

    def __exit__(self, *a: object) -> None:
        if self.exit is None:
            try:
                os.kill(self.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        for fd in {self.ours, self.source, self.keys} - {-1}:
            try:
                os.close(fd)
            except OSError:
                pass
        self._report.close()


def answer(text: str) -> dict:
    return json.JSONDecoder().raw_decode(text[text.rindex('{"ok"'):])[0]  # the terminal may show a second Ctrl-C behind the answer


def run(home: Path, *argv: str, types: str = "", stdin: bool = True, stdout: bool = True, **more: object) -> tuple[int, str]:
    """`fsh …` in a terminal, into which `types` goes when it asks. Without `stdin` or `stdout` that end is a pipe."""
    with Terminal(home, *argv, stdin=stdin, stdout=stdout, **more) as t:  # type: ignore[arg-type]
        if not stdin or not stdout:
            t.type(types)
        if not stdin:
            os.close(t.keys)
            t.keys = -1
        else:
            while stdout and b"to go on" not in t.said and t.hear():
                pass
            if b"to go on" in t.said:
                t.type(types)
        return t.end(press=b"\x03" if types == "\x03" else b"")


def fsh(home: Path, *argv: str, **how: object) -> dict:
    """The answer of `run`."""
    return answer(run(home, *argv, **how)[1])  # type: ignore[arg-type]


def talk(home: Path, *argv: str, steps: list[tuple[str, str]], hang_up: bool = False, **more: object) -> tuple[str, dict | None]:
    """A conversation: at each step wait until the terminal shows these words after what was typed last, then type. What the terminal got in the end, and the
    answer of the command. `hang_up`: close the terminal after the last step."""
    with Terminal(home, *argv, **more) as t:  # type: ignore[arg-type]
        keys = ""
        for words, keys_ in steps:
            t.wait_for(words, press=b"\x03" if keys == "\x03" else b"")
            keys = keys_
            t.type(keys)
        if hang_up:
            t.hang_up()
        _, text = t.end(press=b"\x03" if keys == "\x03" else b"")
        return text, None if hang_up else answer(text)
