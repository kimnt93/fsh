"""What only PostgreSQL knows of the database: the connection, one writer at a time, the word index, the login that an agent asks with, and the errors under
the names that Python's `sqlite3` has. `fsh/core/lite.py` is the other one; both are used through `fsh/core/db.py`.

SQLAlchemy and psycopg are loaded here and nowhere else, so a command on SQLite does not pay for them (DB-6)."""

from __future__ import annotations

import hashlib
import hmac
import re
import sqlite3
import sys
import time
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable, Iterator, Mapping, Sequence

import psycopg
from psycopg import errors
from psycopg.adapt import Dumper, Loader
from psycopg.conninfo import conninfo_to_dict
from sqlalchemy import create_engine
from sqlalchemy.exc import DBAPIError, SQLAlchemyError
from sqlalchemy.pool import NullPool

from fsh.core import config, outside, wording, words
from fsh.core.lite import CLOSED, Column, _aimed
from fsh.core.output import CliError
from fsh.core.server import SCHEMA, Server

OLDEST = 160000
WAIT = "10s"  # as `busy_timeout` of SQLite
LOCK = 0x667368  # "fsh": dth and hph share the database, and each tool locks for itself
MIGRATIONS = "postgres"  # its folder in `migrations/`
ANEW = "VACUUM FULL needs free space for a second copy of the database on the server and a moment in which no other transaction on it is open; then type the same command again"
NO_COPIES = "fsh makes no copy of a database on a server; `pg_dump --schema=fsh --format=custom --file=<file>` with the address of the server makes one"
_LEAD = r"(?:\s|--[^\n]*(?:\n|$)|/\*.*?\*/)*"  # what may stand before the first word
_WRITES = re.compile(_LEAD + r"(?:INSERT|UPDATE|DELETE|CREATE|ALTER|DROP|COMMENT|DO|GRANT|REVOKE|TRUNCATE|WITH\b(?=.*\b(?:INSERT\s+INTO|UPDATE\s+\w+\s+SET|DELETE\s+FROM)\b))\b", re.I | re.S)
_CONTROL = re.compile(_LEAD + r"(BEGIN|COMMIT|ROLLBACK|SAVEPOINT|RELEASE)\b", re.I | re.S)
_INTO = re.compile(_LEAD + r"INSERT\s+(?:OR\s+\w+\s+)?INTO\s+(?:main\.)?(\w+)", re.I | re.S)


# --- values ---------------------------------------------------------------------------------------------------------------

class _Truth(Loader):
    def load(self, data: Any) -> int:
        return int(bytes(data) == b"t")


class _Number(Loader):
    """A sum of whole numbers comes as `numeric`."""

    def load(self, data: Any) -> int | float:
        text = bytes(data).decode()
        return float(text) if "." in text or "N" in text else int(text)


class _Whole(Dumper):
    """`bigint`, whatever its size; a truth is 0 or 1, as no column of fsh is a boolean."""

    oid = 20

    def dump(self, obj: Any) -> bytes:
        if not -(1 << 63) <= obj < 1 << 63:
            raise OverflowError("Python int too large to convert to SQLite INTEGER")
        return b"%d" % obj


class Row(tuple):  # type: ignore[type-arg]
    """As `sqlite3.Row`: by number and by name."""

    _at: Mapping[str, int] = {}
    _names: Sequence[str] = ()

    def __getitem__(self, key: Any) -> Any:
        if isinstance(key, str):
            try:
                return tuple.__getitem__(self, self._at[key.lower()])
            except KeyError:
                raise IndexError("No item with that key") from None
        return tuple.__getitem__(self, key)

    def keys(self) -> list[str]:
        return list(self._names)


@lru_cache(maxsize=1024)
def _row_of(names: tuple[str, ...]) -> type[Row]:
    at: dict[str, int] = {}
    for i, n in enumerate(names):
        at.setdefault(n.lower(), i)
    return type("Row", (Row,), {"_at": at, "_names": names})


class Cursor:
    """The rows of one statement; all of them are here already."""

    def __init__(self, rows: list[Any], names: tuple[str, ...] | None, rowcount: int = -1, lastrowid: int | None = None) -> None:
        self._rows, self._next = rows, 0
        self.description = [(n, None, None, None, None, None, None) for n in names] if names is not None else None
        self.rowcount, self.lastrowid = rowcount, lastrowid

    def fetchone(self) -> Any:
        return next(iter(self.fetchmany(1)), None)

    def fetchmany(self, size: int = 1) -> list[Any]:
        out = self._rows[self._next:self._next + size]
        self._next += len(out)
        return out

    def fetchall(self) -> list[Any]:
        return self.fetchmany(len(self._rows))

    def __iter__(self) -> Iterator[Any]:
        while (r := self.fetchone()) is not None:
            yield r


# --- errors ---------------------------------------------------------------------------------------------------------------

class Gone(sqlite3.OperationalError):
    """The server does not answer, or no longer."""


class Closed(sqlite3.OperationalError):
    """The login may not read this."""


_RULES = {errors.UniqueViolation: "UNIQUE", errors.ForeignKeyViolation: "FOREIGN KEY", errors.NotNullViolation: "NOT NULL", errors.CheckViolation: "CHECK"}


def _named(e: BaseException, server: Server) -> Exception:
    """The error of the driver under the name that callers know. What the server says can repeat an address, so no password stays in it."""
    said = server.without_password(str(getattr(getattr(e, "diag", None), "message_primary", None) or e)).strip()
    state = getattr(e, "sqlstate", None) or ""
    if isinstance(e, OverflowError):
        return e
    if isinstance(e, errors.UndefinedTable):
        return sqlite3.OperationalError(f"no such table: {_quoted(said)}")
    if isinstance(e, errors.UndefinedColumn):
        return sqlite3.OperationalError(f"no such column: {_quoted(said)}")
    if isinstance(e, errors.InsufficientPrivilege):
        return Closed(said)
    if isinstance(e, errors.LockNotAvailable):
        return sqlite3.OperationalError("database is locked")
    if isinstance(e, errors.QueryCanceled):
        return sqlite3.OperationalError("interrupted")
    if isinstance(e, errors.ReadOnlySqlTransaction):
        return sqlite3.OperationalError("attempt to write a readonly database")
    if isinstance(e, psycopg.IntegrityError):
        rule = next((name for kind, name in _RULES.items() if isinstance(e, kind)), None)
        return outside.error() if said == outside.TOLD else sqlite3.IntegrityError(f"{rule} constraint failed: {e.diag.table_name}: {said}" if rule else said)
    if isinstance(e, psycopg.DataError) and not state and "NUL" in said:
        return CliError("VALIDATION_ERROR", "a text holds a zero byte, and PostgreSQL stores none", "take the zero byte out of the text")
    if isinstance(e, (psycopg.OperationalError, psycopg.InterfaceError)) and (not state or state[:2] in ("08", "57")):
        return Gone(f"the server {server} does not answer: {said.splitlines()[0] if said else 'the connection has ended'}")
    return sqlite3.DataError(said) if isinstance(e, psycopg.DataError) else sqlite3.OperationalError(said)


