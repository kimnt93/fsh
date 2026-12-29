"""SMP-R1 to SMP-R3 and DRF-R1 on both databases: a sample is drawn once and by chance, whoever judges a card does not learn who made it, and an answer that shows a
version to be wrong too often stops it in the same transaction."""

from __future__ import annotations

import random
from fractions import Fraction

import pytest
from hypothesis import strategies as st

from fsh.core import cards, drift, mistakes, versions
from fsh.core.output import CliError
from logic.every import every
from tests.integration.sample_world import NEXT, OLD, V, plain, samples

# --- SMP-R1 -----------------------------------------------------------------------------------------------

STEP = st.one_of(st.tuples(st.just("cards"), st.integers(1, 130)), st.tuples(st.just("others"), st.integers(1, 4)), st.tuples(st.just("wait"), st.integers(1, 9)), st.tuples(st.just("draw"), st.integers(1, 3)),
                 st.tuples(st.just("retire"), st.integers(0, 200)), st.tuples(st.just("look"), st.just(0)))


@every(st.tuples(st.lists(STEP, min_size=2, max_size=7)), ([("cards", 100), ("draw", 3)],), ([("cards", 99), ("draw", 1), ("cards", 1), ("draw", 2)],), ([("cards", 1), ("wait", 6), ("draw", 1), ("wait", 1), ("draw", 2)],),
       ([("wait", 9), ("draw", 1)],), ([("cards", 100), ("draw", 1), ("cards", 100), ("draw", 1), ("wait", 7), ("cards", 100), ("draw", 1)],), ([("cards", 30), ("retire", 0), ("retire", 5), ("cards", 70), ("draw", 1)],), at_once=1, steps=10)
def test_smp_r1_any_order_of_cards_days_and_calls(steps):
    with samples() as w:
        fresh, last, owners = set(), w.now, []  # what the version has made and no sample has, the day from which it is counted, and what the owner got
        for what, n in steps:
            if what == "cards":
                for i in range(n):
                    w.card(decision=drift.MADE[i % 3])
                    fresh.add(w.last)
            elif what == "others":  # of another version, and a quote for a card that is there: neither is a new card of this version
                for _ in range(n):
                    w.quote(w.card(OLD), V)
            elif what == "wait":
                w.wait(n)
            elif what == "retire" and fresh:  # what an agent can do to a card does not keep it out
                card = w.conn.execute("SELECT result_card FROM dedup_decisions WHERE id = ?", (sorted(fresh)[n % len(fresh)],)).fetchone()[0]
                if w.status(card) == "active":
                    cards.retire_card(w.conn, card, "it looks wrong", w.run)
            elif what == "look":
                before = w.rows("sample_cards")
                assert [drift.shown(w.conn, i)["id"] for i in drift.for_judge(w.conn)] == sorted(before) and w.rows("sample_cards") == before, "SMP-R1: a look changes nothing"
            for _ in range(n if what == "draw" else 0):
                before = w.rows("sample_cards")
                due = len(fresh) >= 100 or bool(fresh) and w.now >= drift._later(last, 7)
                got = drift.draw(w.conn, w.run)
                new = {k: r for k, r in w.rows("sample_cards").items() if k not in before}
                assert {k: r for k, r in w.rows("sample_cards").items() if k in before} == before, "SMP-R1: what is drawn stays"
                assert (got is not None) == due == bool(new), "SMP-R1: once, when it is due"
                if due:
                    taken = [r[2] for r in new.values()]
                    assert len(taken) == len(set(taken)) == min(20, len(fresh)) and set(taken) <= fresh, "SMP-R1: new cards of this version alone, each in one sample at most"
                    mine = sum(r[3] for r in new.values())
                    week = sum(n for at, n in owners if at >= drift.monday(w.now))
                    assert mine == min(10 - week, len(taken)) == got["for_owner"]
                    owners.append((w.now, mine))
                    fresh, last = set(), w.now  # the next sample is drawn from later cards


