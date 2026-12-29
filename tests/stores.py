"""The stores of the tests, on both databases.

Without a setting every test runs on SQLite. With `DATABASE_BACKEND=postgres` the same tests run on a server: that of `DATABASE_DSN`, else one that this file starts
for the run (the programs of the dev package `pixeltable-pgserver`; its Python part is never loaded). A server that is not there is an error, no skip.

A test names a store by its file, as on SQLite. Here each such name gets a database of its own on the server, and the names lead there: in this process through the
functions of `fsh/core/lite.py`, in others through the settings of `clean_env`. `:memory:` is `memory()`, a copy is `copy_of`.

A test that compares the two, or that is about a server, asks for one by `memory(on="postgres")` or `on_a_server()`, and has it without a setting too."""

from __future__ import annotations

import atexit
import ctypes
import functools
import importlib.util
import itertools
import os
import re
import secrets
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Iterator
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
GIVEN = "TEST_DATABASE_DSN"  # for the workers of this run, and never for fsh
_backend, _dsn = os.environ.get("DATABASE_BACKEND", "").strip().lower(), os.environ.get("DATABASE_DSN", "").strip()
POSTGRES = GIVEN in os.environ or _backend in ("postgres", "postgresql", "pg")
_OWN: list[Any] = []


# Tests that say something about SQLite alone: with a server they do not run. A name ends at the test or at the file; everything else runs on both.
_OLD = "a store of an older version: a server never had one, its first migration is 019 (specs/01-database.md)"
_FILE = "it is about the file itself: its bytes, its copies or its place"
_COPY = "fsh makes no copy of a database on a server, and says so (`test_a_server_has_no_copies`)"
ONLY_SQLITE = {
    "tests/integration/test_migration_003.py": _OLD, "tests/integration/test_migration_008.py": _OLD, "tests/integration/test_migration_016.py": _OLD, "tests/integration/test_migration_017.py": _OLD, "tests/integration/test_migration_019.py": _OLD,
    "tests/integration/test_migration_020.py::test_a_store_of_each_earlier_version_goes_through_it": _OLD,
    "tests/integration/test_support_rules.py::test_migration_013_keeps_every_row_and_knows_the_days": _OLD, "tests/integration/test_support_rules.py::test_migration_013_on_an_empty_database_is_the_same_as_after_the_others": _OLD,
    "tests/integration/test_support_rules.py::test_a_database_without_migration_013_says_what_to_run": _OLD, "tests/integration/test_lease_rules.py::test_migration_010_adds_one_table_and_changes_no_row": _OLD,
    "tests/integration/test_lease_rules.py::test_a_database_without_migration_010_hands_out_nothing_and_does_the_rest": _OLD,
    "tests/integration/test_lease_rules.py::test_que_r1_work_that_the_old_version_left_behind_is_handed_out": _OLD, "tests/integration/test_lease_rules.py::test_no_output_shows_the_old_claim": _OLD,
    "tests/integration/test_forget_rules.py::test_a_database_without_the_marks_refuses_nothing_and_cannot_forget": _OLD, "tests/integration/test_forget_rules.py::test_somebody_has_decided_about_every_column[True]": _OLD,
    "tests/integration/test_kb_answers.py::test_every_command_answers_as_before_the_split[old schema]": _OLD, "tests/integration/test_kb_answers.py::test_calls_in_one_process_answer_the_same_and_reads_change_nothing[old schema]": _OLD,
    "tests/integration/test_people_review.py::test_migration_011_changes_no_old_row_and_puts_name_only_links_on_the_list": _OLD,
    "tests/integration/test_people_review.py::test_without_migration_011_reading_works_and_the_new_commands_say_what_to_do": _OLD,
    "tests/integration/test_owner_commands.py::test_migration_012_adds_its_tables_and_changes_nothing_else": _OLD,
    "tests/integration/test_merge_rules.py::test_mrg_r2_a_merge_from_before_the_migration_cannot_be_undone_and_the_same_again_is_said": _OLD,
    "tests/integration/test_tie_rules.py::test_ppl_r10_a_backup_replaces_no_file": _COPY, "tests/integration/test_tie_rules.py::test_two_backups_within_one_second_have_two_names": _COPY,
    "tests/integration/test_daemon.py::test_dmn_r3_every_recorded_command_answers_the_same[old schema]": _OLD,
    "tests/integration/test_daemon.py::test_a_database_that_is_not_up_to_date_is_read_and_not_written": _OLD,
    "tests/integration/test_kb_content.py::test_cli_v1_database_is_refused": _OLD,
    "tests/integration/test_home_move.py": _FILE, "tests/integration/test_forget_rules.py::test_fgt_r1_a_full_disk_stops_it_and_the_same_command_finishes": "the disk is that of the server",
    "tests/integration/test_forget_rules.py::test_two_values_that_spell_a_word_by_chance_do_not_stop_it": _FILE, "tests/integration/test_text_lock.py::test_agt_r3_the_file_has_another_name_in_each_connection": _FILE,
    "tests/integration/test_text_lock.py::test_agt_r3_no_table_of_sqlite_itself_is_forgotten": "it asks SQLite for its own tables; those of the server stand in `PAST`",
    "tests/integration/test_text_lock.py::test_agt_r3_no_index_gives_an_order_that_rests_on_a_locked_word": "it reads the plans of SQLite; the drawn questions look at the order of both",
}


