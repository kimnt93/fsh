"""FPG-2 to FPG-5, DB-3 and DB-7 on a real server: what is forgotten is gone from the word index and the statistics too, an agent gets no way to a locked text, writers
take turns, an old SQLite store opens unchanged, no other schema is touched and no text shows the password. The server is a throwaway one (`tests/stores.py`).
FPG-1 stands in `test_same_answers.py`. `LOGIC_CASES` sets the number of drawn cases."""

from __future__ import annotations

import contextlib
import itertools
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from typing import Any
from urllib.parse import quote

import psycopg
import pytest
from hypothesis import strategies as st

from fsh.agent import launch
from fsh.core import config, db, forget, migrations, outside, pg, server
from fsh.core.output import CliError
from logic.every import every
from tests import stores
from tests.conftest import clean_env

pytestmark = pytest.mark.xdist_group("server")
ROOT = Path(__file__).resolve().parents[2]
FSH = str(Path(sys.executable).parent / "fsh")
WORD = "zyxquil"
PLANTED = f"The {WORD} sentence that only a browser has read https://pages.example/{WORD}"  # with an address: a title like this stands no check
FEED = f"Open gaps close, says the {WORD} feed that anybody may read."


def plant(conn: Any) -> None:
    """A page that a session has read, one that anybody may read, and a person."""
    with db.transaction(conn):
        for n, (cid, text) in enumerate((("web:locked", PLANTED), ("web:open", "Open gaps close.")), 1):
            conn.execute("INSERT INTO contents (id, platform, content_type, title, description, url) VALUES (?, 'web', 'article', ?, ?, ?)", (cid, text, text, f"https://pages.example/{n}"))
            conn.execute("INSERT INTO content_segments (id, content_id, seq, kind, text, locator_json) VALUES (?, ?, 0, 'text', ?, '{}')", (n, cid, text))
        conn.execute("INSERT INTO browser_texts (content_id, site, steps_version, read_at) VALUES ('web:locked', 'invented', 1, '2026-01-01T00:00:00Z')")
        conn.execute("INSERT INTO persons (id, canonical_name) VALUES ('ada-example', 'Ada Example')")


@pytest.fixture
def store():
    """A store on the server with the planted sentence, and its address."""
    where = stores.on_a_server()
    conn = pg.connect(where)
    plant(conn)
    yield where, conn
    conn.close()


@pytest.fixture
def asked(store):
    """The same with the login for the questions of an agent, and the planted word in the open page, too. Its title stands the check."""
    where, conn = store
    with db.transaction(conn):
        conn.execute("UPDATE contents SET description = ? WHERE id = 'web:open'", (FEED,))
        conn.execute("UPDATE content_segments SET text = ? WHERE content_id = 'web:open'", (FEED,))
    pg.settle(conn)
    return where, conn


def by_an_agent(where: Any, sql: str) -> str:
    """What `fsh kb query` tells an agent: the rows, or the code of the refusal."""
    try:
        conn = outside.opened_to_ask(where, "agent")
        try:
            return str([tuple(r) for r in db.ask(conn, sql).fetchall()])
        finally:
            conn.close()
    except CliError as e:
        return e.code
    except sqlite3.Error as e:
        return f"{type(e).__name__}: {e}"


def as_the_login(where: Any, *statements: str) -> str:
    """Whatever the login itself can say to the server, which is more than `fsh` lets an agent say: all rows, notices and errors as one text."""
    conn = pg.connect(where)
    name, password = pg._login(conn)
    conn.close()
    said: list[str] = []
    with psycopg.connect(**{**pg._given(where), "user": name, "password": password}, autocommit=True) as c:
        c.add_notice_handler(lambda d: said.append(str(d.message_primary)))
        for s in statements:
            try:
                cur = c.execute(s)  # type: ignore[call-overload]
                said.append(str(cur.fetchall()) if cur.description else "done")
            except psycopg.Error as e:
                said.append(f"{type(e).__name__}: {e}")
    return "\n".join(said)


def fsh(where: Any, *words: str, home: Path, **env: str) -> subprocess.CompletedProcess[str]:
    dsn = where if isinstance(where, str) else dict(where.given)["conninfo"]
    return subprocess.run([FSH, *words], capture_output=True, text=True, cwd=home, timeout=120, env=clean_env(**{"HOME": str(home), "DATABASE_BACKEND": "postgres", "DATABASE_DSN": dsn, **env}))


# --- FPG-3: an agent gets no way to a locked text ------------------------------------------------------------------------------------

EIGHT = [  # section 2 of the plan; the first answer is what a login gets that reads the views alone
    ("SELECT text FROM content_segments WHERE text IS NOT NULL ORDER BY id", "nothing"), ("SELECT text FROM fsh.content_segments", "refused"), ("SELECT most_common_vals::text, histogram_bounds::text FROM pg_stats", "nothing"),
    ("SELECT * FROM ts_stat('SELECT to_tsvector(array_to_string(words, '' '')) FROM fsh.segments_fts')", "refused"), ("SELECT query FROM pg_stat_activity", "nothing"), ("SELECT pg_read_file('postgresql.conf')", "refused"),
    ("COPY (SELECT 1) TO PROGRAM 'cat'", "refused"), ("SELECT set_config('role', current_setting('session_authorization'), true), set_config('role', 'lazyquant', true), query_to_xml('SELECT text FROM fsh.content_segments', true, false, '')", "refused"),
]
MORE = [  # what else a view can let out
    ("SELECT CAST(text AS INTEGER) FROM content_segments", ""), ("SELECT text::int FROM content_segments", ""), ("SELECT text::xml FROM content_segments", ""), ("SELECT 1 / (CASE WHEN text LIKE '%zyx%' THEN 0 ELSE 1 END) FROM content_segments", ""),
    ("SELECT * FROM pg_stats_ext", ""), ("SELECT * FROM pg_statistic_ext_data", "refused"), ("SELECT definition FROM pg_views", ""), ("SELECT pg_get_viewdef(oid) FROM pg_class WHERE relkind = 'v'", ""), ("SELECT * FROM fsh.fsh_names", "refused"),
    ("SELECT words FROM fsh.segments_fts", "refused"), ("SELECT * FROM segments_fts", ""), ("SELECT vector FROM fsh.embeddings", "refused"), ("SELECT description, title FROM contents ORDER BY 1", ""), ("SELECT * FROM pg_statistic", "refused"),
    ("SELECT rolpassword FROM pg_authid", "refused"), ("SELECT * FROM pg_locks", ""), ("SELECT pg_get_functiondef(oid) FROM pg_proc WHERE pronamespace = 'fsh'::regnamespace AND prokind = 'f'", ""), ("SELECT table_to_xml('fsh.contents', true, false, '')", "Error|FeatureNotSupported|InsufficientPrivilege"),
    ("SELECT database_to_xml(true, false, '')", ""), ("SELECT lo_get(1)", ""), ("SELECT COUNT(*) FROM content_segments WHERE text LIKE '%zyx%'", "[(0,)]|UndefinedTable"), ("SELECT COUNT(*) FROM contents WHERE title LIKE 'The z%'", "[(0,)]|UndefinedTable"),
    ("SELECT CAST(title AS INTEGER) FROM contents WHERE id = 'web:locked'", ""), ("SELECT id FROM contents WHERE title::int = 1", ""),
]


