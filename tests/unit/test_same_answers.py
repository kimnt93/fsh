"""FPG-1: both databases give the same answer to the same statement: the tables and their rules, the order, what a function says of a value, and what a search
for words finds. Whole commands are compared in `tests/integration/test_two_databases.py`. `LOGIC_CASES` sets the number of drawn cases."""

from __future__ import annotations

import json
import math
import re
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from hypothesis import strategies as st

from fsh.core import db, words
from fsh.core.output import CliError
from logic.every import every
from tests import stores

pytestmark = pytest.mark.xdist_group("server")


@pytest.fixture(scope="module")
def both():
    """An empty store with every migration on each of the two."""
    two = stores.memory(ready=True, on="sqlite"), stores.memory(ready=True, on="postgres")
    yield two
    for conn in two:
        conn.close()


def plain(x: Any) -> Any:
    return float(f"{x:.12g}") if isinstance(x, float) else x


def said(conn: Any, sql: str, args: Any = ()) -> Any:
    """The rows with the names of their columns, or the kind of the error."""
    try:
        rows = conn.execute(sql, args).fetchall()
    except (sqlite3.Error, OverflowError) as e:
        return type(e).__mro__[-4 if isinstance(e, sqlite3.Error) else 0].__name__
    return [(list(r.keys()), [plain(v) for v in tuple(r)]) for r in rows]


def same(both: Any, sql: str, args: Any = ()) -> None:
    a, b = (said(conn, sql, args) for conn in both)
    assert a == b, f"FPG-R1: {sql} {args!r}: SQLite says {a}, PostgreSQL {b}"


# --- the tables -----------------------------------------------------------------------------------------------------------------

OF_FTS5 = re.compile(r"_fts_(config|content|data|docsize|idx)$")  # where SQLite keeps a word index


def of_fsh(conn: Any, views: bool = False) -> list[str]:
    return [t for t in db.tables(conn, views=views) if not OF_FTS5.search(t) and not t.startswith("sqlite_")]


def test_fpg_r1_the_same_tables_columns_and_rules(both):
    lite, pg = both
    names = of_fsh(lite, views=True)
    assert names == db.tables(pg, views=True) and len(names) > 50
    for t in names:
        if not t.endswith("_fts"):  # a word index is built differently, and only `fsh/core/fts.py` reads one
            assert db.columns(lite, t) == db.columns(pg, t), t
        assert stores.unique_keys(lite, t) - {("rowid",)} == stores.unique_keys(pg, t) - {("rowid",)}, t
        assert stores.links_of(lite, t) == stores.links_of(pg, t), t


def test_fpg_r1_every_column_allows_the_same_values(both):
    """The words that stand in a CHECK, and the columns with a value of their own when none is given."""
    lite, pg = both
    for t in of_fsh(lite):
        row = lite.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?", (t,)).fetchone()
        if row[0].upper().startswith("CREATE VIRTUAL"):
            continue
        made = re.sub(r"--[^\n]*", "", row[0])
        checks = [made[m.end():_close(made, m.end())] for m in re.finditer(r"\bCHECK\s*\(", made)]
        theirs = [r[0] for r in pg.raw("SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conrelid = %s::regclass AND contype = 'c'", (f"fsh.{t}",))]
        literals = lambda texts: sorted(w for x in texts if "GLOB" not in x and "~" not in x for w in re.findall(r"'((?:[^']|'')*)'", x) if not re.fullmatch(r"-?\d+", w))  # noqa: E731
        assert len(checks) == len(theirs) and literals(checks) == literals(theirs), f"FPG-R1: {t}: {checks} and {theirs}"
        given = {c["name"] for c in lite.execute(f'PRAGMA table_info("{t}")') if c["dflt_value"] is not None}
        assert given == {r[0] for r in pg.raw("SELECT attname::text FROM pg_attribute WHERE attrelid = %s::regclass AND atthasdef AND attnum > 0", (f"fsh.{t}",))}, f"FPG-R1: {t}"


