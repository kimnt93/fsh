"""Merge and undo on the real tables: MRG-R1 to MRG-R5 of `logic.json`. Every person, account and id here is invented."""

from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
from typing import Any

import pytest
from hypothesis import strategies as st

from fsh.core import evidence, migrations, person_merge, persons
from fsh.core.db import connect, tables
from fsh.core.output import CliError
from logic import merge_adapter, saved
from logic.every import every
from tests import stores
from tests.conftest import clean_env, old_database
from tests.integration.old_answers import by_an_agent

ORCID, OTHER_ORCID = "0099-0000-0000-0011", "0099-0000-0000-0038"
WHO = ("ada", "ada-two", "ben", "cleo")


def new_db() -> sqlite3.Connection:
    c = stores.memory(ready=True)
    c.executemany("INSERT INTO persons (id, canonical_name, updated_at) VALUES (?, ?, '2026-01-01T00:00:00Z')", [("ada", "Ada Example"), ("ada-two", "A. Example"), ("ben", "Ben Sample"), ("cleo", "Cleo Invented")])
    c.execute("INSERT INTO contents (id, platform, content_type, title) VALUES ('web:page:0', 'web', 'article', 'Zero')")
    c.execute("INSERT INTO knowledge_cards (id, card_version, kind, domain, category, subject, claim, terms_json, evidence_level, transformer_version, produced_by) "
              "VALUES (1, 1, 'rule', 'trading_strategy', 'trade_management', 's', 'c', '[\"t\"]', 'claimed', 't', 'p')")
    return c


@pytest.fixture(scope="module")
def empty():
    c = new_db()
    yield c
    c.close()


def copy_of(db: sqlite3.Connection) -> sqlite3.Connection:
    return stores.copy_of(db)


@pytest.fixture
def db(empty):
    c = copy_of(empty)
    yield c
    c.close()


def tried(call: Any, *args: Any, **kw: Any) -> Any:
    try:
        return call(*args, **kw)
    except CliError as e:
        return e


# One new row of each table for a person; `n` makes it another thing, the same `n` the same thing.
ROWS = {
    "contents": lambda n, p: ("INSERT INTO contents (id, platform, content_type, person_id) VALUES (?, 'web', 'article', ?)", (f"web:page:{n}-{p}", p)),
    "sources": lambda n, p: ("INSERT INTO sources (id, platform, kind, person_id) VALUES (?, 'rss', 'feed', ?)", (f"rss:feed:{n}-{p}", p)),
    "content_segments": lambda n, p: ("INSERT INTO content_segments (content_id, seq, kind, locator_json, text, person_id) VALUES ('web:page:0', (SELECT COALESCE(MAX(seq), 0) + 1 FROM content_segments), 'text', '{}', ?, ?)", (f"text {n}", p)),
    "card_citations": lambda n, p: ("INSERT INTO card_citations (card_id, content_id, segment_seq, quote, person_id) VALUES (1, 'web:page:0', (SELECT COALESCE(MAX(segment_seq), 0) + 1 FROM card_citations), ?, ?)", (f"quote {n}", p)),
    "mentions": lambda n, p: ("INSERT INTO mentions (content_id, subject, role, said_json, status, person_id, proof) VALUES ('web:page:0', ?, 'guest', '{}', 'linked', ?, 'same ORCID iD')", (f"called {n} {p}", p)),
    "person_aliases": lambda n, p: ("INSERT INTO person_aliases (alias_key, alias, platform, person_id) VALUES (?, ?, 'x', ?)", (f"{p}{n}", f"@{p}{n}", p)),
    "person_calls": lambda n, p: ("INSERT INTO person_calls (call, person_id) VALUES (?, ?)", (f"{n} {p}", p)),
    "person_decisions": lambda n, p: ("INSERT INTO person_decisions (review_id, answer, person_id, reason, quote, by) VALUES ((SELECT MIN(id) FROM person_reviews), 'same', ?, 'r', 'q', 'agent')", (p,)),
    "person_appearances": lambda n, p: ("INSERT INTO person_appearances (content_id, role, evidence, person_id) VALUES ('web:page:0', ?, ?, ?)", (persons.ROLES[n % 10], f"of {p}", p)),
    "person_links": lambda n, p: ("INSERT INTO person_links (url, kind, evidence, person_id) VALUES (?, 'website', ?, ?)", (f"https://{n}.example", f"of {p}", p)),
    "person_images": lambda n, p: ("INSERT INTO person_images (source_url, path, sha256, person_id) VALUES ('https://img.example', ?, ?, ?)", (f"data/{p}", f"{n}", p)),
    "person_skills": lambda n, p: ("INSERT INTO person_skills (skill_name, category, title, content_markdown, source_card_ids_json, produced_by, person_id) VALUES (?, 'overview', ?, 'text', '[]', 'p', ?)", (f"book {n}", f"of {p}", p)),
    "person_names": lambda n, p: ("INSERT INTO person_names (name, person_id) VALUES (?, ?)", (f"Name {n}", p)),
    "name_words": lambda n, p: ("INSERT INTO name_words (word, name, person_id) VALUES (?, ?, ?)", (f"name{n}", f"Name {n}", p))}


def give(db: sqlite3.Connection, table: str, n: int, p: str) -> None:
    db.execute("INSERT INTO person_reviews (kind, subject) SELECT 'mention', 'old' WHERE NOT EXISTS (SELECT 1 FROM person_reviews)")
    sql, values = ROWS[table](n, p)
    try:
        db.execute(sql, values)
    except sqlite3.IntegrityError as e:  # they have this one already
        assert "UNIQUE" in str(e), (table, e)


