"""FTS5 query building and sanitizing (specs/03-pipelines.md §2), and which words of a query are too common to look up."""

from __future__ import annotations

import math
import re
import sqlite3
from typing import Mapping, Sequence

from fsh.core.db import transaction

STOPWORDS = frozenset(
    """a an and are as at be but by for from has have he her his i if in into is it its of on or our she so
    than that the their them then there these they this to was we were what when which who will with you your
    about after again all also any been before being between both can could did does doing down during each
    few how just me more most my no nor not now off once only other out over own same should some such too
    under until up very while would""".split()
)
GRAMMAR_KEYWORDS = frozenset(
    "IF THEN AND OR WHEN TENDS TO CAUSES BECAUSE IS HAS IMPROVES HURTS WITHIN UNTIL LONG SHORT ADD EXIT EXIT_PARTIAL AVOID HOLD SIZE NONE".split()
)

_WORD = re.compile(r"[\w']+", re.UNICODE)


def quote_token(token: str) -> str:
    """Quote one token for FTS5: `"token"` with internal quotes doubled."""
    return '"' + token.replace('"', '""') + '"'


def tokens(text: str) -> list[str]:
    return [t.strip("'") for t in _WORD.findall(text) if t.strip("'")]


def significant_words(text: str, limit: int | None = None) -> list[str]:
    """Tokens that are neither stopwords nor claim-grammar keywords, length >= 3, in order of first appearance."""
    seen: set[str] = set()
    out: list[str] = []
    for t in tokens(text):
        low = t.lower()
        if len(low) < 3 or low in STOPWORDS or t in GRAMMAR_KEYWORDS or low in seen:
            continue
        seen.add(low)
        out.append(low)
        if limit and len(out) >= limit:
            break
    return out


def match_any(words: list[str], column: str | None = None) -> str | None:
    """`col : ("a" OR "b")`; None when there is nothing to search."""
    words = [w for w in words if w]
    if not words:
        return None
    expr = " OR ".join(quote_token(w) for w in words)
    return f"{column} : ({expr})" if column else f"({expr})"


def match_text(text: str, mode: str = "and") -> str | None:
    """Turn free text into a safe FTS5 expression (every token quoted)."""
    toks = tokens(text)
    if not toks:
        return None
    joiner = " OR " if mode == "or" else " "
    return joiner.join(quote_token(t) for t in toks)


def match_two(words: Sequence[str], column: str | None = None) -> str:
    """Rows that hold at least two of the words: `(a AND (b OR c)) OR (b AND (c))`."""
    q = [quote_token(w) for w in words]
    expr = " OR ".join(f"({w} AND ({' OR '.join(q[i + 1:])}))" for i, w in enumerate(q[:-1]))
    return f"{column} : ({expr})" if column else f"({expr})"


def idf(rows: int, total: int) -> float:
    """The weight FTS5 gives a word that is in `rows` of `total` rows."""
    return max(1e-6, math.log((total - rows + 0.5) / (rows + 0.5)))


MANY_ROWS = 50_000


def best_rows(conn: sqlite3.Connection, table: str, score: str, words: Sequence[str], depth: int, counts: Mapping[str, int], total: int,
              column: str | None = None, also: str = "", args: Sequence[object] = ()) -> list[int]:
    """The `depth` best rows of a word index that hold any of the words, by `score` (a `bm25(...)`), then by rowid. `also`: a further
    condition (`AND ...`) with its `args`. `counts`: in how many rows each word is, or fewer.

    Scoring costs most, and a row with one of the words can score at most 2.2 times that word's weight. So for many matches only the rows
    with two words are scored; when the last of those chosen is above that limit, no row with one word can belong to them."""
    sql = f"SELECT rowid, {score} AS s FROM {table} WHERE {table} MATCH ? {also} {{}} ORDER BY s, rowid LIMIT ?"
    share = [min(n / total, 1.0) for n in counts.values()] if total else []
    none = math.prod(1 - p for p in share)
    one = sum(p * math.prod(1 - o for j, o in enumerate(share) if j != i) for i, p in enumerate(share))
    if len(words) > 1 and (1 - none) * total > MANY_ROWS and 1 - none - one < (1 - none) / 3:
        rows = conn.execute(sql.format(f"AND +rowid IN (SELECT rowid FROM {table} WHERE {table} MATCH ?)"), (match_any(list(words), column), *args, match_two(words, column), depth)).fetchall()
        if len(rows) == depth and -rows[-1][1] > 2.2 * max(idf(counts[w], total) for w in words) + 1e-6:
            return [r[0] for r in rows]
    return [r[0] for r in conn.execute(sql.format(""), (match_any(list(words), column), *args, depth))]


# --- common words --------------------------------------------------------------------------------------------
# A word that is in more than 5 % of all text segments costs the most time and says the least.

