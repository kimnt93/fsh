"""A command of fsh in a real terminal, for the ones that only the user may give: what is typed there, and what a pipe cannot do in its place."""

from __future__ import annotations

import fcntl
import json
import os
import pty
import select
import signal
import subprocess
import sys
import termios
import time
from pathlib import Path

from tests.conftest import clean_env

ROOT = Path(__file__).resolve().parents[2]


def own_terminal() -> None:
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    fcntl.ioctl(0, termios.TIOCSCTTY, 0)


def fsh(home: Path, *argv: str, types: str = "", stdin: bool = True, stdout: bool = True, **env: str) -> dict:
    """`fsh …` in a terminal, into which `types` goes when it asks. Without `stdin` or `stdout` that end is a pipe."""
    ours, theirs = pty.openpty()
    pipe = subprocess.PIPE
    p = subprocess.Popen([sys.executable, "-c", "from fsh.cli import main; main()", *argv], stdin=theirs if stdin else pipe, stdout=theirs if stdout else pipe, stderr=subprocess.STDOUT if stdout else subprocess.DEVNULL,
                         env=clean_env(HOME=str(home), FSH_HOME=str(home), **{"PYTHONPATH": f"{clean_env()['PYTHONPATH']}:{ROOT}", **env}), start_new_session=True, preexec_fn=own_terminal if stdin else None)
    os.close(theirs)
    said, sent = b"", 0.0
    try:
        if not stdin:
            p.stdin.write(types.encode())
            p.stdin.close()
        until = time.monotonic() + 30
        source = ours if stdout else p.stdout.fileno()
        while time.monotonic() < until:
            if select.select([source], [], [], 0.1)[0]:
                try:
                    part = os.read(source, 65536)
                except OSError:
                    break
                if not part:
                    break
                said += part
            # Python's `input` misses a Ctrl-C that comes between its question and its first look at the keys, and hears the next one.
            if stdin and (b"to go on" in said or not stdout) and (not sent or types == "\x03" and time.monotonic() > sent + 0.5):
                os.write(ours, types.encode())
                sent = time.monotonic()
        p.wait(10)
    finally:
        if p.poll() is None:
            p.kill()
        os.close(ours)
        for s in (p.stdin, p.stdout):
            if s:
                s.close()
    text = said.decode().replace("\r\n", "\n")
    return json.JSONDecoder().raw_decode(text[text.rindex('{"ok"'):])[0]  # the terminal may show a second Ctrl-C behind the answer