def everything(db: sqlite3.Connection) -> dict[str, dict[str, Any]]:
    """Every row of every table that a merge may touch, by its key: its person apart from the rest."""
    out: dict[str, dict[str, Any]] = {}
    for table, key in person_merge.MOVES.items():
        rows = [dict(r) for r in db.execute(f'SELECT * FROM "{table}"')]
        # A name is a row for each person, so there the person is part of what the row is.
        out[table] = {json.dumps([r[c] for c in key] + ([r["person_id"]] if table in ("person_names", "name_words") else [])): (r.pop("person_id"), r) for r in rows}
    return out


def the_rest(db: sqlite3.Connection, *but: str) -> dict[str, list[tuple]]:
    """All other tables, whole; a word index by what it finds."""
    skip = {*person_merge.MOVES, "person_merges", "person_merge_rows", "sqlite_sequence", "persons", *but}
    names = [t for t in tables(db) if t not in skip and "_fts" not in t]
    return {n: sorted(map(tuple, db.execute(f'SELECT * FROM "{n}"')), key=repr) for n in names}


def owner_rows(db: sqlite3.Connection, table: str, p: str) -> int:
    return db.execute(f"SELECT COUNT(*) FROM {table} WHERE person_id = ?", (p,)).fetchone()[0]


# --- MRG-R1 ---------------------------------------------------------------------------------------------------------------------------

THINGS = st.lists(st.tuples(st.sampled_from(sorted(ROWS)), st.integers(0, 3), st.sampled_from(WHO)), max_size=30)
ALL_THINGS = [(t, n, p) for t in sorted(ROWS) for n, p in ((0, "ada"), (1, "ada"), (1, "ada-two"), (2, "ada-two"), (0, "ben"))]  # number 1 is the same for both


def test_mrg_r1_every_row_belongs_to_the_other_and_nothing_else_changes(empty):
    def play(things: list[tuple[str, int, str]]) -> None:
        db = copy_of(empty)
        try:
            for thing in things:
                give(db, *thing)
            before, rest = everything(db), the_rest(db)
            assert set(before) == set(ROWS), "MRG-R1: a table with rows of a person is left out"  # said here on its own: `everything` asks the code which ones there are
            people = {r["id"]: dict(r) for r in db.execute("SELECT * FROM persons")}
            done = person_merge.merge(db, "ada", "ada-two", None, "owner")
            after = everything(db)
            for table, rows in before.items():
                same = person_merge.SAME.get(table)
                theirs = {tuple(r[c] for c in same) for p, r in rows.values() if p == "ada-two"} if same else set()
                moved = 0
                for key, (p, r) in rows.items():
                    kept = p == "ada" and same is not None and tuple(r[c] for c in same) in theirs
                    want = "ada-two" if p == "ada" and not kept else p
                    now = json.dumps([*json.loads(key)[:-1], want]) if table in ("person_names", "name_words") else key
                    assert after[table].get(now) == (want, r), f"MRG-R1: {table} {key} of {p}: expected {(want, r)}, got {after[table].get(now)}"
                    assert persons.resolve_id(db, want) == ("ada-two" if p == "ada" else p), f"MRG-R1: {table} {key} does not count for the other"
                    moved += want != p
                assert len(after[table]) == len(rows) and done["moved"].get(table, 0) == moved, f"MRG-R1: {table}: {len(rows)} rows before, {len(after[table])} after, {done}"
            assert the_rest(db) == rest, "MRG-R1: another table has changed"
            now = {r["id"]: dict(r) for r in db.execute("SELECT * FROM persons")}
            assert {k: v for k, v in now.items() if k != "ada"} == {k: v for k, v in people.items() if k != "ada"}, "MRG-R1: another record has changed"
            assert {k for k in now["ada"] if now["ada"][k] != people["ada"][k]} == {"status", "merged_into", "updated_at"}, "MRG-R1"
        finally:
            db.close()
    every(st.tuples(THINGS), (ALL_THINGS,), at_once=1)(play)()


def test_mrg_r1_9_and_18_quotes_are_27(db):
    for n in range(9):
        give(db, "card_citations", n, "ada")
    for n in range(18):
        give(db, "card_citations", n, "ada-two")
    give(db, "card_citations", 1, "cleo")
    person_merge.merge(db, "ada", "ada-two", None, "owner")
    assert [owner_rows(db, "card_citations", p) for p in WHO] == [0, 27, 0, 1], "MRG-R1"


def test_mrg_r1_the_name_and_the_proof_count_for_the_other_and_no_longer_after_the_undo(db):
    db.execute("UPDATE persons SET external_ids = ? WHERE id = 'ada'", (json.dumps({"orcid": ORCID}),))
    db.execute("INSERT INTO person_aliases (alias_key, alias, platform, person_id) VALUES ('ada_x', '@ada_x', 'x', 'ada')")
    for p, status in (("ada", "confirmed"), ("ada-two", "needs_review")):  # both have the page, and only for one it is settled
        db.execute("INSERT INTO person_links (url, kind, platform, handle, evidence, match_status, person_id) VALUES ('https://bsky.app/profile/ada', 'social', 'bluesky', 'ada', 'the site says so', ?, ?)", (status, p))
    said = ({"registry": {"orcid": ORCID}, "name": "Somebody"}, {"platform": "x", "handle": "ada_x"}, {"platform": "bluesky", "handle": "ada"})
    who = lambda: [persons.match(db, 1, given=[{"content_id": "web:page:0", "role": "guest", **m}])[0].get("person_id") for m in said]
    mid = person_merge.merge(db, "ada", "ada-two", None, "owner")["merge_id"]
    assert persons.candidates(db, name="Ada Example")[0]["person"]["id"] == "ada-two"
    assert who() == ["ada-two"] * 3, "MRG-R1: the iD, the account and the page of the first prove texts of the other"
    db.execute("DELETE FROM mention_keys")
    db.execute("DELETE FROM person_appearances")
    db.execute("DELETE FROM mentions")
    person_merge.undo(db, mid, None, "owner")
    assert who() == ["ada"] * 3, "MRG-R2: and after the undo the first one's again"


