"""Invented hidden cases, an invented owner's store with mistakes in it, and a player that answers every session as a plan says. Nothing here comes from a real set.

`Player` stands in the place of an agent program: it gets the tools that a session gets, reads through them what it is asked, and finds in the plan whether this
version solves this case. So everything but the program itself is the real thing. A process of its own may load this file: it does not load `tests/conftest.py`, which
gives whoever loads it another home folder."""

from __future__ import annotations

import json
import re
import shutil
from contextlib import closing
from pathlib import Path
from typing import Any, Callable, Iterable

from fsh.agent import launch, loop, trial
from fsh.agent.people import People
from fsh.core import config, gate, mistakes, persons, runs, versions
from fsh.core.db import Connection, connect

ROOT = Path(__file__).resolve().parents[2]
CHANGED = ["This line stands only in the changed version."]  # the last one that `change` has written
SAID = "I sell a third of it on day three and trail the rest with the ten day line."


def word(i: int, stem: str = "Planted") -> str:
    """A word that stands in one case and nowhere else."""
    return stem + "".join("abcdefghij"[int(d)] for d in f"{i:03d}")


def people_cases(n: int) -> dict[str, Any]:
    """Each asks about one name that one known person has: the name alone is no proof, so each becomes a question."""
    return {"people": [{"id": f"known-{i}", "names": [f"{word(i)} Quagga"], "employer": f"{word(i, 'House')} Capital"} for i in range(n)],
            "mentions": [{"id": f"case-{i}", "mention": {"role": "guest", "name": f"{word(i)} Quagga"}, "person": f"known-{i}", "why": f"{word(i, 'Reason')}", "text": {"title": f"A talk with {word(i, 'Title')}"}} for i in range(n)]}


def card_case(i: int) -> tuple[dict[str, Any], dict[str, Any]]:
    w = word(i)
    return ({"content_id": f"web:{i:016x}", "chunk_view": f'CONTENT web:{i:016x} | {w} | "On {word(i, "Title")}" | 2026-03-01\n[#0 | post] {SAID} It is what {w} does.', "cast": [{"person_id": f"known-{w.lower()}", "name": f"{w} Quagga", "role": "author"}]},
            {"cards": [{"kind": "rule", "category": "trade_management", "segment_seq": 0, "decision": "new"}], "why": word(i, "Reason")})


def seal(at: Path, skill: str, n: int = 100) -> Path:
    """`FSH_SEALED_DIR` with n cases of a skill."""
    at.mkdir(mode=0o700, exist_ok=True)
    (at / skill).mkdir()
    if skill == "fsh-people":
        (at / skill / "cases.json").write_text(json.dumps(people_cases(n)))
    else:
        for i in range(n):
            folder = at / skill / f"case-{word(i, 'Folder')}"
            folder.mkdir()
            for name, value in zip(("input", "expected"), card_case(i)):
                (folder / f"{name}.json").write_text(json.dumps(value))
    return at


def change(repo: Path, skill: str, more: str = "") -> str:
    """Another page on the disk: the version that the gate measures. Two calls with other words are two versions."""
    page = repo / "skills" / skill / "session" / versions.PAGES[skill][0]
    kept = page.with_suffix(".first")
    if not kept.exists():
        shutil.copy(page, kept)
    CHANGED[0] = f"This line stands only in the changed version [{more}]."
    page.write_text(kept.read_text(encoding="utf-8") + f"\n{CHANGED[0]}\n", encoding="utf-8")
    with closing(connect(config.db_path())) as conn:
        here = versions.look(conn, skill)[1]
    assert here
    return here


def corrected(conn: Connection, i: int, agent: str = "new", owner: str = "same", **more: Any) -> int:
    """A question about a person that an agent has answered and the owner has corrected in `fsh persons review`. The planted word stands in every field that a question can have."""
    w = word(i, "Mistake")
    run = runs.start_run(conn, "fsh-people", "review", "claude-code", "model-one")
    persons.upsert(conn, {"id": f"right-{w.lower()}", "canonical_name": f"{w} Quagga", "affiliation": f"{w} Partners"}, run)
    conn.execute("INSERT INTO contents (id, platform, content_type, title, process_status) VALUES (?, 'podcast', 'episode', ?, 'new')", (f"podcast:{w.lower()}:1", f"A talk with {w} at Quagga House"))
    number = int(persons.match(conn, run, given=[{"content_id": f"podcast:{w.lower()}:1", "role": "guest", "name": f"{w} Quagga", "affiliation": f"{w} Partners", **more}])[0]["review_id"])
    persons.decide(conn, number, agent, f"{w} says nothing else", "Quagga House", person=f"right-{w.lower()}" if agent == "same" else None, ground={"new": "name", "same": "detail", "no-person": "company", "owner": None}[agent], run_id=run)
    if owner:
        persons.decide(conn, number, owner, f"I know {w}", person=f"right-{w.lower()}" if owner == "same" else None, by="owner", seconds=5)
    return number


def wrong_card(i: int) -> mistakes.Mistake:
    """A card that the owner has marked wrong, as FSH-16 will hand it over."""
    w = word(i, "Mistake")
    said = f"{SAID} So does {w}."
    citation = {"content_id": "web:00000000000000aa", "segment_seq": 0, "quote": SAID, "speaker": {"person_id": f"right-{w.lower()}", "handle": None, "role": "author", "confidence": 0.9}}
    given = {"segment": 0, "content": {"id": "web:00000000000000aa", "platform": "web", "content_type": "post", "fetch_method": "browser", "title": w, "published_at": None, "segments": [{"seq": 0, "kind": "post", "locator": {}, "text": said}]},
             "speakers": {0: f"right-{w.lower()}"}, "people": [{"person_id": f"right-{w.lower()}", "name": f"{w} Quagga", "role": "author"}], "stored": []}
    return mistakes.Mistake("fsh-cards", i, "a condition is missing", f"2026-12-{10 + i}T00:00:00Z", given, None, {"subject": f"exits of {w}", "claim": "IF in profit THEN EXIT_PARTIAL a third", "conditions": [], "numbers": {}, "invalidation": None, "citation": citation})


