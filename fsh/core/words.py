"""The word index of fsh on PostgreSQL, with SQLite's own word splitter (FTS5), so that both find the same rows in the same order.

A row of an index holds its words in their order, each behind a letter for its column. They are made here, in memory, and `fsh/core/pg.py` stores them
before it commits. A query in the language of FTS5 becomes a condition on these lists."""

from __future__ import annotations

import sqlite3
import threading
from functools import lru_cache
from typing import Any, Iterable, NamedTuple, Sequence

PLAIN, STEMS = "unicode61 remove_diacritics 2", "porter unicode61 remove_diacritics 2 tokenchars '_'"


class Index(NamedTuple):
    columns: tuple[str, ...]
    tokenize: str
    unindexed: tuple[str, ...] = ()
    of: str = ""  # the table that holds its text; else the index holds it itself


INDEXES = {
    "segments_fts": Index(("text",), PLAIN, of="content_segments"),
    "persons_fts": Index(("person_id", "names", "bio"), PLAIN, ("person_id",)),
    "vocabulary_fts": Index(("term", "label", "aliases", "definition"), PLAIN + " tokenchars '_'"),
    "knowledge_cards_fts": Index(("subject", "claim", "conditions", "terms", "aliases", "entities", "quotes"), STEMS),
    "person_skills_fts": Index(("skill_name", "category", "title", "summary", "content_markdown"), STEMS, of="person_skills"),
}


def letter(index: Index, column: str) -> str:
    return chr(97 + index.columns.index(column))


_MINE = threading.local()


def _splitter(table: str) -> sqlite3.Connection:
    """An empty index of the same kind, in memory; each thread has its own."""
    made: dict[str, sqlite3.Connection] = _MINE.__dict__
    if table not in made:
        made[table] = _empty(INDEXES[table])
    return made[table]


def _empty(index: Index) -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:", isolation_level=None)
    columns = ", ".join(f"{c} UNINDEXED" if c in index.unindexed else c for c in index.columns)
    conn.execute(f'CREATE VIRTUAL TABLE t USING fts5({columns}, tokenize = "{index.tokenize}")')
    conn.execute("CREATE VIRTUAL TABLE v USING fts5vocab(t, instance)")
    return conn


def split(table: str, rows: Iterable[tuple[int, Sequence[str | None]]]) -> dict[int, list[str]]:
    """The words of each row, in order, each behind the letter of its column."""
    conn, index = _splitter(table), INDEXES[table]
    given = list(rows)
    try:
        conn.execute("BEGIN")
        conn.executemany(f"INSERT INTO t (rowid, {', '.join(index.columns)}) VALUES (?{', ?' * len(index.columns)})", ((n, *texts) for n, texts in given))
        found: dict[int, list[tuple[str, int, str]]] = {n: [] for n, _ in given}
        for term, doc, col, offset in conn.execute("SELECT term, doc, col, offset FROM v"):
            found[doc].append((letter(index, col), offset, term))
    finally:
        conn.execute("ROLLBACK")
    return {n: [c + term for c, _, term in sorted(words)] for n, words in found.items()}


def snippet(table: str, texts: Sequence[str | None], expr: str, marks: tuple[str, str, str], words: int) -> str:
    conn, index = _splitter(table), INDEXES[table]
    try:
        conn.execute("BEGIN")
        conn.execute(f"INSERT INTO t (rowid, {', '.join(index.columns)}) VALUES (1{', ?' * len(index.columns)})", tuple(texts))
        return conn.execute("SELECT snippet(t, 0, ?, ?, ?, ?) FROM t WHERE t MATCH ?", (*marks, words, expr)).fetchone()[0]
    finally:
        conn.execute("ROLLBACK")


# --- a query ------------------------------------------------------------------------------------------------------------

class Phrase(NamedTuple):
    words: tuple[str, ...]
    prefix: bool
    columns: str  # the letters of the columns in which it may stand


class Node(NamedTuple):
    """`word`: a phrase; `and`, `or`, `not`: of two; `none`: nothing can match; `ask`: what only FTS5 itself can say (NEAR, `^`), with its phrases."""
    kind: str
    parts: tuple[Any, ...] = ()
    text: str = ""  # of `ask`


NONE = Node("none")