# --- MRG-R2, MRG-R3 and MRG-R4: any history -------------------------------------------------------------------------------------------

STEP = st.one_of(st.tuples(st.just("add"), st.sampled_from(sorted(ROWS)), st.integers(0, 3), st.sampled_from(WHO)), st.tuples(st.just("merge"), st.sampled_from(WHO), st.sampled_from(WHO)),
                 st.tuples(st.just("undo"), st.integers(0, 5)), st.tuples(st.just("give"), st.integers(0, 40), st.sampled_from(WHO)), st.tuples(st.just("drop"), st.integers(0, 40)))
ONE_OWNER = tuple(t for t in sorted(ROWS) if t not in person_merge.SAME)


def test_mrg_r2_r3_r4_any_history_of_merges_and_undos(empty):
    """`way` is what the test itself writes down: for each row the merges it went with, the newest last."""
    def play(steps: list[tuple]) -> None:
        db, way, merged = copy_of(empty), {}, []
        rows = lambda: {(t, k): p for t in ONE_OWNER for k, (p, _) in everything(db)[t].items()}
        lead = lambda p: next((lead(b) for _, a, b, live in merged if live and a == p), p)
        try:
            for n, step in enumerate(steps):
                before, said = rows(), f"{steps[:n + 1]}"
                if step[0] == "add":
                    give(db, *step[1:3], persons.resolve_id(db, step[3]))
                elif step[0] in ("give", "drop") and before:
                    table, key = sorted(before)[step[1] % len(before)]
                    where = " AND ".join(f"{c} = ?" for c in person_merge.MOVES[table])
                    if step[0] == "give":
                        db.execute(f"UPDATE {table} SET person_id = ? WHERE {where}", (persons.resolve_id(db, step[2]), *json.loads(key)))
                    elif table not in ("contents", "sources"):
                        if table == "card_citations":
                            db.execute("DELETE FROM quote_states WHERE citation_id = ?", json.loads(key))
                        db.execute(f"DELETE FROM {table} WHERE {where}", json.loads(key))
                elif step[0] == "merge":
                    _, a, b = step
                    got = tried(person_merge.merge, db, a, b, None, "owner")
                    here = next((m for m in merged if m[3] and m[1] == a), None)
                    if a == b or here and here[2] != b or not here and lead(b) != b:
                        assert isinstance(got, CliError) and rows() == before, f"MRG-R4: {said}: {got}"
                    elif here:
                        assert (got["merge_id"], got["moved"], got["status"]) == (here[0], {}, "unchanged") and rows() == before, f"MRG-R3: {said}: {got}"
                    else:
                        merged.append([got["merge_id"], a, b, True])
                        for r, p in before.items():
                            if p == a:
                                way.setdefault(r, []).append((got["merge_id"], a, b))
                        assert rows() == {r: b if p == a else p for r, p in before.items()}, f"MRG-R1: {said}"
                elif step[0] == "undo" and merged:
                    m = merged[step[1] % len(merged)]
                    got = person_merge.undo(db, m[0], None, "owner")
                    want = dict(before)
                    for r, went in way.items():
                        at = next((i for i, w in enumerate(went) if w[0] == m[0]), None)
                        if not m[3] or at is None:
                            continue
                        rest = went[at:]
                        if r in before and all(x[2] == y[1] for x, y in zip(rest, rest[1:])) and before[r] == rest[-1][2]:
                            want[r], way[r] = m[1], went[:at]
                        else:
                            way[r] = went[:at] + went[at + 1:]
                    m[3] = False
                    assert rows() == want, f"MRG-R2: {said}: {[(r, p, want[r]) for r, p in rows().items() if want[r] != p]}"
                    assert got["status"] == "undone" or got["moved_back"] == {}, f"MRG-R2: {said}: {got}"
                for p in WHO:
                    end = persons.resolve_id(db, p)
                    assert end == lead(p) and db.execute("SELECT status FROM persons WHERE id = ?", (end,)).fetchone()[0] == "active", f"MRG-R4: {said}: {p} leads to {end}"
                assert db.execute("SELECT COUNT(*) FROM person_merges").fetchone()[0] == len(merged), f"MRG-R3: {said}"
        finally:
            db.close()

    five = [("add", t, n, "ada") for t in ONE_OWNER[:3] for n in range(3)]
    every(st.tuples(st.lists(STEP, max_size=14)), ([*five, ("merge", "ada", "ada-two"), ("add", "contents", 9, "ada-two"), ("undo", 0), ("undo", 0)],), ([*five, ("merge", "ada", "ben"), ("merge", "ben", "cleo"), ("undo", 0), ("undo", 1)],),
          ([*five, ("merge", "ada", "ben"), ("merge", "ben", "cleo"), ("merge", "cleo", "ada-two"), ("undo", 1), ("undo", 0), ("undo", 2)],), ([*five, ("merge", "ada", "ben"), ("give", 0, "cleo"), ("merge", "cleo", "ben"), ("undo", 0)],),
          ([("merge", "ada", "ben"), ("merge", "ben", "ada"), ("merge", "ada", "ben"), ("undo", 0), ("merge", "ben", "ada")],), at_once=1)(play)()


