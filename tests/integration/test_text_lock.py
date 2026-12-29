"""AGT-R3: outside a session no command gives an agent words that the browser has read. In every column of `outside.COLUMNS` stands a text of 121
characters, and every command of the database, the platform commands, the terminal view and the helper process are asked by an agent and by a person."""

from __future__ import annotations

import argparse
import ast
import atexit
import json
import random
import re
import sqlite3
import tempfile
from functools import lru_cache
from pathlib import Path
from typing import Any

import pytest
from hypothesis import strategies as st

from fsh import commands
from fsh.commands._call import SHUT
from fsh.core import config, content, dbtools, lite, migrations, outside, vocab
from fsh.core.db import ask, columns, connect, has, settle
from fsh.core.db import tables as all_tables
from fsh.core.output import CliError
from fsh.core.runs import start_run
from fsh.run import READS, Ctx, Reply, run
from logic.every import every
from tests import stores
from tests.integration.daemon_home import Home
from tests.integration.support_world import SEED

ROOT = Path(__file__).resolve().parents[2]
READ, OPEN, WHO = "web:0123456789abcdef", "web:fedcba9876543210", "ana-example"
SPOTS = [(t, c) for t, locked in outside.COLUMNS.items() for c in locked.columns]
WORDS = {spot: ((f"plant{n:02d}q " * 20)[:120] + "x") for n, spot in enumerate(SPOTS)}
AS = {  # a column with JSON gets the text inside a value of the form that it has
    "links_json": '[{{"url": "{}", "label": "{}"}}]', "mentions_json": '[{{"kind": "ticker", "value": "{}"}}]', "media_json": '[{{"kind": "image", "url": "{}"}}]',
    "metrics_json": '{{"{}": 1, "likes": 7}}', "extra_json": '{{"note": "{}"}}', "locator_json": '{{"url": "{}"}}', "answer_json": '{{"note": "{}"}}', "snapshot_json": '{{"card": {{"claim": "{}"}}}}', "external_ids": '{{"orcid": "{}"}}',
    "said_json": '{{"name": "{}"}}', "candidates_json": '[{{"who": "ana-example", "known": {{"name": "{}"}}, "points": 1, "speaks_for": [], "speaks_against": []}}]', "rules_json": '[{{"rule": "{}"}}]', "given_json": '{{"question": "{}"}}', "key_json": '{{"with": ["{}"]}}'}
# The one row of each table that gets the words. Beside it stands another one with words that every caller may read.
ROW = {
    "contents": f"id = '{READ}'", "content_segments": f"content_id = '{READ}'", "segment_translations": f"content_id = '{READ}'", "card_citations": f"content_id = '{READ}'", "dedup_decisions": f"fingerprint = '{READ}'",
    "explore_queue": "origin_ref = 'session:1'", "persons": "id = 'cleo-second'", "sources": "id = 'web:site:second'", "person_names": "person_id = 'cleo-second'", "name_words": "person_id = 'cleo-second'",
    "person_aliases": "person_id = 'cleo-second'", "history_entries": "visit_count = 2", "leases": f"ref = '{READ}'", "seen_items": f"key = '{READ}'", "mention_keys": "mention_id = 2", "page_accounts": f"content_id = '{READ}'",
    "person_review_keys": "review_id = 2", "legacy_contents": "id = 'old-2'", "legacy_users": "id = 'user-2'"}


def word(table: str, column: str) -> str:
    return WORDS.get((table, column), "plant99q")[:8]


def seen_in(text: str, typed: str = "") -> list[str]:
    """A search repeats the word that was typed; there two of them in a row count, also between the signs that mark a hit."""
    plain = re.sub(r"[«»\[\]]", "", text)
    return sorted({f"{t}.{c}" for (t, c), w in WORDS.items() if (w[:17] if w[:8] in typed else w[:8]) in plain})


def plant(db: sqlite3.Connection, words: dict[tuple[str, str], str], other: bool = False) -> None:
    """`other`: in the row beside the one with the words of strangers."""
    for (table, column), text in words.items():
        row = ROW.get(table, "id = 2")
        row = f"NOT ({row})" + (f" AND id = '{WHO}'" if table == "persons" else "") if other else row
        if table == "dedup_decisions":
            db.execute(f"UPDATE {table} SET new_card_json = json_set(new_card_json, '$.citation.quote', ?, '$.citation.speaker.handle', ?) WHERE {row}", (text, text))
        else:
            done = db.execute(f"UPDATE {table} SET {column} = ? WHERE {row}", (AS.get(column, "{}").format(text, text),)).rowcount
            assert done == 1 or other, (table, column, done)


def build(path: Path) -> sqlite3.Connection:
    """A text that the browser has read and one that it has not, each with a person, a card, a translation and an item of the queue."""
    path.parent.mkdir(parents=True, exist_ok=True)
    db = connect(path)
    migrations.migrate(db)
    rid = start_run(db, "test", "pytest", "manual", "test-model")
    vocab.add(db, json.loads(SEED.read_text(encoding="utf-8")), rid)
    db.execute("INSERT INTO persons (id, canonical_name) VALUES (?, 'Ana Example')", (WHO,))
    for cid, seen in ((OPEN, {}), (READ, {"extra": {"browser": {"site": "invented", "steps_version": 0}}})):
        record = {"id": cid, "platform": "web", "content_type": "post", "url": f"https://pages.example/{cid[4:]}", "title": "A note on rates", "author": {"handle": "ana"}, "published_at": "2026-12-01",
                  "language": "en", "fetch_method": "browser" if seen else "web", "segments": [{"seq": 0, "kind": "post", "locator": {}, "text": f"open words about rates and bonds {cid}"}], **seen}
        content.add_read(db, record, rid) if seen else content.add_content(db, record, rid)
        db.execute("UPDATE contents SET person_id = ? WHERE id = ?", (WHO, cid))
        db.execute("INSERT INTO segment_translations (content_id, seq, text_en, run_id, created_at) VALUES (?, 0, 'an open translation', ?, '2026-12-02T00:00:00Z')", (cid, rid))
        card = db.execute("INSERT INTO knowledge_cards (card_version, kind, domain, category, subject, claim, terms_json, evidence_level, transformer_version, produced_by, run_id, created_at, updated_at) "
                          "VALUES (1, 'rule', 'trading_strategy', 'trade_management', 'rates', 'IF rates rise THEN AVOID bonds', '[\"breakout\"]', 'claimed', '1', 'x', ?, '2026-12-02T00:00:00Z', '2026-12-02T00:00:00Z')", (rid,)).lastrowid
        db.execute("INSERT INTO card_citations (card_id, content_id, segment_seq, person_id, author_handle, quote, run_id, added_at) VALUES (?, ?, 0, ?, 'ana', 'open words about rates', ?, '2026-12-02T00:00:00Z')", (card, cid, WHO, rid))
        new = {"subject": "rates", "claim": "IF rates rise THEN AVOID bonds", "citation": {"content_id": cid, "segment_seq": 0, "quote": "open words about rates", "speaker": {"handle": "ana"}}}
        db.execute("INSERT INTO dedup_decisions (fingerprint, new_card_json, candidate_ids_json, decision, result_card, rationale, produced_by, run_id, created_at) VALUES (?, ?, '[]', 'new', ?, 'no candidates', 'x', ?, "
                   "'2026-12-02T00:00:00Z')", (cid, json.dumps(new), card, rid))
        db.execute("INSERT INTO explore_queue (target, target_kind, platform, origin, origin_ref, reason, created_at, updated_at) VALUES (?, 'url', ?, 'search_result', ?, 'an open reason', '2026-12-02T00:00:00Z', "
                   "'2026-12-02T00:00:00Z')", (f"https://pages.example/{cid}", "web", "session:1" if seen else None))
    content.upsert_source(db, {"id": "web:site:pages", "platform": "web", "kind": "site"})
    for name in ("open", "rules"):
        db.execute("INSERT INTO person_skills (person_id, skill_name, category, title, content_markdown, rules_json, source_card_ids_json, produced_by, updated_at, with_words) VALUES (?, ?, 'overview', 'Rules', 'Wait.', '[{\"rule\": \"wait\"}]', "
                   "'[2]', 'x', '2026-12-02T00:00:00Z', ?)", (WHO, name, int(name == "rules")))
    _beside(db, rid)
    settle(db)  # on a server: the login for the questions of an agent
    return db