def _quoted(said: str) -> str:
    m = re.search(r'"([^"]*)"', said)
    return (m[1] if m else re.sub(r"^column (\S+) does not exist$", r"\1", said)).removeprefix(f"{SCHEMA}.")


def _unreachable(server: Server, e: BaseException) -> CliError:
    lines = [x for x in server.without_password(str(getattr(e, "orig", None) or e)).strip().splitlines() if x.strip()]
    return CliError("NOT_FOUND", f"no connection to {server}: {lines[0].strip() if lines else 'no answer'}",
                    "is the server running, and do DATABASE_DSN or POSTGRES_HOST, _PORT, _USER, _PASSWORD and _DB name it? `fsh kb doctor` tries again")


# --- the connection -------------------------------------------------------------------------------------------------------

class Connection:
    """Speaks as a `sqlite3.Connection` in autocommit mode does. `BEGIN IMMEDIATE` takes the one lock of the schema first, so there is one writer at a time, and
    what it reads before it writes stays true. A single statement that writes does the same for itself."""

    def __init__(self, server: Server, wait: str = WAIT, settings: str = "") -> None:
        self.server, self._wait, self.total_changes = server, wait, 0
        self.later: list[tuple[int, int]] | None = None  # `outside.opened_to_store`
        self.locked = False  # an agent's: the names of the tables with words from outside mean views (`fsh/core/outside.py`)
        self.in_transaction = self._wrote = self._complete = False
        self._unjudged = False  # an agent has written in this transaction, and has not read since
        self._saved: list[str] = []  # the open savepoints
        self._own = False  # the first of them has begun the transaction, which ends with it
        self._numbers: dict[str, str] = {}
        self.views: Mapping[str, str] = {}  # of `asker`
        engine = create_engine("postgresql+psycopg://", creator=lambda: _open(server), poolclass=NullPool, isolation_level="AUTOCOMMIT", use_native_hstore=False)
        try:
            self._conn = engine.connect()
        except (DBAPIError, psycopg.Error) as e:
            raise _unreachable(server, e) from None
        self._driver: psycopg.Connection[Any] = self._conn.connection.driver_connection  # type: ignore[assignment]
        try:
            _fits(self._driver)
            # `enable_hashagg`: what is grouped or made single comes in its order, as on SQLite.
            self.raw(f"SET search_path = {SCHEMA}, pg_catalog; SET jit = off; SET enable_hashagg = off; SET extra_float_digits = 1; SET timezone = 'UTC'; SET application_name = 'fsh'" + settings)
        except BaseException:
            self.close()
            raise
        sys.audit("fsh.connect", self)  # the helper process interrupts what nobody waits for

    # --- one statement

    def execute(self, sql: str, args: wording.Args = ()) -> Cursor:
        sql = sql.rstrip("; \n")
        if m := _CONTROL.match(sql):
            self._control(m[1].upper(), sql)
            return Cursor([], None)
        if _WRITES.match(sql):
            return self._write(_aimed(sql) if self.locked else sql, [args])
        if self._wrote and (self._unjudged or " MATCH " in sql.upper()):
            self._finish()  # what this transaction has written is found, too, and an agent sees the names in it
        return self._one(sql, args)

    def executemany(self, sql: str, rows: Iterable[wording.Args]) -> Cursor:
        return self._write(_aimed(sql) if self.locked else sql, list(rows), many=True)

    def _write(self, sql: str, rows: list[wording.Args], many: bool = False) -> Cursor:
        if self.in_transaction:
            done = self._many(sql, rows) if many else self._numbered(sql, rows[0])
            self._wrote, self._unjudged = True, self.locked
        else:
            self._begin()
            try:
                done = self._many(sql, rows) if many else self._numbered(sql, rows[0])
                self._wrote = True
                self._commit()
            except BaseException:
                self._rollback()
                raise
        self.total_changes += max(done.rowcount, 0)
        return done

    def _many(self, sql: str, rows: list[wording.Args]) -> Cursor:
        if not rows:
            return Cursor([], None, 0)
        said = [wording.say(sql, r, self._ask) for r in rows]
        return self.raw(said[0][0], [values for _, values in said]) if said[0][1] else self.raw(said[0][0], ())

    def _one(self, sql: str, args: wording.Args) -> Cursor:
        text, values = wording.say(sql, args, self._ask)
        got = self.raw(text, values, names=wording.names(sql))
        if got.description and "rowid" not in sql.lower() and any(d[0] == "rowid" for d in got.description):  # a column here, and no part of `*` on SQLite
            keep = [i for i, d in enumerate(got.description) if d[0] != "rowid"]
            names = tuple(got.description[i][0] for i in keep)
            make = _row_of(names)
            return Cursor([make(r[i] for i in keep) for r in got.fetchall()], names, got.rowcount)
        return got

    def _numbered(self, sql: str, args: wording.Args) -> Cursor:
        """A write; one that stores a row with a number of its own tells it, as `lastrowid`."""
        m = _INTO.match(sql)
        if m is None or " RETURNING " in sql.upper() or (key := self._number_of(m[1])) is None:
            return self._one(sql, args)
        text, values = wording.say(sql, args, self._ask)
        got = self.raw(f"{text} RETURNING {key}", values)
        rows = got.fetchall()
        return Cursor([], None, got.rowcount, rows[-1][0] if rows else None)

    def _number_of(self, table: str) -> str | None:
        if not self._numbers:
            self._numbers = {r[0]: r[1] for r in self.raw(
                "SELECT c.relname, a.attname FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid JOIN pg_index i ON i.indrelid = c.oid AND i.indisprimary "
                f"JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum = i.indkey[0] JOIN pg_namespace n ON n.oid = c.relnamespace WHERE t.tgname = 'fsh_number' AND n.nspname = '{SCHEMA}'")}
        return self._numbers.get(table)

    def single(self, text: str, values: Any, names: Any) -> Cursor:
        """One statement that somebody else has written. As a prepared one: the server takes no second one behind it."""
        self._driver.prepare_threshold = 0
        try:
            return self._read(self._driver.execute(text, values, prepare=True), names)
        except (psycopg.Error, OverflowError) as e:
            raise _named(e, self.server) from None

    @staticmethod
    def _read(got: Any, names: Any) -> Cursor:
        if got.description is None:
            return Cursor([], None, got.rowcount)
        called = [d.name for d in got.description]
        first, last = names
        for i, n in [*enumerate(first), *((len(called) - len(last) + i, n) for i, n in enumerate(last))]:
            called[i] = n if n is not None else called[i]
        make = _row_of(tuple(called))
        return Cursor([make(r) for r in got.fetchall()], tuple(called), got.rowcount)

    def raw(self, text: str, values: Any = None, names: Any = ((), ())) -> Cursor:
        """In PostgreSQL's own words. `%s` is a value, and with values a `%` is written `%%`."""
        try:
            got = self._conn.exec_driver_sql(text.replace("%", "%%") if values is None else text, values or None)
            return self._read(got.cursor, names) if got.returns_rows else Cursor([], None, got.rowcount)
        except DBAPIError as e:
            raise _named(e.orig or e, self.server) from None
        except SQLAlchemyError:  # it has seen before that nobody is there any more
            raise Gone(f"the server {self.server} does not answer: the connection has ended") from None
        except (psycopg.Error, OverflowError) as e:
            raise _named(e, self.server) from None

    # --- transactions

    def _control(self, word: str, sql: str) -> None:
        if word == "BEGIN":
            self._begin() if "IMMEDIATE" in sql.upper() else self._look()
        elif word == "COMMIT":
            self._commit()
        elif word == "ROLLBACK" and " TO " not in sql.upper():
            self._rollback()
        else:
            self._save(word, sql.split()[-1])

    def _save(self, word: str, name: str) -> None:
        """A savepoint outside of a transaction is one of its own. One name may be open twice, and the last one counts."""
        if word == "SAVEPOINT":
            if not self.in_transaction:
                self._begin()
                self._own = True
            self.raw(f"SAVEPOINT {name}")
            self._saved.append(name)
            return
        if name not in self._saved:
            raise sqlite3.OperationalError(f"no such savepoint: {name}")
        at = len(self._saved) - 1 - self._saved[::-1].index(name)
        if word == "RELEASE" and at == 0 and self._own:
            self._commit()
            return
        self.raw(f"RELEASE {name}" if word == "RELEASE" else f"ROLLBACK TO {name}")
        del self._saved[at + (word != "RELEASE"):]

    def _begin(self) -> None:
        if self.in_transaction:
            raise sqlite3.OperationalError("cannot start a transaction within a transaction")
        self.in_transaction, self._wrote = True, False
        try:
            self.raw(f"BEGIN ISOLATION LEVEL READ COMMITTED; SET LOCAL lock_timeout = '{self._wait}'; SELECT pg_advisory_xact_lock({LOCK})")
        except BaseException:
            self._rollback()
            raise

    def _look(self) -> None:
        """All reads until the end see one state of the database."""
        self.raw("BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY")
        self.in_transaction, self._wrote = True, False

    def _commit(self) -> None:
        if not self.in_transaction:
            raise sqlite3.OperationalError("cannot commit - no transaction is active")
        if self._wrote:
            try:
                self._finish()
                if self._complete:
                    self.raw("UPDATE fsh_numbers SET last = last + 1 WHERE tab = 'fsh_writes'")
            except BaseException:  # nobody else ends it, and it holds the lock
                self._rollback()
                raise
        self.in_transaction = self._wrote = self._own = False
        self._saved.clear()
        self.raw("COMMIT")

    def _rollback(self) -> None:
        self.in_transaction = self._wrote = self._own = False
        self._saved.clear()
        try:
            self.raw("ROLLBACK")
        except Gone:  # the server has done that itself
            pass

    # --- what Python knows and the server does not: the words of a text, and which names an agent may see

    def _finish(self) -> None:
        """Before a transaction ends: splits its texts into words (`fsh/core/words.py`) and gives each new name its answer (`outside.passes`). Until then nobody
        finds such a text, and no agent sees such a name: so whoever reads what the same transaction has written gets it done before."""
        self._unjudged = False
        self._complete = self._complete or self.raw("SELECT to_regclass('fsh.fsh_names') IS NOT NULL").fetchone()[0] == 1
        if not self._complete:
            return
        rules = _rules()
        waiting = " UNION ALL ".join([f"SELECT '{t}' WHERE EXISTS (SELECT 1 FROM {SCHEMA}.{t} WHERE words IS NULL)" for t in words.INDEXES]
                                     + [f"SELECT 'names' WHERE EXISTS (SELECT 1 FROM {SCHEMA}.fsh_names WHERE rules < '{rules}') OR EXISTS (SELECT 1 FROM {SCHEMA}.fsh_names WHERE rules > '{rules}')"])
        for (what,) in self.raw(waiting).fetchall():
            self._judge(rules) if what == "names" else self._split(what)

    def _split(self, table: str) -> None:
        while rows := self.raw(f"{_texts(table)} WHERE f.words IS NULL ORDER BY f.rowid LIMIT 500").fetchall():
            found = words.split(table, [(r[0], tuple(r[1:])) for r in rows])
            self.raw(f"UPDATE {SCHEMA}.{table} SET words = %s::text[], size = %s WHERE rowid = %s", [(those, len(those), rowid) for rowid, those in found.items()])

    def _judge(self, rules: str) -> None:
        while rows := self.raw(f"SELECT name FROM {SCHEMA}.fsh_names WHERE rules <> %s LIMIT 500", (rules,)).fetchall():
            self.raw(f"UPDATE {SCHEMA}.fsh_names SET rules = %s, ok = %s::bigint = 1 WHERE name = %s", [(rules, outside.passes(n), n) for (n,) in rows])

    def _ask(self, table: str, node: words.Node) -> list[int]:
        """Which rows hold what only FTS5 can say: it looks at those that have one of the words."""
        some = [c + p.words[0] for p in node.parts if p.words and not (p.prefix and len(p.words) == 1) for c in p.columns]
        rows = self.raw(f"{_texts(table)}" + (" WHERE f.words && %s::text[]" if some else ""), (some,) if some else None).fetchall()
        return words.matches(table, [(r[0], tuple(r[1:])) for r in rows], node.text)

    # --- the rest

    def interrupt(self) -> None:
        """From another thread."""
        try:
            self._driver.cancel_safe(timeout=2)
        except psycopg.Error:
            pass

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> Connection:
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()