def test_mrg_r2_9_go_back_and_2_later_ones_stay(db):
    for n in range(9):
        give(db, "card_citations", n, "ada")
    mid = person_merge.merge(db, "ada", "ada-two", None, "owner")["merge_id"]
    for n in range(2):
        give(db, "card_citations", n, "ada-two")
    done = person_merge.undo(db, mid, None, "owner")
    assert done["moved_back"] == {"card_citations": 9} and [owner_rows(db, "card_citations", p) for p in WHO[:2]] == [9, 2], f"MRG-R2: {done}"


def test_mrg_r2_an_undo_gives_every_table_back_as_it_was(db):
    for thing in ALL_THINGS:
        give(db, *thing)
    before, rest, people = everything(db), the_rest(db), [tuple(r) for r in db.execute("SELECT * FROM persons ORDER BY id")]
    mid = person_merge.merge(db, "ada", "ada-two", None, "owner")["merge_id"]
    assert everything(db) != before
    person_merge.undo(db, mid, None, "owner")
    assert everything(db) == before and the_rest(db) == rest and [tuple(r) for r in db.execute("SELECT * FROM persons ORDER BY id")] == people, "MRG-R2"
    assert [r[0] for r in db.execute("SELECT person_id FROM persons_fts WHERE persons_fts MATCH 'ada0'")] == ["ada"], "MRG-R2: the index of the names"


def test_mrg_r2_changed_deleted_and_given_away_rows(db):
    for n in range(4):
        give(db, "person_links", n, "ada")
    mid = person_merge.merge(db, "ada", "ada-two", None, "owner")["merge_id"]
    db.execute("UPDATE person_links SET label = 'new', match_status = 'rejected' WHERE url = 'https://0.example'")
    db.execute("DELETE FROM person_links WHERE url = 'https://1.example'")
    db.execute("UPDATE person_links SET person_id = 'cleo' WHERE url = 'https://2.example'")
    db.execute("INSERT INTO person_links (url, kind, evidence, person_id) VALUES ('https://1.example', 'website', 'found again', 'ada-two')")  # a new row in the place of the deleted one
    give(db, "person_links", 3, "ada")  # somebody wrote to the merged record itself: the row that would go back finds its place taken
    done = person_merge.undo(db, mid, None, "owner")
    now = {(r["url"], r["person_id"]): r["label"] for r in db.execute("SELECT * FROM person_links")}
    assert now == {("https://0.example", "ada"): "new", ("https://1.example", "ada-two"): None, ("https://2.example", "cleo"): None, ("https://3.example", "ada"): None, ("https://3.example", "ada-two"): None}, f"MRG-R2: {now}"
    assert done["moved_back"] == {"person_links": 1} and done["stays"] == {"person_links": 2}, f"MRG-R2: {done}"


def test_mrg_r2_what_was_decided_while_they_were_one_is_asked_again(db):
    asked = persons.match(db, 1, given=[{"content_id": "web:page:0", "role": "guest", "name": "Ada Example"}])[0]
    persons.decide(db, asked["review_id"], "same", "she says so", "", person="ada", by="owner")
    mid = person_merge.merge(db, "ada", "ada-two", None, "owner")["merge_id"]
    assert owner_rows(db, "person_decisions", "ada-two") == 1, "the decision moves with the person"
    persons.decide(db, asked["review_id"], "not-same", "no", "", person="ada-two", by="owner")
    persons.decide(db, asked["review_id"], "same", "yes, it is", "", person="ada-two", by="owner")
    done = person_merge.undo(db, mid, None, "owner")
    held = [tuple(r) for r in db.execute("SELECT person_id, reason FROM person_decisions WHERE removed_at IS NULL")]
    assert held == [("ada-two", "yes, it is")] and owner_rows(db, "mentions", "ada") + owner_rows(db, "mentions", "ada-two") == 1
    assert done.get("asked_again", []) == ([asked["review_id"]] if owner_rows(db, "mentions", "ada") else [])


def test_mrg_r2_a_merge_from_before_the_migration_cannot_be_undone_and_the_same_again_is_said(tmp_path):
    import shutil
    from pathlib import Path
    conn = connect(old_database(tmp_path / "knowledge.db"))
    folder = tmp_path / "migrations"
    shutil.copytree(Path(__file__).resolve().parents[2] / "migrations", folder, ignore=shutil.ignore_patterns("012*", "013*", "020*", "022*", "__pycache__"))
    migrations.migrate(conn, folder)
    conn.execute("INSERT INTO persons (id, canonical_name, status, merged_into) VALUES ('old-dup', 'Old', 'merged', 'example-swing-trader')")
    e = tried(person_merge.merge, conn, "old-dup", "example-swing-trader", None, "owner")
    assert isinstance(e, CliError) and "migrate" in e.hint
    assert isinstance(tried(person_merge.merges, conn), CliError)
    migrations.migrate(conn)
    got = person_merge.merge(conn, "old-dup", "example-swing-trader", None, "owner")
    assert got["merge_id"] is None and "cannot be undone" in got["note"]
    assert isinstance(e := tried(person_merge.undo, conn, 1, None, "owner"), CliError) and e.code == "NOT_FOUND"
    conn.close()


