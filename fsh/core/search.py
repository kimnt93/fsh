"""Unified search over everything in the knowledge base (specs/10-semantic-search.md §5): cards, content text, persons, rulebooks.

One English query goes to the lexical index (SQLite FTS5, BM25) and the vector index (cosine over the stored embeddings) of every selected
data type; each type fuses its two rankings with RRF (the vector ranking counts double, as in `cards.retrieve`); then the types are merged:
each hit's score is normalised to the best hit of its type and multiplied by a small type prior, so the strongest results of every type
interleave ("search all, then rank").

Filters apply before the ranking, so a hit is never lost because better ones of other people stood before it. When a filter leaves at most
200 contents, all words are looked up in the texts of these only; else the filter works in the SQL. Without a filter that narrow, a word
in more than 5 % of all segments is left out while three rarer ones remain (`fts.leave_out_common`).
"""

from __future__ import annotations

import re
import unicodedata
from itertools import groupby
from typing import Any

from fsh.core import cards as cards_mod, embed, fts, outside, support
from fsh.core.db import Connection, dumps, snippet
from fsh.core.ids import utc_now
from fsh.core.output import CliError

TYPES = ("cards", "contents", "persons", "skills")
PRIOR = {"cards": 1.0, "skills": 0.92, "persons": 0.88, "contents": 0.8}
VEC_WEIGHT = cards_mod.VEC_WEIGHT
K = 60
FEW_CONTENTS = 200  # a filter that leaves no more than this: look inside these only
FEW_SEGMENTS = 20_000  # above it, reading their texts takes longer than asking the word index for all
DEPTH = 300  # text segments ranked before they are grouped by content
OTHER_DEPTH = 100  # people and rulebooks ranked
AMONG = cards_mod.AMONG_SQL
_WORD = re.compile(r"[^\W_]+")
FILTERS = {"cards": ("kind", "category", "domain", "horizon", "evidence_level_min", "person_id", "instruments", "min_persons"),
           "contents": ("platform", "content_type", "person_id", "since", "language", "status"),
           "persons": (),
           "skills": ("person_id", "category")}


def _expr(query: str) -> str | None:
    return fts.match_any(fts.significant_words(query, 12))


def _rrf(lex: list[str], vec: list[str]) -> dict[str, tuple[float, dict[str, int]]]:
    out: dict[str, tuple[float, dict[str, int]]] = {}
    for src, ids, w in (("lex", lex, 1.0), ("vec", vec, VEC_WEIGHT)):
        for rank, ref in enumerate(ids, 1):
            sc, rk = out.get(ref, (0.0, {}))
            rk[src] = rank
            out[ref] = (sc + w / (K + rank), rk)
    return out


def _use_vectors(conn: Connection, mode: str, kind: str, warnings: list[str], vectors: embed.Vectors | None) -> embed.Vectors | None:
    """The vectors to search in; None when this type is searched by words. The mode comes first: a search by words loads nothing for vectors."""
    if mode == "lexical" or kind == "segment" and outside.is_locked(conn):
        return None
    if cards_mod.have_vectors(conn, kind, vectors):
        return vectors or embed.shared()
    why = cards_mod.why_words_only(conn, kind, vectors)
    if why:
        warnings.append(why)
    elif mode in ("semantic", "hybrid"):
        warnings.append(f"no {kind} embeddings for model {embed.model_id(vectors)}: run `fsh kb embed sync --kinds {kind}`; that type is searched lexically")
    return None


def _cards(conn: Connection, q: str, mode: str, f: dict[str, Any], limit: int, warnings: list[str], vectors: embed.Vectors | None) -> list[dict[str, Any]]:
    flt = {k: v for k, v in f.items() if k in FILTERS["cards"] and v not in (None, [], "")}
    for k in ("kind", "category", "domain", "horizon", "instruments", "person_id"):
        if k in flt and not isinstance(flt[k], list):
            flt[k] = [flt[k]]
    r = cards_mod.search_cards(conn, None, q, limit, mode, flt or None, vectors)
    warnings.extend(w for w in r["warnings"] if "does not look like English" not in w)
    out = []
    for h in r["results"]:
        c, cit = h["card"], h["citations"]
        out.append({"type": "cards", "id": str(c["id"]), "title": c["subject"], "snippet": c["claim"], "score": h["score"], "ranks": h["score_debug"],
                    "meta": {"kind": c["kind"], "category": c["category"], "action": c["action"], "evidence_level": c["evidence_level"], "persons": h["stats"].get("persons"),
                             "citations": h["stats"].get("citations"), "who": [x.get("person_name") or x.get("author_handle") for x in cit if x.get("person_name") or x.get("author_handle")][:3]}})
    return out


