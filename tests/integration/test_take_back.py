"""DRF-R2 on both databases: taking the cards of a version back suspends exactly those that rest on no quote of another version, and the undo gives back this and
nothing else. Whole tables are compared."""

from __future__ import annotations

import pytest
from hypothesis import strategies as st

from fsh.core import cards, drift, forget, support, versions
from fsh.core.output import CliError
from logic.every import every
from tests.integration.sample_world import NEXT, OLD, V, samples

WHAT = drift.taken(f"fsh-cards:{V}")
TABLES = ("card_citations", "knowledge_cards", "card_links", "dedup_decisions", "contents", "content_segments", "persons")


def live(w) -> dict[int, set[str]]:
    """card -> the versions of its live quotes."""
    out: dict[int, set[str]] = {}
    for card, version in w.conn.execute("SELECT card_id, skill_version FROM card_citations WHERE withdrawn_at IS NULL"):
        out.setdefault(card, set()).add(version)
    return out


VERSION = st.sampled_from([V, V, OLD, NEXT, versions.BY_HAND])
STEP = st.one_of(st.tuples(st.just("card"), VERSION, st.integers(1, 3)), st.tuples(st.just("quote"), VERSION, st.integers(0, 30)), st.tuples(st.just("against"), VERSION, st.integers(0, 30)),
                 st.tuples(st.just("withdraw"), st.just(""), st.integers(0, 40)), st.tuples(st.just("retire"), st.just(""), st.integers(0, 30)), st.tuples(st.just("merge"), st.just(""), st.integers(0, 30)))
FIVE = [("card", V, 25)] + [("quote", OLD, i) for i in range(5)]


def do(w, step) -> None:
    what, version, n = step
    active = [r[0] for r in w.conn.execute("SELECT id FROM knowledge_cards WHERE status = 'active' ORDER BY id")]
    if what == "card":
        for _ in range(n):
            w.card(version)
    elif what in ("quote", "against") and active:
        w.quote(active[n % len(active)], version, decision="same" if what == "quote" else "disputes")
    elif what == "withdraw" and (there := [r[0] for r in w.conn.execute("SELECT id FROM card_citations WHERE withdrawn_at IS NULL ORDER BY id")]):
        cards.change_quote(w.conn, there[n % len(there)], "it does not say that", w.run, live=False)
    elif what == "retire" and active:
        cards.retire_card(w.conn, active[n % len(active)], "of no use", w.run)
    elif what == "merge" and len(active) > 1:
        cards.merge_cards(w.conn, active[n % len(active)], active[(n + 1) % len(active)], "one claim", w.run)


@every(st.tuples(st.lists(STEP, min_size=1, max_size=12)), (FIVE,), ([("card", V, 1), ("quote", OLD, 0), ("withdraw", "", 1)],), ([("card", V, 2), ("card", OLD, 1), ("merge", "", 0), ("merge", "", 0)],),
       ([("card", V, 1), ("retire", "", 0)],), ([("card", OLD, 1), ("withdraw", "", 0), ("quote", V, 0)],), at_once=1, steps=10)
def test_drf_r2_any_cards_merges_and_versions(steps):
    with samples() as w:
        for step in steps:
            do(w, step)
            w.wait(seconds=40)
        old, rests = {t: w.rows(t) for t in TABLES}, live(w)
        status = {i: r[0] for i, *r in w.conn.execute("SELECT id, status FROM knowledge_cards")}
        lost = {c for c, of in rests.items() if of == {V} and status[c] == "active"}
        said = drift.before(w.conn, WHAT)
        got = drift.take_back(w.conn, WHAT, w.run)
        after = {i: r[0] for i, *r in w.conn.execute("SELECT id, status FROM knowledge_cards")}
        assert {c for c in status if status[c] == "active" and after[c] != "active"} == lost, "DRF-R2: which cards are suspended"
        assert not any(V in of for of in live(w).values()) and {c: of - {V} for c, of in rests.items() if of - {V}} == live(w), "DRF-R2: the quotes of the version and no others"
        assert (said["quotes"], said["suspended"], said["stay"]) == (got["quotes"], got["suspended"], got["stay"]) and got["suspended"] == len(lost), "what is said before is what happens"
        for t in TABLES[2:]:
            assert w.rows(t) == old[t], f"DRF-R2: {t} changed"
        touched = lost | {c for c, of in rests.items() if V in of}
        assert {c: r for c, r in w.rows("knowledge_cards").items() if c not in lost} == {c: r for c, r in old["knowledge_cards"].items() if c not in lost} and lost <= touched
        assert w.state() == "frozen"
        if got["quotes"]:
            w.wait(1)
            back = drift.undo(w.conn, WHAT, w.run)
            assert (back["quotes"], back["active_again"], back["left_out"]) == (got["quotes"], len(lost), 0)
            for t in TABLES:
                assert w.rows(t) == old[t], f"DRF-R2: after the undo {t} is not as it was"
        with pytest.raises(CliError):
            drift.undo(w.conn, WHAT, w.run)
        assert w.state() == "frozen", "the undo brings back the cards, not the version"


