"""Knowledge Cards: validation, candidate retrieval, search, atomic decision commit, merge/retire/update/undo.

Spec: specs/02-knowledge-cards.md, 03-pipelines.md §2–§3, 01-database.md §3. No LLM (ADR-002).
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any

from fsh.core import contradictions, embed, fts, outside, support, versions, vocab
from fsh.core.db import Connection, OperationalError, Row, dumps, loads, savepoint, transaction
from fsh.core.ids import parse_since, utc_now
from fsh.core.normalize import quote_in, quote_key
from fsh.core.output import CliError
from fsh.core.records import schema_errors
from fsh.core.runs import produced_by, renew


GRAMMAR = {
    "rule": re.compile(r"^IF .+? THEN (EXIT_PARTIAL|LONG|SHORT|ADD|EXIT|AVOID|HOLD|SIZE)\b.+", re.DOTALL),
    "setup": re.compile(r"^IF .+? THEN (EXIT_PARTIAL|LONG|SHORT|ADD|EXIT|AVOID|HOLD|SIZE)\b.+", re.DOTALL),
    "observation": re.compile(r"^.+ TENDS TO .+ WHEN .+", re.DOTALL),
    "mechanism": re.compile(r"^.+ CAUSES .+ BECAUSE .+", re.DOTALL),
    "definition": re.compile(r"^[a-z0-9_]+ IS .+", re.DOTALL),
    "metric": re.compile(r"^.+ HAS [a-z0-9_]+ = .+", re.DOTALL),
    "practice": re.compile(r"^.+ (IMPROVES|HURTS) .+", re.DOTALL),
}
GRAMMAR_HINT = {
    "rule": "IF <conditions> THEN <ACTION> <object> … (ACTION: LONG SHORT ADD EXIT EXIT_PARTIAL AVOID HOLD SIZE)",
    "setup": "IF <conditions> THEN <ACTION> <object> …",
    "observation": "<subject> TENDS TO <outcome> WHEN <condition>",
    "mechanism": "<cause> CAUSES <effect> BECAUSE <reason>",
    "definition": "<term_key> IS <definition>",
    "metric": "<subject> HAS <metric_key> = <value>",
    "practice": "<practice> IMPROVES|HURTS <outcome>",
}
ACTION_RE = re.compile(r"\bTHEN (EXIT_PARTIAL|LONG|SHORT|ADD|EXIT|AVOID|HOLD|SIZE)\b")
TIMESTAMP_RE = re.compile(r"\[?\b\d{1,2}:\d{2}(:\d{2})?\b\]?")
EVIDENCE_ORDER = ["anecdotal", "claimed", "backtested", "audited"]
FILTER_FIELDS = ("kind", "domain", "category", "horizon")
CARD_JSON_FIELDS = {"conditions": "conditions_json", "instruments": "instruments_json", "regime": "regime_json",
                    "terms": "terms_json", "aliases": "aliases_json", "entities": "entities_json", "numbers": "numbers_json"}
SEG_LOOKAHEAD = 2
MAX_TERMS = 15


# --- validation -----------------------------------------------------------------------------------------

def _problem(path: str, code: str, problem: str, suggestion: str | None = None) -> dict[str, Any]:
    d = {"path": path, "code": code, "problem": problem}
    if suggestion:
        d["suggestion"] = suggestion
    return d


def _term_surfaces(entry: dict[str, Any]) -> list[str]:
    return [entry["term"], entry["term"].replace("_", " "), entry["label"], *entry["aliases"]]


def validate_card(conn: Connection, card: dict[str, Any], legacy: bool = False) -> tuple[list[dict[str, Any]], list[str]]:
    """All checks of 02 §2.2, never short-circuited. Returns (problems, warnings)."""
    problems: list[dict[str, Any]] = []
    warnings: list[str] = []
    check = card
    cit = card.get("citation") if isinstance(card.get("citation"), dict) else {}
    legacy_cit = legacy and cit.get("segment_seq") is None
    if legacy_cit:
        check = {**card, "citation": {**cit, "segment_seq": 0}}
    for e in schema_errors("card", check):
        problems.append(_problem(e["path"], "VALIDATION_ERROR", e["problem"]))
    if not isinstance(card, dict) or not card.get("kind") in GRAMMAR:
        return problems, warnings

    claim = card.get("claim") or ""
    kind = card["kind"]
    if claim and not GRAMMAR[kind].match(claim):
        problems.append(_problem("/claim", "GRAMMAR_ERROR", f"claim does not match the {kind} grammar", GRAMMAR_HINT[kind]))
    elif claim and kind in ("rule", "setup"):
        m = ACTION_RE.search(claim)
        action = card.get("action")
        if m and action != m.group(1):
            problems.append(_problem("/action", "GRAMMAR_ERROR", f"first action after THEN is {m.group(1)} but action is {action!r}", m.group(1)))
    if claim and kind not in ("rule", "setup") and card.get("action") not in (None, "NONE"):
        problems.append(_problem("/action", "GRAMMAR_ERROR", f"{kind} cards must have action NONE or no action", "NONE"))

    terms = [t for t in card.get("terms", []) if isinstance(t, str)]
    regime = [t for t in card.get("regime", []) if isinstance(t, str)]
    entries: list[dict[str, Any]] = []
    for path, group in (("/terms", terms), ("/regime", regime)):
        for i, t in enumerate(group):
            e = vocab.get(conn, t)
            if e is not None and e["status"] == "active":
                if path == "/terms":
                    entries.append(e)
            else:
                problems.append(_problem(f"{path}/{i}", "VOCAB_UNKNOWN", f"unknown term '{t}'", vocab.suggest(conn, t)))

    haystack = vocab.surface_key(" ".join([claim, card.get("subject", ""), *card.get("conditions", [])]))
    if entries and not any(vocab.surface_key(s) and re.search(rf"(?<!\w){re.escape(vocab.surface_key(s))}(?!\w)", haystack)
                           for e in entries for s in _term_surfaces(e)):
        problems.append(_problem("/terms", "VALIDATION_ERROR", "no term (key, label or alias) appears in the claim, subject or conditions (tag stuffing?)",
                                 "use the surface words of the claim, or add them to aliases of the vocabulary term"))

    for field in ("subject", "claim"):
        if TIMESTAMP_RE.search(card.get(field) or ""):
            problems.append(_problem(f"/{field}", "VALIDATION_ERROR", "timestamps are not allowed", "remove the time reference"))
    for i, c in enumerate(card.get("conditions", [])):
        if isinstance(c, str) and TIMESTAMP_RE.search(c):
            problems.append(_problem(f"/conditions/{i}", "VALIDATION_ERROR", "timestamps are not allowed", "remove the time reference"))

    if cit:
        problems.extend(_check_citation(conn, cit, legacy_cit, legacy, warnings))

    # warnings
    if claim:
        scrubbed = re.sub(r"\b\w*_\w*\b", " ", claim)
        numbers_text = " ".join(str(v) for v in (card.get("numbers") or {}).values())
        missing = [n for n in re.findall(r"(?<![\w.])\d+(?:\.\d+)?", scrubbed) if n not in numbers_text]
        if missing:
            warnings.append(f"numbers in claim not in `numbers`: {', '.join(dict.fromkeys(missing))}")
    for field in ("claim", "subject"):
        text = card.get(field) or ""
        letters = [c for c in text if c.isalpha()]
        if letters and sum(1 for c in letters if c.isascii()) / len(letters) <= 0.8:
            warnings.append(f"{field} does not look English (cards are written in English)")
    return problems, warnings


def _check_citation(conn: Connection, cit: dict[str, Any], legacy_cit: bool, legacy: bool, warnings: list[str]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    cid, seq, quote = cit.get("content_id"), cit.get("segment_seq"), cit.get("quote") or ""
    content = conn.execute("SELECT id, fetch_method FROM contents WHERE id = ?", (cid,)).fetchone() if cid else None
    if content is None:
        out.append(_problem("/citation/content_id", "VALIDATION_ERROR", f"content {cid} does not exist"))
    elif outside.is_locked(conn):  # an answer to "does this quote stand there" would give the words away, one by one
        out.append(_problem("/citation/content_id", outside.TOLD, "an agent outside a session cannot quote what it does not see", outside.HINT))
    elif not content["fetch_method"] and not legacy:
        out.append(_problem("/citation/content_id", "VALIDATION_ERROR", f"content {cid} has no fetch provenance (fetch_method is empty): its text was not fetched by a platform skill",
                            "fetch it with the platform skill (`fetch <url> --ingest --run R`); never write content text yourself (docs/agent-guide.md)"))
    elif legacy_cit:
        n = conn.execute("SELECT COUNT(*) FROM content_segments WHERE content_id = ?", (cid,)).fetchone()[0]
        if n:
            out.append(_problem("/citation/segment_seq", "VALIDATION_ERROR", "content has segments; a citation needs segment_seq (legacy null is only for text-less contents)"))
    elif isinstance(seq, int):
        rows = conn.execute("SELECT seq, text FROM content_segments WHERE content_id = ? AND seq BETWEEN ? AND ? ORDER BY seq",
                            (cid, seq, seq + SEG_LOOKAHEAD)).fetchall()
        if not rows or rows[0]["seq"] != seq:
            out.append(_problem("/citation/segment_seq", "VALIDATION_ERROR", f"segment {seq} of {cid} does not exist"))
        elif not quote_in(quote, " ".join(r["text"] for r in rows)):
            if legacy:  # --legacy relaxes only the quote check; the citation is stored with quote_verified = 0
                warnings.append(f"legacy citation: quote not found in segment {seq} of {cid} (stored unverified)")
            else:
                out.append(_problem("/citation/quote", "QUOTE_NOT_FOUND",
                                    f"quote not found in segments {seq}..{rows[-1]['seq']} (case and punctuation are ignored, words are not)",
                                    "copy the quote exactly from the segment text"))
    sp = cit.get("speaker") or {}
    pid = sp.get("person_id")
    if pid and conn.execute("SELECT 1 FROM persons WHERE id = ?", (pid,)).fetchone() is None:
        out.append(_problem("/citation/speaker/person_id", "VALIDATION_ERROR", f"person {pid} does not exist", "create it with `kb person upsert`"))
    if sp.get("role") in ("commenter", "member") and not pid and not sp.get("handle"):
        out.append(_problem("/citation/speaker/handle", "VALIDATION_ERROR", "commenter/member without person_id needs a handle"))
    return out


def validate_cards(conn: Connection, cards: list[dict[str, Any]], legacy: bool = False) -> dict[str, Any]:
    valid, errors, warnings = [], [], []
    for i, c in enumerate(cards):
        probs, warns = validate_card(conn, c, legacy)
        (errors.append({"index": i, "details": probs}) if probs else valid.append(i))
        warnings.extend(f"card {i}: {w}" for w in warns)
    return {"valid": valid, "errors": errors, "warnings": warnings}


def fingerprint(card: dict[str, Any]) -> str:
    c = card["citation"]
    return hashlib.sha1(f"{quote_key(card['claim'])}|{c['content_id']}|{c.get('segment_seq')}".encode()).hexdigest()


# --- retrieval ------------------------------------------------------------------------------------------

WEIGHTS = "3.0, 2.0, 1.0, 4.0, 1.5, 1.0, 0.5"
SCORE = f"bm25(knowledge_cards_fts, {WEIGHTS})"
ACTIVE_SQL = "NOT IN (SELECT id FROM knowledge_cards WHERE status < 'active' OR status > 'active')"
AMONG_SQL = "IN (SELECT value FROM json_each(?))"
LEX_DEPTH, VEC_DEPTH = 50, 100


def card_row(conn: Connection, card_id: int) -> dict[str, Any] | None:
    r = conn.execute("SELECT * FROM knowledge_cards WHERE id = ?", (card_id,)).fetchone()
    return _card_dict(r) if r else None


def _card_dict(r: Row) -> dict[str, Any]:
    d = dict(r)
    for plain, col in CARD_JSON_FIELDS.items():
        d[plain] = loads(d.pop(col), {} if plain == "numbers" else [])
    return d


def _citations(conn: Connection, card_id: int, limit: int | None = None) -> list[dict[str, Any]]:
    """Every quote of the card, with those that are taken back or reject it; with a `limit` the best ones that say what the card says."""
    sql = ("SELECT c.*, p.canonical_name AS person_name, p.avatar_path AS person_avatar, p.profession AS person_profession, "
           "ct.title AS content_title, ct.url AS content_url, ct.platform AS content_platform "
           f"FROM {'card_backing' if limit else 'card_citations'} c LEFT JOIN persons p ON p.id = c.person_id LEFT JOIN contents ct ON ct.id = c.content_id "
           "WHERE c.card_id = ? ORDER BY c.attribution_confidence DESC, c.id")
    rows = conn.execute(sql + (f" LIMIT {int(limit)}" if limit else ""), (card_id,)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["locator"] = loads(d.pop("locator_json"), {})
        out.append(d)
    return out


def _stats(conn: Connection, card_id: int) -> dict[str, int]:
    r = conn.execute("SELECT citations, persons, contents, contradictions FROM card_stats WHERE card_id = ?", (card_id,)).fetchone()
    return dict(r) if r else {}


class Spec:
    """Normalized retrieval input built from a card or a Query Card (03 §2.1)."""

    def __init__(self, terms: list[str], aliases: list[str], subject_words: list[str], claim_words: list[str],
                 entities: list[str], fts_queries: list[str] | None = None) -> None:
        self.terms, self.aliases, self.subject_words = terms, aliases, subject_words
        self.claim_words, self.entities, self.fts_queries = claim_words, entities, fts_queries or []


def _expand_terms(conn: Connection, terms: list[str], extra_broader: list[str] | None = None) -> list[str]:
    out = list(dict.fromkeys(terms))
    for t in terms:
        e = vocab.resolve(conn, t)
        if e and e["term"] not in out:
            out.append(e["term"])
        if e and e["broader"] and e["broader"] not in out:
            out.append(e["broader"])
    for b in extra_broader or []:
        if b not in out:
            out.append(b)
    return out


def spec_from_card(conn: Connection, card: dict[str, Any]) -> Spec:
    return Spec(_expand_terms(conn, card.get("terms", [])), list(card.get("aliases", [])),
                fts.significant_words(card.get("subject", "")), fts.significant_words(
                    " ".join([card.get("claim", ""), *card.get("conditions", [])]), 15)[:15],
                list(card.get("entities", [])))


def _phrases_to_terms(conn: Connection, text: str) -> list[str]:
    idx = vocab.surface_index(conn)
    words = vocab.surface_key(text).split()
    found: list[str] = []
    for n in (3, 2, 1):
        for i in range(len(words) - n + 1):
            t = idx.get(" ".join(words[i:i + n]))
            if t and t not in found:
                found.append(t)
    return found


def spec_from_query(conn: Connection, q: dict[str, Any]) -> Spec:
    terms = list(q.get("terms", []))
    for t in _phrases_to_terms(conn, " ".join([q.get("question", ""), q.get("subject", ""), *q.get("aliases", [])])):
        if t not in terms:
            terms.append(t)
    return Spec(_expand_terms(conn, terms, q.get("broader_terms")), list(q.get("aliases", [])),
                fts.significant_words(q.get("subject", "") + " " + q.get("question", "")),
                fts.significant_words(q.get("claim_pattern", ""), 15), list(q.get("entities", [])), list(q.get("fts_queries", [])))


def spec_from_text(conn: Connection, text: str) -> Spec:
    return Spec(_expand_terms(conn, _phrases_to_terms(conn, text)), [text], fts.significant_words(text), fts.significant_words(text, 15), [])


def _sub_queries(spec: Spec, locked: bool = False) -> list[tuple[str, list[str], str]]:
    """(name, words or phrases of which any may match, columns). `locked`: for an agent, whom a card that comes would tell that its guess stands in a quote (LCK-R2)."""
    q = [("q_terms", spec.terms, "terms"), ("q_subject", spec.subject_words, "subject"), ("q_claim", spec.claim_words, "{claim conditions}"),
         ("q_alias", [a for a in spec.aliases if a.strip()], "aliases" if locked else "{aliases quotes}"), ("q_entities", spec.entities, "entities")]
    return [(name, words, column) for name, words, column in q if any(words)]


OPEN_COLUMNS = "{subject claim conditions terms aliases entities}"


def _without_quotes(conn: Connection, expr: str) -> str:
    """The same expression, asked of every column but the quotes. It has to be a whole one first: else a bracket of its own could end the one around it."""
    conn.execute("SELECT 1 FROM knowledge_cards_fts WHERE knowledge_cards_fts MATCH ? AND rowid < 0", (expr,)).fetchone()
    return f"{OPEN_COLUMNS} : ({expr})"


def _best_cards(conn: Connection, words: list[str], column: str, depth: int, also: str, args: list[Any], total: int) -> list[int]:
    words = [w for w in words if w]
    counts = {w: conn.execute("SELECT COUNT(*) FROM knowledge_cards_fts WHERE knowledge_cards_fts MATCH ?", (fts.match_any([w], column),)).fetchone()[0]
              for w in words} if total > fts.MANY_ROWS else {}  # in a small base every match is scored, so nobody asks
    return fts.best_rows(conn, "knowledge_cards_fts", SCORE, words, depth, counts, total if counts else 0, column, also, args)


def allowed_cards(conn: Connection, f: dict[str, Any] | None) -> list[int] | None:
    """The active cards that pass every filter; None when no filter is set. The rankings are made among these only (`+rowid`: the word
    index is asked for the words, and each match is tested), so a filter never loses a card because better ones stood before it."""
    f = {k: v for k, v in (f or {}).items() if v}
    where, args = ["k.status = 'active'"], []
    for fld in FILTER_FIELDS:
        if fld in f:
            where.append(f"k.{fld} {AMONG_SQL}")
            args.append(dumps(f[fld]))
    if "instruments" in f:
        where.append(f"EXISTS (SELECT 1 FROM json_each(k.instruments_json) i WHERE i.value {AMONG_SQL})")
        args.append(dumps(f["instruments"]))
    if "evidence_level_min" in f:
        where.append(f"k.evidence_level {AMONG_SQL}")
        args.append(dumps(EVIDENCE_ORDER[EVIDENCE_ORDER.index(f["evidence_level_min"]):]))
    if "min_persons" in f:
        where.append("(SELECT COUNT(DISTINCT c.person_id) FROM card_backing c WHERE c.card_id = k.id) >= ?")
        args.append(f["min_persons"])
    if "person_id" in f:
        where.append(f"k.id IN (SELECT c.card_id FROM card_backing c WHERE c.person_id {AMONG_SQL})")
        args.append(dumps(f["person_id"]))
    if not args:
        return None
    return [r[0] for r in conn.execute(f"SELECT k.id FROM knowledge_cards k WHERE {' AND '.join(where)}", args)]


def _closest(conn: Connection, vectors: embed.Vectors, text: str, depth: int, allowed: list[int] | None) -> list[int]:
    """The active (and allowed) cards nearest to the text."""
    ids = [int(h["ref"]) for h in vectors.search(conn, text, ("card",), depth, None if allowed is None else {str(i) for i in allowed})]
    active = {r[0] for r in conn.execute(f"SELECT id FROM knowledge_cards WHERE status = 'active' AND id {AMONG_SQL}", (dumps(ids),))}
    if len(active) < len(ids) and allowed is None:  # other code ended a card and left its vector: rank again without such cards
        return _closest(conn, vectors, text, depth, [r[0] for r in conn.execute("SELECT id FROM knowledge_cards WHERE status = 'active'")])
    return ids


VEC_WEIGHT = 2.0


def have_vectors(conn: Connection, kind: str, vectors: embed.Vectors | None) -> bool:
    """Without `vectors` the question must not name them: `fsh/commands/_late.py` answers it, and loads `embed` only when there are any."""
    return embed.has_vectors(conn, kind, vectors) if vectors else embed.has_vectors(conn, kind)


def why_words_only(conn: Connection, kind: str, vectors: embed.Vectors | None) -> str | None:
    """Why the vectors that are there cannot be used: they are of another model. None when there are none at all."""
    other = conn.execute("SELECT model FROM embeddings WHERE kind = ? AND length(vector) > 0 LIMIT 1", (kind,)).fetchone()
    if other is None:
        return None
    command = "fsh kb embed sync" + (" --kinds segment" if kind == "segment" else "")
    return f"the stored {kind} vectors are of the model {other[0]}, not {embed.model_id(vectors)}: run `{command}`; until then search uses words only"


def resolve_mode(conn: Connection, mode: str, vector_text: str | None, warnings: list[str], vectors: embed.Vectors | None = None) -> str:
    """`auto` = hybrid when card vectors exist for the configured model, else lexical. Semantic/hybrid without vectors degrades with a
    warning, and so does `auto` when the vectors that are there belong to another model."""
    if mode == "lexical":  # first: a search by words asks for no vector and loads nothing for them
        return mode
    if vector_text and have_vectors(conn, "card", vectors):
        return "hybrid" if mode == "auto" else mode
    why = why_words_only(conn, "card", vectors) if vector_text else None
    if why:
        warnings.append(why)
    elif mode != "auto":
        warnings.append(f"no card embeddings for model {embed.model_id(vectors)}: run `fsh kb embed sync`; using lexical search")
    return "lexical"


def retrieve(conn: Connection, spec: Spec, limit: int = 10, filters: dict[str, Any] | None = None,
             same_citation: tuple[str, int] | None = None, run_id: int | None = None, vector_text: str | None = None,
             mode: str = "lexical", vectors: embed.Vectors | None = None, today: str | None = None) -> dict[str, Any]:
    """Run the sub-queries (BM25 over the canonical form) and the vector query (cosine over card embeddings), both among the active
    cards that pass the filters, fuse with RRF, return `{candidates, siblings, warnings, mode}` (deterministic for a given database
    and model). `today` adds the support of each card on that day."""
    ranks: dict[int, dict[str, int]] = {}
    warnings: list[str] = []
    mode = resolve_mode(conn, mode, vector_text, warnings, vectors)
    allowed = allowed_cards(conn, filters)
    if allowed == []:
        return {"candidates": [], "siblings": [], "warnings": warnings, "mode": mode}
    if mode in ("semantic", "hybrid"):
        for rk, cid in enumerate(_closest(conn, vectors or embed.shared(), vector_text or "", max(VEC_DEPTH, limit), allowed), 1):
            ranks.setdefault(cid, {})["vec"] = rk
    if mode != "semantic":
        also, args = (f"AND +rowid {ACTIVE_SQL}", []) if allowed is None else (f"AND +rowid {AMONG_SQL}", [dumps(allowed)])
        depth, total = max(LEX_DEPTH, limit), conn.execute("SELECT COUNT(*) FROM knowledge_cards").fetchone()[0]
        for name, words, column in _sub_queries(spec, outside.is_locked(conn)):
            for rank, cid in enumerate(_best_cards(conn, words, column, depth, also, args, total), 1):
                ranks.setdefault(cid, {})[name] = rank
        for i, expr in enumerate(spec.fts_queries):  # written by the agent, so it may be no valid expression
            try:
                if outside.is_locked(conn):
                    expr = _without_quotes(conn, expr)
                rows = conn.execute(f"SELECT rowid FROM knowledge_cards_fts WHERE knowledge_cards_fts MATCH ? {also} ORDER BY {SCORE}, rowid LIMIT ?", (expr, *args, depth)).fetchall()
            except OperationalError as e:
                warnings.append(f"q_agent_{i} skipped (FTS syntax error: {e})")
                continue
            for rank, r in enumerate(rows, 1):
                ranks.setdefault(r[0], {})[f"q_agent_{i}"] = rank
    # the vector ranking sees the whole query at once, so it counts double against each BM25 sub-query
    scored = sorted(((-sum((VEC_WEIGHT if n == "vec" else 1.0) / (60 + rk) for n, rk in rs.items()), cid) for cid, rs in ranks.items()))
    # cards of the same run from the same place: shown apart, they are no duplicates
    same = {r[0] for r in conn.execute("SELECT c.card_id FROM card_citations c JOIN knowledge_cards k ON k.id = c.card_id WHERE c.content_id = ? AND c.segment_seq = ? AND k.run_id = ?",
                                       (*same_citation, run_id))} if same_citation and run_id is not None else set()
    chosen = [cid for _, cid in scored if cid not in same][:limit]
    shown = same.union(chosen)
    number = support.of_cards(conn, shown, support.day_number(today)) if today else {}
    items = {cid: {"card": card_row(conn, cid), "citations": _citations(conn, cid, 2), "stats": _stats(conn, cid), **({"support": number[cid]} if today else {}), "score": round(-neg, 6), "score_debug": ranks[cid]}
             for neg, cid in scored if cid in shown}
    return {"candidates": [items[c] for c in chosen], "siblings": [i for c, i in items.items() if c in same], "warnings": warnings, "mode": mode}


def candidates(conn: Connection, cards: list[dict[str, Any]], index: int | None = None, limit: int = 10,
               run_id: int | None = None, vectors: embed.Vectors | None = None, today: str | None = None) -> tuple[list[dict[str, Any]], list[str]]:
    res, warns = [], []
    for i, card in enumerate(cards):
        if index is not None and i != index:
            continue
        cit = card.get("citation", {})
        r = retrieve(conn, spec_from_card(conn, card), limit, None, (cit.get("content_id"), cit.get("segment_seq")), run_id,
                     vector_text=embed.card_text(card), mode="auto", vectors=vectors, today=today)
        res.append({"index": i, "candidates": r["candidates"], "siblings": r["siblings"]})
        warns.extend(r["warnings"])
    return res, warns


def search_cards(conn: Connection, query_card: dict[str, Any] | None = None, text: str | None = None,
                 limit: int = 30, mode: str = "auto", extra_filters: dict[str, Any] | None = None,
                 vectors: embed.Vectors | None = None, today: str | None = None) -> dict[str, Any]:
    """`mode`: lexical (BM25 only) | semantic (vectors only) | hybrid (RRF of both) | auto (hybrid when vectors exist).
    The query must already be English: a Query Card is, of a free `--text` the caller has seen to it."""
    if mode not in ("auto", "lexical", "semantic", "hybrid"):
        raise CliError("USAGE", f"unknown mode {mode!r}", "auto | lexical | semantic | hybrid")
    if query_card is not None:
        errs = schema_errors("query_card", query_card)
        if errs:
            raise CliError("VALIDATION_ERROR", "query card failed validation", details=[_problem(e["path"], "VALIDATION_ERROR", e["problem"]) for e in errs])
        spec, filters, vtext = spec_from_query(conn, query_card), query_card.get("filters"), embed.query_text(query_card)
    elif text:
        spec, filters, vtext = spec_from_text(conn, text), None, text
    else:
        raise CliError("USAGE", "give --query-card or --text")
    if extra_filters:
        filters = {**(filters or {}), **extra_filters}
    r = retrieve(conn, spec, limit, filters, vector_text=vtext, mode=mode, vectors=vectors, today=today)
    return {"results": r["candidates"], "terms_used": spec.terms, "warnings": r["warnings"], "mode": r["mode"] if mode == "auto" else mode}


# --- commit ---------------------------------------------------------------------------------------------

def _snapshot(conn: Connection, card_id: int, reason: str, run_id: int | None) -> int:
    r = conn.execute("SELECT * FROM knowledge_cards WHERE id = ?", (card_id,)).fetchone()
    snap = dict(r)
    snap["citation_ids"] = [x[0] for x in conn.execute("SELECT id FROM card_citations WHERE card_id = ? ORDER BY id", (card_id,))]
    snap["links"] = [dict(x) for x in conn.execute("SELECT * FROM card_links WHERE from_card = ? OR to_card = ?", (card_id, card_id))]
    cur = conn.execute("INSERT INTO card_history (card_id, snapshot_json, reason, run_id) VALUES (?, ?, ?, ?)", (card_id, dumps(snap), reason, run_id))
    return int(cur.lastrowid)


def _insert_card(conn: Connection, card: dict[str, Any], run_id: int, version: str) -> int:
    cur = conn.execute(
        """INSERT INTO knowledge_cards (card_version, kind, domain, category, subject, claim, conditions_json, action, horizon,
               instruments_json, regime_json, terms_json, aliases_json, entities_json, numbers_json, evidence_level,
               invalidation, notes, transformer_version, produced_by, run_id)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (card["card_version"], card["kind"], card["domain"], card["category"], card["subject"], card["claim"],
         dumps(card.get("conditions", [])), card.get("action") or "NONE", card.get("horizon") or "n/a",
         dumps(card.get("instruments", [])), dumps(card.get("regime", [])), dumps(card["terms"]),
         dumps(card.get("aliases", [])), dumps(card.get("entities", [])), dumps(card.get("numbers", {})),
         card["evidence_level"], card.get("invalidation"), card.get("notes"), version,
         produced_by(conn, run_id), run_id),
    )
    return int(cur.lastrowid)