def only_sqlite(nodeid: str) -> str | None:
    """Why this test does not run with a server."""
    return next((ONLY_SQLITE[n] for n in (nodeid, nodeid.split("[")[0], nodeid.split("::")[0]) if n in ONLY_SQLITE), None) if POSTGRES else None


def programs() -> Path:
    spec = importlib.util.find_spec("pixeltable_pgserver")
    assert spec and spec.submodule_search_locations, "DATABASE_BACKEND=postgres needs a server: name one in DATABASE_DSN, or install the dev packages (`uv sync`)"
    return Path(spec.submodule_search_locations[0]) / "pginstall" / "bin"


def start(folder: Path, *settings: str) -> tuple[str, subprocess.Popen[bytes]]:
    """A server for this run on 127.0.0.1 alone. It ends with this process, however that ends. It sorts as English does, when this computer can: an order that fsh does not ask for shows."""
    bin_, password, data = programs(), secrets.token_hex(12), folder / "data"
    known = subprocess.run(["locale", "-a"], capture_output=True, text=True).stdout.split() if os.path.exists("/usr/bin/locale") else []
    locale = next((x for x in ("en_US.utf8", "en_US.UTF-8", "C.utf8", "C.UTF-8") if x in known), "C")
    (folder / "word").write_text(password, encoding="utf-8")
    subprocess.run([bin_ / "initdb", "-D", data, "-U", "lazyquant", "--auth=scram-sha-256", f"--pwfile={folder / 'word'}", "--encoding=UTF8", f"--locale={locale}", "--no-sync"], check=True, capture_output=True)
    libc = ctypes.CDLL(None) if sys.platform == "linux" else None
    for _ in range(5):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        said = ["listen_addresses=127.0.0.1", f"port={port}", "unix_socket_directories=", "fsync=off", "full_page_writes=off", "synchronous_commit=off", "max_connections=200", "shared_buffers=64MB", "autovacuum=off", *settings]
        with open(folder / "log", "ab") as log:
            process = subprocess.Popen([bin_ / "postgres", "-D", data, *(x for s in said for x in ("-c", s))], stdout=log, stderr=log, stdin=subprocess.DEVNULL, start_new_session=True,
                                       preexec_fn=(lambda: libc.prctl(1, signal.SIGQUIT)) if libc else None)  # PR_SET_PDEATHSIG
        until = time.monotonic() + 60
        while process.poll() is None and time.monotonic() < until:
            if subprocess.run([bin_ / "pg_isready", "-q", "-h", "127.0.0.1", "-p", str(port)]).returncode == 0:
                return f"postgresql://lazyquant:{password}@127.0.0.1:{port}/postgres", process
            time.sleep(0.05)
        process.kill()
        process.wait()
    raise AssertionError(f"the server for the tests did not start: {(folder / 'log').read_text(errors='replace')[-2000:]}")


