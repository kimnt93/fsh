"""Support and contradictions on the real tables: CNF-R4 to CNF-R6 of `logic.json`, and the examples of CNF-R1 to CNF-R3 through the commands' functions.
The function itself is tested in `tests/unit/test_support.py`. Every person and text here is invented."""

from __future__ import annotations

import json
import random
import shutil
import subprocess
import sys
from datetime import date, timedelta
from typing import Any

import pytest
from hypothesis import strategies as st

from fsh.core import audit, cards, contradictions, forget, migrations, person_merge, persons, runs, search, support
from fsh.core.db import connect
from fsh.core.output import CliError
from logic.every import every
from tests.conftest import clean_env, make_card, old_database
from tests.integration import old_answers, terminal
from tests.integration.support_world import PEOPLE, SAID, World, ready

STATES = contradictions.STATES
LEVELS = tuple(cards.EVIDENCE_ORDER)


@pytest.fixture
def w(monkeypatch):
    world = World(monkeypatch)
    yield world
    world.close()


def refused(call: Any, *args: Any, code: str = "CONFLICT", **kw: Any) -> CliError:
    with pytest.raises(CliError) as e:
        call(*args, **kw)
    assert e.value.code == code, e.value
    return e.value


# --- CNF-R1 to R3 through the store ---------------------------------------------------------------------------------------

def test_cnf_r1_r2_r3_the_examples_of_the_plan_in_the_store(w):
    a = w.card("ada")
    assert w.support(a) == {"value": 66, "for": 10, "against": 0, "people_for": 1, "people_against": 0}
    for _ in range(4):
        w.quote(a, "ada")
    assert w.value(a) == 66  # five shows, one person
    w.quote(a, "ben")
    assert w.value(a) == 75
    b = w.card("ada")
    w.quote(b, "ben", against=True)
    assert w.value(b) == 50
    w.wait(1)
    w.quote(b, "ada", against=True)
    assert w.support(b) == {"value": 25, "for": 0, "against": 20, "people_for": 0, "people_against": 2}  # for before, against now: against
    tested = w.card("ada", "backtested")
    assert w.value(tested) == 75 and w.value(w.card("ada", "audited")) == 80 and w.value(w.card("ada", "anecdotal")) == 60


def test_cnf_r1_the_level_of_the_quote_weighs_not_that_of_the_card(w):
    a = w.card("ada", "audited")
    w.quote(a, "ben", level="anecdotal")
    assert w.support(a)["for"] == 35


def test_cnf_r3_five_without_a_person_are_one(w):
    a = w.card(None)
    for _ in range(4):
        w.quote(a, None)
    assert w.support(a) == {"value": 66, "for": 10, "against": 0, "people_for": 1, "people_against": 0}


def test_cnf_r3_a_link_that_waits_counts_with_the_unnamed_until_it_is_settled(w):
    a = w.card("ada")
    w.wait(1)
    w.quote(a, "ben")
    w.quote(a, None)
    assert w.support(a)["people_for"] == 3
    w.wait(1)
    w.conn.execute("UPDATE person_appearances SET match_status = 'needs_review' WHERE person_id = 'ben'")
    assert w.support(a)["people_for"] == 2 and w.support(a, "2026-01-02")["people_for"] == 3
    w.wait(1)
    w.conn.execute("UPDATE person_appearances SET match_status = 'confirmed' WHERE person_id = 'ben'")
    assert [w.support(a, f"2026-01-0{d}")["people_for"] for d in (1, 2, 3, 4)] == [1, 3, 2, 3]
    w.in_order()


def test_cnf_r3_a_claimed_speaker_counts_when_the_text_or_its_source_is_settled_for_them(w):
    """`card commit` with the role `unknown` names a person and makes no link of the text to them; `person appearance` can lose its row; an old database has such quotes, too."""
    a, cid = w.card("ada"), w.text()
    speaker = {"person_id": "ben", "handle": None, "role": "unknown", "confidence": 0.9}
    new = make_card(subject="gaps close fast, again", claim="IF breakout position AND 99 days since entry THEN EXIT_PARTIAL 1/4 of position", evidence_level="claimed", citation={"content_id": cid, "segment_seq": 0, "quote": SAID, "speaker": speaker})
    assert cards.commit_decisions(w.conn, [{"new_card": new, "candidate_ids": [a], "decision": "same", "rationale": "read it", "target_card_id": a}], 1)[0]["status"] == "committed"
    who = lambda: [q.person for q in support.known(support.histories(w.conn, [a])[a][0], support.day_number(w.today()))]  # noqa: E731
    assert who() == ["ada", None] and w.conn.execute("SELECT person_id FROM card_citations WHERE id = 2").fetchone()[0] == "ben"
    w.conn.execute("INSERT INTO sources (id, platform, kind) VALUES ('web:site', 'web', 'site')")
    w.conn.execute("UPDATE contents SET source_id = 'web:site' WHERE id = ?", (cid,))
    w.conn.execute("INSERT INTO person_appearances (person_id, source_id, role, match_status) VALUES ('ben', 'web:site', 'owner', 'needs_review')")
    assert who() == ["ada", None]
    w.conn.execute("UPDATE person_appearances SET match_status = 'confirmed' WHERE source_id = 'web:site'")
    assert who() == ["ada", "ben"], "their own channel"
    w.conn.execute("INSERT INTO person_appearances (person_id, content_id, role, match_status) VALUES ('ben', ?, 'guest', 'needs_review')", (cid,))
    assert who() == ["ada", None], "a question about this very text goes first"
    w.conn.execute("DELETE FROM person_appearances WHERE content_id = ?", (cid,))
    assert who() == ["ada", "ben"]
    w.conn.execute("UPDATE contents SET source_id = NULL WHERE id = ?", (cid,))
    assert who() == ["ada", None]
    w.in_order()


