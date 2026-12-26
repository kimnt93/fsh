"""The vectors in memory against the database, whoever writes (accepted plan v2, C1 and C3).

SRH-R1: each write of a vector gets the next number in `embeddings.seq`, in the same transaction; no number is given twice.
SRH-R2: a search answers as if every vector had just been loaded, after any history of writes from any connection.
SRH-R3: a row that is no longer active keeps its place with an empty vector: it is no hit and is not counted, and comes back when it is active again.
SRH-R4: a stopped `sync` loses nothing and writes nothing twice.
"""

from __future__ import annotations

import json
import os
import random
import shutil
import signal
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np
import pytest
from hypothesis import HealthCheck, given, settings, strategies as st

from fsh.core import cards, embed, migrations, search
from fsh.core.db import backup, connect, transaction
from fsh.core.output import CliError
from fsh.core.runs import start_run
from tests.conftest import clean_env, make_card

CASES = int(os.environ.get("LOGIC_CASES", "300")) // 10
ROOT = Path(__file__).resolve().parents[2]
WORDS = "gap breakout volume stop profit trend margin yield".split()
MODEL = f"hashing-{embed.HASH_DIM}"


def hashing() -> embed.Vectors:
    return embed.Vectors("hashing", "", "data/models")


@pytest.fixture(scope="module")
def empty(tmp_path_factory) -> Path:
    path = tmp_path_factory.mktemp("empty") / "knowledge.db"
    c = connect(path)
    migrations.migrate(c, ROOT / "migrations")
    c.execute("INSERT INTO persons (id, canonical_name) VALUES ('p', 'P')")
    start_run(c, "test", "pytest", "manual", "none")
    c.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    c.close()
    return path


@pytest.fixture
def db(empty, tmp_path) -> Path:
    return Path(shutil.copy(empty, tmp_path / "knowledge.db"))


@pytest.fixture
def two(db):
    a, b = connect(db), connect(db)
    yield a, b
    a.close()
    b.close()


def new_card(c: sqlite3.Connection, subject: str) -> int:
    return cards._insert_card(c, make_card(subject=subject, conditions=[], aliases=[], terms=["gap"]), 1)


def exact(c: sqlite3.Connection, v: embed.Vectors, text: str, model: str = MODEL) -> dict[str, float]:
    """What a search has to find, straight from the table: every row with a vector and its cosine."""
    q = v.embed([text], query=True)[0]
    return {r[0]: float(np.frombuffer(r[1], dtype=np.float32) @ q) for r in c.execute("SELECT ref, vector FROM embeddings WHERE kind = 'card' AND model = ? AND length(vector) = ?", (model, 4 * len(q)))}


def agree(c: sqlite3.Connection, v: embed.Vectors, text: str = "gap breakout", rule: str = "SRH-R2") -> None:
    want = exact(c, v, text)
    got = v.search(c, text, ("card",), 10_000)
    assert {h["ref"] for h in got} == set(want), f"{rule}: other rows than the table has"
    assert all(abs(h["score"] - want[h["ref"]]) < 1e-5 for h in got), f"{rule}: an old vector was scored"
    assert [h["ref"] for h in got] == [h["ref"] for h in sorted(got, key=lambda h: (-h["score"], h["ref"]))]


STEPS = st.lists(st.tuples(st.sampled_from(["add", "edit", "retire", "back", "sync", "sync one", "write", "replace", "again", "delete", "rename", "roll back", "both"]),
                           st.integers(0, 1), st.integers(0, 10**6)), min_size=1, max_size=14)


