"""Two cards that say the opposite (rule CNF-R6 of `logic.json`; specs/03 §3.6).

A contradiction is `open`, `explained` (both are right, each under a condition that stands on its card) or `withdrawn` (it was none). Only an open one
lowers the support of both cards. Every move is a new row with its day, so a past day keeps its answer. The links with the relation `contradicts` are
made from this: one for each contradiction that is not withdrawn. No function here opens a transaction, except those that a command calls."""

from __future__ import annotations

import sqlite3
from datetime import timedelta
from typing import Any

from fsh.core import support
from fsh.core.db import dumps, loads, transaction
from fsh.core.ids import utc_now
from fsh.core.normalize import quote_key
from fsh.core.output import CliError
from fsh.core.runs import later, renew
from fsh.core.support import AMONG, EXPLAINED, OPEN, WITHDRAWN

MOVES = {(OPEN, EXPLAINED), (OPEN, WITHDRAWN), (EXPLAINED, OPEN), (WITHDRAWN, OPEN)}
STATES = (OPEN, EXPLAINED, WITHDRAWN)
GAP_DAYS = 14
MOST_CONDITIONS = 12
LAST = "(SELECT MAX(id) FROM contradiction_moves WHERE contradiction_id = x.id)"


def exist(conn: sqlite3.Connection) -> bool:
    """False before migration 013."""
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'contradictions'").fetchone() is not None


def _write(conn: sqlite3.Connection, number: int, state: str, by: str, reason: str, run_id: int | None, **more: Any) -> int:
    last = conn.execute("SELECT MAX(at) FROM contradiction_moves WHERE contradiction_id = ?", (number,)).fetchone()[0]
    cols = {"contradiction_id": number, "state": state, "by": by, "reason": reason, "run_id": run_id, "at": max(utc_now(), last or ""), **more}  # a clock set back changes no day that is over
    return int(conn.execute(f"INSERT INTO contradiction_moves ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", tuple(cols.values())).lastrowid or 0)


def between(conn: sqlite3.Connection, card: int, other: int) -> list[sqlite3.Row]:
    """The contradictions of the two cards, those of cards that were merged into them included, each with its state."""
    return conn.execute(f"{support.FAMILY} SELECT x.id, m.state FROM contradictions x JOIN contradiction_moves m ON m.id = {LAST} JOIN family a ON a.id = x.card_a JOIN family b ON b.id = x.card_b WHERE a.top <> b.top ORDER BY x.id",
                        (dumps([card, other]),)).fetchall()


def declare(conn: sqlite3.Connection, card: int, other: int, reason: str, run_id: int | None, by: str = "agent") -> bool:
    """Somebody says that the two contradict each other. False when that is known already, whatever its state is: an explained or a withdrawn one is opened
    again only by `decide`, with a reason. Part of the caller's transaction."""
    if between(conn, card, other):
        return False
    number = int(conn.execute("INSERT INTO contradictions (card_a, card_b) VALUES (?, ?)", (min(card, other), max(card, other))).lastrowid or 0)
    _write(conn, number, OPEN, by, reason or "linked", run_id)
    align_links(conn, [card, other])
    return True


def align_links(conn: sqlite3.Connection, cards: list[int]) -> None:
    """The `contradicts` links of these cards are those of their contradictions that are not withdrawn, between the cards that both sides are now."""
    rows = conn.execute(f"{support.FAMILY} SELECT DISTINCT x.id, x.card_a, x.card_b, m.state, m.reason, m.run_id FROM family f JOIN contradictions x ON f.id IN (x.card_a, x.card_b) JOIN contradiction_moves m ON m.id = {LAST} ORDER BY x.id",
                        (dumps(cards),)).fetchall()
    lead = support.leads(conn, "knowledge_cards", {c for r in rows for c in (r["card_a"], r["card_b"])})
    wanted: dict[tuple[int, int], sqlite3.Row] = {}
    for r in rows:
        a, b = sorted((lead[r["card_a"]], lead[r["card_b"]]))
        if r["state"] != WITHDRAWN and a != b:
            wanted.setdefault((a, b), r)
    for l in conn.execute(f"{support.FAMILY} SELECT DISTINCT l.from_card, l.to_card FROM family f JOIN card_links l ON f.id IN (l.from_card, l.to_card) WHERE l.relation = 'contradicts'", (dumps(cards),)).fetchall():
        if wanted.pop((min(l), max(l)), None) is None:
            conn.execute("DELETE FROM card_links WHERE from_card = ? AND to_card = ? AND relation = 'contradicts'", tuple(l))
    conn.executemany("INSERT OR IGNORE INTO card_links (from_card, to_card, relation, rationale, run_id) VALUES (?, ?, 'contradicts', ?, ?)", [(a, b, r["reason"], r["run_id"]) for (a, b), r in wanted.items()])


