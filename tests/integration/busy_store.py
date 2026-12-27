"""A store with one busy person, one busy term and one busy card, the same on every computer, and what the graph of b7a5b21 answered about it (FSH-24).

    python -m tests.integration.busy_store          # with the fsh package of b7a5b21 first on the path: writes `busy_graph.json`

The answers are never written again from newer code: a difference is a bug. All names and texts are invented."""

from __future__ import annotations

import hashlib
import json
import random
import sqlite3
from pathlib import Path
from typing import Any

from fsh.core import graph, migrations

ANSWERS = Path(__file__).with_name("busy_graph.json")
TODAY = "2026-12-26T00:00:00Z"
CARDS, PEOPLE, TERMS, TEXTS = 1500, 60, 80, 700
BUSY = "person:p-01", "term:t_01", "card:1"


def store(seed: int = 24, cards: int = CARDS) -> sqlite3.Connection:
    """Merged people and cards, quotes that are taken back or against, people of whom it is not settled, open and settled contradictions; many edges are equally strong."""
    rng = random.Random(seed)
    pick = lambda n: int(rng.random() * n)  # noqa: E731 - the same numbers in every version of Python
    conn = sqlite3.connect(":memory:", isolation_level=None)
    conn.row_factory = sqlite3.Row
    migrations.migrate(conn)
    conn.execute("BEGIN")
    conn.execute("INSERT OR IGNORE INTO agent_runs (id, skill, harness, model) VALUES (1, 'test', 'test', 'none')")
    people, terms = [f"p-{i:02d}" for i in range(PEOPLE)], [f"t_{i:02d}" for i in range(TERMS)]
    conn.executemany("INSERT INTO vocabulary (term, label, facet) VALUES (?, ?, 'concept')", [(t, t.replace("_", " ")) for t in terms])
    conn.executemany("INSERT INTO persons (id, canonical_name) VALUES (?, ?)", [(p, f"Person {p}") for p in people])
    conn.executemany("INSERT INTO sources (id, platform, kind, title, person_id) VALUES (?, 'web', 'site', ?, ?)", [(f"web:site-{i}", f"Site {i}", people[i % PEOPLE]) for i in range(PEOPLE + 20)])
    day = lambda: f"20{22 + pick(4)}-{1 + pick(12):02d}-{1 + pick(28):02d}"  # noqa: E731
    texts = [(f"web:{i:05d}", f"Text {i}", f"web:site-{pick(PEOPLE + 20)}", f"{day()}T00:00:00Z") for i in range(TEXTS)]
    conn.executemany("INSERT INTO contents (id, platform, content_type, title, source_id, published_at, fetch_method) VALUES (?, 'web', 'article', ?, ?, ?, 'test')", texts)
    conn.executemany("INSERT INTO person_appearances (person_id, source_id, role, match_status) VALUES (?, ?, 'owner', ?)",
                     [(people[i % PEOPLE], f"web:site-{i}", "needs_review" if i % 11 == 10 else "confirmed") for i in range(PEOPLE + 20)])
    quotes, spoken = [], set()
    for card in range(1, cards + 1):
        names = list(dict.fromkeys([terms[1]] * (rng.random() < 0.6) + [terms[pick(TERMS)] for _ in range(1 + pick(3))]))
        conn.execute("INSERT INTO knowledge_cards (id, card_version, kind, domain, category, subject, claim, conditions_json, action, horizon, terms_json, evidence_level, transformer_version, produced_by, run_id) "
                     "VALUES (?, 1, 'rule', 'trading_strategy', 'concept', ?, 'invented', '[]', 'NONE', 'n/a', ?, 'claimed', 'test', 'test', 1)", (card, f"claim {card}", json.dumps(names)))
        for k in range(12 if card == 1 else 1 + pick(3)):
            who, text = people[1] if rng.random() < 0.5 else people[pick(PEOPLE)], pick(TEXTS)
            quotes.append((card, texts[text][0], k, None if rng.random() < 0.04 else who, "disputes" if rng.random() < 0.08 else "supports", day(), "2026-01-01T00:00:00Z" if k and rng.random() < 0.1 else None))
            spoken.add((who, texts[text][0]))
    conn.executemany("INSERT OR IGNORE INTO person_appearances (person_id, content_id, role, match_status) VALUES (?, ?, 'author', ?)", [(p, c, "needs_review" if pick(16) == 0 else "confirmed") for p, c in sorted(spoken)])
    conn.executemany("INSERT INTO card_citations (card_id, content_id, segment_seq, person_id, quote, stance, said_on, withdrawn_at, run_id) VALUES (?, ?, ?, ?, 'invented', ?, ?, ?, 1)", quotes)
    link = "INSERT OR IGNORE INTO card_links (from_card, to_card, relation, created_at, run_id) VALUES (?, ?, ?, ?, 1)"
    pairs = [(1 if i < 60 else 1 + pick(cards), 1 + pick(cards), graph.LINKS[pick(5)], f"{day()}T00:00:00Z") for i in range(cards)]
    conn.executemany(link, [p for p in pairs if p[0] != p[1]])
    conn.execute("INSERT INTO contradictions (card_a, card_b) SELECT DISTINCT MIN(from_card, to_card), MAX(from_card, to_card) FROM card_links WHERE relation = 'contradicts' ORDER BY 1, 2")
    conn.execute("INSERT INTO contradiction_moves (contradiction_id, state, by, reason) SELECT id, IIF(id % 4 = 0, 'explained', 'open'), 'agent', 'test' FROM contradictions ORDER BY id")
    for src, dst in ((7, 1), (8, 7), (9, 10), (50, 51)):  # the second leads through the first to the busy person
        conn.execute("UPDATE persons SET status = 'merged', merged_into = ? WHERE id = ?", (people[dst], people[src]))
    for i in range(12):
        conn.execute("UPDATE knowledge_cards SET status = 'merged', merged_into = ? WHERE id = ?", (1 + i, cards - i)) if i % 2 else conn.execute("UPDATE knowledge_cards SET status = 'retired' WHERE id = ?", (cards - i,))
    conn.execute("COMMIT")
    return conn