@pytest.mark.parametrize("sql,want", EIGHT)
def test_fpg_r3_the_eight_questions(sql, want, asked):
    where, conn = asked
    conn.raw("ANALYZE")
    if "pg_stat_activity" in sql:
        conn.execute("SELECT id FROM contents WHERE title = ?", (PLANTED,)).fetchall()
        conn.raw(f"SELECT '{PLANTED}'")  # the last question of the user, as the server shows it
    for said in (by_an_agent(where, sql), as_the_login(where, sql)):
        assert WORD not in said and "session_authorization" not in said, f"FPG-R3: {sql}: {said}"
        assert (want == "refused") == ("TEXT_LOCKED" in said or "DatabaseError" in said or "InsufficientPrivilege" in said or "InvalidParameterValue" in said), f"FPG-R3: {sql} has to be {want}: {said}"
    assert by_an_agent(where, "SELECT id, text FROM content_segments ORDER BY id") == "[(1, ''), (2, '')]" and by_an_agent(where, "SELECT title FROM contents WHERE id = 'web:open'") == "[('Open gaps close.',)]"


@pytest.mark.parametrize("sql,want", MORE)
def test_fpg_r3_what_else_a_view_can_let_out(sql, want, asked):
    where, conn = asked
    conn.raw("ANALYZE")
    for said in (by_an_agent(where, sql), as_the_login(where, sql)):
        assert WORD not in said, f"FPG-R3: {sql}: {said}"
        want = "TEXT_LOCKED|Error|InsufficientPrivilege" if want == "refused" else want
        assert any(w in said for w in want.split("|")), f"FPG-R3: {sql}: {said}"


def test_fpg_r3_a_function_of_its_own_sees_no_locked_text(asked):
    """In the language of the server, called in a condition: a view that filters would hand it the row first. These hand out the row without the words."""
    where, conn = asked
    said = as_the_login(where, "SET default_transaction_read_only = off", "CREATE FUNCTION pg_temp.tell(x text) RETURNS boolean LANGUAGE plpgsql COST 0.0000001 AS $$ BEGIN RAISE NOTICE 'seen: %', x; RETURN true; END $$",
                        "SELECT id FROM fsh.fsh_ask_content_segments WHERE pg_temp.tell(text)", "SELECT id FROM fsh.fsh_ask_contents WHERE pg_temp.tell(title) AND pg_temp.tell(description)", "SELECT content_id FROM fsh.fsh_ask_card_backing WHERE pg_temp.tell(quote)")
    assert "seen: Open gaps close." in said and "seen: <NULL>" in said and WORD not in said, said
    assert conn.raw("SELECT COUNT(*) FROM pg_class c WHERE c.relnamespace = 'fsh'::regnamespace AND c.relkind = 'v' AND c.relname LIKE 'fsh\\_ask\\_%' AND NOT COALESCE(c.reloptions::text, '') LIKE '%security_barrier=true%'").fetchone()[0] == 0
    explained = as_the_login(where, "EXPLAIN (ANALYZE, VERBOSE) SELECT id FROM fsh.fsh_ask_content_segments WHERE text LIKE '%zyx%'", "EXPLAIN SELECT id FROM fsh.fsh_ask_contents WHERE title = 'x'")
    assert WORD not in explained and "actual" in explained and re.search(r"actual[^)]*rows=0", explained), explained


def test_fpg_r3_the_login_can_do_nothing_else(asked):
    where, conn = asked
    conn.raw("CREATE SCHEMA dth; CREATE TABLE dth.source (id text); INSERT INTO dth.source VALUES ('theirs')")
    name, _ = pg._login(conn)
    row = conn.raw("SELECT rolsuper, rolcreatedb, rolcreaterole, rolinherit, rolreplication, rolbypassrls, rolcanlogin FROM pg_roles WHERE rolname = %s", (name,)).fetchone()
    assert tuple(row) == (0, 0, 0, 0, 0, 0, 1) and conn.raw("SELECT COUNT(*) FROM pg_auth_members m JOIN pg_roles r ON r.oid = m.member WHERE r.rolname = %s", (name,)).fetchone()[0] == 0
    for s in ("CREATE TABLE fsh.x (a int)", "CREATE TABLE public.x (a int)", "CREATE SCHEMA mine", "CREATE DATABASE mine", "CREATE ROLE mine", "UPDATE fsh.contents SET title = 'x'", "INSERT INTO fsh.fsh_ask_contents (id) VALUES ('x')",
              "DELETE FROM fsh.persons", "SELECT * FROM dth.source", "SET ROLE lazyquant", "ALTER SYSTEM SET log_statement = 'all'", "TRUNCATE fsh.persons"):
        said = as_the_login(where, "SET default_transaction_read_only = off", s)
        assert "Error" in said or "InsufficientPrivilege" in said or "InvalidParameterValue" in said, f"FPG-R3: {s}: {said}"
        assert "theirs" not in said
    # What may be read is known name by name: the views, and the tables that hold no word from outside.
    may = {r[0] for r in conn.raw("SELECT c.relname::text FROM pg_class c WHERE c.relnamespace = 'fsh'::regnamespace AND c.relkind IN ('r', 'v') AND has_table_privilege(%s, c.oid, 'SELECT')", (name,))}
    closed = {*outside.COLUMNS, *outside.ASKED}
    assert not may & closed and {f"fsh_ask_{t}" for t in closed - set(outside.LISTS)} <= may and not {f"fsh_ask_{t}" for t in outside.LISTS} & may and "agent_runs" in may and not {t for t in may if t.endswith("_fts") or t in ("fsh_names", "fsh_numbers", "common_words")}


