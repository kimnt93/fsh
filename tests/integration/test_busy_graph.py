"""The graph around somebody or something that is everywhere (FSH-24): the same nodes and edges as before it was made fast, and how far it counts."""

from __future__ import annotations

import json
import sqlite3
import pytest

from fsh import run
from fsh.core import graph
from tests.integration import busy_store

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
