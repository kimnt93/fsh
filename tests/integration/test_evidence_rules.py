"""Which evidence a card shows: CNF-R7 of `logic.json`, through the functions of the commands. Every person and text here is invented."""

from __future__ import annotations

import json
from typing import Any

import pytest
from hypothesis import strategies as st

from fsh.core import audit, cards
from fsh.core.output import CliError
from logic.every import every
from tests.integration.support_world import World

LEVELS = ("anecdotal", "claimed", "backtested", "audited")


@pytest.fixture
def w(monkeypatch):
    w = World(monkeypatch)
    yield w
    w.close()


def level(w: World, card: int) -> str:
    return w.conn.execute("SELECT evidence_level FROM knowledge_cards WHERE id = ?", (card,)).fetchone()[0]


def history(w: World, card: int) -> list[Any]:
    return w.conn.execute("SELECT id, reason FROM card_history WHERE card_id = ? ORDER BY id", (card,)).fetchall()


def found(w: World, least: str) -> list[int]:
    return [r["card"]["id"] for r in cards.search_cards(w.conn, text="gaps close fast", extra_filters={"evidence_level_min": least})["results"]]


def test_cnf_r7_the_same_two_quotes_in_both_orders(w):
    weak, strong = w.card("ada", "claimed"), w.card("ada", "backtested")
    w.quote(weak, "ben", level="backtested")
    w.quote(strong, "ben", level="claimed")
    assert level(w, weak) == level(w, strong) == "backtested"
    assert w.value(weak) == w.value(strong) == 80 and sorted(found(w, "backtested")) == [weak, strong] and found(w, "audited") == []


def test_cnf_r7_a_correction_of_a_quote(w):
    a = w.card("ada", "claimed")
    w.change(1, level="backtested")
    assert level(w, a) == "backtested"
    w.change(1, level="claimed")
    assert level(w, a) == "backtested", "CNF-R7 never lowers a card"
    against = w.quote(a, "ben", against=True, level="audited")
    assert level(w, a) == "backtested", "a quote against the claim says nothing for it"
    w.change(against, stance="supports")
    assert level(w, a) == "audited"


def test_cnf_r7_what_does_not_raise(w):
    a = w.card("ada", "claimed")
    w.quote(a, "ben", against=True, level="audited")
    assert level(w, a) == "claimed"
    cid = w.text()
    b = w.card("ada", "claimed", cid=cid)
    w._decide("same", b, "ada", "audited", None, cid)  # the same place again: no new quote
    assert level(w, b) == "claimed" and w.conn.execute("SELECT COUNT(*) FROM card_citations WHERE card_id = ?", (b,)).fetchone()[0] == 1
    strong = w.quote(b, "cleo", level="audited")
    w.change(strong, live=False)
    assert level(w, b) == "audited", "a quote that is taken back later leaves the level as it is"
    n = len(history(w, b))
    w.quote(b, "dora", level="backtested")
    assert level(w, b) == "audited" and len(history(w, b)) == n, "nothing to raise: no snapshot"


def test_cnf_r7_a_merge_and_a_card_that_was_merged_itself(w):
    a, b, c = w.card("ada", "backtested"), w.card("ben", "claimed"), w.card("cleo", "anecdotal")
    cards.merge_cards(w.conn, a, b, "the same", 1)
    assert level(w, b) == "backtested"
    w.change(1, live=False)  # the strong quote is taken back before the next merge: b shows it still, so c does
    cards.merge_cards(w.conn, b, c, "the same", 1)
    assert level(w, c) == "backtested"
    # A quote of a place that both cards had stays on the merged card. It counts for the one that it was merged into, corrected or not.
    cid = w.text()
    d, e = w.card("ada", "claimed", cid=cid), w.card("ada", "claimed", cid=cid)
    assert cards.merge_cards(w.conn, d, e, "the same", 1)["citations_skipped"]
    left = w.conn.execute("SELECT id FROM card_citations WHERE card_id = ?", (d,)).fetchone()[0]
    w.change(left, level="audited")
    assert level(w, d) == level(w, e) == "audited" and history(w, e)[-1]["reason"].startswith("evidence audited")