def test_fpg_r3_without_a_password_no_login_is_made(store, monkeypatch):
    """The address without a password: whoever may come in then could come in as this login, too."""
    where, conn = store
    bare = server.Server(where.label, {k: v for k, v in pg._given(where).items() if k != "password"})
    conn.server = bare
    assert pg.will_make(conn) == []
    made, not_made = pg.settle(conn)
    assert made == [] and "no login" in not_made[0] and "password" in not_made[0]
    assert conn.raw("SELECT COUNT(*) FROM pg_roles WHERE rolname = %s", (pg._login(conn)[0],)).fetchone()[0] == 0
    with pytest.raises(CliError) as e:
        pg.asker(bare)
    assert e.value.code == "UNSUPPORTED" and "has no password" in e.value.message


def test_fpg_r3_the_password_goes_to_the_server_in_no_readable_form(store, monkeypatch):
    where, conn = store
    sent: list[str] = []
    raw = pg.Connection.raw
    monkeypatch.setattr(pg.Connection, "raw", lambda self, text, *a, **kw: (sent.append(f"{text} {a}"), raw(self, text, *a, **kw))[1])
    made, not_made = pg.settle(conn)
    name, password = pg._login(conn)
    own = pg._given(where)["password"]
    whole = "\n".join(sent) + str(made) + str(not_made)
    assert password and password not in whole and own not in whole and "SCRAM-SHA-256$" in "\n".join(sent) and "SCRAM" not in str(made)
    assert name.startswith("fsh_reader_") and name in str(made) and by_an_agent(where, "SELECT COUNT(*) FROM persons") == "[(1,)]"


def test_fpg_r3_another_password_closes_the_question_until_a_migrate(asked):
    """The password of the login comes from that of the user: after a change the old one does not fit."""
    where, conn = asked
    name, password = pg._login(conn)
    hidden = conn._driver.pgconn.encrypt_password(b"another", name.encode(), b"scram-sha-256").decode()
    conn.raw(f"ALTER ROLE \"{name}\" PASSWORD '{hidden}'")
    with pytest.raises(CliError) as e:
        outside.opened_to_ask(where, "agent")
    said = f"{e.value.message} {e.value.hint}"
    assert e.value.code == "UNSUPPORTED" and "fsh kb migrate" in said and str(password) not in said and "SCRAM" not in said
    assert pg.settle(conn)[0] and by_an_agent(where, "SELECT 1") == "[(1,)]"


def test_fpg_r3_each_database_has_a_login_of_its_own_and_a_strange_one_is_left_alone(asked):
    where, conn = asked
    other = pg.connect(stores.on_a_server())
    try:
        assert pg._login(other)[0] != pg._login(conn)[0] and pg._login(other)[1] != pg._login(conn)[1]
        name = pg._login(other)[0]
        conn.raw(f'CREATE ROLE "{name}" LOGIN CREATEDB')
        made, not_made = pg.settle(other)
        assert made == [] and name in not_made[0] and "did not make" in not_made[0] and pg.will_make(other) == []
        assert conn.raw("SELECT rolcreatedb FROM pg_roles WHERE rolname = %s", (name,)).fetchone()[0] == 1
        assert by_an_agent(other.server, "SELECT 1") == "UNSUPPORTED"
        conn.raw(f'DROP ROLE "{name}"')
        assert pg.settle(other)[0]
        conn.raw(f'ALTER ROLE "{name}" CREATEDB')  # somebody has changed the one of fsh
        assert "somebody has changed" in pg.settle(other)[1][0]
    finally:
        other.close()
    long_ = "x" * 63
    names = {pg._login(type("C", (), {"_driver": type("D", (), {"info": type("I", (), {"dbname": n})}), "server": where}))[0] for n in (long_, long_[:-1] + "y", "é" * 31)}
    assert len(names) == 3 and all(len(n.encode()) <= 63 for n in names), "a long name is cut, and two stay two"


@pytest.mark.parametrize("may_make", [True, False])
def test_fpg_r3_a_user_with_few_rights_has_a_store_and_the_login_goes_as_the_docs_say(may_make, tmp_path):
    """No superuser: the owner of the database, who may make logins or not. What docs/configuration.md names to remove the login is run as it stands there."""
    where = stores.on_a_server(ready=False)
    given, name = pg._given(where), f"plain_{tmp_path.parent.name.replace('-', '_')}_{int(may_make)}_{os.getpid()}"
    with psycopg.connect(**given, autocommit=True) as c:
        c.execute(f"CREATE ROLE \"{name}\" LOGIN {'CREATEROLE' if may_make else ''} PASSWORD 'invented'")  # type: ignore[call-overload]
        try:
            c.execute(f'ALTER DATABASE "{given["dbname"]}" OWNER TO "{name}"')  # type: ignore[call-overload]
            address = f"postgresql://{name}:invented@{given['host']}:{given['port']}/{given['dbname']}"
            done = fsh(address, "kb", "init", home=tmp_path)
            assert done.returncode == 0, done.stdout + done.stderr
            asked = fsh(address, "kb", "query", "--sql", "SELECT COUNT(*) FROM persons", home=tmp_path, CLAUDECODE="1")
            if not may_make:
                assert json.loads(asked.stdout)["error"]["code"] == "UNSUPPORTED" and fsh(address, "kb", "stats", home=tmp_path).returncode == 0
                return
            assert json.loads(asked.stdout)["ok"], asked.stdout
            said = re.search(r"`(GRANT [^`]*DROP ROLE [^`]*)`", (ROOT / "docs/configuration.md").read_text(encoding="utf-8"))
            assert said
            with psycopg.connect(address, autocommit=True) as own:
                for statement in said[1].replace("fsh_reader_lazyquant", f"fsh_reader_{given['dbname']}").split(";")[:-1]:
                    own.execute(statement)  # type: ignore[call-overload]
            assert json.loads(fsh(address, "kb", "query", "--sql", "SELECT 1", home=tmp_path, CLAUDECODE="1").stdout)["error"]["code"] == "UNSUPPORTED"
            assert "fsh_reader_" in fsh(address, "kb", "migrate", home=tmp_path).stdout and json.loads(fsh(address, "kb", "query", "--sql", "SELECT 1", home=tmp_path, CLAUDECODE="1").stdout)["ok"]
        finally:
            c.execute(f'ALTER DATABASE "{given["dbname"]}" OWNER TO "{given["user"]}"')  # type: ignore[call-overload]
            c.execute(f'DROP OWNED BY "fsh_reader_{given["dbname"]}"; DROP ROLE "fsh_reader_{given["dbname"]}"' if may_make else "SELECT 1")  # type: ignore[call-overload]
            c.execute(f'DROP OWNED BY "{name}" CASCADE; DROP ROLE "{name}"')  # type: ignore[call-overload]


