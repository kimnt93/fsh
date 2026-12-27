"""The graph around somebody or something that is everywhere (FSH-24): the same nodes and edges as before it was made fast, and how far it counts."""

from __future__ import annotations

import json
import sqlite3
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import strategies as st

from fsh import run
from fsh.core import graph, migrations
from logic.every import every
from tests.integration import busy_store
from tests.integration.test_graph import edges, expected, ids, model

RECORDED = json.loads(busy_store.ANSWERS.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def busy():
    conn = busy_store.store()
    yield conn
    conn.close()


def test_the_shown_nodes_and_edges_are_those_of_the_code_before(busy):
    """The busiest person, term and card and a dozen others: depth 1 and 2, limits from 1 to 500, periods, merged people and cards."""
    assert [tuple(r["question"]) for r in RECORDED] == busy_store.questions() and sum(r["cut"] for r in RECORDED) > 50
    for r, question in zip(RECORDED, busy_store.questions()):
        assert busy_store.said(busy, question) == r, question


@pytest.mark.parametrize("counted", [500, 501, 700, 1002, 1300, 2305])
def test_where_the_count_ends_changes_no_node(busy, monkeypatch, counted):
    """Whatever `total` counts up to: the same nodes and edges, and the full number as long as it is not more."""
    monkeypatch.setattr(graph, "COUNTED", counted)
    for r in RECORDED:
        node, depth, limit, first, last = r["question"]
        got = graph.graph(busy, node, depth, limit, graph.period(first, last, busy_store.TODAY), busy_store.TODAY)
        assert (got["total"], got.get("more", False), got["cut"]) == (min(r["total"], counted), r["total"] > counted, r["cut"]), r["question"]
        assert busy_store.said(busy, tuple(r["question"]))["exact"] == r["exact"], r["question"]


# --- links that count more than the quotes of their card --------------------------------------------------------------------------------------

def put(conn: sqlite3.Connection, cards: dict[int, tuple[list[str], list[tuple[str, str | None, str]]]], links: list[tuple[int, int, str]]) -> None:
    """`cards`: the terms of each, and its quotes: text, person, day."""
    conn.executemany("INSERT INTO knowledge_cards (id, card_version, kind, domain, category, subject, claim, conditions_json, action, horizon, terms_json, evidence_level, transformer_version, produced_by, run_id) "
                     "VALUES (?, 1, 'rule', 'trading_strategy', 'concept', 'invented', 'invented', '[]', 'NONE', 'n/a', ?, 'claimed', 'test', 'test', 1)", [(i, json.dumps(terms)) for i, (terms, _) in cards.items()])
    conn.executemany("INSERT INTO card_citations (card_id, content_id, segment_seq, person_id, quote, said_on, run_id) VALUES (?, ?, ?, ?, 'invented', ?, 1)",
                     [(i, text, k, who, day) for i, (_, quotes) in cards.items() for k, (text, who, day) in enumerate(quotes)])
    conn.executemany("INSERT OR IGNORE INTO card_links (from_card, to_card, relation, run_id) VALUES (?, ?, ?, 1)", links)


WORDS = ("wide", "broad", "narrow", "lone")


@pytest.fixture(scope="module")
def bare():
    """No card yet: 700 texts, three people and four terms. It is not settled that the last of the people speaks in the first texts. Each test takes its cards back."""
    conn = sqlite3.connect(":memory:", isolation_level=None)
    conn.row_factory = sqlite3.Row
    migrations.migrate(conn)
    conn.execute("INSERT OR IGNORE INTO agent_runs (id, skill, harness, model) VALUES (1, 'test', 'test', 'none')")
    conn.executemany("INSERT INTO vocabulary (term, label, facet) VALUES (?, ?, 'concept')", [(t, t) for t in WORDS])
    conn.executemany("INSERT INTO persons (id, canonical_name) VALUES (?, ?)", [(p, p) for p in ("p-1", "p-2", "p-3")])
    conn.executemany("INSERT INTO contents (id, platform, content_type, title, fetch_method) VALUES (?, 'web', 'article', 'invented', 'test')", [(f"web:{i:05d}",) for i in range(700)])
    conn.executemany("INSERT INTO person_appearances (person_id, content_id, role, match_status) VALUES (?, ?, 'author', ?)",
                     [(p, f"web:{i:05d}", "needs_review" if p == "p-3" and i < 4 else "confirmed") for p in ("p-1", "p-2", "p-3") for i in range(7)])
    yield conn
    conn.close()


def test_a_card_shown_for_a_link_in_both_directions_keeps_its_edge_to_a_wide_term(bare):
    """704 cards with one quote each, and the last one stands behind 500 others of its term. Its link counts 2, so it is shown."""
    one = lambda i: [(f"web:{i % 700:05d}", None, "2025-01-01")]  # noqa: E731
    bare.execute("BEGIN")
    try:
        put(bare, {i: (["wide"], one(i)) for i in [*range(1000, 1700), 5000, 5002]} | {5001: (["lone"], one(5001))}, [(5000, 5001, "related"), (5001, 5002, "related"), (5002, 5001, "related")])
        got = graph.graph(bare, "card:5000", 2, 500, graph.Period(), busy_store.TODAY)
        assert (len(got["nodes"]), len(got["edges"])) == (500, 500)
        assert [e for e in edges(got) if "card:5002" in e] == [("related", "card:5001", "card:5002", 2), ("about", "card:5002", "term:wide", 1)]
        same(bare, "card:5000", 2, 500, graph.Period())
    finally:
        bare.execute("ROLLBACK")


def same(conn: sqlite3.Connection, root: str, depth: int, limit: int, when: graph.Period, all_: dict[Any, Any] | None = None) -> None:
    got = graph.graph(conn, root, depth, limit, when, busy_store.TODAY)
    asked = root, depth, limit, when
    assert (ids(got), got["edges"], got["cut"], got["total"], got.get("more", False)) == expected(all_ or model(SimpleNamespace(conn=conn), when), root, depth, limit, graph.COUNTED), asked


QUOTE = st.tuples(st.integers(1, 6).map("web:{:05d}".format), st.sampled_from((None, None, "p-1", "p-2", "p-3")), st.sampled_from(("2024-06-01", "2025-06-01")))
MANY = st.lists(st.tuples(st.lists(st.sampled_from(("wide", "wide", *WORDS)), min_size=1, max_size=3, unique=True), st.lists(QUOTE, min_size=1, max_size=3)), min_size=12, max_size=30)
LINK = st.tuples(st.integers(0, 29), st.integers(0, 29), st.sampled_from(("related", "related", "contradicts", "refines")), st.booleans())


def test_every_edge_is_there_whatever_links_and_terms_there_are(bare):
    """More cards on a term than get their edges, links in both directions, with and without a period, cut or not: the full answer against the slow model."""
    @every(st.tuples(MANY, st.lists(LINK, max_size=14), st.integers(2, 14), st.integers(0, 3), st.sampled_from((graph.Period(), graph.Period(), graph.Period("2025-01-01")))), at_once=1)
    def check(cards, links, limit, more, when):
        ends = [(a % len(cards) + 1, b % len(cards) + 1, kind, both) for a, b, kind, both in links]
        there = [link for a, b, kind, both in ends if a != b for link in ((a, b, kind), (b, a, kind))[:1 + both]]
        with pytest.MonkeyPatch.context() as m:
            m.setattr(graph, "MOST", limit + more)
            m.setattr(graph, "AT_ONCE", 3)
            bare.execute("BEGIN")
            try:
                put(bare, dict(enumerate(cards, 1)), there)
                all_ = model(SimpleNamespace(conn=bare), when)
                for root in sorted({f"card:{a}" for a, *_ in there} | {"card:1", "term:wide", "person:p-1", "content:web:00001"}):
                    for depth in (1, 2):
                        same(bare, root, depth, limit, when, all_)
            finally:
                bare.execute("ROLLBACK")

    check()


def on_one_term(cards: int) -> sqlite3.Connection:
    """So many cards on one term, all from one text and said by nobody, and one card on a longer word that the word index finds as well."""
    conn = busy_store.store(cards=20)
    conn.execute("BEGIN")
    conn.executemany("INSERT INTO vocabulary (term, label, facet) VALUES (?, ?, 'concept')", [("one_gap", "one gap"), ("one_gaps", "one gaps")])
    new = [(1000 + i, "one_gap" if i < cards else "one_gaps") for i in range(cards + 1)]
    conn.executemany("INSERT INTO knowledge_cards (id, card_version, kind, domain, category, subject, claim, conditions_json, action, horizon, terms_json, evidence_level, transformer_version, produced_by, run_id) "
                     "VALUES (?, 1, 'rule', 'trading_strategy', 'concept', 'invented', 'invented', '[]', 'NONE', 'n/a', ?, 'claimed', 'test', 'test', 1)", [(i, json.dumps([t])) for i, t in new])
    conn.executemany("INSERT INTO card_citations (card_id, content_id, segment_seq, quote, said_on, run_id) VALUES (?, 'web:00001', 0, 'invented', '2025-01-01', 1)", [(i,) for i, _ in new])
    conn.execute("COMMIT")
    return conn


@pytest.mark.parametrize("nodes", [4_999, 5_000, 5_001])
def test_the_count_is_exact_up_to_5000(nodes):
    assert graph.COUNTED == 5_000
    for depth, others in ((1, 1), (2, 2)):  # the term, and with two steps the text
        conn = on_one_term(nodes - others)
        got = graph.graph(conn, "term:one_gap", depth, 500, graph.Period(), busy_store.TODAY)
        assert (got["total"], got.get("more"), got["cut"], len(got["nodes"])) == (min(nodes, 5_000), True if nodes > 5_000 else None, True, 500)
        assert [n["id"] for n in got["nodes"]] == ["term:one_gap", *(f"card:{1000 + i}" for i in range(499))]
        conn.close()


def test_the_command_says_more_than_5000(tmp_path, monkeypatch, busy):
    """In the answer for programs `more`, and for both kinds of readers a line in words."""
    there = sqlite3.connect(tmp_path / "knowledge.db")
    busy.backup(there)
    there.close()
    monkeypatch.setattr(graph, "COUNTED", 1_000)

    def ask(*words: str, ui: bool = False) -> str:
        ctx = run.Ctx(str(tmp_path / "knowledge.db"), str(tmp_path), str(tmp_path), "", "", None, ui, 120, busy_store.TODAY, None)
        return run.run(["graph", *words], ctx).out

    many, few = (json.loads(ask(*words)) for words in (("person:p-01", "--depth", "2"), ("card:1488",)))
    assert (many["data"]["total"], many["data"]["more"], many["warnings"]) == (1_000, True, ["more than 1,000 nodes: `total` counts no further"])
    assert "more" not in few["data"] and few["warnings"] == [] and few["data"]["total"] == len(few["data"]["nodes"]) > 1
    assert "more than 1,000 nodes" in ask("person:p-01", "--depth", "2", ui=True) and "more than" not in ask("card:1488", ui=True)
