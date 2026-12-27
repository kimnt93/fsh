"""A small database with one row or more in every table: a text and a person to forget, and others beside them. Everything here is invented."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from fsh.core import forget, migrations
from fsh.core.db import connect

TEXT, OTHER = "web:aaaa1111bbbb2222", "web:cccc3333dddd4444"
URL = "https://pages.example/essay"
PERSON, SOMEBODY = "ada-example", "ben-sample"
ITEMS = {"content": forget.Item("content", TEXT), "person": forget.Item("person", PERSON)}

# The rows. `run` and `other` rows are written by agents or belong to others; what they say is changed by `plant`.
ROWS: list[tuple[str, dict[str, Any]]] = [
    ("agent_runs", dict(id=50, skill="miner", goal="look", stats_json='{"n": 1}', errors_json='["none"]')),
    ("sources", dict(id="web:site:pages", platform="web", kind="site", url="https://pages.example", title="Pages", notes="a note", crawl_cursor="p2")),
    ("sources", dict(id="x:user:adaexample", platform="x", kind="user", url="https://x.com/adaexample", title="Ada's posts")),
    ("persons", dict(id=PERSON, canonical_name="Ada Example", bio="writes")), ("persons", dict(id="ada-old", canonical_name="A. Example", status="merged", merged_into=PERSON)),
    ("persons", dict(id=SOMEBODY, canonical_name="Ben Sample", moniker="Benny", bio="reads", trading_style="slow", primary_markets="bonds", verified_records="none", affiliation="Sample House", domains="macro", relevance="some")),
    ("contents", dict(id=TEXT, platform="web", content_type="article", source_id="web:site:pages", url=URL, title="An essay about gaps", content_hash="h1", process_status="processed", raw_path="data/raw/web/essay.json")),
    ("contents", dict(id="web:copy", platform="web", content_type="article", url="https://mirror.example/essay", title="An essay about gaps", content_hash="h1", duplicate_of=TEXT, process_status="skipped_duplicate")),
    ("contents", dict(id=OTHER, platform="web", content_type="article", source_id="web:site:pages", url="https://pages.example/reply", title="A reply", summary="short", process_error="none", parent_content_id=TEXT)),
    ("contents", dict(id="x:1", platform="x", content_type="post", source_id="x:user:adaexample", url="https://x.com/adaexample/status/1", author_handle="adaexample", person_id=PERSON)),
    ("contents", dict(id="x:2", platform="x", content_type="thread", url="https://x.com/bensample/status/2", title="A thread", author_handle="bensample")),
    ("content_segments", dict(id=1, content_id=TEXT, seq=0, kind="text", locator_json='{"para": 0}', text="Prices close most opening gaps.")),
    ("content_segments", dict(id=2, content_id=OTHER, seq=0, kind="text", locator_json='{"para": 0}', text="Many gaps stay open.")),
    ("content_segments", dict(id=3, content_id="x:1", seq=0, kind="text", locator_json="{}", text="Buy strength.", author_handle="adaexample", person_id=PERSON)),
    ("content_segments", dict(id=4, content_id="x:2", seq=0, kind="text", locator_json='{"comment_id": "a"}', text="What do you buy?", author_handle="bensample")),
    ("content_segments", dict(id=5, content_id="x:2", seq=1, kind="text", locator_json='{"comment_id": "b"}', text="Only strength.", author_handle="AdaExample", speaker_hint="Ada")),
    ("segment_translations", dict(content_id=TEXT, seq=0, text_en="Prices close most opening gaps.")), ("segment_translations", dict(content_id="x:2", seq=1, text_en="Only strength.")),
    *[("knowledge_cards", dict(id=i, card_version=1, kind="rule", domain="trading_strategy", category="trade_management", subject=f"subject {i}", claim="IF gap THEN fade", conditions_json='["open"]', instruments_json='["shares"]', regime_json='["calm"]',
                               terms_json='["gap"]', aliases_json='["fade"]', entities_json='["house"]', numbers_json='{"days": 3}', evidence_level="claimed", invalidation="none", notes="note", transformer_version="t", produced_by="p", **more))
      for i, more in ((1, {}), (2, {}), (3, {}), (4, {"status": "merged", "merged_into": 1}))],
    ("card_citations", dict(id=1, card_id=1, content_id=TEXT, segment_seq=0, quote="close most opening gaps", person_id=PERSON, run_id=50)), ("card_citations", dict(id=2, card_id=2, content_id=TEXT, segment_seq=0, quote="close most opening gaps")),
    ("card_citations", dict(id=3, card_id=2, content_id=OTHER, segment_seq=0, quote="gaps stay open", person_id=SOMEBODY)), ("card_citations", dict(id=4, card_id=3, content_id=OTHER, segment_seq=0, quote="Many gaps")),
    ("card_citations", dict(id=5, card_id=3, content_id="x:2", segment_seq=1, quote="Only strength")),
    ("card_citations", dict(id=6, card_id=2, content_id="x:2", segment_seq=0, quote="What do you buy?", person_id=SOMEBODY, stance="disputes", withdrawn_at="2026-02-01T00:00:00Z")),
    ("card_links", dict(from_card=2, to_card=3, relation="related", rationale="alike")), ("card_links", dict(from_card=1, to_card=3, relation="related", rationale="alike")),
    ("contradictions", dict(id=1, card_a=1, card_b=2)), ("contradiction_moves", dict(contradiction_id=1, state="explained", by="owner", reason="both hold", when_a="in calm markets", when_b="on news", added=3)),
    ("contradictions", dict(id=2, card_a=2, card_b=3)), ("contradiction_moves", dict(contradiction_id=2, state="open", by="agent", reason="the opposite")),
    ("card_history", dict(card_id=1, snapshot_json='{"claim": "old"}', reason="merge")), ("card_history", dict(card_id=2, snapshot_json='{"claim": "old"}', reason="merge")),
    ("card_suspensions", dict(card_id=3, why="tested", ended_at="2026-01-01T00:00:00Z")),
    *[("dedup_decisions", dict(id=i, fingerprint=f"f{i}", new_card_json=json.dumps({"claim": "IF gap", "citation": {"content_id": c, "segment_seq": 0, "quote": "close most opening gaps", "speaker": {"person_id": None}}}), candidate_ids_json="[2]", decision="new",
                               result_card=i, rationale="new to us", produced_by="p", review_note="fine")) for i, c in ((1, TEXT), (2, OTHER))],
    ("vocabulary", dict(term="gap", label="Gap", facet="pattern", definition="a jump")), ("vocabulary", dict(term="fade_it", label="Fade", facet="setup", definition="against", aliases_json='["fader"]', run_id=50)),
    ("vocabulary", dict(term="fade_more", label="Fade more", facet="setup", broader="fade_it", run_id=50)),
    ("mentions", dict(id=1, content_id=TEXT, subject="called ada example in web:site:pages", role="author", said_json='{"name": "Ada Example"}', status="linked", person_id=PERSON, proof="the owner decided")),
    ("mentions", dict(id=2, content_id=OTHER, subject="called ben sample in web:site:pages", role="author", said_json='{"name": "Ben Sample"}', status="linked", person_id=SOMEBODY, proof="the same account")),
    ("mention_keys", dict(key="called ada example in web:site:pages", mention_id=1)), ("mention_keys", dict(key="called ben sample in web:site:pages", mention_id=2)),
    ("page_accounts", dict(key="handle x adaexample", content_id=TEXT)), ("page_accounts", dict(key="handle x bensample", content_id=OTHER)),
    ("person_reviews", dict(id=1, kind="mention", subject="called ada example in web:site:pages", source="web:site:pages", said_json='{"name": "Ada Example"}', candidates_json='[{"id": "ada-example", "name": "Ada Example"}]', why="a name", status="settled")),
    ("person_reviews", dict(id=2, kind="mention", subject="called ben sample in web:site:pages", source="web:site:pages", said_json='{"name": "Ben Sample"}', candidates_json='[{"id": "ada-example", "name": "A"}, {"id": "ben-sample", "name": "B"}]', why="a name", status="settled")),
    ("person_review_keys", dict(key="called ada example in web:site:pages", review_id=1)), ("person_review_keys", dict(key="called ben sample in web:site:pages", review_id=2)),
    ("person_decisions", dict(id=1, review_id=1, answer="same", person_id=PERSON, reason="it says so", quote="Ada Example", by="owner")),
    ("person_decisions", dict(id=2, review_id=2, answer="same", person_id=SOMEBODY, reason="it says so", quote="Ben Sample", by="owner")), ("person_decisions", dict(id=3, review_id=2, answer="not_same", person_id=PERSON, reason="another", quote="Ben", by="owner")),
    ("person_aliases", dict(alias_key="ada example", alias="Ada Example", person_id=PERSON)), ("person_aliases", dict(alias_key="adaexample", alias="adaexample", platform="x", person_id=PERSON)), ("person_aliases", dict(alias_key="ben sample", alias="Ben Sample", person_id=SOMEBODY)),
    ("person_names", dict(person_id=PERSON, name="Ada E. Example")), ("person_names", dict(person_id=SOMEBODY, name="Benjamin Sample")), ("name_words", dict(word="benjamin", person_id=SOMEBODY, name="Benjamin Sample")),
    ("name_words", dict(word="ada", person_id=PERSON, name="Ada E. Example")), ("person_calls", dict(call="c1", person_id=PERSON)), ("person_calls", dict(call="c2", person_id=SOMEBODY)),
    ("person_appearances", dict(id=1, person_id=PERSON, content_id=TEXT, role="mentioned", evidence="named")), ("person_appearances", dict(id=2, person_id=PERSON, source_id="x:user:adaexample", role="owner", evidence="the profile says so")),
    ("person_appearances", dict(id=3, person_id=SOMEBODY, content_id=OTHER, role="author", evidence="the byline")), ("person_appearances", dict(id=4, person_id=PERSON, content_id=OTHER, role="author", evidence="the byline")),
    ("person_links", dict(id=1, person_id=PERSON, url="https://ada.example", kind="website", label="site", evidence="the profile links here")), ("person_links", dict(id=2, person_id=SOMEBODY, url="https://ben.example", kind="website", label="site", evidence="the profile links here")),
    ("person_images", dict(person_id=PERSON, source_url="https://ada.example/me.png", path="data/media/people/ada.png", sha256="s1")), ("person_images", dict(person_id=PERSON, source_url="https://ada.example/two.png", path="data/media/people/both.png", sha256="s2")),
    ("person_images", dict(person_id=SOMEBODY, source_url="https://ben.example/me.png", path="data/media/people/both.png", sha256="s2")),
    ("person_skills", dict(id=1, person_id=PERSON, skill_name="ada-rules", category="overview", title="Rules", content_markdown="Buy strength.", source_card_ids_json="[1]", produced_by="p")),
    ("person_skills", dict(id=2, person_id=SOMEBODY, skill_name="ben-rules", category="overview", title="Rules", summary="few", content_markdown="Wait.", rules_json='[{"rule": "wait"}]', source_card_ids_json="[2]", produced_by="p")),
    ("person_merges", dict(id=1, src="ada-old", dst=PERSON, by="owner", why="typed", src_updated_at="2026-01-01T00:00:00Z", last_decision=0)), ("person_merge_rows", dict(merge_id=1, tab="person_names", key='["Ada Old"]')),
    ("person_merges", dict(id=2, src="ben-sample", dst="cleo-invented", by="owner", why="typed", src_updated_at="2026-01-01T00:00:00Z", last_decision=0, undone_at="2026-01-02T00:00:00Z", undone_by="owner")),
    ("person_merge_rows", dict(merge_id=2, tab="person_names", key='["Benjamin Sample"]', back=1)), ("persons", dict(id="cleo-invented", canonical_name="Cleo Invented")),
    ("explore_queue", dict(id=1, target=URL, target_kind="url", platform="web", origin="user")), ("explore_queue", dict(id=2, target="https://else.example/a", target_kind="url", platform="web", origin="mention", origin_ref="somewhere", reason="linked", last_error="none")),
    ("leases", dict(kind="queue", ref="1", number=1, hand_outs=1, ends_at="2026-01-01T00:00:00Z", answer_json='{"title": "An essay about gaps"}')), ("leases", dict(kind="content", ref=TEXT, number=1, hand_outs=1, ends_at="2026-01-01T00:00:00Z")),
    ("leases", dict(kind="content", ref=OTHER, number=1, hand_outs=1, ends_at="2026-01-01T00:00:00Z", answer_json='{"n": "one"}')),
    ("seen_items", dict(key=TEXT, platform="web", url=URL, title="An essay about gaps")), ("seen_items", dict(key="web:else", platform="web", url="https://else.example/b", title="Else", source_id="web:site:else", note="skip")),
    ("history_entries", dict(url=URL, title="An essay about gaps")), ("history_entries", dict(url="https://else.example/c", title="Else")),
    ("knowledge_gaps", dict(query="do gaps stay open", query_card_json='{"terms": ["gap"]}', verdict="no_answer")), ("feedback", dict(target_type="answer", target_id="7", rating=1, comment="good")),
    ("lessons", dict(skill="miner", kind="other", observation="slow page", evidence="run 1", proposal="wait", ref="none")), ("common_words", dict(word="gaps", segments=9, upto_id=9)),
    ("embeddings", dict(kind="card", ref="1", model="m", dim=1, text_hash="a", vector=b"\x01")), ("embeddings", dict(kind="card", ref="3", model="m", dim=1, text_hash="a", vector=b"\x03")),
    ("embeddings", dict(kind="segment", ref="1", model="m", dim=1, text_hash="a", vector=b"\x04")), ("embeddings", dict(kind="person", ref=PERSON, model="m", dim=1, text_hash="a", vector=b"\x05")),
    ("agent_sessions", dict(id=1, kind="read", site="invented", task="posts about gaps", program="p", program_version="1", model="m", prompt_version="a", started_at="2026-01-01T00:00:00Z")),
    ("browser_sessions", dict(domain="else.example", cookie_count=1, bundle_id="b", imported_at="2026-01-01")), ("budget_usage", dict(platform="web", window_kind="day", window_start="2026-01-01")),
]
JSON_AS = {"terms_json": '["gap", "{}"]', "numbers_json": '{{"days of {}": 3}}', "rules_json": '[{{"rule": "wait for {}"}}]', "new_card_json": '{{"claim": "IF {}", "citation": {{"content_id": "' + OTHER + '", "segment_seq": 0}}}}'}


def build(path: Path) -> sqlite3.Connection:
    conn = connect(path)
    migrations.migrate(conn)
    with_all(conn)
    return conn


def with_all(conn: sqlite3.Connection) -> None:
    conn.execute("BEGIN")
    conn.execute("PRAGMA defer_foreign_keys = ON")
    for table, values in ROWS:
        conn.execute(f"INSERT INTO {table} ({', '.join(values)}) VALUES ({', '.join('?' * len(values))})", list(values.values()))
    conn.execute("COMMIT")


def files(home: Path) -> None:
    for name in ("raw/web/essay.json", f"records/web/{TEXT[4:]}.json", "media/people/ada.png", "media/people/both.png"):
        (home / name).parent.mkdir(parents=True, exist_ok=True)
        (home / name).write_text("x")


def mine(kind: str, table: str) -> str:
    """The rows of the item: SQL for `WHERE`."""
    if kind == "content":
        return {"contents": f"id = '{TEXT}'", "content_segments": f"content_id = '{TEXT}'", "segment_translations": f"content_id = '{TEXT}'", "mentions": "id = 1", "mention_keys": "mention_id = 1", "page_accounts": f"content_id = '{TEXT}'",
                "card_citations": f"content_id = '{TEXT}'", "person_reviews": "id = 1", "person_review_keys": "review_id = 1"}.get(table, "0")
    return {"persons": f"id = '{PERSON}'", "contents": "id = 'x:1'", "content_segments": "content_id = 'x:1' OR id = 5", "segment_translations": "content_id = 'x:2'", "sources": "id = 'x:user:adaexample'", "mentions": "id = 1", "mention_keys": "mention_id = 1",
            "card_citations": "id IN (1, 5)", "person_reviews": "id = 1", "person_review_keys": "review_id = 1", "person_images": f"person_id = '{PERSON}'", "person_links": "id = 1", "person_aliases": f"person_id = '{PERSON}' AND platform = ''"}.get(table, "0")


NOT_A_WORD = {"id", "content_id", "person_id", "source_id", "user_id", "parent_content_id", "duplicate_of", "merged_into", "src", "dst"}  # ids that other rows name


def places(conn: sqlite3.Connection, kind: str) -> list[tuple[str, str]]:
    """Every column in which a word of the item can stand: in its own rows, and in what agents and fsh have written. Read from the schema."""
    out = []
    for table in forget._tables(conn):
        for column, how in forget._columns(conn, table).items():
            if table == "person_decisions" and column in ("proposed", "ground", "seconds"):  # the schema takes the words of the program only: `test_migration_017.py`
                continue
            if how in ("free", "row", "clear") and not (table, column) in (("leases", "ref"), ("embeddings", "ref")) or column == "term":
                out.append((table, column))
            elif how == "kept" and column not in NOT_A_WORD and mine(kind, table) != "0" and (kind, table, column) != ("person", "content_segments", "author_handle"):  # by that their part in a thread is found
                out.append((table, column))
    return [p for p in out if conn.execute(f"SELECT 1 FROM {p[0]} LIMIT 1").fetchone()]


def plant(conn: sqlite3.Connection, kind: str, table: str, column: str, word: str) -> None:
    """Write the word into this column: in a row of the item where only that is theirs, else in every row."""
    how = forget.COLUMNS[table][column]
    where = mine(kind, table) if how == "kept" else "1"
    if column == "term":
        term = "".join(c for c in forget._plain(word) if c.isascii() and c.isalnum()) or "zz9"
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute("UPDATE vocabulary SET broader = ? WHERE broader = 'fade_it'", (f"{term}_it",))
        conn.execute("UPDATE vocabulary SET term = ? WHERE term = 'fade_it'", (f"{term}_it",))
        conn.execute("PRAGMA foreign_keys = ON")
        return
    if table == "vocabulary":
        where = "run_id IS NOT NULL"
    if column == "key" and table in ("mention_keys", "person_review_keys"):  # by these a question is found that nobody asks any more
        conn.execute("UPDATE mention_keys SET key = ? WHERE mention_id = 1", (f"called ada {word}",))
        conn.execute("UPDATE person_review_keys SET key = ? WHERE review_id = 1", (f"called ada {word}",))
        return
    keys = [r["name"] for r in conn.execute(f'PRAGMA table_info("{table}")') if r["pk"]]
    for n, row in enumerate(conn.execute(f"SELECT {', '.join(keys)} FROM {table} WHERE {where}").fetchall()):
        if column.endswith("_json") or column == "external_ids":
            value = JSON_AS.get(column, '{{"say": "it is {}", "more": [["{}"], {{"{}": 1}}]}}').replace("{}", json.dumps(word, ensure_ascii=False)[1:-1]).replace("{{", "{").replace("}}", "}")
        elif column == "key" and table == "person_merge_rows":
            value = json.dumps([word], ensure_ascii=False)
        else:
            value = {"url": "https://pages.example/{}/{n}", "target": "https://pages.example/{}/{n}", "word": "{}"}.get(column, "about {}, {n}" if column not in ("alias_key", "alias", "name") else "Ada {} {n}").replace("{n}", str(n) if n else "").replace("{}", word)
        conn.execute(f"UPDATE {table} SET {column} = ? WHERE {' AND '.join(f'{k} = ?' for k in keys)}", (value, *row))
