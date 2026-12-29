"""What only SQLite knows of the database: the file, whose it is, its modes, and its copies. `fsh/core/pg.py` is the other one; both are used
through `fsh/core/db.py`."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import time
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable, Iterator, Mapping, NamedTuple, Sequence
from urllib.parse import quote

from fsh.core.outside import ASKED, COLUMNS, KEEPS, LISTS, PAST, TOLD, WRITES, Locked, error, found, instead, judged, numbers, passes
from fsh.core.output import CliError

OLDEST = (3, 38, 0)
MIGRATIONS = "."  # its own folder in `migrations/`
NO_COPIES = None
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
    # not `Path.as_uri`: since Python 3.14 it loads `urllib.request`, and every command comes by here
    conn = sqlite3.connect(f"file:{quote(str(path.absolute()))}?mode=ro{'&immutable=1' if quiet else ''}", uri=True, timeout=10.0, isolation_level=None)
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
        raise CliError("CONFLICT", f"{p} holds the tables of {owner}, not those of fsh: nothing was changed", "name another file with FSH_DB or --db, or another folder with DATABASE_DIR")


# --- opening ---------------------------------------------------------------------------------------------

def connect(path: str | Path) -> sqlite3.Connection:
    """The file as fsh works with it; made when it is not there. In autocommit mode (`isolation_level=None`)."""
    return _to_work_with(path, Whole)


def connect_locked(path: str | Path) -> Connection:
    conn = _to_work_with(path, Connection)
    lock(conn)
    return conn


def _to_work_with(path: str | Path, kind: type[Any]) -> Any:
    check_owner(path)
    make_file(Path(path))
    conn = _open(path, "rwc", kind)
    _with_a_log(conn)
    for rule in ("foreign_keys = ON", "busy_timeout = 10000", "synchronous = NORMAL"):
        conn.execute(f"PRAGMA {rule}")
    return conn


def _with_a_log(conn: sqlite3.Connection, wait: float = 10.0) -> None:
    """The first change to WAL needs the file for itself, and SQLite does not wait for that: two first starts at once would end one of them."""
    until = time.monotonic() + wait
    while True:
        try:
            conn.execute("PRAGMA journal_mode = WAL")
            return
        except sqlite3.OperationalError as e:
            if "locked" not in str(e) or time.monotonic() > until:
                raise
            time.sleep(0.01)


def reader(path: str | Path, mode: str = "rw") -> sqlite3.Connection:
    """SQLite itself refuses a write on this connection."""
    check_owner(path)
    conn = _open(path, mode, sqlite3.Connection)
    conn.execute("PRAGMA query_only = ON")
    return conn


def reader_locked(path: str | Path, mode: str = "rw") -> Connection:
    check_owner(path)
    conn = _open(path, mode, Connection)
    lock(conn, writes=False)
    conn.execute("PRAGMA query_only = ON")
    return conn


def helper(path: str | Path, wait: float, reads_only: bool) -> sqlite3.Connection:
    """For the helper process: never makes the file, and waits no longer than `wait` seconds for another writer."""
    conn = _open(path, "rw", sqlite3.Connection, wait)
    for rule in ("query_only = ON",) if reads_only else ("foreign_keys = ON", "synchronous = NORMAL"):
        conn.execute(f"PRAGMA {rule}")
    return conn


def _open(path: str | Path, mode: str, kind: type[Any], wait: float = 10.0) -> Any:
    conn = sqlite3.connect(_uri(path, mode), uri=True, timeout=wait, isolation_level=None, factory=kind)
    conn.row_factory = sqlite3.Row
    if kind is Connection:
        conn.execute("PRAGMA temp_store = MEMORY")
    return conn


def _uri(path: str | Path, mode: str) -> str:
    return f"file:{quote(str(path))}?mode={mode}"


# --- the tables ------------------------------------------------------------------------------------------

class Column(NamedTuple):
    name: str
    type: str
    notnull: bool
    pk: int  # its place in the primary key; 0: not in it


def tables(conn: sqlite3.Connection, views: bool = False) -> list[str]:
    return [r[0] for r in conn.execute(f"SELECT name FROM sqlite_master WHERE type IN ('table'{", 'view'" if views else ''}) ORDER BY name")]


def has(conn: sqlite3.Connection, name: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type IN ('table', 'view') AND name = ?", (name,)).fetchone() is not None


def columns(conn: sqlite3.Connection, table: str) -> list[Column]:
    return [Column(c["name"], c["type"], bool(c["notnull"]), c["pk"]) for c in conn.execute(f'PRAGMA main.table_info("{table}")')]


def own_words(conn: sqlite3.Connection) -> str:
    """Everything that the tables, views and triggers are made with: words of fsh itself."""
    return "\n".join(r[0] for r in conn.execute("SELECT sql FROM sqlite_master WHERE sql IS NOT NULL"))


def tuples(conn: sqlite3.Connection, sql: str, args: Sequence[Any]) -> list[tuple[Any, ...]]:
    cur = conn.cursor()
    cur.row_factory = None
    return cur.execute(sql, args).fetchall()


# --- migrations ------------------------------------------------------------------------------------------

@contextmanager
def structure(conn: sqlite3.Connection) -> Iterator[None]:
    """One transaction that may change tables: no foreign key is followed until it ends."""
    conn.execute("PRAGMA foreign_keys = OFF")
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
    finally:
        conn.execute("PRAGMA foreign_keys = ON")


def make_list(conn: sqlite3.Connection) -> None:
    conn.execute(
        """CREATE TABLE IF NOT EXISTS schema_migrations (
               version INTEGER PRIMARY KEY,
               name TEXT NOT NULL,
               applied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)"""
    )


def will_make(conn: sqlite3.Connection) -> list[str]:
    return []


def settle(conn: sqlite3.Connection) -> tuple[list[str], list[str]]:
    """A file needs no login: `asker` makes what an agent may see for each question."""
    return [], []


def run_script(conn: sqlite3.Connection, script: str) -> None:
    """Statement by statement inside the caller's transaction (no implicit commit)."""
    for one in statements(script):
        conn.execute(one)