def test_mrg_r4_two_merges_at_once_make_no_circle(tmp_path):
    db = tmp_path / "k.db"
    stores.copy_to(new_db(), db)
    c = connect(db)
    worker = ("import sys; from fsh.core import db, person_merge; from fsh.core.output import CliError; c = db.connect(); print('ready', flush=True)\n"
              "for line in sys.stdin:\n  a, b = line.split()\n  try: print(person_merge.merge(c, a, b, None, 'owner')['status'], flush=True)\n  except CliError as e: print(e.code, flush=True)")
    both = [subprocess.Popen([sys.executable, "-c", worker], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=clean_env(FSH_DB=str(db))) for _ in range(2)]
    try:
        assert [p.stdout.readline().strip() for p in both] == ["ready"] * 2
        for _ in range(20):
            for p, line in zip(both, ("ada ada-two\n", "ada-two ada\n")):
                p.stdin.write(line)
                p.stdin.flush()
            assert sorted(p.stdout.readline().strip() for p in both) == ["CONFLICT", "merged"], "MRG-R4"
            assert len({persons.resolve_id(c, p) for p in ("ada", "ada-two")}) == 1, "MRG-R4"
            person_merge.undo(c, c.execute("SELECT MAX(id) FROM person_merges").fetchone()[0], None, "owner")
    finally:
        for p in both:
            p.kill()
            p.wait()
        c.close()


def test_mrg_r2_two_undos_at_once_give_back_once(tmp_path):
    db = tmp_path / "k.db"
    stores.copy_to(new_db(), db)
    c = connect(db)
    known(c, "ada", **SAME_ACCOUNT)
    c.execute("INSERT INTO person_aliases (alias_key, alias, person_id) VALUES ('ada of the test', 'Ada of the test', 'ada')")
    before = everything(c)
    worker = ("import sys; from fsh.core import db, person_merge; c = db.connect(); print('ready', flush=True)\n"
              "for line in sys.stdin: print(person_merge.undo(c, int(line), None, 'owner')['status'], flush=True)")
    both = [subprocess.Popen([sys.executable, "-c", worker], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=clean_env(FSH_DB=str(db))) for _ in range(2)]
    try:
        assert [p.stdout.readline().strip() for p in both] == ["ready"] * 2
        for _ in range(20):
            number = person_merge.merge(c, "ada", "ada-two", None, "owner")["merge_id"]
            for p in both:
                p.stdin.write(f"{number}\n")
                p.stdin.flush()
            assert sorted(p.stdout.readline().strip() for p in both) == ["unchanged", "undone"], "MRG-R2"
            assert everything(c) == before, "MRG-R2"
    finally:
        for p in both:
            p.kill()
            p.wait()
            p.stdin.close()
            p.stdout.close()
        c.close()


# --- MRG-R5 ---------------------------------------------------------------------------------------------------------------------------

def known(db: sqlite3.Connection, pid: str, **what: Any) -> None:
    if ids := what.get("ids"):
        db.execute("UPDATE persons SET external_ids = ? WHERE id = ?", (json.dumps(ids), pid))
    if firm := what.get("firm"):
        db.execute("UPDATE persons SET affiliation = ? WHERE id = ?", (firm, pid))
    if name := what.get("name"):
        db.execute("UPDATE persons SET canonical_name = ? WHERE id = ?", (name, pid))
    for platform, handle in what.get("accounts", []):
        said = {"platform": platform, "handle": handle}
        mid = db.execute("INSERT INTO mentions (content_id, subject, role, said_json, status, person_id, proof) VALUES ('web:page:0', ?, 'account', ?, 'linked', ?, 'x')", (f"{pid} {platform} {handle}", json.dumps(said), pid)).lastrowid
        db.executemany("INSERT INTO mention_keys (key, mention_id) VALUES (?, ?)", [(k, mid) for k in evidence.keys(said, None)])


NOTHING, SAME_ID, SAME_ACCOUNT = {}, {"ids": {"orcid": ORCID}}, {"accounts": [("x", "ada")]}
ALIKE = {"name": "Ada Example", "firm": "Fabrikam"}
CASES = [  # what the first has, what the second has, what a third has, may an agent merge them?
    (SAME_ID, SAME_ID, NOTHING, True), (SAME_ACCOUNT, SAME_ACCOUNT, NOTHING, True), ({"ids": {"cik": "42"}}, {"ids": {"cik": "0042"}}, NOTHING, True), ({**SAME_ID, **ALIKE}, SAME_ID, ALIKE, True),
    (ALIKE, ALIKE, NOTHING, False), (NOTHING, NOTHING, NOTHING, False), ({"ids": {"openalex": "A1"}}, {"ids": {"openalex": "A1"}}, NOTHING, False), (SAME_ID, NOTHING, NOTHING, False),
    ({"accounts": [("x", "ada")]}, {"accounts": [("bluesky", "ada")]}, NOTHING, False), ({**SAME_ACCOUNT, "ids": {"orcid": ORCID}}, {**SAME_ACCOUNT, "ids": {"orcid": OTHER_ORCID}}, NOTHING, False),
    (SAME_ID, SAME_ID, SAME_ID, False), ({**SAME_ID, **SAME_ACCOUNT}, SAME_ID, SAME_ACCOUNT, False)]


@pytest.mark.parametrize("way", ["there", "back"])
@pytest.mark.parametrize("case", range(len(CASES)))
def test_mrg_r5_an_agent_merges_only_with_proof_and_a_human_without(db, case, way):
    first, second, third, may = CASES[case]
    for pid, what in zip(("ada", "ada-two", "cleo"), (first, second, third)):
        known(db, pid, **what)
    a, b = ("ada", "ada-two") if way == "there" else ("ada-two", "ada")
    got = tried(person_merge.merge, db, a, b, 1)
    assert isinstance(got, CliError) != may, f"MRG-R5: {CASES[case]}: {got}"
    if not may:
        assert got.code == "CONFLICT" and persons.resolve_id(db, a) == a, f"MRG-R5: {got}"
        assert person_merge.merge(db, a, b, None, "owner")["status"] == "merged", "MRG-R5: a human may"