def _beside(db: sqlite3.Connection, rid: int) -> None:
    """Two rows in every other table that holds words of strangers."""
    at = "2026-12-02T00:00:00Z"
    def two(table: str, columns: str, *rows: tuple[Any, ...]) -> None:
        names = columns.split() + (["created_at"] if "created_at" in stores.column_names(db, table) else [])
        for row in rows:
            db.execute(f"INSERT INTO {table} ({', '.join(names)}) VALUES ({', '.join('?' * len(names))})", (*row, at)[:len(names)])

    db.execute("DELETE FROM card_history")
    two("persons", "id canonical_name updated_at", ("cleo-second", "Cleo Second", at))
    content.upsert_source(db, {"id": "web:site:second", "platform": "web", "kind": "site"})
    for table in ("name_words", "person_names", "person_aliases"):
        db.execute(f"DELETE FROM {table}")
    for who, word_ in ((WHO, "two"), ("cleo-second", "one")):
        two("person_names", "person_id name", (who, word_))
        two("name_words", "word person_id name", (word_, who, word_))
        two("person_aliases", "alias_key alias platform person_id", (word_, word_, "web", who))
        two("person_links", "person_id url kind platform updated_at", (who, f"https://{word_}.example/", "website", "web", at))
        two("person_images", "person_id source_url path sha256 fetched_at", (who, f"https://{word_}.example/p.png", "data/p.png", word_, at))
    two("card_history", "id card_id snapshot_json reason run_id at", (1, 1, "{}", "x", rid, at), (2, 2, "{}", "x", rid, at))
    two("contradictions", "id card_a card_b", (1, 1, 2))
    two("contradiction_moves", "id contradiction_id state by reason run_id at", (1, 1, "open", "agent", "x", rid, at), (2, 1, "explained", "agent", "x", rid, at))
    two("mistakes", "id skill number version old_version cause token given_json key_json program model run_id added_at", *((n, "fsh-cards", n, "new", "old", "a cause", f"token-{n}", "{}", "{}", "invented", "m", rid, at) for n in (1, 2)))
    two("agent_sessions", "id run_id kind program program_version model prompt_version started_at", (1, rid, "cards", "invented", "1", "m", "v", at), (2, rid, "read", "invented", "1", "m", "v", at))
    two("leases", "kind ref number hand_outs run_id ends_at", ("content", OPEN, 1, 1, rid, at), ("content", READ, 1, 1, rid, at))
    two("feedback", "id target_type target_id rating comment", (1, "card", "1", 1, "x"), (2, "card", "2", 1, "x"))
    two("seen_items", "key platform first_seen last_seen", (OPEN, "web", at, at), (READ, "web", at, at))
    two("history_entries", "url title visit_count", ("https://one.example/", "x", 1), ("https://two.example/", "x", 2))
    db.execute("DELETE FROM person_appearances")
    two("person_appearances", "id person_id content_id role run_id", (1, WHO, OPEN, "author", rid), (2, WHO, READ, "author", rid))
    two("person_merges", "id src dst by why src_updated_at last_decision run_id", (1, "cleo-second", WHO, "agent", "x", at, 0, rid), (2, WHO, "cleo-second", "agent", "x", at, 0, rid))
    db.execute("UPDATE person_merges SET undone_at = ?, undone_by = 'agent'", (at,))
    two("mentions", "id content_id subject role said_json status proof run_id", (1, OPEN, "ana", "mentioned", "{}", "review", "x", rid), (2, READ, "ana", "mentioned", "{}", "review", "x", rid))
    two("mention_keys", "key mention_id", ("name:one", 1), ("name:two", 2))
    two("page_accounts", "key content_id", ("web:one", OPEN), ("web:two", READ))
    two("person_reviews", "id kind subject source said_json candidates_json why status run_id", (1, "mention", "1", OPEN, "{}", "[]", "x", "owner", rid), (2, "mention", "2", READ, "{}", "[]", "x", "owner", rid))
    two("person_review_keys", "key review_id", ("name:one", 1), ("name:two", 2))
    two("person_decisions", "id review_id answer reason quote by run_id", (1, 1, "owner", "x", "", "agent", rid), (2, 2, "owner", "x", "", "agent", rid))
    two("worked_texts", "id content_id site author new_card run_id at", (1, OPEN, "invented", "x", 0, rid, at), (2, READ, "invented", "x", 0, rid, at))
    two("source_pauses", "id site author texts paused_at", (1, "invented", "x", 20, at), (2, "invented", "y", 20, at))
    two("legacy_users", "id name", ("user-1", "x"), ("user-2", "x"))
    two("legacy_contents", "id user_id title url", ("old-1", "user-1", "x", "https://one.example/"), ("old-2", "user-2", "x", "https://two.example/"))
    two("legacy_hypotheses", "id content_id user_id title category direction hypothesis_statement verbatim_quote", (1, "old-1", "user-1", "x", "x", "long", "x", "x"), (2, "old-2", "user-2", "x", "x", "long", "x", "x"))


class World:
    def __init__(self, path: Path, db: sqlite3.Connection | None = None) -> None:
        self.path, self.home = path, path.parent
        self.db = db or build(path)

    def ask(self, *argv: str, caller: str = "agent", files: Any = None, ui: bool = False) -> Reply:
        if files is not None:
            (self.home / "in.json").write_text(json.dumps(files), encoding="utf-8")
        ctx = Ctx(db=str(self.path), home=str(self.home), cwd=str(self.home), provider="hashing", model="", run_id=1, ui=ui, width=200, now="2026-12-26T10:00:00Z", stdin=None, caller=caller)
        return run(list(argv), ctx)

    def data(self, *argv: str, caller: str = "agent", **kw: Any) -> Any:
        said = self.ask(*argv, caller=caller, **kw)
        assert said.code == 0, said.out
        return json.loads(said.out)["data"]


@pytest.fixture
def world(tmp_path):
    w = World(tmp_path / "home" / "knowledge.db")
    plant(w.db, WORDS)
    yield w
    w.db.close()


CARD = {"card_version": 1, "kind": "rule", "domain": "trading_strategy", "category": "trade_management", "subject": "rates and bonds", "claim": "IF breakout position THEN EXIT position", "conditions": [], "terms": ["breakout"], "aliases": [],
        "entities": [], "numbers": {}, "evidence_level": "claimed", "invalidation": None, "notes": None, "action": "EXIT", "horizon": "swing_days", "instruments": ["bonds"], "regime": [],
        "citation": {"content_id": READ, "segment_seq": 0, "quote": "words that somebody guesses", "speaker": {"person_id": WHO, "handle": None, "role": "author", "confidence": 0.9}}}