@lru_cache(maxsize=1)
def _rules() -> str:
    """Another one whenever `outside.passes` can answer differently: then every name is asked about again."""
    return hashlib.sha256(repr((outside.VERDICTS, outside.NAME, outside.PLACE, outside.LONGEST, outside.PLAIN, outside.ADDRESS, outside.CODE, outside.VARIABLE, outside.MACHINE, outside.OTHER)).encode()).hexdigest()[:16]


def _texts(table: str) -> str:
    index = words.INDEXES[table]
    source = "t" if index.of else "f"
    return f"SELECT f.rowid, {', '.join(f'{source}.{c}' for c in index.columns)} FROM {SCHEMA}.{table} f" + (f" JOIN {SCHEMA}.{index.of} t ON t.id = f.rowid" if index.of else "")


def _open(server: Server) -> psycopg.Connection[Any]:
    given = dict(server.given)
    sys.audit("fsh.server", *str(_given(server).get("host") or "").split(","))  # the only ones that the helper process may look for
    # `prepare_threshold`: no plan outlives a migration.
    conn = psycopg.connect(given.pop("conninfo", ""), autocommit=True, client_encoding="UTF8", connect_timeout=10, prepare_threshold=None, **given)  # type: ignore[arg-type]
    for kind, loader in (("bool", _Truth), ("numeric", _Number)):
        conn.adapters.register_loader(kind, loader)
    for kind_ in (bool, int):
        conn.adapters.register_dumper(kind_, _Whole)
    return conn


