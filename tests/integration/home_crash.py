"""Runs `home.move` again and again in child processes and breaks each run at another moment: `python home_crash.py <mode> <old> <base>`.

A moment is one call from Python to the operating system or to SQLite that changes or opens a file (Python's own audit events, so the code
under test is not changed). Mode `kill` ends the process there, as `kill -9` does; mode `fail` lets the call raise "no space left on
device". Afterwards the same move runs once more without a fault. Prints one JSON object per moment."""

from __future__ import annotations

import errno
import json
import os
import sys
from pathlib import Path

from fsh.core import home, lite

EVENTS = {"open", "os.mkdir", "os.rename", "os.remove", "os.rmdir", "os.link", "os.symlink", "os.chmod", "os.utime", "shutil.copyfile", "shutil.copymode", "shutil.copystat", "shutil.rmtree", "sqlite3.connect"}


def child(mode: str, old: str, new: str, stop_at: int, out: int) -> None:
    seen = 0

    def hook(event: str, args: tuple) -> None:
        nonlocal seen
        if event not in EVENTS or not any(isinstance(a, (str, bytes, os.PathLike)) and (old in os.fsdecode(a) or new in os.fsdecode(a)) for a in args):
            return
        seen += 1
        if seen == stop_at:
            os.write(out, event.encode())
            if mode == "kill":
                os._exit(9)
            raise OSError(errno.ENOSPC, "no space left on device")

    sys.addaudithook(hook)
    try:
        home.move(old, new)
    except home.CliError:
        os._exit(1)
    os._exit(0)


def main() -> None:
    mode, old, base = sys.argv[1:]
    for n in range(1, 10_000):
        new = Path(base) / f"{mode}-{n}"
        r, w = os.pipe()
        pid = os.fork()
        if pid == 0:
            child(mode, old, str(new), n, w)
        os.close(w)
        event = os.read(r, 100).decode()
        os.close(r)
        code = os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])
        if not event:  # the move had fewer moments than n: all were tried
            break
        after = sorted(p.name for p in new.iterdir()) if new.is_dir() else []
        complete = False
        if home.DB in after:
            complete = lite.contents_of(new / home.DB) == lite.contents_of(Path(old) / home.DB) and all(home._is_there(e, Path(old), new) for e in home._entries(Path(old), home._left_behind(Path(old))))
        again = home.move(old, str(new))
        print(json.dumps({"n": n, "event": event, "code": code, "after": after, "complete": complete, "again": again["moved"], "to": str(new)}))


if __name__ == "__main__":
    main()