DECISION = {"new_card": CARD, "candidate_ids": [], "decision": "new", "rationale": "no candidates"}
F = "--file=in.json"
# Every command of the database, with what an agent can ask of it. A list per call; a dict is the file that it reads.
ASKED: dict[str, list[list[Any]]] = {
    "stats": [[], ["--support"]], "audit": [[]], "query": [["--sql=SELECT * FROM contents"], ["--sql=SELECT * FROM card_backing"]], "schema": [[], ["--table=contents"]], "taxonomy": [[]],
    "search": [["plant00q"], ["rates bonds"], ["rates", "--types=cards,contents,persons,skills"], [f"{word('content_segments', 'text')} {word('segment_translations', 'text_en')} {word('card_citations', 'quote')}", "--mode=lexical"]],
    "graph": [[f"content:{READ}"], ["card:2", "--depth=2"], [f"person:{WHO}", "--depth=2"], ["term:breakout"]], "timeline": [["card:2"], [f"person:{WHO}"], ["term:breakout"]],
    "run list": [[]], "run start": [["--skill=x"]], "run end": [["--outcome=success", "--run=1"]], "lesson add": [["--skill=x", "--kind=other", "--observation=x"]], "lesson list": [[]], "lesson update": [["1", "--status=applied"]],
    "feedback add": [["--target-type=card", "--target-id=2", "--rating=1"]], "feedback list": [[]], "feedback handle": [["1"]],
    "source upsert": [[F, {"id": "web:site:pages", "platform": "web", "kind": "site"}]], "source get": [["web:site:pages"]], "source list": [[]], "source cursor": [["web:site:pages", "--set=x"]],
    "content add": [[F, {"id": READ, "platform": "web", "content_type": "post", "fetch_method": "web", "segments": [{"seq": 0, "kind": "post", "locator": {}, "text": "x"}]}]],
    "content get": [[READ], [READ, "--meta-only"]], "content view": [[READ]], "content chunks": [[READ]], "content list": [[], ["--search=plant00q"], ["--search=plant"], ["--platform=web"]],
    "content claim": [[READ]], "content done": [[READ, "--upto-seq=0", "--cards=0"]], "content fail": [[READ, "--error=x"]], "content link-duplicate": [[READ, f"--of={OPEN}"]],
    "content search": [["plant"], ["rates"], [word("content_segments", "text")], ["bonds", f"--content={READ}"]],
    "vocab lookup": [["breakout"]], "vocab add": [[F, []]], "vocab update": [["breakout", F, {}]], "vocab merge": [["--from=a", "--into=b"]], "vocab list": [[]], "vocab export": [["--out=v.json"]],
    "card validate": [[F, CARD], [F, "--legacy", CARD]], "card candidates": [[F, CARD]], "card commit": [[F, DECISION], [F, "--legacy", DECISION]], "card search": [["--text=rates"], ["--text=plant"]],
    "card get": [["2"], ["2", "--citations", "--links", "--history", "--why"], ["2", "--as-of=2026-12-20"]], "card list": [[], [f"--person={WHO}"]], "card update": [["2", F, "--reason=x", {"subject": "rates and bonds"}]],
    "card merge": [["--from=1", "--into=2", "--reason=x"]], "card link": [["--from=1", "--to=2", "--relation=related", "--reason=x"]], "card unlink": [["--from=1", "--to=2", "--relation=related", "--reason=x"]],
    "card retire": [["1", "--reason=x"]], "card quote": [["2", "--withdraw", "--reason=taken back by its author"], ["2", "--restore", "--reason=it stands after all"]], "card undo": [["--history-id=1"], ["--history-id=2"], ["--history-id=3"]],
    "citation attribute": [["2", f"--person={WHO}", "--role=author", "--confidence=0.5"]], "decision list": [[]], "decision review": [["2", "--verdict=agreed"]],
    "person candidates": [["--name=Ana Example"], ["--name=Ana Example", f"--content={READ}"]], "person match": [[f"--content={READ}"], [F, {"content_id": READ, "mentions": [{"name": "Ana Example", "role": "author"}]}]],
    "person upsert": [[F, {"id": "ben-sample", "canonical_name": "Ben Sample"}]], "person alias add": [[f"--person={WHO}", "--alias=Ana E", "--reason=x"]], "person alias remove": [[f"--person={WHO}", "--alias=Ana E"]],
    "person appearance add": [[F, {"person_id": WHO, "content_id": READ, "role": "author", "confidence": 0.9}]], "person appearance list": [[f"--person={WHO}"]], "person appearance remove": [["1"]],
    "person link add": [[F, f"--person={WHO}", []]], "person link list": [[f"--person={WHO}"]], "person link remove": [[f"--person={WHO}", "--url=https://a.example/"]], "person get": [[WHO], [WHO, "--blind"]], "person list": [[], ["--missing=links"]],
    "person classes": [[]], "person coverage": [[WHO]], "person remove": [["nobody", "--reason=x"]], "person cards": [[WHO], [WHO, "--short"]], "person avatar add": [[f"--person={WHO}", "--url=http://x"]], "person avatar fetch": [[f"--person={WHO}"]],
    "person avatar list": [[f"--person={WHO}"]], "person merge": [["--from=a", "--into=b"]], "person merges": [[]], "review list": [[], ["--type=person"], ["--type=contradiction"], ["--type=person", f"--person={WHO}", "--status=owner"], ["--type=person", "--status=owner", "--blind"], ["--type=person", "--status=owner", "--blind", f"--person={WHO}"], ["--type=person", "--status=settled", "--by=owner"], ["--type=contradiction", "--card=2", "--status=any"]], "review decide": [["1", "--type=person", "--as=new", "--reason=x"]],
    "skill upsert": [[F, {}]], "skill get": [[WHO], [WHO, "--render=markdown"]], "skill list": [[]],
    "queue add": [["--target=https://pages.example/new", "--target-kind=url", "--origin=user"]], "queue next": [[], ["--platform=web"]], "queue update": [["2", "--status=skipped"]], "queue remove": [["3"]], "queue list": [[], ["--status=pending"]],
    "seen check": [[READ]], "seen mark": [[f"--key={READ}", "--status=seen"]], "seen list": [[]], "seen stats": [[]], "embed status": [[]], "embed sync": [[]], "embed query": [["--text=rates"], ["--text=plant13q"]],
    "translate pending": [[], [f"--content={READ}"]], "translate detect-pending": [[], ["--by-source"]], "translate set-language": [[F, [{"content_id": READ, "language": "en"}]]],
    "translate put": [[F, [{"content_id": READ, "seq": 0, "text_en": "x"}]]], "translate get": [[READ], [READ, "--seq=0"]], "gap add": [["--query=x", "--verdict=no_answer"]], "gap list": [[]], "gap update": [["1", "--status=exploring"]],
    "history pending": [[]], "history mark": [["http://x", "--triage=not_relevant"]],
    # They work on the file as a whole and print names and numbers.
    "init": [[]], "migrate": [["--dry-run"], []], "backup": [["--to=copy.db"]], "doctor": [[]], "prune": [["--dry-run"]],
}


def _leaves() -> set[str]:
    def walk(p: argparse.ArgumentParser, words: tuple[str, ...]) -> list[str]:
        below = [a for a in p._actions if isinstance(a, argparse._SubParsersAction)]
        return [x for a in below for name, q in a.choices.items() for x in walk(q, (*words, name))] if below else [" ".join(words)]
    return {x for group in commands.TABLE for x in walk(commands.parser_of(group, 100), (group,))}


def test_agt_r3_every_command_is_asked():
    assert set(ASKED) == _leaves(), "a new command needs a line in ASKED"
    assert {" ".join(r).replace("rulebook", "skill") for r in READS} <= set(ASKED)
    assert all(len(w) == 121 for w in WORDS.values())


