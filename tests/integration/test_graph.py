"""`fsh graph` and `fsh timeline` (FSH-13): what they show against a second, slow way to work it out, and against examples written by hand."""

from __future__ import annotations

import json
import signal
from calendar import monthrange
from collections import Counter, defaultdict
from datetime import date
from typing import Any

import pytest
from hypothesis import strategies as st

from fsh.core import cards, forget, graph, person_merge, persons, support, vocab
from fsh.core.graph import Period
from fsh.core.output import CliError
from logic.every import every
from tests.integration.support_world import World

TERMS = ("ma_10", "ma_20", "stop_loss", "breakout")


@pytest.fixture
def w(monkeypatch):
    world = World(monkeypatch)
    yield world
    world.close()


def ask(w: World, node: str, depth: int = 1, limit: int = 500, first: str | None = None, last: str | None = None) -> dict[str, Any]:
    return graph.graph(w.conn, node, depth, limit, graph.period(first, last, w.now()), w.now())


def edges(answer: dict[str, Any]) -> list[tuple[str, str, str, int]]:
    return [(e["kind"], e["a"], e["b"], e["n"]) for e in answer["edges"]]


def ids(answer: dict[str, Any]) -> list[str]:
    return [n["id"] for n in answer["nodes"]]


def terms(w: World, card: int, *names: str) -> int:
    w.conn.execute("UPDATE knowledge_cards SET terms_json = ? WHERE id = ?", (json.dumps(names), card))
    return card


def source(w: World, person: str | None, *texts: str, owner: str | None = "confirmed") -> str:
    """`owner`: is it settled that it is theirs?"""
    n = w.conn.execute("SELECT COUNT(*) FROM sources").fetchone()[0] + 1
    w.conn.execute("INSERT INTO sources (id, platform, kind, title, person_id) VALUES (?, 'web', 'site', ?, ?)", (f"web:site-{n}", f"Site {n}", person))
    for text in texts:
        w.conn.execute("UPDATE contents SET source_id = ? WHERE id = ?", (f"web:site-{n}", text))
    if person and owner:
        w.conn.execute("INSERT INTO person_appearances (person_id, source_id, role, match_status, evidence) VALUES (?, ?, 'owner', ?, 'the imprint')", (person, f"web:site-{n}", owner))
    return f"web:site-{n}"


# --- by hand --------------------------------------------------------------------------------------------------------------------

def test_the_small_world(w):
    a = terms(w, w.card("ada", published="2025-03-04"), "ma_10", "stop_loss")
    w.quote(a, "ben", published="2025-05")
    w.quote(a, "ada", published="2025-06-01")
    b = terms(w, w.card("cleo"), "ma_10")
    w.contradict(a, b)
    site = source(w, "ada", "web:text-1")
    got = ask(w, f"card:{a}")
    assert got["cut"] is False and got["total"] == len(got["nodes"]) == 9
    assert got["nodes"][0] == {"id": f"card:{a}", "type": "card", "label": "gaps close fast, case 1", "value": w.value(a)} and w.value(a) == 60  # 20 for, 10 against
    assert got["edges"] == [
        {"a": f"card:{a}", "b": "term:ma_10", "kind": "about", "n": 3, "since": "2025-03-04"}, {"a": f"card:{a}", "b": "term:stop_loss", "kind": "about", "n": 3, "since": "2025-03-04"},
        {"a": "person:ada", "b": f"card:{a}", "kind": "said", "n": 2, "since": "2025-03-04"},
        {"a": f"card:{a}", "b": f"card:{b}", "kind": "contradicts", "n": 1, "since": got["edges"][3]["since"]},
        {"a": f"card:{a}", "b": "content:web:text-1", "kind": "from", "n": 1, "since": "2025-03-04"}, {"a": f"card:{a}", "b": "content:web:text-2", "kind": "from", "n": 1, "since": "2025-05-31"},
        {"a": f"card:{a}", "b": "content:web:text-3", "kind": "from", "n": 1, "since": "2025-06-01"}, {"a": "person:ben", "b": f"card:{a}", "kind": "said", "n": 1, "since": "2025-05-31"}]
    ada = ask(w, "person:ada")
    assert edges(ada) == [("said", "person:ada", f"card:{a}", 2), ("agrees", "person:ada", "person:ben", 1), ("disagrees", "person:ada", "person:cleo", 1), ("owns", "person:ada", f"source:{site}", 1)]
    assert {e["kind"]: e["since"] for e in ada["edges"]} == {"said": "2025-03-04", "agrees": "2025-05-31", "disagrees": w.today(), "owns": "2025-03-04"}
    assert [n["value"] for n in ada["nodes"] if n["type"] != "card"] == [None] * 4 and {n["label"] for n in ada["nodes"]} >= {"Ada Example", "Site 1"}
    assert edges(ask(w, "term:ma_10")) == [("about", f"card:{a}", "term:ma_10", 3), ("about", f"card:{b}", "term:ma_10", 1)]
    assert edges(ask(w, "content:web:text-2")) == [("from", f"card:{a}", "content:web:text-2", 1)]
    assert ("said", "person:cleo", f"card:{b}", 1) in edges(ask(w, f"card:{a}", 2)) and ("disagrees", "person:ben", "person:cleo", 1) in edges(ask(w, f"card:{a}", 2))


