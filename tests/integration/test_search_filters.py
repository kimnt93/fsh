"""Filters and words of the search against a slow, exact answer (accepted plan v2, "Done means" and FSH-03).

SRH-R5: a filter loses no hit, for every type and every mode: the hits are the first ones of what passes the filter.
SRH-R6: a filter that leaves at most 200 contents: all words are looked up in these; else a word in more than 5 % of all segments is left out while
        three rarer ones remain.
SRH-R7: the counts behind that rule are those of the index, or of a stored list that is at most a week and one segment in twenty behind.
SRH-R8: the fast word search gives the same rows in the same order as scoring every match.
"""

from __future__ import annotations

import math
import os
import random
import sqlite3
from pathlib import Path

import numpy as np
import pytest
from hypothesis import HealthCheck, example, given, settings, strategies as st

from fsh.core import cards, embed, fts, migrations, search
from fsh.core.db import connect, dumps
from fsh.core.runs import start_run

CASES = int(os.environ.get("LOGIC_CASES", "300")) // 3
ROOT = Path(__file__).resolve().parents[2]
SHARES = {"market": 0.4, "trend": 0.3, "price": 0.2, "volume": 0.12, "gamma": 0.04, "vega": 0.03, "carry": 0.02, "basis": 0.01}
FILLER = [f"filler{i}" for i in range(50)]
KINDS = ["rule", "observation", "metric"]
EVIDENCE = ["anecdotal", "claimed", "backtested", "audited"]
CATEGORIES = ["overview", "risk_and_sizing", "checklists"]
MODES = st.sampled_from(["lexical", "semantic", "hybrid", "auto"])
LIMITS = st.sampled_from([1, 5, 30, 5000])
QUERY = st.lists(st.sampled_from([*SHARES, "nowhere"]), min_size=1, max_size=9, unique=True)


def some(values):
    return st.lists(st.sampled_from(values), min_size=1, max_size=2, unique=True)


