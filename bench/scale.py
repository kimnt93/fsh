"""Speed of search at full size, on invented data (specs/10-semantic-search.md, docs/search.md).

    python bench/scale.py --size L --check            every row of the table; exit 1 when a target is missed
    python bench/scale.py --size L --check graph      only the rows whose name starts with "graph" (several: graph,people)

It writes its own database (seeded, no real text, person or address), measures the whole `search.search` with the query embedding
included, and removes the database again. `--dir FOLDER` keeps it there and uses it again. Run size L under a memory limit:
`systemd-run --user --scope -p MemoryMax=4G -p MemorySwapMax=0 python bench/scale.py --size L --check`.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import resource
import shutil
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Callable, NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class Size(NamedTuple):
    cards: int
    segments: int
    contents: int
    persons: int
    rounds: int


SIZES = {"S": Size(400, 2_000, 60, 25, 3), "M": Size(20_000, 100_000, 2_000, 500, 7), "L": Size(200_000, 1_000_000, 20_000, 5_000, 15)}
SEED = 20261225
BUILT = 4  # goes up when `build` changes, so that a kept database is made again
WORDS_PER_SEGMENT = 40
# Words with a known share of the segments, beside a natural mix: six ordinary query words, together in 22 % of the segments, and five very
# common ones, together in 75 %: the two cases of the plan (221,611 and 749,428 of 1,000,000). A shorter text holds each less often.
ORDINARY = {"quarnel": 0.002, "vostrim": 0.008, "tellacor": 0.02, "brindal": 0.055, "mosquen": 0.07, "lanteric": 0.09}
COMMON = {"dravilon": 0.42, "sentoria": 0.33, "kelmaru": 0.20, "ostavine": 0.14, "purelth": 0.08}
ONE_PERSON = "person-one"
ONE_PERSON_TEXTS = 4
TERMS = 400
HUB_LINKS = 25
PAGES_EACH = 3  # of every person: a stored page that is linked to them, and that links to three accounts and seven other pages
MANY = 0.05, 0.01  # the share of the cards that carry the first term, and of those that one person has said: somebody and something is always everywhere


# --- the invented database ------------------------------------------------------------------------------

def _word_list(rng: Any, n: int) -> list[str]:
    syllables = [c + v for c in "bdfgklmnprstvz" for v in "aeiou"]
    words: dict[str, None] = {}
    while len(words) < n:
        words.setdefault("".join(rng.choice(syllables, size=int(rng.integers(2, 5)))))
    return list(words)


def _texts(rng: Any, words: Any, shares: Any, n: int, length: int, planted: dict[str, float]) -> list[str]:
    """`n` texts of about `length` words from the natural mix; each planted word is in its share of them, once, at any place."""
    import numpy as np
    draws = words[np.searchsorted(shares, rng.random((n, length)))]
    lengths = rng.integers(length // 2, length + 1, size=n)
    hit = {w: rng.random(n) < 1 - (1 - p) ** (length / WORDS_PER_SEGMENT) for w, p in planted.items()}
    at = rng.integers(0, length // 2, size=(n, max(len(planted), 1)))
    out = []
    for i in range(n):
        row = draws[i, :lengths[i]].tolist()
        for j, (w, h) in enumerate(hit.items()):
            if h[i]:
                row.insert(int(at[i, j]), w)
        out.append(" ".join(row))
    return out


def build(path: Path, size: Size, model: str, dim: int) -> None:
    import numpy as np
    from fsh.core import migrations, persons
    from fsh.core.db import connect
    rng, more = np.random.default_rng(SEED), np.random.default_rng(SEED + 1)  # `more`: what only the graph needs, so that the rest stays the same
    conn = connect(path)
    conn.execute("PRAGMA synchronous = OFF")
    migrations.migrate(conn)
    words = np.array(_word_list(rng, 20_000), dtype=object)
    weight = 1.0 / (np.arange(len(words)) + 50.0)
    shares = np.cumsum(weight / weight.sum())
    shares[-1] = 1.0
    planted = {**ORDINARY, **COMMON}

    def text(n: int, length: int, only: dict[str, float] = planted) -> list[str]:
        return _texts(rng, words, shares, n, length, only)

    conn.execute("BEGIN")
    conn.execute("INSERT OR IGNORE INTO agent_runs (id, skill, harness, model) VALUES (1, 'bench', 'bench', 'none')")
    terms = [f"term_{w}" for w in words[-TERMS:]]
    conn.executemany("INSERT INTO vocabulary (term, label, facet) VALUES (?, ?, 'concept')", [(t, t.replace("_", " ")) for t in terms])
    people = [ONE_PERSON] + [f"person-{i}" for i in range(1, size.persons)]
    names = rng.choice(words, size=(size.persons, 2))
    conn.executemany("INSERT INTO persons (id, canonical_name, trading_style) VALUES (?, ?, ?)",
                     [(p, " ".join(names[i]).title(), s) for i, (p, s) in enumerate(zip(people, text(size.persons, 8)))])

    # contents and their texts; the last four belong to the one person, whose other texts hold no query word
    per = size.segments // size.contents
    owner = rng.integers(1, size.persons, size=size.contents)
    platforms = ["youtube", "reddit", "web", "podcast"]
    ids = [f"web:{i:08d}" for i in range(size.contents)]
    mine = set(range(size.contents - ONE_PERSON_TEXTS, size.contents))
    conn.executemany(
        "INSERT INTO contents (id, platform, content_type, title, person_id, published_at, language, process_status, fetch_method) VALUES (?, ?, 'article', ?, ?, ?, 'en', 'processed', 'bench')",
        [(c, platforms[i % 4], t, ONE_PERSON if i in mine else people[owner[i]], f"20{20 + i % 7}-0{1 + i % 9}-15T00:00:00Z") for i, (c, t) in enumerate(zip(ids, text(size.contents, 6)))])
    conn.executemany("INSERT INTO sources (id, platform, kind, title, person_id) VALUES (?, 'web', 'site', ?, ?)", [(f"web:site-{p}", f"Site of {p}", p) for p in people])
    conn.executemany("INSERT INTO person_appearances (person_id, source_id, role, match_status) VALUES (?, ?, 'owner', 'confirmed')", [(p, f"web:site-{p}") for p in people])
    conn.execute("UPDATE contents SET source_id = 'web:site-' || person_id")
    conn.execute("COMMIT")
    for start in range(0, size.contents, 500):
        block = range(start, min(start + 500, size.contents))
        body = text(len(block) * per, WORDS_PER_SEGMENT)
        rows = []
        for k, i in enumerate(block):
            part = body[k * per:(k + 1) * per]
            if i in mine:
                part = text(per, WORDS_PER_SEGMENT, {})
                part[per // 2] = " ".join([*text(1, WORDS_PER_SEGMENT, {}), *COMMON])
            rows += [(ids[i], s, t) for s, t in enumerate(part)]
        conn.execute("BEGIN")
        conn.executemany("INSERT INTO content_segments (content_id, seq, kind, locator_json, text) VALUES (?, ?, 'paragraph', '{}', ?)", rows)
        conn.execute("COMMIT")

    # cards with one or two quotes, links between them, rulebooks; the word index of the cards is filled in one go, not card by card
    triggers = conn.execute("SELECT name, sql FROM sqlite_master WHERE type = 'trigger' AND name IN ('cards_fts_ai', 'citations_fts_ai')").fetchall()
    conn.execute("BEGIN")
    for t in triggers:
        conn.execute(f"DROP TRIGGER {t['name']}")
    kinds = ["rule", "setup", "observation", "mechanism", "definition", "metric", "practice"]
    for start in range(0, size.cards, 10_000):
        n = min(10_000, size.cards - start)
        subject, claim, condition, alias, quote = text(n, 8), text(n, 20), text(n, 8), text(n, 4), text(n, 15)
        tags = rng.integers(0, TERMS, size=(n, 3))
        who, where = rng.integers(1, size.persons, size=(n, 2)), rng.integers(0, size.contents, size=(n, 2))
        two = rng.random(n) < 0.5
        tags[more.random(n) < MANY[0], 0] = 0
        who[more.random(n) < MANY[1], 0] = 1
        quotes = [(start + i + 1, int(where[i, k]), people[who[i, k]], quote[i]) for i in range(n) for k in range(2 if two[i] and where[i, 0] != where[i, 1] else 1)]
        conn.executemany("INSERT OR IGNORE INTO person_appearances (person_id, content_id, source_id, role, match_status) VALUES (?, ?, 'web:site-' || ?, 'author', ?)",
                         sorted({(p, ids[c], p, "confirmed" if c % 20 else "needs_review") for _, c, p, _ in quotes}))  # of one text in twenty nobody has settled who speaks
        conn.executemany(
            "INSERT INTO knowledge_cards (id, card_version, kind, domain, category, subject, claim, conditions_json, action, horizon, terms_json, aliases_json, evidence_level, "
            "transformer_version, produced_by, run_id) VALUES (?, 1, ?, 'trading_strategy', 'concept', ?, ?, ?, 'NONE', 'n/a', ?, ?, 'claimed', 'bench', 'bench', 1)",
            [(start + i + 1, kinds[i % 7], subject[i], claim[i], json.dumps([condition[i]]), json.dumps([terms[t] for t in tags[i]]), json.dumps([alias[i]])) for i in range(n)])
        conn.executemany("INSERT INTO card_citations (card_id, content_id, segment_seq, person_id, quote, said_on, run_id) VALUES (?, ?, 0, ?, ?, ?, 1)",
                         [(card, ids[c], p, q, f"20{20 + c % 7}-0{1 + c % 9}-15") for card, c, p, q in quotes])
    conn.execute("""INSERT INTO knowledge_cards_fts(rowid, subject, claim, conditions, terms, aliases, entities, quotes)
        SELECT k.id, k.subject, k.claim, (SELECT group_concat(value, ' ; ') FROM json_each(k.conditions_json)), (SELECT group_concat(value, ' ') FROM json_each(k.terms_json)),
               (SELECT group_concat(value, ' ; ') FROM json_each(k.aliases_json)), '', (SELECT group_concat(quote, ' ; ') FROM card_citations WHERE card_id = k.id) FROM knowledge_cards k""")
    for t in triggers:
        conn.execute(t["sql"])
    links = rng.integers(1, size.cards + 1, size=(size.cards * 3 // 2, 2))
    conn.executemany("INSERT OR IGNORE INTO card_links (from_card, to_card, relation, run_id) VALUES (?, ?, ?, 1)",
                     [(int(a), int(b), "contradicts" if i % 10 == 0 else "related") for i, (a, b) in enumerate(links) if a != b])
    hub = rng.integers(2, size.cards + 1, size=(HUB_LINKS, HUB_LINKS + 1))  # card 1: many neighbours, each with many of its own
    conn.executemany("INSERT OR IGNORE INTO card_links (from_card, to_card, relation, run_id) VALUES (?, ?, 'related', 1)",
                     [(int(a), int(b)) for near, *far in hub.tolist() for a, b in [(1, near), *((f, near) for f in far)] if a != b])
    conn.execute("INSERT INTO contradictions (card_a, card_b) SELECT DISTINCT MIN(from_card, to_card), MAX(from_card, to_card) FROM card_links WHERE relation = 'contradicts' ORDER BY 1, 2")
    conn.execute("INSERT INTO contradiction_moves (contradiction_id, state, by, reason) SELECT id, IIF(id % 4 = 0, 'explained', 'open'), 'agent', 'bench' FROM contradictions ORDER BY id")
    conn.executemany("INSERT INTO person_skills (person_id, skill_name, category, title, summary, content_markdown, source_card_ids_json, produced_by, run_id) VALUES (?, 'bench', 'overview', ?, ?, ?, '[1]', 'bench', 1)",
                     zip(people, text(size.persons, 6), text(size.persons, 20), text(size.persons, 200)))
    conn.execute("COMMIT")

    # vectors: random directions, not made by the model; their number and length are what counts here
    for kind, refs in (("card", range(1, size.cards + 1)), ("person", people), ("skill", range(1, size.persons + 1))):
        refs = [str(r) for r in refs]
        for start in range(0, len(refs), 10_000):
            part = refs[start:start + 10_000]
            m = rng.standard_normal((len(part), dim), dtype=np.float32)
            m /= np.linalg.norm(m, axis=1, keepdims=True)
            conn.execute("BEGIN")
            conn.executemany("INSERT INTO embeddings (kind, ref, model, dim, text_hash, vector) VALUES (?, ?, ?, ?, 'bench', ?)", [(kind, r, model, dim, v.tobytes()) for r, v in zip(part, m)])
            conn.execute("COMMIT")
    pages = [(persons.web_content_id(url := f"https://site-{i}.example/about"), url, people[i % size.persons], [*(f"https://x.com/of_{i}_{k}" for k in range(3)), *(f"https://site-{i}.example/{k}" for k in range(7))])
             for i in range(PAGES_EACH * size.persons)]
    conn.execute("BEGIN")
    conn.executemany("INSERT INTO contents (id, platform, content_type, url, links_json, process_status, fetch_method) VALUES (?, 'web', 'page', ?, ?, 'processed', 'bench')", [(i, url, json.dumps(links)) for i, url, _, links in pages])
    conn.executemany("INSERT INTO person_links (person_id, url, kind, evidence) VALUES (?, ?, 'website', 'bench')", [(p, url) for _, url, p, _ in pages])
    for i, _, _, links in pages:
        persons._index_page(conn, i, links)
    conn.execute("COMMIT")
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    conn.execute(f"PRAGMA user_version = {SEED + BUILT}")  # complete
    conn.close()


# --- what is measured -----------------------------------------------------------------------------------

class Row(NamedTuple):
    name: str
    target: float | None  # milliseconds, as the median; None: for information
    call: Callable[[], Any]
    show: Callable[[Any], str]
    right: Callable[[Any], bool] = lambda _: True
    rounds: int | None = None  # None: those of the size
    beside: Callable[[], Any] | None = None  # measured in the same rounds, for information: what the load of the computer does


# A word search as a whole command, by the size: ordinary words (one, six) and very common words. No target at size M.
COMMAND_TARGETS = {SIZES["S"]: (120, 120), SIZES["L"]: (250, 700)}
UPSERT_TARGETS = {SIZES["L"]: 100}  # one new person, whom the data tie to nobody
GRAPH_TARGETS = {SIZES["L"]: 100}  # two steps; at the other sizes only the answer is checked


def load() -> str:
    """How busy the computer is with everything that runs on it, in the last 1, 5 and 15 minutes."""
    return f"{', '.join(f'{x:.1f}' for x in os.getloadavg())} on {os.cpu_count()} processors"


def python_alone() -> None:
    subprocess.run([sys.executable, "-c", "pass"], stdin=subprocess.DEVNULL, capture_output=True, check=True, timeout=120)


def command(db: Path, provider: str, *words: str) -> dict[str, Any]:
    """The answer of `fsh …`, started as a user starts it in a new process, without the helper process."""
    env = {"PATH": "/usr/bin:/bin", "HOME": str(db.parent), "LANG": "C.UTF-8", "FSH_HOME": str(db.parent), "FSH_DB": str(db), "FSH_EMBED_PROVIDER": provider, "FSH_NO_DAEMON": "1",
           **{n: "" for n in ("FSH_RUN_ID", "FSH_UI", "FINSOCNET_ROOT", "FINSOCNET_HOME", "KNOWLEDGE_DB_PATH")}}  # an empty value also beats a `.env`
    p = subprocess.run([str(Path(sys.executable).with_name("fsh")), *words], env=env, cwd=db.parent, stdin=subprocess.DEVNULL, capture_output=True, timeout=120)
    return json.loads(p.stdout) if p.returncode == 0 else {"data": {"mode": f"exit code {p.returncode}", "total": 0}}


def measure(db: Path, size: Size, provider: str, chosen: str | None) -> bool:
    from fsh.core import embed, fts, graph, persons, search
    from fsh.core.db import connect
    conn = connect(db)
    sys.stdout.reconfigure(line_buffering=True)
    s = embed.settings()
    vectors = embed.Vectors(provider, s["model"], s["cache_dir"])
    order = random.Random(SEED)

    def ask(words: dict[str, float], **kw: Any) -> dict[str, Any]:
        """The words in another order each time: the same hits by words, and a query that has to be embedded again."""
        return search.search(conn, " ".join(order.sample(list(words), len(words))), vectors=vectors, **kw)

    def change() -> dict[str, Any]:
        conn.execute("UPDATE embeddings SET vector = vector WHERE kind = 'card' AND ref = ?", (str(order.randint(1, size.cards)),))
        return ask(ORDINARY)

    def without_list() -> dict[str, Any]:
        conn.execute("BEGIN")
        conn.execute("DELETE FROM common_words")
        try:
            return ask(COMMON)
        finally:
            conn.execute("ROLLBACK")

    def somebody_new() -> dict[str, Any]:
        """A person with two accounts and a page. They stay in the database, so each round, also of a later run, has another one."""
        n = conn.execute("SELECT MAX(rowid) FROM persons").fetchone()[0]
        return persons.upsert(conn, {"id": f"new-{n}", "canonical_name": f"Somebody New{n}", "homepage": f"https://new-{n}.example", "aliases": [{"alias": f"new_{n}", "platform": p} for p in ("x", "github")]}, 1)

    def mine(r: dict[str, Any]) -> set[str]:
        return {h["id"] for h in r["results"] if h["type"] == "contents" and h["meta"]["segment"] == middle}

    middle = size.segments // size.contents // 2  # the one text of each content that holds the words
    their = {r[0] for r in conn.execute("SELECT id FROM contents WHERE person_id = ?", (ONE_PERSON,))}
    total = lambda r: f"{r['total']} hits, {r['mode']}"  # noqa: E731
    by_words = lambda r: r["data"]["mode"] == "lexical" and r["data"]["total"] > 0  # noqa: E731
    by_command = lambda *words: lambda: command(db, provider, "search", " ".join(words), "--mode", "lexical")  # noqa: E731
    today = "2026-12-26T00:00:00Z"
    with_most = lambda sql: conn.execute(sql).fetchone()[0]  # noqa: E731
    count = "SELECT value FROM knowledge_cards, json_each(terms_json) GROUP BY value ORDER BY COUNT(*) DESC, value LIMIT 1"
    said = "SELECT person_id FROM card_citations GROUP BY person_id ORDER BY COUNT(*) DESC, person_id LIMIT 1"
    # The card with the most behind its neighbours: the cards on its terms, those of its people, and its links.
    crowd = """WITH t AS MATERIALIZED (SELECT value AS term, COUNT(*) AS n FROM knowledge_cards, json_each(terms_json) GROUP BY 1), p AS MATERIALIZED (SELECT person_id, COUNT(*) AS n FROM card_citations GROUP BY 1),
        behind(id, n) AS (SELECT k.id, t.n FROM knowledge_cards k, json_each(k.terms_json) j JOIN t ON t.term = j.value UNION ALL SELECT c.card_id, p.n FROM card_citations c JOIN p ON p.person_id = c.person_id
                          UNION ALL SELECT from_card, 1 FROM card_links UNION ALL SELECT to_card, 1 FROM card_links) SELECT id FROM behind GROUP BY id ORDER BY SUM(n) DESC, id LIMIT 1"""
    around = lambda node: lambda: graph.graph(conn, node, 2, 500, graph.Period(), today)  # noqa: E731
    shown = lambda r: f"{len(r['nodes'])} of {'more than ' if r.get('more') else ''}{r['total']:,} nodes, {len(r['edges'])} edges"  # noqa: E731

    def whole(r: dict[str, Any]) -> bool:
        there = {n["id"] for n in r["nodes"]}
        full = r["total"] == graph.COUNTED if "more" in r else r["total"] <= graph.COUNTED
        return 1 < len(there) <= 500 and full and r["cut"] is (r["total"] > 500) and len(there) == min(500, r["total"]) and all(e["a"] in there and e["b"] in there for e in r["edges"])

    ordinary, common = COMMAND_TARGETS.get(size, (None, None))
    rows = [
        Row("words: ordinary, whole search", 250, lambda: ask(ORDINARY), total, lambda r: r["mode"] == "hybrid" and r["total"] > 0),
        Row("common: very common words, whole search", 700, lambda: ask(COMMON), total, lambda r: r["mode"] == "hybrid" and r["total"] > 0),
        Row("person: the same, only one person's texts", None, lambda: ask(COMMON, filters={"person_id": [ONE_PERSON]}), lambda r: f"{len(mine(r) & their)} of {ONE_PERSON_TEXTS} texts",
            lambda r: mine(r) == their and len(their) == ONE_PERSON_TEXTS),
        Row("people: list 100 with counts", 60, lambda: persons.list_persons(conn, limit=100), lambda r: f"{len(r)} people", lambda r: len(r) == min(100, size.persons)),
        Row("upsert: `person upsert` of somebody new", UPSERT_TARGETS.get(size), somebody_new, lambda r: f"{r['status']}, {r['aliases_added']} accounts", lambda r: r["status"] == "created"),
        Row("graph: two steps from the busiest card", GRAPH_TARGETS.get(size), around(f"card:{with_most(crowd)}"), shown, whole),
        Row("graph: two steps from the busiest person", GRAPH_TARGETS.get(size), around(f"person:{with_most(said)}"), shown, whole),
        Row("graph: two steps from the busiest term", GRAPH_TARGETS.get(size), around(f"term:{with_most(count)}"), shown, whole),
        Row("graph: usual: two steps from a card with many links", GRAPH_TARGETS.get(size), around("card:1"), shown, whole),
        Row("graph: usual: two steps from the next person *", GRAPH_TARGETS.get(size), around(f"person:{with_most(f'{said} OFFSET 1')}"), shown, whole),
        Row("graph: usual: two steps from the next term *", GRAPH_TARGETS.get(size), around(f"term:{with_most(f'{count} OFFSET 1')}"), shown, whole),
        Row("graph: info: timeline of the next term *", None, lambda: graph.timeline(conn, f"term:{with_most(f'{count} OFFSET 1')}", today), lambda r: f"{len(r['months'])} months", lambda r: bool(r["months"])),
        Row("command: word search, new process, one word", ordinary, by_command("vostrim"), lambda r: total(r["data"]), by_words, 25, python_alone),
        Row("command: word search, new process, six words", ordinary, by_command(*ORDINARY), lambda r: total(r["data"]), by_words, 25, python_alone),
        Row("command: word search, new process, common words", common, by_command(*COMMON), lambda r: total(r["data"]), by_words, 25, python_alone),
        Row("info: ordinary words after one changed vector", None, change, total),
        Row("info: common words, not counted before", None, without_list, total),
        Row("info: common words, a filter that leaves a quarter", None, lambda: ask(COMMON, filters={"platform": ["reddit"]}), total),
        Row("info: common words, cards of one kind", None, lambda: ask(COMMON, types=["cards"], filters={"kind": ["rule"]}), total),
    ]
    rows = [r for r in rows if not chosen or r.name.startswith(tuple(chosen.split(",")))]
    if not rows:
        raise SystemExit(f"no row starts with {chosen!r}")
    print(f"rows: {size.cards:,} cards, {size.segments:,} text segments, {size.contents:,} contents, {size.persons:,} people with {PAGES_EACH * size.persons:,} linked pages; database {db.stat().st_size / 1e9:.2f} GB")
    print("generated: every text, name and link (seeded). Card, person and rulebook vectors are random directions, not made by the model, so the hits by")
    print("meaning mean nothing here. Left out: vectors of text segments (optional) and a cold disk cache; the start of Python counts only in the rows `command`.")
    began = time.perf_counter()
    if fts.count_common_words(conn):
        print(f"common words counted, as `fsh kb embed sync` does: {(time.perf_counter() - began) * 1e3:,.0f} ms")
    if any(not r.name.startswith(("command", "people", "upsert", "graph")) for r in rows):
        began = time.perf_counter()
        ask(ORDINARY)
        print(f"first search, which loads {'the model ' + vectors.model if provider != 'hashing' else 'no model (hashing)'} and the vectors: {(time.perf_counter() - began) * 1e3:,.0f} ms; it is not in the rows below")
    print("* after the busiest one, which was made to be everywhere: one term on 5 % of all cards, one person who says 1 % of them")
    print(f"load average before: {load()}")
    print(f"\n{'row':52}{'median ms':>10}{'min ms':>9}{'rounds':>8}{'target':>8}  result")
    good = True
    for row in rows:
        times, results, beside = [], [], []
        for _ in range(row.rounds or size.rounds):
            if row.beside:
                began = time.perf_counter()
                row.beside()
                beside.append((time.perf_counter() - began) * 1e3)
            began = time.perf_counter()
            results.append(row.call())
            times.append((time.perf_counter() - began) * 1e3)
        ok = all(map(row.right, results)) and (row.target is None or statistics.median(times) <= row.target)
        good &= ok
        print(f"{row.name:52}{statistics.median(times):10.1f}{min(times):9.1f}{len(times):8}{row.target or '-':>8}  {row.show(results[-1])}{'' if ok else '  MISSED'}")
        if beside:
            print(f"{'  info: Python alone, in the same rounds':52}{statistics.median(beside):10.1f}{min(beside):9.1f}{len(beside):8}{'-':>8}")
    print(f"\npeak memory of this process: {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024:,.0f} MB; load average after: {load()}")
    conn.close()
    return good


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--size", choices=SIZES, default="S")
    p.add_argument("--check", nargs="?", const="", metavar="ROW", help="exit 1 when a target is missed; ROW: only the rows whose name starts so, several with commas")
    p.add_argument("--dir", type=Path, help="folder for the database, which stays there; default: a new one under TMPDIR or ~/.cache, removed at the end")
    p.add_argument("--provider", choices=["fastembed", "hashing"], default="fastembed", help="hashing: no model, for tests")
    p.add_argument("--build", action="store_true", help=argparse.SUPPRESS)
    a = p.parse_args(argv)
    from fsh.core import embed
    size = SIZES[a.size]
    if a.build:
        model, dim = (f"hashing-{embed.HASH_DIM}", embed.HASH_DIM) if a.provider == "hashing" else (embed.settings()["model"], len(embed.Vectors("fastembed", embed.settings()["model"], embed.settings()["cache_dir"]).embed(["x"])[0]))
        build(a.dir / "knowledge.db", size, model, dim)
        return 0
    base = Path(os.environ.get("TMPDIR") or Path.home() / ".cache")
    base.mkdir(parents=True, exist_ok=True)
    folder = a.dir or Path(tempfile.mkdtemp(prefix="fsh-scale-", dir=base))
    try:
        folder.mkdir(parents=True, exist_ok=True)
        db = folder / "knowledge.db"
        if not db.exists() or sqlite3.connect(db).execute("PRAGMA user_version").fetchone()[0] != SEED + BUILT:
            for f in folder.glob("knowledge.db*"):
                f.unlink()
            began = time.perf_counter()  # in a process of its own: its memory is not that of the search
            subprocess.run([sys.executable, __file__, "--build", "--size", a.size, "--dir", str(folder), "--provider", a.provider], check=True)
            print(f"database made in {time.perf_counter() - began:,.0f} s")
        good = measure(db, size, a.provider, a.check)
    finally:
        if not a.dir:
            shutil.rmtree(folder, ignore_errors=True)
    if a.check is not None:
        print("every target met" if good else "a target was MISSED")
    return 0 if good or a.check is None else 1


if __name__ == "__main__":
    sys.exit(main())