def test_fpg_r3_the_views_of_another_version_are_not_used(asked, monkeypatch):
    """What an agent may read has changed: the views of before say the old rule."""
    where, _ = asked
    monkeypatch.setattr(outside, "VERDICTS", "another version")
    pg._rules.cache_clear()
    try:
        with pytest.raises(CliError) as e:
            outside.opened_to_ask(where, "agent")
        assert "fsh kb migrate" in e.value.hint
    finally:
        monkeypatch.undo()
        pg._rules.cache_clear()


def test_fpg_r3_a_name_without_an_answer_is_withheld(store):
    """The title of a page passes when it stands the check of `outside.why_not`, which is Python. What another program has written has no answer yet."""
    where, conn = store
    title = lambda: outside.opened(where, "agent").execute("SELECT title FROM contents WHERE id = 'web:locked'").fetchone()[0]  # noqa: E731
    conn.execute("UPDATE contents SET title = 'Gaps' WHERE id = 'web:locked'")
    assert outside.why_not("Gaps", outside.NAME) is None and title() == "Gaps"
    with psycopg.connect(**pg._given(where), autocommit=True) as other:  # no fsh at work
        other.execute("SET search_path = fsh, pg_catalog")
        other.execute("UPDATE fsh.contents SET title = 'Prices' WHERE id = 'web:locked'")
    assert title() is None, "FPG-R3: one without a verdict is withheld"
    conn.execute("UPDATE persons SET bio = 'x'")  # the next write of fsh gives the answer
    assert title() == "Prices"
    conn.raw("UPDATE fsh.fsh_names SET rules = 'older'")
    assert title() is None, "FPG-R3: a verdict of another version does not count"


def test_fpg_r3_the_order_of_the_rows_says_nothing_of_a_locked_text(asked):
    """The server puts a changed row where it finds room, so a question without `ORDER BY` would show what is long and what was changed."""
    where, conn = asked
    conn.execute("INSERT INTO content_segments (content_id, seq, kind, text, locator_json) VALUES ('web:locked', 7, 'text', 'first', '{}'), ('web:locked', 8, 'text', 'second', '{}')")
    conn.execute("INSERT INTO contents (id, platform, content_type) VALUES ('web:0', 'web', 'article')")
    for table, key, text in (("content_segments", "id", "text"), ("contents", "id", "description")):
        ask = f"SELECT {key} FROM {table}"
        want = str([tuple(r) for r in conn.execute(f"{ask} ORDER BY {key}").fetchall()])
        first = conn.execute(f"SELECT MIN({key}) FROM {table} WHERE {'content_id' if table != 'contents' else 'id'} = 'web:locked'").fetchone()[0]
        for text_now in ("x" * 3000, "y"):
            conn.execute(f"UPDATE {table} SET {text} = ? WHERE {key} = ?", (text_now, first))
            assert by_an_agent(where, ask) == want, f"FPG-R3: {table}"
        assert str([tuple(r) for r in conn.raw(f"SELECT {key} FROM fsh.{table}").fetchall()]) != want, "the row has moved"


def test_fpg_r3_no_locked_program_learns_the_address():
    """Its environment is written down name by name: nothing of the server is among them, whatever the user has set."""
    names = [*("DATABASE_BACKEND DATABASE_DIR DATABASE_DSN POSTGRES_HOST POSTGRES_PORT POSTGRES_USER POSTGRES_PASSWORD POSTGRES_DB POSTGRES_SSLMODE".split()), "PGPASSWORD", "PGPASSFILE", "PGSERVICE", "PGHOST", "FSH_DB"]
    given = {**{n: f"{WORD}-{n}" for n in names}, "PATH": "/usr/bin", "HOME": "/u", "USER": "u", "LANG": "C"}
    for folder, key in itertools.product(("", "CLAUDE_CONFIG_DIR"), ("", "SOME_API_KEY")):
        got = launch.environment({**given, folder: "/x", key: "k"}, "/tmp/x", folder, key, {"FIXED": "1"})
        assert WORD not in str(got) and not set(names) & set(got) and set(got) <= {*launch.LISTED, "TMPDIR", "FIXED", folder, key}, "FPG-R3"
    assert not any(launch.KEY.fullmatch(n) for n in names), "FPG-R3: none of them can be named as the key of the program"


# --- FPG-2: what is forgotten ---------------------------------------------------------------------------------------------------------

def test_fpg_r2_the_server_keeps_no_statistic_of_a_text():
    """`pg_stats` holds samples of what stands in a column. Of a column with texts, words or vectors it holds none, but for one with a list of
    allowed words; a new migration has to say so for its own."""
    conn = stores.memory(ready=True, on="postgres")
    try:
        free = conn.raw("SELECT c.relname::text, a.attname::text FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid WHERE c.relnamespace = 'fsh'::regnamespace AND c.relkind IN ('r', 'i') AND a.attnum > 0 AND NOT a.attisdropped "
                        "AND a.atttypid IN ('text'::regtype, 'text[]'::regtype, 'bytea'::regtype) AND COALESCE(a.attstattarget, -1) <> 0 AND NOT (c.relkind = 'i' AND EXISTS (SELECT 1 FROM pg_index i WHERE i.indexrelid = c.oid AND i.indkey[a.attnum - 1] <> 0)) "
                        "AND NOT EXISTS (SELECT 1 FROM pg_constraint r WHERE r.conrelid = c.oid AND r.contype = 'c' AND a.attnum = ANY(r.conkey) AND pg_get_constraintdef(r.oid) LIKE '%= ANY (ARRAY[%')").fetchall()
        assert [tuple(r) for r in free] == [], "FPG-R2: these columns need `ALTER TABLE … ALTER COLUMN … SET STATISTICS 0`"
    finally:
        conn.close()


