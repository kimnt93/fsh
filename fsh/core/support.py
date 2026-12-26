"""How well a claim is supported in this store: one number from 0 to 100 (rules CNF-R1 to CNF-R5 of `logic.json`, ADR-013).

It says nothing about whether the claim is true. `support` is a pure function of what the store knew on a day. The number is worked out whenever somebody
reads it and stands nowhere, so no second copy can be wrong. The second half of this file reads what the store knew."""

from __future__ import annotations

import sqlite3
from collections import defaultdict
from collections.abc import Iterable, Sequence
from datetime import date
from typing import Any, NamedTuple

from fsh.core.db import dumps
from fsh.core.output import CliError

WEIGHTS = {"anecdotal": 5, "claimed": 10, "backtested": 20, "audited": 30}
# Percent of the weight by the days since it was said: up to and with this day, this share; after the last one, `REST`.
AGES: dict[str, tuple[tuple[int, int], ...]] = {**dict.fromkeys(("definition", "mechanism", "metric"), ()), **dict.fromkeys(("rule", "setup", "practice"), ((1095, 100),)), "observation": ((90, 100), (365, 50))}
REST = {"definition": 100, "mechanism": 100, "metric": 100, "rule": 50, "setup": 50, "practice": 50, "observation": 20}
OPEN, EXPLAINED, WITHDRAWN = "open", "explained", "withdrawn"


class Said(NamedTuple):
    """What the store knew about one quote from the day `on`, until the next row about the same quote. Days are numbers (`day_number`)."""

    quote: int
    on: int
    said: int               # the last day on which it can have been said
    person: str | None      # None: it is not settled who speaks. All such quotes count together as one person: nobody knows that they are two
    against: bool           # the person rejects the claim
    level: str              # of this quote, not of the card
    kind: str               # of the card
    live: bool = True       # False: the quote is taken back


class Contradiction(NamedTuple):
    """Another card that says the opposite: the states it went through, each with its day, and the quotes of that card."""

    states: Sequence[tuple[int, str]]
    quotes: Sequence[Said]


def age_share(kind: str, days: int) -> int:
    """Percent."""
    return next((share for last, share in AGES[kind] if days <= last), REST[kind])


def weight(q: Said, day: int) -> int:
    return WEIGHTS[q.level] * age_share(q.kind, day - q.said) // 100


def known(rows: Iterable[Said], day: int) -> list[Said]:
    """The quotes that counted at the end of the day: of each one the last row until then, when it is live."""
    now: dict[int, Said] = {}
    for r in rows:
        if r.on <= day:
            now[r.quote] = r
    return [r for r in now.values() if r.live]


def sides(quotes: Iterable[Said], day: int) -> dict[str | None, tuple[bool, int]]:
    """For each person whether they are against, and with which weight. The newest statement decides the side (of one day: the one stored later), and the
    strongest one on that side the weight: who says it again in a chat has not lost the test they once ran."""
    said: dict[str | None, list[Said]] = defaultdict(list)
    for q in quotes:
        said[q.person].append(q)
    out = {}
    for person, mine in said.items():
        against = max(mine, key=lambda q: (q.said, q.quote)).against
        out[person] = against, max(weight(q, day) for q in mine if q.against == against)
    return out


def counted(citations: Iterable[Said], contradictions: Iterable[Contradiction], day: int) -> list[Said]:
    """The quotes for and against the card: its own, and those of the people who support a card that contradicts it openly."""
    quotes = known(citations, day)
    for c in contradictions:
        if next((state for on, state in reversed(c.states) if on <= day), None) == OPEN:
            theirs = known(c.quotes, day)
            side = sides(theirs, day)
            quotes += [q._replace(against=True) for q in theirs if not q.against and not side[q.person][0]]
    return quotes


def positions(citations: Iterable[Said], contradictions: Iterable[Contradiction], day: int) -> dict[str | None, tuple[bool, int]]:
    """Everybody who counts for or against the card."""
    return sides(counted(citations, contradictions, day), day)


def value(for_: int, against: int) -> int:
    return 100 * (10 + for_) // (20 + for_ + against)


def support(citations: Sequence[Said], contradictions: Sequence[Contradiction], day: int) -> dict[str, int | None]:
    """`value` is None when no quote of the card is live on that day. `for` and `against` are the weights of the people on each side, added up."""
    people = positions(citations, contradictions, day).values()
    for_, against = (sum(w for a, w in people if a is side) for side in (False, True))
    return {"value": value(for_, against) if known(citations, day) else None, "for": for_, "against": against,
            "people_for": sum(not a for a, _ in people), "people_against": sum(a for a, _ in people)}


