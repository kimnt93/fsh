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


def talk(home: Path, *argv: str, steps: list[tuple[str, str]], hang_up: bool = False, **env: str) -> tuple[str, dict | None]:
    """A conversation: at each step wait until the terminal shows these words after what was typed last, then type. What the terminal got in the end, and the
    answer of the command. `hang_up`: close the terminal after the last step."""
    ours, theirs = pty.openpty()
    p = subprocess.Popen([sys.executable, "-c", "from fsh.cli import main; main()", *argv], stdin=theirs, stdout=theirs, stderr=theirs,
                         env=clean_env(HOME=str(home), FSH_HOME=str(home), **{"PYTHONPATH": f"{clean_env()['PYTHONPATH']}:{ROOT}", **env}), start_new_session=True, preexec_fn=own_terminal)
    os.close(theirs)
    said, seen, left, again = b"", 0, list(steps), 0.0
    try:
        until = time.monotonic() + 60
        while time.monotonic() < until:
            if select.select([ours], [], [], 0.1)[0]:
                try:
                    part = os.read(ours, 65536)
                except OSError:
                    break
                if not part:
                    break
                said += part
            if left and (at := said.find(left[0][0].encode(), seen)) >= 0:
                keys = left.pop(0)[1]
                seen = at + 1
                os.write(ours, keys.encode())
                again = time.monotonic() if keys == "\x03" else 0.0
                if not left and hang_up:
                    break
            elif again and time.monotonic() > again + 0.5:  # see `fsh`
                os.write(ours, b"\x03")
                again = time.monotonic()
        if hang_up:
            os.close(ours)
        p.wait(20)
    finally:
        if p.poll() is None:
            p.kill()
        if not hang_up:
            os.close(ours)
    text = said.decode().replace("\r\n", "\n")
    assert not left, f"never asked: {[words for words, _ in left]}; it said: {text[-2000:]}"
    return text, None if hang_up else json.JSONDecoder().raw_decode(text[text.rindex('{"ok"'):])[0]