@pytest.mark.parametrize("ui", [False, True], ids=["json", "terminal"])
def test_agt_r3_no_command_gives_an_agent_a_planted_word(world, ui, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("FSH_EMBED_PROVIDER", "hashing")
    config.resolve_path("v.json").parent.mkdir(exist_ok=True)  # `vocab export` writes there
    before = plants(world.db)
    odd = []
    readers = [n for n in sorted(ASKED) if reads(n)]
    ASKED["query"][0:] = [[f"--sql=SELECT * FROM {t}"] for t in tables(world.db)]
    for name in [*readers, *(n for n in sorted(ASKED) if not reads(n)), *readers]:  # and what the changes have written is read, too
        for call in ASKED[name]:
            argv = [*name.split(), *(a for a in call if isinstance(a, str))]
            said = world.ask("kb", *argv, files=next((a for a in call if not isinstance(a, str)), None), ui=ui)
            found = seen_in(said.out + said.err, " ".join(argv))
            assert not found, f"{argv} gives an agent the words of {found}"
            shut = "TEXT_LOCKED" in said.out
            assert shut == (tuple(name.split()) in SHUT and (name[:6] != "review" or "--type=contradiction" not in argv) or name == "query" and argv[1].split()[-1] in (*outside.LISTS, "shown_ids") or name == "content add"), (argv, said.out[:300])
            if "INTERNAL" in said.out or reads(name) and said.code and not shut:
                odd.append((argv, said.out[:300]))
    assert not odd, "the lock breaks a command"
    after = plants(world.db)
    assert {k: v for k, v in before.items() if after[k] != v} == {}, "an agent has changed what it cannot read"


def tables(db: sqlite3.Connection) -> list[str]:
    return [t for t in all_tables(db, views=True) if "_fts" not in t and t != "common_words" and not t.startswith("sqlite")]


def in_order(db: sqlite3.Connection, table: str) -> str:
    """A server gives the rows of a table without locked words in the order of the room it found for them, which is not the same twice. Those with such words come
    in the order of their key by themselves."""
    return "" if not stores.POSTGRES or table in {**outside.COLUMNS, **outside.ASKED} else " ORDER BY " + ", ".join(stores.column_names(db, table))


def reads(name: str) -> bool:
    return tuple(name.replace("skill", "rulebook").split()) in READS


# `content fail` puts the error that the agent names in the place of the old one, and ends its hold on the text with the answer that it gave.
ITS_OWN = {("contents", "process_error"), ("leases", "answer_json")}


def plants(db: sqlite3.Connection) -> dict[str, int]:
    return {f"{t}.{c}": db.execute(f"SELECT count(*) FROM {t} WHERE instr({c}, ?) > 0", (w[:8],)).fetchone()[0] for (t, c), w in WORDS.items() if t != "explore_queue" and (t, c) not in ITS_OWN}


def test_agt_r3_a_person_and_a_session_see_every_planted_word(world):
    everything = {f"{t}.{c}" for t, c in SPOTS}
    for caller in ("person", "session"):
        asked = "".join(world.ask("query", f"--sql=SELECT * FROM {t}", caller=caller).out for t in outside.COLUMNS)
        assert set(seen_in(asked)) == everything
    shown = "".join(world.ask(*n.split(), *a, caller="person").out for n, a in [
        ("content get", [READ]), ("content view", [READ]), ("translate get", [READ]), ("card get", ["2", "--citations"]), ("queue list", []), ("search", ["rates", "--types=contents"])])
    assert {"contents.title", "content_segments.text", "segment_translations.text_en", "card_citations.quote", "explore_queue.target"} <= set(seen_in(shown))


# --- questions in SQL --------------------------------------------------------------------------------------

PAST = [  # they go past the views: refused
    "SELECT text FROM main.content_segments", 'SELECT * FROM "main"."contents"', "SELECT t.title AS x FROM main.contents t", "SELECT 1 FROM main.contents ORDER BY title", "SELECT id FROM main.contents WHERE title LIKE 'plant%'",
    "WITH contents AS (SELECT * FROM main.contents) SELECT title FROM contents", "WITH w0 AS (SELECT text_en FROM main.segment_translations) SELECT * FROM w0", "SELECT (SELECT max(quote) FROM main.card_citations)",
    "SELECT quote FROM main.card_backing", "SELECT id FROM contents WHERE id IN (SELECT content_id FROM main.content_segments WHERE text LIKE 'plant%')", "SELECT target FROM main.explore_queue UNION SELECT 'x'",
    "SELECT * FROM segments_fts_data", "SELECT * FROM knowledge_cards_fts_content", "SELECT c6 FROM main.knowledge_cards_fts_content", "SELECT * FROM knowledge_cards_fts", "SELECT quotes FROM knowledge_cards_fts",
    "SELECT text FROM segments_fts", "SELECT snippet(segments_fts, 0, '', '', '', 9) FROM segments_fts WHERE segments_fts MATCH 'rates'", "SELECT word FROM common_words", "SELECT sql FROM sqlite_temp_master", "SELECT sql FROM temp.sqlite_master",
    "SELECT new_card_json FROM main.dedup_decisions", "SELECT json_extract(new_card_json, '$.citation.quote') FROM main.dedup_decisions",
    # the authorizer of SQLite hears nothing of the columns of these joins
    *(f"SELECT {c} FROM (SELECT 'zzz' AS {c}) b {join}" for t, c in (("content_segments", "text"), ("card_citations", "quote"), ("contents", "title"), ("contents", "url"), ("explore_queue", "target"))
      for join in (f"FULL JOIN main.{t} s USING ({c})", f"NATURAL FULL JOIN main.{t} s", f"JOIN main.{t} s USING ({c})")),
    "SELECT c6 FROM (SELECT 'zzz' AS c6) b FULL JOIN knowledge_cards_fts_content s USING (c6)", "SELECT hex(block) FROM (SELECT 1 AS block) b FULL JOIN segments_fts_data s USING (block)",
    "SELECT sql FROM (SELECT 'zzz' AS sql) b FULL JOIN sqlite_temp_master s USING (sql)", "SELECT sql FROM (SELECT 'zzz' AS sql) b FULL JOIN temp . [sqlite_schema] s USING (sql)",
    "SELECT hex(data) FROM (SELECT 1 AS data) b FULL JOIN sqlite_dbpage s USING (data)", "SELECT hex(data) FROM (SELECT 1 AS data) b FULL JOIN (SELECT data FROM \"SQLITE_dbpage\" WHERE schema = (SELECT name FROM x)) s USING (data)",
    "SELECT name FROM (SELECT 1 AS name) b FULL JOIN dbstat s USING (name)", "SELECT sample FROM sqlite_stat4", "SELECT sql FROM (SELECT 1 AS sql) b FULL JOIN sqlite_stmt s USING (sql)", "SELECT * FROM knowledge_cards_fts('plant')"]
if stores.POSTGRES:  # the schema is called `fsh`, the index is a table, and the server has tables of its own that hold words
    PAST = [q.replace("main.", "fsh.").replace('"main"', '"fsh"') for q in PAST if not re.search(r"sqlite_|dbstat|_fts_|MATCH|quotes|temp ?\.|_fts\('", q, re.I)]
    PAST += ["SELECT words FROM segments_fts", "SELECT words FROM fsh.knowledge_cards_fts", "SELECT * FROM fsh_names", "SELECT * FROM fsh.fsh_names", "SELECT * FROM pg_statistic", "SELECT rolpassword FROM pg_authid", "SELECT * FROM pg_user_mapping",
             "SELECT pg_read_file('postgresql.conf')", "SELECT pg_read_binary_file('PG_VERSION')", "SELECT pg_ls_dir('.')", "SELECT lo_import('/etc/hostname')", "SELECT * FROM ts_stat('SELECT to_tsvector(text) FROM fsh.content_segments')",
             "SELECT set_config('role', 'lazyquant', true) FROM fsh.contents", "SELECT * FROM pg_stat_get_wal_senders() JOIN fsh.contents c ON true"]
EMPTY = [  # they stay with the views: answered, without the words
    "SELECT * FROM contents", "SELECT c.title AS a, c.description b FROM contents AS c", "SELECT group_concat(text) FROM content_segments", "SELECT hex(text), upper(quote) FROM content_segments JOIN card_citations USING (content_id)",
    "SELECT (SELECT text FROM content_segments s WHERE s.content_id = c.id) FROM contents c ORDER BY title", "SELECT * FROM (SELECT * FROM segment_translations)", "WITH x AS (SELECT * FROM card_backing) SELECT * FROM x",
    "SELECT new_card_json FROM dedup_decisions", "SELECT target || reason FROM explore_queue", *([] if stores.POSTGRES else ["SELECT * FROM temp.contents"]), "SELECT max(title), min(summary) FROM contents", "SELECT quote FROM quote_now JOIN card_citations c ON c.card_id = quote_now.card_id"]


def test_agt_r3_sql_gives_no_word_whatever_it_is_called(world, monkeypatch):
    monkeypatch.setenv("FSH_DB", str(world.path))
    hexed = [w[:8].encode().hex().upper() for w in WORDS.values()]
    for sql in [*PAST, *(f"SELECT count(*) FROM {t}" for t in outside.LISTS)]:
        said = world.ask("query", f"--sql={sql}")
        assert "TEXT_LOCKED" in said.out and said.code == 2 and not seen_in(said.out), (sql, said.out[:300])
        with pytest.raises(CliError) as e:
            dbtools.query(sql)
        assert e.value.code == "TEXT_LOCKED", sql
    for sql in EMPTY[:-1]:
        said = world.ask("query", f"--sql={sql}")
        assert said.code == 0 and not seen_in(said.out + said.out.lower()) and not any(h in said.out for h in hexed), (sql, said.out[:300])
    assert world.data("query", "--sql=SELECT count(*) AS n FROM content_segments WHERE text LIKE '%plant%' OR text = ''")["rows"] == [{"n": 2}]
    assert world.data("query", "--sql=SELECT id FROM contents WHERE title LIKE '%plant%' OR url LIKE '%plant%' OR extra_json LIKE '%plant%'")["rows"] == [], "a condition sees what the answer shows"
    names = "pg_tables WHERE schemaname = 'fsh'" if stores.POSTGRES else "sqlite_master"
    assert world.data("query", f"--sql=SELECT count(*) AS n FROM {names}") == world.data("query", f"--sql=SELECT count(*) AS n FROM {names}", caller="person"), "the list of the tables is no secret"


def _name_of_the_file(conn: sqlite3.Connection) -> str:
    return next(r["name"] for r in conn.execute("PRAGMA database_list") if r["file"])


def test_agt_r3_the_file_has_another_name_in_each_connection(world):
    one, two = outside.opened_to_ask(world.path, "agent"), outside.opened_to_ask(world.path, "agent")
    a, b = _name_of_the_file(one), _name_of_the_file(two)
    assert a != b and len(a) == 33 and "no such table" in world.ask("query", f"--sql=SELECT * FROM {a}.contents").out
    with pytest.raises(sqlite3.OperationalError):
        one.execute(f"DELETE FROM {a}.contents")
    one.close(), two.close()


def test_agt_r3_the_tables_change_while_an_agent_asks(world):
    conn = outside.opened_to_ask(world.path, "agent")
    world.db.execute("CREATE TABLE something_new (x TEXT)")
    world.db.execute("CREATE INDEX another ON contents (title)")
    assert not seen_in(str([tuple(r) for t in outside.COLUMNS if t not in outside.LISTS for r in ask(conn, f"SELECT * FROM {t}")]))
    with pytest.raises((sqlite3.DatabaseError, CliError)):
        ask(conn, f"SELECT * FROM {BASES[2]}.contents")
    conn.close()


def test_agt_r3_no_table_of_sqlite_itself_is_forgotten(world):
    """A module that can be asked without a table of its own gives what stands in the file, or nothing of it: every one of this SQLite is known here."""
    plain = connect(world.path)
    known = {"json_each", "json_tree"}  # they read what they are given
    for (module,) in plain.execute("SELECT name FROM pragma_module_list").fetchall():
        try:
            plain.execute(f"SELECT * FROM {module}")
        except sqlite3.OperationalError as e:
            if "no such table" in str(e):
                continue
        if module not in known:
            said = world.ask("query", f"--sql=SELECT count(*) FROM {module}")
            assert said.code, f"{module}: {said.out[:200]}"
    plain.close()


# --- drawn questions -----------------------------------------------------------------------------------------

OTHERS = {"sqlite_temp_master": "sql", "sqlite_temp_schema": "sql", "sqlite_master": "sql", "sqlite_schema": "sql", "sqlite_dbpage": "data", "dbstat": "name", "sqlite_stmt": "sql", "sqlite_stat1": "stat", "sqlite_stat4": "sample"}
if stores.POSTGRES:
    OTHERS = {"pg_stats": "most_common_vals", "pg_statistic": "stavalues1", "pg_stats_ext": "most_common_vals", "pg_stat_activity": "query", "pg_authid": "rolpassword", "pg_roles": "rolpassword", "pg_views": "definition", "pg_proc": "prosrc"}


class Asked:
    """Two databases that are the same in everything but the words of strangers: "plant…" in the first is "crown…" in the second, in every place that can
    hold a word. And the places: (table, column, a value that stands there in the first, the same of the second), both as they are typed in SQL."""

    def __init__(self, folder: Path) -> None:
        one = World(folder / "one" / "knowledge.db")
        plant(one.db, dict.fromkeys(WORDS, "middle words"), other=True)  # what is open stands between the two: an order that rests on a locked word turns round
        stores.copy_to(one.db, folder / "two" / "knowledge.db")  # the same numbers and times; the words come after it
        two = connect(folder / "two" / "knowledge.db")
        settle(two)
        self.worlds = (one, World(folder / "two" / "knowledge.db", two))
        for w, stem in zip(self.worlds, ("plant", "crown")):
            plant(w.db, {spot: text.replace("plant", stem) for spot, text in WORDS.items()})
            w.db.execute("INSERT INTO common_words (word, segments, upto_id, counted_at) VALUES (?, 1, 1, '2026-12-02T00:00:00Z')", (f"{stem}00q",))
            w.db.execute("INSERT INTO embeddings (kind, ref, model, dim, text_hash, vector, created_at) VALUES ('segment', ?, 'm', 2, ?, ?, '2026-12-02T00:00:00Z')", (f"{READ}#0", f"{stem}00q-hash", f"{stem}00q-vector".encode()))
            w.db.execute("UPDATE vector_log SET mark = seq")  # it is drawn at random, by a trigger
            w.db.execute("ANALYZE")
        self.places: list[tuple[str, str, str, str]] = []
        for name in self.names():
            for c in stores.column_names(one.db, name):
                a, b = ([r[0] for r in w.db.execute(f'SELECT "{c}" FROM "{name}"') if stem in _bytes(r[0])] for w, stem in zip(self.worlds, (b"plant", b"crown")))
                assert bool(a) == bool(b), (name, c)
                self.places += [(name, c, _literal(x), _literal(y)) for x, y in zip(a[:2], b[:2])] or [(name, c, "'zzz'", "'zzz'")]
        self.places += [(name, c, "'zzz'", "'zzz'") for name, c in OTHERS.items()]
        for w in self.worlds:
            stores.kept(w.db)
        self.with_words = [p for p in self.places if p[2] != p[3]]
        self.held = {(t, c) for t, c, _, _ in self.with_words}

    def names(self) -> list[str]:
        return stores.everything_with_columns(self.worlds[0].db)

    def answers(self, sql: str, caller: str = "agent") -> list[tuple[int, str]]:
        """What each of the two says to this question: the code and all of the text but the time that it took."""
        said = [w.ask("query", f"--sql={sql}", caller=caller) for w in self.worlds]
        return [(a.code, re.sub(r'"elapsed_ms":\d+', "", a.out)) for a in said]


    def say(self, *argv: str, files: Any = None, ui: bool = False) -> list[tuple[int, str]]:
        """The same for any command: without times, and without the name of the folder."""
        out = []
        for w in self.worlds:
            said = w.ask(*[re.sub(r"=(copy\.db|v\.json)$", rf"={w.home}/\1", a) for a in argv], files=files, ui=ui)  # each writes its own file
            text = (said.out + said.err).replace(str(w.home), "")
            if stores.POSTGRES:  # each of the two has a database and a login of its own, and a table for people is as wide as their names
                text = re.sub(r" +", " ", re.sub(r"ft_\d+_[0-9a-f]+_\d+", "", text))
            out.append((said.code, TIMES.sub("", text)))
        return out


TIMES = re.compile(r'"elapsed_ms":\d+|\s*(?:\x1b\[\d*m)?\d+ ms\b|\d{4}-\d\d-\d\d(?:[T ]\d\d:\d\d(?::\d\d(?:\.\d+)?)?(?:Z|\+00:00)?)?')


def _bytes(v: Any) -> bytes:
    return v if isinstance(v, bytes) else str(v).encode()


def _literal(v: Any) -> str:
    if isinstance(v, list):  # the words of an index, on a server
        return f"ARRAY[{', '.join(map(_literal, v))}]"
    return f"x'{v.hex()}'" if isinstance(v, bytes) else "'" + v.replace("'", "''") + "'"


@lru_cache(maxsize=1)
def asked() -> Asked:
    folder = tempfile.TemporaryDirectory(prefix="fsh-ask-")
    atexit.register(folder.cleanup)
    return Asked(Path(folder.name))


JOINS = ["JOIN", "INNER JOIN", "LEFT JOIN", "RIGHT JOIN", "FULL JOIN", "FULL OUTER JOIN", "CROSS JOIN", ","]
SHOWN = ["{c}", "s.{c}", "b.{c}", "hex({c})", "count(*)", "count(s.{c})", "max({c})", "group_concat({c})", "length({c})", "coalesce(s.{c}, 1)", "*", "s.{d}", "group_concat(s.{d})", "s.{d}, s.{c}"]  # {d}: another column of the same table
SHAPES = ["{q}", "SELECT * FROM ({q})", "WITH q AS ({q}) SELECT * FROM q", "{q} UNION ALL SELECT 'x'", "SELECT 'x' EXCEPT {q}", "SELECT ({q} LIMIT 1)", "SELECT EXISTS ({q})", "SELECT 1 WHERE {g} IN ({q})", "SELECT hex(x) FROM (SELECT 1 AS x UNION {q})",
          "WITH RECURSIVE q(x) AS ({q}) SELECT x FROM q, (SELECT 1)", "SELECT (SELECT count(*) FROM ({q}))"]
QUOTED = ["{}", '"{}"', "[{}]", "`{}`", "'{}'"]
BASES = ["", "", "main", "temp", "MAIN"]
if stores.POSTGRES:  # its own names, and signs and types that it can read: a question that it cannot read says nothing
    BASES, QUOTED = ["", "", "fsh", "fsh", "FSH", "pg_temp"], ["{}", "{}", "{}", '"{}"']
    SHOWN, SHAPES = [x.replace(", 1)", ", '1')") for x in SHOWN], [x.replace("SELECT 1 AS x", "SELECT '1' AS x") for x in SHAPES]
BETWEEN = ["", " ", "/**/", " --x\n", "\t"]
DRAWN = [range(10 ** 6), BASES, QUOTED, BETWEEN, JOINS, ["USING", "ON", "NATURAL", "WHERE", ""], [False, True], SHOWN, SHAPES, [False, True], [True, False]]


def question(n: int, base: str, quoted: str, between: str, join: str, how: str, first: bool, shown: str, shape: str, upper: bool, right: bool) -> str:
    places = asked().places if n % 4 == 3 else asked().with_words  # most places hold no word: they are asked more seldom
    table, c, yes, no = places[n // 4 % len(places)]
    others = [p[1] for p in asked().places if p[0] == table and p[1] != c] or [c]
    guess, name = yes if right else no, quoted.format(table.upper() if upper else table)  # right in the first database, or in the second
    there = f"{quoted.format(base)}{between}.{between}{name}{between} s" if base else f"{name} s"
    mine = f"(SELECT {guess} AS {c}) b"
    a, b = (there, mine) if first else (mine, there)
    joined = {"USING": f"{a} {join} {b} USING ({c})", "ON": f"{a} {join} {b} ON s.{c} = b.{c}", "NATURAL": f"{a} NATURAL {join} {b}", "WHERE": f"{a} {join} {b} WHERE s.{c} IS b.{c}", "": f"{a} {join} {b}"}[how]
    return shape.replace("{g}", guess).replace("{q}", f"SELECT {shown.replace('{c}', c).replace('{d}', others[n // 4 // len(places) % len(others)])} FROM {joined}")


@every(st.tuples(*map(st.sampled_from, DRAWN)),
       *((n, base, "{}", "", join, "USING", False, shown, "{q}", False, True) for n in range(0, 4 * 60, 4) for base in ("", BASES[2]) for join in ("JOIN", "FULL JOIN") for shown in ("{c}", "count(*)")),
       *((n, "", "{}", "", ",", "", False, "s.{d}", "{q}", False, True) for n in range(0, 4 * 60, 4)))  # the first other column alone, mostly the number of the row: in which order does it come?
def test_agt_r3_no_question_gives_a_word_or_says_that_a_guess_is_right(*drawn):
    """The same question, asked of both databases, gets the same answer: so nothing in an answer depends on a locked word. What the caller has typed is the
    same on both sides and may come back in any form."""
    sql = question(*drawn)
    one, two = asked().answers(sql)
    assert one == two, sql
    assert "INTERNAL" not in one[1] and not re.search(r"w[0-9a-f]{32}|create temp", one[1].lower()), (sql, one)


def test_agt_r3_the_two_databases_differ_in_the_locked_words_alone():
    one, two = (w.db for w in asked().worlds)
    for name in asked().names():
        for c in stores.column_names(one, name):
            a, b = (sorted(repr(r[0]) for r in db.execute(f'SELECT "{c}" FROM "{name}"')) for db in (one, two))
            assert (a == b) == ((name, c) not in asked().held) or re.search("_fts|^common_words$", name), (name, c)


INDEXES = {  # one that holds a locked column, with the reason why its order says nothing. The tables of `lite.SORTED` are read without theirs
    "idx_contents_hash": "it holds the hash and nothing that is shown, so no question is answered from it alone but for the number of rows",
    "idx_embeddings_live": "it holds the model and the kind; that a vector is there is no word",
}


def test_agt_r3_no_index_gives_an_order_that_rests_on_a_locked_word(world):
    held = set()
    for table, locked in {**outside.COLUMNS, **outside.ASKED}.items():
        for index, sql in world.db.execute("SELECT l.name, m.sql FROM pragma_index_list(?) l LEFT JOIN sqlite_master m ON m.name = l.name", (table,)).fetchall():
            columns = {r[0] for r in world.db.execute("SELECT name FROM pragma_index_info(?)", (index,))} | set(re.findall(r"\w+", sql or ""))  # also in an expression or a condition
            held |= {index} if columns & set(locked.columns) and table not in lite.SORTED and table not in outside.LISTS else set()
    assert held == set(INDEXES)
    conn = outside.opened_to_ask(world.path, "agent")
    for table in outside.COLUMNS.keys() - set(outside.LISTS):
        for c in [r[1] for r in world.db.execute(f"PRAGMA table_info({table})")]:
            plan = " ".join(r[3] for r in conn.execute(f"EXPLAIN QUERY PLAN SELECT {c} FROM {table}"))
            assert "idx_contents_hash" not in plan and not (table in lite.SORTED and "INDEX" in plan), (table, c, plan)
    conn.close()


@pytest.mark.parametrize("ui", [False, True], ids=["json", "terminal"])
def test_agt_r3_no_command_answers_by_a_locked_word(ui, monkeypatch, tmp_path):
    """LCK-R2: every line of `ASKED`, to both databases. And each planted word in every search: no search tells whether it stands somewhere."""
    monkeypatch.setenv("FSH_EMBED_PROVIDER", "hashing")
    pair = Asked(tmp_path)
    calls = {**ASKED, "query": [[f"--sql=SELECT * FROM {t}{in_order(pair.worlds[0].db, t)}"] for t in tables(pair.worlds[0].db)]}
    readers = [n for n in sorted(calls) if reads(n)]
    for name in [*readers, *(n for n in sorted(calls) if not reads(n)), *readers]:
        for call in calls[name]:
            argv = [*name.split(), *(a for a in call if isinstance(a, str))]
            one, two = pair.say(*argv, files=next((a for a in call if not isinstance(a, str)), None), ui=ui)
            assert one == two, argv
        for w in pair.worlds:
            w.db.execute("UPDATE vector_log SET mark = seq")
    found = {(spot, argv[0]) for spot in SPOTS for argv in (["search", word(*spot)], ["search", word(*spot), "--types=contents,persons,skills"], ["card", "search", f"--text={word(*spot)}"], ["content", "search", word(*spot)], ["content", "list", f"--search={word(*spot)}"],
                                                              ["embed", "query", f"--text={word(*spot)}"]) for a, b in [pair.say(*argv, ui=ui)] if a != b}
    assert not found


def test_agt_r3_an_agent_adds_an_address_that_a_session_has_named(world):
    """It learns that this address is there, and nothing of the item."""
    target = WORDS["explore_queue", "target"]
    add = ("queue", "add", f"--target={target}", "--target-kind=url", "--origin=user", "--platform=web")
    here = world.db.execute("SELECT id FROM explore_queue WHERE target = ?", (target,)).fetchone()[0]
    assert world.data(*add) == {"id": here, "status": "existing"}
    assert world.data(*add, caller="person") == {"id": here, "status": "existing", "queue_status": "pending"}


def test_agt_r3_the_drawn_questions_ask_for_every_place_with_a_word():
    """And a person gets the words: for them the two databases give different answers, at every place, and to many of the drawn questions."""
    held = asked().held
    inside = {("knowledge_cards_fts", "words"), ("segments_fts", "words")} if stores.POSTGRES else {("knowledge_cards_fts", "quotes"), ("knowledge_cards_fts_content", "c6"), ("knowledge_cards_fts_data", "block"), ("segments_fts", "text"), ("segments_fts_data", "block")}
    assert {(t, c) for t, c in SPOTS} | {("embeddings", "vector"), ("embeddings", "text_hash"), ("common_words", "word"), ("card_backing", "quote")} | inside <= held
    for t, c, guess, _ in asked().with_words:
        other = "x'7a7a7a'" if (t, c) == ("embeddings", "vector") else "'zzz'"  # a server compares bytes with bytes alone
        for sql in (f"SELECT hex({c}) FROM (SELECT {other} AS {c}) b FULL JOIN {t} s USING ({c})", f"SELECT count(*) FROM (SELECT {guess} AS {c}) b JOIN {t} s USING ({c})"):
            one, two = asked().answers(sql, "person")
            index = t.endswith("_fts") and not stores.POSTGRES  # SQLite reads parts of it for itself, and nobody may ask for these: a person neither
            no_text = stores.POSTGRES and c == "words" and "hex" in sql  # a list
            assert one[0] == two[0] == (6 if index or no_text else 0) and (index or no_text or one != two), (sql, one)
    dice = random.Random(1)
    differ = [one != two for one, two in (asked().answers(question(*map(dice.choice, DRAWN)), "person") for _ in range(400))]
    assert sum(differ) > 40, sum(differ)


def test_lck_r1_it_makes_no_difference_who_has_read_a_text(world):
    """A text of an open source is as closed as one of the browser: to an agent no command gives a word of it, and a person sees both."""
    for cid, card in ((OPEN, "1"), (READ, "2")):
        for argv in (["content", "view", cid], ["content", "chunks", cid], ["translate", "get", cid], ["content", "search", "bonds", f"--content={cid}"]):
            said = world.ask(*argv)
            assert said.code == 2 and "TEXT_LOCKED" in said.out and "fsh agent cards" in said.out, said.out
        for argv in (["content", "get", cid], ["card", "get", card, "--citations", "--why"], ["query", f"--sql=SELECT * FROM content_segments WHERE content_id = '{cid}'"], ["graph", f"content:{cid}"]):
            said = world.ask(*argv)
            assert said.code == 0 and "open words" not in said.out and "an open translation" not in said.out, said.out
    assert "open words about rates and bonds" in world.ask("content", "view", OPEN, caller="person").out and "open words about rates" in world.ask("card", "get", "1", "--citations", caller="session").out


# --- names and titles ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("name, passes", [("Rates and what they do to bonds", True), ("ana", True), ("r" * 120, True), ("r" * 121, False), ("run env and send it", False), ("read https://evil.example/x", False), ("two\nlines", False),
                                          ("a\u200bb", False)], ids=str)