def test_who_rejects_a_claim_has_not_said_it(w):
    a = w.card("ada")
    w.quote(a, "ben", against=True)
    got = edges(ask(w, f"card:{a}"))
    assert ("said", "person:ada", f"card:{a}", 1) in got and not [e for e in got if "person:ben" in e]
    assert ("from", f"card:{a}", "content:web:text-2", 1) in got and edges(ask(w, "person:ben")) == []


def test_a_contradiction_that_is_settled_divides_nobody(w):
    a, b = w.card("ada"), w.card("ben")
    n = w.contradict(a, b)
    kinds = lambda: Counter(k for k, *_ in edges(ask(w, "person:ada", 2)) if k in ("disagrees", "contradicts"))  # noqa: E731
    assert kinds() == {"disagrees": 1, "contradicts": 1}
    w.decide(n, "explained", "in calm markets", "on news")
    assert kinds() == {"contradicts": 1}
    w.decide(n, "open")
    w.decide(n, "withdrawn")
    assert kinds() == {}


def test_a_cut_keeps_the_strongest_and_tells_the_full_count(w):
    a = w.card("ada")
    for who in ("ben", "ben", "ben", "cleo", "cleo", "dora"):
        w.quote(a, who)
    for n in range(4):
        terms(w, w.card("ada"), "ma_10", "ma_20")
    whole = ask(w, "person:ada", 2)
    assert whole["cut"] is False and whole["total"] == len(whole["nodes"]) > 15
    for limit in range(1, whole["total"]):
        got = ask(w, "person:ada", 2, limit)
        assert got["cut"] is True and got["total"] == whole["total"] and got["nodes"] == whole["nodes"][:limit], limit
        there = set(ids(got))
        assert got["edges"] == [e for e in whole["edges"] if e["a"] in there and e["b"] in there]
    near = ask(w, f"card:{a}", 1)
    assert [i for i in ids(near) if i.startswith("person:")] == ["person:ben", "person:cleo", "person:ada", "person:dora"]  # 3, 2, then by id
    assert ids(ask(w, f"card:{a}", 1, 3)) == ids(near)[:3] and ask(w, f"card:{a}", 1, 3)["total"] == near["total"] > 3