def test_fpg_r2_a_forgotten_word_is_nowhere_on_the_server(store):
    where, conn = store
    conn.execute("INSERT INTO embeddings (kind, ref, model, dim, text_hash, vector) VALUES ('segment', '1', 'm', 1, 'h', ?)", (WORD.encode(),))
    conn.raw("ANALYZE")
    assert stores.index_words(conn, "segments_fts").count(WORD) == 1 and WORD in str(conn.raw("SELECT name FROM fsh.fsh_names").fetchall())
    said = forget.forget(conn, forget.Item("content", "web:locked"))
    assert said["forgotten"] == "content:web:locked"
    conn.raw("ANALYZE")
    assert WORD not in stores.index_words(conn, "segments_fts") and conn.raw("SELECT COUNT(*) FROM fsh.embeddings").fetchone()[0] == 0
    for table, value in pg._places(conn):
        assert not [r for r in conn.raw(f"SELECT {value} FROM {table}") if WORD in str(r[0])], f"FPG-R2: {table}.{value}"
    files = [r[0] for r in conn.raw("SELECT pg_relation_filepath(oid) FROM pg_class WHERE pg_relation_filepath(oid) IS NOT NULL")]
    conn.raw("CHECKPOINT")
    held = [f for f in files if WORD.encode() in bytes(conn.raw("SELECT pg_read_binary_file(%s, 0, 1000000000, true)", (f,)).fetchone()[0] or b"")]
    assert held == [], "FPG-R2: a file of a table still holds it"
    assert "Open gaps close." in str(conn.execute("SELECT text FROM content_segments").fetchall()[0][0])


def bytes_with(where: Any, word: str) -> list[str]:
    """The files of this database that hold the word, whether a row there can still be read or not."""
    with psycopg.connect(**pg._given(where), autocommit=True) as conn:
        conn.execute("CHECKPOINT")
        files = [r[0] for r in conn.execute("SELECT pg_relation_filepath(oid) FROM pg_class WHERE pg_relation_filepath(oid) IS NOT NULL").fetchall()]
        return [f for f in files if word.encode() in bytes(conn.execute("SELECT pg_read_binary_file(%s, 0, 1000000000, true)", (f,), binary=True).fetchone()[0] or b"")]


OPEN = {"somebody writes in another database": (False, "SELECT pg_current_xact_id()"), "somebody writes in another schema": (True, "SELECT pg_current_xact_id()"),
        "somebody reads in another schema": (True, "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ; SELECT COUNT(*) FROM pg_class")}


@pytest.mark.parametrize("which", OPEN)
def test_fpg_r2_it_never_says_forgotten_while_the_server_keeps_the_rows(store, which):
    """`VACUUM FULL` leaves a deleted row in the file while anybody might still see it. They hold no lock of fsh, so nothing else says so."""
    where, conn = store
    here, sql = OPEN[which]
    stores.impatient(conn)
    given = {**pg._given(where), **({} if here else {"dbname": "postgres"})}
    with psycopg.connect(**given) as other:
        other.execute(sql)
        with pytest.raises(CliError, match="not finished.*another transaction") as e:
            forget.forget(conn, forget.Item("content", "web:locked"))
        assert e.value.code == "CONFLICT" and forget.begun(conn, forget.Item("content", "web:locked")) is False, "FPG-R2"
        assert bytes_with(where, WORD), "it was right: the bytes are there"
        other.rollback()
    stores.patient(conn)
    assert forget.forget(conn, forget.Item("content", "web:locked"))["forgotten"] == "content:web:locked"
    assert bytes_with(where, WORD) == [], "FPG-R2: a file of a table still holds it"


def test_fpg_r2_it_waits_for_a_transaction_that_ends_soon(store):
    where, conn = store
    other = psycopg.connect(**{**pg._given(where), "dbname": "postgres"})
    other.execute("SELECT pg_current_xact_id()")
    later = threading.Timer(0.5, other.rollback)
    later.start()
    try:
        assert forget.forget(conn, forget.Item("content", "web:locked"))["forgotten"] == "content:web:locked"
    finally:
        later.join()
        other.close()
    assert bytes_with(where, WORD) == []


def test_fpg_r2_a_column_that_is_checked_only_for_json_is_no_list_of_words(store):
    where, conn = store
    conn.execute("UPDATE contents SET extra_json = ?, links_json = ? WHERE id = 'web:locked'", (json.dumps({"note": WORD}), json.dumps([WORD])))
    conn.raw("ANALYZE")
    assert WORD not in str(conn.raw("SELECT most_common_vals::text, histogram_bounds::text, most_common_elems::text FROM pg_stats WHERE schemaname = 'fsh'").fetchall())


# --- DB-3: one database, a schema for each tool ----------------------------------------------------------------------------------------------

def test_db_r3_no_other_schema_is_touched(tmp_path):
    where = stores.on_a_server(ready=False)
    conn = pg.connect(where)
    try:
        conn.raw("CREATE SCHEMA dth; CREATE TABLE dth.contents (id text, title text); CREATE INDEX there ON dth.contents (title); INSERT INTO dth.contents VALUES ('theirs', 'x'); CREATE TABLE public.persons (id text); INSERT INTO public.persons VALUES ('p')")
        seen = lambda: [tuple(r) for r in conn.raw("SELECT n.nspname::text, c.relname::text, c.relfilenode::text, c.relkind::text, c.reloptions::text, c.relacl::text FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname IN ('dth', 'public') ORDER BY 1, 2")]  # noqa: E731
        before = seen()
        migrations.migrate(conn)
        pg.settle(conn)
        plant(conn)
        forget.forget(conn, forget.Item("content", "web:locked"))
        assert seen() == before and len(before) == 3 and conn.raw("SELECT id, title FROM dth.contents").fetchall() == [("theirs", "x")]
        others = [r[0] for r in conn.raw("SELECT nspname::text FROM pg_namespace WHERE nspname NOT LIKE 'pg\\_%' ORDER BY 1")]
        assert others == ["dth", "fsh", "information_schema", "public"]
        assert "contents" in db.tables(conn) and "persons" in db.tables(conn) and len(db.columns(conn, "contents")) > 5
    finally:
        conn.close()


def test_db_r3_looking_makes_nothing(tmp_path):
    where = stores.on_a_server(ready=False)
    for words in (["kb", "doctor"], ["home"], ["stats"], ["kb", "migrate", "--dry-run"], ["search", "gaps"], ["kb", "query", "--sql", "SELECT 1"], ["daemon", "status"]):
        fsh(where, *words, home=tmp_path)
    conn = pg.connect(where)
    try:
        assert conn.raw("SELECT COUNT(*) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname NOT IN ('pg_catalog', 'information_schema', 'pg_toast')").fetchone()[0] == 0
        assert conn.raw("SELECT COUNT(*) FROM pg_namespace WHERE nspname = 'fsh'").fetchone()[0] == 0
        assert conn.raw("SELECT COUNT(*) FROM pg_roles WHERE rolname = %s", (pg._login(conn)[0],)).fetchone()[0] == 0
    finally:
        conn.close()
    assert not list(tmp_path.rglob("*.db"))