@pytest.mark.parametrize("by", ["agent", "owner"])
@pytest.mark.parametrize("belongs", ["linked", "account", "decided"])
def test_mrg_r5_not_the_same_person_refuses_it_until_a_human_removes_it(db, by, belongs):
    for pid in ("ada", "ada-two"):
        db.execute("UPDATE persons SET external_ids = ? WHERE id = ?", (json.dumps({"orcid": ORCID}), pid))  # with proof, so that only the decision refuses
    said = {"content_id": "web:page:0", "role": "account", "name": "Ada Example", "platform": "x", "handle": "ada_x"}
    asked = persons.match(db, 1, given=[said])[0]
    persons.decide(db, asked["review_id"], "not-same", "another employer", "", person="ada", by="owner")
    if belongs == "account":
        db.execute("INSERT INTO person_aliases (alias_key, alias, platform, person_id) VALUES ('ada_x', 'ada_x', 'x', 'ada-two')")
    else:
        rid = db.execute("SELECT id FROM person_reviews").fetchone()[0]
        db.execute("INSERT INTO person_decisions (review_id, answer, person_id, reason, quote, by) VALUES (?, 'same', 'ada-two', 'r', 'q', 'owner')", (rid,)) if belongs == "decided" else db.execute(
            "UPDATE mentions SET status = 'linked', person_id = 'ada-two', proof = 'x'")
    for a, b in (("ada", "ada-two"), ("ada-two", "ada")):
        e = tried(person_merge.merge, db, a, b, 1, by)
        assert isinstance(e, CliError) and e.code == "CONFLICT" and "not the same person" in e.message, f"MRG-R5: {e}"
    persons.decide(db, asked["review_id"], "reopen", "I was wrong", by="owner")
    assert person_merge.merge(db, "ada", "ada-two", 1, by)["status"] == "merged", "MRG-R5: and after that it is made"


GROUND = {"same": "detail", "new": "name", "not-same": "name", "no-person": "company"}


def answer(db: sqlite3.Connection, rid: int, what: str, pid: str | None, by: str) -> Any:
    return tried(persons.decide, db, rid, what, "a reason", "Ada Example", person=pid if what in ("same", "not-same") else None, by=by, run_id=1, ground=GROUND.get(what))


@pytest.mark.parametrize("what", ["same", "new"])
def test_mrg_r5_not_the_same_person_stands_when_the_question_is_answered_with_somebody_else(db, what):
    rid = persons.match(db, 1, given=[{"content_id": "web:page:0", "role": "account", "name": "Ada Example", "platform": "x", "handle": "ada_x"}])[0]["review_id"]
    answer(db, rid, "not-same", "ada", "owner")
    other = answer(db, rid, what, "ada-two", "owner")["person_id"]
    assert other == {"same": "ada-two", "new": "ada-example"}[what]
    for a, b in (("ada", other), (other, "ada")):
        for by in ("owner", "agent"):
            e = tried(person_merge.merge, db, a, b, 1, by)
            assert isinstance(e, CliError) and e.code == "CONFLICT" and "not the same person" in e.message, f"MRG-R5: {a} into {b}: {e}"


@pytest.mark.parametrize("what", ["same", "new"])
def test_mrg_r5_after_the_reopening_nothing_stands_against_the_merge(db, what):
    rid = persons.match(db, 1, given=[{"content_id": "web:page:0", "role": "account", "name": "Ada Example", "platform": "x", "handle": "ada_x"}])[0]["review_id"]
    answer(db, rid, "not-same", "ada", "owner")
    other = answer(db, rid, what, "ada-two", "owner")["person_id"]
    db.execute("INSERT INTO sources (id, platform, kind, person_id) VALUES ('rss:feed:9', 'rss', 'feed', ?)", (other,))  # so that a record made by the answer stays
    answer(db, rid, "reopen", None, "owner")
    assert person_merge.merge(db, "ada", other, None, "owner")["status"] == "merged", "MRG-R5: the question is open again"


@pytest.mark.parametrize("by", ["agent", "owner"])
def test_mrg_r5_only_the_owners_not_the_same_person_forbids_a_merge(db, by):
    """Both have the ORCID iD, so only the answer can refuse. An agent's is from before migration 017, or a proposal."""
    for pid in ("ada", "ada-two"):
        db.execute("UPDATE persons SET external_ids = ? WHERE id = ?", (json.dumps({"orcid": ORCID}), pid))
    rid = persons.match(db, 1, given=[{"content_id": "web:page:0", "role": "account", "name": "Ada Example", "platform": "x", "handle": "ada_x"}])[0]["review_id"]
    db.execute("INSERT INTO person_aliases (alias_key, alias, platform, person_id) VALUES ('ada_x', 'ada_x', 'x', 'ada-two')")
    if by == "owner":
        answer(db, rid, "not-same", "ada", "owner")
    else:
        by_an_agent(db, rid, "not-same", "ada")
        link = persons.link_add(db, {"person_id": "ada", "url": "https://ada.example", "kind": "website", "evidence": "a guess"}, 1)
        assert persons.decide(db, link["review_id"], "not-same", "another one writes there", "ada.example", person="ada", ground="name", run_id=1)["proposed"] == "not-same"
        db.execute("UPDATE person_links SET person_id = 'ada-two'")
    got = tried(person_merge.merge, db, "ada", "ada-two", 1)
    assert isinstance(got, CliError) == (by == "owner"), f"MRG-R5: {got}"
    assert by == "agent" or "not the same person" in got.message


