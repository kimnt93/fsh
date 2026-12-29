"""SQLite connection rules (specs/01-database.md §1)."""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from fsh.core import config, lite

MIN_SQLITE = (3, 38, 0)


def connect(path: str | Path | None = None) -> sqlite3.Connection:
    """Open the knowledge database with the mandatory pragmas.

    The connection is in autocommit mode (`isolation_level=None`); use `transaction()` for writes.
    """
    p = Path(path) if path else config.db_path()
    lite.check_owner(p)
    lite.make_file(p)
    conn = sqlite3.connect(p, timeout=10.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 10000")
    conn.execute("PRAGMA synchronous = NORMAL")
    return conn


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """`BEGIN IMMEDIATE` so concurrent writers wait instead of failing mid-transaction."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")


@contextmanager
def savepoint(conn: sqlite3.Connection, name: str = "sp") -> Iterator[sqlite3.Connection]:
    """One SAVEPOINT per item inside an open transaction; a failure rolls back only this item."""
    conn.execute(f"SAVEPOINT {name}")
    try:
        yield conn
    except BaseException:
        conn.execute(f"ROLLBACK TO {name}")
        conn.execute(f"RELEASE {name}")
        raise
    else:
        conn.execute(f"RELEASE {name}")


def backup_new(conn: sqlite3.Connection, dest: str | Path) -> Path:
    """The same into a file that this call makes: one that is there, a link too, is a `FileExistsError` and stays as it is (PPL-R10). A copy that fails leaves no file."""
    d = Path(dest)
    lite.make_folder(d.parent)
    os.close(os.open(d, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    try:
        return backup(conn, d)
    except BaseException:
        d.unlink(missing_ok=True)
        raise


def backup(conn: sqlite3.Connection, dest: str | Path) -> Path:
    """Copy the database with the SQLite backup API."""
    return lite.copy(conn, Path(dest))


def default_backup_path(conn_path: Path, suffix: str = "") -> Path:
    """In `backups/` beside the database. In the folder that dth, hph and fsh share, the name says whose it is."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return conn_path.parent / "backups" / f"{'fsh' if conn_path.name == config.SHARED_DB else 'knowledge'}-{stamp}{suffix}.db"


def dumps(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def loads(text: str | None, default: Any = None) -> Any:
    return json.loads(text) if text else default


def row_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


def db_file(conn: sqlite3.Connection) -> Path:
    row = conn.execute("PRAGMA database_list").fetchone()
    return Path(row["file"])