def _close(text: str, at: int) -> int:
    depth = 1
    while depth:
        depth += {"(": 1, ")": -1}.get(text[at], 0)
        at += 1
    return at - 1


def test_fpg_r1_a_new_store_holds_the_same_rows(both):
    lite, pg = both
    own = {"started_at", "ended_at", "applied_at", "at", "created_at", "updated_at", "mark"}  # times, and a number that is drawn
    for t in of_fsh(lite):
        if t.endswith("_fts") or t in ("schema_migrations", "forget_salt"):
            continue
        columns = [c.name for c in db.columns(lite, t) if c.name not in own]
        a, b = (sorted(map(repr, (tuple(r) for r in conn.execute(f"SELECT {', '.join(columns)} FROM {t}").fetchall()))) for conn in both)
        assert a == b or t == "agent_runs" and len(b) == 1, f"FPG-R1: {t}: {a} and {b}"
    for conn in both:
        salt = conn.execute("SELECT * FROM forget_salt").fetchall()
        assert len(salt) == 1 and any(isinstance(v, bytes) and len(v) >= 16 for v in tuple(salt[0]))
        assert conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0] == max(int(p.name[:3]) for p in (Path(__file__).resolve().parents[2] / "migrations").glob("[0-9]*.sql"))
    assert len({bytes(v) for conn in both for v in tuple(conn.execute("SELECT * FROM forget_salt").fetchone()) if isinstance(v, bytes)}) == 2, "each store has a salt of its own"


def test_fpg_r1_every_text_sorts_by_its_bytes_whatever_the_server_does(both):
    """No column of a table, a view or an index sorts as the server was set up to."""
    _, pg = both
    assert pg.raw("SELECT c.relname::text, a.attname::text FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid WHERE c.relnamespace = 'fsh'::regnamespace AND c.relkind IN ('r', 'v', 'i') "
                  "AND a.attnum > 0 AND NOT a.attisdropped AND a.attcollation <> 0 AND a.attcollation <> '\"C\"'::regcollation AND a.atttypid <> 'name'::regtype").fetchall() == [], "FPG-R1"


def test_fpg_r1_the_functions_of_the_schema_look_nowhere_else(both):
    """A trigger finds its tables whatever `search_path` the connection has."""
    _, pg = both
    assert pg.raw("SELECT proname::text FROM pg_proc WHERE pronamespace = 'fsh'::regnamespace AND prorettype = 'trigger'::regtype AND NOT COALESCE(proconfig::text, '') LIKE '%search_path=fsh%'").fetchall() == []


# --- one statement ----------------------------------------------------------------------------------------------------------------