def test_cnf_r7_an_undo_gives_the_old_level_back(w):
    a = w.card("ada", "claimed")
    w.quote(a, "ben", level="backtested")
    before = w.support(a)
    raised = history(w, a)[-1]
    assert raised["reason"] == "evidence backtested, from a quote"
    cards.undo(w.conn, raised["id"], 1)
    assert level(w, a) == "claimed" and found(w, "backtested") == []
    assert w.support(a) == before and w.conn.execute("SELECT COUNT(*) FROM card_citations WHERE card_id = ? AND withdrawn_at IS NULL", (a,)).fetchone()[0] == 2, "the quote stays, and so does the support"
    w.quote(a, "cleo", level="claimed")
    assert level(w, a) == "backtested", "the next decision for the card raises it again: the strong quote still stands"
    b = w.card("ada", "claimed")
    cards.merge_cards(w.conn, a, b, "the same", 1)
    cards.undo(w.conn, history(w, b)[-1]["id"], 1)
    assert level(w, b) == "claimed"


def test_cnf_r7_an_undo_takes_the_words_of_the_same_step_back_too(w):
    """One snapshot for one decision, from before both of its changes."""
    a = w.card("ada", "claimed")
    n = len(history(w, a))
    w.k += 1
    new = {**json.loads(w.conn.execute("SELECT new_card_json FROM dedup_decisions").fetchone()[0]), "aliases": ["fast gaps"], "evidence_level": "audited"}
    new["claim"], new["citation"] = new["claim"].replace("1 days", "9 days"), {**new["citation"], "content_id": w.text()}
    assert cards.commit_decisions(w.conn, [{"new_card": new, "candidate_ids": [a], "decision": "same", "target_card_id": a, "rationale": "read it"}], 1)[0]["status"] == "committed"
    assert level(w, a) == "audited" and "fast gaps" in cards.card_row(w.conn, a)["aliases"] and len(history(w, a)) == n + 1
    cards.undo(w.conn, history(w, a)[-1]["id"], 1)
    assert level(w, a) == "claimed" and "fast gaps" not in cards.card_row(w.conn, a)["aliases"]


def test_cnf_r7_an_old_decision_file_names_the_level_too(w):
    a = w.card("ada", "claimed")
    w._decide("refines", a, "ben", "backtested", None, updates={"evidence_level_upgrade": "backtested"})
    assert level(w, a) == "backtested"
    w._decide("refines", a, "cleo", "backtested", None, updates={"evidence_level_upgrade": "backtested", "notes_append": "tested again"})
    assert level(w, a) == "backtested" and cards.card_row(w.conn, a)["notes"] == "tested again"
    w._decide("refines", a, "dora", "claimed", None, updates={"evidence_level_upgrade": "audited"})  # a claim of the agent, as before
    assert level(w, a) == "audited"
    with pytest.raises(AssertionError, match="can only be raised|update rejected"):
        w._decide("refines", a, "ed", "claimed", None, updates={"evidence_level_upgrade": "claimed"})
    with pytest.raises(CliError, match="update rejected"):
        cards.update_card(w.conn, a, {"evidence_level_upgrade": "audited"}, "nothing to do", 1)


def test_cnf_r7_the_audit_counts_cards_that_stand_too_low(w):
    a, b, c = w.card("ada", "claimed"), w.card("ben", "claimed"), w.card("cleo", "backtested")
    w.quote(a, "ben", level="backtested")
    cards.merge_cards(w.conn, c, b, "the same", 1)
    w.quote(w.card("dora", "claimed"), "ed", against=True, level="audited")
    got = audit.run(w.conn)
    assert got["cards"]["evidence_too_low"] == 0 and got["cards"]["evidence_too_low_ids"] == [] and not any("evidence_level_upgrade" in t for t in got["todo"])
    w.conn.execute("UPDATE knowledge_cards SET evidence_level = 'claimed' WHERE id IN (?, ?)", (a, b))  # as an older version left them
    got = audit.run(w.conn)
    assert (got["cards"]["evidence_too_low"], got["cards"]["evidence_too_low_ids"]) == (2, [a, b])
    assert any(t.startswith("2 active cards") and "fsh card update" in t and "evidence_level_upgrade" in t for t in got["todo"])
    assert level(w, a) == level(w, b) == "claimed", "it counts and changes nothing"
    cards.update_card(w.conn, a, {"evidence_level_upgrade": "backtested"}, "its quote shows the test", 1)
    assert audit.run(w.conn)["cards"]["evidence_too_low_ids"] == [b]


STEP = st.one_of(
    st.tuples(st.just("decide"), st.sampled_from(("same", "same", "refines", "disputes")), st.integers(0, 3), st.sampled_from(LEVELS), st.sampled_from((None, 1, 2, 3))),
    st.tuples(st.just("level"), st.integers(0, 30), st.sampled_from(LEVELS)),
    st.tuples(st.just("stance"), st.integers(0, 30), st.sampled_from(("supports", "refines", "disputes"))),
    st.tuples(st.just("live"), st.integers(0, 30), st.booleans()),
    st.tuples(st.just("merge"), st.integers(0, 3), st.integers(0, 3)), st.tuples(st.just("merge"), st.integers(0, 3), st.integers(0, 3)),
    st.tuples(st.just("undo"), st.integers(0, 30)), st.tuples(st.just("retire"), st.integers(0, 3)))


