"""A store with a clock that the test moves: cards, people and quotes come in through the real functions, each on its day. Everything here is invented."""

from __future__ import annotations

import functools
import json
import sqlite3
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from fsh.core import cards, content, contradictions, embed, forget, migrations, person_merge, persons, support, vocab
from fsh.core.db import connect
from tests.conftest import make_card

SEED = Path(__file__).resolve().parents[2] / ".agents/skills/knowledge-transformer/references/vocabulary_seed.json"
PEOPLE = ("ada", "ben", "cleo", "dora", "ed", "flo", "gus")
SAID = "Gaps close fast in calm markets"


def ready(conn: sqlite3.Connection) -> None:
    conn.execute("UPDATE agent_runs SET skill = 'test' WHERE id = 1")  # the run of the first migrations
    conn.execute("UPDATE schema_migrations SET applied_at = '2025-01-01 00:00:00'")  # before the clock of these tests
    vocab.add(conn, json.loads(SEED.read_text(encoding="utf-8")), 1)
    conn.executemany("INSERT INTO persons (id, canonical_name) VALUES (?, ?)", [(p, f"{p.title()} Example") for p in PEOPLE])


@functools.cache
def _empty() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:", isolation_level=None)
    conn.row_factory = sqlite3.Row
    migrations.migrate(conn)
    ready(conn)
    return conn