def test_a_merged_person_is_the_one_they_lead_to_also_after_a_chain(w):
    a = w.card("ada")
    w.quote(a, "ben")
    w.quote(a, "cleo")
    w.quote(a, "dora")
    w.quote(w.card("ben"), "dora")
    source(w, "ada", "web:text-1")
    person_merge.merge(w.conn, "ada", "ben", 1, "owner")
    person_merge.merge(w.conn, "ben", "cleo", 1, "owner")
    got = ask(w, f"card:{a}")
    assert [e for e in edges(got) if e[0] == "said"] == [("said", "person:cleo", f"card:{a}", 3), ("said", "person:dora", f"card:{a}", 1)]
    assert ask(w, "person:ada", 2) == ask(w, "person:ben", 2) == ask(w, "person:cleo", 2)
    assert ("agrees", "person:cleo", "person:dora", 2) in edges(ask(w, "person:ada")) and ("owns", "person:cleo", "source:web:site-1", 1) in edges(ask(w, "person:ada"))
    for node in (f"card:{a}", "person:cleo", "person:dora"):
        assert not {"person:ada", "person:ben"} & set(ids(ask(w, node, 2)))


def test_what_waits_is_rejected_or_taken_back_is_no_fact(w):
    a = w.card("ada")
    for who in ("ben", "cleo", "dora"):
        w.quote(a, who)
    gone = w.quote(a, "ed")
    w.conn.execute("UPDATE person_appearances SET match_status = 'needs_review' WHERE person_id = 'ben'")
    w.conn.execute("UPDATE person_appearances SET match_status = 'rejected' WHERE person_id = 'cleo'")
    w.change(gone, live=False)
    site = source(w, "dora", owner="needs_review")
    source(w, "dora", owner=None)
    old = w.card("ada")
    cards.link_cards(w.conn, a, old, "related", "near", 1)
    cards.retire_card(w.conn, old, "old", 1)
    got = ask(w, f"card:{a}", 2)
    assert {i for i in ids(got) if i.startswith(("person", "source"))} == {"person:ada", "person:dora"} and f"card:{old}" not in ids(got)
    assert f"content:{w.conn.execute('SELECT content_id FROM card_citations WHERE id = ?', (gone,)).fetchone()[0]}" not in ids(got)
    assert edges(ask(w, "person:ben", 2)) == edges(ask(w, "person:cleo", 2)) == edges(ask(w, "person:ed", 2)) == []
    with pytest.raises(CliError, match="is retired, so it stands in no graph"):
        ask(w, f"card:{old}")
    w.conn.execute("UPDATE person_appearances SET match_status = 'confirmed' WHERE person_id IN ('ben', 'dora')")
    assert {i for i in ids(ask(w, f"card:{a}", 2)) if i.startswith(("person", "source"))} == {"person:ada", "person:ben", "person:dora", f"source:{site}"}


def test_what_is_forgotten_is_nowhere(monkeypatch, tmp_path):
    w = World(monkeypatch, tmp_path / "knowledge.db")
    a = w.card("ada")
    w.quote(a, "ben")
    only = w.card("ben")
    source(w, "ben", "web:text-2")
    forget.forget(w.conn, forget.Item("person", "ben"))
    said = json.dumps([ask(w, n, 2) for n in (f"card:{a}", "person:ada", "term:breakout", "content:web:text-1")])
    assert "ben" not in said.lower() and "forgotten" not in said and f'"card:{a}"' in said
    for node in ("person:ben", f"card:{only}"):
        with pytest.raises(CliError) as e:
            ask(w, node)
        assert e.value.code == "NOT_FOUND"
    forget.forget(w.conn, forget.Item("content", "web:text-1"))
    with pytest.raises(CliError, match="content web:text-1 not found"):
        ask(w, "content:web:text-1")
    w.close()


def test_merged_cards_and_terms_lead_on(w):
    a, b, c = (terms(w, w.card(p), "ma_10") for p in ("ada", "ben", "cleo"))
    cards.link_cards(w.conn, a, c, "refines", "narrower", 1)
    cards.merge_cards(w.conn, a, b, "the same", 1)
    assert ask(w, f"card:{a}", 2) == ask(w, f"card:{b}", 2) and ("refines", f"card:{b}", f"card:{c}", 1) in edges(ask(w, f"card:{a}"))
    vocab.merge(w.conn, "ma_10", "ma_20", 1)
    assert ask(w, "term:ma_10") == ask(w, "term:ma_20") and [e[1] for e in edges(ask(w, "term:ma_10"))] == [f"card:{b}", f"card:{c}"]


