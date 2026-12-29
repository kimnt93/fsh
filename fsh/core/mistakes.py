"""The mistakes that the gate of a changed skill lets both versions repeat (contract C20): an answer of an agent that the owner has marked wrong, with a key from
the owner that the wrong answer does not meet (GAT-R9). They stand in the owner's store alone. Whoever changes a page learns of one its number, its cause and its
counts (CAS-R2); its words go only to the sessions that run it.

    fsh-people   number: the question    key: the owner's last answer, and for `same` and `not-same` the person
    fsh-cards    number: the card        key: {"no_card": true}  or  {"speaker": "<person id>" | null}  or  {"with": ["10 days|ten days"], "without": ["…"]}"""

from __future__ import annotations

import secrets
import unicodedata
from typing import Any, Iterable, Mapping, NamedTuple, Sequence

from fsh.core import audit, persons
from fsh.core.db import Connection, dumps, has, loads, transaction
from fsh.core.ids import utc_now
from fsh.core.output import CliError

ENTRIES, ENTRY = 10, 100  # of a key: entries, and letters of one
PART = 12_000  # letters of the text, as in one answer of a card session (`fsh/agent/cards.py`)
AROUND = 600  # letters on each side of the quote


class Mistake(NamedTuple):
    """`given`: what a session gets of it. `key`: None until the owner has said what would have been right."""

    skill: str
    number: int
    cause: str
    at: str
    given: dict[str, Any]
    key: dict[str, Any] | None
    wrong: Mapping[str, Any] = {}  # the wrong card, for the terminal of the owner


# --- the key of a card ------------------------------------------------------------------------------------

