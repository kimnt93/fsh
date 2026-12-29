"""What only SQLite knows of the database: the file, whose it is, its modes, and its copies. `fsh/core/pg.py` is the other one; both are used
through `fsh/core/db.py`."""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path

SIDES = ("-wal", "-shm", "-journal")


def make_file(path: Path) -> None:
    """DB-2: a new file is the user's alone (0600), and so is each folder made for it (0700), whatever the umask says. What is there keeps its mode. SQLite
    gives its files beside it the mode of the database."""
    make_folder(path.parent)
    try:
        os.close(os.open(path, os.O_CREAT | os.O_WRONLY | os.O_CLOEXEC, 0o600))  # writes nothing into a file that is there
    except PermissionError:  # one that may only be read: SQLite says so
        pass


def make_folder(folder: Path) -> None:
    for f in reversed([p for p in (folder, *folder.parents) if not p.exists()]):
        try:
            f.mkdir(mode=0o700)
        except FileExistsError:
            pass


def _tables(path: Path) -> dict[str, set[str]]:
    """The tables of the file with the names of their columns; asked in a way that writes nothing, neither into the file nor beside it."""
    quiet = not any(path.with_name(path.name + s).exists() for s in SIDES)
    conn = sqlite3.connect(f"{path.absolute().as_uri()}?mode=ro{'&immutable=1' if quiet else ''}", uri=True, timeout=10.0, isolation_level=None)
    try:
        names = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type IN ('table', 'view') AND name NOT LIKE 'sqlite\\_%' ESCAPE '\\'")]
        ask = [n for n in ("hypotheses", "sessions", "schema_migrations") if n in names]
        return {n: {r[1] for r in conn.execute(f"PRAGMA table_info({n})")} if n in ask else set() for n in names}
    finally:
        conn.close()


def whose(tables: dict[str, set[str]]) -> str | None:
    """Another program whose tables these are; None: nobody's, or those of fsh, of any version."""
    if {"dataset", "data_file"} <= tables.keys() or {"collection_run", "dataset_source"} & tables.keys():
        return "dth"
    if "null_hypothesis" in tables.get("hypotheses", ()) or {"session_id", "agents"} <= tables.get("sessions", set()):
        return "hph"
    if not tables or "contents" in tables or tables.keys() == {"schema_migrations"} and {"version", "name"} <= tables["schema_migrations"]:
        return None
    return "another program"


def check_owner(path: str | Path) -> None:
    """DB-5: before anything of the file is changed, a pragma included."""
    p = Path(path)
    try:
        if p.stat().st_size == 0:
            return
        owner = whose(_tables(p))
    except (FileNotFoundError, NotADirectoryError, PermissionError, sqlite3.DatabaseError):  # opening it says what is wrong
        return
    if owner:
        from fsh.core.output import CliError
        raise CliError("CONFLICT", f"{p} holds the tables of {owner}, not those of fsh: nothing was changed", "name another file with FSH_DB or --db, or another folder with DATABASE_DIR")


def copy(conn: sqlite3.Connection, dest: Path) -> Path:
    """A copy of the database with SQLite's own way, for the user alone."""
    make_file(dest)
    target = sqlite3.connect(dest)
    try:
        conn.backup(target)
    finally:
        target.close()
    return dest