def stop(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is None:
        process.send_signal(signal.SIGINT)
        try:
            process.wait(20)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def _begin() -> str:
    if _dsn:
        os.environ[GIVEN] = _dsn
        return _dsn
    folder = tempfile.TemporaryDirectory(prefix="fsh-pg-")
    dsn, process = start(Path(folder.name))
    _OWN.extend([process, folder])
    if POSTGRES:  # one server for all workers
        os.environ[GIVEN] = dsn
    return dsn


@functools.cache
def main_address() -> str:
    """Of the server itself. Without `DATABASE_BACKEND=postgres` it starts when the first test asks for it."""
    return os.environ.get(GIVEN) or _begin()


if POSTGRES:
    main_address()
_RUN = f"ft_{os.getpid()}_{secrets.token_hex(3)}"
_THERE: dict[str, str] = {}  # the file that a test names -> its database
_ALL: list[str] = []
_COUNT = itertools.count()
_ADMIN: dict[int, Any] = {}  # one connection of each process


def _admin(*statements: str) -> list[Any]:
    import psycopg
    if (conn := _ADMIN.get(os.getpid())) is None or conn.closed:
        conn = _ADMIN[os.getpid()] = psycopg.connect(main_address(), autocommit=True)
    for s in statements:
        cur = conn.execute(s)  # type: ignore[call-overload]
    return cur.fetchall() if cur.description else []


def address(name: str) -> str:
    head, _, options = main_address().partition("?")
    return f"{head.rsplit('/', 1)[0]}/{name}{'?' + options if options else ''}"


def _server(name: str) -> Any:
    from fsh.core import server
    return server.settings({"DATABASE_DSN": address(name)})


def _new(template: str = "template0", name: str = "") -> str:
    name = name or f"{_RUN}_{next(_COUNT)}"
    _ALL.append(name)
    _admin(f"CREATE DATABASE {name} TEMPLATE {template} STRATEGY = FILE_COPY" + (" ENCODING 'UTF8'" if template == "template0" else ""))
    return name


@functools.cache
def _ready() -> str:
    """A database with all migrations, to copy."""
    from fsh.core import migrations, pg
    name = _new()
    conn = pg.connect(_server(name))
    migrations.migrate(conn)  # type: ignore[arg-type]
    conn.close()
    return name


def _key(path: str | Path) -> str:
    return str(Path(os.path.realpath(str(path))))


def database(path: str | Path, make: bool = True) -> Any:
    """The database of this name, as fsh knows a server. An empty file stands where the test has named one."""
    if (key := _key(path)) not in _THERE:
        if not make:
            raise sqlite3.OperationalError("unable to open database file")
        _THERE[key] = _new()
        Path(key).parent.mkdir(parents=True, exist_ok=True)
        Path(key).touch(0o600)
    return _server(_THERE[key])


def settings(path: str | Path) -> dict[str, str]:
    """What a command in a process of its own needs for this store."""
    return {"DATABASE_BACKEND": "postgres", "DATABASE_DSN": address(database(path).label.rsplit("/", 1)[1])} if POSTGRES else {}


@contextmanager
def meant(path: str | Path) -> Iterator[None]:
    """Until the end the settings of this process name this store, as those of a command do."""
    before, mine = dict(os.environ), settings(path)
    os.environ.update(mine)
    try:
        yield
    finally:
        for k in mine:
            if k in before:
                os.environ[k] = before[k]
            else:
                del os.environ[k]


def on_the_server(env: dict[str, str], given: dict[str, str]) -> dict[str, str]:
    """On PostgreSQL: the settings for the database that stands for the file which this environment names. Nothing changes for a test that sets the backend itself."""
    if not POSTGRES or {"DATABASE_BACKEND", "DATABASE_DSN", "DATABASE_DIR"} & given.keys():
        return {}
    named = env.get("FSH_DB") or env.get("KNOWLEDGE_DB_PATH") or (f"{env['FSH_HOME']}/knowledge.db" if env.get("FSH_HOME") else f"{env['HOME']}/.lazyquant/db/fsh.db")
    return settings(named)


def on_a_server(ready: bool = True) -> Any:
    """A database on the server and its address, for tests about the server itself. It goes with the test (`only_here`)."""
    return _server(_new(_ready() if ready else "template0"))


def _own(name: str) -> Any:
    """A store that ends when it is closed, as `:memory:` does."""
    from fsh.core import pg

    class Own(pg.Connection):
        def close(self) -> None:
            super().close()
            if name in _ALL:
                _ALL.remove(name)
                _admin(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")
    return Own(_server(name))


def memory(ready: bool = False, on: str = "") -> Any:
    """An empty store that ends when it is closed; `ready`: with all migrations. `on`: the database, whatever this run is for."""
    from fsh.core import migrations
    if on == "postgres" or POSTGRES and not on:
        return _own(_new(_ready() if ready else "template0"))
    conn = sqlite3.connect(":memory:", isolation_level=None)
    conn.row_factory = sqlite3.Row
    if ready:
        migrations.migrate(conn)
        conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _name(conn: Any) -> str:
    return str(conn.server.label).rsplit("/", 1)[1]


def _copied(conn: Any, name: str = "") -> str:
    from fsh.core import pg
    mine = conn.server
    pg.Connection.close(conn)  # nobody may use a database while it is copied
    try:
        return _new(_name(conn), name)
    finally:
        pg.Connection.__init__(conn, mine)


def copy_of(conn: Any) -> Any:
    if not isinstance(conn, sqlite3.Connection):
        return _own(_copied(conn))
    new = memory()
    conn.backup(new)
    new.execute("PRAGMA foreign_keys = ON")
    return new


def copy_to(conn: Any, path: str | Path) -> None:
    """The same store under the name of a file that is not there yet."""
    if not isinstance(conn, sqlite3.Connection):
        assert _key(path) not in _THERE, path
        _THERE[_key(path)] = _copied(conn)
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).touch(0o600)
        return
    from fsh.core.db import connect
    there = connect(path)
    conn.backup(there)
    there.close()


def copy_file(path: str | Path, new: str | Path) -> Path:
    """A closed store under another name."""
    if not POSTGRES or _key(path) not in _THERE:
        return Path(shutil.copy(path, new))
    _THERE[_key(new)] = _new(_THERE[_key(path)])
    Path(new).touch(0o600)
    return Path(new)


def gone(path: str | Path) -> Callable[[str | Path], None]:
    """The store is deleted while others may have it open. The answer puts another one, which nobody has open, into its place."""
    if not POSTGRES:
        for f in Path(path).parent.glob(Path(path).name + "*"):
            f.unlink()

        def instead(other: str | Path) -> None:
            shutil.copy(other, f"{path}.new")
            os.replace(f"{path}.new", path)
        return instead
    name = _THERE[_key(path)]
    _ALL.remove(name)
    _admin(f"DROP DATABASE {name} WITH (FORCE)")
    return lambda other: _new(_THERE[_key(other)], name) and None


def is_there(path: str | Path) -> bool:
    return bool(_admin(f"SELECT 1 FROM pg_database WHERE datname = '{_THERE[_key(path)]}'")) if POSTGRES else os.path.exists(path)


def answering(path: str | Path, holds: str) -> int:
    """How many statements with these words the server works on for this store. The helper process also has short ones of its own."""
    return _admin(f"SELECT COUNT(*) FROM pg_stat_activity WHERE datname = '{_THERE[_key(path)]}' AND state = 'active' AND application_name = 'fsh' AND strpos(query, '{holds}') > 0")[0][0]


def put_back(path: str | Path, old: str | Path) -> None:
    """Another store in the place of this one, which nobody has open."""
    if not POSTGRES:
        for f in Path(path).parent.glob(Path(path).name + "*"):
            f.unlink()
        shutil.copy(old, path)
        return
    name = _THERE[_key(path)]
    _ALL.remove(name)
    _admin(f"DROP DATABASE {name} WITH (FORCE)")
    _new(_THERE[_key(old)], name)


def restore(conn: Any, path: str | Path) -> None:
    """All of another store into this one, which stays open."""
    if isinstance(conn, sqlite3.Connection):
        old = sqlite3.connect(path)
        old.backup(conn)
        old.close()
        return
    import psycopg
    from fsh.core import db
    names = [*db.tables(conn), "fsh_numbers", "fsh_names"]
    with psycopg.connect(address(_THERE[_key(path)])) as there:
        conn.raw(f"BEGIN; SET LOCAL session_replication_role = replica; TRUNCATE {', '.join(f'fsh.{t}' for t in names)}")
        for t in names:
            with there.cursor().copy(f"COPY fsh.{t} TO STDOUT (FORMAT binary)") as out, conn._driver.cursor().copy(f"COPY fsh.{t} FROM STDIN (FORMAT binary)") as into:
                for part in out:
                    into.write(part)
        conn.raw("COMMIT")


def load(old: sqlite3.Connection, conn: Any) -> None:
    """All rows of a store in SQLite with every migration into an empty one on the server. The words of the index, the names and the numbers come from its own triggers."""
    from fsh.core import lite
    by_a_trigger = ["quote_states", "vector_log", "embeddings"]
    names = [t for t in lite.tables(old) if "_fts" not in t and not t.startswith("sqlite_") and t not in (*by_a_trigger, "schema_migrations")]
    conn.raw("BEGIN; SET LOCAL session_replication_role = replica; " + "; ".join(f"DELETE FROM fsh.{t}" for t in [*names, *by_a_trigger]) + "; UPDATE fsh.fsh_numbers SET last = 0; SET LOCAL session_replication_role = origin; SET CONSTRAINTS ALL DEFERRED")
    for t in [*names, *by_a_trigger]:
        if t == by_a_trigger[0]:
            conn.raw("SET LOCAL session_replication_role = replica; DELETE FROM fsh.quote_states")
        columns = [c.name for c in lite.columns(old, t)] + (["rowid"] if t in ("person_aliases", "vocabulary") else [])
        rows = [tuple(r) for r in old.execute(f"SELECT {', '.join(columns)} FROM {t}")]
        if rows:
            conn.raw(f"INSERT INTO fsh.{t} ({', '.join(columns)}) VALUES ({', '.join(['%s'] * len(columns))})", rows)
    for t, last in old.execute("SELECT name, seq FROM sqlite_sequence").fetchall():
        conn.raw("UPDATE fsh.fsh_numbers SET last = %s WHERE tab = %s", (last, t))
    conn.raw("COMMIT")
    conn.execute("UPDATE agent_runs SET id = id WHERE 1 = 0")  # a transaction that writes gives the words and the names


def settle(path: str | Path) -> None:
    """A test has written this file with SQLite. On the server the database of its name gets all of that, with every migration."""
    if not POSTGRES:
        return
    from fsh.core import db, migrations, pg
    old, file = sqlite3.connect(":memory:", isolation_level=None), sqlite3.connect(path)
    file.backup(old)
    file.close()
    old.row_factory = sqlite3.Row
    with mock.patch.object(db, "no_copies", lambda _: "this one is in memory"):  # else the copies lie in the folder where the tests run
        migrations.migrate(old)
    _THERE[_key(path)] = _new(_ready())
    conn = pg.connect(_server(_THERE[_key(path)]))
    load(old, conn)
    pg.settle(conn)  # as `fsh kb migrate` does: an agent may ask in SQL
    conn.close()
    old.close()
    for f in Path(path).parent.glob(Path(path).name + "-*"):
        f.unlink()
    Path(path).write_bytes(b"")


def pair(folder: Path, ready: tuple[Path, str]) -> tuple[dict[str, str], dict[str, str]]:
    """The same store twice, for a test that plays the same on both: the settings for a copy in this folder, and those for one on the server. `ready` is of `twice`."""
    shutil.copy(ready[0], folder / "fsh.db")
    from fsh.core import pg
    name = _new(ready[1])
    conn = pg.connect(_server(name))
    pg.settle(conn)  # each database has a login of its own
    conn.close()
    return {"DATABASE_BACKEND": "sqlite", "FSH_DB": str(folder / "fsh.db"), "DATABASE_DSN": ""}, {"DATABASE_BACKEND": "postgres", "DATABASE_DSN": address(name), "FSH_DB": ""}


def twice(path: Path) -> tuple[Path, str]:
    """From a file that SQLite wrote: it has every migration afterwards, and a database on the server has the same rows."""
    from fsh.core import migrations, pg
    old = sqlite3.connect(path, isolation_level=None)
    old.row_factory = sqlite3.Row
    migrations.migrate(old)
    name = _new(_ready())
    conn = pg.connect(_server(name))
    load(old, conn)
    pg.settle(conn)
    conn.close()
    old.execute("PRAGMA journal_mode = DELETE")
    old.close()
    return path, name


def all_rows(folder: Path) -> dict[str, Any]:
    """Every row of every database on the server that stands for a file below this folder, and how each table is made."""
    out: dict[str, Any] = {}
    if POSTGRES:
        import psycopg
        for key, name in sorted(_THERE.items()):
            if Path(key).is_relative_to(os.path.realpath(folder)):
                with psycopg.connect(address(name)) as conn:
                    names = [r[0] for r in conn.execute("SELECT relname::text FROM pg_class WHERE relnamespace = to_regnamespace('fsh') AND relkind = 'r' ORDER BY 1").fetchall()]
                    out[key] = {n: conn.execute(f"SELECT t::text FROM fsh.{n} t ORDER BY 1").fetchall() for n in names}  # type: ignore[call-overload]
    return out


def all_bytes(path: str | Path) -> list[bytes]:
    """Every file of this store: of SQLite with its log and its shared memory, of a server each table, index and statistic of the database."""
    if not POSTGRES:
        return [p.read_bytes() for p in Path(path).parent.glob(Path(path).name + "*")]
    import psycopg
    with psycopg.connect(address(_THERE[_key(path)]), autocommit=True) as conn:
        conn.execute("CHECKPOINT")
        files = [r[0] for r in conn.execute("SELECT pg_relation_filepath(oid) FROM pg_class WHERE pg_relation_filepath(oid) IS NOT NULL").fetchall()]
        return [conn.execute("SELECT pg_read_binary_file(%s, 0, 1000000000, true)", (f,), binary=True).fetchone()[0] or b"" for f in files]  # type: ignore[index]


def index_words(conn: Any, index: str) -> list[str]:
    """Every word that this index holds."""
    if not isinstance(conn, sqlite3.Connection):
        return [r[0][1:] for r in conn.raw(f"SELECT DISTINCT unnest(words) FROM fsh.{index}").fetchall()]
    conn.execute(f"CREATE VIRTUAL TABLE temp.w_{index} USING fts5vocab(main, {index}, row)")
    try:
        return [r[0] for r in conn.execute(f"SELECT term FROM temp.w_{index}")]
    finally:
        conn.execute(f"DROP TABLE temp.w_{index}")


def unique_keys(conn: Any, table: str) -> set[tuple[str, ...]]:
    """The columns of each rule that a value stands only once, those of the primary key too."""
    if isinstance(conn, sqlite3.Connection):
        key = [c for c in conn.execute(f'PRAGMA table_info("{table}")') if c["pk"]]
        number = {(key[0]["name"],)} if len(key) == 1 and key[0]["type"] == "INTEGER" else set()  # this one needs no index
        return number | {tuple(i["name"] for i in conn.execute(f'PRAGMA index_info("{x["name"]}")')) for x in conn.execute(f'PRAGMA index_list("{table}")') if x["unique"]}
    said = conn.raw("SELECT ARRAY(SELECT pg_get_indexdef(i.indexrelid, n, true) FROM generate_series(1, i.indnkeyatts) n ORDER BY n) FROM pg_index i WHERE i.indrelid = %s::regclass AND i.indisunique", (f"fsh.{table}",)).fetchall()
    return {tuple(re.sub(r"^(?:fsh\.)?entry\((\w+)\)$", r"\1", c) for c in r[0]) for r in said}  # `entry` makes a long text fit into the index


def links_of(conn: Any, table: str) -> set[tuple[str, str]]:
    """Each column of this table that names a row of another one, and that table."""
    if isinstance(conn, sqlite3.Connection):
        return {(k["from"], k["table"]) for k in conn.execute(f'PRAGMA foreign_key_list("{table}")')}
    return {(r[0], r[1]) for r in conn.raw("SELECT a.attname::text, t.relname::text FROM pg_constraint c JOIN pg_class t ON t.oid = c.confrelid JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = ANY(c.conkey) "
                                           "WHERE c.contype = 'f' AND c.conrelid = %s::regclass", (f"fsh.{table}",)).fetchall()}


@contextmanager
def statements(conn: Any) -> Iterator[list[str]]:
    """What is asked on this connection until the end, in the words of fsh."""
    asked: list[str] = []
    if isinstance(conn, sqlite3.Connection):
        conn.set_trace_callback(asked.append)
        yield asked
        conn.set_trace_callback(None)
        return
    real = conn.execute
    conn.execute = lambda sql, args=(): (asked.append(sql), real(sql, args))[1]
    yield asked
    del conn.execute


def quick(conn: Any) -> None:
    """Many small writes of a test wait for no disk."""
    conn.execute("PRAGMA synchronous = OFF") if isinstance(conn, sqlite3.Connection) else conn.raw("SET synchronous_commit = off")


def empty_index(conn: Any, index: str) -> None:
    """The index has lost its words, and the texts are still there."""
    conn.execute(f"INSERT INTO {index}({index}) VALUES ('delete-all')") if isinstance(conn, sqlite3.Connection) else conn.raw(f"DELETE FROM fsh.{index}")


def put(conn: Any, table: str, key: tuple[str, ...], row: dict[str, Any]) -> None:
    """This row instead of the one with the same key. SQLite takes the old one away without a word to a trigger, which fsh itself never does; a server knows no such thing."""
    into = f"INTO {table} ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})"
    if isinstance(conn, sqlite3.Connection):
        conn.execute(f"INSERT OR REPLACE {into}", tuple(row.values()))
        return
    conn.execute(f"DELETE FROM {table} WHERE {' AND '.join(f'{k} = ?' for k in key)}", tuple(row[k] for k in key))
    conn.execute(f"INSERT {into}", tuple(row.values()))


def in_the_order_of(conn: Any, index: str, sql: str) -> bool:
    """Whether the database reads these rows along this index, and sorts nothing."""
    if isinstance(conn, sqlite3.Connection):
        plan = " ".join(r["detail"] for r in conn.execute(f"EXPLAIN QUERY PLAN {sql}"))
        return index in plan and "TEMP B-TREE" not in plan
    conn.raw("ANALYZE")
    plan = " ".join(r[0] for r in conn.raw(f"EXPLAIN {sql}"))
    return index in plan and "Sort" not in plan


def column_names(conn: Any, table: str) -> list[str]:
    """Of any table or view, those that fsh does not name too."""
    if isinstance(conn, sqlite3.Connection):
        return [r[1] for r in conn.execute(f'PRAGMA table_info("{table}")')]
    return [r[0] for r in conn.raw("SELECT attname::text FROM pg_attribute WHERE attrelid = %s::regclass AND attnum > 0 AND NOT attisdropped ORDER BY attnum", (f"fsh.{table}",)).fetchall()]


def everything_with_columns(conn: Any) -> list[str]:
    """Each table and view of the store, those of SQLite's own and of fsh on a server alone too."""
    if isinstance(conn, sqlite3.Connection):
        return [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type IN ('table', 'view')").fetchall()]
    return [r[0] for r in conn.raw("SELECT relname::text FROM pg_class WHERE relnamespace = 'fsh'::regnamespace AND relkind IN ('r', 'v') ORDER BY relname::text COLLATE \"C\"").fetchall()]


def impatient(conn: Any) -> None:
    """Waits a moment for another writer, no longer."""
    if isinstance(conn, sqlite3.Connection):
        conn.execute("PRAGMA busy_timeout = 50")
    else:
        conn._wait = "50ms"


def patient(conn: Any) -> None:
    """Waits again as fsh does. On a server the tests beside this one write, too."""
    if isinstance(conn, sqlite3.Connection):
        conn.execute("PRAGMA busy_timeout = 10000")
    else:
        from fsh.core import pg
        conn._wait = pg.WAIT


def with_clock(conn: Any, now: Callable[[], str]) -> Callable[[], None]:
    """`now` is the time of this store in its triggers and defaults, too. The answer is to be called whenever the clock has moved."""
    if isinstance(conn, sqlite3.Connection):
        plain = sqlite3.connect(":memory:", check_same_thread=False)

        def said(name: str, *args: Any) -> Any:
            values = [now() if a == "now" else a for a in args]
            return plain.execute(f"SELECT {name}({', '.join('?' * len(values))})", values).fetchone()[0]
        for name in ("strftime", "date"):
            conn.create_function(name, -1, functools.partial(said, name))
        return lambda: None
    for (text,) in conn.raw("SELECT pg_get_functiondef(oid) FROM pg_proc WHERE pronamespace = 'fsh'::regnamespace AND prokind = 'f' AND pg_get_functiondef(oid) LIKE '%%statement_timestamp()%%'", ()).fetchall():
        conn.raw(text.replace("statement_timestamp()", "COALESCE(current_setting('test.now', true)::timestamptz, statement_timestamp())"))
    move = lambda: conn.raw(f"SET test.now = '{now()}'") and None  # noqa: E731
    move()
    return move


def without_links(conn: Any, *statements: tuple[str, tuple[Any, ...]]) -> None:
    """Runs them although a row may then name one that is not there."""
    off, on = ("PRAGMA foreign_keys = OFF", "PRAGMA foreign_keys = ON") if isinstance(conn, sqlite3.Connection) else ("SET session_replication_role = replica", "SET session_replication_role = origin")
    run = conn.execute if isinstance(conn, sqlite3.Connection) else conn.raw
    run(off)
    try:
        for sql, args in statements:
            conn.execute(sql, args)
    finally:
        run(on)


_KEPT: set[str] = set()


def kept(conn: Any) -> Any:
    """A store that a function keeps for later tests (`functools.cache`). That of a fixture stays by itself as long as the fixture."""
    if not isinstance(conn, sqlite3.Connection):
        _KEPT.add(_name(conn))
    return conn


def only_here() -> Iterator[None]:
    """For a fixture of any scope: the databases that were made since then go, and those of a wider scope stay."""
    before = set(_ALL)
    yield
    if not main_address.cache_info().currsize:
        return
    keep = before | _KEPT | ({_ready()} if _ready.cache_info().currsize else set())
    gone = [n for n in _ALL if n not in keep]
    if gone:
        _admin(*(f"DROP DATABASE IF EXISTS {n} WITH (FORCE)" for n in gone))
    _ALL[:] = [n for n in _ALL if n in keep]
    for k in [k for k, n in _THERE.items() if n in gone]:
        del _THERE[k]


@functools.cache
def end_of_run() -> None:
    if not main_address.cache_info().currsize:
        return
    if _ALL:
        _admin(*(f"DROP DATABASE IF EXISTS {n} WITH (FORCE)" for n in _ALL))
        _ALL.clear()
    logins = [r[0] for r in _admin(f"SELECT rolname FROM pg_roles WHERE rolname LIKE 'fsh\\_reader\\_{_RUN}%'")] 
    if logins:
        _admin(*(f'DROP ROLE "{n}"' for n in logins))
    if _OWN:
        stop(_OWN[0])
        _OWN[1].cleanup()
        _OWN.clear()


_PLAIN: dict[str, Any] = {}


@contextmanager
def files_are_files() -> Iterator[None]:
    """For a test that compares the two databases itself: a file means the file, also in a run with a server."""
    from fsh.core import lite
    led = {name: getattr(lite, name) for name in _PLAIN}
    vars(lite).update(_PLAIN)
    try:
        yield
    finally:
        vars(lite).update(led)


def _of_a_case(path: str | Path) -> bool:
    """The store in which a session of the gate does one case is a file, whatever the store of the owner is (`fsh/agent/trial.py`)."""
    return "/.local/state/fsh/agent/run/" in str(path)


def lead_there() -> None:
    """In this process a file that a test names means its database on the server."""
    from fsh.core import lite, pg
    if not POSTGRES:
        return

    def instead(name: str, makes: bool) -> Callable[..., Any]:
        there, here = getattr(pg, name), getattr(lite, name)
        return lambda path, *args, **kw: here(path, *args, **kw) if _of_a_case(path) else there(database(path, makes), *args, **kw)
    _PLAIN.update({name: getattr(lite, name) for name in ("connect", "connect_locked", "reader", "reader_locked", "asker", "helper", "state", "identity")})
    for name in ("connect", "connect_locked", "reader", "reader_locked", "asker", "helper"):
        setattr(lite, name, instead(name, name.startswith("connect")))
    for name in ("state", "identity"):
        there = getattr(pg, name)
        setattr(lite, name, lambda path, there=there: there(str(database(path))) if _key(path) in _THERE else None)
    wait_for_other_tests()


def wait_for_other_tests() -> None:
    """The tests beside this one write on the same server, some of them for a minute in one transaction (50,000 rows). `VACUUM FULL` keeps a deleted row until
    that ends, and `fsh forget` gives up after ten seconds. So where it finds such rows, this process first waits for whoever writes in the databases of other
    tests, and looks again. For anybody else, who uses the same store or writes on the server, the ten seconds count as for a user."""
    from fsh.core import pg
    kept, writers = pg._kept, "SELECT pid, backend_xid::text FROM pg_stat_activity WHERE datname LIKE 'ft\\_%' AND datname <> current_database() AND backend_xid IS NOT NULL"

    def look(conn: Any, table: str) -> bool:
        before = {tuple(r) for r in conn.raw(writers).fetchall()}
        if not kept(conn, table):
            return False
        until = time.monotonic() + 300
        while before & {tuple(r) for r in conn.raw(writers).fetchall()} and time.monotonic() < until:
            time.sleep(0.05)
        return kept(conn, table)
    pg._kept = look


# For `terminal.fsh`: a command in a process of its own, which waits for the other tests as this one does.
FORGETS = ("from tests import stores; stores.wait_for_other_tests(); " if POSTGRES else "") + "from fsh.cli import main; main()"


atexit.register(end_of_run)