VALUES = "(SELECT 1 AS n, 'b' AS s UNION ALL SELECT 2, 'B' UNION ALL SELECT 3, NULL UNION ALL SELECT 4, 'ä' UNION ALL SELECT 5, 'a' UNION ALL SELECT 6, '_' UNION ALL SELECT 7, 'a b' UNION ALL SELECT 8, 'ab') AS v"
STATEMENTS = [
    # NULL and the order
    f"SELECT n FROM {VALUES} ORDER BY s, n", f"SELECT n FROM {VALUES} ORDER BY s DESC, n", f"SELECT n FROM {VALUES} ORDER BY s DESC NULLS FIRST, n DESC LIMIT 3", f"SELECT n FROM {VALUES} ORDER BY s IS NULL, LOWER(s), n",
    f"SELECT MIN(s), MAX(s), COUNT(s), COUNT(*) FROM {VALUES}", f"SELECT n FROM {VALUES} WHERE s > 'a' ORDER BY n", f"SELECT n FROM {VALUES} WHERE s BETWEEN 'A' AND 'b' ORDER BY n",
    f"SELECT n FROM {VALUES} ORDER BY n LIMIT -1 OFFSET 6", f"SELECT DISTINCT LOWER(s) AS l FROM {VALUES} ORDER BY l",
    f"SELECT s, COUNT(*) AS n FROM {VALUES} GROUP BY s ORDER BY n DESC, s", f"SELECT n, ROW_NUMBER() OVER (ORDER BY s DESC, n) AS place FROM {VALUES} ORDER BY n",
    # truth
    "SELECT 1 = 1, 1 = 2, NULL = 1, 'a' IN ('a', 'b'), NOT 1 = 1", "SELECT 'a' IS 'a', 'a' IS NOT 'b', NULL IS NULL, 'a' IS NULL", f"SELECT SUM(s = 'b'), SUM(n > 3), MAX(s IS NULL), MIN(s IS NULL) FROM {VALUES}",
    "SELECT EXISTS (SELECT 1), EXISTS (SELECT 1 WHERE 1 = 2)", f"SELECT n, s IS NOT 'b' AS other FROM {VALUES} ORDER BY n",
    # numbers
    "SELECT 7 / 2, -7 / 2, 7 % 3, -7 % 3, 7 / 2.0, 1.0 * 1", "SELECT ROUND(2.5), ROUND(-2.5), ROUND(0.5), ROUND(1.005, 2), ROUND(2.345, 1), ROUND(3)", "SELECT ABS(-3), ABS(2.5), MAX(1, 2), MIN(1, 2), MAX(1, NULL)",
    "SELECT SUM(n), AVG(n), COUNT(*) FROM (SELECT 1 AS n UNION ALL SELECT 2) AS v", "SELECT SUM(n), AVG(n), MAX(n), COUNT(*) FROM (SELECT 1 AS n) AS v WHERE n > 5", "SELECT 9223372036854775807, -9223372036854775807",
    "SELECT CAST('12 days' AS INTEGER), CAST('x' AS INTEGER), CAST(NULL AS INTEGER), CAST('1e3' AS INTEGER), CAST(' +7' AS INTEGER), CAST('' AS INTEGER), CAST(3.9 AS INTEGER), CAST(-3.9 AS INTEGER)",
    "SELECT CAST(12 AS TEXT), CAST('a' AS TEXT), CAST(NULL AS TEXT), CAST(4 AS REAL) / 8",
    # text
    "SELECT LOWER('ÄÉ ABC İ'), UPPER('straße é'), LENGTH('漢字é😀'), LENGTH(''), LENGTH(NULL)", "SELECT SUBSTR('漢字é😀x', 2, 3), SUBSTR('abc', 1, 0), SUBSTR('abc', 9, 2), INSTR('漢字é', 'é'), INSTR('abc', ''), INSTR('abc', 'x')",
    "SELECT ('Ä' || 'B') LIKE 'äb', ('A' || 'B') LIKE 'ab', TRIM(' Ä') LIKE 'ä%', TRIM(' É') NOT LIKE 'é'",  # no column and no text alone, so nothing else says how it compares
    "SELECT 'AB' LIKE 'ab', 'ÄB' LIKE 'äb', 'a_b' LIKE 'a\\_b' ESCAPE '\\', 'axb' LIKE 'a\\_b' ESCAPE '\\', 'a\\b' LIKE 'a\\b', NULL LIKE 'a', 'a\nb' LIKE 'a%b'",
    "SELECT 'handle x' GLOB 'handle *', 'Handle x' GLOB 'handle *', '2026-01-02' GLOB '[12][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]*', 'a.b' GLOB 'a?b', 'a.b' NOT GLOB 'a.b', 'é' GLOB '[^a-z]'",
    "SELECT 'a' || 'b', 'a' || NULL, 'a' || 1, TRIM('  a '), REPLACE('aXbX', 'X', 'é'), COALESCE(NULL, 'x'), NULLIF('a', 'a')", "SELECT 'it''s', '', X'00FF', '100%', '?'",
    f"SELECT GROUP_CONCAT(s, '|') FROM (SELECT s FROM {VALUES} ORDER BY n) AS w", f"SELECT GROUP_CONCAT(s) FROM {VALUES} WHERE n > 90",
    # time
    "SELECT date('2026-02-30'), date('2026-13-01'), date('2026-01-02T03:04:05Z'), date('x'), date(NULL), date('2026-02' || '-01', '+1 month', '-1 day'), date('2024-02-28', '+2 days')",
    "SELECT strftime('%Y-%m-%dT%H:%M:%SZ', '2026-01-02 03:04'), strftime('%Y-%m-%dT%H:%M:%SZ', '2026-01-02T03:04:05+02:00'), julianday('2026-01-02') - julianday('2026-01-01'), unixepoch('1970-01-02T00:00:01Z'), datetime('2026-01-02T03:04:05Z')",
    # JSON
    """SELECT json_extract('{"a":{"b":[1,"x",null]},"e":null}', '$.a.b'), json_extract('{"a":"x"}', '$.b'), json_extract('{"e":null}', '$.e'), json_extract('{"a":"é\\u0041"}', '$.a')""",
    """SELECT CAST(json_extract('{"c":true}', '$.c') AS INTEGER), CAST(json_extract('{"d":12}', '$.d') AS INTEGER), value FROM json_each('["b","a",null,[1]]')""", """SELECT key, value FROM json_each('{"b":"y","a":"x"}')""", "SELECT json_array_length('[1,2]'), json_array_length('[]'), json_array_length('{}')",
    "SELECT json_array('a', 1, NULL), json_object('k', 'v', 'n', 2)",
    # names of the columns
    "SELECT 1 AS One, 2 two, COUNT(*), 'x' AS \"A b\"", f"SELECT v.n, v.s AS t, LOWER(v.s) FROM {VALUES} WHERE n = 1", f"SELECT *, n + 1 AS more FROM {VALUES} WHERE n = 1",
]