def test_cnf_r3_who_a_quote_counts_for_after_any_history_of_its_links(monkeypatch):
    people, texts = st.sampled_from(("ada", "ben", "cleo")), st.integers(1, 3)
    step = st.one_of(st.tuples(st.just("text"), people, texts, st.sampled_from(("guest", "host")), st.sampled_from(("confirmed", "needs_review", "rejected"))), st.tuples(st.just("source"), people, st.integers(1, 2), st.sampled_from(("confirmed", "needs_review"))),
                     st.tuples(st.just("move"), texts, st.sampled_from((None, 1, 2))), st.tuples(st.just("away"), st.integers(1, 12)), st.tuples(st.just("quote"), people, texts))

    @every(st.tuples(st.lists(step, min_size=3, max_size=15)), at_once=1)
    def check(steps):
        with monkeypatch.context() as m:
            w = World(m)
            c = w.conn
            a = w.card(None)
            cids = [w.text() for _ in range(3)]
            c.executemany("INSERT INTO sources (id, platform, kind) VALUES (?, 'web', 'site')", [("web:1",), ("web:2",)])
            for what, *args in steps:
                if what == "quote":
                    c.execute("INSERT INTO card_citations (card_id, content_id, segment_seq, person_id, quote) VALUES (?, ?, (SELECT COALESCE(MAX(segment_seq), 0) + 1 FROM card_citations), ?, 'q')", (a, cids[args[1] - 1], args[0]))
                elif what == "move":
                    c.execute("UPDATE contents SET source_id = ? WHERE id = ?", (args[1] and f"web:{args[1]}", cids[args[0] - 1]))
                elif what == "away":
                    c.execute("DELETE FROM person_appearances WHERE id = ?", (args[0],))
                else:
                    of = (args[0], cids[args[1] - 1], None, args[2]) if what == "text" else (args[0], None, f"web:{args[1]}", "owner")
                    if not c.execute("UPDATE person_appearances SET match_status = ? WHERE person_id = ? AND content_id IS ? AND source_id IS ? AND role = ?", (args[-1], *of)).rowcount:
                        c.execute("INSERT INTO person_appearances (person_id, content_id, source_id, role, match_status) VALUES (?, ?, ?, ?, ?)", (*of, args[-1]))
                links = c.execute("SELECT person_id, content_id, source_id, match_status FROM person_appearances").fetchall()
                where = dict(c.execute("SELECT id, source_id FROM contents").fetchall())
                for q in c.execute("SELECT id, person_id, content_id FROM card_citations").fetchall():
                    here = [x["match_status"] for x in links if x["person_id"] == q["person_id"] and x["content_id"] == q["content_id"]]
                    there = [x["match_status"] for x in links if x["person_id"] == q["person_id"] and x["content_id"] is None and x["source_id"] == where[q["content_id"]]]
                    want = q["person_id"] if "confirmed" in (here or there) else None
                    states = [r[0] for r in c.execute("SELECT person_id FROM quote_states WHERE citation_id = ? ORDER BY id", (q["id"],))]
                    assert states[-1] == want and all(x != y for x, y in zip(states, states[1:])), (q["id"], states, want)
            w.close()

    check()


def test_cnf_r3_a_merged_person_counts_as_the_one_they_lead_to_and_apart_after_the_undo(w):
    a = w.card("ada")
    w.wait(1)
    w.quote(a, "ben", against=True)
    before = w.support(a)
    assert before["value"] == 50
    w.wait(1)
    done = person_merge.merge(w.conn, "ben", "ada", None, "owner")
    assert w.support(a) == {"value": 33, "for": 0, "against": 10, "people_for": 0, "people_against": 1} == w.support(a, "2026-01-02")  # one person who changed sides
    person_merge.merge(w.conn, "ada", "cleo", None, "owner")
    w.quote(a, "cleo")
    assert w.support(a)["people_for"] == 1 and w.support(a)["people_against"] == 0
    person_merge.undo(w.conn, 2, None, "owner")
    person_merge.undo(w.conn, done["merge_id"], None, "owner")
    assert w.support(a, "2026-01-02") == before
    w.in_order()


# --- CNF-R4 ----------------------------------------------------------------------------------------------------------------

def test_cnf_r4_the_last_quote_is_taken_back_and_comes_back(w):
    a = w.card("ada")
    second = w.quote(a, "ben")
    assert "card" not in w.change(1, live=False) and w.value(a) == 66
    w.wait(1)
    got = w.change(second, live=False)
    assert got["card"] == "suspended" and got["support"]["value"] is None and w.value(a) is None, "CNF-R4: 50 is no answer for a card that nobody backs"
    assert w.status(a) == "retired" and w.value(a, "2026-01-01") == 66
    assert cards.search_cards(w.conn, text="gaps close fast")["results"] == [] and search.search(w.conn, "gaps close fast", types=["cards"])["results"] == [] and cards.list_cards(w.conn) == []
    assert audit.run(w.conn)["cards"]["suspended"] == 1
    w.in_order()
    assert w.change(1, live=True)["card"] == "active again" and w.value(a) == 66 and len(cards.search_cards(w.conn, text="gaps close fast")["results"]) == 1
    w.in_order()


def test_cnf_r4_a_new_quote_does_not_come_past_the_suspension(w):
    """The same claim again is a card of its own: a suspended card is no target."""
    a = w.card("ada")
    w.change(1, live=False)
    with pytest.raises(AssertionError, match="not active"):
        w.quote(a, "ben")
    b = w.card("ben")
    assert w.value(b) == 66 and w.value(a) is None


def test_cnf_r4_what_was_retired_by_hand_stays_so(w):
    a = w.card("ada")
    w.change(1, live=False)
    w.change(1, live=True)
    cards.retire_card(w.conn, a, "too old", 1)
    w.change(1, live=False)
    assert "card" not in w.change(1, live=True) and w.status(a) == "retired"
    w.in_order()


def test_cnf_r4_a_card_that_only_somebody_rejects_has_a_value(w):
    a = w.card("ada")
    w.quote(a, "ben", against=True)
    w.change(1, live=False)
    assert (w.status(a), w.value(a)) == ("active", 33)


def test_cnf_r4_forget_takes_the_last_quote_and_what_is_left_can_come_back(monkeypatch, tmp_path):
    w = World(monkeypatch, tmp_path / "home" / "knowledge.db")
    conn = w.conn
    keeps, loses = w.card("ada"), w.card("ben")
    text = conn.execute("SELECT content_id FROM card_citations WHERE card_id = ?", (keeps,)).fetchone()[0]
    other = w.quote(keeps, "cleo")
    w.change(other, live=False)
    assert w.value(keeps) == 66
    forget.forget(conn, forget.Item("content", text))
    assert (w.status(keeps), w.value(keeps)) == ("retired", None) and w.value(loses) == 66
    w.in_order()
    assert w.change(other, live=True)["card"] == "active again" and w.value(keeps) == 66
    forget.forget(conn, forget.Item("content", conn.execute("SELECT content_id FROM card_citations WHERE id = ?", (other,)).fetchone()[0]))
    assert w.value(keeps) is None
    w.in_order()
    w.close()