def strongest(quotes: list[Any], stored: dict[int, Any], card: int) -> int:
    """The second calculation: by hand, over all rows, with the cards that were merged into this one."""
    family, grew = {card}, True
    while grew:
        more = {i for i, c in stored.items() if c["merged_into"] in family} | family
        family, grew = more, more != family
    said = [LEVELS.index(q["evidence_level"]) for q in quotes if q["card_id"] in family and q["withdrawn_at"] is None and q["stance"] in ("supports", "refines")]
    return max([*said, *(LEVELS.index(stored[i]["evidence_level"]) for i in family)])


def test_cnf_r7_any_history(monkeypatch):
    """After each step every card shows exactly the level that the second calculation gives: raised where the rule says so, back after an undo, else as it was."""

    @every(st.tuples(st.lists(STEP, min_size=3, max_size=16)), at_once=1)
    def play(steps):
        with monkeypatch.context() as m:
            w = World(m)
            places = {n: w.text() for n in (1, 2, 3)}  # some places are said more than once, by two cards too
            ids = [w.card("ada", "claimed", cid=places[1]), w.card("ben", "anecdotal", cid=places[1]), w.card("cleo", "backtested"), w.card("dora", "claimed", cid=places[2])]

            def rows() -> tuple[dict[int, Any], list[Any]]:
                return {r["id"]: dict(r) for r in w.conn.execute("SELECT id, evidence_level, merged_into FROM knowledge_cards")}, [dict(r) for r in w.conn.execute("SELECT * FROM card_citations")]

            for what, *args in steps:
                before, quotes = rows()
                old = w.conn.execute("SELECT id, card_id, snapshot_json FROM card_history ORDER BY id").fetchall()
                want, raises, done = {i: LEVELS.index(c["evidence_level"]) for i, c in before.items()}, None, True
                try:
                    if what == "decide":
                        kind, card, said, place = args
                        got = _try(w, kind, ids[card], said, places.get(place))
                        done, raises = got == "committed", ids[card] if kind != "disputes" else None
                    elif what in ("level", "stance", "live"):
                        q = quotes[args[0] % len(quotes)]
                        got = w.change(q["id"], **{what: args[1]})
                        done, raises = got["status"] == "changed", q["card_id"]
                    elif what == "merge":
                        cards.merge_cards(w.conn, ids[args[0]], ids[args[1]], "the same", 1)
                        raises = ids[args[0]]
                    elif what == "retire":
                        cards.retire_card(w.conn, ids[args[0]], "old", 1)
                    elif old:
                        h = old[args[0] % len(old)]
                        cards.undo(w.conn, h["id"], 1)
                        want[h["card_id"]] = LEVELS.index(json.loads(h["snapshot_json"])["evidence_level"])
                except CliError as e:
                    assert e.code in ("CONFLICT", "VALIDATION_ERROR"), e
                    done = False
                after, quotes = rows()
                while done and raises is not None:  # the card, and whatever it was merged into
                    want[raises] = max(want[raises], strongest(quotes, {i: {**c, "evidence_level": LEVELS[want[i]]} for i, c in after.items()}, raises))
                    raises = after[raises]["merged_into"]
                assert {i: LEVELS.index(c["evidence_level"]) for i, c in after.items()} == want, f"CNF-R7 after {what} {args}"
                low = {i for i, c in after.items() if strongest(quotes, after, i) > LEVELS.index(c["evidence_level"])}
                assert set(cards.too_low(w.conn, list(after))) == low
            w.close()

    play()


def _try(w: World, kind: str, card: int, said: str, cid: str | None) -> str:
    from tests.conftest import make_card
    w.k += 1
    new = make_card(subject=f"gaps close fast, case {w.k}", claim=f"IF breakout position AND {w.k} days since entry THEN EXIT_PARTIAL 1/4 of position", evidence_level=said,
                    citation={"content_id": cid or w.text(), "segment_seq": 0, "quote": "Gaps close fast in calm markets", "speaker": {"person_id": None, "handle": None, "role": "unknown", "confidence": 0.9}})
    return cards.commit_decisions(w.conn, [{"new_card": new, "candidate_ids": [card], "decision": kind, "target_card_id": card, "rationale": "read it"}], 1)[0]["status"]