def test_drf_r2_twenty_are_suspended_and_five_with_another_source_stay():
    with samples() as w:
        twenty, five, others = [w.card() for _ in range(20)], [w.card() for _ in range(5)], [w.card(OLD) for _ in range(7)]
        for c in five:
            w.quote(c, OLD)
        cards.change_quote(w.conn, w.quote(twenty[0], OLD), "it does not say that", w.run, live=False)  # a withdrawn quote of another version holds nothing
        assert drift.before(w.conn, WHAT) == {"what": f"fsh-cards:{V}", "state": "active", "quotes": 25, "cards": 25, "suspended": 20, "stay": 5}
        old = {t: w.rows(t) for t in TABLES}
        got = drift.take_back(w.conn, WHAT, w.run)
        assert (got["quotes"], got["suspended"], got["stay"], got["version"]) == (25, 20, 5, "frozen"), "DRF-R2"
        assert {w.status(c) for c in twenty} == {"retired"} and {w.status(c) for c in five + others} == {"active"}
        assert support.of_cards(w.conn, [twenty[0]], support.day_number(w.now))[twenty[0]]["value"] is None
        drift.undo(w.conn, WHAT, w.run)
        assert {t: w.rows(t) for t in TABLES} == old


def test_what_somebody_decided_meanwhile_stays_theirs(tmp_path):
    """Between the take-back and its undo: one quote is brought back by hand and withdrawn again, one text is forgotten, and one card gets a new quote."""
    with samples(tmp_path / "knowledge.db") as w:
        a, b, c, d = (w.card() for _ in range(4))
        quote = {r[1]: r[0] for r in w.conn.execute("SELECT id, card_id FROM card_citations")}
        drift.take_back(w.conn, WHAT, w.run)
        w.wait(1)
        cards.change_quote(w.conn, quote[a], "it is right", w.run, live=True)
        w.wait(1)
        cards.change_quote(w.conn, quote[a], "it is wrong after all", w.run, live=False)
        text = w.conn.execute("SELECT content_id FROM card_citations WHERE id = ?", (quote[b],)).fetchone()[0]
        forget.forget(w.conn, forget.item(f"content:{text}"))
        cards.change_quote(w.conn, quote[c], "it is right", w.run, live=True)
        w.quote(c, OLD)
        w.wait(1)
        got = drift.undo(w.conn, WHAT, w.run)
        assert (got["quotes"], got["active_again"], got["left_out"]) == (1, 1, 3), "DRF-R2: the undo gives back only what the take-back took"
        assert [w.status(x) for x in (a, b, c, d)] == ["retired", "retired", "active", "active"]


def test_two_take_backs_are_undone_one_by_one_and_an_undo_can_be_followed_by_a_take_back():
    with samples() as w:
        a = w.card()
        drift.take_back(w.conn, WHAT, w.run)
        w.wait(1)
        versions.move(w.conn, "fsh-cards", V, "active", "again", "owner")
        b = w.card()
        assert drift.take_back(w.conn, WHAT, w.run)["quotes"] == 1
        assert drift.take_back(w.conn, WHAT, w.run)["quotes"] == 0 and len(w.rows("take_backs")) == 2, "nothing was left to take"
        w.wait(1)
        drift.undo(w.conn, WHAT, w.run)
        assert (w.status(a), w.status(b)) == ("retired", "active")
        drift.undo(w.conn, WHAT, w.run)
        assert (w.status(a), w.status(b)) == ("active", "active")
        assert drift.take_back(w.conn, WHAT, w.run)["suspended"] == 2