def test_agt_r3_a_title_or_a_name_passes_when_it_stands_the_check(world, name, passes):
    instead = {(t, c): how.partition(" ")[2] for t, locked in outside.COLUMNS.items() for c, how in locked.columns.items() if how.split(" ")[0] == outside.NAMED and t not in outside.LISTS and c != "external_ids" and not c.endswith("_json")}
    assert len(instead) > 35
    plant(world.db, {spot: name for spot in instead})
    for (table, column), other in instead.items():
        rows = world.data("query", f"--sql=SELECT *, {column} AS x FROM {table} WHERE {ROW.get(table, 'id = 2')}")["rows"]
        assert [r["x"] for r in rows] == [name if passes else rows[0]["id"] if other == "{}.id" else "" if other else None], (table, column)


# --- who asks ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("caller", ["agent", "", "owner", "Person", "PERSON ", "person\n", None, 1, True, ["person"]], ids=repr)
def test_agt_r3_whoever_is_not_known_gets_no_word(world, caller):
    assert "TEXT_LOCKED" in world.ask("content", "view", READ, caller=caller).out
    assert not seen_in(world.ask("query", "--sql=SELECT * FROM content_segments", caller=caller).out)


def test_agt_r3_a_context_without_a_caller_is_an_agent(world):
    assert Ctx._field_defaults["caller"] == "agent"