@pytest.mark.parametrize("sql", STATEMENTS)
def test_fpg_r1_each_difference_that_is_known(sql, both):
    same(both, sql)


@pytest.mark.parametrize("sql,args", [
    ("SELECT id FROM persons WHERE id IN (SELECT value FROM json_each(?)) ORDER BY id", ('["b","a","b"]',)), ("SELECT id FROM persons WHERE id NOT IN (SELECT value FROM json_each(?)) ORDER BY id", ('["b"]',)),
    ("SELECT id FROM persons WHERE id NOT IN (SELECT value FROM json_each(?)) ORDER BY id", ("[]",)), ("SELECT id FROM persons WHERE id = :who OR canonical_name = :who", {"who": "a"}), ("SELECT id FROM persons WHERE id = ?2 AND ?1 = 1", (1, "b")),
    ("SELECT id FROM persons ORDER BY canonical_name", ()), ("SELECT id FROM persons ORDER BY canonical_name DESC", ()), ("SELECT rowid IS NOT NULL AS there FROM persons WHERE id = ?", ("a",)),
    ("SELECT id FROM nosuch", ()), ("SELECT nosuch FROM persons", ()), ("SELECT id FROM persons LIMIT ?", (2,)), ("SELECT bio FROM persons WHERE id = ?", (2**63,)),
])
def test_fpg_r1_values_go_in_the_same_way(sql, args, both):
    for conn in both:
        with db.transaction(conn):
            conn.execute("DELETE FROM persons")
            for i, name in (("a", "Zoe"), ("b", "anna"), ("c", "Ähm"), ("d", "Anna"), ("e", "_x")):
                conn.execute("INSERT INTO persons (id, canonical_name) VALUES (?, ?)", (i, name))
    if "rowid" in sql:
        return
    same(both, sql, args)