ANSWER = st.tuples(st.sampled_from(["same", "same", "new", "not-same", "not-same", "no-person", "owner", "reopen"]), st.sampled_from(["ada", "ada-two", "ben"]), st.sampled_from(["agent", "owner"]))


def test_mrg_r5_and_ppl_r2_any_history_of_answers_to_one_question(empty):
    """`apart`, `who` and `nobody` are what the test itself writes down: of whom the owner has said that it is not them, who it is, and that it is no person. A
    name in a text is asked about, so that nothing but the answers says who it is."""
    def play(steps: list[tuple[str, str, str]]) -> None:
        db, apart, who, nobody, status, proposed = copy_of(empty), set(), None, False, "open", None
        try:
            rid = persons.match(db, 1, given=[{"content_id": "web:page:0", "role": "guest", "name": "Ada Example"}])[0]["review_id"]
            for n, (what, pid, by) in enumerate(steps):
                got, said = answer(db, rid, what, pid, by), f"{steps[:n + 1]}"
                if by == "agent":
                    mine = (what, pid if what == "same" else None)
                    if what in ("reopen", "not-same"):
                        assert isinstance(got, CliError) and got.code == "USAGE", f"PPL-R2: {said}: {got}"
                    elif isinstance(got, CliError):
                        again = status == "owner" and proposed == mine or status == "settled" and (what == "no-person" and nobody or what == "same" and pid == who)
                        assert not again and (status != "open" or what == "same" and pid in apart), f"PPL-R2: {said}: {got}"
                    elif status == "open" and what == "new" and not who and not nobody:
                        who, status = got["person_id"], "settled"
                    elif status == "open":
                        assert got["answer"] == "owner" and got["status"] == "owner", f"PPL-R5: {said}: {got}"
                        status, proposed = "owner", mine
                else:
                    assert not isinstance(got, CliError), f"{said}: {got}"
                    if what == "reopen":
                        apart, who, nobody = set(), None, False
                    elif what == "not-same":
                        apart, who = apart | {pid}, None if who == pid else who
                    elif what in ("same", "new"):
                        assert what == "same" or who is None or got["person_id"] == who or who in WHO, f"PPL-R7: {said}: {got}"
                        who, nobody = got["person_id"], False
                        apart -= {who}
                    elif what == "no-person":
                        who, nobody = None, True
                    status = got["status"]
                    proposed = proposed if status == "owner" and what == "owner" else None
                held = {r[0] for r in db.execute("SELECT person_id FROM person_decisions WHERE answer = 'not_same' AND removed_at IS NULL")}
                assert held == apart, f"PPL-R2: {said}: {held}, not {apart}"
                is_ = [r[0] for r in db.execute("SELECT person_id FROM person_decisions WHERE answer IN ('same', 'new') AND removed_at IS NULL")]
                assert is_ == ([who] if who else []) and [r[0] for r in db.execute("SELECT person_id FROM mentions")] == [who], f"PPL-R2: {said}: {is_}, not {who}"
            for a, b in ((who, p) for p in sorted(apart) if who):
                for src, dst in ((a, b), (b, a)):
                    e = tried(person_merge.merge, db, src, dst, None, "owner")
                    assert isinstance(e, CliError) and "not the same person" in e.message, f"MRG-R5: {steps}: {src} into {dst}: {e}"
            answer(db, rid, "reopen", None, "owner")
            for p in sorted(apart):
                assert who not in WHO or person_merge.merge(db, p, who, None, "owner")["status"] == "merged", f"MRG-R5: {steps}: after the reopening"
        finally:
            db.close()

    by_hand = [([("not-same", "ada", "owner"), (what, "ada-two", b)],) for what in ("same", "new", "no-person") for b in ("agent", "owner")]
    every(st.tuples(st.lists(ANSWER, max_size=7)), *by_hand, ([("not-same", "ada", "owner"), ("same", "ada-two", "owner"), ("same", "ada", "owner")],),
          ([("same", "ada-two", "owner"), ("not-same", "ada", "owner")],), at_once=1)(play)()


def test_mrg_r5_what_the_user_has_taken_back_an_agent_does_not_do_again(db):
    for pid in ("ada", "ada-two"):
        known(db, pid, **SAME_ID)
    one = person_merge.merge(db, "ada", "ada-two", 1)["merge_id"]
    person_merge.undo(db, one, 1)  # an agent takes back what an agent did
    two = person_merge.merge(db, "ada", "ada-two", None, "owner")["merge_id"]
    assert tried(person_merge.undo, db, two, 1).code == "CONFLICT", "MRG-R5"
    person_merge.undo(db, two, None, "owner")
    assert tried(person_merge.merge, db, "ada-two", "ada", 1).code == "CONFLICT", "MRG-R5"
    assert person_merge.merge(db, "ada", "ada-two", None, "owner")["merge_id"] == two + 1


def asks(db: sqlite3.Connection, **said: Any) -> dict[str, Any]:
    """A new text names somebody."""
    cid = f"web:page:{db.execute('SELECT COUNT(*) FROM contents').fetchone()[0]}"
    db.execute("INSERT INTO contents (id, platform, content_type, title) VALUES (?, 'web', 'article', 'T')", (cid,))
    return persons.match(db, 1, given=[{"content_id": cid, "role": "guest", **said}])[0]


def has_account(db: sqlite3.Connection, pid: str, handle: str) -> None:
    db.execute("INSERT INTO person_aliases (alias_key, alias, platform, person_id) VALUES (?, ?, 'x', ?)", (handle, handle, pid))