def test_cnf_r3_what_was_written_while_two_were_one_names_the_first_again_after_the_undo(w):
    a = w.card("ada")
    ben = w.quote(a, "ben")

    def who(day=None):
        quotes, _ = support.histories(w.conn, [a])[a]
        return sorted(q.person for q in support.known(quotes, support.day_number(day or w.today())))
    assert who() == ["ada", "ben"]
    first = person_merge.merge(w.conn, "ada", "cleo", 1, "owner")["merge_id"]
    w.wait(1)
    w.change(1, live=False)
    second = person_merge.merge(w.conn, "cleo", "dora", 1, "owner")["merge_id"]
    w.wait(1)
    w.change(1, live=True)
    w.change(ben, level="anecdotal")
    w.change(ben, level="claimed")
    assert who() == ["ben", "dora"]
    person_merge.undo(w.conn, second, 1, "owner")
    assert who() == ["ben", "cleo"]
    person_merge.undo(w.conn, first, 1, "owner")
    assert who() == ["ada", "ben"] and {r[0] for r in w.conn.execute("SELECT person_id FROM quote_states WHERE citation_id = 1")} == {"ada"}
    assert who("2026-01-01") == ["ada", "ben"] and who("2026-01-02") == ["ben"]


def test_cnf_r4_an_undo_that_finds_no_quote_any_more(w):
    a, b = w.card("ada"), w.card("ben")
    cards.merge_cards(w.conn, a, b, "the same", 1)
    w.change(1, live=False)
    cards.undo(w.conn, w.conn.execute("SELECT id FROM card_history WHERE card_id = ? ORDER BY id", (a,)).fetchone()[0], 1)
    assert (w.status(a), w.value(a), w.status(b), w.value(b)) == ("retired", None, "active", 66)
    w.in_order()
    w.change(1, live=True)
    assert (w.status(a), w.value(a)) == ("active", 66)


# --- CNF-R5 ----------------------------------------------------------------------------------------------------------------

def test_cnf_r5_the_first_of_march(w):
    w.wait(59)
    a = w.card("ada")
    assert w.today() == "2026-03-01" and w.value(a) == 66
    w.wait(40)
    w.quote(a, "ben", published="2026-02-01")  # said before the first of March, but the store did not know it then
    assert (w.value(a), w.value(a, "2026-03-01"), w.value(a, "2026-02-28")) == (75, 66, None), "CNF-R5"


def test_cnf_r5_every_change_has_its_day(w):
    a, b = w.card("ada"), w.card("ben", "backtested")
    seen = {}

    def day_over(**want: Any) -> None:
        seen[w.today()] = {a: w.support(a), b: w.support(b)}
        assert {k: seen[w.today()][{"a": a, "b": b}[k]]["value"] for k in want} == want
        w.wait(1)
        assert {d: {a: w.support(a, d), b: w.support(b, d)} for d in seen} == seen, "CNF-R5: a past day has another answer now"

    day_over(a=66, b=75)
    w.change(1, level="audited")
    day_over(a=80)
    w.change(1, level="anecdotal")
    day_over(a=60)
    w.change(1, stance="disputes")
    day_over(a=40)
    w.change(1, stance="supports", level="claimed")
    x = w.contradict(a, b)
    day_over(a=40, b=60)
    w.decide(x, "explained", "in calm markets", "on news")
    day_over(a=66, b=75)
    w.decide(x, "open")
    day_over(a=40, b=60)
    w.change(2, live=False)
    day_over(a=66, b=None)  # the other card has lost its supporter
    w.change(2, live=True)
    day_over(a=40, b=60)
    w.conn.execute("UPDATE knowledge_cards SET kind = 'observation' WHERE id = ?", (a,))
    w.wait(100)
    day_over(a=33, b=66)  # its own quote weighs half by now, on both sides
    w.conn.execute("INSERT INTO person_appearances (person_id, content_id, role, match_status, evidence) VALUES ('ben', 'web:text-1', 'author', 'confirmed', 'the byline')")
    cards.attribute_citation(w.conn, 1, "ben", "author", 0.9, 1)
    day_over(a=25, b=75)  # both are Ben's now; of one day the later one counts, and that is the one for the other card
    w.decide(x, "withdrawn")
    day_over(a=60, b=75)
    w.in_order()


def test_cnf_r5_twenty_questions_about_a_past_day_before_and_after_a_hundred_later_quotes(w):
    rng = random.Random(7)
    ids = [w.card(rng.choice(PEOPLE), rng.choice(LEVELS)) for _ in range(10)]
    for _ in range(40):
        w.wait(rng.randint(0, 5))
        w.quote(rng.choice(ids), rng.choice((None, *PEOPLE)), rng.random() < 0.3, rng.choice(LEVELS), rng.choice((None, "2024", "2025-11", w.today())))
    first = w.contradict(ids[0], ids[1])
    w.contradict(ids[2], ids[3])
    w.wait(3)
    day, middle = w.today(), str(w.day - timedelta(days=30))
    asked = [(c, d) for c in ids for d in (day, middle)]
    before = [w.support(c, d) for c, d in asked]
    assert len(asked) == 20 and len({json.dumps(b) for b in before}) > 8
    w.wait(1)
    for n in range(100):
        w.quote(rng.choice(ids), rng.choice((None, *PEOPLE)), rng.random() < 0.4, rng.choice(LEVELS), rng.choice((None, "2023", "2024-02", "2025-12-24T23:00:00-05:00", middle, w.today(), "2027-01-01")))
        if n % 10 == 3:
            w.wait(rng.randint(1, 9))
        if n % 9 == 4:
            w.change(rng.randint(1, 50), **rng.choice(({"live": False}, {"stance": "disputes"}, {"level": "audited"}, {"level": "anecdotal"})))
        if n == 30:
            w.decide(first, "explained", "in calm markets", "on news")
        if n == 50:
            w.contradict(ids[4], ids[5])
        if n == 60:
            w.decide(first, "open")
        if n == 70:
            cards.retire_card(w.conn, ids[6], "old", 1)
            ids.remove(ids[6])
    w.in_order()
    assert [w.support(c, d) for c, d in asked] == before, "CNF-R5: a past day has another answer after 100 later quotes"
    assert [w.support(c) for c, d in asked if d == day] != [b for b, (_, d) in zip(before, asked) if d == day]


