"""Whether the cards of a version are right, and what follows when they are not: samples that somebody judges, the stop of a version, the take-back of its cards, and
sources that bring nothing (migration 022).

    a sample        100 new cards of the active version, or 7 days: fsh draws 20 of them and stores them before anybody sees one (SMP-R1)
    a judged card   the owner's answer, else that of a judge session while the two agree often enough (SMP-R3)
    the stop        below 90 % by the upper end of the interval: the version is frozen in the transaction that stores the answer (DRF-R1)
    the take-back   its quotes are withdrawn and the cards that have no other are suspended; an undo brings back this and nothing else (DRF-R2)
    a pause         20 texts of a source in a row without a new card (DRF-R3)

Whoever judges a card sees what it says and where that stands, and never who or what has made it, nor what the other one has answered (SMP-R2)."""

from __future__ import annotations

import json
import random
import re
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from typing import Any, Callable, Iterable, Mapping, NamedTuple, Sequence

from fsh.core import evidence, runs, versions
from fsh.core.db import Connection, Row, dumps, has, loads, savepoint, transaction
from fsh.core.ids import utc_now
from fsh.core.output import CliError

NEW_CARDS, DAYS, SAMPLE = 100, 7, 20
OWNERS, NEWS = 10, 5  # of a week: cards for the owner, and answers about people that come before them again
MOST, FEWEST = 100, 20  # judged cards that count for a version
BOTH, BOTH_FEWEST = 50, 10  # cards that both have judged
WEEKS = 8  # that are shown of the owner's minutes
BARREN = 20  # texts in a row without a new card
MADE = ("new", "related", "contradicts")  # the decisions that make a card
ANSWERS, CAUSES = ("right", "unclear", "wrong"), ("quote", "condition", "person", "worthless")
AMONG = "IN (SELECT value FROM json_each(?))"
_chance = random.SystemRandom()


def must_have(conn: Connection) -> None:
    if not has(conn, "samples"):
        raise CliError("CONFLICT", "this database is older than the samples of the cards", "`fsh kb migrate` brings it up to date; it makes a backup first")


# --- the rules, without a store ----------------------------------------------------------------------------

def too_low(right: int, of: int) -> bool:
    """DRF-R1 in whole numbers: is the upper end of the 95 % Wilson interval of `right` of `of` below 0.90? 345,744 is 90,000 times the square of 1.96."""
    return of >= FEWEST and 10 * right < 9 * of and 10_000 * (10 * right - 9 * of) ** 2 > 345_744 * of


def stops(judged: Sequence[bool]) -> bool:
    """DRF-R1: of the cards of a version, the one that was judged last stands last."""
    last = judged[-MOST:]
    return too_low(sum(last), len(last))


def agree(both: Sequence[bool]) -> bool:
    """SMP-R3: for each card that both have judged whether they say the same, the last one last."""
    last = both[-BOTH:]
    return len(last) >= BOTH_FEWEST and 10 * sum(last) >= 9 * len(last)


def interval(right: int, of: int) -> tuple[float, float]:
    """The 95 % Wilson interval, for people to read."""
    z, share = 1.96, right / of
    middle, wide = share + z * z / (2 * of), z * (share * (1 - share) / of + z * z / (4 * of * of)) ** 0.5
    return max(0.0, (middle - wide) / (1 + z * z / of)), min(1.0, (middle + wide) / (1 + z * z / of))


def barren(made: Sequence[bool]) -> bool:
    """DRF-R3: of the texts of a source, the last one last."""
    return len(made) >= BARREN and not any(made[-BARREN:])


class Said(NamedTuple):
    """One answer about a card. `at`: its number, which gives the order."""

    at: int
    card: int  # the number in the sample
    by: str
    right: bool
    day: str = ""


def counting(said: Iterable[Said], agent_counts: bool) -> list[Said]:
    """For each card the answer that counts: the last one of the owner, else that of the agent while it may count (SMP-R3). In the order in which they were given."""
    last: dict[tuple[int, str], Said] = {}
    for a in sorted(said, key=lambda a: a.at):
        last[a.card, a.by] = a
    return sorted((a for (card, by), a in last.items() if by == "owner" or agent_counts and (card, "owner") not in last), key=lambda a: a.at)


def together(said: Iterable[Said]) -> list[bool]:
    """Whether both say the same, for each card that both have judged: the card whose second answer came last stands last."""
    last: dict[tuple[int, str], Said] = {}
    for a in sorted(said, key=lambda a: a.at):
        last[a.card, a.by] = a
    both = [(a, last[card, "agent"]) for (card, by), a in last.items() if by == "owner" and (card, "agent") in last]
    return [a.right == b.right for a, b in sorted(both, key=lambda x: max(x[0].at, x[1].at))]


def monday(now: str) -> str:
    """When the week of this moment began: on Monday at 0:00 UTC."""
    day = datetime.strptime(now, "%Y-%m-%dT%H:%M:%SZ").replace(hour=0, minute=0, second=0)
    return (day - timedelta(days=day.weekday())).strftime("%Y-%m-%dT%H:%M:%SZ")