def _fits(conn: psycopg.Connection[Any]) -> None:
    if conn.info.server_version < OLDEST:
        raise CliError("UNSUPPORTED", f"this server is PostgreSQL {conn.info.server_version // 10000}, and fsh needs 16 or newer")
    if (code := conn.info.parameter_status("server_encoding")) != "UTF8":
        raise CliError("UNSUPPORTED", f"this database stores text as {code}, and fsh needs UTF8", "make one with: CREATE DATABASE lazyquant ENCODING 'UTF8' TEMPLATE template0")


# --- opening --------------------------------------------------------------------------------------------------------------

def _server(where: Any) -> Server:
    return where if isinstance(where, Server) else config.db_at(where)  # type: ignore[return-value]


READ_ONLY = "; SET default_transaction_read_only = on"


def connect(where: Any) -> Connection:
    """Nothing is made here: `fsh kb init` makes the tables."""
    return Connection(_server(where))


def connect_locked(where: Any) -> Connection:
    conn = Connection(_server(where))
    _lock(conn)
    return conn


def reader(where: Any, mode: str = "rw") -> Connection:
    return Connection(_server(where), settings=READ_ONLY)


def reader_locked(where: Any, mode: str = "rw") -> Connection:
    conn = Connection(_server(where))
    _lock(conn)
    conn.raw(READ_ONLY[2:])
    return conn


def helper(where: Any, wait: float, reads_only: bool) -> Connection:
    return Connection(_server(where), wait=f"{max(1, int(wait * 1000))}ms", settings=READ_ONLY if reads_only else "")


# --- the lock on texts (`fsh/core/outside.py`) ----------------------------------------------------------------------------------

def _passes(value: str) -> str:
    return f"EXISTS (SELECT 1 FROM main.fsh_names n WHERE n.name = {value} AND n.ok AND n.rules = '{_rules()}')"


def _numbers(column: str) -> str:
    """`outside.numbers` in the words of the server. A name with `_` is asked about as words."""
    return f"""CASE WHEN {column} IS JSON OBJECT THEN (SELECT '{{' || COALESCE(string_agg('"' || e.k || '":' || e.v::text, ',' ORDER BY e.i), '') || '}}' FROM json_each({column}::json) WITH ORDINALITY e(k, v, i)
        WHERE json_typeof(e.v) = 'number' AND e.k ~ '^{outside.WORD}$' AND {_passes("replace(e.k, '_', ' ')").replace("main.", f"{SCHEMA}.")}) ELSE '{{}}' END"""


def _shown(conn: Connection, locked: Mapping[str, outside.Locked], sort: bool = False, others: Sequence[tuple[str, str]] = ()) -> dict[str, str]:
    """For each table with words from outside the question that leaves these words out, in PostgreSQL's words. `sort`: by the key, as it is shown. The server gives rows
    in the order of an index or of the room that it found for them, and in both the hidden words have a part. `others`: ids that are shown in another form."""
    out, every = {}, _columns(conn, locked)
    for table, (row, hidden) in locked.items():
        there = every.get(table, [])
        read = row.replace("{}", "t") if set(re.findall(r"{}\.(\w+)", row)) <= {c.name for c in there} else "1 = 1"
        shown = []
        for c in there:
            new = outside.instead(c.name, hidden[c.name], _passes, lambda value: f"'@{value}@'") if c.name in hidden else ""
            shown.append((new if read == "1 = 1" else f"CASE WHEN {read} THEN {new} ELSE t.{c.name} END") + f" AS {c.name}" if new else f"t.{c.name}")
        for one, other in others:  # rare: an id from before that says something to a machine
            for n, c in enumerate(there):
                if c.type.upper() == "TEXT":
                    shown[n] = f"replace({shown[n].removesuffix(f' AS {c.name}')}, {_literal(one)}, {_literal(other)}) AS {c.name}"
        if shown:
            out[table] = re.sub(r"'@(t\.\w+)@'", lambda m: _numbers(m[1]), wording.say(f"SELECT {', '.join(shown)} FROM main.{table} t", (), conn._ask)[0].replace("%%", "%"))
            if sort:
                out[table] += " ORDER BY " + ", ".join(str(n) for n, c in enumerate(there, 1) if c.pk)
    return out


def _literal(text: str) -> str:
    return "'" + text.replace("'", "''").replace("%", "%%") + "'"