def test_fpg_r1_a_write_tells_the_same(both):
    """How many rows, the number of a new one, what a rule refuses, and what stands there afterwards."""
    long_ = "https://example.org/" + "ä" * 3000
    steps = [("INSERT INTO persons (id, canonical_name) VALUES ('w', 'W')", ()), ("INSERT INTO persons (id, canonical_name) VALUES ('w', 'W')", ()), ("INSERT OR IGNORE INTO persons (id, canonical_name) VALUES ('w', 'X')", ()),
             ("INSERT INTO persons (id, canonical_name) VALUES ('w', 'Y') ON CONFLICT(id) DO UPDATE SET canonical_name = excluded.canonical_name", ()), ("UPDATE persons SET bio = 'x' WHERE id = 'w'", ()), ("UPDATE persons SET bio = 'x' WHERE id = 'nosuch'", ()),
             ("UPDATE persons SET merged_into = 'nosuch' WHERE id = 'w'", ()), ("INSERT INTO persons (id) VALUES ('v')", ()), ("INSERT INTO persons (id, canonical_name, status) VALUES ('v', 'V', 'nosuch')", ()),
             ("INSERT INTO seen_items (key, platform) VALUES (?, 'web')", (long_,)), ("INSERT OR IGNORE INTO seen_items (key, platform) VALUES (?, 'web')", (long_,)), ("INSERT OR IGNORE INTO seen_items (key, platform) VALUES (?, 'web')", (long_ + "x",)), ("DELETE FROM persons WHERE id = 'w'", ())]
    for sql, args in steps:
        got = []
        for conn in both:
            before = conn.total_changes
            try:
                cur = conn.execute(sql, args)
                got.append((cur.rowcount, conn.total_changes > before))  # SQLite counts what triggers write, too
            except sqlite3.IntegrityError as e:
                got.append(str(e).split(":")[0].split(" constraint")[0])
        assert got[0] == got[1] or "seen_items" in sql and isinstance(got[0], str) and isinstance(got[1], str), f"FPG-R1: {sql}: {got}"
    same(both, "SELECT COUNT(*) FROM seen_items", ())
    numbers = [[conn.execute("INSERT INTO agent_runs (skill, goal, harness, model) VALUES ('s', 'g', 'manual', 'm')").lastrowid for _ in range(2)] for conn in both]
    assert numbers[0] == numbers[1], "FPG-R1: the number of a new row"
    for conn in both:  # a number is never given twice, though its row has gone
        conn.execute("DELETE FROM agent_runs WHERE id = ?", (numbers[0][-1],))
    assert {conn.execute("INSERT INTO agent_runs (skill, goal, harness, model) VALUES ('s', 'g', 'manual', 'm')").lastrowid for conn in both} == {numbers[0][-1] + 1}


@pytest.mark.parametrize("sql,args,lite_says,pg_says", [
    ("SELECT json_extract('{\"d\":1.5,\"c\":true}', '$.d')", (), 1.5, "1.5"), ("SELECT value FROM json_each('[7]')", (), 7, "7"),  # out of JSON a number is a text; `CAST` makes one of it on both
    ("SELECT key FROM json_each('[7]')", (), 0, "0"), ("SELECT date('2460000')", (), "2023-02-24", None),
    ("SELECT id FROM persons WHERE id = ?", (5,), None, "Error"), ("SELECT nosuch_function(1)", (), "Error", "Error"), ("SELECT id || 1 FROM persons WHERE bio", (), None, "Error"),  # a text is no number and no truth
])
def test_fpg_r1_the_differences_that_stay(sql, args, lite_says, pg_says, both):
    """Those of specs/01-database.md: only somebody who asks in SQL meets them. PostgreSQL refuses, or gives a text."""
    for conn, want in zip(both, (lite_says, pg_says)):
        with db.transaction(conn):
            conn.execute("DELETE FROM persons")
        got = said(conn, sql, args)
        assert (got if isinstance(got, str) else got[0][1][0] if got else None) == want, sql


def test_fpg_r1_what_postgresql_cannot_store_is_said(both):
    """The one value that SQLite takes and PostgreSQL does not (specs/01-database.md)."""
    lite, pg = both
    lite.execute("INSERT INTO persons (id, canonical_name) VALUES ('zero', ?)", ("a\0b",))
    lite.execute("DELETE FROM persons WHERE id = 'zero'")
    with pytest.raises(CliError) as e:
        pg.execute("INSERT INTO persons (id, canonical_name) VALUES ('zero', ?)", ("a\0b",))
    assert e.value.code == "VALIDATION_ERROR" and "zero byte" in e.value.message
    assert pg.execute("SELECT COUNT(*) FROM persons WHERE id = 'zero'").fetchone()[0] == 0