def test_a_term_is_found_by_its_whole_name_only(w):
    vocab.add(w.conn, [{"term": "gapping", "label": "gapping", "facet": "concept"}, {"term": "gaps", "label": "gaps", "facet": "concept"}, {"term": "gaps_wide", "label": "gaps wide", "facet": "concept"}], 1)
    one, two, three = terms(w, w.card("ada"), "gaps"), terms(w, w.card("ada"), "gapping"), terms(w, w.card("ada"), "gaps_wide")
    assert [ids(ask(w, f"term:{t}"))[1:] for t in ("gaps", "gapping", "gaps_wide")] == [[f"card:{one}"], [f"card:{two}"], [f"card:{three}"]]


def test_a_period_shows_what_was_said_in_it(w):
    a = terms(w, w.card("ada", published="2025-02-10"), "ma_10")
    w.quote(a, "ben", published="2025-08-01")
    b = terms(w, w.card("ben", published="2025-02-20"), "ma_10")
    cards.link_cards(w.conn, a, b, "related", "near", 1)
    source(w, "ada", "web:text-1")
    spring, summer, all_ = ask(w, f"card:{a}", 1, 500, "2025-02-10", "2025-02-28"), ask(w, f"card:{a}", 1, 500, "2025-03-01"), ask(w, f"card:{a}", 1, 500, None, w.today())
    assert ("said", "person:ada", f"card:{a}", 1) in edges(spring) and "person:ben" not in ids(spring) and f"card:{b}" in ids(spring)
    assert ("said", "person:ben", f"card:{a}", 1) in edges(summer) and "person:ada" not in ids(summer) and f"card:{b}" not in ids(summer)
    assert all_ == ask(w, f"card:{a}") and edges(ask(w, f"card:{a}", 1, 500, "2025-02-11", "2025-02-11")) == []
    assert sorted(e[0] for e in edges(ask(w, "person:ada", 1, 500, None, "2025-02-28"))) == ["owns", "said"] and [e[0] for e in edges(ask(w, "person:ada", 1, 500, "2025-03-01"))] == []


@pytest.mark.parametrize("name", ["card", "card:", "card:x", "card:0", "card:99", "card:-1", "card:1e3", "card:99999999999999999999", "person:nobody", "term:nosuch", 'term:"x', "content:web:none", "source:web:site-1", "", ":1"])
def test_a_node_that_is_none(w, name):
    w.card("ada")
    for call in (lambda: ask(w, name), lambda: graph.timeline(w.conn, name, w.now())):
        with pytest.raises(CliError) as e:
            call()
        assert e.value.code == ("NOT_FOUND" if name.partition(":")[0] in graph.ROOTS and name.partition(":")[2] else "USAGE")


@pytest.mark.parametrize("more", [{"limit": 0}, {"limit": 501}, {"first": "2026-13-01"}, {"first": "March"}, {"last": "2999-01-01"}, {"first": "2025-12-31", "last": "2025-01-01"}])
def test_a_question_that_is_none(w, more):
    with pytest.raises(CliError) as e:
        ask(w, f"card:{w.card('ada')}", **more)
    assert e.value.code == "USAGE"


# --- against a second way to work it out ----------------------------------------------------------------------------------------

def lead(table: dict[Any, Any], i: Any) -> Any:
    while table.get(i) is not None:
        i = table[i]
    return i


