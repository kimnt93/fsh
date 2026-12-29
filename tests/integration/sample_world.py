"""A store with invented cards of invented versions, for the tests of samples, take-backs and pauses (FSH-16). Cards come in as `commit_one` stores them, without the
checks of their words, which other tests hold; everything after that is done by fsh. The clock is that of the test."""

from __future__ import annotations

import json
from contextlib import contextmanager
from datetime import datetime, timedelta
from typing import Any, Iterator
from unittest import mock

from fsh.core import cards, drift, versions
from fsh.core.db import connect, dumps
from tests import stores
from tests.conftest import make_card
from tests.integration import support_world

V, OLD, NEXT = "aaaaaaaaaaa1", "aaaaaaaaaaa2", "aaaaaaaaaaa3"
SAID = support_world.SAID
START = "2026-12-01T09:00:00Z"  # a Tuesday
QUESTION = {"name": "Nobody Known", "handle": "nobody"}


class Store:
    """`with samples() as w:`; `w.card(V)` makes a new card, `w.now` is the time."""

    def __init__(self, conn: Any) -> None:
        self.conn, self.now, self.n = conn, START, 0
        self._moved = stores.with_clock(conn, lambda: self.now)  # the clock of the triggers, too
        for version, state in ((V, "active"), (OLD, "retired")):
            self.version(version, state)
        self.run = conn.execute("INSERT INTO agent_runs (skill, goal, harness, model) VALUES ('test', 'x', 'manual', 'm') RETURNING id").fetchone()[0]

    def version(self, version: str, state: str, skill: str = "fsh-cards") -> None:
        pages = {"fsh-cards": {"cards.md": version}, "fsh-people": {"people.md": version, "review.md": version}, "fsh-improve": {"judge.md": version}}[skill]
        self.conn.execute("INSERT INTO skill_versions (skill, version, state, pages_json, since, why, by) VALUES (?, ?, ?, ?, ?, 'a test', 'fsh')", (skill, version, state, dumps(pages), self.now))

    def wait(self, days: float = 0, seconds: int = 0) -> None:
        self.now = (datetime.fromisoformat(self.now.replace("Z", "+00:00")) + timedelta(days=days, seconds=seconds)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self._moved()

    def text(self, site: str | None = None, author: str | None = "ana", source: str | None = None, copy: str | None = None, steps: int = 1) -> str:
        self.n += 1
        cid = f"web:text-{self.n}"
        self.conn.execute("INSERT INTO contents (id, source_id, platform, content_type, title, url, author_handle, published_at, fetch_method, fetched_at, duplicate_of) VALUES (?, ?, 'web', 'post', ?, ?, ?, '2026-11-20', 'http', ?, ?)",
                          (cid, source, f"Text {self.n}", f"https://pages.example/{self.n}", author, self.now, copy))
        self.conn.execute("INSERT INTO content_segments (content_id, seq, kind, locator_json, text) VALUES (?, 0, 'text', '{}', ?)", (cid, f"{SAID}, note {self.n}."))
        if site:
            self.conn.execute("INSERT INTO browser_texts (content_id, site, steps_version, read_at) VALUES (?, ?, ?, ?)", (cid, site, steps, self.now))
        return cid

    def _decided(self, decision: str, version: str, card: int, new: dict[str, Any], run: int | None) -> int:
        return self.conn.execute("INSERT INTO dedup_decisions (fingerprint, new_card_json, candidate_ids_json, decision, target_card, result_card, rationale, produced_by, run_id, transformer_version, created_at) "
                                 "VALUES (?, ?, '[]', ?, ?, ?, 'read it', 'x', ?, ?, ?)", (f"f{self.n}-{card}-{version}", dumps(new), decision, card if decision in ("same", "refines", "disputes") else None, card, run or self.run, version, self.now)).lastrowid

    def _new(self, text: str | None, **more: Any) -> dict[str, Any]:
        cid = text or self.text()
        return make_card(subject=f"gaps, case {self.n}", claim=f"IF breakout position AND {self.n} days since entry THEN EXIT_PARTIAL 1/4 of position",
                         citation={"content_id": cid, "segment_seq": 0, "quote": SAID, "speaker": {"person_id": "ada", "handle": None, "role": "author", "confidence": 0.9}}, **more)

    def card(self, version: str = V, text: str | None = None, decision: str = "new", run: int | None = None, **more: Any) -> int:
        """A new card; `last` is the number of its decision."""
        new = self._new(text, **more)
        card = cards._insert_card(self.conn, new, run or self.run, version)
        cards._insert_citation(self.conn, card, new["citation"], "supports", "claimed", run or self.run, version)
        self.last = self._decided(decision, version, card, new, run)
        return card

    def quote(self, card: int, version: str, text: str | None = None, decision: str = "same", run: int | None = None) -> int:
        new = self._new(text)
        got = cards._insert_citation(self.conn, card, new["citation"], {"same": "supports", "refines": "refines", "disputes": "disputes"}[decision], "claimed", run or self.run, version)
        self._decided(decision, version, card, new, run)
        assert got
        return got

    # --- the samples

    def sampled(self, n: int, version: str = V) -> list[int]:
        """`n` cards of a version in a sample of their own, all of them for the owner: the numbers, in the order of the cards."""
        sample = self.conn.execute("INSERT INTO samples (skill, version, why, among, upto, drawn_at) VALUES ('fsh-cards', ?, 'cards', ?, 0, ?)", (version, n, self.now)).lastrowid
        out = []
        for _ in range(n):
            self.card(version)
            out.append(self.conn.execute("INSERT INTO sample_cards (number, sample_id, decision_id, for_owner) VALUES (?, ?, ?, 1)", (drift._number(self.conn), sample, self.last)).lastrowid)
        return [r[0] for r in self.conn.execute("SELECT number FROM sample_cards WHERE sample_id = ? ORDER BY decision_id", (sample,))]

    def owner(self, number: int, answer: str, cause: str | None = None, seconds: int | None = 5) -> dict[str, Any]:
        q = drift.shown(self.conn, number)
        return drift.answer_all(self.conn, [drift.Answer(number, q["mark"] if q else "0" * 12, answer, cause or ("quote" if answer == "wrong" else None), seconds)], self.run)

    def agent(self, number: int, answer: str, cause: str | None = None) -> None:
        self.judge = getattr(self, "judge", None) or versions.follow(self.conn, "fsh-improve")
        drift.judged(self.conn, number, answer, cause or ("quote" if answer == "wrong" else None), self.judge, self.run)

    def state(self, version: str = V, skill: str = "fsh-cards") -> str:
        return self.conn.execute("SELECT state FROM skill_versions WHERE skill = ? AND version = ?", (skill, version)).fetchone()[0]

    def rows(self, table: str) -> dict[Any, tuple[Any, ...]]:
        """The whole table, by its first column."""
        return {r[0]: tuple(r) for r in self.conn.execute(f"SELECT * FROM {table}")}

    def status(self, card: int) -> str:
        return self.conn.execute("SELECT status FROM knowledge_cards WHERE id = ?", (card,)).fetchone()[0]


@contextmanager
def clock(now: Any) -> Iterator[None]:
    with mock.patch.object(drift, "utc_now", now), mock.patch.object(versions, "utc_now", now), mock.patch.object(cards, "utc_now", now):
        yield


@contextmanager
def samples(path: Any = None) -> Iterator[Store]:
    """`path`: a store in a file, for what needs one, such as `forget`."""
    if path:
        stores.copy_to(support_world._empty(), path)
    conn = connect(path) if path else stores.copy_of(support_world._empty())
    try:
        w = Store(conn)
        with clock(lambda: w.now):
            yield w
    finally:
        conn.close()


def plain(shown: dict[str, Any]) -> str:
    """What a card says to whoever judges it, without the three numbers that differ from card to card."""
    return json.dumps({**shown, "id": 0, "mark": "", "card": {**shown["card"], "id": 0}}, sort_keys=True)