STEP = st.one_of(
    st.tuples(st.just("wait"), st.integers(1, 200)), st.tuples(st.just("wait"), st.just(1)),
    st.tuples(st.just("quote"), st.integers(0, 2), st.sampled_from((None, "ada", "ben", "cleo")), st.booleans(), st.sampled_from(LEVELS), st.sampled_from((None, "2024", "2025-10", "2025-12-30"))),
    st.tuples(st.just("live"), st.integers(0, 30), st.booleans()), st.tuples(st.just("live"), st.integers(0, 30), st.booleans()),
    st.tuples(st.just("level"), st.integers(0, 30), st.sampled_from(LEVELS)), st.tuples(st.just("stance"), st.integers(0, 30), st.sampled_from(cards.STANCES)),
    st.tuples(st.just("contradict"), st.integers(0, 2), st.integers(0, 2)), st.tuples(st.just("decide"), st.integers(1, 3), st.sampled_from(STATES)),
    st.tuples(st.just("retire"), st.integers(0, 2)), st.tuples(st.just("undo"), st.integers(1, 20)), st.tuples(st.just("link"), st.sampled_from(("ada", "ben", "cleo")), st.sampled_from(("confirmed", "needs_review", "rejected"))))


def test_cnf_r4_r5_r6_any_history(monkeypatch):
    """After every step an active card has a live quote, each contradiction has moved along the arrows, and no day that is over has another answer."""

    @every(st.tuples(st.lists(STEP, min_size=4, max_size=25)), at_once=1)
    def play(steps):
        with monkeypatch.context() as m:
            w = World(m)
            ids = [w.card("ada"), w.card("ben", "backtested"), w.card("cleo")]
            seen: dict[str, Any] = {}
            for what, *args in steps:
                quotes = w.conn.execute("SELECT COUNT(*) FROM card_citations").fetchone()[0]
                if what == "wait":
                    seen[w.today()] = [w.support(c) for c in ids]
                    w.wait(args[0])
                try:
                    if what == "quote" and w.status(ids[args[0]]) == "active":
                        w.quote(ids[args[0]], *args[1:])
                    elif what in ("live", "level", "stance"):
                        w.change(args[0] % quotes + 1, **{what: args[1]})
                    elif what == "contradict":
                        w.contradict(ids[args[0]], ids[args[1]])
                    elif what == "decide":
                        w.decide(args[0], args[1], *(("in calm markets", "on news") if args[1] == "explained" else ()))
                    elif what == "retire":
                        cards.retire_card(w.conn, ids[args[0]], "old", 1)
                    elif what == "undo":
                        cards.undo(w.conn, args[0], 1)
                    elif what == "link":
                        w.conn.execute("UPDATE person_appearances SET match_status = ? WHERE person_id = ?", (args[1], args[0]))
                except CliError as e:
                    assert e.code in ("CONFLICT", "NOT_FOUND", "VALIDATION_ERROR"), e
                w.in_order()
                assert {d: [w.support(c, d) for c in ids] for d in seen} == seen, "CNF-R5: a past day has another answer"
            for (n,) in w.conn.execute("SELECT id FROM contradictions").fetchall():
                states = [r[0] for r in w.conn.execute("SELECT state FROM contradiction_moves WHERE contradiction_id = ? ORDER BY id", (n,))]
                assert states[0] == "open" and set(zip(states, states[1:])) <= {("open", "explained"), ("open", "withdrawn"), ("explained", "open"), ("withdrawn", "open")}, "CNF-R6"
            w.close()

    play()


def test_cnf_r5_a_merge_of_cards_may_change_a_past_day_and_its_undo_gives_it_back(w):
    a, b = w.card("ada"), w.card("ben")
    w.wait(5)
    cards.merge_cards(w.conn, a, b, "the same", 1)
    assert w.value(b, "2026-01-01") == 75 and w.value(a) is None
    cards.undo(w.conn, w.conn.execute("SELECT id FROM card_history WHERE card_id = ? ORDER BY id", (a,)).fetchone()[0], 1)
    assert [w.value(c, d) for c in (a, b) for d in ("2026-01-01", None)] == [66] * 4
    w.in_order()


def test_cnf_r5_a_clock_that_was_set_back_changes_no_day_that_is_over(w):
    a = w.card("ada")
    x = w.contradict(a, w.card("ben"))
    w.wait(20)
    w.change(1, level="audited")
    w.decide(x, "explained", "in calm markets", "on news")
    before = {d: w.support(a, d) for d in ("2026-01-05", "2026-01-15")}
    w.wait(-15)
    w.change(1, live=False)
    w.decide(x, "open")
    w.decide(x, "withdrawn")
    w.wait(20)
    assert {d: w.support(a, d) for d in before} == before and w.value(a) is None
    w.in_order()


# --- the day of a quote ------------------------------------------------------------------------------------------------------

DAYS = [(None, "2026-01-01"), ("", "2026-01-01"), ("last week", "2026-01-01"), ("2025-06-15", "2025-06-15"), ("2025-06-15T08:00:00Z", "2025-06-15"), ("2025-06-15 08:00:00", "2025-06-15"), ("2025-06-15T23:30:00-05:00", "2025-06-16"),
        ("2025-06-15T01:00:00+09:00", "2025-06-14"), ("2025-06", "2025-06-30"), ("2024-02", "2024-02-29"), ("2025", "2025-12-31"), ("2026", "2026-01-01"), ("2026-01", "2026-01-01"), ("2026-01-02", "2026-01-01"), ("2031-05-05T00:00:00Z", "2026-01-01"),
        ("0001-01-01T00:00:00Z", "2026-01-01"), ("2025-13-45", "2026-01-01"), ("2025-13", "2026-01-01"), ("1996-04-30", "1996-04-30"), ("2025-06-15T25:99", "2025-06-15")]


@pytest.mark.parametrize(("published", "want"), DAYS)
def test_the_day_on_which_a_quote_can_have_been_said_at_the_latest(w, published, want):
    cid = w.text(published)
    assert cards.said_on(w.conn, cid, w.now()) == want
    a = w.card("ada", cid=cid)
    row = w.conn.execute("SELECT c.said_on, s.said_on FROM card_citations c JOIN quote_states s ON s.citation_id = c.id").fetchone()
    assert tuple(row) == (want, want) and w.value(a) is not None
    w.conn.execute("UPDATE contents SET published_at = '2020-01-01'")  # corrected later: the quote keeps its day, and so do the answers
    assert w.conn.execute("SELECT said_on FROM card_citations").fetchone()[0] == want


# --- migration 013 -----------------------------------------------------------------------------------------------------------

NEW = {"quote_states", "contradictions", "contradiction_moves", "card_backing"}


def before_013(path: Any) -> tuple[Any, Any]:
    conn = connect(old_database(path / "knowledge.db"))
    folder = path / "migrations"
    shutil.copytree(terminal.ROOT / "migrations", folder, ignore=shutil.ignore_patterns("013*", "__pycache__"))
    return conn, folder