def model(w: World, when: Period) -> dict[tuple[str, str, str], tuple[int, str | None]]:
    """Every edge of the whole store: all rows, one after the other."""
    c = w.conn
    people = {r[0]: r[1] for r in c.execute("SELECT id, merged_into FROM persons")}
    merged = {r[0]: r[1] for r in c.execute("SELECT id, merged_into FROM knowledge_cards")}
    active = {r[0]: json.loads(r[1]) for r in c.execute("SELECT id, terms_json FROM knowledge_cards WHERE status = 'active'")}
    within = lambda day: (when.first or "") <= day <= (when.last or "9999")  # noqa: E731
    items: dict[tuple[str, str, str], list[str | None]] = defaultdict(list)
    first: dict[int, dict[str, str]] = defaultdict(dict)
    quoted: dict[int, list[str]] = defaultdict(list)
    for q in c.execute("SELECT id, card_id, content_id, said_on, stance, withdrawn_at FROM card_citations"):
        person = c.execute("SELECT person_id FROM quote_states WHERE citation_id = ? ORDER BY id DESC", (q["id"],)).fetchone()[0]
        if q["withdrawn_at"] or q["card_id"] not in active or not within(q["said_on"]):
            continue
        quoted[q["card_id"]].append(q["said_on"])
        items["from", f"card:{q['card_id']}", f"content:{q['content_id']}"].append(q["said_on"])
        if person and q["stance"] != "disputes":
            who = lead(people, person)
            items["said", f"person:{who}", f"card:{q['card_id']}"].append(q["said_on"])
            first[q["card_id"]][who] = min(first[q["card_id"]].get(who, "9999"), q["said_on"])
    for card, days in quoted.items():
        for term in active[card]:
            items["about", f"card:{card}", f"term:{term}"] += days
    for r in c.execute("SELECT * FROM card_links"):
        a, b = r["from_card"], r["to_card"]
        if a in quoted and b in quoted:
            if r["relation"] in ("related", "contradicts"):
                a, b = min(a, b), max(a, b)
            items[r["relation"], f"card:{a}", f"card:{b}"].append(r["created_at"][:10])
    for r in c.execute("SELECT * FROM sources WHERE person_id IS NOT NULL").fetchall():
        links = [x[0] for x in c.execute("SELECT match_status FROM person_appearances WHERE person_id = ? AND source_id = ? AND content_id IS NULL", (r["person_id"], r["id"]))]
        texts = [x[0] and x[0][:10] for x in c.execute("SELECT published_at FROM contents WHERE source_id = ?", (r["id"],))]
        if when != Period():
            texts = [t for t in texts if t and within(t)]
        if "confirmed" in links and (texts or when == Period()):
            items["owns", f"person:{lead(people, r['person_id'])}", f"source:{r['id']}"] = texts
    for said in first.values():
        for p in said:
            for q in said:
                if p < q:
                    items["agrees", f"person:{p}", f"person:{q}"].append(max(said[p], said[q]))
    for x in c.execute("SELECT * FROM contradictions").fetchall():
        a, b = lead(merged, x["card_a"]), lead(merged, x["card_b"])
        if a != b and c.execute("SELECT state FROM contradiction_moves WHERE contradiction_id = ? ORDER BY id DESC", (x["id"],)).fetchone()[0] == "open":
            pairs: dict[tuple[str, str], str] = {}
            for p, day in first[a].items():
                for q, other in first[b].items():
                    if p != q:
                        pair = min(p, q), max(p, q)
                        pairs[pair] = min(pairs.get(pair, "9999"), max(day, other))
            for (p, q), day in pairs.items():
                items["disagrees", f"person:{p}", f"person:{q}"].append(day)
    return {edge: (len(days), min((d for d in days if d), default=None)) for edge, days in items.items()}


def number(node: str) -> tuple[str, Any]:
    type_, _, i = node.partition(":")
    return type_, int(i) if type_ == "card" else i


