"""The one way to the database (specs/01-database.md §1). Every other module asks here and does not know whether SQLite or PostgreSQL answers.

A statement is written once, in the words of SQLite, and goes to `conn.execute`. What the two do in different ways has a function below. `_of` chooses who
answers it: `fsh/core/lite.py` or `fsh/core/pg.py`. Only with a server is `pg.py` loaded, and SQLAlchemy with it."""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, ContextManager, Iterable, Iterator

from fsh.core import config, lite
from fsh.core.lite import Column, found_in

# `pg.Connection` speaks as SQLite's does, and its rows and errors do, too.
Connection, Cursor, Row = sqlite3.Connection, sqlite3.Cursor, sqlite3.Row
Error, DatabaseError, OperationalError, IntegrityError = sqlite3.Error, sqlite3.DatabaseError, sqlite3.OperationalError, sqlite3.IntegrityError
Place = "str | Path | config.Server"  # a file or a server


def _of(what: Any) -> Any:
    """The module that knows the database of this place or connection."""
    if isinstance(what, (sqlite3.Connection, Path)) or isinstance(what, str) and not what.startswith(config.SERVER):
        return lite
    from fsh.core import pg
    return pg


# --- opening -----------------------------------------------------------------------------------------------

def connect(where: Place | None = None) -> Connection:
    """The knowledge database, made when it is not there. The connection is in autocommit mode; use `transaction()` for writes."""
    where = where or config.db_path()
    return _of(where).connect(where)


def connect_locked(where: Place) -> Connection:
    """For an agent: without the words of `fsh/core/outside.py`, which is the only one that asks for it."""
    return _of(where).connect_locked(where)


def reader(where: Place, mode: str = "rw") -> Connection:
    """The database itself refuses a write on this connection. `mode`: of SQLite, `ro` or `rw`."""
    return _of(where).reader(where, mode)


def reader_locked(where: Place, mode: str = "rw") -> Connection:
    return _of(where).reader_locked(where, mode)


def asker(where: Place) -> Connection:
    """For a question that an agent has written in SQL."""
    return _of(where).asker(where)


def ask(conn: Connection, sql: str) -> Cursor:
    """Runs one SELECT that somebody has written; the database itself refuses everything else."""
    return _of(conn).ask(conn, sql)


def helper(where: Place, wait: float, reads_only: bool) -> Connection:
    """For the helper process: never makes a database, and waits no longer than `wait` seconds for another writer."""
    return _of(where).helper(where, wait, reads_only)


# --- the tables --------------------------------------------------------------------------------------------

def has(conn: Connection, table: str) -> bool:
    """Is there this table or view? An older database does not have all."""
    return _of(conn).has(conn, table)


def tables(conn: Connection, views: bool = False) -> list[str]:
    return _of(conn).tables(conn, views)


def columns(conn: Connection, table: str) -> list[Column]:
    """In their order: name, type, whether it may be empty, and its place in the primary key."""
    return _of(conn).columns(conn, table)


def own_words(conn: Connection) -> str:
    """Everything that the tables, views and triggers are made with: words of fsh itself."""
    return _of(conn).own_words(conn)


def tuples(conn: Connection, sql: str, *args: Any) -> list[tuple[Any, ...]]:
    """All rows as plain tuples, which is faster for some thousand."""
    return _of(conn).tuples(conn, sql, args)


# --- the word index ----------------------------------------------------------------------------------------

def snippet(conn: Connection, index: str, expr: str, rowid: int, marks: tuple[str, str, str], words: int) -> str:
    """The best piece of the first column of a row, the found words between the first two marks; the third stands for what was left out."""
    return _of(conn).snippet(conn, index, expr, rowid, marks, words)


def words_in_many(conn: Connection, index: str, times: int, total: int) -> list[tuple[str, int]]:
    """The words of an index that are in more than `total / times` of its rows, and in how many."""
    return _of(conn).words_in_many(conn, index, times, total)


def word_indexes(conn: Connection) -> list[str]:
    return _of(conn).all_indexes(conn)


def rebuild(conn: Connection, index: str) -> None:
    """Makes a word index anew from its texts."""
    _of(conn).rebuild(conn, index)


def check_index(conn: Connection, index: str) -> None:
    """A `DatabaseError` when the index does not hold the words of its texts."""
    _of(conn).check_index(conn, index)


# --- migrations, `doctor`, `forget`, the helper process ------------------------------------------------------

def migrations_folder(conn: Connection) -> str:
    """Where in `migrations/` those of this database lie."""
    return _of(conn).MIGRATIONS