def test_migration_013_keeps_every_row_and_knows_the_days(tmp_path):
    conn, folder = before_013(tmp_path)
    (folder / "012_merge_and_forget.sql").unlink()
    migrations.migrate(conn, folder)  # at 011, with a review in it
    run = runs.start_run(conn, "test", "g", "manual", "none")
    persons.upsert(conn, {"id": "ada-example", "canonical_name": "Ada Example"}, run)
    conn.executemany("INSERT INTO contents (id, platform, content_type, title, published_at) VALUES (?, 'web', 'article', 't', ?)", [(f"web:{i}", p) for i, (p, _) in enumerate(DAYS)])
    asked = persons.match(conn, run, given=[{"content_id": "web:0", "role": "guest", "name": "Ada Example"}])[0]
    persons.decide(conn, asked["review_id"], "not-same", "another employer", person="ada-example", by="owner", run_id=run)
    card = "INSERT INTO knowledge_cards (id, card_version, kind, domain, category, subject, claim, terms_json, evidence_level, transformer_version, produced_by) VALUES (?, 1, 'rule', 'trading_strategy', 'trade_management', 's', 'c', '[\"gap\"]', ?, 't', 'p')"
    conn.executemany(card, [(11, "audited"), (12, "anecdotal"), (13, "claimed")])
    conn.executemany("INSERT INTO card_citations (card_id, content_id, segment_seq, quote, person_id, added_at) VALUES (11, ?, 0, 'q', 'ada-example', '2026-01-01T09:00:00Z')", [(f"web:{i}",) for i in range(len(DAYS))])
    conn.execute("INSERT INTO card_citations (card_id, content_id, segment_seq, quote, added_at) VALUES (12, 'web:0', 0, 'q', '2026-01-01T09:00:00Z')")
    conn.execute("INSERT INTO card_citations (card_id, content_id, segment_seq, quote, person_id, added_at) VALUES (13, 'web:1', 1, 'q', 'example-swing-trader', '2026-01-01T09:00:00Z')")
    conn.execute("INSERT INTO person_appearances (person_id, content_id, role, match_status, evidence) VALUES ('example-swing-trader', 'web:1', 'author', 'needs_review', 'perhaps')")
    conn.executemany("INSERT INTO person_appearances (person_id, content_id, role, match_status, evidence) VALUES ('ada-example', ?, 'guest', 'confirmed', 'the byline')", [(f"web:{i}",) for i in range(1, len(DAYS))])  # nobody has settled that they speak in web:0
    conn.executemany("INSERT INTO card_links (from_card, to_card, relation, rationale, created_at) VALUES (?, ?, 'contradicts', ?, ?)", [(12, 11, "the opposite", "2026-02-02T09:00:00Z"), (11, 12, None, "2026-02-01T09:00:00Z")])
    kept = ("card_citations", "dedup_decisions", "card_links", "knowledge_cards", "person_decisions", "person_reviews", "contents")
    rows = lambda: {t: [tuple(r) for r in conn.execute(f"SELECT {', '.join(cols[t])} FROM {t} ORDER BY rowid")] for t in kept}
    cols = {t: [r["name"] for r in conn.execute(f"PRAGMA table_info({t})")] for t in kept}
    numbers = lambda: {r[0]: r[1] for r in conn.execute("SELECT name, seq FROM sqlite_sequence")}
    names = lambda: {r[0] for r in conn.execute("SELECT name FROM sqlite_master")}
    before, seq, there = rows(), numbers(), names()

    # Reading what does not need it goes on; what does says what to run.
    assert persons.get(conn, "ada-example")["canonical_name"] == "Ada Example"
    shutil.copy(terminal.ROOT / "migrations" / "013_support.sql", folder)
    got = migrations.migrate(conn, folder)
    assert got["applied"] == ["013_support"] and len(got["backups"]) == 1
    assert rows() == before and {k: v for k, v in numbers().items() if k in seq} == seq and there <= names() and NEW <= names() - there
    assert not conn.execute("PRAGMA foreign_key_check").fetchall() and conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert [r[0] for r in conn.execute("SELECT said_on FROM card_citations WHERE card_id = 11 ORDER BY id")] == [want for _, want in DAYS], "the migration and `said_on` say the same day"
    assert dict(conn.execute("SELECT card_id, evidence_level FROM card_citations WHERE card_id > 10 GROUP BY card_id").fetchall()) == {11: "claimed", 12: "anecdotal", 13: "claimed"}  # a card is no proof of what its quotes say
    assert [tuple(r) for r in conn.execute("SELECT x.card_a, x.card_b, m.state, m.at FROM contradictions x JOIN contradiction_moves m ON m.contradiction_id = x.id")] == [(11, 12, "open", "2026-02-01T09:00:00Z")]
    last = lambda c: [tuple(r) for r in conn.execute("SELECT s.person_id, s.at, s.live FROM quote_states s JOIN card_citations c ON c.id = s.citation_id WHERE c.card_id = ?", (c,))]
    assert last(13) == [(None, "2026-01-01T09:00:00Z", 1)] and last(12) == [(None, "2026-01-01T09:00:00Z", 1)] and last(11) == [(None, "2026-01-01T09:00:00Z", 1)] + [("ada-example", "2026-01-01T09:00:00Z", 1)] * (len(DAYS) - 1)
    assert cards.get_card(conn, 11, as_of="2026-01-31")["support"]["value"] == 75 and cards.get_card(conn, 11, as_of="2026-02-01")["support"]["value"] == 57  # 20 (Ada, and somebody); from the first of the two links on somebody counts against it, with 5
    assert migrations.migrate(conn, folder)["applied"] == [] and rows() == before

    # 012 may come after it, too, and then the triggers find its tables.
    shutil.copy(terminal.ROOT / "migrations" / "012_merge_and_forget.sql", folder)
    assert migrations.migrate(conn, folder)["applied"] == ["012_merge_and_forget"]
    old = conn.execute("SELECT id FROM card_citations WHERE card_id = 11").fetchone()[0]
    assert cards.change_quote(conn, old, "it says so", run, level="anecdotal")["changes"] == {"evidence_level": "anecdotal"}
    assert "claimed" in refused(cards.change_quote, conn, old, "it says so", run, level="backtested", code="VALIDATION_ERROR").message
    conn.close()


def test_migration_013_on_an_empty_database_is_the_same_as_after_the_others(tmp_path):
    a, folder = before_013(tmp_path)
    migrations.migrate(a, folder)
    migrations.migrate(a)
    b = connect(tmp_path / "new.db")
    migrations.migrate(b)
    things = lambda c: {r[0]: r[1] for r in c.execute("SELECT name, sql FROM sqlite_master")}
    assert things(a) == things(b)
    a.close()
    b.close()


