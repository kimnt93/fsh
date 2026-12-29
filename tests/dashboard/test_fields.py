"""What the commands say more since the dashboard asks them (FSH-17): the people behind a support, why a quote was taken back, the other card of a link, what the
owner has settled about a person, the questions about each person, the short cards of a person, and the support of the whole store. Everything here is invented."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from fsh.core import cards, contradictions, persons, support
from fsh.core.db import columns as db_columns
from fsh.core.output import CliError
from tests.integration.support_world import World
from tests.integration.test_owner_review import ask, home  # noqa: F401 - a fixture
from tests.integration.test_text_lock import READ, World as Locked


@pytest.fixture
def world(monkeypatch):
    w = World(monkeypatch)
    yield w
    w.close()


def got(world: World, card: int, **more) -> dict:
    return cards.get_card(world.conn, card, today=world.now(), **more)


def test_the_parts_name_everybody_who_counts_once(world):
    a, b = world.card("ada", "claimed"), world.card("ben", "backtested")
    world.quote(a, "ada", level="audited")  # their best quote counts, not both
    world.quote(a, "cleo", against=True)
    world.quote(a, None)
    world.quote(a, None)  # all who are not settled count as one
    world.contradict(a, b)  # ben speaks against it through the other card
    card = got(world, a)
    parts = card["parts"]
    assert [(p["side"], p["person"] and p["person"]["id"], p["evidence_level"], p["through_card"]) for p in parts] == [
        ("for", "ada", "audited", None), ("for", None, "claimed", None), ("against", "ben", "backtested", b), ("against", "cleo", "claimed", None)]
    assert parts[0]["person"] == {"id": "ada", "name": "Ada Example"}
    for side in ("for", "against"):
        assert sum(p["weight"] for p in parts if p["side"] == side) == card["support"][side]
        assert sum(1 for p in parts if p["side"] == side) == card["support"][f"people_{side}"] == 2


def test_the_parts_are_those_of_the_day_that_is_asked(world):
    a = world.card("ada")
    before = world.today()
    world.wait(10)
    late = world.quote(a, "ben")
    assert [p["person"]["id"] for p in got(world, a)["parts"]] == ["ben", "ada"] or [p["person"]["id"] for p in got(world, a)["parts"]] == ["ada", "ben"]
    assert [p["person"]["id"] for p in got(world, a, as_of=before)["parts"]] == ["ada"]
    world.change(late, live=False)
    assert [p["person"]["id"] for p in got(world, a)["parts"]] == ["ada"]


def test_why_a_quote_was_taken_back_is_the_last_reason_also_after_a_merge(world):
    a, b = world.card("ada"), world.card("ben")
    q = world.quote(a, "cleo")
    for reason, live in (("it is: about bonds", False), ("no, it is right", True), ("quote 7 taken back: a trap\nin two lines", False)):
        cards.change_quote(world.conn, q, reason, 1, live=live)
    why = {w["citation_id"]: w for w in got(world, a, why=True)["why"]}
    assert why[q]["taken_back"] == world.now() and why[q]["taken_back_why"] == "quote 7 taken back: a trap\nin two lines"
    assert all("taken_back_why" not in w and "taken_back" not in w for n, w in why.items() if n != q)
    cards.merge_cards(world.conn, a, b, "one claim", 1)
    assert {w["citation_id"]: w for w in got(world, b, why=True)["why"]}[q]["taken_back_why"].startswith("quote 7")


def test_an_agent_reads_such_a_reason_only_when_it_can_hold_no_sentence_of_the_page(tmp_path):
    w = Locked(tmp_path / "home" / "knowledge.db")
    quote = w.db.execute("SELECT id FROM card_citations WHERE content_id = ?", (READ,)).fetchone()[0]
    card = w.db.execute("SELECT card_id FROM card_citations WHERE id = ?", (quote,)).fetchone()[0]
    w.db.execute("INSERT INTO card_citations (card_id, content_id, segment_seq, person_id, quote, run_id, added_at) SELECT card_id, 'web:fedcba9876543210', 0, person_id, 'about bonds', run_id, added_at FROM card_citations WHERE id = ?", (quote,))
    for reason, agent in (("it is about another trade", "it is about another trade"), ("so it says: " + "word " * 40, None)):
        cards.change_quote(w.db, quote, reason, 1, live=False)
        said = {c: next(q for q in w.data("card", "get", str(card), "--why", caller=c)["why"] if q["citation_id"] == quote)["taken_back_why"] for c in ("agent", "person")}
        assert said == {"agent": agent, "person": reason.strip()}
        cards.change_quote(w.db, quote, "back", 1, live=True)
    w.db.close()


def test_a_link_names_the_card_at_its_other_end(world):
    a, b, c = world.card("ada"), world.card("ben"), world.card("cleo", "audited")
    world.contradict(a, b)
    cards.link_cards(world.conn, c, a, "refines", "narrower", 1)
    links = {l["relation"]: l["other"] for l in got(world, a, links=True)["links"]}
    want = {r: {"id": n, "subject": world.conn.execute("SELECT subject FROM knowledge_cards WHERE id = ?", (n,)).fetchone()[0], "support": world.support(n)} for r, n in (("contradicts", b), ("refines", c))}
    assert links == want
    assert got(world, b, links=True)["links"][0]["other"]["id"] == a


def test_the_contradictions_of_one_card_and_how_many_in_each_state(world):
    a, b, c, d = (world.card(p) for p in ("ada", "ben", "cleo", "dora"))
    first, second, other = world.contradict(a, b), world.contradict(a, c), world.contradict(c, d)
    world.decide(second, "withdrawn")
    listed = lambda **k: contradictions.listed(world.conn, k.pop("state", None), 20, 0, world.now(), **k)
    assert {x["id"] for x in listed(card=a)["contradictions"]} == {first, second} and listed(card=a)["counts"] == {"open": 1, "explained": 0, "withdrawn": 1}
    assert [x["id"] for x in listed(card=a, state="open")["contradictions"]] == [first] and listed(card=a, state="open")["total"] == 1
    assert listed()["counts"] == {"open": 2, "explained": 0, "withdrawn": 1} and listed()["total"] == 3
    into = world.card("ed")
    cards.merge_cards(world.conn, a, into, "one claim", 1)
    assert {x["id"] for x in listed(card=into)["contradictions"]} == {first, second} == {x["id"] for x in listed(card=a)["contradictions"]}
    assert [x["id"] for x in listed(card=d)["contradictions"]] == [other]
    with pytest.raises(CliError) as e:
        listed(card=999)
    assert e.value.code == "NOT_FOUND"


def test_the_short_cards_of_a_person_are_the_same_cards(world):
    mine, theirs, no = world.card("ada"), world.card("ben"), world.card("ben")
    world.quote(theirs, "ada")
    world.quote(mine, "ada", against=True)
    world.quote(no, "ada", against=True)  # never for it: not a card of theirs, in the long list either
    world.wait(5)
    world.quote(theirs, "ada", against=True)  # the newest quote says where they stand
    world.quote(mine, "ada")
    long, short = (persons.person_cards(world.conn, "ada", short=s, today=world.now()) for s in (False, True))
    flat = lambda d: {c["id"]: c for cs in d["categories"].values() for c in cs}
    assert set(flat(long)) == set(flat(short)) == {mine, theirs} and no not in flat(short) and long["total"] == short["total"] == 2
    assert {n: c["stance"] for n, c in flat(short).items()} == {mine: "supports", theirs: "disputes"}
    for n, c in flat(short).items():
        assert set(c) == {"id", "subject", "claim", "kind", "evidence_level", "support", "stance"} and c["support"] == world.support(n)
        assert all(c[k] == flat(long)[n][k] for k in ("id", "subject", "claim", "kind", "evidence_level"))


@pytest.mark.parametrize("n", [0, 1, 4000, 4001, 4123])
def test_the_support_of_the_store_is_exact_up_to_4000_cards_and_an_estimate_beyond(world, n):
    if n:
        first = world.card("ada")
        columns = [c.name for c in db_columns(world.conn, "knowledge_cards") if c.name != "id"]
        names = ", ".join(columns)
        world.conn.execute(f"WITH RECURSIVE k(i) AS (SELECT 2 UNION ALL SELECT i + 1 FROM k WHERE i < ?) INSERT INTO knowledge_cards (id, {names}) SELECT i, {names} FROM k JOIN knowledge_cards c ON c.id = ? WHERE ? > 1", (n, first, n))
        world.conn.execute("INSERT INTO card_citations (card_id, content_id, segment_seq, person_id, quote, stance, evidence_level, run_id, added_at, said_on) SELECT k.id, c.content_id, c.segment_seq, c.person_id, c.quote, c.stance, "
                           "c.evidence_level, c.run_id, c.added_at, c.said_on FROM knowledge_cards k JOIN card_citations c ON c.card_id = ? WHERE k.id <> ?", (first, first))
    said = cards.by_support(world.conn, world.now())
    assert said["of"] == n and said["looked_at"] == (n if n <= 4000 else 2000)
    assert [b["from"] for b in said["bins"]] == list(range(0, 100, 10)) and sum(b["cards"] for b in said["bins"]) == n
    assert said == cards.by_support(world.conn, world.now())


def test_the_sample_is_spread_over_the_whole_store(world, monkeypatch):
    looked: list[int] = []
    monkeypatch.setattr(cards.support, "of_cards", lambda conn, ids, day: looked.extend(ids) or {})
    monkeypatch.setattr(cards, "MOST_COUNTED", 10)
    monkeypatch.setattr(cards, "LOOKED_AT", 5)
    world.conn.execute("WITH RECURSIVE k(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM k WHERE i < 100) INSERT INTO knowledge_cards (id, card_version, kind, domain, category, subject, claim, terms_json, evidence_level, transformer_version, produced_by, run_id, created_at, updated_at) "
                       "SELECT i, 1, 'rule', 'trading_strategy', 'trade_management', 's', 'c', json_array('breakout'), 'claimed', '1', 'x', 1, '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z' FROM k")
    cards.by_support(world.conn, world.now())
    assert looked == [1, 21, 41, 61, 81]


# --- people ---------------------------------------------------------------------------------------------

def test_what_the_owner_settled_and_what_still_waits(home):  # noqa: F811
    _, conn, run = home
    yes, no, open_, agents = (ask(conn, run, i, name="Ada Example", affiliation="Fabrikam House", platform="x", handle=f"ada_{i}") for i in range(4))
    assert len({yes, no, open_, agents}) == 4
    persons.decide(conn, yes, "same", "it is them", "", person="ada-example", by="owner")
    persons.decide(conn, no, "not-same", "it is not them", "", person="ada-example", by="owner")
    persons.decide(conn, agents, "same", "same employer", "Fabrikam", person="ada-example", ground="detail", run_id=run)  # a proposal only
    persons.decide(conn, open_, "owner", "nobody can tell", "", run_id=run)
    settled = persons.get(conn, "ada-example")["settled"]
    assert [(s["review_id"], s["answer"], s["about"]) for s in settled] == [(no, "not-same", "mention"), (yes, "same", "mention")]
    assert settled[0]["mention"]["name"] == "Ada Example" and settled[0]["mention"]["handle"] == "ada_1" and isinstance(settled[0]["proof"], list) and settled[0]["at"]
    assert persons.get(conn, "ben-sample")["settled"] == []
    waits = {p["id"]: p["questions"] for p in persons.list_persons(conn)}
    everything = persons.review_list(conn, "owner", 100)["reviews"]
    for who in ("ada-example", "ada-other", "ben-sample"):
        mine = persons.review_list(conn, "owner", 100, person=who)
        assert [r["id"] for r in mine["reviews"]] == [r["id"] for r in everything if who in {c["who"] for c in r["candidates"]}]
        assert waits[who] == mine["waiting"]["owner"] == len(mine["reviews"])
    assert waits["ada-example"] > 0 and waits["ben-sample"] == 0
    with pytest.raises(CliError) as e:
        persons.review_list(conn, "owner", person="nobody")
    assert e.value.code == "NOT_FOUND"