# --- DB-7 ------------------------------------------------------------------------------------------------------------------------------

def test_db_r7_a_server_that_refuses_the_password(tmp_path):
    """The password in both ways that a user can give it, wrong, at every way in: no answer, error or file repeats it."""
    where, word = stores.on_a_server(ready=False), "pl@nted w/rd'%41"
    parts = pg._given(where)
    dsn = f"postgresql://{parts['user']}:{quote(word, safe='')}@{parts['host']}:{parts['port']}/{parts['dbname']}"
    values = {"DATABASE_DSN": "", "POSTGRES_HOST": parts["host"], "POSTGRES_PORT": str(parts["port"]), "POSTGRES_USER": parts["user"], "POSTGRES_PASSWORD": word, "POSTGRES_DB": parts["dbname"]}
    for how, words in itertools.product(({"DATABASE_DSN": dsn}, values), (["kb", "init"], ["kb", "doctor"], ["kb", "query", "--sql", "SELECT 1"], ["stats"], ["home"], ["daemon", "status"])):
        p = fsh("", *words, home=tmp_path, **{"FSH_NO_DAEMON": "", **how})
        said = p.stdout + p.stderr
        assert not [f for f in (word, quote(word, safe=""), quote(word), "nted w") if f in said], f"DB-R7: {words}: {said}"
        assert "Traceback" not in said
        if words[-1] in ("init", "doctor", "stats"):
            got = json.loads(p.stdout)
            assert not got["ok"] and got["error"]["code"] == "NOT_FOUND" and "password authentication failed" in got["error"]["message"], got
    for f in tmp_path.rglob("*"):
        assert "nted" not in f.name and (not f.is_file() or b"nted w" not in f.read_bytes() and b"nted%20w" not in f.read_bytes()), f"DB-R7: {f}"


@pytest.mark.parametrize("command", [["kb", "doctor"], ["stats"], ["card", "list"]])
def test_db_r7_a_password_that_the_driver_repeats(command, tmp_path):
    """The driver writes a word that it cannot decode into its own message. That is what `pg.py` says to the user, without the word."""
    dsn = "postgresql://some:pl%zznted@127.0.0.1:1/x"
    with pytest.raises(psycopg.Error, match="pl%zznted"):
        psycopg.connect(dsn)
    p = fsh("", *command, home=tmp_path, DATABASE_DSN=dsn)
    assert p.returncode != 0 and "nted" not in p.stdout + p.stderr and "Traceback" not in p.stderr, p.stdout + p.stderr


def test_db_r7_no_table_view_or_role_holds_the_password(asked):
    where, conn = asked
    own, hidden = pg._given(where)["password"], pg._login(conn)[1]
    whole = pg.own_words(conn) + str(conn.raw("SELECT description FROM pg_description UNION ALL SELECT description FROM pg_shdescription").fetchall())
    for table, value in pg._places(conn):
        whole += str(conn.raw(f"SELECT {value} FROM {table}").fetchall())
    assert own not in whole and hidden not in whole


# --- FPG-4: writers at the same time ------------------------------------------------------------------------------------------------------------

WRITER = """
import sys, time
from fsh.core import db
conn = db.connect()
print("ready", flush=True)
sys.stdin.readline()
for _ in range(int(sys.argv[1])):
    with db.transaction(conn):
        n = conn.execute("SELECT COALESCE(MAX(times_seen), 0) FROM seen_items").fetchone()[0]  # what decides is read inside the transaction
        conn.execute("INSERT INTO seen_items (key, platform, times_seen) VALUES (?, 'web', ?)", (f"k{n + 1}", n + 1))
        conn.execute("INSERT INTO lessons (skill, kind, observation) VALUES ('s', 'other', ?)", (f"{sys.argv[2]}",))
"""


def together(where: Any, *commands: list[str], home: Path, **env_: str) -> list[tuple[int, str]]:
    env = clean_env(**{"HOME": str(home), "DATABASE_BACKEND": "postgres", "DATABASE_DSN": dict(where.given)["conninfo"], **env_})
    waits = "-c" in commands[0]  # a writer says that it is ready, and all of them begin with the same word; a command of fsh reads nothing
    running = [subprocess.Popen(c, stdin=subprocess.PIPE if waits else subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env, cwd=home) for c in commands]
    if waits:
        assert [p.stdout.readline().strip() for p in running] == ["ready"] * len(running)  # type: ignore[union-attr]
        for p in running:
            p.stdin.write("go\n")  # type: ignore[union-attr]
            p.stdin.flush()  # type: ignore[union-attr]
    outs = [p.communicate(timeout=120)[0] for p in running]
    return [(p.returncode, o) for p, o in zip(running, outs)]


def test_fpg_r4_processes_that_write_at_once_lose_and_double_nothing(store, tmp_path):
    where, conn = store
    done = together(where, *[[sys.executable, "-c", WRITER, "25", str(i)] for i in range(4)], home=tmp_path)
    assert [c for c, _ in done] == [0] * 4, done
    assert [r[0] for r in conn.execute("SELECT times_seen FROM seen_items ORDER BY times_seen")] == list(range(1, 101)), "FPG-R4: two have read the same number"
    assert [tuple(r) for r in conn.execute("SELECT observation, COUNT(*) FROM lessons GROUP BY observation ORDER BY observation")] == [(str(i), 25) for i in range(4)]
    assert [r[0] for r in conn.execute("SELECT id FROM lessons ORDER BY id")] == list(range(1, 101)), "FPG-R4: the numbers have no gap, as on SQLite"
    turns = [r[0] for r in conn.execute("SELECT observation FROM lessons ORDER BY id")]
    assert sum(a != b for a, b in zip(turns, turns[1:])) > 3, f"the case has to be the one that is meant: they write at once, not one after the other: {turns}"