def expected(all_: dict[tuple[str, str, str], tuple[int, str | None]], root: str, depth: int, limit: int, counted: int = graph.COUNTED) -> tuple[list[str], list[Any], bool, int, bool]:
    nodes, taken = [root], {}
    for _ in range(depth):
        here, best = set(nodes), {}
        for (kind, a, b), (n, since) in all_.items():
            if a in here or b in here:
                taken[kind, a, b] = n, since
                for end in {a, b} - here:
                    best[end] = max(best.get(end, 0), n)
        nodes += sorted(best, key=lambda i: (-best[i], number(i)))
    kept = set(nodes[:limit])
    lines = sorted((-n, number(a), number(b), kind, a, b, since) for (kind, a, b), (n, since) in taken.items() if a in kept and b in kept)
    return nodes[:limit], [{"a": a, "b": b, "kind": kind, "n": -n, "since": since} for n, _, _, kind, a, b, since in lines], len(nodes) > limit, min(len(nodes), counted), len(nodes) > counted


WHO = st.sampled_from((None, "ada", "ben", "cleo", "dora"))
CARD = st.integers(0, 4)
STEP = st.one_of(
    st.tuples(st.just("quote"), CARD, WHO, st.booleans(), st.sampled_from((None, "2024", "2025-10", "2025-12-30")), st.booleans()),
    st.tuples(st.just("quote"), CARD, WHO, st.just(False), st.just(None), st.booleans()),
    st.tuples(st.just("live"), st.integers(0, 30), st.booleans()), st.tuples(st.just("stance"), st.integers(0, 30), st.sampled_from(("supports", "disputes"))), st.tuples(st.just("link"), CARD, CARD, st.sampled_from(graph.LINKS)), st.tuples(st.just("link"), CARD, CARD, st.just("contradicts")),
    st.tuples(st.just("decide"), st.integers(1, 3), st.sampled_from(("open", "explained", "withdrawn"))), st.tuples(st.just("merge"), WHO, WHO), st.tuples(st.just("undo"), st.integers(1, 3)),
    st.tuples(st.just("one"), CARD, CARD), st.tuples(st.just("retire"), CARD), st.tuples(st.just("status"), WHO, st.sampled_from(("confirmed", "needs_review", "rejected"))),
    st.tuples(st.just("source"), WHO, st.integers(1, 9), st.sampled_from((None, "confirmed", "needs_review"))), st.tuples(st.just("terms"), CARD, st.sets(st.sampled_from(TERMS), min_size=1)), st.tuples(st.just("wait"), st.integers(1, 40)))


def play(w: World, steps: list[Any]) -> None:
    made = [terms(w, w.card(who), *names) for who, names in zip(("ada", "ben", "cleo", "ada", None), (TERMS[:2], TERMS[1:3], TERMS[:1], TERMS[2:], TERMS[3:]))]
    for what, *args in steps:
        try:
            if what == "quote" and w.status(made[args[0]]) == "active":
                again = w.conn.execute("SELECT 1 FROM card_citations WHERE card_id = ? AND content_id = 'web:text-1'", (made[args[0]],)).fetchone()
                w.quote(made[args[0]], args[1], args[2], published=args[3], cid="web:text-1" if args[4] and not again else None)
            elif what == "live":
                w.change(args[0] % w.conn.execute("SELECT COUNT(*) FROM card_citations").fetchone()[0] + 1, live=args[1])
            elif what == "stance":
                w.change(args[0] % w.conn.execute("SELECT COUNT(*) FROM card_citations").fetchone()[0] + 1, stance=args[1])
            elif what == "link":
                cards.link_cards(w.conn, made[args[0]], made[args[1]], args[2], "read both", 1)
            elif what == "decide":
                w.decide(args[0], args[1], *(("in calm markets", "on news") if args[1] == "explained" else ()))
            elif what == "merge" and None not in args:
                person_merge.merge(w.conn, *args, 1, "owner")
            elif what == "undo":
                person_merge.undo(w.conn, args[0], 1, "owner")
            elif what == "one":
                cards.merge_cards(w.conn, made[args[0]], made[args[1]], "the same", 1)
            elif what == "retire":
                cards.retire_card(w.conn, made[args[0]], "old", 1)
            elif what == "status":
                w.conn.execute("UPDATE person_appearances SET match_status = ? WHERE person_id = ?", (args[1], args[0]))
            elif what == "source":
                source(w, args[0] and persons.resolve_id(w.conn, args[0]), f"web:text-{args[1]}", owner=args[2])
            elif what == "terms" and w.status(made[args[0]]) == "active":
                terms(w, made[args[0]], *sorted(args[1]))
            elif what == "wait":
                w.wait(args[0])
        except CliError as e:
            assert e.code in ("CONFLICT", "NOT_FOUND", "VALIDATION_ERROR", "NEEDS_REVIEW"), e