def make_list(conn: Connection) -> None:
    """The list of the migrations that are done, `schema_migrations`."""
    _of(conn).make_list(conn)


def will_make(conn: Connection) -> list[str]:
    """What `settle` is about to make beside the tables, for the user to read before."""
    return _of(conn).will_make(conn)


def settle(conn: Connection) -> tuple[list[str], list[str]]:
    """After the migrations. What was made beside the tables, and why something was not."""
    return _of(conn).settle(conn)


def structure(conn: Connection) -> ContextManager[None]:
    """One transaction that may change tables: no foreign key is followed until it ends."""
    return _of(conn).structure(conn)


def run_script(conn: Connection, script: str) -> None:
    """Runs a script inside the caller's transaction."""
    _of(conn).run_script(conn, script)


def fill(conn: Connection, script: str) -> None:
    """Runs the statements of a file, which are written as those of fsh are: the same for every database."""
    from fsh.core import lite
    for one in lite.statements(script):
        conn.execute(one)


def broken_links(conn: Connection) -> list[tuple[Any, ...]]:
    """Rows that name one that is not there; the name of the table comes first."""
    return _of(conn).broken_links(conn)


def links_at_the_end(conn: Connection) -> None:
    """In this transaction only its end has to have every row that another one names."""
    _of(conn).links_at_the_end(conn)


def health(conn: Connection) -> tuple[dict[str, str], str, list[str]]:
    """What `doctor` says of the database itself: its version, `ok` or what is wrong, and the notes for the user."""
    return _of(conn).health(conn)


def write_anew(conn: Connection) -> None:
    """The store without what was deleted. An `OperationalError` says why that is not done."""
    _of(conn).write_anew(conn)


def empty_log(conn: Connection) -> None:
    _of(conn).empty_log(conn)


def leave_zeros(conn: Connection) -> None:
    """What this connection deletes from now on leaves nothing."""
    _of(conn).leave_zeros(conn)


def how_to_write_anew(conn: Connection) -> str:
    return _of(conn).ANEW


def left(conn: Connection, needles: Iterable[str]) -> set[str]:
    """Which of these the store holds anywhere, rows or not."""
    return _of(conn).left(conn, needles)


def left_as_a_word(conn: Connection, needle: str) -> bool:
    return _of(conn).left_as_a_word(conn, needle)


def files(conn: Connection) -> list[Path]:
    """The files of the database on this computer; none when a server has them."""
    return _of(conn).files(conn)


def place(conn: Connection) -> Any:
    """The file, or the server; as text it holds no password."""
    return _of(conn).place(conn)


def moved(conn: Connection) -> Any:
    """Another value whenever another connection has written since the last question of this one."""
    return _of(conn).moved(conn)


def state(where: str) -> Any:
    """Changes with every write into this database; None: it is not there."""
    return _of(where).state(where)


def identity(where: str) -> Any:
    """Another one when the database was replaced; None: it is not there."""
    return _of(where).identity(where)


# --- writing -----------------------------------------------------------------------------------------------

@contextmanager
def transaction(conn: Connection) -> Iterator[Connection]:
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
def savepoint(conn: Connection, name: str = "sp") -> Iterator[Connection]:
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


def no_copies(conn: Connection) -> str | None:
    """Why fsh makes no copy of this database, and what does."""
    return _of(conn).NO_COPIES


def backup_new(conn: Connection, dest: str | Path) -> Path:
    """The same into a file that this call makes: one that is there, a link too, is a `FileExistsError` and stays as it is (PPL-R10). A copy that fails leaves no file."""
    d = Path(dest)
    lite.make_folder(d.parent)
    os.close(os.open(d, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    try:
        return backup(conn, d)
    except BaseException:
        d.unlink(missing_ok=True)
        raise


def backup(conn: Connection, dest: str | Path) -> Path:
    """Copy the database into a file, for the user alone."""
    return _of(conn).copy(conn, Path(dest))


def default_backup_path(conn_path: Path, suffix: str = "") -> Path:
    """In `backups/` beside the database. In the folder that dth, hph and fsh share, the name says whose it is."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return conn_path.parent / "backups" / f"{'fsh' if conn_path.name == config.SHARED_DB else 'knowledge'}-{stamp}{suffix}.db"


def dumps(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def loads(text: str | None, default: Any = None) -> Any:
    return json.loads(text) if text else default


def row_dict(row: Row | None) -> dict[str, Any] | None:
    return dict(row) if row is not None else None