def _contents(conn: Connection, q: str, mode: str, f: dict[str, Any], limit: int, warnings: list[str], vectors: embed.Vectors | None) -> list[dict[str, Any]]:
    where, args = _content_filter(f)
    few = None if where is None else [r[0] for r in conn.execute(f"SELECT c.id FROM contents c WHERE {where} LIMIT ?", (*args, FEW_CONTENTS + 1))]
    if few == []:
        return []
    few = few if few and len(few) <= FEW_CONTENTS else None
    lex_seq: dict[str, tuple[int, int]] = {}  # content -> (segment id, seq) of its best text
    words = fts.significant_words(q, 12)
    if mode != "semantic" and words:
        counts, total = fts.segment_counts(conn, words)
        found = _look_inside(conn, words, counts, total, few) if few else None
        if found is None:
            found = _look_up(conn, words if few else fts.leave_out_common(counts, total), counts, total, where, args, limit)
        for cid, seg_id, seq in found:
            lex_seq.setdefault(cid, (seg_id, seq))
    vec_seq: dict[str, int] = {}
    if use := _use_vectors(conn, mode, "segment", warnings, vectors):
        only = None if where is None else {r[0] for r in conn.execute(
            f"SELECT s.content_id || '#' || s.seq FROM content_segments s WHERE s.content_id IN (SELECT c.id FROM contents c WHERE {where})", args)}
        depth = max(200, limit)
        while True:
            hits = use.search(conn, q, ("segment",), depth, only)
            for h in hits:
                cid, _, seq = h["ref"].rpartition("#")
                vec_seq.setdefault(cid, int(seq))
            if len(vec_seq) >= limit or len(hits) < depth:
                break
            depth *= 8  # a few long contents took all places
    lex_order, vec_order = list(lex_seq), list(vec_seq)
    fused = _rrf(lex_order, vec_order)
    out = []
    for cid, (score, ranks) in sorted(fused.items(), key=lambda kv: -kv[1][0]):
        row = conn.execute("SELECT id, platform, content_type, title, url, author_handle, person_id, published_at, language, process_status FROM contents WHERE id = ?", (cid,)).fetchone()
        if row is None:
            continue
        if cid in lex_seq:
            seg_id, seq = lex_seq[cid]
            snip = snippet(conn, "segments_fts", fts.match_any(words), seg_id, ("«", "»", " … "), 28)
        else:
            seq = vec_seq[cid]
            snip = (conn.execute("SELECT text FROM content_segments WHERE content_id = ? AND seq = ?", (cid, seq)).fetchone() or [""])[0][:240]
        out.append({"type": "contents", "id": cid, "title": row["title"] or cid, "snippet": snip, "score": score, "ranks": ranks, "url": row["url"],
                    "meta": {"platform": row["platform"], "content_type": row["content_type"], "author": row["author_handle"], "published_at": row["published_at"], "segment": seq, "status": row["process_status"]}})
        if len(out) >= limit:
            break
    return out


def _content_filter(f: dict[str, Any]) -> tuple[str | None, list[Any]]:
    """The filters on contents as SQL over `contents c`; None when none is set."""
    where, args = [], []
    for key, column in (("platform", "platform"), ("content_type", "content_type"), ("person_id", "person_id"), ("status", "process_status")):
        if f.get(key):
            where.append(f"c.{column} {AMONG}")
            args.append(dumps(_as_list(f[key])))
    if f.get("language"):
        where.append("substr(lower(c.language), 1, ?) = ?")
        args += [len(str(f["language"])), str(f["language"]).lower()]
    if f.get("since"):
        where.append("substr(COALESCE(c.published_at, ''), 1, 10) >= ?")
        args.append(str(f["since"])[:10])
    return (" AND ".join(where) or None), args


Found = tuple[str, int, int]  # content id, segment id, seq


def _look_up(conn: Connection, words: list[str], counts: dict[str, int], total: int, where: str | None, args: list[Any], limit: int) -> list[Found]:
    """The segments that hold any of the words, best first by BM25: 300, or as many as it takes until `limit` contents are among them."""
    also = "" if where is None else f"AND +rowid IN (SELECT s.id FROM content_segments s WHERE s.content_id IN (SELECT c.id FROM contents c WHERE {where}))"
    found: list[Found] = []
    for depth in (DEPTH, -1):  # -1: a few long contents took all places, so go through all
        ids = fts.best_rows(conn, "segments_fts", "bm25(segments_fts)", words, depth, {w: counts[w] for w in words}, total, None, also, args)
        for i in range(len(found), len(ids), DEPTH):
            part = ids[i:i + DEPTH]
            at = {r[0]: (r[1], r[0], r[2]) for r in conn.execute(f"SELECT id, content_id, seq FROM content_segments WHERE id {AMONG}", (dumps(part),))}
            found += [at[x] for x in part]
            if len({f[0] for f in found}) >= limit:
                return found
        if len(ids) < DEPTH:
            break
    return found