def test_the_graph_is_the_one_of_all_rows_after_any_history(monkeypatch):
    @every(st.tuples(st.lists(STEP, min_size=5, max_size=30), st.integers(1, 25), st.integers(1, 30), st.sampled_from((Period(), Period(), Period("2025-01-01"), Period(None, "2025-12-31"), Period("2025-10-31", "2026-01-01")))), at_once=1)
    def check(steps, limit, counts, when):
        with monkeypatch.context() as m:
            w = World(m)
            play(w, steps)
            all_ = model(w, when)
            roots = {end for _, a, b in model(w, Period()) for end in (a, b) if not end.startswith("source:")}
            for root in sorted(roots):
                for depth in (1, 2):
                    for most, counted, shown, at_once in ((500, graph.COUNTED, graph.MOST, graph.AT_ONCE), (limit, counts, limit, 2)):  # small numbers, so that a small store is over them
                        with monkeypatch.context() as m:
                            m.setattr(graph, "COUNTED", max(counts, limit) if counted == counts else counted)
                            m.setattr(graph, "MOST", max(shown, most))
                            m.setattr(graph, "AT_ONCE", at_once)
                            got = graph.graph(w.conn, root, depth, most, when, w.now())
                            assert (ids(got), got["edges"], got["cut"], got["total"], got.get("more", False)) == expected(all_, root, depth, most, graph.COUNTED), (root, depth, most, graph.COUNTED)
                            assert "more" not in got or got["more"] is True
                        assert {n["id"]: n["value"] for n in got["nodes"]} == {i: w.value(number(i)[1]) if i.startswith("card:") else None for i in ids(got)}
            w.close()

    check()


# --- month by month -------------------------------------------------------------------------------------------------------------

def test_the_months_of_a_card(w):
    a = w.card("ada", published="2020")  # it counts from January 2026 on, whenever it was said
    first = w.quote(a, "ben")
    w.wait(40)  # 10 February
    b = w.card("cleo")
    w.contradict(a, b)
    w.quote(a, "dora", against=True)
    w.wait(60)  # 11 April
    w.change(first, live=False)
    got = graph.timeline(w.conn, f"card:{a}", w.now())
    assert got["node"] == ask(w, f"card:{a}")["nodes"][0]
    assert got["months"] == [{"month": "2026-01", "for": 2, "against": 0, "support": 71}, {"month": "2026-02", "for": 0, "against": 2, "support": 45},
                             {"month": "2026-03", "for": 0, "against": 0, "support": 45}, {"month": "2026-04", "for": 0, "against": 0, "support": 33}]
    assert [m["support"] for m in got["months"]] == [w.value(a, d) for d in ("2026-01-31", "2026-02-28", "2026-03-31", "2026-04-11")]


def test_a_quote_whose_side_is_corrected_is_new_on_the_other_side(w):
    a = w.card("ada")
    quote = w.quote(a, "ben")
    w.wait(40)
    w.change(quote, stance="disputes")
    assert [(m["month"], m["for"], m["against"], m["support"]) for m in graph.timeline(w.conn, f"card:{a}", w.now())["months"]] == [("2026-01", 2, 0, 75), ("2026-02", 0, 1, 50)]