def _plain(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", unicodedata.normalize("NFC", text).casefold()).split())


def _of_a_word(c: str) -> bool:
    return c.isalnum() or c == "_" or unicodedata.category(c)[0] == "M"


def _stands_in(entry: str, text: str) -> bool:
    """As whole words: `10` stands neither in `100` nor in `10.5`."""
    at = text.find(entry)
    while at >= 0:
        end = at + len(entry)
        before, after = text[max(0, at - 2):at], text[end:end + 2]
        cut = before and _of_a_word(entry[0]) and _of_a_word(before[-1]) or after and _of_a_word(entry[-1]) and _of_a_word(after[0])
        number = entry[0].isdigit() and len(before) == 2 and before[1] in ".," and before[0].isdigit() or entry[-1].isdigit() and len(after) == 2 and after[0] in ".," and after[1].isdigit()
        if not cut and not number:
            return True
        at = text.find(entry, at + 1)
    return False


def _number(value: Any) -> str:
    return str(int(value)) if isinstance(value, float) and value.is_integer() else str(value)


def texts(card: Mapping[str, Any]) -> list[str]:
    """Where the words of a key are looked for: each of these texts by itself."""
    return [_plain(t) for t in (card.get("subject") or "", card.get("claim") or "", *(card.get("conditions") or []), *(f"{k} {_number(v)}" for k, v in (card.get("numbers") or {}).items()), card.get("invalidation") or "")]


def _holds(card: Mapping[str, Any], entry: str) -> bool:
    ways = [_plain(w) for w in entry.split("|")]
    return any(_stands_in(w, t) for w in ways for t in texts(card))


def checked(key: Mapping[str, Any]) -> dict[str, Any]:
    """The key in its form, or why it is none."""
    def wrong(why: str) -> CliError:
        return CliError("VALIDATION_ERROR", f"this key cannot be used: {why}")
    kinds = [k for k in ("no_card", "speaker", "with") if k in key] + (["without"] if "without" in key and "with" not in key else [])
    if len(kinds) != 1 or not key.keys() <= {"no_card", "speaker", "with", "without"} or "without" in key and kinds[0] not in ("with", "without"):
        raise wrong("it says one thing: that there is no card, who speaks, or which words stand in the card and which do not")
    if kinds == ["no_card"]:
        if key["no_card"] is not True:
            raise wrong("`no_card` is true, or it is not there")
        return {"no_card": True}
    if kinds == ["speaker"]:
        if key["speaker"] is not None and not (isinstance(key["speaker"], str) and key["speaker"].strip()):
            raise wrong("the speaker is the id of a person, or nobody")
        return {"speaker": key["speaker"]}
    out: dict[str, list[str]] = {}
    for side in ("with", "without"):
        entries = key.get(side) or []
        if not isinstance(entries, list) or len(entries) > ENTRIES or any(not isinstance(e, str) or len(e) > ENTRY for e in entries):
            raise wrong(f"up to {ENTRIES} entries of up to {ENTRY} letters")
        if any(unicodedata.category(c)[0] == "C" for e in entries for c in e):
            raise wrong("an entry holds a sign that nobody sees")
        if any(not _plain(w) for e in entries for w in e.split("|")):
            raise wrong("an entry is empty")
        out[side] = [e.strip() for e in entries]
    if not out["with"] and not out["without"]:
        raise wrong("it names no word")
    ways = {side: {_plain(w) for e in out[side] for w in e.split("|")} for side in out}
    if ways["with"] & ways["without"]:
        raise wrong("a word cannot be asked for and forbidden at once")
    return dict(out)


def met(key: Mapping[str, Any], made: Iterable[Mapping[str, Any]], segment: int) -> bool:
    """Do these cards say what would have been right? Only those that quote the same segment count. Where words are asked for or forbidden there has to be a card: a
    version that makes none has repaired nothing."""
    cards = [c for c in made if c["citation"].get("segment_seq") == segment]
    if "no_card" in key:
        return not cards
    if "speaker" in key:
        return bool(cards) and all((c["citation"].get("speaker") or {}).get("person_id") == key["speaker"] for c in cards)
    return bool(cards) and any(all(_holds(c, e) for e in key["with"]) for c in cards) and not any(_holds(c, e) for e in key["without"] for c in cards)


def key_for(m: Mistake, key: Mapping[str, Any]) -> dict[str, Any]:
    """GAT-R9: a key from the owner that the wrong card does not meet. A person whom the text does not show could be named by no session."""
    good = checked(key)
    if good.get("speaker") and good["speaker"] not in shown_people(m.given):
        raise CliError("VALIDATION_ERROR", "this key cannot be used: nobody with this id is known to appear in the text", "`fsh person appearance add` says who speaks there")
    if met(good, [m.wrong], m.given["segment"]):
        raise CliError("VALIDATION_ERROR", "this key cannot be used: the wrong card meets it, so nothing would have to be repaired")
    return good


def shown_people(given: Mapping[str, Any]) -> set[str]:
    return {p["person_id"] for p in given["people"]} | set(given["speakers"].values())


# --- which mistakes there are -----------------------------------------------------------------------------

def _reachable(c: audit.Compared, question: Mapping[str, Any] | None) -> bool:
    """Can a session give the owner's answer? Not when it means somebody whom the question does not name, and `not-same` is no answer about a mention."""
    if question is None or c.said == "not-same" and c.kind == "mention":
        return False
    return c.said not in ("same", "not-same") or c.person in {x["who"] for x in question["candidates"]}


def _of_people(conn: Connection) -> list[Mistake]:
    out = []
    for c in audit.compared(conn):
        if not c.right and "owner" not in (c.what, c.said) and _reachable(c, q := persons.asked_as(conn, c.review)):
            assert q
            out.append(Mistake("fsh-people", c.review, f"an agent said `{c.what}`, you said `{c.said}`" + (" about somebody else" if c.what == c.said else ""), c.at, {"question": q},
                               {"answer": c.said, "person": c.person if c.said in ("same", "not-same") else None}))
    return out


CAUSES = {"quote": "the quote does not say it", "condition": "a condition is missing or wrong", "person": "it names the wrong person", "worthless": "it is worth no card"}  # what the owner has marked


def _of_cards(conn: Connection) -> list[Mistake]:
    """The cards of a sample that the owner has marked wrong, from the moment of the answer on. What a judge session has marked, or what nobody could tell, is none."""
    from fsh.core import drift
    out = []
    for w in drift.marked_wrong(conn):
        if given := _around(conn, w["made"]["citation"]):
            wrong = {**w["made"], "citation": {**w["made"]["citation"], "segment_seq": given["segment"]}}
            out.append(Mistake("fsh-cards", w["card"], CAUSES[w["cause"]], w["at"], given, None, wrong))
    return out


def _around(conn: Connection, quoted: Mapping[str, Any]) -> dict[str, Any] | None:
    """What a session gets that does the text of a wrong card again: the part with the quote, and who is known to appear. No other card. Its
    segments are counted from 0, as they are in the store of such a session."""
    c = conn.execute("SELECT id, source_id, platform, content_type, fetch_method, title, published_at FROM contents WHERE id = ?", (quoted["content_id"],)).fetchone()
    at = quoted.get("segment_seq")
    rows = {r["seq"]: r for r in conn.execute("SELECT seq, kind, locator_json, person_id, text FROM content_segments WHERE content_id = ? ORDER BY seq", (quoted["content_id"],))} if c else {}
    if at not in rows:
        return None
    start = max(0, min(max(rows[at]["text"].find(quoted["quote"]), 0) - PART // 2, len(rows[at]["text"]) - PART))
    part = {at: rows[at]["text"][start:start + PART]}
    left, before, after = PART - len(part[at]), at - 1, at + 1
    while (near := [s for s in (before, after) if s in rows and len(rows[s]["text"]) <= left]):  # on both sides as far as whole segments fit
        for s in near:
            if len(rows[s]["text"]) <= left:
                part[s] = rows[s]["text"]
                left -= len(part[s])
        before, after = before - (before in part), after + (after in part)
    numbers = {s: i for i, s in enumerate(sorted(part))}
    segments = [{"seq": numbers[s], "kind": rows[s]["kind"], "locator": loads(rows[s]["locator_json"], {}), "text": part[s]} for s in sorted(part)]
    people = [dict(r) for r in conn.execute("SELECT DISTINCT p.id AS person_id, p.canonical_name AS name, a.role FROM person_appearances a JOIN persons p ON p.id = a.person_id WHERE a.match_status = 'confirmed' "
                                            "AND (a.content_id = ? OR a.content_id IS NULL AND a.source_id = ?) ORDER BY p.id, a.role LIMIT 20", (c["id"], c["source_id"]))]
    return {"segment": numbers[at], "content": {**{k: c[k] for k in ("id", "platform", "content_type", "fetch_method", "title", "published_at")}, "segments": segments},
            "speakers": {numbers[s]: rows[s]["person_id"] for s in sorted(part) if rows[s]["person_id"]}, "people": people, "stored": []}


def there_are(conn: Connection, skill: str) -> list[Mistake]:
    """The mistakes that can be named, the newest first."""
    return sorted(_of_people(conn) if skill == "fsh-people" else _of_cards(conn), key=lambda m: (m.at, m.number), reverse=True)


def take(conn: Connection, skill: str, number: int) -> Mistake:
    """One mistake by its number, with the key that the owner has given for it before."""
    m = next((m for m in there_are(conn, skill) if m.number == number), None)
    if m is None:
        raise CliError("NOT_FOUND", f"{skill} has no mistake with this number", f"`fsh skill gate {skill}` lists those that can be named")
    if m.key is None and (r := conn.execute("SELECT key_json FROM mistakes WHERE skill = ? AND number = ? ORDER BY id DESC LIMIT 1", (skill, number)).fetchone()):
        m = m._replace(key=loads(r[0], None))
    return m


def solved(conn: Connection, m: Mistake, did: Any) -> bool:
    """Has this run repaired the mistake? Records that were merged are one person."""
    assert m.key is not None
    if m.skill == "fsh-cards":
        return met(m.key, [c.card for c in did.made], m.given["segment"])
    a = did.answers.get(m.number)
    if a is None or a["as"] != m.key["answer"]:
        return False
    return m.key["person"] is None or persons.resolve_id(conn, a["person"]) == persons.resolve_id(conn, m.key["person"])


# --- the table: one row for a mistake and a changed version ------------------------------------------------

def must_have(conn: Connection) -> None:
    if not has(conn, "mistakes"):
        raise CliError("CONFLICT", "this database is older than the gate of the skills", "`fsh kb migrate` brings it up to date; it makes a backup first")


def tried_by(conn: Connection, skill: str, number: int) -> int:
    """How many changed versions have tried this mistake: a changed comma makes a new one."""
    return int(conn.execute("SELECT COUNT(*) FROM mistakes WHERE skill = ? AND number = ?", (skill, number)).fetchone()[0])


def token_of(conn: Connection, skill: str, number: int, new: str) -> str | None:
    r = conn.execute("SELECT token FROM mistakes WHERE skill = ? AND number = ? AND version = ?", (skill, number, new)).fetchone()
    return r[0] if r else None


def new_token() -> str:
    """What stands for a mistake beside the hidden cases, where names are counted (GAT-R10). It is made of nothing of the mistake (CAS-R2)."""
    return secrets.token_hex(8)


def keep(conn: Connection, m: Mistake, token: str, old: str, new: str, program: str, model: str, run: int) -> None:
    """The mistake as this version tries it. A second time changes nothing."""
    with transaction(conn):
        conn.execute("INSERT OR IGNORE INTO mistakes (skill, number, version, old_version, cause, token, given_json, key_json, program, model, run_id, added_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                     (m.skill, m.number, new, old, m.cause, token, dumps(m.given), dumps(m.key), program, model, run, utc_now()))


def count(conn: Connection, token: str, runs: Sequence[tuple[int, int]]) -> None:
    """The counts of both versions: how many runs came to their end, and how many of them repaired it. Refused when the owner has forgotten the text or the person."""
    with transaction(conn):
        if not conn.execute("UPDATE mistakes SET old_runs = ?, old_solved = ?, new_runs = ?, new_solved = ? WHERE token = ?", (*runs[0], *runs[1], token)).rowcount:
            raise CliError("GONE", "this mistake was forgotten meanwhile", "name another one; this one stays counted")