def _other_ids(conn: Connection) -> list[tuple[str, str]]:
    """The longest first: one id can begin with another."""
    return sorted(((r[0], r[1]) for r in conn.raw(f"SELECT id, shown FROM {SCHEMA}.shown_ids")), key=lambda x: (-len(x[0]), x)) if has(conn, "shown_ids") else []


def _views(conn: Connection) -> list[tuple[str, str]]:
    """The views of the schema, each behind those that it asks."""
    return [(r[0], r[1].rstrip().rstrip(";")) for r in conn.raw(f"SELECT c.relname::text, pg_get_viewdef(c.oid) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                                                                f"WHERE n.nspname = '{SCHEMA}' AND c.relkind = 'v' AND c.relname NOT LIKE 'fsh\\_%' ORDER BY c.oid")]


def _lock(conn: Connection) -> None:
    """From now on this connection reads no word from outside: a bare name means a view of its own, as on SQLite, and what it may not write the triggers of
    the schema refuse (`fsh_shut`)."""
    if not has(conn, "contents"):  # a schema without a table yet
        return
    segments = f"SELECT f.rowid, f.words, f.size FROM {SCHEMA}.segments_fts f WHERE false"  # which text has a word is a word of it
    made = [*_shown(conn, outside.COLUMNS).items(), *_views(conn), ("segments_fts", segments)]
    conn.raw("SET client_min_messages = warning; SET fsh.locked = 'on'; " + "; ".join(f"CREATE TEMP VIEW {name} AS {sql}" for name, sql in made))
    conn.locked = True


# --- a question that somebody writes in SQL -----------------------------------------------------------------------------------
# An agent asks with a login of its own. It may read the views `fsh_ask_…`, which leave the words from outside out, and the tables that have none; everything else
# the server itself refuses, whatever the question looks like. fsh makes the login (`settle`) and keeps no password: it comes from the one of the user.

ASK = "fsh_ask_"
MADE = "made by fsh: it reads what an agent may see, in the database "
TRIES = "`fsh kb migrate` makes it"


def _given(server: Server) -> dict[str, Any]:
    given = dict(server.given)
    return conninfo_to_dict(given.pop("conninfo", ""), **given)


def _login(conn: Connection) -> tuple[str, str | None]:
    """Its name, which says for which database it is, and its password; None: the user has none that fsh knows."""
    name, own = conn._driver.info.dbname, _given(conn.server).get("password")
    short = name if len(name.encode()) <= 40 else f"{name.encode()[:24].decode(errors='ignore')}_{hashlib.sha256(name.encode()).hexdigest()[:15]}"
    return f"fsh_reader_{short}", hmac.new(str(own).encode(), f"fsh reader of {name}".encode(), "sha256").hexdigest() if own else None


def _closed_tables() -> set[str]:
    return {*outside.COLUMNS, *outside.ASKED, *words.INDEXES, *outside.LISTS, "common_words", "shown_ids"}


def _digest(conn: Connection) -> str:
    """Another one when the views would be made in another way."""
    return hashlib.sha256(repr((3, _other_ids(conn), outside.COLUMNS, outside.ASKED, sorted(_closed_tables()), _rules())).encode()).hexdigest()[:16]


def _role(conn: Connection, name: str) -> tuple[bool, bool]:
    """Is there a login of this name, and is it one that fsh has made for this database and that can do nothing else?"""
    row = conn.raw("SELECT shobj_description(r.oid, 'pg_authid'), r.rolsuper OR r.rolcreaterole OR r.rolcreatedb OR r.rolreplication OR r.rolbypassrls OR r.rolinherit, "
                   "EXISTS (SELECT 1 FROM pg_auth_members m WHERE m.member = r.oid) FROM pg_roles r WHERE r.rolname = %s", (name,)).fetchone()
    return row is not None, row is not None and row[0] == MADE + conn._driver.info.dbname and not row[1] and not row[2]


def _why_never(conn: Connection) -> str | None:
    """Why fsh makes no login here."""
    name, password = _login(conn)
    if password is None:
        return "the address of the server has no password, so fsh cannot make a login that nobody else can use"
    there, ours = _role(conn, name)
    if there and not ours:
        return f"the server has a login {name} that fsh did not make, or that somebody has changed"
    if not there and not conn.raw("SELECT rolsuper OR rolcreaterole FROM pg_roles WHERE rolname = current_user").fetchone()[0]:
        return "the user of the database may not make a login (CREATEROLE)"
    return None


def why_no_login(conn: Connection) -> tuple[str, str] | None:
    """Why an agent cannot ask in SQL, and what helps."""
    if why := _why_never(conn):
        return why, "docs/configuration.md says what the server needs; every other command works without it"
    if not _role(conn, _login(conn)[0])[0] or not conn.raw(f"SELECT obj_description(to_regclass('{SCHEMA}.{ASK}contents'), 'pg_class') = %s", (_digest(conn),)).fetchone()[0]:
        return "the login for it is not made yet, or not for this version of fsh", TRIES
    return None


def will_make(conn: Connection) -> list[str]:
    """What `settle` is about to make on the server, for the user to read before."""
    name, _ = _login(conn)
    if _why_never(conn):
        return []
    return [f"fsh sets the login {name} on this server {'anew' if _role(conn, name)[0] else 'up'}: with it `fsh kb query` of an agent reads the views {SCHEMA}.{ASK}… and nothing else; docs/configuration.md says how to remove it"]


def _asked(conn: Connection) -> dict[str, str]:
    """The table or view that a question names, and the view that answers it."""
    more = [t for t in tables(conn) if t not in _closed_tables() and not t.startswith("fsh_")] if _other_ids(conn) else []
    return {t: f"{SCHEMA}.{ASK}{t}" for t in [*outside.COLUMNS, *outside.ASKED, *more, *(v for v, _ in _views(conn))] if t not in outside.LISTS}


def settle(conn: Connection) -> tuple[list[str], list[str]]:
    """After the migrations: the views for the questions of an agent, and the login that may read them. What was made, and what was not."""
    never = _why_never(conn)
    name, password = _login(conn)
    conn.execute("BEGIN IMMEDIATE")
    try:
        views = _asked(conn)
        locked = {t: outside.COLUMNS.get(t) or outside.ASKED.get(t) or outside.Locked("1 = 1", {}) for t in views.keys() - {v for v, _ in _views(conn)}}
        made = [*_shown(conn, locked, True, _other_ids(conn)).items(), *((v, wording.pointed(sql, views)) for v, sql in _views(conn))]
        for (old,) in conn.raw(f"SELECT c.relname::text FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = '{SCHEMA}' AND c.relkind = 'v' AND c.relname LIKE 'fsh\\_ask\\_%'").fetchall():
            conn.raw(f'DROP VIEW IF EXISTS {SCHEMA}."{old}" CASCADE')
        for table, sql in made:
            conn.raw(f"CREATE VIEW {views[table]} WITH (security_barrier = true) AS {sql}")
        conn.raw(f"COMMENT ON VIEW {views['contents']} IS '{_digest(conn)}'")
        if not never:
            quoted, there = f'"{name.replace(chr(34), chr(34) * 2)}"', _role(conn, name)[0]
            hidden = conn._driver.pgconn.encrypt_password(str(password).encode(), name.encode(), b"scram-sha-256").decode()
            conn.raw(f"ALTER ROLE {quoted} PASSWORD '{hidden}'" if there else f"CREATE ROLE {quoted} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS PASSWORD '{hidden}'")
            said = (MADE + conn._driver.info.dbname).replace("'", "''")
            conn.raw(f"COMMENT ON ROLE {quoted} IS '{said}'")
            conn.raw(f"REVOKE ALL ON ALL TABLES IN SCHEMA {SCHEMA} FROM {quoted}; GRANT USAGE ON SCHEMA {SCHEMA} TO {quoted}")
            conn.raw(f"GRANT SELECT ON {', '.join([*views.values(), *(f'{SCHEMA}.{t}' for t in tables(conn) if t not in _closed_tables() and t not in views)])} TO {quoted}")
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    return ([] if never else [f"the login {name}, with which an agent reads the views {SCHEMA}.{ASK}…"]), ([f"no login for the questions of an agent: {never}; `fsh kb query` is closed to agents"] if never else [])


def asker(where: Any) -> Connection:
    """The connection for a question that an agent has written in SQL."""
    server = _server(where)
    given = _given(server)
    if not given.get("password"):
        raise _no_question("the address of the server has no password, so there is no login that reads only what an agent may see", "docs/configuration.md says what the server needs; every other command works without it")
    first = Connection(server, settings=READ_ONLY)
    try:
        if not has(first, "agent_runs"):
            raise CliError("NOT_FOUND", f"there is no store of fsh on {server} yet", "Create it with `fsh kb init`.")
        if why := why_no_login(first):
            raise _no_question(*why)
        name, password = _login(first)
        views = _asked(first)
    finally:
        first.close()
    own = Server(server.label, {**{k: v for k, v in given.items() if k not in ("passfile", "service")}, "user": name, "password": str(password)}, (*server.secrets, str(password)))
    try:
        conn = Connection(own, settings=READ_ONLY)
    except CliError as e:
        raise _no_question(f"the login {name} is not let in: {e.message}", TRIES) from None
    conn.locked, conn.views = True, views
    return conn


def _no_question(why: str, help_: str) -> CliError:
    return CliError("UNSUPPORTED", f"an agent cannot ask this server in SQL: {why}", help_)


def ask(conn: Connection, sql: str) -> Cursor:
    """Runs one SELECT. For an agent the server knows only what its login may read; whatever goes past that is `TEXT_LOCKED`."""
    if not re.match(r"\s*(?:SELECT|WITH|VALUES)\b", sql, re.I):
        raise sqlite3.DatabaseError("not authorized")
    try:
        if not conn.in_transaction:
            conn.raw("BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY")
            conn.in_transaction = True
        text, values = wording.say(wording.pointed(sql, conn.views) if conn.locked else sql, (), conn._ask)
        return conn.single(text, values, wording.names(sql))
    except (LookupError, StopIteration):
        raise sqlite3.ProgrammingError("the statement asks for values, and none are given") from None
    except sqlite3.Error as e:
        if conn.locked and (isinstance(e, Closed) or outside.found(*CLOSED).search(sql)):
            raise outside.error(outside.PAST) from None
        raise


# --- the tables -----------------------------------------------------------------------------------------------------------

_KINDS = {"table": "'r', 'p'", "both": "'r', 'p', 'v'"}
_OURS = f"FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = '{SCHEMA}' AND c.relname NOT LIKE 'fsh\\_%%'"


def tables(conn: Connection, views: bool = False) -> list[str]:
    """What stands there for fsh on PostgreSQL alone begins with `fsh_` and is not named."""
    return [r[0] for r in conn.raw(f"SELECT c.relname::text COLLATE \"C\" AS name {_OURS} AND c.relkind IN ({_KINDS['both' if views else 'table']}) ORDER BY 1".replace("%%", "%"))]


def has(conn: Connection, name: str) -> bool:
    return conn.raw(f"SELECT 1 {_OURS} AND c.relkind IN ({_KINDS['both']}) AND c.relname = %s", (name,)).fetchone() is not None


_SAID = re.compile(r"(.*?)(!?)(?: (\d+))?")


def columns(conn: Connection, table: str) -> list[Column]:
    """As they are on SQLite; a comment beside each column says it (`migrations/postgres/`)."""
    return _columns(conn, [table]).get(table, [])


def _columns(conn: Connection, tables_: Iterable[str]) -> dict[str, list[Column]]:
    """Those of several tables, asked at once."""
    out: dict[str, list[Column]] = {}
    for table, name, said in conn.raw("SELECT t.name, a.attname::text, COALESCE(col_description(a.attrelid, a.attnum), '') FROM unnest(%s::text[]) t(name) JOIN pg_catalog.pg_attribute a ON a.attrelid = to_regclass(%s || quote_ident(t.name)) "
                                      "AND a.attnum > 0 AND NOT a.attisdropped ORDER BY 1, a.attnum", (list(tables_), f"{SCHEMA}.")):
        if name != "rowid" or table.endswith("_fts"):
            kind, full, key = _SAID.fullmatch(said).groups()  # type: ignore[union-attr]
            out.setdefault(table, []).append(Column(name, kind, bool(full), int(key or 0)))
    return out


def own_words(conn: Connection) -> str:
    """Everything that the tables, views, functions and triggers are made with: words of fsh itself."""
    return "\n".join(r[0] for r in conn.raw(f"""
        SELECT c.relname::text || ' ' || COALESCE((SELECT string_agg(a.attname, ' ') FROM pg_attribute a WHERE a.attrelid = c.oid AND a.attnum > 0), '') || ' ' || CASE WHEN c.relkind = 'v' THEN pg_get_viewdef(c.oid) ELSE '' END
        FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = '{SCHEMA}'
        UNION ALL SELECT pg_get_constraintdef(r.oid) FROM pg_constraint r JOIN pg_namespace n ON n.oid = r.connamespace WHERE n.nspname = '{SCHEMA}'
        UNION ALL SELECT pg_get_expr(d.adbin, d.adrelid) FROM pg_attrdef d JOIN pg_class c ON c.oid = d.adrelid JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = '{SCHEMA}'
        UNION ALL SELECT p.proname || ' ' || COALESCE(p.prosrc, '') FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace WHERE n.nspname = '{SCHEMA}'"""))


def tuples(conn: Connection, sql: str, args: Sequence[Any]) -> list[tuple[Any, ...]]:
    return [tuple(r) for r in conn.execute(sql, args).fetchall()]


# --- the word index -------------------------------------------------------------------------------------------------------

def snippet(conn: Connection, index: str, expr: str, rowid: int, marks: tuple[str, str, str], many: int) -> str:
    row = conn.raw(f"{_texts(index)} WHERE f.rowid = %s", (rowid,)).fetchone()
    return words.snippet(index, tuple(row[1:]), expr, marks, many)


def words_in_many(conn: Connection, index: str, times: int, total: int) -> list[tuple[str, int]]:
    return [(r[0], r[1]) for r in conn.raw(
        f"SELECT substr(w, 2), COUNT(*) AS n FROM (SELECT DISTINCT f.rowid, w FROM {SCHEMA}.{index} f, unnest(f.words) w) x GROUP BY w HAVING COUNT(*) * %s > %s ORDER BY 1", (times, total))]


def all_indexes(conn: Connection) -> list[str]:
    return list(words.INDEXES)


def rebuild(conn: Connection, index: str) -> None:
    if of := words.INDEXES[index].of:
        conn.execute(f"DELETE FROM {index}")
        conn.execute(f"INSERT INTO {index} (rowid) SELECT id FROM {of}")
    else:
        conn.execute(f"UPDATE {index} SET words = NULL")


def check_index(conn: Connection, index: str) -> None:
    of, last = words.INDEXES[index].of, -(1 << 63)
    if of and conn.raw(f"SELECT 1 FROM {SCHEMA}.{of} t FULL JOIN {SCHEMA}.{index} f ON f.rowid = t.id WHERE t.id IS NULL OR f.rowid IS NULL LIMIT 1").fetchone():
        raise sqlite3.DatabaseError("the index has not the rows of its table")
    while rows := conn.raw(f"{_texts(index)} WHERE f.rowid > %s ORDER BY f.rowid LIMIT 500", (last,)).fetchall():
        last = rows[-1][0]
        have = {r[0]: r[1] for r in conn.raw(f"SELECT rowid, words FROM {SCHEMA}.{index} WHERE rowid = ANY(%s::bigint[])", ([r[0] for r in rows],))}
        if any(have.get(n) != those for n, those in words.split(index, [(r[0], tuple(r[1:])) for r in rows]).items()):
            raise sqlite3.DatabaseError("the index has not the words of its texts")


# --- migrations -----------------------------------------------------------------------------------------------------------

@contextmanager
def structure(conn: Connection) -> Iterator[None]:
    """One transaction that may change tables. The views that an agent asks (`settle`) go first: a column with a view on it cannot change."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.raw(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}")
        conn.raw("SET CONSTRAINTS ALL DEFERRED")
        for (name,) in conn.raw(f"SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = '{SCHEMA}' AND c.relkind = 'v' AND c.relname LIKE 'fsh\\_ask\\_%'").fetchall():
            conn.raw(f'DROP VIEW IF EXISTS {SCHEMA}."{name}" CASCADE')
        yield
        conn._numbers, conn._wrote = {}, True
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise


def make_list(conn: Connection) -> None:
    """The first migration has it."""


def run_script(conn: Connection, script: str) -> None:
    """A migration, in PostgreSQL's own words."""
    conn.raw(script)


def broken_links(conn: Connection) -> list[tuple[Any, ...]]:
    out: list[tuple[Any, ...]] = []
    for table, name, there, mine, theirs in conn.raw(f"""
            SELECT r.conrelid::regclass::text, r.conname::text, r.confrelid::regclass::text, ARRAY(SELECT a.attname::text FROM unnest(r.conkey) WITH ORDINALITY k(n, i) JOIN pg_attribute a ON a.attrelid = r.conrelid AND a.attnum = k.n ORDER BY k.i),
                   ARRAY(SELECT a.attname::text FROM unnest(r.confkey) WITH ORDINALITY k(n, i) JOIN pg_attribute a ON a.attrelid = r.confrelid AND a.attnum = k.n ORDER BY k.i)
            FROM pg_constraint r JOIN pg_namespace n ON n.oid = r.connamespace WHERE n.nspname = '{SCHEMA}' AND r.contype = 'f' ORDER BY 1, 2""").fetchall():
        same = " AND ".join(f"p.{b} = c.{a}" for a, b in zip(mine, theirs))
        full = " AND ".join(f"c.{a} IS NOT NULL" for a in mine)
        out += [(table, None, there, name)] * conn.raw(f"SELECT COUNT(*) FROM {table} c WHERE {full} AND NOT EXISTS (SELECT 1 FROM {there} p WHERE {same})").fetchone()[0]
    return out


def links_at_the_end(conn: Connection) -> None:
    conn.raw("SET CONSTRAINTS ALL DEFERRED")


# --- the state of the store -------------------------------------------------------------------------------------------------

def moved(conn: Connection) -> Any:
    """How often fsh has written; its own writes count, too, and then a reader looks once more than it had to."""
    row = conn.raw("SELECT last FROM fsh_numbers WHERE tab = 'fsh_writes'").fetchone()
    return row[0] if row else None


_WATCHED: dict[str, Connection] = {}


def _seen(where: str, sql: str) -> Any:
    """One value from a connection that stays open: the helper process asks each second. None: the server does not answer, or there is no store."""
    for _ in range(2):
        try:
            conn = _WATCHED.get(where) or _WATCHED.setdefault(where, reader(where))
            row = conn.raw(sql).fetchone()
            return tuple(row) if row else None
        except Gone:  # it was away; a new connection finds it when it is back
            old = _WATCHED.pop(where, None)
            if old is not None:
                old.close()
        except (sqlite3.Error, CliError):
            return None
    return None


def state(where: str) -> Any:
    return _seen(where, f"SELECT '{SCHEMA}'::regnamespace::oid::bigint, last FROM {SCHEMA}.fsh_numbers WHERE tab = 'fsh_writes'")


def identity(where: str) -> Any:
    return _seen(where, f"SELECT d.oid::bigint, n.oid::bigint FROM pg_database d, pg_namespace n WHERE d.datname = current_database() AND n.nspname = '{SCHEMA}'")


def health(conn: Connection) -> tuple[dict[str, str], str, list[str]]:
    version = conn.raw("SELECT current_setting('server_version')").fetchone()[0].split()[0]
    bad = [r[0] for r in conn.raw(f"SELECT c.relname::text FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = '{SCHEMA}' AND NOT i.indisvalid "
                                  f"UNION ALL SELECT r.conname::text FROM pg_constraint r JOIN pg_namespace n ON n.oid = r.connamespace WHERE n.nspname = '{SCHEMA}' AND NOT r.convalidated")]
    why = why_no_login(conn)
    return {"postgres_version": version, "server": str(conn.server)}, f"not valid: {', '.join(bad)}" if bad else "ok", [f"`fsh kb query` is closed to agents: {why[0]}"] if why else []


def place(conn: Connection) -> Server:
    return conn.server


def files(conn: Connection) -> list[Path]:
    return []


def copy(conn: Connection, dest: Path) -> Path:
    raise CliError("UNSUPPORTED", NO_COPIES)


# --- what was deleted -------------------------------------------------------------------------------------------------------

def write_anew(conn: Connection) -> None:
    """Every table without what was deleted, and with new statistics. A name that no text has any more goes first.

    `VACUUM FULL` keeps a deleted row as long as anybody might still see it: with any transaction that writes on this server, also one of dth or hph, or in another
    database, and with an older one that reads in this database. So the server is asked how many it has kept, and those tables are written again."""
    known = " UNION ALL ".join([f"SELECT {c} FROM {SCHEMA}.{t}" for t in outside.COLUMNS if has(conn, t) for c in outside.judged(t)] + [f"SELECT replace(k, '_', ' ') FROM {SCHEMA}.contents c, json_object_keys(CASE WHEN c.metrics_json IS JSON OBJECT THEN c.metrics_json::json ELSE '{{}}' END) k"])
    conn.raw(f"DELETE FROM {SCHEMA}.fsh_names WHERE name NOT IN (SELECT n FROM ({known}) x(n) WHERE n IS NOT NULL)")
    todo = [r[0] for r in conn.raw(f"SELECT c.relname::text FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = '{SCHEMA}' AND c.relkind = 'r' ORDER BY 1").fetchall()]
    conn.raw(f"SET lock_timeout = '{conn._wait}'")
    until = time.monotonic() + conn.raw("SELECT EXTRACT(epoch FROM current_setting('lock_timeout')::interval)::float8").fetchone()[0]
    try:
        while todo := [t for t in todo if _kept(conn, t)]:
            if time.monotonic() > until:
                raise sqlite3.OperationalError(f"another transaction on the server is still open, and until it ends the server keeps the deleted rows of {', '.join(todo)}")
            time.sleep(0.05)
    finally:
        conn.raw("SET lock_timeout = 0")


def _kept(conn: Connection, table: str) -> bool:
    """Writes the table anew. Has the server kept deleted rows? It says so in the language that is set there, with the number first; without a word of it: yes."""
    said: list[str] = []
    hear = lambda notice: said.append(notice.message_detail or "")  # noqa: E731
    conn._driver.add_notice_handler(hear)
    try:
        conn.raw(f'VACUUM (FULL, ANALYZE, VERBOSE) {SCHEMA}."{table}"')
    finally:
        conn._driver.remove_notice_handler(hear)
    kept = [int(m[0]) for m in (re.search(r"\d+", d.split("\n", 1)[0]) for d in said) if m]
    return not kept or max(kept) > 0


def empty_log(conn: Connection) -> None:
    """The log of the server is no matter of fsh; `docs/forget.md` says what it can still hold."""


def leave_zeros(conn: Connection) -> None:
    """The next `VACUUM` of the server takes it."""


def _forms(needle: str) -> list[str]:
    import json
    return sorted({needle, needle.lower(), needle.upper(), needle.capitalize(), json.dumps(needle)[1:-1], needle.casefold()})


def _places(conn: Connection) -> list[tuple[str, str]]:
    """Every column with text, as text: those of the tables, the words of the indexes, and what the server has noted of them. `fsh_numbers` holds the names of
    tables alone."""
    own = [(f'{SCHEMA}."{r[0]}"', f'"{r[1]}"' if r[2] == "text" else f'array_to_string("{r[1]}", \' \')') for r in conn.raw(
        f"SELECT c.relname::text, a.attname::text, format_type(a.atttypid, NULL) FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid JOIN pg_namespace n ON n.oid = c.relnamespace "
        f"WHERE n.nspname = '{SCHEMA}' AND c.relkind = 'r' AND c.relname <> 'fsh_numbers' AND a.attnum > 0 AND NOT a.attisdropped AND a.atttypid IN ('text'::regtype, 'text[]'::regtype) ORDER BY 1, a.attnum")]
    return [*own, (f"(SELECT * FROM pg_stats WHERE schemaname = '{SCHEMA}') s", "concat_ws(' ', most_common_vals::text, histogram_bounds::text, most_common_elems::text)")]


def left(conn: Connection, needles: Iterable[str]) -> set[str]:
    out, asked = set(), {n: _forms(n) for n in needles}
    if not asked:
        return out
    for table, value in _places(conn):
        for n, forms in asked.items():
            if n not in out and conn.raw(f"SELECT 1 FROM {table} WHERE " + " OR ".join([f"strpos({value}, %s) > 0"] * len(forms)) + " LIMIT 1", tuple(forms)).fetchone():
                out.add(n)
    return out


def left_as_a_word(conn: Connection, needle: str) -> bool:
    """With no letter beside it, for a word; else anywhere."""
    if not needle.isalpha():
        return bool(left(conn, [needle]))
    word = re.compile(rf"(?<![^\W\d_]){re.escape(needle)}(?![^\W\d_])", re.I)
    return any(word.search(r[0]) for table, value in _places(conn) for r in conn.raw(f"SELECT {value} FROM {table} WHERE strpos(lower({value}), %s) > 0", (needle.lower(),)))