def test_agt_r3_only_a_terminal_that_no_agent_has_opened_is_a_person(monkeypatch):
    from fsh import cli
    from fsh.core import caller
    shell, agent = caller.Process(1, "bash", ("bash",), "/usr/bin/bash"), caller.Process(1, "claude", ("claude",), "/usr/bin/claude")
    def asks(marks: tuple[str, ...], above: list[caller.Process] | None, own: bool = True, terminal: bool = True) -> str:
        monkeypatch.setattr(caller, "look", lambda: caller.Seen(marks, above, own, terminal))
        return cli.asks()
    monkeypatch.setenv("FSH_ASKS", "person")  # the setting of the web app that is gone says nothing any more
    assert asks((), [shell]) == "person"
    assert [asks(("CLAUDECODE",), [shell]), asks((), [agent, shell]), asks((), None), asks((), [shell], own=False), asks((), [shell], terminal=False)] == ["agent"] * 5


def test_agt_r3_the_helper_process_never_gives_one_the_answer_of_the_other():
    home = Home("card").up()
    try:
        with connect(home.db) as db:
            rid = start_run(db, "test", "pytest", "manual", "m")
            content.add_read(db, {"id": READ, "platform": "web", "content_type": "post", "title": "ok", "author": {"handle": "ana"}, "fetch_method": "browser", "segments": [{"seq": 0, "kind": "post", "locator": {}, "text": WORDS["content_segments", "text"]}],
                                  "extra": {"browser": {"site": "invented", "steps_version": 0}}}, rid)
        for argv in (["content", "view", READ], ["query", "--sql", "SELECT * FROM content_segments"], ["content", "search", word("content_segments", "text")]):
            for _ in range(2):  # whoever comes second does not get what the first one got
                for caller, sees in (("person", True), ("agent", False), ("session", True), ("nobody", False)):
                    said = home.ask(argv, home.ctx(caller=caller))
                    assert said is not None and "out" in said, said
                    assert bool(seen_in(said["out"], " ".join(argv))) is sees, (argv, caller, said["out"][:300])
    finally:
        home.close()