def day_number(day: str) -> int:
    """Of the first ten characters of a date."""
    return date.fromisoformat(day[:10]).toordinal()


def asked_day(text: str | None, today: str) -> int:
    """The day of `--as-of`; a day to come has no answer yet."""
    try:
        day = day_number(text or today) if text is None or len(text) == 10 else None
    except ValueError:
        day = None
    if day is None:
        raise CliError("USAGE", f"{text!r} is not a day", "write it as 2026-03-01 (UTC)")
    if day > day_number(today):
        raise CliError("USAGE", f"{text} is still to come", f"today is {today[:10]} (UTC)")
    return day


# --- what the store knew -------------------------------------------------------------------------------------------------------

AMONG = "IN (SELECT value FROM json_each(?))"
# The card, and every card that was merged into it.
FAMILY = "WITH RECURSIVE family(top, id) AS (SELECT value, value FROM json_each(?) UNION SELECT f.top, k.id FROM family f CROSS JOIN knowledge_cards k ON k.merged_into = f.id)"


def leads(conn: sqlite3.Connection, table: str, ids: Iterable[Any]) -> dict[Any, Any]:
    """Whom or what each id leads to after all merges. `table`: `persons` or `knowledge_cards`."""
    out = {i: i for i in ids if i is not None}
    into: dict[Any, Any] = {}
    step = set(out)
    while step:
        found = {r["id"]: r["merged_into"] for r in conn.execute(f"SELECT id, merged_into FROM {table} WHERE merged_into IS NOT NULL AND id {AMONG}", (dumps(list(step)),))}
        into |= found
        step = set(found.values()) - into.keys()
    for i in out if into else ():
        seen = set()  # no command makes a circle, and one that stands in a file must not hang whoever reads it
        while (now := out[i]) in into and now not in seen:
            seen.add(now)
            out[i] = into[now]
    return out


def _rows(conn: sqlite3.Connection, cards: Iterable[int]) -> dict[int, list[Said]]:
    rows = conn.execute(f"SELECT c.card_id, s.citation_id, s.at, s.said_on, s.person_id, s.stance, s.evidence_level, s.kind, s.live FROM card_citations c CROSS JOIN quote_states s ON s.citation_id = c.id "
                        f"WHERE c.card_id {AMONG} ORDER BY s.citation_id, s.id", (dumps(sorted(cards)),)).fetchall()
    who = leads(conn, "persons", {r["person_id"] for r in rows})
    out: dict[int, list[Said]] = defaultdict(list)
    for r in rows:
        out[r["card_id"]].append(Said(r["citation_id"], day_number(r["at"]), day_number(r["said_on"]), who.get(r["person_id"]), r["stance"] == "disputes", r["evidence_level"], r["kind"], bool(r["live"])))
    return out


def histories(conn: sqlite3.Connection, cards: Iterable[int]) -> dict[int, tuple[list[Said], list[Contradiction]]]:
    """All that `support` needs about each card, for any day."""
    asked = list(cards)
    pairs = conn.execute(f"{FAMILY} SELECT f.top, x.id, x.card_b AS other FROM family f CROSS JOIN contradictions x ON x.card_a = f.id UNION SELECT f.top, x.id, x.card_a FROM family f CROSS JOIN contradictions x ON x.card_b = f.id",
                         (dumps(asked),)).fetchall()
    states: dict[int, list[tuple[int, str]]] = defaultdict(list)
    for r in conn.execute(f"SELECT contradiction_id, at, state FROM contradiction_moves WHERE contradiction_id {AMONG} ORDER BY id", (dumps(sorted({r["id"] for r in pairs})),)) if pairs else ():
        states[r["contradiction_id"]].append((day_number(r["at"]), r["state"]))
    other = leads(conn, "knowledge_cards", {r["other"] for r in pairs})
    rows = _rows(conn, {*asked, *other.values()})
    against: dict[int, list[Contradiction]] = defaultdict(list)
    for r in pairs:
        if (card := other[r["other"]]) != r["top"]:
            against[r["top"]].append(Contradiction(states[r["id"]], rows.get(card, [])))
    return {c: (rows.get(c, []), against.get(c, [])) for c in asked}


def of_cards(conn: sqlite3.Connection, cards: Iterable[int], day: int) -> dict[int, dict[str, int | None]]:
    return {c: support(*history, day) for c, history in histories(conn, cards).items()}