# --- any value ----------------------------------------------------------------------------------------------------------------------

SIGNS = "aAbBzZ09 _-.%\\'\"éÉßİı中😀\n\t"
TEXT = st.text(st.sampled_from(SIGNS), max_size=10)
PATTERN = st.lists(st.sampled_from(["*", "?", "a", "B", "é", ".", "_", "%", " ", "[a-z]", "[^A-Z]", "[0-9]"]), max_size=5).map("".join)
LIKE = st.lists(st.sampled_from(["%", "_", "a", "B", "é", "É", ".", "\\_", "\\%", "\\\\"]), max_size=5).map("".join)
MAYBE = st.none() | TEXT


def is_a_number(text: str) -> bool:
    try:
        return float(text) is not None
    except ValueError:
        return False


DAY = st.one_of(st.builds("{:04}-{:02}-{:02}{}".format, st.sampled_from([2, 1999, 2023, 2024, 9998]), st.integers(0, 13), st.integers(0, 32),
                          st.one_of(st.just(""), st.builds("{}{:02}:{:02}{}{}".format, st.sampled_from("T "), st.integers(0, 23), st.integers(0, 61), st.sampled_from(["", ":00", ":59", ":60", ":07.5"]), st.sampled_from(["", "Z", "+02:00", "-05:30", "x"])))), TEXT.filter(lambda t: not is_a_number(t)))  # a number alone is a day for SQLite: `the_differences_that_stay`
NUMBER = st.one_of(TEXT, st.integers(-(10**20), 10**20).map(str), st.sampled_from(["12 days", " 7", "+5", "-", "1.9", "1e3"]))
JSON = st.recursive(st.none() | st.booleans() | st.integers(-(10**9), 10**9) | st.sampled_from([1.5, -0.25]) | TEXT, lambda inner: st.lists(inner, max_size=3) | st.dictionaries(st.sampled_from(["a", "b", "name", "é"]), inner, max_size=3), max_leaves=6)
ONE = "SELECT LOWER(CAST(:a AS TEXT)) AS lower, UPPER(CAST(:a AS TEXT)) AS upper, LENGTH(CAST(:a AS TEXT)) AS length, INSTR(CAST(:a AS TEXT), CAST(:b AS TEXT)) AS place, SUBSTR(CAST(:a AS TEXT), :n, :m) AS part, " \
      "CAST(:a AS TEXT) GLOB :glob AS glob, CAST(:a AS TEXT) LIKE :like ESCAPE '\\' AS alike, CAST(:a AS TEXT) < CAST(:b AS TEXT) AS less, MAX(CAST(:a AS TEXT), CAST(:b AS TEXT)) AS most, MIN(CAST(:a AS TEXT), CAST(:b AS TEXT)) AS least, " \
      "CAST(:a AS TEXT) IS CAST(:b AS TEXT) AS same, CAST(CAST(:number AS TEXT) AS INTEGER) AS whole, TRIM(CAST(:a AS TEXT)) AS trimmed, REPLACE(CAST(:a AS TEXT), 'a', 'é') AS other, CAST(:a AS TEXT) || CAST(:b AS TEXT) AS joined"
TIME = "SELECT date(CAST(:day AS TEXT)) AS day, date(CAST(:day AS TEXT), '+3 days') AS later, strftime('%Y-%m-%dT%H:%M:%SZ', CAST(:day AS TEXT)) AS moment, julianday(CAST(:day AS TEXT)) AS number, unixepoch(CAST(:day AS TEXT)) AS seconds"
OUT = "SELECT json_extract(CAST(:json AS TEXT), '$.a') AS a, json_extract(CAST(:json AS TEXT), '$.a.b') AS b, json_extract(CAST(:json AS TEXT), '$') AS whole, json_array_length(CAST(:json AS TEXT)) AS length"