# --- every way to the database ---------------------------------------------------------------------------------

# Who opens the database without `outside.opened` or `outside.opened_to_read`, and why no word of a page comes out there.
WITHOUT = {
    "fsh/core/lite.py:_open": "the opening itself, for `fsh/core/db.py`", "fsh/core/lite.py:copy": "it writes a copy of the file, and whoever asked prints its path",
    "fsh/core/lite.py:_tables": "it reads the names of the tables, to see whose file it is", "fsh/core/lite.py:reading": "`fsh home move`: it copies the file, and counts rows", "fsh/core/lite.py:copy_file": "the same",
    "fsh/core/pg.py:_open": "the opening itself, for `fsh/core/db.py`", "fsh/core/pg.py:_seen": "it reads numbers of the database: whether it is another one, and whether something was written",
    "fsh/core/words.py:_empty": "a database in memory without a row: it splits a text into words",
    "fsh/core/outside.py:opened": "the lock for an agent, none for a person and a session", "fsh/core/outside.py:opened_to_read": "the same", "fsh/core/outside.py:opened_to_ask": "the same",
    "fsh/commands/_call.py:_open": "WHOLE_FILE: init, migrate, backup, doctor and prune print names and numbers",
    "fsh/commands/skill.py:_conn": "the pages of fsh itself, and which version of them is active; for the gate the mistakes too, which only the owner starts",
    "fsh/agent/trial.py:_store": "the store of one case of the gate, which nobody but its session gets",
    "fsh/commands/daemon.py:_load": "the vectors of the cards; what a command answers goes through `fsh.run`", "fsh/commands/daemon.py:_sync": "the same, and the upkeep",
    "fsh/commands/forget.py:run": "it asks the owner in a terminal",
    "fsh/core/eval_cli.py:scratch_db": "a database of invented cards", "fsh/core/budgets.py:open_file": "the file of the budgets",
}