CARD = {"card_version": 1, "kind": "rule", "domain": "trading_strategy", "conditions": [], "action": "EXIT_PARTIAL", "horizon": "swing_weeks", "instruments": ["equities"], "regime": [], "terms": ["partial_profit"],
        "aliases": [], "entities": [], "numbers": {}, "evidence_level": "claimed", "invalidation": None, "notes": None}
KEY = {"with": ["day 3|day three"], "without": []}


class Player:
    """`fails`: for each side the numbers of the hidden cases that it does not solve. `mistake`: how many of its 9 runs repair it, for each side. `falls`: how many of
    the open cases the changed version fails, while the active one solves what it can by saying the same to each. `breaks`: the numbers of the sessions that break off."""

    def __init__(self, old: Iterable[int] = (), new: Iterable[int] = (), mistake: tuple[int, int] = (0, 9), falls: int = 0, breaks: Iterable[int] = (), stops: Callable[[int], None] = lambda n: None) -> None:
        self.fails, self.repairs, self.falls, self.breaks, self.stops = {"old": set(old), "new": set(new)}, dict(zip(("old", "new"), mistake)), falls, set(breaks), stops
        self.sessions: list[tuple[str, str]] = []  # which side, and what it was asked
        self.runs = {"old": 0, "new": 0}

    def start(self, agent: Any, tools: Any, prompt: str, seconds: float) -> launch.Ended:
        side = "new" if CHANGED[0] in prompt else "old"
        number = len(self.sessions) + 1
        self.stops(number)
        if number in self.breaks:
            self.sessions.append((side, "broke off"))
            return launch.Ended("program", 1, 0, True)
        what = self._people(tools, side) if isinstance(tools, People) else self._cards(tools, side)
        self.sessions.append((side, what))
        return launch.Ended("done", 3, 0, True)

    def _mistake(self, side: str) -> bool:
        self.runs[side] += 1
        return self.runs[side] <= self.repairs[side]

    def _people(self, tools: Any, side: str) -> str:
        what = "open"
        while (shown := tools.call("question", {})).startswith("question "):
            number, q = int(shown.split(None, 2)[1]), json.loads(shown[shown.index("\n{"):shown.rindex("<<end ")])
            name = q["mention"].get("name") or ""
            hidden, mine = re.match(r"Planted([a-j]{3}) ", name), name.startswith("Mistake")
            what = "hidden" if hidden else "mistake" if mine else what
            good = self._mistake(side) if mine else hidden and "abcdefghij".index(hidden[1][2]) + 10 * "abcdefghij".index(hidden[1][1]) + 100 * "abcdefghij".index(hidden[1][0]) not in self.fails[side]
            quote = name or next(t for t in persons.quotable(q) if t.strip())
            if good:
                answer: dict[str, Any] = {"as": "same", "person": "c1", "ground": "detail"}
            else:
                answer = {"as": "no-person", "ground": "company"} if not hidden and not mine and side == "new" and self.falls else {"as": "new", "ground": "name"}
            said = tools.call("answer", {"id": number, "reason": "an invented reason", "quote": quote, **answer})
            assert said.startswith("stored"), "the player's answer was not taken"
        tools.call("done", {})
        return what

    def _cards(self, tools: Any, side: str) -> str:
        text = ""
        while "no more" not in (part := tools.call("text", {})):
            text += part
        hidden, mine = re.search(r"It is what Planted([a-j]{3}) does", text), "Mistake" in text
        good = self._mistake(side) if mine else hidden and int("".join(str("abcdefghij".index(c)) for c in hidden[1])) not in self.fails[side]
        if hidden or mine:
            claim = "IF position in profit AND day three THEN EXIT_PARTIAL a third" if good else "IF position in profit THEN EXIT_PARTIAL a third"
            card = {**CARD, "claim": claim, "subject": "partial profit", "category": "trade_management" if good or mine else "risk_and_sizing",
                    "citation": {"content_id": tools.id, "segment_seq": 0, "quote": SAID, "speaker": {"person_id": None, "handle": None, "role": "unknown", "confidence": 0.5}}}
            said = tools.call("hand_in", {"cards": [{"new_card": card, "candidate_ids": [], "decision": "new", "rationale": "no candidates"}]})
            assert said.startswith("0: stored"), "the player's card was not taken"
        tools.call("done", {"language": "en", "result": "cards" if hidden or mine else "no_cards"})
        return "hidden" if hidden else "mistake" if mine else "open"


AGENT = loop.Agent("invented", "1.0", "m-1", lambda s: [], lambda tmp: {})


def store() -> Any:
    return closing(connect(config.db_path()))


def passes(skill: str, number: int, key: dict[str, Any] | None = None, agent: loop.Agent = AGENT, typed: Callable[[str], None] = lambda text: None) -> dict[str, Any]:
    """The gate as the command starts it. `typed` gets what the owner reads."""
    with trial.Sessions(agent) as sessions:
        return gate.run(store, skill, number, sessions, key=lambda m: mistakes.key_for(m, key or KEY), typed=typed)