def test_a_database_without_migration_013_says_what_to_run(tmp_path):
    conn, folder = before_013(tmp_path)
    migrations.migrate(conn, folder)
    runs.start_run(conn, "test", "g", "manual", "none")
    conn.close()
    env = clean_env(HOME=str(tmp_path), FSH_HOME=str(tmp_path), FSH_NO_DAEMON="1")
    for argv, works in ((("card", "get", "1"), False), (("search", "breakout"), False), (("audit",), False), (("review", "list", "--type", "contradiction"), False), (("card", "quote", "1", "--withdraw", "--reason", "x y z", "--run", "1"), False),
                        (("stats",), True), (("person", "list"), True), (("review", "list"), True), (("run", "start", "--skill", "s", "--goal", "g"), True)):
        p = subprocess.run([sys.executable, "-c", "from fsh.cli import main; main()", *argv], capture_output=True, text=True, env={**env, "PYTHONPATH": f"{env['PYTHONPATH']}:{terminal.ROOT}"}, timeout=60)
        got = json.loads(p.stdout)
        assert got["ok"] is works, (argv, got)
        if not works:
            assert got["error"]["code"] == "CONFLICT" and "fsh kb migrate" in got["error"]["hint"], (argv, got)


# --- CNF-R6 ----------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("was", STATES)
@pytest.mark.parametrize("to", STATES)
def test_cnf_r6_all_nine_moves(w, was, to):
    a, b = w.card("ada"), w.card("ben")
    x = w.contradict(a, b)
    assert [w.value(c) for c in (a, b)] == [50, 50]
    if was != "open":
        w.decide(x, was, *(("in calm markets", "on news") if was == "explained" else ()))
    dump = lambda: {t: [tuple(r) for r in w.conn.execute(f"SELECT * FROM {t}")] for t in ("contradictions", "contradiction_moves", "card_links", "card_history", "knowledge_cards")}
    before = dump()
    allowed = (was, to) in {("open", "explained"), ("open", "withdrawn"), ("explained", "open"), ("withdrawn", "open")}
    when = ("at the open", "after lunch") if to == "explained" else ()
    if allowed:
        assert w.decide(x, to, *when)["state"] == to
        assert [w.value(c) for c in (a, b)] == [50, 50] if to == "open" else [66, 66], "only an open one lowers the support"
    else:
        refused(w.decide, x, to, *when)
        assert dump() == before, f"CNF-R6: {was} to {to} was refused and changed something"
    w.in_order()


def test_cnf_r6_an_explanation_stands_on_both_cards_and_goes_with_it(w):
    a, b = w.card("ada"), w.card("ben")
    x = w.contradict(b, a)
    old = [cards.get_card(w.conn, c)["conditions"] for c in (a, b)]
    for when in ((), ("in calm markets",), ("in calm markets", " In calm markets. "), ("", "on news")):
        refused(w.decide, x, "explained", *when, code="VALIDATION_ERROR")
    refused(w.decide, x, "withdrawn", "in calm markets", "on news", code="USAGE")
    refused(contradictions.decide, w.conn, x, "withdrawn", " ", 1, code="VALIDATION_ERROR")
    w.decide(x, "explained", old[0][0], "on news")  # card a says its condition already
    assert [cards.get_card(w.conn, c)["conditions"] for c in (a, b)] == [old[0], [*old[1], "on news"]]
    w.decide(x, "open")
    assert [cards.get_card(w.conn, c)["conditions"] for c in (a, b)] == old  # what the card had before stays
    refused(w.decide, x, "explained", old[0][0], old[1][1], code="VALIDATION_ERROR")
    w.decide(x, "explained", "in calm markets", "on news")
    assert cards.search_cards(w.conn, text="calm")["results"][0]["card"]["id"] == a
    assert w.conn.execute("SELECT COUNT(*) FROM card_history WHERE reason LIKE 'contradiction%'").fetchone()[0] == 4


def test_cnf_r6_what_the_owner_has_decided_only_the_owner_changes(w):
    x = w.contradict(w.card("ada"), w.card("ben"))
    w.decide(x, "withdrawn", by="owner")
    assert "user" in refused(w.decide, x, "open").message
    assert w.decide(x, "open", by="owner")["by"] == "owner"


def test_cnf_r6_the_same_pair_again_and_the_other_way_round(w):
    a, b = w.card("ada"), w.card("ben")
    x = w.contradict(a, b)
    assert cards.link_cards(w.conn, b, a, "contradicts", "again", 1)["status"] == "exists"
    cards.unlink_cards(w.conn, a, b, "contradicts", "a mistake", 1)
    assert [r["state"] for r in contradictions.between(w.conn, a, b)] == ["withdrawn"]
    assert f"contradiction {x}" in refused(cards.link_cards, w.conn, b, a, "contradicts", "again", 1).message
    new = w._decide("contradicts", None, "cleo", "claimed", None, candidate_ids=[a], links=[{"to_card": a, "relation": "contradicts", "rationale": "the opposite"}])
    assert w.support(a)["against"] == 10 and w.support(new["result_card"])["against"] == 10
    w.in_order()


def test_cnf_r6_cards_that_are_suspended_retired_or_merged(w):
    a, b, c = w.card("ada"), w.card("ben"), w.card("cleo")
    x = w.contradict(a, b)
    refused(cards.merge_cards, w.conn, a, b, "the same", 1)
    w.change(2, live=False)  # the other card is suspended: nobody stands against this one any more
    assert (w.value(a), w.value(b)) == (66, None)
    w.change(2, live=True)
    assert w.value(a) == 50
    assert "open contradiction" in cards.retire_card(w.conn, b, "too long", 1)["note"] and w.value(a) == 50  # Ben still says the opposite, however the card is kept
    cards.undo(w.conn, w.conn.execute("SELECT MAX(id) FROM card_history").fetchone()[0], 1)
    cards.merge_cards(w.conn, b, c, "the same", 1)  # the contradiction goes with it
    assert [(r["a"]["id"], r["b"]["id"]) for r in contradictions.listed(w.conn, "open", 9, 0, w.now())["contradictions"]] == [(a, c)] and w.support(a)["against"] == 20
    refused(cards.merge_cards, w.conn, a, c, "the same", 1)
    w.in_order()
    w.decide(x, "explained", "in calm markets", "on news")
    assert "on news" in cards.get_card(w.conn, c)["conditions"]
    w.decide(x, "open")
    w.decide(x, "withdrawn")
    cards.merge_cards(w.conn, a, c, "the same after all", 1)
    assert w.value(c) == 80
    w.in_order()