def apply(c: sqlite3.Connection, other: sqlite3.Connection, v: embed.Vectors, op: str, n: int) -> None:
    """One step of a history, on connection `c`."""
    r = random.Random(n)
    text = " ".join(r.choices(WORDS, k=3))
    active = [x[0] for x in c.execute("SELECT id FROM knowledge_cards WHERE status = 'active' ORDER BY id")]
    rows = [x[0] for x in c.execute("SELECT ref FROM embeddings WHERE kind = 'card' AND model = ? ORDER BY ref", (MODEL,))]
    blob = v.embed([text])[0].tobytes()
    if op == "add":
        for _ in range(1 + n % 3):
            new_card(c, text)
    elif op == "edit" and active:
        with transaction(c):
            cards._set_cols(c, r.choice(active), {"subject": text})
    elif op == "retire" and active:
        cards.retire_card(c, r.choice(active), "test", 1)
    elif op == "back":
        gone = [x[0] for x in c.execute("SELECT MAX(h.id) FROM card_history h JOIN knowledge_cards k ON k.id = h.card_id WHERE k.status <> 'active' AND h.reason LIKE 'retire%' GROUP BY h.card_id")]
        if gone:
            cards.undo(c, r.choice(gone), 1)
    elif op == "sync":
        v.sync(c, ["card"])
    elif op == "sync one":
        v.sync(c, ["card"], 1)
    elif op == "write" and rows:
        c.execute("UPDATE embeddings SET vector = ? WHERE kind = 'card' AND ref = ?", (blob, r.choice(rows)))
    elif op == "replace" and rows:
        c.execute("INSERT OR REPLACE INTO embeddings (kind, ref, model, dim, text_hash, vector) VALUES ('card', ?, ?, 512, 'x', ?)", (r.choice(rows), MODEL, blob))
    elif op == "again" and rows:
        ref = r.choice(rows)
        c.execute("DELETE FROM embeddings WHERE kind = 'card' AND ref = ?", (ref,))
        c.execute("INSERT INTO embeddings (kind, ref, model, dim, text_hash, vector) VALUES ('card', ?, ?, 512, 'x', ?)", (ref, MODEL, blob))
    elif op == "delete" and rows:
        c.execute("DELETE FROM embeddings WHERE kind = 'card' AND ref = ?", (r.choice(rows),))
    elif op == "rename" and rows:
        c.execute("UPDATE OR IGNORE embeddings SET ref = ? WHERE kind = 'card' AND ref = ?", (str(1000 + n), r.choice(rows)))
    elif op == "roll back" and rows:
        c.execute("BEGIN IMMEDIATE")
        c.execute("UPDATE embeddings SET vector = ? WHERE kind = 'card' AND ref = ?", (blob, r.choice(rows)))
        c.execute("DELETE FROM embeddings WHERE kind = 'card' AND ref = ?", (r.choice(rows),))
        agree(c, v)  # its own rows, before they are rolled back
        c.execute("ROLLBACK")
    elif op == "both" and rows:  # each connection writes, and no search in between
        for x in (c, other):
            x.execute("UPDATE embeddings SET vector = ? WHERE kind = 'card' AND ref = ?", (v.embed([f"{text} {x is c}"])[0].tobytes(), r.choice(rows)))


def numbers(c: sqlite3.Connection) -> dict[str, tuple[int, bytes, str]]:
    return {r[0]: (r[1], r[2], r[3]) for r in c.execute("SELECT ref, seq, vector, text_hash FROM embeddings")}


