"""How much may be sent, and when: the arithmetic of the limits, and the files in which the counts stand.

`wait_for` and `Taken` are pure, without a clock: SIT-R2, SIT-R3, SRC-R1 and SRC-R2 rest on them, and `logic/lean` proves them. Times are whole
milliseconds. A request is written down before it is sent, so a killed one is counted.

The clock of the computer can be wrong. Set back, it frees nothing: a request that then seems to lie in the future counts as if it were sent when
the clock was seen to be lower. Set ahead, it counts as time that has passed. Set far ahead and corrected, everything is free again after one window."""

from __future__ import annotations

import os
import sqlite3
import stat
from contextlib import contextmanager
from pathlib import Path
from typing import Iterable, Iterator, NamedTuple

from fsh.core.output import CliError

HOUR = 3_600_000
DAY = 24 * HOUR


# --- the arithmetic ---------------------------------------------------------------------------------------

def ms(now: float) -> int:
    return round(now * 1000)


class Taken(NamedTuple):
    """One request or step: what the clock said, and the lowest time it has shown since (`at`)."""

    said: int
    at: int

    def seen(self, now: int) -> Taken:
        return Taken(self.said, min(self.at, now))

    def age(self, now: int) -> int:
        """Never more than the time that has really passed, as long as nobody sets the clock ahead."""
        return now - (self.said if self.said <= now else min(self.at, now))


def wait_for(ages: Iterable[int], window: int, limit: int) -> int:
    """How long until one more is allowed, when at most `limit` may be younger than `window`; 0: now."""
    young = sorted(a for a in ages if a < window)
    return window - young[limit - 1] if len(young) >= limit else 0


def on_day(taken: Iterable[Taken], counted: int, now: int) -> int:
    """How many of today's requests are used: those `counted` under this UTC day, and those of the last 24 hours that a clock set back has moved to
    a later day."""
    return counted + sum(1 for t in taken if t.said // DAY > now // DAY and t.age(now) < DAY)


def until_tomorrow(now: int) -> int:
    return DAY - now % DAY


# --- the files --------------------------------------------------------------------------------------------

def state_folder() -> Path:
    """One place per user of this computer, whatever `FSH_HOME` says: two home folders share their limits."""
    return Path.home() / ".local" / "state" / "fsh"


def _unsafe(path: Path, found: os.stat_result) -> str | None:
    if stat.S_ISLNK(found.st_mode):
        return "it is a symbolic link"
    if not stat.S_ISREG(found.st_mode):
        return "it is not a file"
    if found.st_uid != os.geteuid():
        return "it belongs to another user"
    return "others can open it" if found.st_mode & 0o077 else None


def unreadable(path: Path, why: object) -> CliError:
    return CliError("CONFLICT", f"the counts and switches in {path} cannot be used: {why}", "fsh sends nothing without them; only the owner of this computer looks after this file")


def open_file(path: Path, tables: str, make: bool = True) -> sqlite3.Connection | None:
    """The database at `path`, made with mode 0600 and never opened through a link. Without `make`: None when it is missing, and nothing is written."""
    try:
        if make:
            try:
                os.close(os.open(path, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600))
            except FileExistsError:  # not opened here: closing it would take away the locks of this process
                pass
        if why := _unsafe(path, os.lstat(path)):
            raise unreadable(path, why)
        db = sqlite3.connect(f"{path.resolve().as_uri()}?mode=rw", uri=True, timeout=30, isolation_level=None, check_same_thread=False)
    except FileNotFoundError as e:
        if make:
            raise unreadable(path, e.strerror) from None
        return None
    except (OSError, sqlite3.Error) as e:
        raise unreadable(path, e) from None
    try:
        db.row_factory = sqlite3.Row
        if make:
            with write(db):
                for table in tables.split(";"):
                    db.execute(table)
        elif not db.execute("SELECT count(*) FROM sqlite_master").fetchone()[0]:  # it was just being made
            db.close()
            return None
    except sqlite3.Error as e:
        db.close()
        raise unreadable(path, e) from None
    return db


@contextmanager
def write(db: sqlite3.Connection) -> Iterator[None]:
    """One transaction that waits for its turn before it reads: what it reads stays true until it has written."""
    db.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        db.execute("ROLLBACK")
        raise
    db.execute("COMMIT")


def exhausted(conn: sqlite3.Connection, platform: str) -> bool:
    """For the queue: has this platform's source used up its hour or its day? It only looks."""
    from fsh.core import sources
    return sources.used_up(platform)