class Base:
    """A small base with more of each type than any ranking looks at (50, 100, 200 and 300)."""

    def __init__(self, path: Path) -> None:
        r = random.Random(3)
        self.conn = c = connect(path)
        migrations.migrate(c, ROOT / "migrations")
        start_run(c, "test", "pytest", "manual", "none")
        self.vectors = embed.Vectors("hashing", "", "")

        def text() -> str:
            words = r.choices(FILLER, k=r.randint(3, 12)) + [w for w, p in SHARES.items() if r.random() < p]
            r.shuffle(words)
            return " ".join(words)
        c.execute("BEGIN")
        # `few` has exactly 200 contents and `many` 201
        owners = ["few"] * 200 + ["many"] * 201 + ["p2"] * 30 + ["p3"] * 5
        for i in range(150):
            c.execute("INSERT INTO persons (id, canonical_name, trading_style, bio) VALUES (?, ?, ?, ?)", (f"p{i}", f"Person {i}", text(), text()))
        c.executemany("INSERT INTO persons (id, canonical_name) VALUES (?, ?)", [("few", "Few"), ("many", "Many")])
        self.contents, self.segments = {}, []
        for i, p in enumerate(owners):
            row = {"id": f"web:{i:04}", "person_id": p, "platform": ["web", "reddit", "youtube"][i % 3], "content_type": ["article", "thread"][i % 2],
                   "published_at": [f"2026-0{1 + i % 9}-10T08:00:00Z", None][i % 11 == 0], "language": ["en", "en-US", "EN"][i % 3], "process_status": ["processed", "new", "skipped_duplicate"][0 if i % 5 else i // 5 % 3]}
            c.execute(f"INSERT INTO contents (title, {', '.join(row)}) VALUES ('t'{', ?' * len(row)})", tuple(row.values()))
            self.contents[row["id"]] = row
            for s in range(1 + i % 3 + (40 if i == 5 else 0)):  # one long content, which could take all places
                t = text() if i != 5 else "market trend price"
                sid = c.execute("INSERT INTO content_segments (content_id, seq, kind, locator_json, text) VALUES (?, ?, 'paragraph', '{}', ?)", (row["id"], s, t)).lastrowid
                self.segments.append((sid, row["id"], s, t))
        self.cards = {}
        for i in range(1, 401):
            row = {"kind": r.choice(KINDS), "domain": "trading_strategy", "category": r.choice(["concept", "risk_and_sizing"]), "horizon": r.choice(["intraday", "swing_weeks"]),
                   "evidence_level": r.choice(EVIDENCE), "instruments_json": dumps(r.sample(["equities", "fx", "options"], r.randint(0, 2))), "status": "retired" if i % 7 == 0 else "active"}
            c.execute(f"INSERT INTO knowledge_cards (id, card_version, subject, claim, terms_json, transformer_version, produced_by, {', '.join(row)}) VALUES (?, 1, ?, ?, json_array('gap'), 'x', 'x'{', ?' * len(row)})", (i, text(), text(), *row.values()))
            who = r.sample(["p1", "p2", "p3", "few"], r.randint(0, 3))
            c.executemany("INSERT INTO card_citations (card_id, content_id, segment_seq, person_id, quote) VALUES (?, 'web:0001', ?, ?, 'q')", [(i, n, p) for n, p in enumerate(who)])
            self.cards[str(i)] = {**row, "persons": who}
        self.skills = {}
        for i in range(360):
            row = {"person_id": f"p{i % 4}", "category": CATEGORIES[i % 3]}
            sid = c.execute("INSERT INTO person_skills (person_id, category, skill_name, title, summary, content_markdown, source_card_ids_json, produced_by) VALUES (?, ?, ?, 'x', ?, 'x', '[1]', 'x')", (*row.values(), f"s{i}", text())).lastrowid
            self.skills[str(sid)] = row
        c.execute("COMMIT")
        self.vectors.sync(c, embed.KINDS)
        c.execute("UPDATE persons SET status = 'merged' WHERE CAST(substr(id, 2) AS INTEGER) % 40 = 9")  # their vectors are still there
        self.persons = [r[0] for r in c.execute("SELECT id FROM persons WHERE status = 'active'")]

    def ask(self, type_: str, words: list[str], mode: str, filters: dict, limit: int, fast: bool = False) -> list[dict]:
        with pytest.MonkeyPatch.context() as m:
            m.setattr(fts, "MANY_ROWS", 0 if fast else fts.MANY_ROWS)  # as in a base of more than 50,000 matches (SRH-R8)
            r = search.search(self.conn, " ".join(words), types=[type_], mode=mode, filters=filters, limit=limit, vectors=self.vectors)
        assert r["warnings"] == []
        return r["results"]

    def cosines(self, kind: str, words: list[str]) -> dict[str, float]:
        q = self.vectors.embed([" ".join(words)], query=True)[0]
        return {r[0]: float(np.frombuffer(r[1], dtype=np.float32) @ q) for r in self.conn.execute("SELECT ref, vector FROM embeddings WHERE kind = ? AND length(vector) > 0", (kind,))}


@pytest.fixture(scope="module")
def base(tmp_path_factory):
    b = Base(tmp_path_factory.mktemp("base") / "knowledge.db")
    yield b
    b.conn.close()


def check_first(hits: list[dict], want: set[str], limit: int, rule: str = "SRH-R5") -> list[str]:
    ids = [h["id"] for h in hits]
    assert len(ids) == len(set(ids)) == min(limit, len(want)), f"{rule}: {len(ids)} hits, {len(want)} pass the filter, limit {limit}"
    assert set(ids) <= want, f"{rule}: a hit that does not pass the filter"
    return ids


def check_closest(ids: list[str], cosines: dict[str, float]) -> None:
    """The best ones by meaning, in order; equal ones may stand in any order."""
    assert [cosines[i] for i in ids] == pytest.approx(sorted(cosines.values(), reverse=True)[:len(ids)], abs=1e-5), "SRH-R5: a closer one was left out"


def kept_words(texts: list[str], words: list[str]) -> list[str]:
    """SRH-R6, written down a second time: drop the most frequent word while it is above 5 % and three rarer ones remain."""
    n = {w: sum(w in t.split() for t in texts) for w in words}
    kept = [w for w in words if n[w]]
    while len(kept) > 3:
        worst = max(kept, key=lambda w: (n[w], kept.index(w)))
        if n[worst] * 100 <= 5 * len(texts):
            break
        kept.remove(worst)
    return kept


CONTENT_FILTERS = st.fixed_dictionaries({}, optional={
    "person_id": st.one_of(some(["few", "many", "p2", "p3", "p4"]), st.just("few")), "platform": some(["web", "reddit", "youtube"]), "content_type": some(["article", "thread"]),
    "since": st.sampled_from(["2026-01-01", "2026-05-10", "2026-05-11"]), "language": st.sampled_from(["en", "en-us", "de"]), "status": some(["processed", "new"])})


def passes(row: dict, f: dict) -> bool:
    lists = (("person_id", "person_id"), ("platform", "platform"), ("content_type", "content_type"), ("status", "process_status"))
    return (all(row[col] in (f[k] if isinstance(f[k], list) else [f[k]]) for k, col in lists if k in f)
            and ("since" not in f or (row["published_at"] or "")[:10] >= f["since"]) and ("language" not in f or row["language"].lower().startswith(f["language"])))


ALL_COMMON = ["market", "trend", "price", "volume"]


@settings(max_examples=CASES, deadline=None)
@example(words=[*ALL_COMMON, "gamma", "vega", "carry"], filters={"person_id": ["few"]}, mode="lexical", limit=5000, fast=False)
@example(words=[*ALL_COMMON, "gamma", "vega", "carry"], filters={"person_id": ["many"]}, mode="lexical", limit=5000, fast=False)
@example(words=ALL_COMMON, filters={}, mode="hybrid", limit=5000, fast=True)
@example(words=ALL_COMMON, filters={"since": "2026-05-10"}, mode="lexical", limit=5000, fast=False)
@given(words=QUERY, filters=CONTENT_FILTERS, mode=MODES, limit=LIMITS, fast=st.booleans())
def test_srh_r5_r6_contents(base, words, filters, mode, limit, fast):
    allowed = {i for i, row in base.contents.items() if passes(row, filters)}
    look_up = words if filters and len(allowed) <= 200 else kept_words([s[3] for s in base.segments], words)
    by_word = {cid for _, cid, _, t in base.segments if cid in allowed and set(look_up) & set(t.split())}
    cosines: dict[str, float] = {}
    for ref, score in base.cosines("segment", words).items():
        cid = ref.rpartition("#")[0]
        if cid in allowed:
            cosines[cid] = max(score, cosines.get(cid, -2.0))
    want = {"lexical": by_word, "semantic": set(cosines)}.get(mode, by_word | set(cosines))
    ids = check_first(base.ask("contents", words, mode, filters, limit, fast), want, limit)
    if mode == "semantic":
        check_closest(ids, cosines)
    elif mode == "lexical" and ids and look_up is not words:  # every match scored by the index, without a limit
        order = [r[0] for r in base.conn.execute("SELECT s.content_id FROM segments_fts f JOIN content_segments s ON s.id = f.rowid WHERE segments_fts MATCH ? ORDER BY bm25(segments_fts), f.rowid", (fts.match_any(look_up),))]
        assert ids == [c for c in dict.fromkeys(order) if c in allowed][:limit]


@pytest.mark.parametrize("person, contents, found", [("few", 200, True), ("many", 201, False)])
def test_srh_r6_the_border_of_200_contents(base, person, contents, found):
    """`market` is in 40 % of the segments and three rarer words remain: looked up in 200 contents, left out for 201."""
    assert sum(r["person_id"] == person for r in base.contents.values()) == contents
    asked: list[str] = []
    base.conn.set_trace_callback(asked.append)
    hits = {h["id"] for h in base.ask("contents", ["market", "gamma", "vega", "carry"], "lexical", {"person_id": [person]}, 5000)}
    base.conn.set_trace_callback(None)
    assert any("bm25(segments_fts)" in q for q in asked) is not found, "200 contents: the matches of all others must not be scored"
    only_market = {cid for cid, row in base.contents.items() if row["person_id"] == person
                   and any("market" in t.split() for _, c, _, t in base.segments if c == cid)
                   and not any({"gamma", "vega", "carry"} & set(t.split()) for _, c, _, t in base.segments if c == cid)}
    assert only_market and (only_market <= hits if found else not only_market & hits)


def test_the_order_inside_a_few_contents_is_that_of_the_index(base):
    """BM25 worked out from the texts, for all of them, is what the index says."""
    words = ["market", "gamma", "filler7"]
    texts = {s[0]: s[3] for s in base.segments}
    counts, total = fts.segment_counts(base.conn, words)
    want = {r[0]: -r[1] for r in base.conn.execute("SELECT rowid, bm25(segments_fts) FROM segments_fts WHERE segments_fts MATCH ?", (fts.match_any(words),))}
    got = dict(zip(texts, search._bm25(list(texts.values()), {w: sum(w in t.split() for t in texts.values()) for w in words}, total)))
    assert counts["gamma"] == sum("gamma" in t.split() for t in texts.values()) and len(want) > 100
    assert {i: s for i, s in got.items() if s} == pytest.approx(want, rel=1e-6)


def test_words_are_split_as_the_index_does(tmp_path):
    c = sqlite3.connect(":memory:")
    c.execute("CREATE VIRTUAL TABLE t USING fts5(x, tokenize = \"unicode61 remove_diacritics 2\")")
    c.execute("CREATE VIRTUAL TABLE v USING fts5vocab(t, row)")
    for text in ("Don't sell_off the 10-day EMA", "Lãi suất tăng, tỷ giá Đồng", "naïve café Zürich", "S&P500 up 3.5% — ok"):
        c.execute("DELETE FROM t")
        c.execute("INSERT INTO t VALUES (?)", (text,))
        assert sorted(set(search._index_words(text))) == [r[0] for r in c.execute("SELECT term FROM v ORDER BY term")], text


def test_few_contents_with_very_many_texts_give_the_same_hits(base, monkeypatch):
    words, f = ["market", "gamma", "vega", "carry"], {"person_id": ["few"]}
    inside = base.ask("contents", words, "lexical", f, 5000)
    monkeypatch.setattr(search, "FEW_SEGMENTS", 50)
    assert {h["id"] for h in base.ask("contents", words, "lexical", f, 5000)} == {h["id"] for h in inside}


def test_a_long_content_does_not_take_all_places(texts):
    """900 texts of one content are better, by words and by meaning, than the one text of each of 40 others."""
    c = texts()
    add(c, ["gap breakout"] * 900 + ["x y z"] * 3000)
    for i in range(40):
        c.execute("INSERT INTO contents (id, platform, content_type, title, language) VALUES (?, 'web', 'article', 't', 'en')", (f"web:other{i}",))
        c.execute("INSERT INTO content_segments (content_id, seq, kind, locator_json, text) VALUES (?, 0, 'paragraph', '{}', 'gap in a long text about other things')", (f"web:other{i}",))
    c.execute("UPDATE contents SET language = 'en'")
    v = embed.Vectors("hashing", "", "")
    v.sync(c, ["segment"])
    for mode in ("lexical", "semantic", "hybrid"):
        ids = [h["id"] for h in search.search(c, "gap breakout", types=["contents"], mode=mode, limit=41, vectors=v)["results"]]
        assert len(ids) == 41 and ids[0] == "web:1", mode
    c.close()


CARD_FILTERS = st.fixed_dictionaries({}, optional={
    "kind": some(KINDS), "category": some(["concept", "risk_and_sizing"]), "horizon": some(["intraday", "swing_weeks"]), "evidence_level_min": st.sampled_from(EVIDENCE),
    "person_id": some(["p1", "p2", "p3", "few", "p5"]), "instruments": some(["equities", "fx", "options"]), "min_persons": st.integers(1, 4)})


def card_passes(c: dict, f: dict) -> bool:
    return (c["status"] == "active" and all(c[k] in f[k] for k in ("kind", "category", "horizon") if k in f)
            and ("person_id" not in f or bool(set(f["person_id"]) & set(c["persons"]))) and ("instruments" not in f or any(i in c["instruments_json"] for i in f["instruments"]))
            and len(c["persons"]) >= f.get("min_persons", 0) and EVIDENCE.index(c["evidence_level"]) >= EVIDENCE.index(f.get("evidence_level_min", "anecdotal")))


@settings(max_examples=CASES, deadline=None)
@given(words=QUERY, filters=CARD_FILTERS, mode=MODES, limit=LIMITS, fast=st.booleans())
def test_srh_r5_cards(base, words, filters, mode, limit, fast):
    allowed = {i for i, c in base.cards.items() if card_passes(c, filters)}
    cosines = {i: s for i, s in base.cosines("card", words).items() if i in allowed}
    by_word = {str(r[0]) for r in base.conn.execute("SELECT rowid FROM knowledge_cards_fts WHERE knowledge_cards_fts MATCH ?", (f"{{subject claim}} : ({' OR '.join(words)})",))} & allowed
    want = by_word if mode == "lexical" else allowed
    ids = check_first(base.ask("cards", words, mode, filters, limit, fast), want, limit)
    if mode == "semantic":
        check_closest(ids, cosines)


@settings(max_examples=CASES // 2, deadline=None)
@given(words=QUERY, filters=st.fixed_dictionaries({}, optional={"person_id": st.one_of(some(["p0", "p1", "p2", "p5"]), st.just("p1")), "category": some(CATEGORIES)}), mode=MODES, limit=LIMITS)
def test_srh_r5_skills(base, words, filters, mode, limit):
    listed = {k: v if isinstance(v, list) else [v] for k, v in filters.items()}
    allowed = {i for i, s in base.skills.items() if all(s[k] in v for k, v in listed.items())}
    by_word = {str(r[0]) for r in base.conn.execute("SELECT rowid FROM person_skills_fts WHERE person_skills_fts MATCH ?", (" OR ".join(words),))} & allowed
    ids = check_first(base.ask("skills", words, mode, filters, limit), by_word if mode == "lexical" else allowed, limit)
    if mode == "semantic":
        check_closest(ids, {i: s for i, s in base.cosines("skill", words).items() if i in allowed})


@settings(max_examples=CASES // 3, deadline=None)
@example(words=["market", "trend"], mode="lexical", limit=5000)
@example(words=["market", "trend"], mode="semantic", limit=5000)
@given(words=QUERY, mode=MODES, limit=LIMITS)
def test_srh_r5_persons(base, words, mode, limit):
    active = set(base.persons)
    by_word = {r[0] for r in base.conn.execute("SELECT person_id FROM persons_fts WHERE persons_fts MATCH ?", (" OR ".join(words),))} & active
    assert len(base.persons) > 100 and base.conn.execute("SELECT COUNT(*) FROM persons WHERE status = 'merged'").fetchone()[0] == 4
    ids = check_first(base.ask("persons", words, mode, {}, limit), by_word if mode == "lexical" else active, limit)
    if mode == "semantic":
        check_closest(ids, {i: s for i, s in base.cosines("person", words).items() if i in active})


# --- the counts and the fast word search ------------------------------------------------------------------------------

@pytest.fixture
def texts(tmp_path_factory):
    def make(name: str = "t") -> sqlite3.Connection:
        c = connect(tmp_path_factory.mktemp(name) / "knowledge.db")
        migrations.migrate(c, ROOT / "migrations")
        c.execute("PRAGMA synchronous = OFF")
        c.execute("INSERT INTO contents (id, platform, content_type, title) VALUES ('web:1', 'web', 'article', 't')")
        return c
    return make


def add(c: sqlite3.Connection, texts_: list[str]) -> None:
    seq = c.execute("SELECT COALESCE(MAX(seq), -1) + 1 FROM content_segments").fetchone()[0]
    c.execute("BEGIN")
    c.executemany("INSERT INTO content_segments (content_id, seq, kind, locator_json, text) VALUES ('web:1', ?, 'paragraph', '{}', ?)", [(seq + i, t) for i, t in enumerate(texts_)])
    c.execute("COMMIT")


GROWTH = st.tuples(st.just("add"), st.integers(1, 60), st.sampled_from([0.01, 0.05, 0.1, 0.6]), st.sampled_from(list("abcdef")))
STEPS = st.lists(st.one_of(GROWTH, st.tuples(st.just("count")), st.tuples(st.just("drop"), st.integers(1, 9)), st.tuples(st.just("age"), st.sampled_from([0.5, 2, 6.9, 7.1, -1]))), min_size=1, max_size=8)


@settings(max_examples=CASES // 3, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(steps=STEPS, start=st.integers(1, 300))
def test_srh_r7_the_counts_are_those_of_the_index(texts, steps, start):
    c = texts()
    r = random.Random(start)
    add(c, [" ".join(w for w, p in zip("abcdef", (0.5, 0.3, 0.1, 0.06, 0.04, 0.01)) if r.random() < p) or "x" for _ in range(start)])
    for op, *how in steps:
        if op == "add":
            add(c, [how[2] if r.random() < how[1] else "x" for _ in range(how[0])])
        elif op == "count":
            fts.count_common_words(c)
        elif op == "drop":
            c.execute("DELETE FROM content_segments WHERE id IN (SELECT id FROM content_segments ORDER BY id LIMIT ?)", (how[0],))
        else:
            c.execute("UPDATE common_words SET counted_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now', ?)", (f"-{how[0]} days".replace("--", "+"),))
        there = [t[0].split() for t in c.execute("SELECT text FROM content_segments")]
        true = {w: sum(w in t for t in there) for w in "abcdef"}
        counts, total = fts.segment_counts(c, list("abcdef"))
        assert total == len(there)
        for w, n in true.items():
            assert counts[w] == n or (counts[w] < n and fts.is_common(counts[w], total)), f"SRH-R7: {w} is in {n} of {total}, not {counts[w]}"
        assert fts.leave_out_common(counts, total) == fts.leave_out_common(true, total), "SRH-R7: other words stay than with the true counts"
    c.close()


def test_srh_r7_an_old_or_outgrown_list_is_not_used(texts):
    c = texts()
    add(c, ["a"] * 10 + ["x"] * 90)
    assert fts._listed(c, 100, 7, 20) is None and fts.count_common_words(c) and not fts.count_common_words(c)
    assert fts._listed(c, 100, 7, 20) == ({"a": 10, "x": 90}, 100)
    add(c, ["x"] * 5)
    assert fts._listed(c, 105, 7, 20) and fts._listed(c, 105, 1, 50) is None  # 5 of 105 are newer: search still uses it, `embed sync` counts again
    add(c, ["x"])
    assert fts._listed(c, 106, 7, 20) is None and fts.segment_counts(c, ["a"]) == ({"a": 6}, 106)  # 6 of 106 is above one in twenty; no need to count on
    assert fts.count_common_words(c) and fts._listed(c, 106, 7, 20)
    c.execute("UPDATE common_words SET counted_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now', '-8 days')")
    assert fts._listed(c, 106, 7, 20) is None and fts.count_common_words(c)
    # a list with a wrong number shows when it is used: up to a week, and with the newer segments added
    add(c, ["a"] * 2)
    c.execute("UPDATE common_words SET segments = 77 WHERE word = 'a'")
    for age, count in (("-6.9 days", 79), ("-7.1 days", 6), ("+1 days", 6)):
        c.execute("UPDATE common_words SET counted_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now', ?)", (age,))
        assert fts.segment_counts(c, ["a"]) == ({"a": count}, 108), age
    assert fts.count_common_words(c) and fts.segment_counts(c, ["a"]) == ({"a": 12}, 108)
    c.execute("DELETE FROM content_segments WHERE id = 1")
    assert fts._listed(c, 107, 7, 20) is None and fts.segment_counts(c, ["a", "x"])[1] == 107
    c.close()


def test_a_word_with_an_apostrophe_or_accent_is_counted_as_the_index_finds_it(texts):
    c = texts()
    add(c, ["don't", "don x t", "lãi suất", "lai"] + ["x"] * 96)
    fts.count_common_words(c)
    assert fts.segment_counts(c, ["don't", "lãi", "nowhere"]) == ({"don't": 1, "lãi": 2, "nowhere": 0}, 100)
    c.close()


@settings(max_examples=CASES, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(seed=st.integers(0, 10**6), shares=st.lists(st.sampled_from([0.002, 0.01, 0.04, 0.1, 0.3, 0.8]), min_size=1, max_size=5), depth=st.sampled_from([1, 5, 40]), odd=st.booleans())
def test_srh_r8_the_fast_word_search_is_exact(monkeypatch, seed, shares, depth, odd):
    monkeypatch.setattr(fts, "MANY_ROWS", 0)
    r = random.Random(seed)
    c = sqlite3.connect(":memory:")
    c.execute("CREATE VIRTUAL TABLE t USING fts5(x, y)")
    words = [f"w{i}" for i in range(len(shares))]
    n = 400
    c.executemany("INSERT INTO t VALUES (?, ?)", [(" ".join([w for w, p in zip(words, shares) if r.random() < p for _ in range(r.randint(1, 3))] + ["x"] * r.randint(0, 9)), "x") for _ in range(n)])
    counts = {w: c.execute("SELECT COUNT(*) FROM t WHERE t MATCH ?", (w,)).fetchone()[0] for w in words}
    also, args = ("AND +rowid % 2 = ?", (1,)) if odd else ("", ())
    want = [x[0] for x in c.execute(f"SELECT rowid FROM t WHERE t MATCH ? {also} ORDER BY bm25(t, 3.0, 1.0), rowid LIMIT ?", (fts.match_any(words), *args, depth))]
    assert fts.best_rows(c, "t", "bm25(t, 3.0, 1.0)", words, depth, counts, n, None, also, args) == want, "SRH-R8: a better row was left out"
    low = {w: x // 2 for w, x in counts.items()}  # counts may be too low, never too high
    assert fts.best_rows(c, "t", "bm25(t, 3.0, 1.0)", words, depth, low, n, None, also, args) == want
    c.close()


def test_the_fast_word_search_can_do_without_the_rows_of_one_word(monkeypatch):
    monkeypatch.setattr(fts, "MANY_ROWS", 0)
    c = sqlite3.connect(":memory:")
    c.execute("CREATE VIRTUAL TABLE t USING fts5(x)")
    c.executemany("INSERT INTO t VALUES (?)", [("a b c x x" if i % 100 == 0 else f"{'abcxxxxxxx'[i % 10]} x x x x",) for i in range(2000)])
    counts = {w: c.execute("SELECT COUNT(*) FROM t WHERE t MATCH ?", (w,)).fetchone()[0] for w in "abc"}
    asked: list[str] = []
    c.set_trace_callback(asked.append)
    assert fts.best_rows(c, "t", "bm25(t)", ["a", "b", "c"], 5, counts, 2000) == [1, 101, 201, 301, 401]
    asked = [q for q in asked if q.startswith("SELECT rowid, bm25")]
    assert len(asked) == 1 and "AND +rowid IN" in asked[0]
    c.close()
    assert math.isclose(fts.idf(220, 2000), math.log(1780.5 / 220.5))