def test_cards_that_stay_but_were_changed_are_named_with_their_undo():
    with samples() as w:
        c = w.card(OLD)
        other = w.conn.execute("INSERT INTO agent_runs (skill, goal) VALUES ('test', 'y') RETURNING id").fetchone()[0]
        for run, version, why, decision in ((w.run, OLD, "dedup refines", "refines"), (w.run, V, "dedup refines", "refines"), (w.run, V, "evidence backtested, from a quote", "same"), (other, V, "dedup same: union aliases/entities", "same"),
                                            (other, V, "somebody corrected it", "same")):
            w.wait(seconds=30)
            w.conn.execute("INSERT INTO card_history (card_id, snapshot_json, reason, run_id, at) VALUES (?, '{}', ?, ?, ?)", (c, why, run, w.now))
            w.quote(c, version, decision=decision, run=run)
        got = drift.take_back(w.conn, WHAT, w.run)
        assert [(x["history_id"], x["changed_by"], x["undo"]) for x in got["changed"]] == [(n, by, f"fsh card undo --history-id {n}") for n, by in ((4, "same"), (3, "same"), (2, "refines"))]
        assert w.status(c) == "active"


@pytest.mark.parametrize("state", ["active", "retired", "frozen"])
def test_the_version_is_frozen_in_the_same_step(state, monkeypatch):
    with samples() as w:
        w.card()
        w.conn.execute("UPDATE skill_versions SET state = ? WHERE version = ?", (state, V))
        old = {t: w.rows(t) for t in (*TABLES, "skill_versions", "take_backs", "quote_states")}
        with monkeypatch.context() as m:  # whatever fails at the end, nothing has happened
            m.setattr(drift, "_changed_by", lambda *a: (_ for _ in ()).throw(RuntimeError("the disk is full")))
            with pytest.raises(RuntimeError):
                drift.take_back(w.conn, WHAT, w.run)
        assert {t: w.rows(t) for t in old} == old
        drift.take_back(w.conn, WHAT, w.run)
        assert w.state() == "frozen"
        with pytest.raises(CliError):
            versions.may_store(w.conn, versions.Follows("fsh-cards", V, {}), 1)


def test_the_texts_that_one_version_of_the_steps_of_a_site_has_read(monkeypatch):
    from fsh.browser import steps
    broken = []
    monkeypatch.setattr(steps, "of", lambda site: type("S", (), {"version": 7, "state": "tested"})())
    monkeypatch.setattr(steps, "taken_back", lambda site, number: broken.append((site, number)))
    with samples() as w:
        new, old, other = (w.card(OLD, text=w.text(site=s, steps=n)) for s, n in (("invented", 7), ("invented", 6), ("another", 7)))
        got = drift.take_back(w.conn, drift.taken("fsh-read/invented:6"), w.run)
        assert (got["suspended"], got["version"], broken) == (1, "retired", []) and w.status(old) != "active"
        got = drift.take_back(w.conn, drift.taken("fsh-read/invented:7"), w.run)
        assert (got["suspended"], got["version"], broken) == (1, "broken", [("invented", 7)]) and w.status(new) != "active" and w.status(other) == "active"
        drift.undo(w.conn, drift.taken("fsh-read/invented:7"), w.run)
        assert w.status(new) == "active" and w.status(old) != "active" and w.state(OLD) == "retired"


@pytest.mark.parametrize("text", ["fsh-cards", "fsh-cards:", "fsh-cards:by-hand", "fsh-people:abc", "fsh-read:7", "fsh-read/x:abc", "fsh-cards/x:7", "x:7", f"fsh-cards:{V} ", "fsh-read/x:" + "9" * 30])
def test_what_is_none_of_the_two_forms_is_refused(text):
    with pytest.raises(CliError) as e:
        drift.taken(text)
    assert e.value.code == "USAGE"


def test_an_unknown_version_and_a_draft_have_nothing_to_take():
    with samples() as w:
        w.version(NEXT, "draft")
        for v in ("bbbbbbbbbbbb", NEXT):
            with pytest.raises(CliError) as e:
                drift.before(w.conn, drift.taken(f"fsh-cards:{v}"))
            assert e.value.code == "NOT_FOUND"