def _later(at: str, days: int) -> str:
    return (datetime.fromisoformat(at.replace("Z", "+00:00")).astimezone(timezone.utc) + timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")


# --- the sample (SMP-R1) -----------------------------------------------------------------------------------

# The new cards of a version: those since its last sample. So each card is among those of one sample, and of these each has the same chance.
_FRESH = ("FROM dedup_decisions d WHERE d.transformer_version = ?1 AND d.decision IN ('new','related','contradicts') AND d.new_card_json <> '{}' "
          "AND d.id > (SELECT COALESCE(MAX(s.upto), 0) FROM samples s WHERE s.skill = 'fsh-cards' AND s.version = ?1)")


def _active(conn: Connection, skill: str) -> Row | None:
    return conn.execute("SELECT version, since FROM skill_versions WHERE skill = ? AND state = 'active'", (skill,)).fetchone()


def next_sample(conn: Connection, now: str | None = None) -> dict[str, Any] | None:
    """When the next sample is due: with how many more cards, or on which day if at least one is there by then. `why` says that it is due now, and without a `day` that
    day is over: then one card is enough. None: no version is active."""
    if (v := _active(conn, "fsh-cards")) is None:
        return None
    fresh = conn.execute(f"SELECT COUNT(*) {_FRESH}", (v["version"],)).fetchone()[0]
    last = conn.execute("SELECT MAX(drawn_at) FROM samples WHERE skill = 'fsh-cards'").fetchone()[0]
    over = (now or utc_now()) >= (day := _later(max(last or "", v["since"]), DAYS))
    why = "cards" if fresh >= NEW_CARDS else "days" if fresh and over else None
    return {"version": v["version"], "new_cards": fresh, "cards_missing": 0 if why else 1 if over else NEW_CARDS - fresh, "day": None if over else day[:10], "why": why}


def draw(conn: Connection, run_id: int | None) -> dict[str, Any] | None:
    """SMP-R1: the next sample, when it is due. It is drawn from every new card of the version, also from one that was merged, retired or
    suspended since: whoever made a card cannot keep it out. None: nothing is due, and nothing changes."""
    must_have(conn)
    with transaction(conn):
        if (due := next_sample(conn, now := utc_now())) is None or due["why"] is None:
            return None
        fresh = [r[0] for r in conn.execute(f"SELECT d.id {_FRESH} ORDER BY d.id", (due["version"],))]
        taken = _chance.sample(fresh, min(SAMPLE, len(fresh)))
        had = conn.execute("SELECT COUNT(*) FROM sample_cards c JOIN samples s ON s.id = c.sample_id WHERE c.for_owner = 1 AND s.drawn_at >= ?", (monday(now),)).fetchone()[0]
        theirs = set(_chance.sample(taken, min(OWNERS, max(0, OWNERS - had), len(taken))))
        sample = conn.execute("INSERT INTO samples (skill, version, why, among, upto, run_id, drawn_at) VALUES ('fsh-cards', ?, ?, ?, ?, ?, ?)", (due["version"], due["why"], len(fresh), fresh[-1], run_id, now)).lastrowid
        for d in taken:
            conn.execute("INSERT INTO sample_cards (number, sample_id, decision_id, for_owner) VALUES (?, ?, ?, ?)", (_number(conn), sample, d, int(d in theirs)))
    return {"cards": len(taken), "for_owner": len(theirs), "why": due["why"]}


def _number(conn: Connection) -> int:
    while True:
        if conn.execute("SELECT 1 FROM sample_cards WHERE number = ?", (n := _chance.randrange(10**6, 10**7),)).fetchone() is None:
            return n


def draw_people(conn: Connection, run_id: int | None) -> int:
    """Once a week 5 of the people whom agents alone have called somebody new come before the owner again, as ordinary questions. Drawn are answers from before this week,
    so nobody can answer after a look at the draw. How many it has taken now."""
    from fsh.core import persons
    must_have(conn)
    if not persons.has_proposals(conn):
        return 0
    with transaction(conn):
        week = monday(now := utc_now())
        if conn.execute("SELECT 1 FROM samples WHERE skill = 'fsh-people' AND drawn_at >= ?", (week,)).fetchone():
            return 0
        there = [(r[0], r[1]) for r in conn.execute(
            "SELECT d.id, d.review_id FROM person_decisions d JOIN person_reviews r ON r.id = d.review_id WHERE d.by = 'agent' AND d.answer = 'new' AND d.proposed IS NULL AND d.removed_at IS NULL "
            "AND d.skill_version IS NOT NULL AND d.skill_version <> ? AND d.created_at < ? AND r.kind = 'mention' AND r.status = 'settled' AND NOT EXISTS (SELECT 1 FROM sample_questions q WHERE q.decision_id = d.id) "
            "AND NOT EXISTS (SELECT 1 FROM person_decisions o WHERE o.review_id = d.review_id AND o.by = 'owner') ORDER BY d.id", (versions.BY_HAND, week))]
        if not there:
            return 0
        taken = _chance.sample(there, min(NEWS, len(there)))
        sample = conn.execute("INSERT INTO samples (skill, why, among, upto, run_id, drawn_at) VALUES ('fsh-people', 'week', ?, ?, ?, ?)", (len(there), there[-1][0], run_id, now)).lastrowid
        for decision, review in taken:
            conn.execute("INSERT INTO sample_questions (decision_id, sample_id) VALUES (?, ?)", (decision, sample))
            conn.execute("UPDATE person_reviews SET status = 'owner' WHERE id = ?", (review,))
    return len(taken)


# --- what is shown of a card (SMP-R2) ----------------------------------------------------------------------

SAYS = ("subject", "claim", "conditions", "numbers", "invalidation")  # what a card says
AROUND, NEAR = 600, 40  # letters of the text on each side of a quote, and in how many segments they are looked for


def _made(conn: Connection, number: int) -> tuple[Row, dict[str, Any]] | None:
    r = conn.execute("SELECT s.number, s.for_owner, d.new_card_json, d.result_card, d.transformer_version, d.created_at FROM sample_cards s JOIN dedup_decisions d ON d.id = s.decision_id WHERE s.number = ?", (number,)).fetchone()
    return (r, loads(r["new_card_json"], {})) if r and r["new_card_json"] != "{}" else None


def _name(conn: Connection, person: str) -> str | None:
    from fsh.core import persons
    return persons.name_of(conn, persons.resolve_id(conn, person))


def _speaker(conn: Connection, card: Mapping[str, Any]) -> str | None:
    who = card["citation"].get("speaker") or {}
    return _name(conn, who["person_id"]) if who.get("person_id") else who.get("handle")


def shown(conn: Connection, number: int) -> dict[str, Any] | None:
    """A card of a sample as whoever judges it sees it: as it was made. The mark covers this and how the card reads now, so an answer about a card that was changed
    since is not stored (DSH-R12)."""
    from fsh.core import cards
    if (there := _made(conn, number)) is None:
        return None
    r, card = there
    text = conn.execute("SELECT title, url FROM contents WHERE id = ?", (card["citation"]["content_id"],)).fetchone()
    now = conn.execute("SELECT subject, claim, conditions_json, numbers_json, invalidation, status FROM knowledge_cards WHERE id = ?", (r["result_card"],)).fetchone()
    out = {"id": number, "card": {"id": r["result_card"], **{k: card[k] for k in SAYS if card.get(k)}}, "quote": card["citation"]["quote"], "person": _speaker(conn, card),
           "title": text["title"] if text else None, "link": text["url"] if text else None, "day_said": cards.said_on(conn, card["citation"]["content_id"], r["created_at"])}
    return {**out, "mark": sha256(json.dumps([out, list(now) if now else None], sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:12]}


def passage(conn: Connection, number: int) -> dict[str, Any] | None:
    """A card of a sample as a judge session sees it: what it says, the quote with the text on both sides of it, and who speaks. Not its id either, by which it could be
    known again."""
    if (there := _made(conn, number)) is None:
        return None
    card, quoted = there[1], there[1]["citation"]
    c = conn.execute("SELECT author_handle FROM contents WHERE id = ?", (quoted["content_id"],)).fetchone()
    at = quoted.get("segment_seq")
    rows = conn.execute("SELECT seq, speaker_hint, person_id, author_handle, text FROM content_segments WHERE content_id = ? AND seq BETWEEN ? AND ? ORDER BY seq", (quoted["content_id"], at - NEAR, at + NEAR)).fetchall() if c and at is not None else []
    before, after = "\n".join(r["text"] for r in rows if r["seq"] < at), "\n".join(r["text"] for r in rows if r["seq"] >= at)
    found = re.search(r"\W+".join(map(re.escape, re.findall(r"\w+", quoted["quote"]))) or "$", after, re.I)  # word for word, as the quote was checked
    start, end = found.span() if found else (0, 0)
    here = next((r for r in rows if r["seq"] == at), None)
    named = here and (here["person_id"] and _name(conn, here["person_id"]) or here["speaker_hint"] or here["author_handle"]) or (c["author_handle"] if c else None)
    return {"card": {k: card[k] for k in SAYS if card.get(k)}, "speaks": _speaker(conn, card), "named_by_the_text": named, "before": f"{before}\n{after[:start]}"[-AROUND:].lstrip("\n"), "quote": quoted["quote"], "after": after[end:end + AROUND]}


def _numbers(conn: Connection, where: str) -> list[int]:
    return [r[0] for r in conn.execute(f"SELECT s.number FROM sample_cards s JOIN dedup_decisions d ON d.id = s.decision_id WHERE d.new_card_json <> '{{}}' AND {where} ORDER BY s.number")]


def _answered(by: str) -> str:
    return f"EXISTS (SELECT 1 FROM sample_answers a WHERE a.number = s.number AND a.by = '{by}')"


def for_owner(conn: Connection, answered: bool = False) -> list[int]:
    """The cards that wait for the owner, or those that they have judged. Their order says nothing, because their numbers were drawn, too."""
    return _numbers(conn, f"s.for_owner = 1 AND {'' if answered else 'NOT '}{_answered('owner')}")


def owner_said(conn: Connection, number: int) -> dict[str, Any]:
    r = conn.execute("SELECT answer, cause, created_at FROM sample_answers WHERE number = ? AND by = 'owner' ORDER BY id DESC LIMIT 1", (number,)).fetchone()
    return {"answer": r["answer"], "cause": r["cause"], "answered_at": r["created_at"]} if r else {}


def for_judge(conn: Connection) -> list[int]:
    return _numbers(conn, f"NOT {_answered('agent')}")


# --- the answers, what counts and the stop ------------------------------------------------------------------

class Answer(NamedTuple):
    """What the owner has said of a card on the page of the dashboard (contract C19)."""

    number: int
    mark: str
    answer: str
    cause: str | None = None
    seconds: int | None = None


def as_it_was(conn: Connection, a: Answer) -> dict[str, Any]:
    """The card of an answer, when it is one for the owner and reads as they saw it (DSH-R12). Else a `CONFLICT` that says why."""
    must_have(conn)
    q = shown(conn, a.number)
    if q is None or not conn.execute("SELECT 1 FROM sample_cards WHERE number = ? AND for_owner = 1", (a.number,)).fetchone():
        raise CliError("CONFLICT", "no such card waits for you")
    if q["mark"] != a.mark:
        raise CliError("CONFLICT", "the card has changed since you saw it")
    return q


def answer_all(conn: Connection, answers: Iterable[Answer], run_id: int) -> dict[str, Any]:
    """The owner's answers in one step: each is stored whole or not at all."""
    done: list[int] = []
    failed: list[dict[str, Any]] = []
    with transaction(conn):
        for a in answers:
            try:
                with savepoint(conn, "answer"):
                    as_it_was(conn, a)
                    _answer(conn, a.number, "owner", a.answer, a.cause, run_id, seconds=a.seconds)
                done.append(a.number)
            except CliError as e:
                failed.append({"id": a.number, "code": e.code, "message": e.message})
        runs.renew(conn, run_id)
    return {"answered": len(done), "failed": failed}


def judged(conn: Connection, number: int, answer: str, cause: str | None, made_by: versions.Follows, run_id: int) -> None:
    """The answer of a judge session."""
    must_have(conn)
    with transaction(conn):
        version = versions.may_store(conn, made_by, run_id)
        if _made(conn, number) is None:
            raise CliError("CONFLICT", "this card is not there any more", "call `card` for the next one")
        if conn.execute(f"SELECT 1 FROM sample_cards s WHERE s.number = ? AND {_answered('agent')}", (number,)).fetchone():
            raise CliError("CONFLICT", "this card is judged already", "call `card` for the next one")
        _answer(conn, number, "agent", answer, cause, run_id, version=version)
        runs.renew(conn, run_id)


def _answer(conn: Connection, number: int, by: str, answer: str, cause: str | None, run_id: int | None, *, seconds: int | None = None, version: str | None = None) -> None:
    if answer not in ANSWERS or (answer == "wrong") != (cause in CAUSES):
        raise CliError("VALIDATION_ERROR", f"an answer is right, unclear, or wrong with its cause: {', '.join(CAUSES)}")
    last = conn.execute("SELECT answer, cause FROM sample_answers WHERE number = ? AND by = ? ORDER BY id DESC LIMIT 1", (number, by)).fetchone()
    if last and tuple(last) == (answer, cause):
        return  # said once more: nothing new was judged
    conn.execute("INSERT INTO sample_answers (number, by, answer, cause, seconds, skill_version, run_id, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (number, by, answer, cause, seconds, version, run_id, utc_now()))
    made = conn.execute("SELECT d.transformer_version FROM sample_cards s JOIN dedup_decisions d ON d.id = s.decision_id WHERE s.number = ?", (number,)).fetchone()[0]
    now = _active(conn, "fsh-cards")
    for v in dict.fromkeys([made, *([now["version"]] if now else [])]):  # an answer of the owner can also make those of the agent count, or no more
        _look(conn, "fsh-cards", v)


def _said(conn: Connection) -> dict[str, list[Said]]:
    """The answers about cards, by the version that made the card."""
    out: dict[str, list[Said]] = {}
    for r in conn.execute("SELECT a.id, a.number, a.by, a.answer, a.created_at, d.transformer_version AS version FROM sample_answers a JOIN sample_cards s ON s.number = a.number "
                          "JOIN dedup_decisions d ON d.id = s.decision_id ORDER BY a.id"):
        out.setdefault(r["version"], []).append(Said(r["id"], r["number"], r["by"], r["answer"] == "right", r["created_at"]))
    return out


def _said_of_people(conn: Connection) -> dict[str, list[Said]]:
    """The same for the answers about people that were drawn: right when the owner says `new`, too."""
    out: dict[str, list[Said]] = {}
    for r in conn.execute("SELECT o.id, o.review_id, o.answer, o.created_at, d.skill_version AS version FROM sample_questions q JOIN person_decisions d ON d.id = q.decision_id JOIN person_decisions o ON o.review_id = d.review_id "
                          "WHERE o.by = 'owner' AND o.answer <> 'owner' AND o.removed_at IS NULL AND o.id > d.id ORDER BY o.id"):
        out.setdefault(r["version"], []).append(Said(r["id"], r["review_id"], "owner", r["answer"] == "new", r["created_at"]))
    return out


def judged_cards(conn: Connection, skill: str = "fsh-cards", told: bool = False) -> dict[str, list[Said]]:
    """For each version the answers that count, in their order. `told`: for somebody to read, so without what an agent has said of a card that the owner has yet to
    judge (SMP-R2)."""
    if skill == "fsh-people":
        return {v: counting(said, False) for v, said in _said_of_people(conn).items()}
    said = _said(conn)
    counts = agree(together(a for of in said.values() for a in of))
    wait = set(for_owner(conn)) if told else set()
    return {v: [a for a in counting(of, counts) if a.card not in wait] for v, of in said.items()}


def _look(conn: Connection, skill: str, version: str) -> None:
    """DRF-R1: after an answer, in its transaction, whoever has given it. What was judged before the owner let a frozen version go on does not count for it."""
    since = conn.execute("SELECT after FROM judged_from WHERE skill = ? AND version = ?", (skill, version)).fetchone()
    if stops([a.right for a in judged_cards(conn, skill).get(version, []) if a.at > (since[0] if since else 0)]):
        versions.freeze(conn, skill, version, "too many of its judged cards were wrong" if skill == "fsh-cards" else "too many of its people were not new", "fsh")


def looked_at_a_person(conn: Connection, review_id: int) -> None:
    """The owner has answered this question. Part of their transaction."""
    if has(conn, "sample_questions") and (r := conn.execute("SELECT d.skill_version FROM sample_questions q JOIN person_decisions d ON d.id = q.decision_id WHERE d.review_id = ? ORDER BY d.id DESC LIMIT 1", (review_id,)).fetchone()):
        _look(conn, "fsh-people", r[0])


def goes_on(conn: Connection, skill: str, version: str, was: str) -> None:
    """The owner lets a version go on that was frozen, or that would be: from now on only what is judged later counts for it, else the old answers would stop it at
    once. Part of their transaction."""
    if has(conn, "judged_from") and (was == "frozen" or skill in ("fsh-cards", "fsh-people") and stops([a.right for a in judged_cards(conn, skill).get(version, [])])):
        table = {"fsh-cards": "sample_answers", "fsh-people": "person_decisions"}.get(skill)
        last = conn.execute(f"SELECT COALESCE(MAX(id), 0) FROM {table}").fetchone()[0] if table else 0
        conn.execute("INSERT INTO judged_from (skill, version, after, at) VALUES (?, ?, ?, ?) ON CONFLICT (skill, version) DO UPDATE SET after = excluded.after, at = excluded.at", (skill, version, last, utc_now()))


class Frozen(versions.Follows):
    """A frozen version whose sessions go on."""

    @property
    def warnings(self) -> list[str]:
        return [f"version {self.version} of {self.skill} is frozen: whatever its sessions say waits for the user, a `new`, too, until they type `fsh skill activate {self.skill} {self.version}`"]


def frozen_people(conn: Connection) -> versions.Follows | None:
    """While no version of `fsh-people` is active because it was frozen, its sessions go on with that one, and all that they say is a proposal."""
    rows = versions.look(conn, "fsh-people")[0]
    now = versions.in_use(rows)
    return Frozen("fsh-people", now, versions.pages_of(rows[now])) if now and rows[now]["state"] == "frozen" and versions.whole("fsh-people", versions.pages_of(rows[now])) else None


# --- the cards that the owner has marked wrong --------------------------------------------------------------

def marked_wrong(conn: Connection) -> list[dict[str, Any]]:
    """Those of whose cards the owner's last answer is `wrong` (GAT-R9). The mark of a judge session and `unclear` make none."""
    if not has(conn, "sample_answers"):
        return []
    out = []
    for r in conn.execute("SELECT a.number, a.answer, a.cause, a.created_at FROM sample_answers a WHERE a.by = 'owner' AND a.id = (SELECT MAX(b.id) FROM sample_answers b WHERE b.number = a.number AND b.by = 'owner') ORDER BY a.id").fetchall():
        if r["answer"] == "wrong" and (there := _made(conn, r["number"])):
            out.append({"card": there[0]["result_card"], "made": there[1], "cause": r["cause"], "at": r["created_at"], "version": there[0]["transformer_version"]})
    return out


def last_sample(conn: Connection) -> dict[str, Any] | None:
    """The wrong cards of the last sample by cause, without those that the owner has yet to judge. Numbers alone: no card and nobody is named."""
    s = conn.execute("SELECT id, drawn_at FROM samples WHERE skill = 'fsh-cards' ORDER BY id DESC LIMIT 1").fetchone()
    if s is None:
        return None
    cards = {r[0] for r in conn.execute("SELECT number FROM sample_cards WHERE sample_id = ?", (s["id"],))}
    counted = {a.at for of in judged_cards(conn, told=True).values() for a in of if a.card in cards}
    causes: dict[str, int] = {}
    last = ""
    for r in conn.execute(f"SELECT answer, cause, created_at FROM sample_answers WHERE id {AMONG} ORDER BY id", (dumps(sorted(counted)),)):
        if r["answer"] == "wrong":
            causes[r["cause"]] = causes.get(r["cause"], 0) + 1
            last = r["created_at"]
    return {"drawn_at": s["drawn_at"], "judged": len(counted), "wrong": dict(sorted(causes.items())), "last_wrong_at": last or None}


# --- what the owner sees of it -------------------------------------------------------------------------------

def periods(conn: Connection) -> list[dict[str, Any]]:
    """For each version and month the judged cards and how many were right, with the interval in percent. The oldest first."""
    out = []
    for skill in ("fsh-cards", "fsh-people"):
        for version, said in judged_cards(conn, skill, told=True).items():
            months: dict[str, list[Said]] = {}
            for a in said:
                months.setdefault(a.day[:7], []).append(a)
            for of in months.values():
                low, high = interval(right := sum(a.right for a in of), len(of))
                days = sorted(a.day[:10] for a in of)
                out.append({"skill": skill, "version": version, "from": days[0], "to": days[-1], "judged": len(of), "by_you": sum(a.by == "owner" for a in of), "right": right, "low": round(100 * low, 1), "high": round(100 * high, 1)})
    return sorted(out, key=lambda p: (p["skill"], p["from"], p["to"], p["version"]))


def owner_minutes(conn: Connection, now: str) -> tuple[list[dict[str, Any]], float]:
    """The minutes of the owner in each of the last weeks, from the seconds that a question or a card stood before them, and how many that makes for 100 new cards of
    these weeks."""
    from fsh.core import persons
    weeks = [_later(monday(now), -7 * i) for i in range(WEEKS)][::-1]
    took = dict.fromkeys(weeks, 0)
    for table in ("person_decisions", "sample_answers")[0 if persons.has_proposals(conn) else 1:]:
        for at, seconds in conn.execute(f"SELECT created_at, seconds FROM {table} WHERE by = 'owner' AND seconds IS NOT NULL AND created_at >= ?", (weeks[0],)):
            if (week := monday(at)) in took:
                took[week] += seconds
    first = next((i for i, w in enumerate(weeks) if took[w]), len(weeks))
    cards = conn.execute("SELECT COUNT(*) FROM dedup_decisions WHERE decision IN ('new','related','contradicts') AND created_at >= ?", (weeks[0],)).fetchone()[0]
    return [{"week": w[:10], "minutes": round(took[w] / 60, 1)} for w in weeks[first:]], round(sum(took.values()) / 60 * 100 / cards, 1) if cards else 0


def made_by(conn: Connection) -> dict[str, int]:
    """How many new cards each version has made."""
    return {r[0]: r[1] for r in conn.execute("SELECT transformer_version, COUNT(*) FROM dedup_decisions WHERE decision IN ('new','related','contradicts') AND transformer_version IS NOT NULL GROUP BY transformer_version")}


# --- the take-back (DRF-R2) --------------------------------------------------------------------------------

class Taken(NamedTuple):
    """What is taken back: the cards of a version of `fsh-cards`, or what came by one version of the steps of a site."""

    skill: str
    site: str | None
    version: str

    def __str__(self) -> str:
        return f"{self.skill}/{self.site}:{self.version}" if self.site else f"{self.skill}:{self.version}"

    @property
    def quotes(self) -> tuple[str, tuple[Any, ...]]:
        """The quotes that came by it, as SQL over `card_citations c`."""
        if self.site:
            return "c.content_id IN (SELECT content_id FROM browser_texts WHERE site = ? AND steps_version = ?)", (self.site, int(self.version))
        return "c.skill_version = ?", (self.version,)


def taken(text: str) -> Taken:
    name, _, version = text.rpartition(":")
    skill, _, site = name.partition("/")
    if skill == "fsh-cards" and not site and version.isalnum() and version != versions.BY_HAND or skill == "fsh-read" and site and version.isascii() and version.isdigit() and len(version) < 18:
        return Taken(skill, site or None, version)
    raise CliError("USAGE", "say what to take back: fsh-cards:<version>, or fsh-read/<site>:<version>", "`fsh skill show fsh-cards` lists the versions; `fsh site steps <site>` names that of a site")


def _state(conn: Connection, what: Taken, in_use: bool) -> str | None:
    """The state of the version that is taken back: for a site `active` when its steps are those in use."""
    if what.site:
        return "active" if in_use else "retired" if conn.execute("SELECT 1 FROM browser_texts WHERE site = ? AND steps_version = ?", what.quotes[1]).fetchone() else None
    r = conn.execute("SELECT state FROM skill_versions WHERE skill = ? AND version = ?", (what.skill, what.version)).fetchone()
    return r[0] if r else None


def before(conn: Connection, what: Taken, in_use: bool = False) -> dict[str, Any]:
    """What a take-back would do now: how many quotes and cards it touches, and what becomes of the version. `in_use`: for a site, that its steps of this version
    are those by which it is read now (`fsh/browser/steps.py` knows)."""
    must_have(conn)
    if (state := _state(conn, what, in_use)) is None or state == "draft":
        raise CliError("NOT_FOUND", f"nothing was stored by {what}", "`fsh skill show fsh-cards` lists the versions; `fsh site steps <site>` names that of a site")
    where, args = what.quotes
    quotes, cards = conn.execute(f"SELECT COUNT(*), COUNT(DISTINCT c.card_id) FROM card_citations c WHERE c.withdrawn_at IS NULL AND {where}", args).fetchone()
    suspended = conn.execute(f"SELECT COUNT(*) FROM knowledge_cards k WHERE k.status = 'active' AND k.id IN (SELECT c.card_id FROM card_citations c WHERE c.withdrawn_at IS NULL AND {where}) "
                             f"AND NOT EXISTS (SELECT 1 FROM card_citations c WHERE c.card_id = k.id AND c.withdrawn_at IS NULL AND NOT ({where}))", (*args, *args)).fetchone()[0]
    return {"what": str(what), "state": state, "quotes": quotes, "cards": cards, "suspended": suspended, "stay": cards - suspended}


def take_back(conn: Connection, what: Taken, run_id: int, in_use: bool = False, breaks: Callable[[], None] = lambda: None, said: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """DRF-R2: the live quotes of this version are withdrawn, and exactly the cards that have no other live quote are suspended, in one transaction. In the same one the
    version is frozen, so that no open session goes on storing its cards. `breaks` makes the steps of a site count as broken when they are `in_use`; when it fails, nothing is taken back.
    `said`: what `before` has told the owner, who has typed the name for this and nothing else."""
    from fsh.core.cards import _settle_cards
    where, args = what.quotes
    with transaction(conn):
        now, told = utc_now(), before(conn, what, in_use)
        if said is not None and said != told:
            raise CliError("CONFLICT", "the store has changed since these numbers were shown: nothing was taken back", "type the command again")
        quotes = [(r["id"], r["card_id"]) for r in conn.execute(f"SELECT c.id, c.card_id FROM card_citations c WHERE c.withdrawn_at IS NULL AND {where} ORDER BY c.id", args)]
        ids, cards = dumps([q for q, _ in quotes]), sorted({c for _, c in quotes})
        was = {r["id"]: r["updated_at"] for r in conn.execute(f"SELECT id, updated_at FROM knowledge_cards WHERE id {AMONG}", (dumps(cards),))}
        conn.execute(f"UPDATE card_citations SET withdrawn_at = ? WHERE id {AMONG}", (now, ids))
        gone = [c for c, did in _settle_cards(conn, cards).items() if did == "suspended"]
        if quotes:
            row = conn.execute("INSERT INTO take_backs (skill, site, version, quotes, cards, at) VALUES (?, ?, ?, ?, ?, ?)", (*what, len(quotes), len(gone), now)).lastrowid
            conn.execute(f"INSERT INTO take_back_rows (take_back_id, tab, key, state, after) SELECT ?, 'card_citations', c.id, (SELECT MAX(s.id) FROM quote_states s WHERE s.citation_id = c.id), c.withdrawn_at FROM card_citations c WHERE c.id {AMONG}", (row, ids))
            changed = {r["id"]: r["updated_at"] for r in conn.execute(f"SELECT id, updated_at FROM knowledge_cards WHERE id {AMONG}", (dumps(gone),))}
            conn.executemany("INSERT INTO take_back_rows (take_back_id, tab, key, before, after) VALUES (?, 'knowledge_cards', ?, ?, ?)", [(row, c, was[c], changed[c]) for c in gone])
        still = sorted(set(cards) - set(gone))
        if what.site is None:
            versions.freeze(conn, what.skill, what.version, "its cards were taken back", "owner")
        runs.renew(conn, run_id)
        changed_by = _changed_by(conn, what, still)
        if what.site and in_use:
            breaks()  # last: that is another file, and what fails after it would leave broken steps with their cards
    return {"what": str(what), "quotes": len(quotes), "suspended": len(gone), "stay": len(still), "version": "broken" if what.site and told["state"] == "active" else "frozen" if what.site is None else told["state"], "changed": changed_by}


def last_take_back(conn: Connection, what: Taken) -> Row:
    """The one that an undo brings back."""
    must_have(conn)
    row = conn.execute("SELECT * FROM take_backs WHERE skill = ? AND site IS ? AND version = ? AND undone_at IS NULL ORDER BY id DESC LIMIT 1", what).fetchone()
    if row is None:
        raise CliError("NOT_FOUND", f"no take-back of {what} is left to undo", "each one is undone once, the last one first")
    return row


def undo(conn: Connection, what: Taken, run_id: int) -> dict[str, Any]:
    """Brings back what the last take-back of this version has taken, and nothing else: not a quote that somebody has brought back and withdrawn again since. The
    version stays frozen."""
    from fsh.core.cards import _settle_cards
    with transaction(conn):
        row = last_take_back(conn, what)
        quotes = [(r["id"], r["card_id"]) for r in conn.execute(
            "SELECT c.id, c.card_id FROM take_back_rows t JOIN card_citations c ON c.id = t.key WHERE t.take_back_id = ? AND t.tab = 'card_citations' AND c.withdrawn_at = t.after "
            "AND NOT EXISTS (SELECT 1 FROM quote_states s WHERE s.citation_id = c.id AND s.id > t.state AND s.live = 1) ORDER BY c.id", (row["id"],))]
        alone = {r["key"]: r["before"] for r in conn.execute("SELECT t.key, t.before FROM take_back_rows t JOIN knowledge_cards k ON k.id = t.key WHERE t.take_back_id = ? AND t.tab = 'knowledge_cards' AND k.updated_at = t.after", (row["id"],))}
        conn.execute(f"UPDATE card_citations SET withdrawn_at = NULL WHERE id {AMONG}", (dumps([q for q, _ in quotes]),))
        back = [c for c, did in _settle_cards(conn, sorted({c for _, c in quotes})).items() if did == "active again"]
        for c in back:
            if c in alone:  # nobody has changed it meanwhile: it is as it was, its time, too
                conn.execute("UPDATE knowledge_cards SET updated_at = ? WHERE id = ?", (alone[c], c))
        conn.execute("UPDATE take_backs SET undone_at = ? WHERE id = ?", (utc_now(), row["id"]))
        runs.renew(conn, run_id)
    return {"what": str(what), "quotes": len(quotes), "active_again": len(back), "left_out": row["quotes"] - len(quotes)}


def _changed_by(conn: Connection, what: Taken, still: Sequence[int]) -> list[dict[str, Any]]:
    """The cards that stay, but that a `refines` of this version has changed or a `same` has raised, each with what undoes it, the newest change first. Nothing changes them
    by itself: what came later could rest on it."""
    if what.site:
        made = "json_extract(d.new_card_json, '$.citation.content_id') IN (SELECT content_id FROM browser_texts WHERE site = ? AND steps_version = ?)"
    else:
        made = "d.transformer_version = ?"
    out: list[dict[str, Any]] = []
    decided = f"FROM dedup_decisions d WHERE d.decision IN ('same','refines') AND d.target_card {AMONG}"
    for card, run in conn.execute(f"SELECT DISTINCT d.target_card, d.run_id {decided} AND {made} ORDER BY 1, 2", (dumps(still), *what.quotes[1])).fetchall():
        ours = {r[0] for r in conn.execute(f"SELECT d.id {decided} AND {made}", (dumps([card]), *what.quotes[1]))}
        history = conn.execute("SELECT id, at, reason FROM card_history WHERE card_id = ? AND run_id = ? AND (reason LIKE 'dedup %' OR reason LIKE 'evidence %, from a quote') ORDER BY id", (card, run)).fetchall()
        for d in conn.execute(f"SELECT d.id, d.decision, d.created_at {decided} AND d.run_id = ? ORDER BY d.id", (dumps([card]), run)).fetchall():
            # each `refines` has written one line of the history, and a `same` one when it has changed something: in the order of the decisions
            mine = next((i for i, h in enumerate(history) if h["reason"] == "dedup refines"), None) if d["decision"] == "refines" else 0 if history and history[0]["reason"] != "dedup refines" and history[0]["at"] <= d["created_at"] else None
            if mine is not None:
                h, history = history[mine], history[mine + 1:]
                if d["id"] in ours:
                    out.append({"card_id": card, "history_id": h["id"], "changed_by": d["decision"], "undo": f"fsh card undo --history-id {h['id']}"})
    return sorted(out, key=lambda c: -c["history_id"])


# --- sources that bring nothing (DRF-R3) --------------------------------------------------------------------

class Origin(NamedTuple):
    """Where a text comes from: a source, or for a text that the browser has read its author on that site, because `sources` has one row for the whole site."""

    source: str | None
    site: str | None = None
    author: str | None = None

    def __str__(self) -> str:
        return self.source or f"{self.site}/{self.author}"


def origin(conn: Connection, content_id: str) -> Origin | None:
    c = conn.execute("SELECT c.source_id, c.author_handle, b.site FROM contents c LEFT JOIN browser_texts b ON b.content_id = c.id WHERE c.id = ?", (content_id,)).fetchone()
    if c is None:
        return None
    if c["site"]:
        return Origin(None, c["site"], who) if (who := evidence.handle_of(c["author_handle"])) else None
    return Origin(c["source_id"]) if c["source_id"] else None


_OF = "source_id IS ? AND site IS ? AND author IS ?"


def worked_through(conn: Connection, content_id: str, run_id: int) -> str | None:
    """A session has come to the end of this text. The 20th text of a source in a row without a new card pauses it (DRF-R3); its name then. A copy of another text
    says nothing about its source, and a text that is read once more only when it has brought something."""
    if not has(conn, "worked_texts"):
        return None
    with transaction(conn):
        c = conn.execute("SELECT duplicate_of FROM contents WHERE id = ?", (content_id,)).fetchone()
        if c is None or c["duplicate_of"] or (of := origin(conn, content_id)) is None:
            return None
        again = conn.execute("SELECT 1 FROM worked_texts WHERE content_id = ?", (content_id,)).fetchone()
        new = conn.execute("SELECT 1 FROM dedup_decisions d WHERE d.result_card IN (SELECT c.card_id FROM card_citations c WHERE c.content_id = ?) AND d.decision IN ('new','related','contradicts') "
                           f"AND json_extract(d.new_card_json, '$.citation.content_id') = ?{' AND d.run_id = ?' if again else ''} LIMIT 1", (content_id, content_id, *([run_id] if again else []))).fetchone()
        if again and not new:
            return None
        conn.execute("INSERT INTO worked_texts (content_id, source_id, site, author, new_card, run_id, at) VALUES (?, ?, ?, ?, ?, ?, ?)", (content_id, *of, int(bool(new)), run_id, now := utc_now()))
        if conn.execute(f"SELECT 1 FROM source_pauses WHERE {_OF} AND resumed_at IS NULL", of).fetchone():
            return None
        since = conn.execute(f"SELECT COALESCE(MAX(resumed_after), 0) FROM source_pauses WHERE {_OF}", of).fetchone()[0]
        last = [bool(r[0]) for r in conn.execute(f"SELECT new_card FROM worked_texts WHERE {_OF} AND id > ? ORDER BY id DESC LIMIT ?", (*of, since, BARREN))]
        if not barren(last[::-1]):
            return None
        conn.execute("INSERT INTO source_pauses (source_id, site, author, texts, paused_at) VALUES (?, ?, ?, ?, ?)", (*of, BARREN, now))
        if of.source:
            conn.execute("UPDATE sources SET status = 'paused' WHERE id = ? AND status = 'active'", (of.source,))
    return str(of)


class Paused:
    """What automatic reading passes over, as it is now."""

    def __init__(self, conn: Connection) -> None:
        self.conn, self._sources, self._authors = conn, set(), set()
        if has(conn, "source_pauses"):  # `main`: an agent does not see each name of an author, and passes them over all the same
            for r in conn.execute("SELECT source_id, site, author FROM main.source_pauses WHERE resumed_at IS NULL"):
                self._authors.add((r["site"], r["author"])) if r["site"] else self._sources.add(r["source_id"])
        self._sources |= {r[0] for r in conn.execute("SELECT id FROM sources WHERE status = 'paused'")}

    def __bool__(self) -> bool:
        return bool(self._sources or self._authors)

    def source(self, source_id: str | None) -> bool:
        return source_id in self._sources

    def author(self, site: str, handle: str | None) -> bool:
        return (site, evidence.handle_of(handle)) in self._authors

    def text(self, content_id: str) -> bool:
        of = origin(self.conn, content_id) if self else None
        return of is not None and (self.source(of.source) if of.source else (of.site, of.author) in self._authors)

    def item(self, item: Mapping[str, Any]) -> bool:
        """An item of the queue belongs to a source when a list of that source has brought it, when it is the page of the source itself, or when its address names a paused
        author of that site."""
        if not self:
            return False
        target = item["target"] or ""
        if self.source(item["origin_ref"]) or item["target_kind"] == "source" and self.source(target) or item["target_kind"] == "content" and self.text(target):
            return True
        if self._sources and any(r[0] in self._sources for r in self.conn.execute("SELECT id FROM main.sources WHERE url = ?", (target,))):
            return True
        return bool(self._authors) and item["target_kind"] in ("url", "handle") and self._names(item, target)

    def _names(self, item: Mapping[str, Any], target: str) -> bool:
        from urllib.parse import urlsplit

        from fsh.core import sites, sources
        from fsh.core.queue import name_in
        if item["target_kind"] == "handle":
            return self.author(item["platform"], target)
        if not (who := name_in(target)):
            return False
        try:
            host = sources.host_name(urlsplit(target).hostname or "")
        except ValueError:
            return False
        return any(a == evidence.handle_of(who) and (s == item["platform"] or any(sources.names(host, h) for h in hosts)) for s, a, hosts in ((s, a, _hosts(sites, s)) for s, a in self._authors))


def _hosts(sites: Any, name: str) -> Sequence[str]:
    return next((s.hosts for s in sites.every(sites.added_hosts()) if s.name == name), ())


def pass_over(conn: Connection, item: Mapping[str, Any]) -> None:
    """For a command that reads an item of the queue by its number."""
    if Paused(conn).item(item):
        raise CliError("CONFLICT", f"the source of queue item {item['id']} is paused: its last {BARREN} texts brought no new card", "`fsh improve status` names it, and `fsh improve resume <source>` lets it go on; one text of it is read by its own address")


def resume(conn: Connection, name: str, by: str, run_id: int) -> dict[str, Any]:
    """The source is read again, and the count of its texts starts anew."""
    must_have(conn)
    site, _, author = name.partition("/")
    of = Origin(name) if ":" in name else Origin(None, site, evidence.handle_of(author))
    with transaction(conn):
        after, now = conn.execute("SELECT COALESCE(MAX(id), 0) FROM worked_texts").fetchone()[0], utc_now()
        open_ = conn.execute(f"UPDATE source_pauses SET resumed_at = ?, resumed_by = ?, resumed_after = ? WHERE {_OF} AND resumed_at IS NULL", (now, by, after, *of)).rowcount
        by_hand = of.source and conn.execute("UPDATE sources SET status = 'active' WHERE id = ? AND status = 'paused'", (of.source,)).rowcount
        if not open_ and not by_hand:
            raise CliError("NOT_FOUND", "no source with this name is paused", "`fsh improve status` names those that are, for example youtube:channel:abc or x/somebody")
        if not open_:  # somebody has set its status by hand: the count starts anew all the same
            conn.execute("INSERT INTO source_pauses (source_id, texts, paused_at, resumed_at, resumed_by, resumed_after) VALUES (?, 0, ?, ?, ?, ?)", (of.source, now, now, by, after))
        runs.renew(conn, run_id)
    return {"source": str(of), "resumed": True, "by": by}


def paused_sources(conn: Connection) -> list[dict[str, Any]]:
    return [{"source": r["source_id"] or f"{r['site']}/{r['author'] or '?'}", "title": r["title"] or r["author"] or r["source_id"] or "", "platform": r["platform"] or r["site"], "contents": r["texts"], "since": r["paused_at"]}
            for r in conn.execute("SELECT p.source_id, p.site, p.author, p.texts, p.paused_at, s.title, s.platform FROM source_pauses p LEFT JOIN sources s ON s.id = p.source_id WHERE p.resumed_at IS NULL ORDER BY p.paused_at DESC, p.id DESC")]


# --- the steps of a site -------------------------------------------------------------------------------------

def tried_today(conn: Connection, site: str) -> bool:
    """Whether somebody has begun to learn the steps of this site within the last 24 hours, however that ended."""
    last = conn.execute("SELECT MAX(begun_at) FROM learn_tries WHERE site = ?", (site,)).fetchone()[0]
    return bool(last) and _later(last, 1) > utc_now()


def tries_to_learn(conn: Connection, site: str, run_id: int) -> None:
    conn.execute("INSERT INTO learn_tries (site, begun_at, run_id) VALUES (?, ?, ?)", (site, utc_now(), run_id))


def may_learn(conn: Connection, site: str, run_id: int) -> bool:
    """Takes the one try of a day to learn the steps of this site. It counts from its beginning, so one that broke off is over, too, and of two loops one gets it."""
    with transaction(conn):
        if tried_today(conn, site):
            return False
        tries_to_learn(conn, site, run_id)
    return True