def _row(conn: sqlite3.Connection, number: int) -> sqlite3.Row:
    r = conn.execute(f"SELECT x.id, x.card_a, x.card_b, m.state, m.at, m.by, m.when_a, m.when_b, m.added, m.gap_id FROM contradictions x JOIN contradiction_moves m ON m.id = {LAST} WHERE x.id = ?", (number,)).fetchone()
    if r is None:
        raise CliError("NOT_FOUND", f"contradiction {number} not found", "`fsh review list --type contradiction` lists them")
    return r


def move(conn: sqlite3.Connection, number: int, state: str, reason: str, run_id: int | None, by: str = "agent", when_a: str | None = None, when_b: str | None = None) -> dict[str, Any]:
    """One move of CNF-R6, or a refusal. Part of the caller's transaction, so of two processes the second one finds the state that the first one left."""
    r = _row(conn, number)
    if state not in STATES:
        raise CliError("USAGE", f"a contradiction is {', '.join(STATES)}")
    if len((reason or "").strip()) < 3:
        raise CliError("VALIDATION_ERROR", "a decision needs a reason", "--reason with what you have read")
    given = {k: (v or "").strip() for k, v in (("a", when_a), ("b", when_b))}
    if state != EXPLAINED and any(given.values()):
        raise CliError("USAGE", f"a condition belongs to `{EXPLAINED}` only")
    if (r["state"], state) not in MOVES:
        raise CliError("CONFLICT", f"contradiction {number} is {r['state']}, so it cannot become {state}",
                       "nothing was changed; it moves from open to explained or withdrawn, and back to open: read it again with `fsh review list --type contradiction --status any`")
    if r["by"] == "owner" and by != "owner":
        raise CliError("CONFLICT", f"the user has decided contradiction {number}", "only the user changes that, in a terminal")
    from fsh.core import cards
    lead = support.leads(conn, "knowledge_cards", (r["card_a"], r["card_b"]))
    sides = {"a": lead[r["card_a"]], "b": lead[r["card_b"]]}
    written: dict[str, int] = {}
    more: dict[str, Any] = {}
    if state == EXPLAINED:
        if not all(given.values()) or quote_key(given["a"]) == quote_key(given["b"]):
            raise CliError("VALIDATION_ERROR", "an explanation needs a condition for each card, and two different ones", "--when-a and --when-b: under which condition the card is right (English)")
        added = 0
        for bit, side in ((1, "a"), (2, "b")):
            card = cards.card_row(conn, sides[side])
            assert card
            if quote_key(given[side]) in {quote_key(c) for c in card["conditions"]}:
                continue
            if len(card["conditions"]) >= MOST_CONDITIONS:
                raise CliError("VALIDATION_ERROR", f"card {card['id']} has {MOST_CONDITIONS} conditions already", "say it in fewer conditions first (`fsh card update`)")
            written[side] = cards._snapshot(conn, card["id"], f"contradiction {number} explained: {reason}", run_id)
            cards._set_cols(conn, card["id"], {"conditions_json": dumps([*card["conditions"], given[side]])})
            added |= bit
        if not added:
            raise CliError("VALIDATION_ERROR", "both cards say these conditions already", "then they do not explain the contradiction: find another condition, or withdraw it")
        more = {"when_a": given["a"], "when_b": given["b"], "added": added}
    elif r["state"] == EXPLAINED:  # the explanation does not hold: what it has put on the cards goes
        for bit, side in ((1, "a"), (2, "b")):
            card, condition = cards.card_row(conn, sides[side]), quote_key(r[f"when_{side}"] or "")
            assert card
            if r["added"] & bit and condition in {quote_key(c) for c in card["conditions"]}:
                written[side] = cards._snapshot(conn, card["id"], f"contradiction {number} open again: {reason}", run_id)
                cards._set_cols(conn, card["id"], {"conditions_json": dumps([c for c in card["conditions"] if quote_key(c) != condition])})
    if r["gap_id"] is not None:  # the question is answered, whatever the answer is
        conn.execute("UPDATE knowledge_gaps SET status = 'filled', filled_by_cards_json = ?, updated_at = ? WHERE id = ? AND status IN ('open', 'exploring')", (dumps(sorted(set(sides.values()))), utc_now(), r["gap_id"]))
    _write(conn, number, state, by, reason.strip(), run_id, **more)
    align_links(conn, list(sides.values()))
    return {"id": number, "cards": [sides["a"], sides["b"]], "was": r["state"], "state": state, "by": by, **({"history": written} if written else {})}