class World:
    def __init__(self, monkeypatch: Any, path: Path | None = None) -> None:
        self.day, self.n, self.k = date(2026, 1, 1), 0, 0
        self.conn = connect(path) if path else sqlite3.connect(":memory:", isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        _empty().backup(self.conn)
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.plain = sqlite3.connect(":memory:")
        for name in ("strftime", "date"):  # the clock of the triggers, too
            self.conn.create_function(name, -1, functools.partial(self._sql, name))
        for module in (cards, contradictions, forget, person_merge, persons, embed, content):
            if hasattr(module, "utc_now"):
                monkeypatch.setattr(module, "utc_now", self.now)

    def _sql(self, name: str, *args: Any) -> Any:
        values = [self.now() if a == "now" else a for a in args]
        return self.plain.execute(f"SELECT {name}({', '.join('?' * len(values))})", values).fetchone()[0]

    def now(self) -> str:
        return f"{self.day}T12:00:00Z"

    def today(self) -> str:
        return str(self.day)

    def wait(self, days: int) -> None:
        self.day += timedelta(days=days)

    def close(self) -> None:
        self.conn.close()
        self.plain.close()

    def text(self, published: str | None = None) -> str:
        self.n += 1
        cid = f"web:text-{self.n}"
        self.conn.execute("INSERT INTO contents (id, platform, content_type, title, url, published_at, fetch_method, fetched_at) VALUES (?, 'web', 'article', ?, ?, ?, 'http', ?)", (cid, f"Text {self.n}", f"https://pages.example/{self.n}", published, self.now()))
        self.conn.execute("INSERT INTO content_segments (content_id, seq, kind, locator_json, text) VALUES (?, 0, 'text', '{\"para\": 1}', ?)", (cid, f"{SAID}, note {self.n}."))
        return cid

    def _decide(self, decision: str, card: int | None, who: str | None, level: str, published: str | None, cid: str | None = None, **more: Any) -> dict[str, Any]:
        cid = cid or self.text(published)
        if who:  # it is settled that they speak there
            self.conn.execute("INSERT OR IGNORE INTO person_appearances (person_id, content_id, role, match_status, evidence) VALUES (?, ?, 'author', 'confirmed', 'the byline')", (persons.resolve_id(self.conn, who), cid))
        speaker = {"person_id": who, "handle": None, "role": "author" if who else "unknown", "confidence": 0.9}
        self.k += 1
        new = make_card(subject=f"gaps close fast, case {self.k}", claim=f"IF breakout position AND {self.k} days since entry THEN EXIT_PARTIAL 1/4 of position", evidence_level=level, citation={"content_id": cid, "segment_seq": 0, "quote": SAID, "speaker": speaker})
        dec = {"new_card": new, "candidate_ids": [card] if card else [], "decision": decision, "rationale": "read it", **({"target_card_id": card} if card else {}), **more}
        got = cards.commit_decisions(self.conn, [dec], 1)[0]
        assert got["status"] == "committed", got
        return got

    def card(self, who: str | None = "ada", level: str = "claimed", published: str | None = None, **more: Any) -> int:
        return self._decide("new", None, who, level, published, **more)["result_card"]

    def quote(self, card: int, who: str | None = "ada", against: bool = False, level: str = "claimed", published: str | None = None, cid: str | None = None) -> int:
        self._decide("disputes" if against else "same", card, who, level, published, cid)
        return self.conn.execute("SELECT MAX(id) FROM card_citations").fetchone()[0]

    def change(self, quote: int, **more: Any) -> dict[str, Any]:
        return cards.change_quote(self.conn, quote, "read it again", 1, **more)

    def contradict(self, a: int, b: int) -> int:
        cards.link_cards(self.conn, a, b, "contradicts", "the opposite", 1)
        return contradictions.between(self.conn, a, b)[0]["id"]

    def decide(self, number: int, state: str, when_a: str | None = None, when_b: str | None = None, by: str = "agent") -> dict[str, Any]:
        return contradictions.decide(self.conn, number, state, "read both", 1, by, when_a, when_b)

    def value(self, card: int, day: str | None = None) -> int | None:
        return self.support(card, day)["value"]

    def support(self, card: int, day: str | None = None) -> dict[str, Any]:
        return cards.get_card(self.conn, card, as_of=day, today=self.now())["support"]

    def status(self, card: int) -> str:
        return self.conn.execute("SELECT status FROM knowledge_cards WHERE id = ?", (card,)).fetchone()[0]

    def in_order(self) -> None:
        """What must hold after every step, whatever came before it."""
        c = self.conn
        assert not c.execute("SELECT id FROM knowledge_cards k WHERE status = 'active' AND NOT EXISTS (SELECT 1 FROM card_citations WHERE card_id = k.id AND withdrawn_at IS NULL)").fetchall(), "CNF-R4: an active card without a live quote"
        all_ = [r[0] for r in c.execute("SELECT id FROM knowledge_cards")]
        live = {r[0] for r in c.execute("SELECT card_id FROM card_citations WHERE withdrawn_at IS NULL")}
        now = support.of_cards(c, all_, support.day_number(self.today()))
        assert {k for k, s in now.items() if s["value"] is not None} == live, "CNF-R4: a value stands exactly where a live quote is"
        last = [tuple(r) for r in c.execute("SELECT s.citation_id, s.said_on, s.stance, s.evidence_level, s.live, s.kind FROM quote_states s WHERE s.id IN (SELECT MAX(id) FROM quote_states GROUP BY citation_id) ORDER BY 1")]
        assert last == [tuple(r) for r in c.execute("SELECT c.id, c.said_on, c.stance, c.evidence_level, c.withdrawn_at IS NULL, k.kind FROM card_citations c JOIN knowledge_cards k ON k.id = c.card_id ORDER BY 1")], "the newest row about a quote says what the quote says"
        assert not c.execute("SELECT 1 FROM quote_states a JOIN quote_states b ON b.citation_id = a.citation_id AND b.id > a.id AND b.at < a.at").fetchone(), "no row is older than the one before it"
        lead = support.leads(c, "knowledge_cards", all_)
        states = {r["id"]: (r["card_a"], r["card_b"], r["state"]) for r in c.execute(f"SELECT x.id, x.card_a, x.card_b, m.state FROM contradictions x JOIN contradiction_moves m ON m.id = {contradictions.LAST}")}
        want = {(min(p), max(p)) for a, b, state in states.values() if state != "withdrawn" and len(p := {lead[a], lead[b]}) == 2}
        links = [(min(r), max(r)) for r in map(tuple, c.execute("SELECT from_card, to_card FROM card_links WHERE relation = 'contradicts'"))]
        assert sorted(links) == sorted(want), "the links with `contradicts` are the contradictions that are not withdrawn"