def test_cnf_r6_two_processes_decide_at_once(monkeypatch, tmp_path):
    db = tmp_path / "k.db"
    w = World(monkeypatch, db)
    c = w.conn
    ids = [w.card("ada") for _ in range(12)]
    pairs = [w.contradict(a, b) for a, b in zip(ids[::2], ids[1::2])]
    worker = ("import sys; from fsh.core import db, contradictions; from fsh.core.output import CliError; c = db.connect(sys.argv[1]); print('ready', flush=True)\n"
              "for line in sys.stdin:\n  when = ('in calm markets', 'on news') if sys.argv[2] == 'explained' else ()\n"
              "  try: print(contradictions.decide(c, int(line), sys.argv[2], 'read both', 1, 'agent', *when)['state'], flush=True)\n  except CliError as e: print(e.code, flush=True)")
    both = [subprocess.Popen([sys.executable, "-c", worker, str(db), state], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=clean_env()) for state in ("explained", "withdrawn")]
    try:
        assert [p.stdout.readline().strip() for p in both] == ["ready"] * 2
        for x in pairs * 3:
            for p in both:
                p.stdin.write(f"{x}\n")
                p.stdin.flush()
            said = [p.stdout.readline().strip() for p in both]
            assert sorted(said) in (["CONFLICT", "explained"], ["CONFLICT", "withdrawn"]), "CNF-R6: one decision, not two"
            assert [r["state"] for r in contradictions.between(c, *c.execute("SELECT card_a, card_b FROM contradictions WHERE id = ?", (x,)).fetchone())] == [s for s in said if s != "CONFLICT"]
            w.in_order()
            w.decide(x, "open")
    finally:
        for p in both:
            p.kill()
            p.wait()
        w.close()


def test_cnf_r6_the_owner_types_the_number(monkeypatch, tmp_path):
    w = World(monkeypatch, tmp_path / "knowledge.db")
    assert w.contradict(w.card("ada"), w.card("ben")) == 1
    line = ("review", "decide", "1", "--type", "contradiction", "--reason", "I have read both")
    agent = terminal.fsh(tmp_path, *line, "--as", "withdrawn", "--run", "1", stdin=False, stdout=False)
    assert agent["ok"] and agent["data"]["by"] == "agent", agent
    owner = terminal.fsh(tmp_path, *line, "--as", "open", types="1\n")
    assert owner["ok"] and owner["data"]["by"] == "owner", owner
    assert terminal.fsh(tmp_path, *line, "--as", "withdrawn", "--run", "1", stdin=False, stdout=False)["error"]["code"] == "CONFLICT"
    assert terminal.fsh(tmp_path, *line, "--as", "withdrawn", types="2\n")["ok"] is False
    assert [r["state"] for r in contradictions.between(w.conn, 1, 2)] == ["open"]
    w.close()


# --- 14 days --------------------------------------------------------------------------------------------------------------

def test_a_contradiction_that_is_open_for_14_days_becomes_a_gap_once(w):
    a, b = w.card("ada"), w.card("ben")
    x = w.contradict(a, b)
    gaps = lambda: [tuple(r) for r in w.conn.execute("SELECT query, status, verdict FROM knowledge_gaps ORDER BY id")]
    w.wait(13)
    assert contradictions.overdue(w.conn, 1) == 0 and gaps() == []
    w.wait(1)
    assert contradictions.overdue(w.conn, 1) == 1 and contradictions.overdue(w.conn, 1) == 0
    question = f"Cards {a} and {b} contradict each other: under which condition is each of them right?"
    assert gaps() == [(question, "open", "conflicting")] and contradictions.listed(w.conn, "open", 9, 0, w.now())["contradictions"][0]["gap"] == 1
    w.decide(x, "explained", "in calm markets", "on news")
    assert gaps() == [(question, "filled", "conflicting")]
    w.decide(x, "open")  # opened again: 14 days from now on
    w.wait(13)
    assert contradictions.overdue(w.conn, 1) == 0
    w.wait(1)
    cards.retire_card(w.conn, a, "old", 1)
    assert contradictions.overdue(w.conn, 1) == 0  # nobody finds this card, so nobody has to answer
    cards.undo(w.conn, w.conn.execute("SELECT MAX(id) FROM card_history").fetchone()[0], 1)
    assert contradictions.overdue(w.conn, 1) == 1 and [g[1] for g in gaps()] == ["filled", "open"]


def test_every_run_asks_for_what_is_overdue(tmp_path):
    conn = connect(tmp_path / "k.db")
    migrations.migrate(conn)
    ready(conn)
    conn.executemany("INSERT INTO knowledge_cards (id, card_version, kind, domain, category, subject, claim, terms_json, evidence_level, transformer_version, produced_by) VALUES (?, 1, 'rule', 'trading_strategy', 'trade_management', 's', 'c', '[\"gap\"]', 'claimed', 't', 'p')", [(1,), (2,)])
    conn.execute("INSERT INTO contradictions (card_a, card_b) VALUES (1, 2)")
    conn.execute("INSERT INTO contradiction_moves (contradiction_id, state, by, reason, at) VALUES (1, 'open', 'agent', 'r', ?)", (f"{date.today() - timedelta(days=15)}T00:00:00Z",))
    run = runs.start_run(conn, "test", "g", "manual", "none")
    runs.start_run(conn, "test", "g", "manual", "none")
    assert [tuple(r) for r in conn.execute("SELECT verdict, run_id FROM knowledge_gaps")] == [("conflicting", run)]
    conn.close()


# --- quotes and what is shown of them -------------------------------------------------------------------------------------------

def test_disputes_needs_no_claim_of_its_own_and_makes_no_card(w):
    a = w.card("ada")
    got = w._decide("disputes", a, "ben", "claimed", None)
    assert got["result_card"] == a and w.conn.execute("SELECT COUNT(*) FROM knowledge_cards").fetchone()[0] == 1
    assert cards.get_card(w.conn, a)["stats"] == {"citations": 1, "persons": 1, "contents": 1, "contradictions": 0}  # who backs it
    assert [r["id"] for r in cards.list_cards(w.conn, person="ben")] == [] and [r["id"] for r in cards.list_cards(w.conn, person="ada")] == [a]
    without = {"new_card": make_card(), "candidate_ids": [], "decision": "disputes", "rationale": "x"}
    assert cards.commit_decisions(w.conn, [without], 1)[0]["error"]["code"] == "VALIDATION_ERROR"