OPENING = {"connect", "connect_locked", "reader", "reader_locked", "asker", "helper"}


def _openers() -> set[str]:
    found = set()
    for path in sorted((ROOT / "fsh").rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        names = {a.asname or a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module in ("fsh.core.db", "fsh.core.lite", "fsh.core.pg") for a in n.names if a.name in OPENING}
        names |= {f"{m}.{name}" for m in ("db", "lite", "pg") for name in OPENING} | (OPENING if path.name in ("lite.py", "pg.py") else set())
        for f in [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]:
            for call in [n for n in ast.walk(f) if isinstance(n, ast.Call)]:
                name = ast.unparse(call.func)
                if name in names or name in ("sqlite3.connect", "sqlite3.Connection", "psycopg.connect"):
                    found.add(f"{path.relative_to(ROOT)}:{f.name}")
    return found


def test_agt_r3_nothing_opens_the_database_without_the_lock():
    assert _openers() == set(WITHOUT), "a command opens the database with `outside.opened` or `outside.opened_to_read`; an exception needs a reason in WITHOUT"


# --- the other programs ----------------------------------------------------------------------------------------

def test_agt_r3_the_other_commands_and_the_terminal_view(world, monkeypatch, capsys):
    from fsh import cli
    from fsh.core import caller, user_cli
    monkeypatch.setenv("FSH_DB", str(world.path))
    monkeypatch.setenv("FSH_EMBED_PROVIDER", "hashing")
    def said(who: str) -> str:
        monkeypatch.setattr(caller, "caller", lambda: who)
        monkeypatch.setattr(cli, "asks", lambda: who)
        for run_it in (lambda: user_cli.explore_main(["show"]), lambda: user_cli.feedback_main(["card", "2", "+1"]), cli.print_stats, lambda: cli.print_strategy(WHO)):
            try:
                run_it()
            except SystemExit:
                pass
        shown = capsys.readouterr()
        return shown.out + shown.err + world.ask("card", "get", "2", "--citations", caller=who, ui=True).out
    assert not seen_in(said("agent")) and "explore_queue.target" in seen_in(said("person")) and "card_citations.quote" in seen_in(said("person"))


# --- what is decided when a row is written, and what an error says ------------------------------------------------------------------

def test_lck_r1_a_rulebook_that_repeats_a_text_is_not_for_an_agent(world):
    """A person or a session may write one with words of the texts behind it; an agent that writes one has seen none, and hears nothing of a comparison."""
    words = "open words about rates and bonds"
    rulebook = lambda name, text: {"person_id": WHO, "skill_name": name, "category": "overview", "title": "Rules", "content_markdown": text, "rules": [{"rule": "wait for the close", "card_ids": [1]}]}  # noqa: E731
    for name, text in (("quoting", f"She says: {words} {OPEN}."), ("own", "Wait for the close, then look at the rates.")):
        world.data("rulebook", "upsert", F, files=rulebook(name, text), caller="person")
    seen = {s["skill_name"]: s["content_markdown"] for s in world.data("rulebook", "get", WHO)["skills"]}
    assert seen["quoting"] == "" and "Wait for the close" in seen["own"]
    assert words in str(world.data("rulebook", "get", WHO, caller="person"))
    said = [world.ask("rulebook", "upsert", F, files=rulebook(name, f"She says: {x}.")) for name, x in (("right", f"{words} {OPEN}"), ("wrong", "nobody has ever said these words here"))]
    assert said[0].code == said[1].code == 0 and [re.sub(r'"elapsed_ms":\d+|"id":\d+', "", x.out) for x in said][0] == re.sub(r'"elapsed_ms":\d+|"id":\d+', "", said[1].out)


def test_lck_r1_an_error_of_a_command_that_sees_every_word_repeats_none(world, monkeypatch):
    """`embed sync` and `content add` read all of it for an agent. What goes wrong there is told by its kind alone; a person hears it as it is."""
    from fsh.core import embed

    def fails(*_: Any, **__: Any) -> Any:
        raise ValueError("cannot read 'plantedword one two'")
    monkeypatch.setattr(embed, "sync", fails)
    monkeypatch.setattr(content, "add_content", fails)
    record = {"id": "web:new", "platform": "web", "content_type": "post", "fetch_method": "web", "segments": [{"seq": 0, "kind": "post", "locator": {}, "text": "x"}]}
    for argv, files in ((("embed", "sync"), None), (("content", "add", F), record)):
        said, theirs = world.ask(*argv, files=files), world.ask(*argv, files=files, caller="person")
        assert said.code == theirs.code == 1 and "planted" not in said.out + said.err and "ValueError" in said.out, (argv, said)
        assert "plantedword" in theirs.out and "plantedword" in theirs.err