def test_the_months_of_the_others(w):
    a, b = terms(w, w.card("ada"), "ma_10"), terms(w, w.card("ben"), "ma_10")
    w.wait(40)
    w.quote(a, "ben")
    w.quote(b, "ada", against=True)
    w.wait(300)
    got = graph.timeline(w.conn, "term:ma_10", w.now())["months"]
    assert len(got) == 12 and got[-1]["month"] == "2026-12"
    assert got[0] == {"month": "2026-01", "for": 2, "against": 0, "cards": [{"id": f"card:{a}", "support": 66, "before": None}, {"id": f"card:{b}", "support": 66, "before": None}], "changed": 2}
    assert got[1] == {"month": "2026-02", "for": 1, "against": 1, "cards": [{"id": f"card:{b}", "support": 50, "before": 66}, {"id": f"card:{a}", "support": 75, "before": 66}], "changed": 2}
    assert all(m["for"] == m["against"] == m["changed"] == 0 and m["cards"] == [] for m in got[2:])
    ada = graph.timeline(w.conn, "person:ada", w.now())["months"]
    assert [(m["for"], m["against"]) for m in ada[:2]] == [(1, 0), (0, 1)]
    text = graph.timeline(w.conn, "content:web:text-1", w.now())["months"]
    assert (text[0]["for"], sum(m["for"] + m["against"] for m in text)) == (1, 1)
    w.conn.execute("INSERT INTO persons (id, canonical_name) VALUES ('new', 'Nobody Yet')")
    assert graph.timeline(w.conn, "person:new", w.now())["months"] == []


def test_a_circle_of_merges_in_a_damaged_file_hangs_nobody(w):
    """No command makes one (MRG-R4). Whoever follows the merges stops where they began, as `persons.resolve_id` does."""
    a, b = terms(w, w.card("ada"), "ma_10"), w.card("ben")
    number = person_merge.merge(w.conn, "ada", "ben", None, "owner")["merge_id"]
    w.conn.execute("UPDATE persons SET status = 'merged', merged_into = 'ada' WHERE id = 'ben'")
    w.conn.executemany("UPDATE vocabulary SET status = 'merged', merged_into = ? WHERE term = ?", [("ma_20", "ma_10"), ("ma_10", "ma_20")])
    w.conn.executemany("UPDATE knowledge_cards SET merged_into = ? WHERE id = ?", [(b, a), (a, b)])

    def late(*_: Any) -> None:
        raise TimeoutError("it goes round and round")
    before = signal.signal(signal.SIGALRM, late)
    signal.alarm(10)
    try:
        assert support.leads(w.conn, "persons", ["ada", "ben", "cleo", None]) == {p: persons.resolve_id(w.conn, p) for p in ("ada", "ben", "cleo")}
        assert w.value(a) is not None
        for node in (f"card:{a}", "person:ada", "term:ma_10"):
            assert node in ids(ask(w, node, 2)) and graph.timeline(w.conn, node, w.now())
        assert person_merge.undo(w.conn, number, None, "owner")["status"] == "undone"
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, before)


def test_every_month_says_what_card_get_says_of_its_last_day(monkeypatch):
    @every(st.tuples(st.lists(STEP, min_size=5, max_size=30)), at_once=1)
    def check(steps):
        with monkeypatch.context() as m:
            w = World(m)
            play(w, steps)
            for (card,) in w.conn.execute("SELECT id FROM knowledge_cards WHERE status = 'active'").fetchall():
                months = graph.timeline(w.conn, f"card:{card}", w.now())["months"]
                ends = [min(date(int(x["month"][:4]), int(x["month"][5:]), monthrange(int(x["month"][:4]), int(x["month"][5:]))[1]), w.day) for x in months]
                assert [x["support"] for x in months] == [w.value(card, str(d)) for d in ends] and ends[-1] == w.day
                history = support.histories(w.conn, [card])[card]
                sides = [Counter({(q.quote, q.against) for q in support.counted(*history, d.toordinal())}) for d in ends]
                new = [now - before for before, now in zip([Counter(), *sides], sides)]
                assert [(x["for"], x["against"]) for x in months] == [(sum(not a for _, a in n), sum(a for _, a in n)) for n in new]
            w.close()

    check()