def questions() -> list[tuple[str, int, int, str | None, str | None]]:
    nodes = [*BUSY, "person:p-08", "person:p-02", "person:p-10", "person:p-51", "person:p-59", "term:t_02", "term:t_77", f"card:{CARDS - 1}", "card:2", "card:700", "content:web:00001", "content:web:00500"]
    out = [(node, depth, limit, None, None) for node in nodes for depth in (1, 2) for limit in (500, 40)]
    out += [(node, 2, limit, *when) for node in (*BUSY, "person:p-02", "card:2") for limit in (500, 7) for when in (("2024-01-01", None), (None, "2023-06-30"), ("2024-03-01", "2024-05-31"))]
    return out + [(node, 2, limit, None, None) for node in BUSY for limit in (1, 2, 100, 499)]


def said(conn: sqlite3.Connection, question: tuple[str, int, int, str | None, str | None]) -> dict[str, Any]:
    node, depth, limit, first, last = question
    got = graph.graph(conn, node, depth, limit, graph.period(first, last, TODAY), TODAY)
    exact = json.dumps([[n["id"], n["label"], n["value"]] for n in got["nodes"]] + [[e["a"], e["b"], e["kind"], e["n"], e["since"]] for e in got["edges"]])
    return {"question": list(question), "nodes": len(got["nodes"]), "edges": len(got["edges"]), "cut": got["cut"], "total": got["total"], "last": got["nodes"][-1]["id"], "exact": hashlib.sha256(exact.encode()).hexdigest()}


if __name__ == "__main__":
    print(graph.__file__)
    ANSWERS.write_text("[\n" + ",\n".join(json.dumps(said(conn, q)) for conn in [store()] for q in questions()) + "\n]\n", encoding="utf-8")