@settings(max_examples=CASES, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(steps=STEPS)
def test_srh_r1_r2_r3_any_history_from_two_connections(empty, tmp_path_factory, steps):
    path = Path(shutil.copy(empty, tmp_path_factory.mktemp("history") / "knowledge.db"))
    conns = connect(path), connect(path)
    try:
        v, late = hashing(), hashing()  # `late` is asked only at the end, after having loaded the start
        for i in range(4):
            new_card(conns[0], " ".join(random.Random(i).choices(WORDS, k=3)))
        v.sync(conns[0], ["card"])
        agree(conns[1], late)
        for op, who, n in steps:
            before, top = numbers(conns[0]), conns[0].execute("SELECT MAX(seq) FROM vector_log").fetchone()[0]
            apply(conns[who], conns[1 - who], v, op, n)
            after = numbers(conns[0])
            written = [ref for ref in after if after[ref] != before.get(ref)]
            assert all(after[ref][0] > top for ref in written), "SRH-R1: a row was written without a new number"
            assert len({x[0] for x in after.values()}) == len(after), "SRH-R1: two rows with one number"
            assert op != "retire" or all(after[ref][1] == b"" for ref in written), "SRH-R3: an ended card kept its vector"
            for c in conns:
                agree(c, v)
        for c in conns:
            agree(c, late)
        v.sync(conns[0], ["card"])
        for c in conns:
            agree(c, v)
            active = {str(r[0]) for r in c.execute("SELECT id FROM knowledge_cards WHERE status = 'active'")}
            assert {h["ref"] for h in v.search(c, "gap", ("card",), 10_000)} == active, "SRH-R3: after a sync exactly the active cards are hits"
            assert embed.status(c, v)["kinds"]["card"] == {"embedded": len(active), "pending": 0}, "SRH-R3: another row was counted"
    finally:
        for c in conns:
            c.close()


def test_srh_r3_an_ended_card_keeps_its_row_and_comes_back(two):
    a, b = two
    v = hashing()
    one, other = new_card(a, "gap breakout"), new_card(a, "margin yield")
    a.execute("INSERT INTO contents (id, platform, content_type, title) VALUES ('web:1', 'web', 'article', 't')")
    a.execute("INSERT INTO card_citations (card_id, content_id, segment_seq, quote) VALUES (?, 'web:1', 0, 'gap')", (one,))  # without a quote it could not come back
    v.sync(a, ["card"])
    assert [h["ref"] for h in v.search(b, "gap breakout", ("card",), 5)] == [str(one), str(other)]
    cards.retire_card(a, one, "test", 1)
    assert a.execute("SELECT length(vector) FROM embeddings WHERE ref = ?", (str(one),)).fetchone()[0] == 0
    assert [h["ref"] for h in v.search(b, "gap breakout", ("card",), 5)] == [str(other)]
    assert embed.status(b, v)["kinds"]["card"] == {"embedded": 1, "pending": 0} and v.sync(a, ["card"])["kinds"]["card"] == {"embedded": 0, "remaining": 0}
    cards.retire_card(a, other, "test", 1)
    assert not embed.has_vectors(b, "card", v) and v.search(b, "gap", ("card",), 5) == []
    cards.undo(a, a.execute("SELECT id FROM card_history WHERE card_id = ? ORDER BY id", (one,)).fetchone()[0], 1)
    assert embed.status(b, v)["kinds"]["card"] == {"embedded": 0, "pending": 1}
    assert v.sync(a, ["card"])["kinds"]["card"] == {"embedded": 1, "remaining": 0}
    assert [h["ref"] for h in v.search(b, "gap breakout", ("card",), 5)] == [str(one)]


def test_a_card_ended_by_other_code_is_no_hit(two):
    a, b = two
    v = hashing()
    ids = [new_card(a, "gap breakout") for _ in range(130)]
    v.sync(a, ["card"])
    a.executemany("UPDATE knowledge_cards SET status = 'retired' WHERE id = ?", [(i,) for i in ids[:120]])
    for mode in ("semantic", "hybrid", "lexical"):
        r = cards.search_cards(b, None, "gap breakout", 50, mode, None, v)
        assert {x["card"]["id"] for x in r["results"]} == set(ids[120:]), mode


def test_the_numbers_of_two_writers_at_once(db):
    """SRH-R1 with four connections that write at the same time while others read (SRH-R2)."""
    c = connect(db)
    for i in range(40):
        new_card(c, f"gap {WORDS[i % 8]}")
    v = hashing()
    v.sync(c, ["card"])
    top = c.execute("SELECT MAX(seq) FROM vector_log").fetchone()[0]
    wrong: list[BaseException] = []
    stop = threading.Event()

    def run(work) -> None:
        mine = connect(db)
        try:
            work(mine)
        except BaseException as e:  # noqa: BLE001 - told to the test
            wrong.append(e)
        finally:
            mine.close()

    def write(mine: sqlite3.Connection) -> None:
        r = random.Random(threading.get_ident())
        for _ in range(40):
            mine.execute("UPDATE embeddings SET vector = ? WHERE kind = 'card' AND ref = ?", (v.embed([" ".join(r.choices(WORDS, k=3))])[0].tobytes(), str(r.randint(1, 40))))

    def read(mine: sqlite3.Connection) -> None:
        seen = 0
        while not stop.is_set():
            mine.execute("BEGIN")
            agree(mine, v)
            now = mine.execute("SELECT MAX(seq) FROM vector_log").fetchone()[0]
            mine.execute("COMMIT")
            assert now >= seen
            seen = now
            v.search(mine, "gap", ("card",), 5)

    writers, readers = [threading.Thread(target=run, args=(write,)) for _ in range(4)], [threading.Thread(target=run, args=(read,)) for _ in range(3)]
    for t in writers + readers:
        t.start()
    for t in writers:
        t.join()
    stop.set()
    for t in readers:
        t.join()
    assert not wrong, wrong
    assert c.execute("SELECT MAX(seq) FROM vector_log").fetchone()[0] == top + 160
    agree(c, v)
    c.close()


def test_another_process_writes_a_card(repo, conn, run_id):
    v = hashing()
    first = new_card(conn, "margin yield")
    v.sync(conn, ["card"])
    assert [h["ref"] for h in v.search(conn, "gap breakout", ("card",), 5)] == [str(first)]
    code = "import json, sys\nfrom fsh.core import cards, embed\nfrom fsh.core.db import connect\nc = connect(sys.argv[1])\ncards._insert_card(c, json.loads(sys.argv[2]), 1)\nembed.sync(c)"
    card = json.dumps(make_card(subject="gap breakout", terms=["gap"]))
    subprocess.run([sys.executable, "-c", code, str(repo / "data" / "knowledge.db"), card], cwd=ROOT, check=True, env=clean_env(), timeout=60)
    assert [h["ref"] for h in v.search(conn, "gap breakout", ("card",), 5)] == [str(first + 1), str(first)]


@pytest.mark.parametrize("more", [False, True])
@pytest.mark.parametrize("how", ["new file", "same connection"])
def test_a_restored_backup_with_lower_numbers(db, tmp_path, how, more):
    c = connect(db)
    v = hashing()
    for i in range(6):
        new_card(c, WORDS[i])
    v.sync(c, ["card"])
    backup(c, tmp_path / "old.db")
    for i in range(3):
        c.execute("UPDATE embeddings SET vector = ? WHERE ref = ?", (v.embed(["yield"])[0].tobytes(), str(i + 1)))
    agree(c, v)
    if how == "new file":
        c.close()
        for f in db.parent.glob("knowledge.db*"):
            f.unlink()
        shutil.copy(tmp_path / "old.db", db)
        c = connect(db)
    else:
        old = sqlite3.connect(tmp_path / "old.db")
        old.backup(c)
        old.close()
    if more:  # as many numbers as before, and more: the same ones, for other rows
        for i in range(5):
            c.execute("UPDATE embeddings SET vector = ? WHERE ref = ?", (v.embed(["trend"])[0].tobytes(), str(i % 2 + 4)))
    agree(c, v)
    c.close()


def test_two_databases_and_two_models(two, empty, tmp_path):
    a, _ = two
    v = hashing()
    new_card(a, "gap breakout")
    v.sync(a, ["card"])
    other = connect(shutil.copy(empty, tmp_path / "other.db"))
    for w in ("margin", "yield"):
        new_card(other, w)
    v.sync(other, ["card"])
    for _ in range(2):
        for c in (a, other):
            agree(c, v)
    other.close()

    class Named(embed.Vectors):
        def __init__(self) -> None:
            super().__init__("hashing", "", "")
            self.model = "another-model"
    w = Named()
    assert w.search(a, "gap", ("card",), 5) == [] and w.sync(a, ["card"])["kinds"]["card"] == {"embedded": 1, "remaining": 0}
    a.execute("UPDATE embeddings SET vector = ? WHERE model = 'another-model'", (w.embed(["yield"])[0].tobytes(),))
    assert exact(a, w, "yield", "another-model")["1"] == pytest.approx(w.search(a, "yield", ("card",), 5)[0]["score"])
    agree(a, v)
    assert a.execute("SELECT COUNT(*) FROM embeddings").fetchone()[0] == 2  # the vectors of the other model stay


def test_only_and_limit(two):
    a, _ = two
    v = hashing()
    ids = [str(new_card(a, " ".join(random.Random(i).choices(WORDS, k=3)))) for i in range(60)]
    v.sync(a, ["card"])
    everything = [h["ref"] for h in v.search(a, "gap stop", ("card",), 60)]
    assert sorted(everything) == sorted(ids)
    for some in (ids[:7], [], ["no-such"], [*ids[50:], "no-such", ids[50]], set(ids)):
        for limit in (1, 5, 100):
            assert [h["ref"] for h in v.search(a, "gap stop", ("card",), limit, some)] == [r for r in everything if r in some][:limit]
    assert v.search(a, "gap stop", ("card",), 0) == []


def test_more_rows_than_one_block(two, monkeypatch):
    monkeypatch.setattr(embed, "BLOCK", 7)
    a, b = two
    v = hashing()
    for i in range(30):
        new_card(a, " ".join(random.Random(i).choices(WORDS, k=3)))
    v.sync(a, ["card"], 20)
    agree(b, v)
    held = v._kinds["card"]
    blocks = [m.copy() for m, _ in held.blocks]
    v.sync(a, ["card"])
    cards.retire_card(a, 3, "test", 1)
    agree(b, v)
    now = v._kinds["card"]
    assert all((x == y).all() for (x, _), y in zip(held.blocks, blocks)), "a snapshot that another thread reads was changed"
    assert now.blocks[1] is held.blocks[1] and now.blocks[0] is not held.blocks[0]


SYNC = """
import sys, time
from fsh.core import embed
from fsh.core.db import connect
v = embed.Vectors("hashing", "", "")
real = v.embed
def slow(texts, **kw):
    time.sleep(0.3)
    return real(texts, **kw)
v.embed = slow
v.sync(connect(sys.argv[1]), ["card"])
"""


def test_srh_r4_a_killed_sync_goes_on_where_it_was(db):
    c = connect(db)
    with transaction(c):
        for i in range(900):
            new_card(c, f"{WORDS[i % 8]} number {i}")
    p = subprocess.Popen([sys.executable, "-c", SYNC, str(db)], cwd=ROOT, env=clean_env())
    try:
        until = time.monotonic() + 60
        while (n := c.execute("SELECT COUNT(*) FROM embeddings").fetchone()[0]) == 0 and time.monotonic() < until:
            time.sleep(0.02)
    finally:
        p.send_signal(signal.SIGKILL)
        p.wait()
    done = c.execute("SELECT COUNT(*) FROM embeddings").fetchone()[0]
    assert n and done % 256 == 0 and 0 < done < 900
    before = numbers(c)
    v = hashing()
    assert v.sync(c, ["card"])["kinds"]["card"] == {"embedded": 900 - done, "remaining": 0}
    after = numbers(c)
    assert len(after) == 900 == len({x[0] for x in after.values()}) and all(after[r] == before[r] for r in before), "SRH-R4: lost, double or written again"
    agree(c, v)
    c.close()


def test_a_text_that_changes_while_it_is_embedded_is_left_for_the_next_sync(two):
    a, b = two
    one, two_, three = (new_card(a, w) for w in WORDS[:3])
    v = hashing()
    real = v.embed

    def meanwhile(texts, **kw):
        b.execute("UPDATE knowledge_cards SET subject = 'margin yield' WHERE id = ?", (one,))
        cards.retire_card(b, two_, "test", 1)
        return real(texts, **kw)
    v.embed = meanwhile
    assert v.sync(a, ["card"])["kinds"]["card"] == {"embedded": 1, "remaining": 2}
    v.embed = real
    assert v.sync(a, ["card"])["kinds"]["card"] == {"embedded": 1, "remaining": 0}
    assert {h["ref"] for h in v.search(b, "margin yield", ("card",), 5)} == {str(one), str(three)}


# --- search without usable vectors, or without the right to write ----------------------------------------------------

def test_vectors_of_an_old_model_stay_and_search_says_what_to_do(two):
    a, b = two
    new_card(a, "gap breakout")
    hashing().sync(a, ["card"])
    a.execute("UPDATE embeddings SET model = 'old-model'")
    v = hashing()
    for mode in ("auto", "hybrid", "semantic"):
        r = search.search(b, "gap breakout", types=["cards"], mode=mode, vectors=v)
        assert r["total"] == 1 and [w for w in r["warnings"] if "old-model" in w and "fsh kb embed sync" in w], (mode, r["warnings"])
    assert search.search(b, "gap breakout", types=["cards"], mode="lexical", vectors=v)["warnings"] == []
    v.sync(a, ["card"])
    r = search.search(b, "gap breakout", types=["cards"], vectors=v)
    assert r["mode"] == "hybrid" and r["warnings"] == [] and a.execute("SELECT COUNT(*) FROM embeddings WHERE model = 'old-model' AND length(vector) > 0").fetchone()[0] == 1
    assert embed.status(b, v)["other_models"] == [{"model": "old-model", "kind": "card", "n": 1}]


def test_a_database_that_is_not_migrated_yet_works_as_before(tmp_path):
    seven = tmp_path / "migrations"
    shutil.copytree(ROOT / "migrations", seven, ignore=shutil.ignore_patterns("008*", "__pycache__"))
    c = connect(tmp_path / "seven.db")
    migrations.migrate(c, seven)
    start_run(c, "test", "pytest", "manual", "none")
    for w in ("gap breakout", "margin yield"):
        new_card(c, w)
    v = hashing()
    assert search.search(c, "gap breakout", vectors=v)["mode"] == "lexical"
    assert v.sync(c, ["card"])["kinds"]["card"] == {"embedded": 2, "remaining": 0}
    agree(c, v)
    c.execute("UPDATE embeddings SET vector = ? WHERE ref = '1'", (v.embed(["yield"])[0].tobytes(),))
    agree(c, v)  # nothing tells what changed, so everything is loaded again
    r = search.search(c, "gap breakout", vectors=v)
    assert r["mode"] == "hybrid" and r["warnings"] == []
    c.execute("DROP INDEX idx_citations_person_card")  # 013 stands in for a later one here, and has both already
    c.execute("DROP INDEX idx_links_to")
    migrations.migrate(c, ROOT / "migrations")
    agree(c, v)
    c.close()


def test_a_read_only_connection_searches_everything(db):
    c = connect(db)
    v = hashing()
    new_card(c, "gap breakout")
    c.execute("INSERT INTO contents (id, platform, content_type, title, language) VALUES ('web:1', 'web', 'article', 't', 'en')")
    c.execute("INSERT INTO content_segments (content_id, seq, kind, locator_json, text) VALUES ('web:1', 0, 'paragraph', '{}', 'the gap and the breakout')")
    v.sync(c, ["card", "segment", "person"])
    c.execute("DELETE FROM common_words")
    ro = sqlite3.connect(f"file:{db}?mode=ro", uri=True, isolation_level=None)
    ro.row_factory = sqlite3.Row
    for mode in ("auto", "lexical", "semantic"):
        assert {"cards", "contents"} <= {h["type"] for h in search.search(ro, "gap breakout", mode=mode, vectors=v)["results"]}
    c.execute("UPDATE embeddings SET vector = ? WHERE kind = 'card'", (v.embed(["yield"])[0].tobytes(),))
    agree(ro, v)
    ro.close()
    c.close()