# The last day on which a text can have been published, in UTC: with only a month or a year the last day of it. None: it does not say. Migration 013 says the same.
SAID_ON = """CASE WHEN published_at GLOB '[12][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]*' THEN COALESCE(date(published_at), date(substr(published_at, 1, 10)))
           WHEN published_at GLOB '[12][0-9][0-9][0-9]-[0-9][0-9]' THEN date(published_at || '-01', '+1 month', '-1 day')
           WHEN published_at GLOB '[12][0-9][0-9][0-9]' THEN published_at || '-12-31' END"""


def _insert_citation(conn: Connection, card_id: int, cit: dict[str, Any], stance: str, level: str, run_id: int, version: str) -> int | None:
    """The quote with the evidence that it brings itself. The same place supports a card once; nobody turns it round or brings it back by saying it again."""
    seq = cit.get("segment_seq")
    old = conn.execute("SELECT id, stance, withdrawn_at FROM card_citations WHERE card_id = ? AND content_id = ? AND segment_seq = ?", (card_id, cit["content_id"], seq)).fetchone()
    if old and old["withdrawn_at"]:
        raise CliError("CONFLICT", f"quote {old['id']} of the same place was taken back on {old['withdrawn_at'][:10]}", f"`fsh card quote {old['id']} --restore --reason …` brings it back, when it is right after all")
    if old and (old["stance"] == "disputes") != (stance == "disputes"):
        raise CliError("CONFLICT", f"quote {old['id']} of the same place already stands {'against' if old['stance'] == 'disputes' else 'for'} card {card_id}", f"`fsh card quote {old['id']} --stance {stance} --reason …` corrects it")
    locator = cit.get("locator") or {}
    if seq is not None:
        r = conn.execute("SELECT locator_json FROM content_segments WHERE content_id = ? AND seq = ?", (cit["content_id"], seq)).fetchone()
        locator = loads(r["locator_json"], {}) if r else locator
    from fsh.core import persons
    sp = cit["speaker"]
    if sp.get("person_id"):
        sp = {**sp, "person_id": persons.resolve_id(conn, sp["person_id"])}
    role = sp["role"]
    # Before the quote is stored: from then on it counts for the person, or for nobody in particular.
    if sp.get("person_id") and role != "unknown" and not persons.cited(conn, sp["person_id"], cit["content_id"], role, sp["confidence"], run_id, sp.get("handle")):
        sp = {**sp, "person_id": None}
    verified = 0 if seq is None else int(quote_in(cit["quote"], " ".join(
        r[0] for r in conn.execute("SELECT text FROM content_segments WHERE content_id = ? AND seq BETWEEN ? AND ? ORDER BY seq", (cit["content_id"], seq, seq + SEG_LOOKAHEAD)))))
    cur = conn.execute(
        """INSERT OR IGNORE INTO card_citations (card_id, content_id, segment_seq, locator_json, person_id, author_handle,
               speaker_role, attribution_confidence, quote, quote_verified, stance, evidence_level, said_on, run_id, skill_version, added_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (card_id, cit["content_id"], seq, dumps(locator), sp.get("person_id"), sp.get("handle"), role, sp["confidence"],
         cit["quote"], verified, stance, level, said_on(conn, cit["content_id"], now := utc_now()), run_id, version, now),
    )
    return int(cur.lastrowid) if cur.rowcount else None


def said_on(conn: Connection, content_id: str, stored_at: str) -> str:
    """The day of a quote: the last one on which it can have been said. A text without a day, or with one that is still to come, was there when it was stored."""
    r = conn.execute(f"SELECT {SAID_ON} FROM contents WHERE id = ?", (content_id,)).fetchone()
    return min(r[0] or stored_at[:10], stored_at[:10]) if r else stored_at[:10]


def _union(old: list[Any], add: list[Any]) -> list[Any]:
    return list(dict.fromkeys([*old, *add]))


def apply_updates(conn: Connection, target: dict[str, Any], upd: dict[str, Any]) -> dict[str, Any]:
    """Apply the allowed `refines` updates (03 §3.4); returns the column changes."""
    ch: dict[str, Any] = {}
    details: list[dict[str, Any]] = []
    if upd.get("conditions_add"):
        conds = _union(target["conditions"], upd["conditions_add"])
        if len(conds) > 12:
            details.append(_problem("/updates/conditions_add", "VALIDATION_ERROR", "at most 12 conditions per card"))
        ch["conditions_json"] = dumps(conds)
    if upd.get("numbers_set"):
        nums = dict(target["numbers"])
        for k, v in upd["numbers_set"].items():
            if k in nums and str(nums[k]) != str(v):
                details.append(_problem(f"/updates/numbers_set/{k}", "VALIDATION_ERROR", f"{k} is already {nums[k]!r}; put the conflicting number in notes_append"))
            nums[k] = v
        ch["numbers_json"] = dumps(nums)
    if upd.get("terms_add"):
        for t in upd["terms_add"]:
            e = vocab.get(conn, t)
            if e is None or e["status"] != "active":
                details.append(_problem("/updates/terms_add", "VOCAB_UNKNOWN", f"unknown term '{t}'", vocab.suggest(conn, t)))
        terms = _union(target["terms"], upd["terms_add"])
        if len(terms) > MAX_TERMS:
            details.append(_problem("/updates/terms_add", "VALIDATION_ERROR", f"at most {MAX_TERMS} terms per card"))
        ch["terms_json"] = dumps(terms)
    if upd.get("aliases_add"):
        ch["aliases_json"] = dumps(_union(target["aliases"], upd["aliases_add"])[:20])
    if upd.get("entities_add"):
        ch["entities_json"] = dumps(_union(target["entities"], upd["entities_add"])[:20])
    if upd.get("notes_append"):
        notes = "\n".join(x for x in (target.get("notes"), upd["notes_append"]) if x)
        if len(notes) > 500:
            details.append(_problem("/updates/notes_append", "VALIDATION_ERROR", "notes would exceed 500 characters"))
        ch["notes"] = notes
    if upd.get("evidence_level_upgrade"):
        if EVIDENCE_ORDER.index(upd["evidence_level_upgrade"]) > EVIDENCE_ORDER.index(target["evidence_level"]):
            ch["evidence_level"] = upd["evidence_level_upgrade"]
        else:
            details.append(_problem("/updates/evidence_level_upgrade", "VALIDATION_ERROR", "evidence level can only be raised"))
    if upd.get("invalidation_set"):
        if target.get("invalidation"):
            details.append(_problem("/updates/invalidation_set", "VALIDATION_ERROR", "invalidation is already set"))
        else:
            ch["invalidation"] = upd["invalidation_set"]
    if details:
        raise CliError(details[0]["code"], "update rejected", details=details)
    return ch


def _set_cols(conn: Connection, card_id: int, changes: dict[str, Any]) -> None:
    if changes:
        if changes.get("status", "active") != "active":
            embed.drop_vector(conn, "card", str(card_id))
        sets = ", ".join(f"{k} = ?" for k in changes)
        conn.execute(f"UPDATE knowledge_cards SET {sets}, updated_at = ? WHERE id = ?", [*changes.values(), utc_now(), card_id])


def _strongest(conn: Connection, ids: list[int]) -> dict[int, str]:
    """The strongest evidence of each card: of its live quotes for it and of the cards that were merged into it, with their quotes. Its own level counts, too."""
    out: dict[int, str] = {}
    for card_id, level in conn.execute(f"{support.FAMILY} SELECT f.top, k.evidence_level FROM family f JOIN knowledge_cards k ON k.id = f.id UNION SELECT f.top, c.evidence_level FROM family f "
                                       "JOIN card_citations c ON c.card_id = f.id WHERE c.withdrawn_at IS NULL AND c.stance <> 'disputes'", (dumps(ids),)):
        out[card_id] = max(out.get(card_id, level), level, key=EVIDENCE_ORDER.index)
    return out


def too_low(conn: Connection, ids: list[int]) -> list[int]:
    """Those of these cards that show less than CNF-R7 asks for: an older version left them so, or an undo took the level back while the quote stayed."""
    shown = {r["id"]: r["evidence_level"] for r in conn.execute(f"SELECT id, evidence_level FROM knowledge_cards WHERE id {AMONG_SQL}", (dumps(ids),))}
    return sorted(i for i, level in _strongest(conn, ids).items() if level != shown[i])


def _raise_evidence(conn: Connection, card_id: int, run_id: int, kept: tuple[int, ...] = ()) -> None:
    """CNF-R7: a card shows at least the evidence of its strongest live quote for it, and of a card merged into it. Never lower. `kept`: the cards of which the
    caller has a snapshot from before its change. Goes on to the card that this one was merged into. Part of the caller's transaction."""
    into: int | None = card_id
    while into is not None:
        card = conn.execute("SELECT id, evidence_level, merged_into FROM knowledge_cards WHERE id = ?", (into,)).fetchone()
        level = _strongest(conn, [into])[into]
        if level != card["evidence_level"]:
            if into not in kept:
                _snapshot(conn, into, f"evidence {level}, from a quote", run_id)
            _set_cols(conn, into, {"evidence_level": level})
        into = card["merged_into"]


def commit_one(conn: Connection, dec: dict[str, Any], run_id: int, legacy: bool = False, version: str = versions.BY_HAND) -> dict[str, Any]:
    """Apply one decision. Caller provides the transaction/savepoint."""
    probe = dec
    cit = (dec.get("new_card") or {}).get("citation") if isinstance(dec, dict) else None
    if legacy and isinstance(cit, dict) and cit.get("segment_seq") is None:
        probe = {**dec, "new_card": {**dec["new_card"], "citation": {**cit, "segment_seq": 0}}}
    errs = schema_errors("decision", probe)
    if errs:
        raise CliError("VALIDATION_ERROR", "decision failed schema validation", details=[_problem(e["path"], "VALIDATION_ERROR", e["problem"]) for e in errs])
    kind, card = dec["decision"], dec["new_card"]
    links = dec.get("links") or []
    if kind in ("related", "contradicts") and not any(l["relation"] == kind for l in links):
        raise CliError("VALIDATION_ERROR", f"a '{kind}' decision needs at least one link with relation '{kind}'",
                       details=[_problem("/links", "VALIDATION_ERROR", f"missing {kind} link")])
    probs, _ = validate_card(conn, card, legacy)
    if probs:
        raise CliError(probs[0]["code"], f"new_card failed validation ({len(probs)} problem(s))", details=probs)

    fp = fingerprint(card)
    prior = conn.execute("SELECT id, decision, result_card, target_card FROM dedup_decisions WHERE fingerprint = ?", (fp,)).fetchone()
    if prior:
        return {"status": "already_committed", "decision": prior["decision"], "result_card": prior["result_card"], "target_card": prior["target_card"]}

    target_id = dec.get("target_card_id")
    target = None
    if kind in ("same", "refines", "disputes"):
        target = card_row(conn, target_id)
        if target is None or target["status"] != "active":
            raise CliError("CONFLICT", f"target card {target_id} is not active (merged/retired since candidates were fetched)",
                           "re-run `kb card candidates` for this card and decide again")
    for l in links:
        if card_row(conn, l["to_card"]) is None:
            raise CliError("NOT_FOUND", f"linked card {l['to_card']} not found")

    if kind == "same":
        result = target_id
        merged = {"aliases_json": dumps(_union(target["aliases"], card.get("aliases", []))[:20]),
                  "entities_json": dumps(_union(target["entities"], card.get("entities", []))[:20])}
        more = merged["aliases_json"] != dumps(target["aliases"]) or merged["entities_json"] != dumps(target["entities"])
        if more:
            _snapshot(conn, target_id, "dedup same: union aliases/entities", run_id)
            _set_cols(conn, target_id, merged)
        _insert_citation(conn, result, card["citation"], "supports", card["evidence_level"], run_id, version)
        _raise_evidence(conn, target_id, run_id, (target_id,) if more else ())
    elif kind == "disputes":  # somebody rejects the claim and has none of their own: only the quote is new
        result = target_id
        _insert_citation(conn, result, card["citation"], "disputes", card["evidence_level"], run_id, version)
    elif kind == "refines":
        result = target_id
        updates = dict(dec.get("updates") or {})
        if updates.get("evidence_level_upgrade") == target["evidence_level"]:  # an earlier quote has raised the card already
            del updates["evidence_level_upgrade"]
        changes = apply_updates(conn, target, updates)
        _snapshot(conn, target_id, "dedup refines", run_id)
        _set_cols(conn, target_id, changes)
        _insert_citation(conn, result, card["citation"], "refines", card["evidence_level"], run_id, version)
        _raise_evidence(conn, target_id, run_id, (target_id,))
    else:
        result = _insert_card(conn, card, run_id, version)
        _insert_citation(conn, result, card["citation"], "supports", card["evidence_level"], run_id, version)

    from_card, settled = result, []
    for l in links:
        if l["to_card"] == from_card:
            continue
        if l["relation"] == "contradicts":
            if not contradictions.declare(conn, from_card, l["to_card"], l.get("rationale") or dec["rationale"], run_id):
                settled += [{"id": r["id"], "state": r["state"]} for r in contradictions.between(conn, from_card, l["to_card"]) if r["state"] != support.OPEN]
        else:
            conn.execute("INSERT OR IGNORE INTO card_links (from_card, to_card, relation, rationale, run_id) VALUES (?, ?, ?, ?, ?)",
                         (from_card, l["to_card"], l["relation"], l.get("rationale"), run_id))
    conn.execute(
        """INSERT INTO dedup_decisions (fingerprint, new_card_json, candidate_ids_json, decision, target_card, result_card,
               rationale, produced_by, run_id, transformer_version) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (fp, dumps(card), dumps(dec["candidate_ids"]), kind, target_id if target else None, result, dec["rationale"], produced_by(conn, run_id), run_id, version),
    )
    return {"status": "committed", "decision": kind, "result_card": result, "target_card": target_id if target else None,
            **({"settled_before": settled, "note": "these contradictions stay as they were decided; `fsh review decide <id> --type contradiction --as open` opens one again"} if settled else {})}


def commit_decisions(conn: Connection, decisions: list[dict[str, Any]], run_id: int, legacy: bool = False, made_by: versions.Follows | None = None) -> list[dict[str, Any]]:
    """One BEGIN IMMEDIATE for the file, one SAVEPOINT per decision: a failed decision rolls back only itself. `made_by`: the instructions of the session that hands
    them in; whether these still may store is asked in this very step (SKL-R9)."""
    versions.must_have(conn)
    results: list[dict[str, Any]] = []
    with transaction(conn):
        version = versions.may_store(conn, made_by, run_id)
        for i, dec in enumerate(decisions):
            try:
                with savepoint(conn, "decision"):
                    res = commit_one(conn, dec, run_id, legacy, version)
                results.append({"index": i, **res})
            except CliError as e:
                err = {"code": e.code, "message": e.message}
                if e.hint:
                    err["hint"] = e.hint
                if e.details:
                    err["details"] = e.details
                results.append({"index": i, "status": "error", "error": err})
        if any(r["status"] == "committed" for r in results):
            renew(conn, run_id)
    return results


# --- get / list / maintenance ---------------------------------------------------------------------------

def get_card(conn: Connection, card_id: int, citations: bool = False, links: bool = False, history: bool = False, why: bool = False, as_of: str | None = None,
             today: str | None = None) -> dict[str, Any]:
    """`as_of`: the support is that of this day; everything else about the card is as it is now."""
    card = card_row(conn, card_id)
    if card is None:
        raise CliError("NOT_FOUND", f"card {card_id} not found")
    day = support.asked_day(as_of, today or utc_now())
    card["stats"] = _stats(conn, card_id)
    quotes, against = support.histories(conn, [card_id])[card_id]
    card["support"] = support.support(quotes, against, day)
    card["parts"] = _parts(conn, quotes, against, day)
    if as_of:
        card["as_of"] = as_of
    if why:
        card["why"] = _why(conn, card_id, quotes, day)
    if citations:
        card["citations"] = _citations(conn, card_id)
    if links:
        card["links"] = [dict(r) for r in conn.execute("SELECT * FROM card_links WHERE from_card = ? OR to_card = ? ORDER BY relation, from_card, to_card", (card_id, card_id))]
        _name_the_others(conn, card_id, card["links"], day)
    if history:
        card["history"] = [{"id": r["id"], "reason": r["reason"], "at": r["at"], "run_id": r["run_id"]}
                           for r in conn.execute("SELECT id, reason, at, run_id FROM card_history WHERE card_id = ? ORDER BY id", (card_id,))]
    return card


def _parts(conn: Connection, quotes: list[support.Said], against: list[support.Contradiction], day: int) -> list[dict[str, Any]]:
    """Who makes up the number: everybody who counts, on which side, and by which quote: the strongest of that side, of this card before another one, then the
    newest. `person` is null for all voices together of whom it is not settled who they are; `through_card`: they count by a quote of a card that contradicts this one."""
    own, counted = {q.quote for q in quotes}, support.counted(quotes, against, day)
    parts = []
    for person, (is_against, weight) in support.sides(counted, day).items():
        best = max((q for q in counted if q.person == person and q.against == is_against), key=lambda q: (support.weight(q, day), q.quote in own, q.said, q.quote))
        parts.append((person, is_against, weight, best))
    names = {r["id"]: r["canonical_name"] for r in conn.execute(f"SELECT id, canonical_name FROM persons WHERE id {support.AMONG}", (dumps([p for p, *_ in parts if p]),))}
    through = {r["id"]: r["card_id"] for r in conn.execute(f"SELECT id, card_id FROM card_citations WHERE id {support.AMONG}", (dumps([q.quote for *_, q in parts if q.quote not in own]),))}
    parts.sort(key=lambda p: (p[1], -p[2], p[0] is None, p[0] or ""))
    return [{"side": "against" if is_against else "for", "person": {"id": person, "name": names.get(person, person)} if person else None, "evidence_level": best.level, "weight": weight,
             "through_card": through.get(best.quote)} for person, is_against, weight, best in parts]


def _name_the_others(conn: Connection, card_id: int, links: list[dict[str, Any]], day: int) -> None:
    """The card at the other end of each link, with its support."""
    ends = {l["to_card"] if l["from_card"] == card_id else l["from_card"] for l in links}
    value = support.of_cards(conn, sorted(ends), day)
    subjects = {r["id"]: r["subject"] for r in conn.execute(f"SELECT id, subject FROM knowledge_cards WHERE id {support.AMONG}", (dumps(sorted(ends)),))}
    for l in links:
        other = l["to_card"] if l["from_card"] == card_id else l["from_card"]
        l["other"] = {"id": other, "subject": subjects[other], "support": value[other]}


def _reasons(conn: Connection, card_id: int) -> dict[int, str]:
    """Why each quote was taken back, the last time that it was: `change_quote` writes it into the history of the card. An agent does not see each reason, and of
    one that it does not see it could be any quote's: so none from before it counts."""
    out: dict[int, str] = {}
    for (text,) in conn.execute(f"{support.FAMILY} SELECT h.reason FROM family f JOIN card_history h ON h.card_id = f.id WHERE h.reason LIKE 'quote % taken back%' OR h.reason = '' ORDER BY h.id", (dumps([card_id]),)):
        if m := re.fullmatch(r"quote (\d+) taken back[^:]*: (.*)", text, re.S):
            out[int(m[1])] = m[2]
        else:
            out.clear()
    return out


def _why(conn: Connection, card_id: int, quotes: list[support.Said], day: int) -> list[dict[str, Any]]:
    """The chain of each quote, from the words to the decision that stored them, and what it counted on that day."""
    from fsh.core import persons
    live = {q.quote: q for q in support.known(quotes, day)}
    back: dict[int, str] | None = None
    decisions: dict[tuple[str, int | None], dict[str, Any]] = {}
    for d in conn.execute(f"{support.FAMILY} SELECT d.id, d.decision, d.rationale, d.produced_by, d.transformer_version, d.reviewed, d.created_at, json_extract(d.new_card_json, '$.citation.content_id') AS content_id, "
                          "CAST(json_extract(d.new_card_json, '$.citation.segment_seq') AS INTEGER) AS seq FROM family f JOIN dedup_decisions d ON d.result_card = f.id ORDER BY d.id", (dumps([card_id]),)):
        decisions.setdefault((d["content_id"], d["seq"]), {k: d[k] for k in ("id", "decision", "rationale", "produced_by", "transformer_version", "reviewed", "created_at")})
    out = []
    for c in conn.execute("SELECT c.*, t.title, t.url, t.published_at, t.fetched_at, t.fetch_method, p.canonical_name, r.skill, r.harness, r.model, r.started_at FROM card_citations c JOIN contents t ON t.id = c.content_id "
                          "LEFT JOIN persons p ON p.id = c.person_id LEFT JOIN agent_runs r ON r.id = c.run_id WHERE c.card_id = ? ORDER BY c.said_on, c.id", (card_id,)):
        q = live.get(c["id"])
        states = conn.execute("SELECT at, person_id, stance, evidence_level, live FROM quote_states WHERE citation_id = ? ORDER BY id", (c["id"],)).fetchall()
        method = c["fetch_method"] or ""
        if c["withdrawn_at"] and back is None:
            back = _reasons(conn, card_id)
        out.append({
            "citation_id": c["id"], "quote": c["quote"], "stance": c["stance"], "quote_verified": bool(c["quote_verified"]),
            "content_id": c["content_id"], "title": c["title"], "link": c["url"], "place": {"segment_seq": c["segment_seq"], **loads(c["locator_json"], {})},
            "day_said": c["said_on"], "day_given_by_source": c["published_at"], "day_read": c["fetched_at"], "day_stored": c["added_at"], "read_with": method or None, "logged_in_browser": method.startswith("browser"),
            "person": {"id": c["person_id"], "name": c["canonical_name"], "handle": c["author_handle"], "role": c["speaker_role"], **persons.speaks(conn, c["person_id"], c["content_id"])},
            "run": {"id": c["run_id"], "skill": c["skill"], "harness": c["harness"], "model": c["model"], "started_at": c["started_at"], "instructions": c["skill_version"] if "skill_version" in c.keys() else None} if c["run_id"] is not None else None,
            "decision": decisions.get((c["content_id"], c["segment_seq"])),
            "counts": {"side": "against" if q.against else "for", "person": q.person or "not settled: counts together with all others who are not", "evidence_level": q.level, "days_old": day - q.said,
                       "age_share": support.age_share(q.kind, day - q.said), "weight": support.weight(q, day)} if q else None,
            **({"taken_back": c["withdrawn_at"], "taken_back_why": (back or {}).get(c["id"])} if c["withdrawn_at"] else {}),
            **({"changes": [{**dict(s), "live": bool(s["live"])} for s in states]} if len(states) > 1 else {}),
        })
    return out


MOST_COUNTED, LOOKED_AT = 4000, 2000


def by_support(conn: Connection, today: str) -> dict[str, Any]:
    """The active cards by the tens of their support today. Up to 4,000 cards all are counted; of more only 2,000, spread evenly over the whole store, so the
    same store gives the same answer, and the numbers are worked out for all: `looked_at` is then less than `of`."""
    ids = [r[0] for r in conn.execute("SELECT id FROM knowledge_cards WHERE status = 'active' ORDER BY id")]
    looked = ids if len(ids) <= MOST_COUNTED else [ids[i * len(ids) // LOOKED_AT] for i in range(LOOKED_AT)]
    tens = dict.fromkeys(range(0, 100, 10), 0)
    for s in support.of_cards(conn, looked, support.day_number(today)).values():
        if s["value"] is not None:
            tens[s["value"] // 10 * 10] += 1
    return {"looked_at": len(looked), "of": len(ids), "bins": [{"from": ten, "cards": round(n * len(ids) / max(1, len(looked)))} for ten, n in tens.items()]}


def list_cards(conn: Connection, person: str | None = None, category: str | None = None, status: str | None = "active",
               since: str | None = None, limit: int = 50, newest: bool = False, kind: str | None = None, domain: str | None = None,
               evidence: str | None = None, horizon: str | None = None, action: str | None = None, today: str | None = None) -> list[dict[str, Any]]:
    sql, args = "SELECT k.id FROM knowledge_cards k WHERE 1=1", []
    if status:
        sql += " AND k.status = ?"
        args.append(status)
    if category:
        sql += " AND k.category = ?"
        args.append(category)
    for col, val in (("kind", kind), ("domain", domain), ("evidence_level", evidence), ("horizon", horizon), ("action", action)):
        if val:
            sql += f" AND k.{col} = ?"
            args.append(val)
    if since:
        sql += " AND k.created_at >= ?"
        args.append(parse_since(since))
    if person:
        sql += " AND EXISTS (SELECT 1 FROM card_backing c WHERE c.card_id = k.id AND c.person_id = ?)"
        args.append(person)
    sql += " ORDER BY k.id DESC LIMIT ?" if newest else " ORDER BY k.id LIMIT ?"
    args.append(limit)
    out = []
    for r in conn.execute(sql, args):
        c = card_row(conn, r["id"])
        out.append({k: c[k] for k in ("id", "kind", "category", "subject", "claim", "terms", "evidence_level", "status")} | {"stats": _stats(conn, r["id"])})
    number = support.of_cards(conn, [c["id"] for c in out], support.day_number(today or utc_now()))
    for c in out:
        c["support"] = number[c["id"]]
    attach_people(conn, out)
    return out


def attach_people(conn: Connection, cards: list[dict[str, Any]]) -> None:
    """Add `people` (who said it: id, name, avatar, profession) and `source` (first citation: title, url, platform) to card summaries, in two queries."""
    if not cards:
        return
    ids = [c["id"] for c in cards]
    marks = ",".join("?" * len(ids))
    people: dict[int, list[dict[str, Any]]] = {}
    for r in conn.execute(
            f"SELECT c.card_id, p.id, p.canonical_name AS name, p.avatar_path AS avatar, p.profession FROM card_backing c "
            f"JOIN persons p ON p.id = c.person_id WHERE c.card_id IN ({marks}) GROUP BY c.card_id, p.id, p.canonical_name, p.avatar_path, p.profession ORDER BY c.card_id, MAX(c.attribution_confidence) DESC, p.id", ids):
        people.setdefault(r["card_id"], []).append({"id": r["id"], "name": r["name"], "avatar": r["avatar"], "profession": r["profession"]})
    first: dict[int, dict[str, Any]] = {}
    for r in conn.execute(
            f"SELECT c.card_id, c.content_id, c.segment_seq, ct.title, ct.url, ct.platform, ct.author_handle FROM card_backing c "
            f"JOIN contents ct ON ct.id = c.content_id WHERE c.card_id IN ({marks}) ORDER BY c.id DESC", ids):
        first[r["card_id"]] = {"content_id": r["content_id"], "segment_seq": r["segment_seq"], "title": r["title"], "url": r["url"], "platform": r["platform"], "author_handle": r["author_handle"]}
    for c in cards:
        c["people"] = people.get(c["id"], [])[:4]
        c["source"] = first.get(c["id"])


def _require_active(conn: Connection, card_id: int) -> dict[str, Any]:
    c = card_row(conn, card_id)
    if c is None:
        raise CliError("NOT_FOUND", f"card {card_id} not found")
    if c["status"] != "active":
        raise CliError("CONFLICT", f"card {card_id} is {c['status']}")
    return c


DIRECT_FIELDS = ("kind", "category", "domain", "claim", "subject")


def update_card(conn: Connection, card_id: int, patch: dict[str, Any], reason: str, run_id: int) -> dict[str, Any]:
    with transaction(conn):
        card = _require_active(conn, card_id)
        direct = {k: patch[k] for k in DIRECT_FIELDS if k in patch}
        ops = {k: v for k, v in patch.items() if k not in DIRECT_FIELDS}
        unknown = set(ops) - {"conditions_add", "numbers_set", "aliases_add", "terms_add", "entities_add", "notes_append",
                              "evidence_level_upgrade", "invalidation_set"}
        if unknown:
            raise CliError("VALIDATION_ERROR", f"fields not allowed in update: {', '.join(sorted(unknown))}")
        changes = apply_updates(conn, card, ops)
        probe = {**card, **direct}
        if direct:
            sample = {"card_version": 1, "kind": probe["kind"], "domain": probe["domain"], "category": probe["category"],
                      "subject": probe["subject"], "claim": probe["claim"], "terms": probe["terms"], "evidence_level": probe["evidence_level"],
                      "citation": {"content_id": "x", "segment_seq": 0, "quote": "placeholder quote", "speaker": {"role": "unknown", "confidence": 1}},
                      "action": probe["action"]}
            probs = [p for p in (_problem(e["path"], "VALIDATION_ERROR", e["problem"]) for e in schema_errors("card", sample)) if not p["path"].startswith("/citation")]
            if not GRAMMAR[probe["kind"]].match(probe["claim"]):
                probs.append(_problem("/claim", "GRAMMAR_ERROR", f"claim does not match the {probe['kind']} grammar", GRAMMAR_HINT[probe["kind"]]))
            if probs:
                raise CliError(probs[0]["code"], "update rejected", details=probs)
        _snapshot(conn, card_id, reason, run_id)
        _set_cols(conn, card_id, {**changes, **direct})
        renew(conn, run_id)
    return get_card(conn, card_id)


def retire_card(conn: Connection, card_id: int, reason: str, run_id: int) -> dict[str, Any]:
    with transaction(conn):
        _require_active(conn, card_id)
        _snapshot(conn, card_id, f"retire: {reason}", run_id)
        _set_cols(conn, card_id, {"status": "retired"})
        renew(conn, run_id)
        still = _stats(conn, card_id)["contradictions"]
    return {"card_id": card_id, "status": "retired", **({"note": f"{still} open contradiction(s) with it still lower the support of the other card: `fsh review list --type contradiction`"} if still else {})}


def _settle_cards(conn: Connection, cards: list[int]) -> dict[int, str]:
    """CNF-R4: an active card without a live quote is suspended, and one that was suspended comes back with a live quote. A card that somebody has retired
    stays retired, and one whose text `forget` has taken has nothing to come back with. Answers what changed. Part of the caller's transaction."""
    from fsh.core.forget import GONE, suspend
    now, done = utc_now(), {}
    for card_id in cards:
        c = conn.execute("SELECT status, claim, EXISTS (SELECT 1 FROM card_citations WHERE card_id = k.id AND withdrawn_at IS NULL) AS live, "
                         "(SELECT id FROM card_suspensions WHERE card_id = k.id AND ended_at IS NULL) AS waits FROM knowledge_cards k WHERE id = ?", (card_id,)).fetchone()
        if c is None or c["status"] == "merged":
            continue
        if not c["live"] and c["status"] == "active":
            if c["waits"] is not None:
                _set_cols(conn, card_id, {"status": "retired"})
            elif suspend(conn, card_id, "no live quote is left", now):
                embed.drop_vector(conn, "card", str(card_id))
            done[card_id] = "suspended"
        elif c["live"] and c["waits"] is not None and c["claim"] != GONE:
            conn.execute("UPDATE card_suspensions SET ended_at = ? WHERE id = ?", (now, c["waits"]))
            if c["status"] != "active":
                _set_cols(conn, card_id, {"status": "active"})
            done[card_id] = "active again"
    return done


STANCES = ("supports", "refines", "disputes")


def change_quote(conn: Connection, citation_id: int, reason: str, run_id: int, live: bool | None = None, level: str | None = None, stance: str | None = None) -> dict[str, Any]:
    """Take a quote back, bring it back, or correct its strength or its side, from today on: a past day keeps its number (CNF-R5)."""
    if len((reason or "").strip()) < 3:
        raise CliError("VALIDATION_ERROR", "a change needs a reason")
    with transaction(conn):
        c = conn.execute("SELECT card_id, stance, evidence_level, added_at, withdrawn_at FROM card_citations WHERE id = ?", (citation_id,)).fetchone()
        if c is None:
            raise CliError("NOT_FOUND", f"citation {citation_id} not found", "`fsh card get <id> --why` shows the quotes of a card")
        changes: dict[str, Any] = {}
        if live is not None and live is not (c["withdrawn_at"] is None):
            changes["withdrawn_at"] = None if live else utc_now()
        if level and level != c["evidence_level"]:
            old = conn.execute("SELECT 1 FROM schema_migrations WHERE version = 13 AND datetime(applied_at) > datetime(?)", (c["added_at"],)).fetchone()
            if old and EVIDENCE_ORDER.index(level) > EVIDENCE_ORDER.index("claimed"):
                raise CliError("VALIDATION_ERROR", f"quote {citation_id} was stored before quotes had an evidence level of their own: it weighs at most 'claimed'", "read the source again and store what it says about the test as a new quote")
            changes["evidence_level"] = level
        if stance and stance != c["stance"]:
            changes["stance"] = stance
        done: dict[int, str] = {}
        if changes:
            what = ", ".join("taken back" if k == "withdrawn_at" and v else "brought back" if k == "withdrawn_at" else f"{k} {v}" for k, v in changes.items())
            _snapshot(conn, c["card_id"], f"quote {citation_id} {what}: {reason.strip()}", run_id)
            conn.execute(f"UPDATE card_citations SET {', '.join(f'{k} = ?' for k in changes)} WHERE id = ?", (*changes.values(), citation_id))
            _raise_evidence(conn, c["card_id"], run_id, (c["card_id"],))
            done = _settle_cards(conn, [c["card_id"]])
            renew(conn, run_id)
    day = support.day_number(utc_now())
    return {"citation_id": citation_id, "card_id": c["card_id"], "status": "changed" if changes else "unchanged", "changes": changes,
            **({"card": done[c["card_id"]]} if done else {}), "support": support.of_cards(conn, [c["card_id"]], day)[c["card_id"]]}


def merge_cards(conn: Connection, src: int, dst: int, reason: str, run_id: int) -> dict[str, Any]:
    if src == dst:
        raise CliError("VALIDATION_ERROR", "cannot merge a card into itself")
    skipped: list[int] = []
    with transaction(conn):
        a, b = _require_active(conn, src), _require_active(conn, dst)
        if stands := [r["id"] for r in contradictions.between(conn, src, dst) if r["state"] != support.WITHDRAWN]:
            raise CliError("CONFLICT", f"cards {src} and {dst} contradict each other (contradiction {stands[0]}), so they are not one claim", f"when that was a mistake: `fsh review decide {stands[0]} --type contradiction --as withdrawn --reason …`")
        _snapshot(conn, src, f"merge into {dst}: {reason}", run_id)
        _snapshot(conn, dst, f"merge from {src}: {reason}", run_id)
        moved = 0
        for c in conn.execute("SELECT id, content_id, segment_seq FROM card_citations WHERE card_id = ? ORDER BY id", (src,)).fetchall():
            if c["segment_seq"] is not None and conn.execute(
                    "SELECT 1 FROM card_citations WHERE card_id = ? AND content_id = ? AND segment_seq = ?", (dst, c["content_id"], c["segment_seq"])).fetchone():
                skipped.append(c["id"])
                continue
            conn.execute("UPDATE card_citations SET card_id = ? WHERE id = ?", (dst, c["id"]))
            moved += 1
        for l in conn.execute("SELECT * FROM card_links WHERE relation <> 'contradicts' AND (from_card = ? OR to_card = ?)", (src, src)).fetchall():
            conn.execute("DELETE FROM card_links WHERE from_card = ? AND to_card = ? AND relation = ?", (l["from_card"], l["to_card"], l["relation"]))
            f, t = (dst if l["from_card"] == src else l["from_card"]), (dst if l["to_card"] == src else l["to_card"])
            if f != t:
                conn.execute("INSERT OR IGNORE INTO card_links (from_card, to_card, relation, rationale, run_id) VALUES (?, ?, ?, ?, ?)",
                             (f, t, l["relation"], l["rationale"], run_id))
        _set_cols(conn, dst, {"aliases_json": dumps(_union(b["aliases"], a["aliases"])[:20]),
                              "entities_json": dumps(_union(b["entities"], a["entities"])[:20]),
                              "terms_json": dumps(_union(b["terms"], a["terms"])[:MAX_TERMS])})
        _set_cols(conn, src, {"status": "merged", "merged_into": dst})
        _raise_evidence(conn, src, run_id, (src, dst))
        contradictions.align_links(conn, [dst])
        renew(conn, run_id)
    return {"merged": src, "into": dst, "citations_moved": moved, "citations_skipped": skipped}


def link_cards(conn: Connection, src: int, dst: int, relation: str, reason: str, run_id: int) -> dict[str, Any]:
    """Add a link between two active cards after the fact (a repair). The source card is snapshotted first; `unlink_cards` reverts it."""
    if relation not in ("related", "contradicts", "prerequisite", "example_of", "refines"):
        raise CliError("VALIDATION_ERROR", f"unknown relation {relation!r}")
    if src == dst:
        raise CliError("VALIDATION_ERROR", "cannot link a card to itself")
    with transaction(conn):
        _require_active(conn, src)
        _require_active(conn, dst)
        if conn.execute("SELECT 1 FROM card_links WHERE from_card = ? AND to_card = ? AND relation = ?", (src, dst, relation)).fetchone():
            return {"from_card": src, "to_card": dst, "relation": relation, "status": "exists"}
        if relation == "contradicts" and (known := contradictions.between(conn, src, dst)):
            if any(r["state"] != support.WITHDRAWN for r in known):  # the same pair, linked the other way round
                return {"from_card": src, "to_card": dst, "relation": relation, "status": "exists"}
            raise CliError("CONFLICT", f"contradiction {known[0]['id']} of the two was withdrawn", f"`fsh review decide {known[0]['id']} --type contradiction --as open --reason …` opens it again")
        _snapshot(conn, src, f"link {relation} -> {dst}: {reason}", run_id)
        if relation == "contradicts":
            contradictions.declare(conn, src, dst, reason, run_id)
        else:
            conn.execute("INSERT INTO card_links (from_card, to_card, relation, rationale, run_id) VALUES (?, ?, ?, ?, ?)", (src, dst, relation, reason, run_id))
        renew(conn, run_id)
    return {"from_card": src, "to_card": dst, "relation": relation, "status": "created"}


def unlink_cards(conn: Connection, src: int, dst: int, relation: str, reason: str, run_id: int) -> dict[str, Any]:
    """Remove one link (the inverse of `link_cards`); the source card is snapshotted first, so the link is recoverable from `card_history`. A contradiction
    is withdrawn: its days stay known."""
    with transaction(conn):
        if not conn.execute("SELECT 1 FROM card_links WHERE from_card = ? AND to_card = ? AND relation = ?", (src, dst, relation)).fetchone():
            raise CliError("NOT_FOUND", f"no {relation} link {src} -> {dst}")
        _snapshot(conn, src, f"unlink {relation} -> {dst}: {reason}", run_id)
        if relation == "contradicts":
            for r in contradictions.between(conn, src, dst):
                if r["state"] != support.WITHDRAWN:
                    contradictions.move(conn, r["id"], support.WITHDRAWN, reason, run_id)
        else:
            conn.execute("DELETE FROM card_links WHERE from_card = ? AND to_card = ? AND relation = ?", (src, dst, relation))
        renew(conn, run_id)
    return {"from_card": src, "to_card": dst, "relation": relation, "status": "removed"}


def undo(conn: Connection, history_id: int, run_id: int) -> dict[str, Any]:
    """Restore a card's fields from a snapshot and move its citations back (links are re-added, never removed)."""
    h = conn.execute("SELECT card_id, snapshot_json FROM main.card_history WHERE id = ?", (history_id,)).fetchone()
    if h is None:
        raise CliError("NOT_FOUND", f"history entry {history_id} not found")
    snap = loads(h["snapshot_json"], {})
    cid = h["card_id"]
    cols = ["kind", "domain", "category", "subject", "claim", "conditions_json", "action", "horizon", "instruments_json", "regime_json",
            "terms_json", "aliases_json", "entities_json", "numbers_json", "evidence_level", "invalidation", "notes", "status", "merged_into"]
    with transaction(conn):
        touched = {cid, *(r[0] for r in conn.execute("SELECT merged_into FROM knowledge_cards WHERE id = ? AND merged_into IS NOT NULL", (cid,)))}
        _snapshot(conn, cid, f"undo of history {history_id}", run_id)
        _set_cols(conn, cid, {c: snap[c] for c in cols if c in snap})
        back = 0
        for cit_id in snap.get("citation_ids", []):
            row = conn.execute("SELECT card_id, content_id, segment_seq FROM card_citations WHERE id = ?", (cit_id,)).fetchone()
            if row and row["card_id"] != cid and not conn.execute(
                    "SELECT 1 FROM card_citations WHERE card_id = ? AND content_id = ? AND segment_seq IS ?", (cid, row["content_id"], row["segment_seq"])).fetchone():
                conn.execute("UPDATE card_citations SET card_id = ? WHERE id = ?", (cid, cit_id))
                back += 1
                touched.add(row["card_id"])
        contradictions.align_links(conn, sorted(touched))
        _settle_cards(conn, sorted(touched))
        for l in snap.get("links", []):
            if l["relation"] == "contradicts":  # made from the contradictions, which keep their own states
                continue
            conn.execute("INSERT OR IGNORE INTO card_links (from_card, to_card, relation, rationale, run_id) VALUES (?, ?, ?, ?, ?)",
                         (l["from_card"], l["to_card"], l["relation"], l["rationale"], run_id))
        renew(conn, run_id)
    return {"card_id": cid, "restored_from": history_id, "citations_moved_back": back}


def attribute_citation(conn: Connection, citation_id: int, person_id: str, role: str, confidence: float, run_id: int) -> dict[str, Any]:
    if role not in ("owner", "guest", "host", "co_host", "author", "co_author", "commenter", "member", "unknown"):
        raise CliError("VALIDATION_ERROR", "invalid role")
    with transaction(conn):
        c = conn.execute("SELECT * FROM card_citations WHERE id = ?", (citation_id,)).fetchone()
        if c is None:
            raise CliError("NOT_FOUND", f"citation {citation_id} not found")
        if conn.execute("SELECT 1 FROM persons WHERE id = ?", (person_id,)).fetchone() is None:
            raise CliError("NOT_FOUND", f"person {person_id} not found")
        from fsh.core import persons
        person_id = persons.resolve_id(conn, person_id)
        if role != "unknown":
            persons.cited(conn, person_id, c["content_id"], role, confidence, run_id, c["author_handle"], strict=True)
        conn.execute("UPDATE card_citations SET person_id = ?, speaker_role = ?, attribution_confidence = ? WHERE id = ?",
                     (person_id, role, confidence, citation_id))
        renew(conn, run_id)
    return {"citation_id": citation_id, "person_id": person_id, "role": role, "confidence": confidence}


def list_decisions(conn: Connection, since: str | None = None, reviewed: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
    sql, args = "SELECT id, decision, target_card, result_card, rationale, produced_by, run_id, reviewed, review_note, created_at FROM dedup_decisions WHERE 1=1", []
    if since:
        sql += " AND created_at >= ?"
        args.append(parse_since(since))
    if reviewed == "none":
        sql += " AND reviewed IS NULL"
    elif reviewed:
        sql += " AND reviewed = ?"
        args.append(reviewed)
    sql += " ORDER BY id DESC LIMIT ?"
    args.append(limit)
    return [dict(r) for r in conn.execute(sql, args)]


def review_decision(conn: Connection, decision_id: int, verdict: str, note: str | None, run_id: int | None = None) -> dict[str, Any]:
    if verdict not in ("agreed", "overturned"):
        raise CliError("USAGE", "verdict must be agreed or overturned")
    with transaction(conn):
        if conn.execute("SELECT 1 FROM dedup_decisions WHERE id = ?", (decision_id,)).fetchone() is None:
            raise CliError("NOT_FOUND", f"decision {decision_id} not found")
        conn.execute("UPDATE dedup_decisions SET reviewed = ?, review_note = ? WHERE id = ?", (verdict, note, decision_id))
        renew(conn, run_id)
    return {"decision_id": decision_id, "reviewed": verdict}