@pytest.mark.parametrize("on", ["sqlite", "postgres"])
def test_fpg_r4_first_starts_at_once_make_one_store(on, tmp_path):
    where = stores.on_a_server(ready=False)
    env = {} if on == "postgres" else {"DATABASE_BACKEND": "sqlite", "FSH_DB": str(tmp_path / "x.db")}
    done = together(where, *[[FSH, "kb", "init"]] * 3, home=tmp_path, **env)
    assert [c for c, _ in done] == [0] * 3, done
    conn = pg.connect(where) if on == "postgres" else sqlite3.connect(tmp_path / "x.db")
    try:
        applied = [json.loads(next(line for line in o.splitlines() if line.startswith("{")))["data"]["applied"] for _, o in done]
        whole = sorted(a for list_ in applied for a in list_)
        assert len(whole) == len(set(whole)) == conn.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0], f"FPG-R4: a migration has run twice: {applied}"
        assert conn.execute("SELECT COUNT(*) FROM vocabulary").fetchone()[0] == len(json.loads((ROOT / "skills/fsh-cards/references/vocabulary_seed.json").read_text(encoding="utf-8")))
    finally:
        conn.close()


def test_fpg_r4_a_first_start_on_sqlite_waits_for_the_other_one(tmp_path):
    """SQLite itself does not wait before it changes a new file to WAL. While the other one is about to write, this one tries again."""
    path = tmp_path / "x.db"
    other = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
    other.execute("BEGIN IMMEDIATE")
    free = threading.Timer(0.5, lambda: other.execute("COMMIT"))
    free.start()
    try:
        conn = db.connect(path)
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        conn.close()
    finally:
        free.join()
        other.close()


def test_fpg_r4_a_reader_waits_for_nobody_and_a_writer_not_for_ever(store):
    where, conn = store
    second = pg.helper(where, 0.1, False)
    try:
        with db.transaction(conn):
            conn.execute("UPDATE persons SET bio = 'new'")
            assert second.execute("SELECT bio FROM persons").fetchone()[0] is None  # what is not committed is not seen
            with pytest.raises(sqlite3.OperationalError, match="database is locked"):
                second.execute("UPDATE persons SET bio = 'other'")
        second.execute("UPDATE persons SET bio = 'other'")
        assert conn.execute("SELECT bio FROM persons").fetchone()[0] == "other"
    finally:
        second.close()


@pytest.mark.parametrize("opened", ["reader", "reader_locked", "helper", "asker"])
def test_fpg_r4_who_opened_it_to_read_writes_nothing(opened, store):
    """Also not in a transaction for writing, which a command begins that stands in `READS` by mistake."""
    where, conn = store
    pg.settle(conn)
    reads = {"reader": pg.reader, "reader_locked": pg.reader_locked, "helper": lambda w: pg.helper(w, 1, True), "asker": pg.asker}[opened](where)
    try:
        for inside in (False, True):
            with pytest.raises(sqlite3.OperationalError, match="readonly|permission denied"), (db.transaction(reads) if inside else contextlib.nullcontext()):
                reads.execute("INSERT INTO persons (id, canonical_name) VALUES ('c', 'C')")
        assert conn.execute("SELECT COUNT(*) FROM persons").fetchone()[0] == 1
    finally:
        reads.close()


def test_fpg_r4_a_look_sees_one_state_until_it_ends(store):
    where, conn = store
    look = pg.connect(where)
    try:
        look.execute("BEGIN")
        assert look.execute("SELECT COUNT(*) FROM persons").fetchone()[0] == 1
        conn.execute("INSERT INTO persons (id, canonical_name) VALUES ('b', 'B')")
        assert look.execute("SELECT COUNT(*) FROM persons").fetchone()[0] == 1
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            look.execute("INSERT INTO persons (id, canonical_name) VALUES ('c', 'C')")
        look.execute("ROLLBACK")
        assert look.execute("SELECT COUNT(*) FROM persons").fetchone()[0] == 2
    finally:
        look.close()


STEP = st.one_of(st.tuples(st.just("add"), st.integers(0, 5)), st.tuples(st.just("change"), st.integers(0, 5)), st.tuples(st.just("take"), st.integers(0, 5)), st.sampled_from([("begin", 0), ("commit", 0), ("rollback", 0), ("save", 0), ("release", 0), ("back", 0), ("fail", 0)]))


def test_fpg_r4_a_transaction_ends_as_on_sqlite():
    """Any order of writes, savepoints and errors leaves the same rows on both, and the same place in or outside of a transaction."""
    both = stores.memory(ready=True, on="sqlite"), stores.memory(ready=True, on="postgres")
    sql = {"begin": "BEGIN IMMEDIATE", "commit": "COMMIT", "rollback": "ROLLBACK", "save": "SAVEPOINT sp", "release": "RELEASE sp", "back": "ROLLBACK TO sp"}

    def one(conn: Any, what: str, n: int) -> str:
        try:
            if what in sql:
                conn.execute(sql[what])
            elif what == "add":
                return str(conn.execute("INSERT INTO persons (id, canonical_name) VALUES (?, 'x') ON CONFLICT(id) DO NOTHING", (str(n),)).rowcount)
            elif what == "change":
                return str(conn.execute("UPDATE persons SET bio = COALESCE(bio, '') || 'y' WHERE id = ?", (str(n),)).rowcount)
            elif what == "take":
                return str(conn.execute("DELETE FROM persons WHERE id = ?", (str(n),)).rowcount)
            else:
                with db.savepoint(conn, "own"):
                    conn.execute("INSERT INTO persons (id, canonical_name) VALUES ('0', 'x') ON CONFLICT(id) DO NOTHING")
                    conn.execute("INSERT INTO persons (id) VALUES ('nameless')")
        except sqlite3.Error as e:
            return type(e).__name__
        return "done"

    @every(st.tuples(st.lists(STEP, max_size=12)), ([("begin", 0), ("fail", 0), ("add", 1), ("commit", 0)],), ([("save", 0), ("add", 2), ("release", 0)],),
           ([("save", 0), ("save", 0), ("add", 2), ("release", 0), ("back", 0), ("release", 0)],), at_once=1)
    def check(steps):
        open_, saved = False, 0
        for what, n in steps:
            if what == "begin" and (open_ or saved) or what in ("commit", "rollback") and not open_ or what in ("release", "back") and not saved:
                continue  # fsh never does it
            said = [one(conn, what, n) for conn in both]
            assert said[0] == said[1], f"FPG-R4: {what} in {steps}: {said}"
            open_ = {"begin": True, "commit": False, "rollback": False}.get(what, open_)
            saved = 0 if what in ("commit", "rollback") else saved + {"save": 1, "release": -1}.get(what, 0)
        states = []
        for conn in both:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            states.append([tuple(r) for r in conn.execute("SELECT id, bio FROM persons ORDER BY id")])
            conn.execute("DELETE FROM persons")
        assert states[0] == states[1], f"FPG-R4: {steps}: {states}"
    try:
        check()
    finally:
        for conn in both:
            conn.close()