COMMON_SHARE = 20  # one in twenty
KEEP = 3
LIST_DAYS, LIST_GROWTH = 7, 20  # search uses the stored list for at most a week, and while at most one segment in twenty is newer
FRESH_DAYS, FRESH_GROWTH = 1, 50  # `embed sync` counts again after a day, or when one in fifty is newer


def is_common(segments: int, total: int) -> bool:
    """In more than 5 % of all segments; exactly 5 % is not."""
    return segments * COMMON_SHARE > total


def leave_out_common(counts: Mapping[str, int], total: int) -> list[str]:
    """The words to look up, in their order: without those that are common while three rarer ones remain. A word that is in no segment finds
    nothing, so it does not count as one that remains."""
    found = sorted((w for w in counts if counts[w]), key=lambda w: counts[w])  # words as frequent as each other: the first of the query first
    out = {w for w in found[KEEP:] if is_common(counts[w], total)}
    return [w for w in counts if w not in out]


def _count(conn: sqlite3.Connection, word: str, after: int = 0, limit: int = -1) -> int:
    """In how many segments the index finds the word (it folds case and accents, and takes `don't` as two words in a row)."""
    return conn.execute("SELECT COUNT(*) FROM (SELECT 1 FROM segments_fts WHERE segments_fts MATCH ? AND rowid > ? LIMIT ?)", (quote_token(word), after, limit)).fetchone()[0]


def _has_list(conn: sqlite3.Connection) -> bool:
    """False before migration 008."""
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'common_words'").fetchone() is not None


def _listed(conn: sqlite3.Connection, total: int, days: int, growth: int) -> tuple[dict[str, int], int] | None:
    """The stored counts and the last segment they cover; None when the list is missing, old, outgrown, or segments went away since."""
    if not _has_list(conn):
        return None
    head = conn.execute("SELECT segments, upto_id FROM common_words WHERE word = '' AND julianday('now') - julianday(counted_at) BETWEEN 0 AND ?", (days,)).fetchone()
    if head is None or (total - head[0]) * growth > total:
        return None
    newer = conn.execute("SELECT COUNT(*) FROM content_segments WHERE id > ?", (head[1],)).fetchone()[0]
    if head[0] + newer != total:
        return None
    return {r[0]: r[1] for r in conn.execute("SELECT word, segments FROM common_words WHERE word <> ''")}, head[1]


def segment_counts(conn: sqlite3.Connection, words: Sequence[str]) -> tuple[dict[str, int], int]:
    """In how many segments each word is, and how many there are. A word above 5 % that the stored list does not know may be given as
    just above 5 %, unless its exact number decides which words stay."""
    total = conn.execute("SELECT COUNT(*) FROM content_segments").fetchone()[0]
    listed, upto = _listed(conn, total, LIST_DAYS, LIST_GROWTH) or ({}, 0)
    enough = total // COMMON_SHARE + 1
    counts, capped = {}, []
    for w in words:
        if w in listed and re.fullmatch("[a-z0-9]+", w):  # only such a word is surely one term of the index, written the same way
            counts[w] = listed[w] + _count(conn, w, upto)
        else:
            counts[w] = _count(conn, w, limit=enough)
            capped += [w] if counts[w] == enough else []
    if sum(1 for n in counts.values() if n and not is_common(n, total)) < KEEP < sum(1 for n in counts.values() if n):
        counts.update((w, _count(conn, w)) for w in capped)
    return counts, total


def count_common_words(conn: sqlite3.Connection) -> bool:
    """Write the list of common words when it is due (called by `embed sync`). It reads the whole index once, about a second per
    40 million words, and holds the write lock only to store the result. Returns whether it counted."""
    if not _has_list(conn):
        return False
    conn.execute("BEGIN")
    try:
        total = conn.execute("SELECT COUNT(*) FROM content_segments").fetchone()[0]
        if _listed(conn, total, FRESH_DAYS, FRESH_GROWTH):
            return False
        upto = conn.execute("SELECT COALESCE(MAX(id), 0) FROM content_segments").fetchone()[0]
        conn.execute("CREATE VIRTUAL TABLE IF NOT EXISTS temp.segment_words USING fts5vocab(main, segments_fts, row)")
        # from half the border on: a word that grows past it is then in the list already
        words = [(r[0], r[1], upto) for r in conn.execute("SELECT term, doc FROM temp.segment_words WHERE doc * ? > ?", (2 * COMMON_SHARE, total))]
    finally:
        conn.execute("COMMIT")
    with transaction(conn):
        conn.execute("DELETE FROM common_words")
        conn.executemany("INSERT INTO common_words (word, segments, upto_id) VALUES (?, ?, ?)", [("", total, upto), *words])
    return True
