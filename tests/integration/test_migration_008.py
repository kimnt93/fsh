"""Migration 008: the change counter of the vectors, the list of common words, two indexes."""

from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path

import pytest

from fsh.core import embed, migrations
from fsh.core.db import connect

ROOT = Path(__file__).resolve().parents[2]
NEW = {"vector_log", "common_words", "idx_embeddings_seq", "idx_embeddings_live", "idx_citations_person_card", "idx_links_to",
       "embeddings_seq_ai", "embeddings_seq_au", "embeddings_seq_ad"}


def things(c: sqlite3.Connection) -> dict[str, str]:
    return {r[0]: r[1] for r in c.execute("SELECT name, sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'")}


@pytest.fixture
def seven(tmp_path):
    """A database of version 7 with rows."""
    d = tmp_path / "migrations"
    shutil.copytree(ROOT / "migrations", d, ignore=shutil.ignore_patterns("008*", "010*", "011*", "__pycache__"))
    c = connect(tmp_path / "home" / "knowledge.db")
    migrations.migrate(c, d)
    for i in range(3):
        c.execute("INSERT INTO embeddings (kind, ref, model, dim, text_hash, vector) VALUES ('card', ?, 'm', 1, 'h', ?)", (str(i), bytes([i, 0, 0, 0])))
    c.execute("INSERT INTO persons (id, canonical_name) VALUES ('p', 'P')")
    yield c, d
    c.close()


def test_it_adds_only_its_own_things_and_keeps_every_row(seven, tmp_path):
    c, d = seven
    shutil.copy(ROOT / "migrations" / "008_search_index.sql", d)
    before, rows = things(c), [tuple(r) for r in c.execute("SELECT * FROM embeddings ORDER BY ref")]
    assert max(migrations.applied_versions(c)) == 7
    res = migrations.migrate(c, d)
    after = things(c)
    assert res["applied"] == ["008_search_index"] and set(after) - set(before) == NEW and set(before) <= set(after)
    assert {k for k in before if before[k] != after[k]} == {"embeddings"} and "seq INTEGER NOT NULL DEFAULT 0" in after["embeddings"]
    assert [tuple(r)[:-1] for r in c.execute("SELECT * FROM embeddings ORDER BY ref")] == rows and {r[0] for r in c.execute("SELECT seq FROM embeddings")} == {0}
    # a backup of version 7 was taken first, and can be opened
    old = sqlite3.connect(res["backups"][0])
    assert len(res["backups"]) == 1 and [tuple(r) for r in old.execute("SELECT * FROM embeddings ORDER BY ref")] == rows and "vector_log" not in things(old)
    old.close()
    assert migrations.migrate(c, d)["applied"] == []


def test_every_way_to_write_a_vector_takes_the_next_number(seven):
    c, _ = seven
    migrations.migrate(c, ROOT / "migrations")

    def seqs() -> dict[str, int]:
        return {r[0]: r[1] for r in c.execute("SELECT ref, seq FROM embeddings")}
    start = c.execute("SELECT MAX(seq) FROM vector_log").fetchone()[0]
    c.execute("UPDATE embeddings SET vector = x'01020304' WHERE ref IN ('0', '1')")
    assert sorted(seqs().values()) == [0, start + 1, start + 2]
    c.execute("INSERT INTO embeddings (kind, ref, model, dim, text_hash, vector) VALUES ('card', '9', 'm', 1, 'h', x'')")
    assert seqs()["9"] == start + 3
    c.execute("INSERT OR REPLACE INTO embeddings (kind, ref, model, dim, text_hash, vector) VALUES ('card', '9', 'm', 1, 'h', x'')")
    assert seqs()["9"] == start + 4
    c.execute("INSERT INTO embeddings (kind, ref, model, dim, text_hash, vector) VALUES ('card', '9', 'm', 1, 'h', x'') ON CONFLICT DO UPDATE SET vector = x'01'")
    assert seqs()["9"] == start + 5
    c.execute("DELETE FROM embeddings WHERE ref = '9'")
    assert tuple(c.execute("SELECT seq, kind, ref, model FROM vector_log ORDER BY seq DESC LIMIT 1").fetchone()) == (start + 6, "card", "9", "m")
    c.execute("BEGIN")
    c.execute("UPDATE embeddings SET vector = x'05' WHERE ref = '2'")
    c.execute("ROLLBACK")
    assert seqs()["2"] == 0 and c.execute("SELECT MAX(seq) FROM vector_log").fetchone()[0] == start + 6
    c.execute("UPDATE embeddings SET ref = '7' WHERE ref = '2'")
    assert seqs()["7"] == start + 8 and c.execute("SELECT ref FROM vector_log WHERE seq = ?", (start + 7,)).fetchone()[0] == "2"
    assert len({r[0] for r in c.execute("SELECT mark FROM vector_log")}) == start + 8


def test_an_empty_database_and_numbers_that_come_later(tmp_path):
    """Another package may bring 009 before 008 is there: the runner applies what is missing."""
    d = tmp_path / "migrations"
    shutil.copytree(ROOT / "migrations", d, ignore=shutil.ignore_patterns("008*", "010*", "011*", "__pycache__"))
    (d / "009_other.sql").write_text("CREATE TABLE other (id INTEGER);", encoding="utf-8")
    c = connect(tmp_path / "a.db")
    assert migrations.migrate(c, d)["backups"] == [] and max(migrations.applied_versions(c)) == 9
    shutil.copy(ROOT / "migrations" / "008_search_index.sql", d)
    assert migrations.migrate(c, d)["applied"] == ["008_search_index"]
    (d / "009_other.sql").unlink()
    fresh = connect(tmp_path / "b.db")
    migrations.migrate(fresh, d)
    assert things(fresh) == {k: v for k, v in things(c).items() if k != "other"}
    for x in (c, fresh):
        assert embed.has_vectors(x) is False and x.execute("SELECT COUNT(*), MIN(kind) FROM vector_log").fetchone()[0] == 1
        x.close()


@pytest.mark.parametrize("sql, index", [
    ("SELECT ref, vector FROM embeddings WHERE model = 'm' AND kind = 'card' AND seq > 5", "idx_embeddings_seq"),
    ("SELECT 1 FROM embeddings WHERE kind = 'card' AND model = 'm' AND length(vector) > 0 LIMIT 1", "idx_embeddings_live"),
    ("SELECT person_id, COUNT(DISTINCT card_id) FROM card_citations WHERE person_id = 'p' GROUP BY person_id", "idx_citations_person_card"),
    ("SELECT from_card FROM card_links WHERE to_card = 1", "idx_links_to"),
])
def test_the_indexes_are_used(conn, sql, index):
    assert index in " ".join(r["detail"] for r in conn.execute(f"EXPLAIN QUERY PLAN {sql}"))