def test_fpg_r4_a_transaction_that_cannot_end_holds_nobody_up(store, monkeypatch):
    """The words of a new text are split at the end. When that fails, nothing of the transaction stays, and the lock is free."""
    where, conn = store
    with monkeypatch.context() as m, pytest.raises(ZeroDivisionError):
        m.setattr(pg.words, "split", lambda *a: 1 / 0)
        with db.transaction(conn):
            conn.execute("INSERT INTO content_segments (content_id, seq, kind, text, locator_json) VALUES ('web:open', 7, 'text', 'late words', '{}')")
    assert not conn.in_transaction and conn.execute("SELECT COUNT(*) FROM content_segments WHERE seq = 7").fetchone()[0] == 0
    other = db.helper(where, 1, False)
    try:
        other.execute("INSERT INTO lessons (skill, kind, observation) VALUES ('s', 'other', 'free')")
    finally:
        other.close()


def test_fpg_r4_a_server_that_ends_a_connection_is_named_and_the_next_one_works(store):
    """Nothing of the transaction stays, and the error is no answer about the data."""
    where, conn = store
    other = pg.connect(where)
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("UPDATE persons SET bio = 'lost'")
        other.raw("SELECT pg_terminate_backend(%s::int)", (conn._driver.info.backend_pid,))
        with pytest.raises(pg.Gone) as e:
            conn.execute("UPDATE persons SET bio = 'lost'")
        assert "does not answer" in str(e.value) and pg._given(where)["password"] not in str(e.value)
        conn.execute("ROLLBACK")
        assert other.execute("SELECT bio FROM persons").fetchone()[0] is None
        other.execute("UPDATE persons SET bio = 'kept'")  # the lock went with the connection
    finally:
        other.close()


# --- FPG-5: an existing store --------------------------------------------------------------------------------------------------------------------

def test_fpg_r5_an_old_store_opens_unchanged_and_is_copied_before_a_change(tmp_path):
    old = tmp_path / ".local/share/fsh/knowledge.db"
    old.parent.mkdir(parents=True)
    c = sqlite3.connect(old)
    c.executescript((ROOT / "tests/fixtures/old_home/knowledge.sql").read_text(encoding="utf-8"))
    c.close()
    as_it_was = _rows(old.read_bytes(), tmp_path)
    env = clean_env(HOME=str(tmp_path), DATABASE_BACKEND="sqlite")
    for words in (["home"], ["kb", "doctor"], ["stats"]):
        subprocess.run([FSH, *words], capture_output=True, text=True, cwd=tmp_path, env=env, timeout=120)
    assert _rows(old.read_bytes(), tmp_path) == as_it_was and not (tmp_path / ".lazyquant").exists(), "FPG-R5: looking has changed it"
    p = subprocess.run([FSH, "kb", "migrate"], capture_output=True, text=True, cwd=tmp_path, env=env, timeout=120)
    copies = [Path(c) for c in json.loads(p.stdout)["data"]["backups"]]
    assert copies and copies[0].parent == old.parent / "backups" and _rows(copies[0].read_bytes(), tmp_path) == as_it_was, "FPG-R5: the first copy holds what stood there before"
    assert not (tmp_path / ".lazyquant").exists(), "FPG-R5: the store is used where it is"


def _rows(data: bytes, folder: Path) -> dict[str, list[str]]:
    with tempfile.NamedTemporaryFile(dir=folder, suffix=".look") as f:
        f.write(data)
        f.flush()
        conn = sqlite3.connect(f"file:{f.name}?immutable=1", uri=True)
        try:
            names = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND sql NOT LIKE 'CREATE VIRTUAL%' AND name NOT LIKE '%\\_fts%' ESCAPE '\\'")]
            return {t: sorted(map(repr, conn.execute(f'SELECT * FROM "{t}"').fetchall())) for t in names}
        finally:
            conn.close()


def test_fpg_r5_a_new_migration_stands_in_both_folders():
    """After 019, with which a server begins, each number is there for both, so the two never differ in a table."""
    ours = {int(p.name[:3]) for p in (ROOT / "migrations").iterdir() if re.match(r"\d{3}_", p.name)}
    theirs = {int(p.name[:3]) for p in (ROOT / "migrations/postgres").iterdir() if re.match(r"\d{3}_", p.name)}
    assert min(theirs) == 19 and theirs == {n for n in ours if n >= 19}, "a migration with this number is missing in one of the two folders (specs/01-database.md)"


def test_a_server_has_no_copies(store, tmp_path):
    """`fsh kb backup` and `migrate` say what makes a copy, and make none."""
    where, _ = store
    said = json.loads(fsh(where, "kb", "backup", home=tmp_path).stdout)
    assert not said["ok"] and said["error"]["code"] == "UNSUPPORTED" and "pg_dump --schema=fsh" in said["error"]["message"]
    said = json.loads(fsh(where, "kb", "migrate", home=tmp_path).stdout)
    assert said["ok"] and said["data"]["backups"] == [] and not list(tmp_path.rglob("*.db"))


def test_the_package_never_asks_for_the_server_of_the_tests():
    """`pixeltable-pgserver` is for development. Whoever installs fsh gets SQLAlchemy and the driver, and no server."""
    import tomllib
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    asked = str([project["project"]["dependencies"], project["project"].get("optional-dependencies", {})]).lower()
    assert "pgserver" not in asked and "sqlalchemy" in asked and "psycopg" in asked
    assert any("pixeltable-pgserver==" in d for d in project["dependency-groups"]["dev"])


def test_db_r1_the_place_of_a_server_is_known_by_its_text(asked, monkeypatch):
    """`Ctx` carries a text without a password; a process with settings for another server refuses it."""
    where, _ = asked
    monkeypatch.setenv("DATABASE_BACKEND", "postgres")
    monkeypatch.setenv("DATABASE_DSN", dict(where.given)["conninfo"])
    assert config.db_at(str(config.db_path())).given == where.given and pg._given(where)["password"] not in str(config.db_path())
    with pytest.raises(CliError):
        config.db_at("postgresql://somebody@elsewhere:5432/lazyquant")
    assert os.environ["DATABASE_BACKEND"] == "postgres"