def _look_inside(conn: Connection, words: list[str], counts: dict[str, int], total: int, contents: list[str]) -> list[Found] | None:
    """The segments of these contents that hold any of the words, best first. The word index says which they are, asked only for their
    numbers; the order is BM25 over their texts, as the index would need the whole list of each word for it. None: too many segments."""
    ids = [r[0] for r in conn.execute(f"SELECT id FROM content_segments WHERE content_id {AMONG} ORDER BY id LIMIT ?", (dumps(contents), FEW_SEGMENTS + 1))]
    if len(ids) > FEW_SEGMENTS:
        return None
    match, hits = fts.match_any(words), []
    for _, run in groupby(enumerate(ids), key=lambda x: x[1] - x[0]):  # segments of one content have consecutive ids
        run_ids = [i for _, i in run]
        hits += [r[0] for r in conn.execute("SELECT rowid FROM segments_fts WHERE segments_fts MATCH ? AND rowid BETWEEN ? AND ?", (match, run_ids[0], run_ids[-1]))]
    rows = conn.execute(f"SELECT content_id, id, seq, text FROM content_segments WHERE id {AMONG}", (dumps(hits),)).fetchall()
    scores = _bm25([r[3] for r in rows], counts, total)
    return [(r[0], r[1], r[2]) for _, r in sorted(zip(scores, rows), key=lambda x: (-x[0], x[1][1]))]


def _bm25(texts: list[str], counts: dict[str, int], total: int) -> list[float]:
    """The formula of FTS5 (k1 = 1.2, b = 0.75), with the counts of the whole index and the average length of these texts."""
    split = [_index_words(t) for t in texts]
    average = sum(map(len, split)) / max(len(split), 1) or 1.0
    keys = [(" " + "  ".join(_index_words(w)) + " ", fts.idf(n, total)) for w, n in counts.items()]
    out = []
    for toks in split:
        line = " " + "  ".join(toks) + " "
        norm = 1.2 * (0.25 + 0.75 * len(toks) / average)
        out.append(sum(idf * tf * 2.2 / (tf + norm) for key, idf in keys if (tf := line.count(key))))
    return out