def statements(script: str) -> list[str]:
    """The statements of a script, the body of a trigger in one piece."""
    out: list[str] = []
    buf = ""
    for line in script.splitlines(keepends=True):
        buf += line
        if buf.strip() and sqlite3.complete_statement(buf):
            out.append(buf.strip())
            buf = ""
    if buf.strip() and not all(l.strip().startswith("--") or not l.strip() for l in buf.splitlines()):
        out.append(buf.strip())
    return out


def broken_links(conn: sqlite3.Connection) -> list[tuple[Any, ...]]:
    """Rows that name one that is not there; the table comes first."""
    return [tuple(r) for r in conn.execute("PRAGMA foreign_key_check")]


def links_at_the_end(conn: sqlite3.Connection) -> None:
    """In this transaction only its end has to have every row that another one names."""
    conn.execute("PRAGMA defer_foreign_keys = ON")


# --- the word index --------------------------------------------------------------------------------------

def rebuild(conn: sqlite3.Connection, index: str) -> None:
    conn.execute(f"INSERT INTO {index}({index}) VALUES ('rebuild')")


def all_indexes(conn: sqlite3.Connection) -> list[str]:
    return [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND sql LIKE 'CREATE VIRTUAL TABLE%fts5%'")]


def check_index(conn: sqlite3.Connection, index: str) -> None:
    """Raises a `DatabaseError` when it does not hold the words of its texts."""
    conn.execute(f"INSERT INTO {index}({index}) VALUES ('integrity-check')")


def snippet(conn: sqlite3.Connection, index: str, expr: str, rowid: int, marks: tuple[str, str, str], words: int) -> str:
    """The best piece of the first column, with the found words between the first two marks."""
    return conn.execute(f"SELECT snippet({index}, 0, ?, ?, ?, ?) FROM {index} WHERE {index} MATCH ? AND rowid = ?", (*marks, words, expr, rowid)).fetchone()[0]


def words_in_many(conn: sqlite3.Connection, index: str, times: int, total: int) -> list[tuple[str, int]]:
    """The words of an index that are in more than `total / times` of its rows, and in how many."""
    conn.execute("CREATE VIRTUAL TABLE IF NOT EXISTS temp.segment_words USING fts5vocab(main, segments_fts, row)")
    return [(r[0], r[1]) for r in conn.execute("SELECT term, doc FROM temp.segment_words WHERE doc * ? > ?", (times, total))]


# --- the state of the store ------------------------------------------------------------------------------

def moved(conn: sqlite3.Connection) -> Any:
    """Another value whenever another connection has written since the last question of this one."""
    return conn.execute("PRAGMA data_version").fetchone()[0]


def state(path: str) -> Any:
    """Changes with every write into the database; None: it is not there."""
    out: list[Any] = []
    for p in (path, f"{path}-wal"):
        try:
            s = os.stat(p)
            out.append((s.st_ino, s.st_size, s.st_mtime_ns) if s.st_size else None)  # an empty WAL comes and goes with every reader
        except OSError:
            out.append(None)
    return tuple(out) if out[0] is not None else None


def identity(path: str) -> Any:
    """Another one when the database was replaced; None: it is not there."""
    try:
        s = os.stat(path)
    except OSError:
        return None
    return s.st_dev, s.st_ino


def health(conn: sqlite3.Connection) -> tuple[dict[str, str], str, list[str]]:
    ver = sqlite3.sqlite_version
    notes = [f"SQLite {ver} < 3.38 (JSON functions / FTS5 may be missing)"] if sqlite3.sqlite_version_info < OLDEST else []
    return {"sqlite_version": ver}, conn.execute("PRAGMA integrity_check").fetchone()[0], notes


def place(conn: sqlite3.Connection) -> Path:
    return Path(conn.execute("PRAGMA database_list").fetchone()["file"])


def copy(conn: sqlite3.Connection, dest: Path) -> Path:
    """A copy of the database with SQLite's own way, for the user alone."""
    make_file(dest)
    target = sqlite3.connect(dest)
    try:
        conn.backup(target)
    finally:
        target.close()
    return dest


# --- what was deleted --------------------------------------------------------------------------------------

def write_anew(conn: sqlite3.Connection) -> None:
    """The file without what was deleted: SQLite writes it again from the rows that are there, and the log is emptied. An `OperationalError` says why not."""
    conn.execute("VACUUM")
    empty_log(conn)


def empty_log(conn: sqlite3.Connection) -> None:
    if conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0]:
        raise sqlite3.OperationalError("another process is reading the database")