def test_fpg_r1_any_text(both):
    @every(st.fixed_dictionaries({"a": MAYBE, "b": MAYBE, "n": st.integers(1, 12), "m": st.integers(0, 12), "glob": PATTERN, "like": LIKE, "number": NUMBER}).map(lambda d: (d,)))
    def check(d):
        same(both, ONE, d)
    check()


def test_fpg_r1_any_time_and_any_json(both):
    @every(st.tuples(DAY, JSON))
    def check(day, value):
        same(both, TIME, {"day": day})
        text = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        a, b = (said(conn, OUT, {"json": text}) for conn in both)
        assert [str(x) for _, r in a for x in r] == [str(x) for _, r in b for x in r], f"FPG-R1: {text}: {a} and {b}"  # a number out of JSON is a text on the server
    check()


def test_fpg_r1_any_order(both):
    @every(st.tuples(st.lists(st.tuples(TEXT, MAYBE), max_size=8, unique_by=lambda r: r[0])), at_once=1)
    def check(rows):
        for conn in both:
            with db.transaction(conn):
                conn.execute("DELETE FROM persons")
                conn.executemany("INSERT INTO persons (id, canonical_name, bio) VALUES (?, 'x', ?)", rows)
        for order in ("bio, id", "bio DESC, id", "LOWER(bio), id DESC", "bio IS NULL, bio, id", "COALESCE(bio, id), id", "LENGTH(bio) DESC, id"):
            same(both, f"SELECT id, bio FROM persons ORDER BY {order}")
        same(both, "SELECT bio, COUNT(*) AS n, MIN(id) AS first FROM persons GROUP BY bio ORDER BY bio")
    check()


# --- words --------------------------------------------------------------------------------------------------------------------------

SOME = ["stock", "stocks", "psychology", "é", "don't", "!!", "a_b", "gap", "risk", "risks", "ß", "Volume", "x-y", "½"]
CARDS = "knowledge_cards_fts"
WORDS = st.lists(st.sampled_from(SOME), max_size=4).map(" ".join)
PHRASE = st.one_of(st.lists(st.sampled_from(SOME), min_size=1, max_size=2).map(lambda w: f'"{" ".join(w)}"'), st.sampled_from(['"sto" *', 'risk *', '"a" + "b"', '"stock" + "gap" *', "^ \"stock\"", 'NEAR("stock" "gap")', 'NEAR("risk" "gap", 1)']))
ASKED = st.recursive(st.one_of(PHRASE, st.builds("{} : {}".format, st.sampled_from(["terms", "claim", "{claim quotes}", "- terms"]), PHRASE.filter(lambda p: "NEAR" not in p and "^" not in p))),
                     lambda q: st.builds("({}) {} ({})".format, q, st.sampled_from(["AND", "OR", "NOT"]), q), max_leaves=4)


def fill(conn: Any, rows: list[Any]) -> None:
    columns = words.INDEXES[CARDS].columns
    with db.transaction(conn):
        conn.execute(f"DELETE FROM {CARDS}")
        for n, texts in enumerate(rows, 1):
            conn.execute(f"INSERT INTO {CARDS} (rowid, {', '.join(columns)}) VALUES (?{', ?' * len(columns)})", (n, *texts))


def counted_alike(q: str) -> bool:
    """What stands behind a `NOT` can still count for FTS5: when the row is found by the other side of an `OR`, or when only a part of it is in the row, and it
    depends on where FTS5 is just reading. fsh writes no `NOT` itself."""
    return " NOT " not in q or q.count(" NOT ") == 1 and " OR " not in q and " AND " not in q


def near(a: float, b: float) -> bool:
    return math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-12)


SCORED = f"SELECT rowid, bm25({CARDS}, 10.0, 5.0, 2.0, 6.0, 6.0, 4.0, 1.0) AS score FROM {CARDS} WHERE {CARDS} MATCH ? ORDER BY score, rowid"


