"""The sessions of the gate (`fsh/core/gate.py`): an agent program does a case with given pages. A card session works on a store of its own, always SQLite, in the
private folder of the sessions; a session about people gets its questions as they are and needs none. Nothing of either comes into the owner's store.

    Room ── start.db (every migration and the vocabulary) ─copy─► case.db, for one session and gone after it

A store that a killed gate has left goes with its room, at the start of the next session of any kind (`launch.Room`)."""

from __future__ import annotations

import logging
import shutil
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Mapping, Sequence

from fsh.agent import launch, loop
from fsh.agent.cards import Cards
from fsh.agent.launch import SECONDS
from fsh.agent.people import People
from fsh.agent.programs import PROGRAMS
from fsh.core import cards as cards_mod, content, eval_cli, persons, versions
from fsh.core.db import Connection, connect, dumps, loads, transaction
from fsh.core.gate import Did, Made
from fsh.core.ids import utc_now
from fsh.core.output import CliError

EXTRA = {"card_version": 1, "terms": [], "conditions": [], "instruments": [], "regime": [], "aliases": [], "entities": [], "numbers": {}}


class Tried(Cards):
    """The tools of a card session. It keeps the decisions as they were handed in, because the store writes the links of a card apart from it."""

    def __init__(self, *a: Any) -> None:
        self.handed: dict[str, dict[str, Any]] = {}
        super().__init__(*a)

    def _hand_in(self, cards: list[dict[str, Any]]) -> str:
        out = super()._hand_in(cards)
        for d in cards:
            self.handed.setdefault(cards_mod.fingerprint(d["new_card"]), d)
        return out


class Asked(People):
    """The tools of a session about people, for questions that are given. An answer is checked as `persons.decide` would, and stored nowhere."""

    def __init__(self, questions: Sequence[Mapping[str, Any]]) -> None:
        from fsh.agent import people
        self.TOOLS = people.tools()
        self.given = {int(q["number"]): dict(q) for q in questions}
        self.answers: dict[int, dict[str, Any]] = {}
        self._left, self._labels, self._items, self._result = list(self.given), {}, 0, None

    def _asked(self, number: int) -> dict[str, Any]:
        return {k: v for k, v in self.given[number].items() if k != "number"}

    def _keep(self, number: int, as_: str, reason: str, quote: str, person: str | None, ground: str | None) -> str:
        answer = {"as": as_, "person": person, "ground": ground, "quote": quote, "reason": reason}
        if number in self.answers:
            raise CliError("CONFLICT", f"question {number} is answered")
        if why := eval_cli.unusable(self.given[number], answer):
            raise CliError("VALIDATION_ERROR", why)
        self.answers[number] = answer
        return "stored: it waits for the user"


def stored(conn: Connection, text: Mapping[str, Any], run: int) -> dict[int, int]:
    """A text with the people who are known to appear in it, and the cards of before. The number of a card in this store -> its number in the case."""
    out = {}
    with transaction(conn):
        for p in text["people"]:
            conn.execute("INSERT OR IGNORE INTO persons (id, canonical_name) VALUES (?, ?)", (p["person_id"], p["name"]))
        for who in text["speakers"].values():
            conn.execute("INSERT OR IGNORE INTO persons (id, canonical_name) VALUES (?, ?)", (who, who))
        for c in sorted(text["stored"], key=lambda c: c["id"]):
            card = {**EXTRA, **{k: v for k, v in c.items() if v is not None}}
            out[cards_mod._insert_card(conn, card, run, "eval")] = c["id"]
    record = {k: v for k, v in text["content"].items() if v is not None}
    content.add_content(conn, record, run)
    cid = record["id"]
    with transaction(conn):
        for seq, who in text["speakers"].items():
            conn.execute("UPDATE content_segments SET person_id = ? WHERE content_id = ? AND seq = ?", (who, cid, int(seq)))
        for p in text["people"]:
            conn.execute("INSERT INTO person_appearances (person_id, content_id, role, match_status, evidence) VALUES (?, ?, ?, 'confirmed', 'given')",
                         (p["person_id"], cid, p["role"] if p["role"] in persons.ROLES else "guest"))
    return out


class Sessions:
    """`with Sessions(agent) as s:` as long as a gate runs."""

    def __init__(self, agent: loop.Agent, seconds: float = SECONDS) -> None:
        self.agent, self.seconds = agent, seconds
        self.program, self.model, self.at = agent.program, agent.model or "default", launch.state_folder()
        provider = PROGRAMS[agent.program].provider(agent.model) if agent.program in PROGRAMS else ""
        self.provider = f"the provider of `{agent.program}`" + (f", {provider}" if provider else "") + (f", with the model {agent.model}" if agent.model else "")

    def __enter__(self) -> Sessions:
        self._room = launch.Room()
        logging.getLogger("fsh.migrations").setLevel(logging.WARNING)
        root = self._room.folder / "start"
        root.mkdir(mode=0o700)
        eval_cli.scratch_db(root).close()
        self._start = root / "eval.db"
        return self

    def __exit__(self, *a: object) -> None:
        self._room.__exit__(*a)

    @contextmanager
    def _store(self) -> Iterator[Connection]:
        at = self._room.folder / "case"
        shutil.rmtree(at, ignore_errors=True)
        at.mkdir(mode=0o700)
        shutil.copyfile(self._start, at / "case.db")
        conn = connect(at / "case.db")
        try:
            yield conn
        finally:
            conn.close()
            shutil.rmtree(at, ignore_errors=True)

    def fits(self, text: Mapping[str, Any]) -> bool:
        """Whether this text and its cards can be stored."""
        with self._store() as conn:
            try:
                stored(conn, text, _run(conn))
            except Exception:  # noqa: BLE001 - its words could be those of the case
                return False
        return True

    def cards(self, pages: Mapping[str, str], text: Mapping[str, Any]) -> Did:
        follows = versions.Follows("fsh-cards", versions.version_of(pages), pages)
        with self._store() as conn:
            run = _run(conn)
            before = stored(conn, text, run)
            conn.execute("DELETE FROM skill_versions")
            conn.execute("INSERT INTO skill_versions (skill, version, state, pages_json, since, why, by) VALUES (?, ?, 'active', ?, ?, 'the gate', 'gate')", (follows.skill, follows.version, dumps(dict(pages)), utc_now()))
            tools = Tried(conn, text["content"]["id"], run, None, follows)
            try:
                ended = loop._start(self.agent, tools, loop.instructions("cards", pages), self.seconds)
            finally:
                tools.close()
            return Did(ended.why, [_made(conn, r, tools.handed.get(r["fingerprint"], {}), before) for r in conn.execute("SELECT * FROM dedup_decisions ORDER BY id").fetchall()])

    def people(self, pages: Mapping[str, str], questions: Sequence[Mapping[str, Any]]) -> Did:
        tools = Asked(questions)
        ended = loop._start(self.agent, tools, loop.instructions("people", pages), self.seconds)
        return Did(ended.why, (), tools.answers)


def _run(conn: Connection) -> int:
    return int(conn.execute("INSERT INTO agent_runs (skill) VALUES ('gate')").lastrowid or 0)


def _made(conn: Connection, r: Mapping[str, Any], handed: Mapping[str, Any], before: Mapping[int, int]) -> Made:
    card = loads(r["new_card_json"], {})
    linked = {link["to_card"] for link in handed.get("links") or [] if link["relation"] == r["decision"]}
    targets = {r["target_card"]} if r["target_card"] else linked
    return Made(card, r["decision"], frozenset(before[t] for t in targets if t in before), not cards_mod.validate_card(conn, card)[0])