def decide(conn: sqlite3.Connection, number: int, state: str, reason: str, run_id: int | None, by: str = "agent", when_a: str | None = None, when_b: str | None = None) -> dict[str, Any]:
    with transaction(conn):
        out = move(conn, number, state, reason, run_id, by, when_a, when_b)
        if run_id is not None:
            renew(conn, run_id)
    day = support.day_number(utc_now())
    return {**out, "support": {str(c): s for c, s in support.of_cards(conn, out["cards"], day).items()}}


def listed(conn: sqlite3.Connection, state: str | None, limit: int, after: int, today: str, card: int | None = None) -> dict[str, Any]:
    """The contradictions, the oldest first, with both cards as they are now. `card`: only those of this card and of the cards that were merged into it.
    `counts`: how many there are in each state."""
    whose, args = "1", []
    if card is not None:
        lead_ = support.leads(conn, "knowledge_cards", [card])[card]
        if conn.execute("SELECT 1 FROM knowledge_cards WHERE id = ?", (lead_,)).fetchone() is None:
            raise CliError("NOT_FOUND", f"card {card} not found")
        family = [r[0] for r in conn.execute(f"{support.FAMILY} SELECT id FROM family", (dumps([lead_]),))]
        whose, args = f"x.id IN (SELECT id FROM contradictions WHERE card_a {AMONG} UNION SELECT id FROM contradictions WHERE card_b {AMONG})", [dumps(family)] * 2
    counts = dict.fromkeys(STATES, 0) | {r[0]: r[1] for r in conn.execute(f"SELECT m.state, COUNT(*) FROM contradictions x JOIN contradiction_moves m ON m.id = {LAST} WHERE {whose} GROUP BY 1", args)}
    where, args = f"WHERE {whose}{' AND m.state = ?' if state else ''}", [*args, *([state] if state else [])]
    rows = conn.execute(f"SELECT x.id, x.card_a, x.card_b, m.state, m.at, m.by, m.reason, m.when_a, m.when_b, m.gap_id FROM contradictions x JOIN contradiction_moves m ON m.id = {LAST} {where} ORDER BY m.at, x.id LIMIT ? OFFSET ?",
                        (*args, limit, after)).fetchall()
    lead = support.leads(conn, "knowledge_cards", {c for r in rows for c in (r["card_a"], r["card_b"])})
    day = support.day_number(today)
    value = support.of_cards(conn, set(lead.values()), day)
    said = {r["id"]: r for r in conn.execute(f"SELECT id, kind, claim, conditions_json, status FROM knowledge_cards WHERE id {AMONG}", (dumps(sorted(set(lead.values()))),))}

    def shown(number: int) -> dict[str, Any]:
        c = said[lead[number]]
        return {"id": c["id"], "kind": c["kind"], "claim": c["claim"], "conditions": loads(c["conditions_json"], []), "status": c["status"], "support": value[c["id"]]}

    out = [{"id": r["id"], "state": r["state"], "since": r["at"], "days": day - support.day_number(r["at"]), "by": r["by"], "reason": r["reason"], "a": shown(r["card_a"]), "b": shown(r["card_b"]),
            **({"when_a": r["when_a"], "when_b": r["when_b"]} if r["state"] == EXPLAINED else {}), **({"gap": r["gap_id"]} if r["gap_id"] is not None else {})} for r in rows]
    return {"contradictions": out, "total": counts[state] if state else sum(counts.values()), "counts": counts}


def overdue(conn: sqlite3.Connection, run_id: int | None) -> int:
    """Every contradiction that is open for 14 days becomes a gap, once for each time it is opened: `fsh run start` asks, since every piece of work begins
    with it. One with a card that nothing finds waits until that card is back. Part of the caller's transaction."""
    before = later(utc_now(), -timedelta(days=GAP_DAYS))[:10] + "T23:59:59Z"
    due = conn.execute(f"SELECT m.id, x.card_a, x.card_b FROM contradictions x JOIN contradiction_moves m ON m.id = {LAST} WHERE m.state = 'open' AND m.gap_id IS NULL AND m.at <= ? ORDER BY x.id", (before,)).fetchall()
    lead = support.leads(conn, "knowledge_cards", {c for r in due for c in (r["card_a"], r["card_b"])})
    active = {r["id"] for r in conn.execute(f"SELECT id FROM knowledge_cards WHERE status = 'active' AND id {AMONG}", (dumps(sorted(set(lead.values()))),))}
    n = 0
    for r in due:
        a, b = lead[r["card_a"]], lead[r["card_b"]]
        if a != b and {a, b} <= active:
            gap = conn.execute("INSERT INTO knowledge_gaps (query, verdict, run_id) VALUES (?, 'conflicting', ?)", (f"Cards {a} and {b} contradict each other: under which condition is each of them right?", run_id)).lastrowid
            conn.execute("UPDATE contradiction_moves SET gap_id = ? WHERE id = ?", (gap, r["id"]))
            n += 1
    return n