def read_first(conn: Any, rows: list[Any], n: int, q: str) -> float:
    """The score that FTS5 gives row `n` when it reads it before all others. The words, their numbers and the lengths are the same, so the score should be, too."""
    fill(conn, [rows[n - 1], *rows[:n - 1], *rows[n:]])
    score = dict(tuple(r) for r in conn.execute(SCORED, (q,)))[1]
    fill(conn, rows)
    return score


# FTS5 gives one row two scores. An `AND` inside an `OR` holds an `OR` with two words side by side: at row 1 both words are there, but not side by side. That
# clears the hits of the whole `AND`, also the "volume" that it has read ahead for row 2, and there the word no longer counts.
AHEAD = '(("volume" OR "stock gap") AND "stock") OR "stock"'
READ_AHEAD = [(text, *[""] * 6) for text in ("stock risk gap", "volume stock", *[""] * 6)]
# What Hypothesis had drawn (seed 152106597001324539813000149012183971754), but with empty rows for those that change nothing. Row 14 scored -4.2e-06 and -3.0 there; here it is -6.8 and -9.8.
DRAWN = '((("Volume") OR ("stock" + "gap" *)) AND ("stock")) OR ("sto" *)'
DRAWN_ROWS = [*[("",) * 7] * 10, ("stock stock ß gap", *[""] * 6), *[("",) * 7] * 2,
              ("Volume stock stock stock", "", "stock", "stock", "Volume stock", "stock", "stock stock stock stock"), *[("",) * 7] * 5]


def test_fpg_r1_fts5_loses_a_word_that_it_has_read_ahead_and_the_server_does_not(both):
    lite, server = both
    for conn in both:
        fill(conn, READ_AHEAD)
    a, b = (dict(tuple(r) for r in conn.execute(SCORED, (AHEAD,))) for conn in both)
    assert near(a[1], b[1]) and a[2] > b[2] + 1, f"FPG-R1: {a} and {b}: when both are the same, FTS5 has been repaired, and `read_first` and the words on it in specs/01-database.md can go"
    assert near(read_first(lite, READ_AHEAD, 2, AHEAD), b[2])


def test_fpg_r1_a_search_for_words_finds_the_same_rows_with_the_same_score(both):
    """The same words, the same formula: the order of a word search is the same, too, but for two scores that differ behind the ninth digit, and for a row whose
    score FTS5 itself changes with what it has read before."""
    rows = st.lists(st.tuples(*[WORDS] * len(words.INDEXES[CARDS].columns)), min_size=8, max_size=20)

    @every(st.tuples(rows, st.lists(ASKED, min_size=8, max_size=8)), (READ_AHEAD, [AHEAD]), (DRAWN_ROWS, [DRAWN]), at_once=1)
    def check(rows, asked):
        for conn in both:
            fill(conn, rows)
        for q in asked:
            a, b = (dict(tuple(r) for r in conn.execute(SCORED, (q,))) for conn in both)
            assert a.keys() == b.keys(), f"FPG-R1: {q}: {sorted(a)} and {sorted(b)}"
            if "NEAR" not in q and "^" not in q and counted_alike(q):
                other = {n: (a[n], b[n]) for n in a if not near(a[n], b[n])}
                assert all(near(read_first(both[0], rows, n, q), b[n]) for n in other), f"FPG-R1: the score of {q}: {other}"
    check()


@pytest.mark.parametrize("q", ['"', "a b (", "nosuch : a", "AND", "NEAR(a", "*"])
def test_fpg_r1_a_search_that_cannot_be_read_is_refused_in_the_same_words(q, both):
    got = []
    for conn in both:
        with pytest.raises(sqlite3.OperationalError) as e:
            conn.execute(f"SELECT rowid FROM {CARDS} WHERE {CARDS} MATCH ?", (q,)).fetchall()
        got.append(str(e.value))
    assert got[0] == got[1], f"FPG-R1: {q}: {got}"