@pytest.mark.parametrize("by", ["agent", "owner"])
def test_mrg_r5_what_an_agent_has_answered_is_no_proof_and_what_the_owner_has_is(db, by):
    known(db, "ada", ids={"orcid": ORCID})
    has_account(db, "ada-two", "two_x")
    q = asks(db, name="Some Body", registry={"orcid": ORCID}, platform="x", handle="two_x")
    assert q["status"] == "review"  # there is proof for both
    by_an_agent(db, q["review_id"], "same", "ada-two") if by == "agent" else persons.decide(db, q["review_id"], "same", "it is them", person="ada-two", by="owner")
    for a, b in (("ada", "ada-two"), ("ada-two", "ada")):
        got = tried(person_merge.proof, persons._Known(db), a, b)
        assert got[0] == ([] if by == "agent" else ["same ORCID iD"]), f"MRG-R5: {got}"
    got = tried(person_merge.merge, db, "ada", "ada-two", 1)
    assert isinstance(got, CliError) == (by == "agent"), f"MRG-R5: {got}"
    assert by == "owner" or person_merge.merge(db, "ada", "ada-two", None, "owner")["status"] == "merged"


def test_mrg_r5_the_record_that_an_agent_makes_is_no_proof(db):
    has_account(db, "ada", "ada_x")
    q = asks(db, name="Ada Example")
    record = {"id": "ada-new", "canonical_name": "Ada Example", "external_ids": {"orcid": ORCID}, "aliases": [{"alias": "ada_y", "platform": "x"}]}
    persons.decide(db, q["review_id"], "new", "another firm", "Ada Example", record=record, ground="not-true", run_id=1)
    known(db, "ada", ids={"orcid": ORCID})  # later: with a known iD the agent makes no record (PPL-R11)
    assert tried(person_merge.merge, db, "ada", "ada-new", 1).code == "CONFLICT", "MRG-R5: the agent has written the iD itself"


def test_mrg_r5_what_was_linked_through_an_agents_answer_is_no_proof_either(db):
    """The agent gives the account to one of them; the next text of the account is linked by proof, and it states an iD."""
    q = asks(db, name="A. Example", platform="x", handle="new_x")
    by_an_agent(db, q["review_id"], "same", "ada-two")
    assert asks(db, name="A. Example", platform="x", handle="new_x", registry={"orcid": ORCID})["person_id"] == "ada-two"
    known(db, "ada", ids={"orcid": ORCID})
    assert tried(person_merge.merge, db, "ada", "ada-two", 1).code == "CONFLICT", "MRG-R5"
    persons.decide(db, q["review_id"], "reopen", "let me look", by="owner")
    persons.decide(db, q["review_id"], "same", "yes", person="ada-two", by="owner")
    assert {r[0] for r in db.execute("SELECT proof FROM mentions")} == {"decided by the owner: yes"}
    assert person_merge.merge(db, "ada", "ada-two", 1)["why"] == "same ORCID iD", "MRG-R5: the owner has settled the account, so what its texts state is proof"


def test_mrg_r5_nor_is_what_a_text_states_that_only_the_agents_record_has_drawn_in(db):
    """The agent writes an iD into its record; a text with this iD is linked by proof, and it states an account."""
    q = asks(db, name="Ada Example")
    persons.decide(db, q["review_id"], "new", "another firm", "Ada Example", record={"id": "ada-new", "canonical_name": "Ada Example", "external_ids": {"orcid": ORCID}}, ground="not-true", run_id=1)
    drawn = asks(db, name="Ada Example", registry={"orcid": ORCID}, platform="x", handle="ada_z")
    assert drawn["person_id"] == "ada-new" and db.execute("SELECT proof FROM mentions ORDER BY id DESC").fetchone()[0] == "same ORCID iD"
    has_account(db, "ada", "ada_z")
    assert person_merge.proof(persons._Known(db), "ada", "ada-new")[0] == [], "MRG-R5"
    assert tried(person_merge.merge, db, "ada", "ada-new", 1).code == "CONFLICT", "MRG-R5"


def test_mrg_r5_a_text_that_was_linked_by_other_proof_stays_proof(db):
    has_account(db, "ada-two", "two_x")
    assert asks(db, name="A. Example", platform="x", handle="two_x", registry={"orcid": ORCID})["person_id"] == "ada-two"
    q = asks(db, name="A. Example", affiliation="Fabrikam")
    by_an_agent(db, q["review_id"], "same", "ada-two")
    known(db, "ada", ids={"orcid": ORCID})
    assert person_merge.merge(db, "ada", "ada-two", 1)["why"] == "same ORCID iD"


def test_undo_does_not_care_for_columns_that_a_later_migration_adds(db):
    db.execute("ALTER TABLE person_decisions ADD COLUMN shown_json TEXT NOT NULL DEFAULT '[]'")
    q = asks(db, name="Ada Example")
    persons.decide(db, q["review_id"], "same", "it is them", person="ada", by="owner")
    db.execute("UPDATE person_decisions SET shown_json = '[1]'")
    rows = lambda: [tuple(r) for r in db.execute("SELECT * FROM person_decisions ORDER BY id")]  # noqa: E731
    before = rows()
    done = person_merge.merge(db, "ada", "ben", None, "owner")
    assert [r[-1] for r in rows()] == ["[1]"] and done["moved"]["person_decisions"] == 1 and db.execute("SELECT person_id FROM person_decisions").fetchone()[0] == "ben"
    person_merge.undo(db, done["merge_id"], None, "owner")
    assert rows() == before


def test_saved_merges_answers():
    conn = merge_adapter.database()
    for case, expected in saved.answers("merges"):
        assert (got := merge_adapter.answer(conn, case)) == expected, f"{case}, expected {expected}, got {got}. {saved.ADVICE}"
    conn.close()