def test_the_same_place_cannot_stand_on_both_sides_or_come_back_unasked(w):
    a, cid = w.card("ada"), w.text()
    first = w.quote(a, "ada", cid=cid)
    with pytest.raises(AssertionError, match="already stands for"):
        w.quote(a, "ada", against=True, cid=cid)
    w.change(first, live=False)
    with pytest.raises(AssertionError, match="taken back"):
        w.quote(a, "ada", cid=cid)
    w.in_order()


def test_a_change_needs_a_reason_and_a_quote(w):
    w.card("ada")
    refused(cards.change_quote, w.conn, 1, " ", 1, False, code="VALIDATION_ERROR")
    refused(cards.change_quote, w.conn, 9, "not there", 1, False, code="NOT_FOUND")
    before = w.conn.total_changes
    assert w.change(1, live=True)["status"] == "unchanged" and w.change(1, level="claimed", stance="supports")["status"] == "unchanged"
    assert w.conn.total_changes == before


def test_why_shows_the_chain_of_every_quote(w):
    w.wait(9)
    a = w.card("ada", "backtested", "2025-12-31")
    w.quote(a, "ben", against=True)
    w.quote(a, None)
    w.wait(1)
    w.change(2, live=False)
    one, two, three = cards.get_card(w.conn, a, why=True, today=w.now())["why"]
    assert (one["quote"], one["day_said"], one["day_stored"][:10], one["day_read"][:10], one["link"], one["read_with"], one["logged_in_browser"]) == (SAID, "2025-12-31", "2026-01-10", "2026-01-10", "https://pages.example/1", "http", False)
    assert one["place"] == {"segment_seq": 0, "para": 1} and one["person"]["id"] == "ada" and one["run"]["skill"] == "test" and one["decision"]["decision"] == "new" and one["decision"]["rationale"] == "read it" and one["decision"]["transformer_version"]
    assert one["counts"] == {"side": "for", "person": "ada", "evidence_level": "backtested", "days_old": 11, "age_share": 100, "weight": 20}
    assert two["counts"] is None and two["taken_back"][:10] == "2026-01-11" and [c["live"] for c in two["changes"]] == [True, False]
    assert (one["person"]["link"], one["person"]["settled_by"], one["person"]["reason"]) == ("confirmed", "not recorded", "the byline"), "what somebody wrote as evidence is not called proof"
    assert "not settled" in three["counts"]["person"] and three["person"]["link"] is three["person"]["settled_by"] is None
    past = cards.get_card(w.conn, a, why=True, as_of="2026-01-10", today=w.now())["why"]
    assert past[1]["counts"]["side"] == "against"


def test_why_says_by_whom_it_was_settled_who_speaks(w):
    a = w.card(None)
    w.conn.execute("UPDATE persons SET external_ids = '{\"orcid\": \"0099-0000-0000-0011\"}' WHERE id = 'ada'")

    def why(person: str, **said: Any) -> tuple[Any, ...]:
        cid = w.text()
        asked = persons.match(w.conn, 1, given=[{"content_id": cid, "role": "guest", **said}])[0]
        if "review_id" in asked:
            if person == "ben":  # from the time when the answer of an agent took effect
                old_answers.by_an_agent(w.conn, asked["review_id"], "same", person)
            else:
                persons.decide(w.conn, asked["review_id"], "same", "it is them", person=person, by="owner", run_id=1)
        speaker = {"person_id": person, "handle": None, "role": "guest", "confidence": 1}
        w.k += 1
        new = make_card(subject="gaps close fast", claim=f"IF breakout position AND {w.k + 100} days since entry THEN EXIT_PARTIAL 1/4 of position", evidence_level="claimed", citation={"content_id": cid, "segment_seq": 0, "quote": SAID, "speaker": speaker})
        cards.commit_decisions(w.conn, [{"new_card": new, "candidate_ids": [a], "decision": "same", "rationale": "read it", "target_card_id": a}], 1)
        p = cards.get_card(w.conn, a, why=True, today=w.now())["why"][-1]["person"]
        return p["id"], p["link"], p["settled_by"], p["reason"]
    assert why("ada", name="Some Body", registry={"orcid": "0099-0000-0000-0011"}) == ("ada", "confirmed", "proof", "same ORCID iD")
    assert why("ben", name="Ben Example") == ("ben", "confirmed", "agent", "it is them")
    assert why("cleo", name="Cleo Example") == ("cleo", "confirmed", "owner", "it is them")
    waiting = w.quote(a, "dora")
    w.conn.execute("UPDATE person_appearances SET match_status = 'needs_review' WHERE person_id = 'dora'")
    last = cards.get_card(w.conn, a, why=True, today=w.now())["why"][-1]
    assert last["citation_id"] == waiting and (last["person"]["link"], last["person"]["settled_by"], last["person"]["reason"]) == ("needs_review", None, None) and "not settled" in last["counts"]["person"]


def test_every_number_shown_is_that_of_the_function(w):
    a, b = w.card("ada", "audited"), w.card("ben")
    w.contradict(a, b)
    w.wait(400)
    want = {c: support.of_cards(w.conn, [c], support.day_number(w.today()))[c] for c in (a, b)}
    now = {"today": w.now()}
    assert {c["id"]: c["support"] for c in cards.list_cards(w.conn, **now)} == want and {r["card"]["id"]: r["support"] for r in cards.search_cards(w.conn, text="gaps close", **now)["results"]} == want
    found, _ = cards.candidates(w.conn, [make_card(subject="gaps close fast")], **now)
    assert {r["card"]["id"]: r["support"] for r in found[0]["candidates"]} == want
    listed = contradictions.listed(w.conn, "open", 9, 0, w.now())["contradictions"][0]
    assert {listed[k]["id"]: listed[k]["support"] for k in "ab"} == want
    assert not [r for r in w.conn.execute("SELECT m.name, c.name FROM sqlite_master m, pragma_table_info(m.name) c WHERE m.type IN ('table', 'view') AND c.name LIKE '%support%'")], "the number is stored nowhere"


def test_the_audit_counts_active_cards_without_a_live_quote(w):
    a, b = w.card("ada"), w.card("ben")
    w.contradict(a, b)
    got = audit.run(w.conn)
    assert got["cards"]["active_without_live_quote"] == 0 and got["contradictions"] == {"open": 1, "explained": 0, "withdrawn": 0}
    w.conn.execute("UPDATE card_citations SET withdrawn_at = '2026-01-01T12:00:00Z' WHERE id = 1")  # past the functions
    got = audit.run(w.conn)
    assert (got["cards"]["active_without_live_quote"], got["cards"]["without_live_quote_ids"]) == (1, [a]) and any("no live quote" in t for t in got["todo"])