def test_smp_r1_it_is_drawn_by_chance_from_all_of_them(monkeypatch):
    """Which cards and which of them for the owner: two draws of a source of chance that nobody can set. Each gets the whole list, whatever has become of a card."""
    assert type(drift._chance) is random.SystemRandom
    asked = []

    class Chance(random.SystemRandom):
        def sample(self, of, k):
            asked.append((list(of), k))
            return super().sample(of, k)
    monkeypatch.setattr(drift, "_chance", Chance())
    with samples() as w:
        made = []
        for i in range(100):
            card = w.card()
            made.append(w.last)
            if i % 9 == 0:
                cards.retire_card(w.conn, card, "it looks wrong", w.run)
        kept = [r[0] for r in w.conn.execute("SELECT id FROM knowledge_cards WHERE status = 'active' ORDER BY id")]
        cards.merge_cards(w.conn, kept[0], kept[1], "the same", w.run)
        assert drift.draw(w.conn, w.run) == {"cards": 20, "for_owner": 10, "why": "cards"}
        assert asked[0] == (made, 20) and len(asked) == 2 and asked[1][1] == 10 and set(asked[1][0]) == {r[2] for r in w.rows("sample_cards").values()}, "SMP-R1"
        assert w.conn.execute("SELECT among FROM samples").fetchone()[0] == 100
        assert [r[0] for r in w.conn.execute("SELECT number FROM sample_cards ORDER BY decision_id")] != sorted(w.rows("sample_cards")), "the numbers say nothing about the order"