def leave_zeros(conn: sqlite3.Connection) -> None:
    """What is deleted from now on leaves nothing."""
    conn.execute("PRAGMA secure_delete = ON")


ANEW = "VACUUM needs free space of twice the database and a moment without another process; then type the same command again"


def files(conn: sqlite3.Connection) -> list[Path]:
    db = place(conn)
    return [db, *(db.with_name(db.name + s) for s in SIDES)]


def left(conn: sqlite3.Connection, needles: Iterable[str]) -> set[str]:
    """Which of these stand in the bytes of the database."""
    needles = list(needles)
    return {n for f in files(conn) for n in found_in(f, needles)}


def left_as_a_word(conn: sqlite3.Connection, needle: str) -> bool:
    return any(_as_a_word(f, needle) for f in files(conn))


def _forms(needle: str) -> set[bytes]:
    return {f.encode("utf-8", "surrogatepass") for f in (needle, needle.lower(), needle.upper(), needle.capitalize(), json.dumps(needle)[1:-1])}


def found_in(path: Path, needles: Iterable[str]) -> set[str]:
    """Which of these stand in the bytes of a file."""
    if not path.is_file() or path.stat().st_size == 0:
        return set()
    import mmap
    with open(path, "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as m:
        return {n for n in needles if any(m.find(form) >= 0 for form in _forms(n))}


def _as_a_word(path: Path, needle: str) -> bool:
    """Does it stand there with no letter beside it? Values lie in the file without a gap, so the end of one and the start of the next can spell a word by chance."""
    if not needle.isalpha():
        return bool(found_in(path, [needle]))
    if not path.is_file() or path.stat().st_size == 0:
        return False
    import mmap
    with open(path, "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as m:
        for form in _forms(needle):
            i = m.find(form)
            while i >= 0:
                if not (m[max(i - 1, 0):i].isalpha() or m[i + len(form):i + len(form) + 1].isalpha()):
                    return True
                i = m.find(form, i + 1)
    return False


# --- moving a file (`fsh home move`) ---------------------------------------------------------------------

def _stamp(db: Path) -> tuple[int, int, int]:
    s = db.stat()
    return s.st_mtime_ns, s.st_size, s.st_ino


@contextmanager
def reading(db: Path) -> Iterator[sqlite3.Connection]:
    """One read transaction. A database without a WAL has no other user, so it is opened as immutable: a plain read-only
    connection would leave new files beside it. If somebody writes to it meanwhile, that is noticed and refused."""
    db = db.resolve()
    quiet, before = not any(db.with_name(db.name + s).exists() for s in SIDES), _stamp(db)
    conn = sqlite3.connect(f"{db.as_uri()}?mode=ro{'&immutable=1' if quiet else ''}", uri=True, isolation_level=None, timeout=10)
    try:
        conn.execute("BEGIN")
        conn.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()  # the snapshot starts with the first read
        yield conn
    finally:
        conn.close()
    if quiet and (_stamp(db) != before or db.with_name(db.name + "-wal").exists()):
        raise CliError("CONFLICT", f"{db} was changed while it was copied", "run the same command again when no other fsh command writes")


class Contents(NamedTuple):
    rows: dict[str, int]
    digest: str


def contents(conn: sqlite3.Connection) -> Contents:
    """Rows of each table and one checksum over the schema and every value of every row (rowid included)."""
    schema = conn.execute("SELECT type, name, tbl_name, sql FROM sqlite_master ORDER BY type, name").fetchall()
    import hashlib
    h, rows, factory = hashlib.sha256(repr(schema).encode()), {}, conn.text_factory
    conn.text_factory = bytes  # stored text does not have to be valid UTF-8
    try:
        for kind, name, _, sql in schema:
            if kind != "table" or (sql or "").upper().startswith("CREATE VIRTUAL"):  # its rows lie in ordinary tables of their own
                continue
            quoted = '"' + name.replace('"', '""') + '"'
            try:
                cur = conn.execute(f"SELECT rowid, * FROM {quoted}")
            except sqlite3.OperationalError:  # WITHOUT ROWID
                cur = conn.execute(f"SELECT * FROM {quoted}")
            n = 0
            h.update(name.encode())
            for row in cur:
                h.update(repr(row).encode())
                n += 1
            rows[name] = n
    finally:
        conn.text_factory = factory
    return Contents(rows, h.hexdigest())


def contents_of(db: Path) -> Contents:
    with reading(db) as conn:
        return contents(conn)


def copy_file(src: Path, dest: Path) -> Contents:
    """Copy with SQLite's backup, then compare the copy with the source: rows of each table, then every value."""
    with reading(src) as conn:
        want = contents(conn)
        out = sqlite3.connect(dest)
        try:
            conn.backup(out)
        finally:
            out.close()
    got = contents_of(dest)
    if got.rows != want.rows:
        wrong = {t: (n, got.rows.get(t)) for t, n in want.rows.items() if got.rows.get(t) != n}
        raise CliError("CONFLICT", f"the copy of {src.name} has other row counts: {wrong}", "nothing was put in place; run the same command again")
    if got != want:
        raise CliError("CONFLICT", f"the copy of {src.name} differs from the source", "nothing was put in place; run the same command again")
    os.chmod(dest, src.stat().st_mode & 0o777)
    return want


# --- the lock on texts (`fsh/core/outside.py`) ---------------------------------------------------------------

TARGET = re.compile(r"(\s*(?:(?:INSERT(?:\s+OR\s+\w+)?|REPLACE)\s+INTO|UPDATE(?:\s+OR\s+\w+)?|DELETE\s+FROM)\s+)(\w+)", re.I)


@lru_cache(maxsize=2048)
def _aimed(sql: str) -> str:
    """A write goes to the table itself: for an agent the bare name means the view."""
    m = TARGET.match(sql)
    return f"{m[1]}main.{m[2]}{sql[m.end():]}" if m and m[2] in COLUMNS else sql


class Whole(sqlite3.Connection):
    """The connection of whoever sees every word. `later`: `outside.opened_to_store`."""

    later: list[tuple[int, int]] | None = None


class Connection(sqlite3.Connection):
    """The connection of an agent. The names of the tables with words from outside mean views that leave these words out, whoever writes the SQL."""

    locked = False

    def execute(self, sql: str, *args: Any) -> sqlite3.Cursor:
        return self._told(super().execute, sql, args)

    def executemany(self, sql: str, *args: Any) -> sqlite3.Cursor:
        return self._told(super().executemany, sql, args)

    def _told(self, do: Any, sql: str, args: tuple[Any, ...]) -> sqlite3.Cursor:
        if not self.locked:
            return do(sql, *args)
        try:
            return do(_aimed(sql), *args)
        except sqlite3.IntegrityError as e:
            if str(e) == TOLD:
                raise error() from None
            raise


def _views(conn: sqlite3.Connection, locked: Mapping[str, Locked], base: str = "main", others: bool = False) -> Iterator[str]:
    """For each table with words from outside a view that has its name: SQLite takes a bare name from TEMP first. `base` is the name of the file. `others`: some
    ids are shown in another form."""
    for table, (row, columns) in locked.items():
        there = [r[1] for r in conn.execute(f"PRAGMA {base}.table_info({table})")]
        if not there:
            continue
        read = row.replace("{}", "t") if set(re.findall(r"{}\.(\w+)", row)) <= set(there) else "1 = 1"  # an older store has not decided about its rows yet
        shown = [(new if read == "1 = 1" else f"CASE WHEN {read} THEN {new} ELSE t.{c} END") + f" AS {c}" if (how := columns.get(c)) and (new := _instead(c, how)) else f"t.{c}" for c in there]
        if others:
            shown = [f"fsh_shown({x.removesuffix(f' AS {c}')}) AS {c}" for x, c in zip(shown, there)]
        way = " NOT INDEXED" if table in SORTED and base != "main" else ""
        yield f"CREATE TEMP VIEW {table} AS SELECT {', '.join(shown)} FROM {base}.{table} t{way}"
    for (sql,) in conn.execute(f"SELECT sql FROM {base}.sqlite_master WHERE type = 'view'").fetchall():  # the same questions, asked of the views above
        yield re.sub(r"CREATE\s+VIEW", "CREATE TEMP VIEW", sql, count=1)


SEGMENTS = "CREATE TEMP VIEW segments_fts AS SELECT f.rowid AS rowid, f.text AS text, f.segments_fts AS segments_fts, f.rank AS rank FROM main.segments_fts f WHERE 0"  # which text has a word is a word of it


def _instead(column: str, how: str) -> str:
    return instead(column, how, lambda value: f"fsh_name({value})", lambda value: f"fsh_numbers({value})")


def _triggers(conn: sqlite3.Connection) -> Iterator[str]:
    there = {t: {r[1] for r in conn.execute(f"PRAGMA main.table_info({t})")} for t in (*WRITES, *KEEPS, "embeddings")}
    stop = f"BEGIN SELECT RAISE(ABORT, '{TOLD}'); END"
    for table, when in WRITES.items():
        named = [c for c in re.split(r"[\s,]+", when.removeprefix("UPDATE OF ")) if c in there[table]]
        if there[table]:
            yield f"CREATE TEMP TRIGGER fsh_{table}_u BEFORE {f'UPDATE OF {', '.join(named)}' if ' OF ' in when else when} ON main.{table} {stop}"
            yield f"CREATE TEMP TRIGGER fsh_{table}_d BEFORE DELETE ON main.{table} {stop}"
            if table in ("segment_translations", "card_citations"):  # a text that is new it may bring in, whole
                yield f"CREATE TEMP TRIGGER fsh_{table}_i BEFORE INSERT ON main.{table} {stop}"
    for table in KEEPS:
        for c in [c for c in judged(table) if c in there[table]]:
            yield f"CREATE TEMP TRIGGER fsh_{table}_{c} BEFORE UPDATE OF {c} ON main.{table} WHEN COALESCE(OLD.{c}, '') NOT IN ('', '{{}}') AND NOT fsh_name(OLD.{c}) {stop}"
    for what, row in (("INSERT", "NEW"), ("UPDATE OF vector, text_hash", "OLD"), ("DELETE", "OLD")) if there["embeddings"] else ():  # what a sync makes of the empty text; the vectors of the user stay
        yield f"CREATE TEMP TRIGGER fsh_embeddings_{what[0]} BEFORE {what} ON main.embeddings WHEN {row}.kind <> 'card' BEGIN SELECT RAISE(IGNORE); END"


def lock(conn: Connection, writes: bool = True) -> None:
    """From now on this connection reads no word from outside."""
    _names(conn)
    there = {r[0] for r in conn.execute("SELECT name FROM main.sqlite_master WHERE type = 'table'")}
    for sql in [*_views(conn, COLUMNS), *([SEGMENTS] if "segments_fts" in there else ()), *(_triggers(conn) if writes else ())]:
        conn.execute(sql)
    conn.locked = True


def _names(conn: sqlite3.Connection) -> None:
    conn.create_function("fsh_name", 1, passes, deterministic=True)
    conn.create_function("fsh_numbers", 1, numbers, deterministic=True)


# --- a question that somebody writes in SQL ---------------------------------------------------------------
# What a question reads cannot be asked of SQLite: its authorizer hears nothing of the columns of `USING` and of a natural join. So the names themselves
# lead nowhere. The file of the database has a name that is new in every connection, `main` is empty, and a bare name means a view of TEMP: the table
# without the words, or for an index, which is made of words, a view of a table that is not there. What SQLite brings along itself cannot be covered by
# a view; such a name is found in the question, where every name stands in one piece, however it is quoted.

CLOSED = r"\w+_fts(?:_\w+)?|common_words|shown_ids|" + "|".join(LISTS), re.I  # an index and its parts, what counts words, and the lists of names
NOWHERE = "main.closed"
SORTED = ("explore_queue", "seen_items", "history_entries", "person_aliases", "person_links", "person_skills", "mentions", "person_reviews")  # an index of these is sorted by hidden words, and a question that needs nothing but the number is answered from it: whoever adds rows of their own could compare
OWN = r"sqlite_(?!(?:master|schema|sequence|version|source_id)(?![\w$]))|dbstat|bytecode|tables_used", re.I  # sizes, samples and pages of the file, statements, TEMP
TEMPS = r"temp.*sqlite_(?:master|schema)|sqlite_(?:master|schema).*temp", re.I | re.S  # how the views are made


def asker(path: str | Path) -> Connection:
    """The connection for a question that an agent has written in SQL."""
    check_owner(path)
    return _apart(path)


def _apart(path: str | Path) -> Connection:
    conn, base = _open(":memory:", "memory", Connection), f"w{os.urandom(16).hex()}"
    conn.execute(f"ATTACH ? AS {base}", (_uri(path, "ro"),))
    conn.execute("BEGIN")  # one state of the file: were its tables changed now, SQLite would make the views anew
    _names(conn)
    tables_ = [r[0] for r in conn.execute(f"SELECT name FROM {base}.sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite^_%' ESCAPE '^'")]
    asked = {t: locked for t, locked in {**COLUMNS, **ASKED}.items() if t not in LISTS}
    others = _other_ids(conn, base) if "shown_ids" in tables_ else {}
    if others:  # rare: an id from before that says something to a machine. In every text of every table the other one stands there
        from fsh.core.shown import turned
        conn.create_function("fsh_shown", 1, lambda value: turned(value, others), deterministic=True)
        asked |= {t: Locked("1 = 1", {}) for t in tables_ if t not in asked and not found(*CLOSED).fullmatch(t)}
    for sql in _views(conn, asked, base, bool(others)):
        conn.execute(sql)
    for name in tables_:
        if found(*CLOSED).fullmatch(name):
            conn.execute(f'CREATE TEMP VIEW "{name}" AS SELECT * FROM {NOWHERE}')
    conn.execute("PRAGMA writable_schema = ON")  # the list of the tables is no secret: only the list, `main` has none of them
    conn.execute(f"INSERT INTO main.sqlite_master SELECT * FROM {base}.sqlite_master")
    conn.execute("PRAGMA writable_schema = OFF")
    conn.execute("PRAGMA query_only = ON")
    conn.locked = True
    return conn


def _other_ids(conn: sqlite3.Connection, base: str) -> dict[str, str]:
    return dict(conn.execute(f"SELECT id, shown FROM {base}.shown_ids").fetchall())


READS = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION, sqlite3.SQLITE_RECURSIVE}


def ask(conn: sqlite3.Connection, sql: str) -> sqlite3.Cursor:
    """Runs one SELECT: SQLite itself refuses everything else. An agent that names what is closed to it gets `TEXT_LOCKED`."""
    past, locked = PAST, isinstance(conn, Connection) and conn.locked
    if locked and (found(*OWN).search(sql) or found(*TEMPS).search(sql)):
        raise error(past)
    conn.set_authorizer(lambda action, *_: sqlite3.SQLITE_OK if action in READS else sqlite3.SQLITE_DENY)
    try:
        return conn.execute(sql)
    except sqlite3.Error as e:
        if locked and (str(e).lower().startswith("no such table: main.") or found(*CLOSED).search(sql)):
            raise error(past) from None
        raise