class _Reader:
    """Reads a query that FTS5 has accepted."""

    def __init__(self, table: str, text: str) -> None:
        self.table, self.index, self.text, self.at = table, INDEXES[table], text, 0
        self.all = "".join(letter(self.index, c) for c in self.index.columns if c not in self.index.unindexed)
        self.next: tuple[str, str] = ("", "")
        self.begun = 0  # where `next` begins
        self.phrases: list[Phrase] = []
        self._step()

    def _step(self) -> tuple[str, str]:
        now, t, i = self.next, self.text, self.at
        while i < len(t) and t[i] in " \t\n\r":
            i += 1
        self.begun = i
        if i >= len(t):
            self.next = ("end", "")
        elif t[i] == '"':
            j, out = i + 1, ""
            while t[j] != '"' or t[j + 1:j + 2] == '"':
                out, j = out + t[j], j + (2 if t[j] == '"' else 1)
            self.next, i = ("string", out), j + 1
        elif t[i] in "(){}:,+*-^":
            self.next, i = (t[i], t[i]), i + 1
        else:
            j = i
            while j < len(t) and (t[j].isalnum() and t[j].isascii() or t[j] in "_\x1a" or ord(t[j]) > 127):
                j += 1
            word = t[i:j]
            self.next, i = (word if word in ("AND", "OR", "NOT") else "string", word), j
            if word == "NEAR" and t[j:j + 1] == "(":
                self.next = ("near", word)
        self.at = i
        return now

    def _take(self, kind: str) -> str:
        assert self.next[0] == kind, f"{self.text!r}: {self.next} instead of {kind}"
        return self._step()[1]

    def whole(self) -> Node:
        node = self._or()
        assert self.next[0] == "end", self.text
        return node

    def _or(self) -> Node:
        node = self._and()
        while self.next[0] == "OR":
            self._step()
            other = self._and()
            node = other if node == NONE else node if other == NONE else Node("or", (node, other))
        return node

    def _and(self) -> Node:
        node = self._not()
        while self.next[0] == "AND":
            self._step()
            other = self._not()
            node = NONE if NONE in (node, other) else Node("and", (node, other))
        return node

    def _not(self) -> Node:
        node = self._side_by_side()
        while self.next[0] == "NOT":
            self._step()
            other = self._side_by_side()
            node = node if NONE in (node, other) else Node("not", (node, other))
        return node

    def _side_by_side(self, columns: str | None = None) -> Node:
        """Words with nothing between them: AND, but one of signs alone is left out."""
        if (one := self._group(columns)) is not None:
            return one
        node = self._near(columns)
        while self.next[0] in ("string", "near", "^", "{", "-"):
            other = self._near(columns)
            node = other if node == NONE else node if other == NONE else Node("and", (node, other))
        return node

    def _group(self, columns: str | None) -> Node | None:
        """`( … )`, or `columns : ( … )`; None: something else, and nothing is read."""
        if self.next[0] == "(":
            return self._inside(columns)
        before = self.at, self.next, self.begun
        if (more := self._columns()) is not None and self.next[0] == "(":
            return self._inside(more if columns is None else "".join(c for c in more if c in columns))
        self.at, self.next, self.begun = before
        return None

    def _inside(self, columns: str | None) -> Node:
        self._take("(")
        outer, self.all = self.all, self.all if columns is None else "".join(c for c in self.all if c in columns)
        node = self._or()
        self.all = outer
        self._take(")")
        return node

    def _columns(self) -> str | None:
        """`name :`, `{a b} :`, `- name :`; None: no such thing, and nothing is read."""
        before = self.at, self.next, self.begun
        less = self.next[0] == "-"
        if less:
            self._step()
        names = []
        if self.next[0] == "{":
            self._step()
            while self.next[0] == "string":
                names.append(self._step()[1])
            self._take("}")
        elif self.next[0] == "string":
            names.append(self._step()[1])
        if not names or self.next[0] != ":":
            self.at, self.next, self.begun = before
            return None
        self._step()
        known = {c.lower(): letter(self.index, c) for c in self.index.columns}
        those = {known[n.lower()] for n in names}
        return "".join(letter(self.index, c) for c in self.index.columns if (letter(self.index, c) in those) != less)

    def _near(self, columns: str | None) -> Node:
        mine = self._columns()
        allowed = "".join(c for c in self.all if mine is None or c in mine)
        begun = self.begun
        if self.next[0] == "near":
            start = len(self.phrases)
            self._step()
            self._take("(")
            while self.next[0] == "string":
                self._phrase(allowed)
            if self.next[0] == ",":
                self._step()
                self._take("string")
            self._take(")")
            parts = tuple(self.phrases[start:])
            return self._ask(parts, begun) if any(p.words for p in parts) else NONE
        first = self.next[0] == "^"
        if first:
            self._step()
        p = self._phrase(allowed)
        return NONE if not p.words else self._ask((p,), begun) if first else Node("word", (p,))

    def _ask(self, parts: tuple[Phrase, ...], begun: int) -> Node:
        columns = " ".join(c for c in self.index.columns if letter(self.index, c) in parts[0].columns)
        return Node("ask", parts, f"{{{columns}}} : {self.text[begun:self.begun]}") if columns else NONE

    def _phrase(self, columns: str) -> Phrase:
        words, prefix = [], False
        while True:
            words += _of(self.table, self._take("string"))
            prefix = self.next[0] == "*"
            if prefix:
                self._step()
            if self.next[0] != "+":
                break
            self._step()
        p = Phrase(tuple(words), prefix, columns)
        self.phrases.append(p)
        return p


def _of(table: str, text: str) -> list[str]:
    """The words of a phrase, without the letter."""
    column = next(i for i, c in enumerate(INDEXES[table].columns) if c not in INDEXES[table].unindexed)
    row = [None] * len(INDEXES[table].columns)
    row[column] = text  # type: ignore[call-overload]
    return [w[1:] for w in split(table, [(1, row)])[1]]


def check(table: str, expr: str) -> None:
    """Raises what FTS5 says about a query that it cannot read."""
    try:
        _splitter(table).execute("SELECT 1 FROM t WHERE t MATCH ?", (expr,)).fetchall()
    except sqlite3.OperationalError as e:
        raise sqlite3.OperationalError(str(e).replace("no such column: t.", "no such column: ")) from None


@lru_cache(maxsize=256)
def read(table: str, expr: str) -> Node:
    """The query as a tree."""
    check(table, expr)
    if not expr.strip():
        return NONE
    return _Reader(table, expr).whole()


def matches(table: str, rows: Iterable[tuple[int, Sequence[str | None]]], expr: str) -> list[int]:
    """Which of these rows FTS5 itself finds."""
    conn, index = _splitter(table), INDEXES[table]
    try:
        conn.execute("BEGIN")
        conn.executemany(f"INSERT INTO t (rowid, {', '.join(index.columns)}) VALUES (?{', ?' * len(index.columns)})", ((n, *texts) for n, texts in rows))
        return [r[0] for r in conn.execute("SELECT rowid FROM t WHERE t MATCH ?", (expr,))]
    finally:
        conn.execute("ROLLBACK")