def _index_words(text: str) -> list[str]:
    """As the index splits a text: letters and digits, without case and accents."""
    text = text.lower()
    return _WORD.findall(text if text.isascii() else "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c)))


def _as_list(v: Any) -> list[Any]:
    return v if isinstance(v, list) else [v]


NO_TEXTS = "an agent outside a session finds cards, people and rulebooks; `fsh agent cards <content id>` turns a text into cards"


def _seen_people(conn: Connection, expr: str, words: list[str], limit: int) -> list[str]:
    """`_persons` by words for an agent: the index also holds names that it does not see, and its order counts them. So the index only says who may be meant."""
    may = [r[0] for r in conn.execute("SELECT person_id FROM persons_fts WHERE persons_fts MATCH ?", (expr,))]
    said: dict[str, list[str]] = {r[0]: [r[1], r[2] or ""] for r in conn.execute(f"SELECT id, canonical_name, bio FROM persons WHERE status = 'active' AND id {AMONG}", (dumps(may),))}
    for pid, alias in conn.execute(f"SELECT person_id, alias FROM person_aliases WHERE person_id {AMONG}", (dumps(may),)):
        said.get(pid, []).append(alias)
    people = conn.execute("SELECT COUNT(*) FROM persons").fetchone()[0]
    return _ranked([(pid, " ".join(texts)) for pid, texts in sorted(said.items())], words, people)[:limit]


def _ranked(rows: list[tuple[str, str]], words: list[str], total: int) -> list[str]:
    """The rows that hold any of the words, best first, by nothing but what stands in them."""
    texts = [t for _, t in rows]
    lines = [" " + "  ".join(_index_words(t)) + " " for t in texts]
    counts = {w: sum(" " + "  ".join(_index_words(w)) + " " in line for line in lines) for w in words}
    return [ref for score, (ref, _) in sorted(zip(_bm25(texts, counts, total), rows), key=lambda x: (-x[0], x[1][0])) if score > 0]


def _persons(conn: Connection, q: str, mode: str, f: dict[str, Any], limit: int, warnings: list[str], vectors: embed.Vectors | None) -> list[dict[str, Any]]:
    lex: list[str] = []
    expr = _expr(q)
    if mode != "semantic" and expr:
        lex = _seen_people(conn, expr, fts.significant_words(q, 12), max(OTHER_DEPTH, limit)) if outside.is_locked(conn) else [
               r[0] for r in conn.execute("SELECT person_id FROM persons_fts WHERE persons_fts MATCH ? AND +person_id NOT IN (SELECT id FROM persons WHERE status <> 'active') "
                                          "ORDER BY bm25(persons_fts), rowid LIMIT ?", (expr, max(OTHER_DEPTH, limit)))]
    vec = []
    if use := _use_vectors(conn, mode, "person", warnings, vectors):
        merged = conn.execute("SELECT 1 FROM persons WHERE status <> 'active' LIMIT 1").fetchone()
        only = {r[0] for r in conn.execute("SELECT id FROM persons WHERE status = 'active'")} if merged else None
        vec = [h["ref"] for h in use.search(conn, q, ("person",), max(OTHER_DEPTH, limit), only)]
    out = []
    for pid, (score, ranks) in sorted(_rrf(lex, vec).items(), key=lambda kv: -kv[1][0]):
        p = conn.execute("SELECT p.id, p.canonical_name, p.bio, p.trading_style, p.primary_markets, COALESCE(p.avatar_path, (SELECT path FROM person_images i WHERE i.person_id = p.id AND i.kind = 'avatar' ORDER BY i.id LIMIT 1)) AS avatar_path, COALESCE(s.cards, 0) AS cards FROM persons p "
                         "LEFT JOIN person_stats s ON s.person_id = p.id WHERE p.id = ?", (pid,)).fetchone()
        if p is None:
            continue
        out.append({"type": "persons", "id": pid, "title": p["canonical_name"], "snippet": (p["trading_style"] or p["bio"] or "")[:240], "score": score, "ranks": ranks,
                    "meta": {"cards": p["cards"], "markets": p["primary_markets"], "avatar_path": p["avatar_path"]}})
        if len(out) >= limit:
            break
    return out


def _seen_books(conn: Connection, expr: str, words: list[str], allowed: list[int], limit: int) -> list[str]:
    """`_skills` by words for an agent, among the rulebooks that it may read; how many others there are, and what they hold, changes no order."""
    hits = [r[0] for r in conn.execute(f"SELECT rowid FROM person_skills_fts WHERE person_skills_fts MATCH ? AND +rowid {AMONG}", (expr, dumps(allowed)))]
    rows = [(str(r[0]), " ".join(x or "" for x in tuple(r)[1:])) for r in conn.execute(f"SELECT id, skill_name, category, title, summary, content_markdown FROM person_skills WHERE id {AMONG} ORDER BY id", (dumps(hits),))]
    found = _ranked(rows, words, len(allowed))
    return [*found, *(r for r, _ in rows if r not in set(found))][:limit]  # the index also knows other forms of a word


def _skills(conn: Connection, q: str, mode: str, f: dict[str, Any], limit: int, warnings: list[str], vectors: embed.Vectors | None) -> list[dict[str, Any]]:
    where, args = [], []
    for key in ("person_id", "category"):
        if f.get(key):
            where.append(f"k.{key} {AMONG}")
            args.append(dumps(_as_list(f[key])))
    if outside.is_locked(conn):
        where.append("k.with_words = 0")
    allowed = [r[0] for r in conn.execute(f"SELECT k.id FROM person_skills k WHERE {' AND '.join(where)}", args)] if where else None
    if allowed == []:
        return []
    lex: list[str] = []
    expr = _expr(q)
    if mode != "semantic" and expr:
        lex = _seen_books(conn, expr, fts.significant_words(q, 12), allowed or [], max(OTHER_DEPTH, limit)) if outside.is_locked(conn) else [
               str(r[0]) for r in conn.execute(f"SELECT rowid FROM person_skills_fts WHERE person_skills_fts MATCH ?{'' if allowed is None else f' AND +rowid {AMONG}'} "
                                               "ORDER BY bm25(person_skills_fts), rowid LIMIT ?", (expr, *([] if allowed is None else [dumps(allowed)]), max(OTHER_DEPTH, limit)))]
    vec = []
    if use := _use_vectors(conn, mode, "skill", warnings, vectors):
        vec = [h["ref"] for h in use.search(conn, q, ("skill",), max(OTHER_DEPTH, limit), None if allowed is None else {str(i) for i in allowed})]
    out = []
    for sid, (score, ranks) in sorted(_rrf(lex, vec).items(), key=lambda kv: -kv[1][0]):
        s = conn.execute("SELECT k.id, k.person_id, k.category, k.title, k.summary, p.canonical_name FROM person_skills k JOIN persons p ON p.id = k.person_id WHERE k.id = ?", (int(sid),)).fetchone()
        if s is None:
            continue
        out.append({"type": "skills", "id": str(s["id"]), "title": f"{s['canonical_name']} — {s['title']}", "snippet": (s["summary"] or "")[:240], "score": score, "ranks": ranks,
                    "meta": {"person_id": s["person_id"], "person": s["canonical_name"], "category": s["category"]}})
        if len(out) >= limit:
            break
    return out


_RUN = {"cards": _cards, "contents": _contents, "persons": _persons, "skills": _skills}


def _complete(conn: Connection, hits: list[dict[str, Any]], today: str) -> None:
    """What only the hits that are shown need: the support of a card today, and what a person does, to tell two of one name apart."""
    ids = {t: [h["id"] for h in hits if h["type"] == t] for t in ("cards", "persons")}
    values = support.of_cards(conn, map(int, ids["cards"]), support.day_number(today)) if ids["cards"] else {}
    people = {r["id"]: r for r in conn.execute(f"SELECT id, profession, affiliation FROM persons WHERE id {AMONG}", (dumps(ids["persons"]),))} if ids["persons"] else {}
    for h in hits:
        if h["type"] == "cards":
            h["meta"]["support"] = values[int(h["id"])]
        elif h["type"] == "persons":
            h["meta"] |= {k: people[h["id"]][k] for k in ("profession", "affiliation")}


def search(conn: Connection, query: str, *, types: list[str] | None = None, mode: str = "auto", filters: dict[str, Any] | None = None,
           limit: int = 30, per_type: int | None = None, vectors: embed.Vectors | None = None, today: str | None = None) -> dict[str, Any]:
    """Search `types` (default: all), merge and rank. `mode`: auto | lexical | semantic | hybrid. Returns `{results, facets, mode, warnings}`.
    `vectors`: the ones a long-running process holds; without it those of this process."""
    query = (query or "").strip()
    if not query:
        raise CliError("USAGE", "give a query")
    if mode not in ("auto", "lexical", "semantic", "hybrid"):
        raise CliError("USAGE", f"unknown mode {mode!r}", "auto | lexical | semantic | hybrid")
    types = list(types or TYPES)
    bad = [t for t in types if t not in TYPES]
    if bad:
        raise CliError("USAGE", f"unknown type(s) {', '.join(bad)}", f"one of {', '.join(TYPES)}")
    warnings: list[str] = []
    if "contents" in types and outside.is_locked(conn):
        if set(types) == {"contents"}:  # one answer, whatever was asked: nothing is looked up (LCK-R2)
            return {"query": "", "mode": "lexical", "types": ["contents"], "filters": {}, "total": 0, "facets": {}, "results": [], "warnings": [f"nothing was searched, because the texts are locked: {NO_TEXTS}"]}
        types = [t for t in types if t != "contents"]
        warnings.append(f"texts are left out, because they are locked: {NO_TEXTS}")
    filters = {k: v for k, v in (filters or {}).items() if v not in (None, "", [])}
    ignored = sorted(k for k in filters if not any(k in FILTERS[t] for t in types))
    warnings += [f"filter(s) {', '.join(ignored)} do not apply to the selected types and were ignored"] if ignored else []
    cap = per_type or max(limit, 30)
    merged: list[dict[str, Any]] = []
    facets: dict[str, int] = {}
    for t in types:
        # a filter that only exists for other types removes this type when it is the only constraint set for it
        hits = _RUN[t](conn, query, mode, filters, cap, warnings, vectors)
        facets[t] = len(hits)
        top = max((h["score"] for h in hits), default=1.0) or 1.0
        for h in hits:
            h["relevance"] = round(PRIOR[t] * h["score"] / top, 4)
            h["score"] = round(h["score"], 6)
        merged.extend(hits)
    merged.sort(key=lambda h: (-h["relevance"], h["type"], h["id"]))
    effective = mode if mode != "auto" else ("hybrid" if cards_mod.have_vectors(conn, "card", vectors) or not outside.is_locked(conn) and cards_mod.have_vectors(conn, "segment", vectors) else "lexical")
    shown = merged[:limit]
    _complete(conn, shown, today or utc_now())
    return {"query": query, "mode": effective, "types": types, "filters": filters, "total": len(merged), "facets": facets, "results": shown, "warnings": list(dict.fromkeys(warnings))}