def test_smp_r1_two_at_once_get_one_sample(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    from fsh.core.db import connect
    from tests import stores
    with samples() as w:
        for _ in range(150):
            w.card()
        path = tmp_path / "knowledge.db"
        stores.copy_to(w.conn, path)

        def ask(_):
            conn = connect(path)
            try:
                return drift.draw(conn, None)
            finally:
                conn.close()
        with ThreadPoolExecutor(4) as pool:
            got = list(pool.map(ask, range(4)))
        assert sum(g is not None for g in got) == 1, "SMP-R1: one loop draws it, the others find that it is drawn"
        conn = connect(path)
        assert conn.execute("SELECT COUNT(*) FROM sample_cards").fetchone()[0] == 20
        conn.close()


# --- SMP-R2 -----------------------------------------------------------------------------------------------

@every(st.tuples(st.sampled_from([V, OLD]), st.sampled_from(["m", "another-model"]), st.sampled_from(["right", "unclear", "wrong", None]), st.integers(0, 3)), (OLD, "another-model", "wrong", 2), at_once=5)
def test_smp_r2_who_made_a_card_and_what_the_other_said_stand_nowhere(version, model, answer, others):
    """The same card in two stores that differ in the version, the model, the run, the time of its making and the answer of the agent."""
    seen = []
    for v, m, said, more, on in ((V, "m", None, 0, 0), (version, model, answer, others, 1)):
        with samples() as w:
            w.conn.execute("UPDATE agent_runs SET model = ?, skill = ? WHERE id = ?", (m, m, w.run))
            cid = w.text()
            for _ in range(more):
                w.card(OLD)
            w.n = 1
            [number] = _one(w, v, cid)
            if said:
                w.agent(number, said)
            assert drift.for_owner(w.conn) == [number]
            seen.append(plain(drift.shown(w.conn, number)))
    assert seen[0] == seen[1], "SMP-R2: the version, the model, the run or the answer of the agent changes what the owner sees"


def _one(w, version, cid):
    sample = w.conn.execute("INSERT INTO samples (skill, version, why, among, upto, drawn_at) VALUES ('fsh-cards', ?, 'cards', 1, 0, ?)", (version, w.now)).lastrowid
    w.card(version, text=cid)
    w.conn.execute("INSERT INTO sample_cards (number, sample_id, decision_id, for_owner) VALUES (?, ?, ?, 1)", (n := drift._number(w.conn), sample, w.last))
    return [n]


def test_smp_r2_no_number_tells_what_an_agent_said_before_the_owner():
    with samples() as w:
        numbers = w.sampled(30)
        w.conn.execute("UPDATE sample_cards SET for_owner = 0 WHERE number IN (SELECT value FROM json_each(?))", (str(numbers[:20]),))
        for i, n in enumerate(numbers[:20]):  # the two judge ten cards together, so that the agent counts
            w.conn.execute("UPDATE sample_cards SET for_owner = 1 WHERE number = ?", (n,)) if i < 10 else None
            w.agent(n, "right")
            if i < 10:
                w.owner(n, "right")
        before = (drift.judged_cards(w.conn, told=True), drift.last_sample(w.conn))
        w.agent(numbers[25], "wrong", "person")
        assert (drift.judged_cards(w.conn, told=True), drift.last_sample(w.conn)) == before, "SMP-R2"
        assert len(drift.judged_cards(w.conn)[V]) == 21, "it counts all the same for the stop"
        w.owner(numbers[25], "wrong", "person")
        assert drift.last_sample(w.conn)["wrong"] == {"person": 1}


# --- SMP-R3 and DRF-R1 with a store --------------------------------------------------------------------------

SAY = st.tuples(st.integers(0, 39), st.sampled_from(["agent", "owner"]), st.sampled_from(["right"] * 5 + ["wrong", "unclear"]))


def _wilson(right, of):
    share, square = Fraction(right, of), Fraction(196, 100) ** 2
    rest = Fraction(9, 10) * (1 + square / of) - share - square / (2 * of)
    return rest > 0 and square * (share * (1 - share) / of + square / (4 * of * of)) < rest * rest


def _should_stop(words):
    """The same as the two rules say, from the answers alone: number -> judge -> (right, place)."""
    both = sorted((w for w in words.values() if len(w) == 2), key=lambda w: max(x[1] for x in w.values()))[-50:]
    counts = len(both) >= 10 and 10 * sum(w["agent"][0] == w["owner"][0] for w in both) >= 9 * len(both)
    last = [x[0] for x in sorted((w["owner"] if "owner" in w else w["agent"] for w in words.values() if "owner" in w or counts), key=lambda x: x[1])][-100:]
    return len(last) >= 20 and _wilson(sum(last), len(last))


@every(st.tuples(st.lists(SAY, max_size=30)), ([(0, "agent", "wrong"), (1, "owner", "wrong"), (2, "owner", "unclear"), (1, "agent", "right")],), ([(0, "owner", "wrong"), (0, "owner", "right"), (1, "owner", "right"), (1, "owner", "wrong")],),
       ([(i, "both", "right") for i in range(20)] + [(20, "agent", "wrong")],))
def test_gat_r9_a_card_is_a_mistake_when_the_owner_says_wrong_and_by_nothing_else(says):
    """Also while the answers of sessions count, and until the owner says something else."""
    with samples() as w:
        numbers, last = w.sampled(40), {}
        for i, who, answer in says:
            for by in ("agent", "owner") if who == "both" else (who,):
                if by == "owner":
                    w.owner(numbers[i], answer)
                    last[drift.shown(w.conn, numbers[i])["card"]["id"]] = answer
                elif numbers[i] in drift.for_judge(w.conn):
                    w.agent(numbers[i], answer)
        there = mistakes.there_are(w.conn, "fsh-cards")
        assert {m.number for m in there} == {card for card, answer in last.items() if answer == "wrong"} and len(there) == len({m.number for m in there}), "GAT-R9: only what the owner has marked wrong"


@every(st.tuples(st.lists(SAY, min_size=20, max_size=70)), ([(i, "owner", "wrong" if i < 5 else "right") for i in range(20)],), ([(i, "owner", "wrong" if i < 4 else "right") for i in range(20)],),
       ([(i, "agent", "wrong") for i in range(40)],), ([(i, by, "right") for i in range(10) for by in ("owner", "agent")] + [(i, "agent", "wrong") for i in range(10, 30)],), at_once=1, steps=50)
def test_drf_r1_smp_r3_the_version_stops_with_the_answer_that_shows_it(says):
    with samples() as w:
        numbers, words, at = w.sampled(40), {}, 0
        follows = versions.Follows("fsh-cards", V, {})
        for i, by, answer in says:
            n = numbers[i]
            if by == "agent" and "agent" in words.get(n, {}):
                with pytest.raises(CliError):
                    w.agent(n, answer)
                continue
            if words.get(n, {}).get(by, (None, 0, None))[2:] == (answer,):
                w.owner(n, answer)
                continue  # said once more
            at += 1
            words.setdefault(n, {})[by] = (answer == "right", at, answer)
            w.owner(n, answer) if by == "owner" else w.agent(n, answer)
            if _should_stop({n: {b: x[:2] for b, x in of.items()} for n, of in words.items()}):
                assert w.state() == "frozen", "DRF-R1: the version goes on"
                with pytest.raises(CliError):
                    versions.may_store(w.conn, follows, w.run)
                return
            assert w.state() == "active", "DRF-R1: it stopped too early"
            assert versions.may_store(w.conn, follows, w.run) == V


def test_drf_r1_a_retired_version_stops_too_and_the_other_goes_on():
    with samples() as w:
        for n in w.sampled(20, OLD):
            w.owner(n, "wrong")
        assert (w.state(OLD), w.state(V)) == ("frozen", "active")
        with pytest.raises(CliError):
            versions.may_store(w.conn, versions.Follows("fsh-cards", OLD, {}), 1)


def test_after_the_owner_let_it_go_on_only_later_cards_count():
    with samples() as w:
        for n in w.sampled(20):
            w.owner(n, "wrong")
        assert w.state() == "frozen"
        with pytest.raises(CliError):
            versions.move(w.conn, "fsh-cards", V, "active", "again", "gate")
        versions.move(w.conn, "fsh-cards", V, "active", "I have looked", "owner")
        more = w.sampled(39)
        for n in more[:19]:
            w.owner(n, "wrong")
            assert w.state() == "active", "the old answers would stop it at once"
        w.owner(more[19], "right")
        assert w.state() == "frozen", "20 later cards stop it again"


def test_a_changed_answer_takes_the_place_of_the_first():
    with samples() as w:
        numbers = w.sampled(20)
        for i, n in enumerate(numbers):
            w.owner(n, "wrong" if i < 4 else "right")
        assert w.state() == "active"
        assert w.owner(numbers[10], "right") == {"answered": 1, "failed": []} and len(w.rows("sample_answers")) == 20, "the same answer again is none"
        w.owner(numbers[10], "unclear")
        assert w.state() == "frozen", "what nobody can tell counts as wrong"
        assert [a.right for a in drift.judged_cards(w.conn)[V]].count(False) == 5 and len(drift.judged_cards(w.conn)[V]) == 20


def test_only_a_card_for_the_owner_and_as_they_saw_it():
    with samples() as w:
        one, two = w.sampled(2)
        w.conn.execute("UPDATE sample_cards SET for_owner = 0 WHERE number = ?", (one,))
        assert w.owner(one, "right")["failed"][0]["code"] == "CONFLICT"
        q = drift.shown(w.conn, two)
        card = q["card"]["id"]
        cards.update_card(w.conn, card, {"conditions_add": ["only in a calm market"]}, "read again", w.run)
        got = drift.answer_all(w.conn, [drift.Answer(two, q["mark"], "right")], w.run)
        assert got["answered"] == 0 and "changed" in got["failed"][0]["message"], "DSH-R12: a card changed since then"
        assert w.owner(two, "right")["answered"] == 1 and NEXT not in w.rows("skill_versions")
