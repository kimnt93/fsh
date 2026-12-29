"""One statement, read as SQLite reads it, in the words of PostgreSQL.

fsh writes its statements once, for SQLite. `say` changes the words that the two read differently; what a function does differently (`strftime`,
`json_extract`, `instr`, `group_concat`, a `round`, a `max` of two values) stands as a function of the schema `fsh` in `migrations/postgres/`. Whatever is
neither here nor there, PostgreSQL refuses, so nothing means something else in silence. The list of the differences, each with its test:
`specs/01-database.md`."""

from __future__ import annotations

import json
import re
from functools import lru_cache
from typing import Any, Callable, Mapping, Sequence

from fsh.core import words

_TOKEN = re.compile(r"""(?P<blob>[xX]'[0-9a-fA-F]*')|(?P<text>'(?:[^']|'')*')|(?P<name>"(?:[^"]|"")*")|(?P<note>--[^\n]*|/\*.*?\*/)|(?P<mark>\?\d*|(?<!:):[A-Za-z_]\w*)
                    |(?P<word>[A-Za-z_]\w*)|(?P<number>\d+(?:\.\d+)?)|(?P<space>\s+)|(?P<sign>\|\||::|<>|<=|>=|!=|==|.)""", re.S | re.X)
_ENDS_ORDER = {"LIMIT", "UNION", "EXCEPT", "INTERSECT", "ROWS", "RANGE", "GROUPS", "RETURNING"}
_AFTER_TABLE = {"WHERE", "JOIN", "ON", "LEFT", "CROSS", "INNER", "ORDER", "GROUP", "LIMIT", "SET", "UNION", "NATURAL", "FULL", "RIGHT", "HAVING", "EXCEPT", "INTERSECT"}

_AFTER_ITEMS = {"FROM", "WHERE", "GROUP", "HAVING", "ORDER", "LIMIT", "UNION", "EXCEPT", "INTERSECT", "WINDOW"}
_NO_VALUE = {"AND", "OR", "NOT", "IS", "IN", "LIKE", "GLOB", "BETWEEN", "ESCAPE", "COLLATE", "CASE", "WHEN", "THEN", "ELSE", "DISTINCT", "FROM"}
_BEFORE_VALUE = _NO_VALUE | {"SELECT", "WHERE", "ON", "BY", "HAVING", "SET", "LIMIT", "RETURNING"}
# Texts of any length that have a row of their own: their index holds `fsh.entry` of them.
LONG = {"person_aliases": "alias_key", "explore_queue": "target", "history_entries": "url", "embeddings": "ref", "seen_items": "key", "person_links": "url", "leases": "ref", "mentions": "subject",
        "mention_keys": "key", "page_accounts": "key", "person_reviews": "subject", "person_review_keys": "key", "person_names": "name", "name_words": "word name", "person_merge_rows": "key"}
_JSON = {"JSON_ARRAY": "json_build_array", "JSON_OBJECT": "json_build_object"}

Args = Sequence[Any] | Mapping[str, Any]


class _Token:
    __slots__ = ("kind", "text", "up", "depth", "at")

    def __init__(self, kind: str, text: str, depth: int, at: int = 0) -> None:
        self.kind, self.text, self.up, self.depth, self.at = kind, text, text.upper() if kind == "word" else text, depth, at


def _tokens(sql: str) -> list[_Token]:
    """Without spaces and notes. A bracket has the depth of what stands around it."""
    out, depth = [], 0
    for m in _TOKEN.finditer(sql):
        kind = m.lastgroup or ""
        if kind in ("space", "note"):
            continue
        if m[0] == ")":
            depth -= 1
        out.append(_Token(kind, m[0], depth, m.start()))
        if m[0] == "(":
            depth += 1
    return out


def _closing(t: list[_Token], at: int) -> int:
    """Where the bracket that opens at `at` closes."""
    return next(j for j in range(at + 1, len(t)) if t[j].text == ")" and t[j].depth == t[at].depth)


def _operand(t: list[_Token], at: int) -> int:
    """The end of a pattern that begins at `at`: values, columns and calls, joined by `||`."""
    while True:
        if t[at].text != "(":
            at += 1
            while at + 1 < len(t) and t[at].text == ".":
                at += 2
        if at < len(t) and t[at].text == "(":
            at = _closing(t, at) + 1
        if at >= len(t) or t[at].text != "||":
            return at
        at += 1


class _Out:
    """What is said so far, and the values in their new order: a place in the arguments (`at`), a value (`is`), or a question to the rows (`ask`)."""

    def __init__(self) -> None:
        self.parts: list[str] = []
        self.values: list[tuple[str, Any]] = []

    def say(self, text: str, *values: tuple[str, Any]) -> None:
        self.parts.append(text)
        self.values.extend(values)


def say(sql: str, args: Args, ask: Callable[[str, words.Node], list[int]]) -> tuple[str, tuple[Any, ...]]:
    """The statement for psycopg, with its values. Only a search for words depends on a value: its query becomes a condition. `ask` answers which rows hold
    what only FTS5 itself can say."""
    text, values = _said_with(sql, args) if " MATCH " in sql.upper().replace("\n", " ") else _said(sql)
    return text, tuple(args[v] if how == "at" else _list(args[v]) if how == "list" else ask(*v) if how == "ask" else v for how, v in values)  # type: ignore[index]


def _list(text: str) -> str:
    """A list in JSON as PostgreSQL writes one; the column beside it says of what."""
    given = json.loads(text)
    return "{" + ",".join("NULL" if v is None else str(int(v)) if isinstance(v, bool) else str(v) if isinstance(v, (int, float)) else '"' + (v if isinstance(v, str) else json.dumps(v, ensure_ascii=False, separators=(",", ":"))).replace("\\", "\\\\").replace('"', '\\"') + '"'
                          for v in (given if isinstance(given, list) else [given])) + "}"


@lru_cache(maxsize=2048)
def names(sql: str) -> tuple[tuple[str | None, ...], tuple[str | None, ...]]:
    """What SQLite calls the columns of an answer: those before a `*`, and those behind it from the end. None: as the database says. A column without a name has the
    words that it was asked with."""
    t = _tokens(sql)
    first = next((i for i, x in enumerate(t) if x.depth == 0 and x.up == "SELECT"), None)
    if first is None:
        return (), ()
    items, start = [], first + 1 + (first + 1 < len(t) and t[first + 1].up in ("DISTINCT", "ALL"))
    for i in range(start, len(t) + 1):
        over = i == len(t) or t[i].depth == 0 and t[i].up in _AFTER_ITEMS
        if over or t[i].depth == 0 and t[i].text == ",":
            items.append(_name(sql, t, start, i))
            start = i + 1
        if over:
            break
    stars = [i for i, n in enumerate(items) if n == "*"]
    return (tuple(items), ()) if not stars else (tuple(items[:stars[0]]), tuple(items[stars[-1] + 1:]))


def _name(sql: str, t: list[_Token], a: int, b: int) -> str | None:
    if t[b - 1].text == "*" and (b - a == 1 or t[b - 2].text == "."):
        return "*"
    last, before = t[b - 1], t[b - 2] if b - a > 1 else None
    if before is not None and last.kind in ("word", "name", "text") and (before.up == "AS" or before.text != "." and last.up not in ("END", "NULL") and (before.kind in ("word", "name", "number", "text", "mark") and before.up not in _NO_VALUE or before.text == ")")):
        return last.text if last.kind == "word" else last.text[1:-1]
    if last.kind in ("word", "name") and all(x.kind in ("word", "name") or x.text == "." for x in t[a:b]) and last.up not in ("NULL", "CURRENT_TIMESTAMP"):
        return None
    return sql[t[a].at:last.at + len(last.text)]


@lru_cache(maxsize=2048)
def _said(sql: str) -> tuple[str, tuple[tuple[str, Any], ...]]:
    return _said_with(sql, None)


def _said_with(sql: str, args: Args | None) -> tuple[str, tuple[tuple[str, Any], ...]]:
    t, out = _tokens(sql), _Out()
    before: dict[int, list[str]] = {}  # said before the token of this number
    left_out: set[int] = set()
    instead: dict[int, Callable[[_Out], None] | str] = {}
    marks = _marks(t)

    def put(i: int, text: str) -> None:
        before.setdefault(i, []).append(text)

    for i, x in enumerate(t):
        after = t[i + 1] if i + 1 < len(t) else _Token("end", "", 0)
        if x.kind == "blob":
            instead[i] = f"'\\x{x.text[2:-1]}'::bytea"
        elif x.text == "==":
            instead[i] = "="
        elif x.text == "+" and (i == 0 or t[i - 1].text in ("(", ",", "=", "<", ">", "<=", ">=", "<>") or t[i - 1].up in _BEFORE_VALUE):
            left_out.add(i)  # `+column` keeps SQLite from an index
        elif x.kind == "text" and _is_a_column(t, i):
            instead[i] = x.text.replace("%", "%%") + ' COLLATE "C"'  # else a column of such texts sorts as the server was set up to
        elif x.kind == "number" and "." in x.text and "::" not in (after.text, t[i - 1].text if i else ""):
            instead[i] = f"{x.text}::float8"
        elif x.kind != "word" or i and t[i - 1].up == "AS":  # a name that the statement gives
            continue
        elif x.up == "DATE" and after.text == "(":
            instead[i] = "fsh.date"  # for PostgreSQL `date('…')` is another way to write a day
        elif x.up == "ORDER" and after.up == "BY":
            _nulls(t, i + 2, put)
        elif x.up == "LIKE" and after.text != "(":
            end = _operand(t, i + 1)
            instead[i] = "ILIKE"
            put(end, ' COLLATE "C"' + ("" if end < len(t) and t[end].up == "ESCAPE" else " ESCAPE ''"))  # only the letters of ASCII are the same, small and capital
        elif x.up == "IN" and (mark := _listed(t, i)):
            no = t[i - 1].up == "NOT"
            left_out |= set(range(i + 1, _closing(t, i + 1) + 1)) | ({i - 1} if no else set())
            instead[i] = _saying(" <> ALL (%s)" if no else " = ANY (%s)", ("list", marks[mark]))
        elif x.up == "CROSS" and after.up == "JOIN" and _has_on(t, i):
            left_out.add(i)
        elif x.up in _JSON and after.text == "(":
            end = _closing(t, i + 1)
            instead[i] = f"fsh.packed({_JSON[x.up]}"
            put(end + 1, ")")
            for j in range(i + 2, end):  # a list that is taken out of another text stays a list
                if t[j].up == "JSON_EXTRACT" and t[j].depth == x.depth + 1 and t[j - 1].text in ("(", ",") and t[_closing(t, j + 1) + 1].text in (",", ")"):
                    instead[j] = "fsh.json_inside"
        elif x.up == "GLOB":
            instead[i] = "OPERATOR(fsh.@~)"
            if i and t[i - 1].up == "NOT":
                left_out.add(i - 1)
                instead[i] = "OPERATOR(fsh.!@~)"
        elif x.up == "IS" and _is_a_comparison(t, i):
            no = after.up == "NOT"
            if no:
                left_out.add(i + 1)
            instead[i] = "IS DISTINCT FROM" if no else "IS NOT DISTINCT FROM"
        elif x.up == "CAST" and after.text == "(":
            _cast(t, i, instead, left_out)
        elif x.up == "LIMIT" and after.text == "-":  # below 0 there is no limit
            left_out |= {i + 1, i + 2}
            instead[i] = "LIMIT ALL"
        elif x.up in ("LIMIT", "OFFSET") and after.kind == "mark":
            put(i + 1, " fsh.most(")
            put(i + 2, ")")
        elif x.up == "OR" and after.up == "IGNORE" and i and t[i - 1].up == "INSERT":
            left_out |= {i, i + 1}
            put(len(t), " ON CONFLICT DO NOTHING")
        elif x.up == "INDEXED" and i and t[i - 1].up == "NOT":  # NOT INDEXED: advice for SQLite alone
            left_out |= {i - 1, i}
        elif x.up == "INDEXED" and after.up == "BY":
            left_out |= {i, i + 1, i + 2}
        elif x.up == "CONFLICT" and after.text == "(" and (long := LONG.get(_table(t))):
            for j in range(i + 2, _closing(t, i + 1)):
                if t[j].text in long.split():
                    instead[j] = f"fsh.entry({t[j].text})"
        elif x.text == "main" and after.text == ".":
            instead[i] = "fsh"
        elif x.up == "MATCH" and args is not None:
            _match(t, i, args, marks, instead, left_out)
        elif x.up == "BM25" and args is not None and after.text == "(":
            _score(t, i, args, marks, instead, left_out)

    for i, x in enumerate(t):
        for text in before.get(i, ()):
            out.say(text)
        if i in left_out:
            continue
        do = instead.get(i)
        if callable(do):
            do(out)
        elif do is not None:
            out.say(f" {do}")
        elif x.kind == "mark":
            out.say(" %s", ("at", marks[i]))
        else:
            out.say(("" if i == 0 or x.text in ".),(" or t[i - 1].text in ("(", ".") else " ") + x.text.replace("%", "%%"))
    for text in before.get(len(t), ()):
        out.say(text)
    return "".join(out.parts), tuple(out.values)


def _marks(t: list[_Token]) -> dict[int, int | str]:
    """Which argument each mark means: `?` is the next one, `?2` the second, `:name` one with a name."""
    out: dict[int, int | str] = {}
    last = 0
    for i, x in enumerate(t):
        if x.kind == "mark":
            if x.text[0] == ":":
                out[i] = x.text[1:]
            else:
                last = int(x.text[1:]) if len(x.text) > 1 else last + 1
                out[i] = last - 1
    return out


def _saying(text: str, *values: tuple[str, Any]) -> Callable[[_Out], None]:
    return lambda out: out.say(text, *values)


def pointed(sql: str, views: Mapping[str, str]) -> str:
    """The same question with a table's name, where a table is meant, turned into the name of the view for it. A name that is missed here, or stands behind the
    name of a schema, still means the table, and the login that asks may not read that."""
    t, out, last = _tokens(sql), [], 0
    made = {t[i - 1].text.lower() for i in range(1, len(t) - 1) if t[i].up == "AS" and t[i + 1].text == "(" and t[i - 1].kind == "word"} | \
           {t[i - 2].text.lower() for i in range(3, len(t)) if t[i].text == "(" and t[i - 1].up == "AS" and t[i - 2].kind == "word"}
    for i, x in enumerate(t):
        name = x.text.lower() if x.kind == "word" else x.text[1:-1] if x.kind == "name" else ""
        after = t[i + 1] if i + 1 < len(t) else _Token("end", ")", 0)
        if name in views and name not in made and after.text not in (".", "(") and _is_a_table(t, i):
            called = after.up == "AS" or after.kind in ("word", "name") and after.up not in _AFTER_TABLE
            out += [sql[last:x.at], views[name], "" if called else f" AS {name}"]
            last = x.at + len(x.text)
    return "".join([*out, sql[last:]])


def _is_a_table(t: list[_Token], i: int) -> bool:
    depth = t[i].depth
    while i and t[i - 1].text == "(":
        i -= 1
        depth = t[i].depth
    if not i or t[i - 1].up in ("FROM", "JOIN"):
        return i > 0
    if t[i - 1].text != ",":
        return False
    for x in reversed(t[:i - 1]):
        if x.depth < depth:
            return False
        if x.depth == depth and x.up in ("FROM", "SELECT", "WHERE", "GROUP", "ORDER", "HAVING", "BY", "VALUES", "SET"):
            return x.up == "FROM"
    return False


def _is_a_column(t: list[_Token], i: int) -> bool:
    """Is this text alone the value of a column, or of a branch of a CASE?"""
    before, after = t[i - 1].up if i else "", t[i + 1].up if i + 1 < len(t) else ")"
    if before in ("THEN", "ELSE"):
        return after in ("WHEN", "ELSE", "END")
    if after not in ("AS", ",", "FROM", "UNION", ")", "WHERE") and not (i + 1 < len(t) and t[i + 1].kind in ("word", "name")) or before not in ("SELECT", ",", "DISTINCT", "ALL"):
        return False
    return next((x.up == "SELECT" for x in reversed(t[:i]) if x.depth < t[i].depth or x.depth == t[i].depth and x.up in ("SELECT", "FROM", "BY", "VALUES", "SET", "WHERE")), False)


def _listed(t: list[_Token], i: int) -> int | None:
    """`IN (SELECT value FROM json_each(?))`: where the mark stands."""
    said = [x.up for x in t[i + 1:i + 7]]
    return i + 7 if said == ["(", "SELECT", "VALUE", "FROM", "JSON_EACH", "("] and t[i + 7].kind == "mark" and [x.text for x in t[i + 8:i + 10]] == [")", ")"] else None


def _has_on(t: list[_Token], i: int) -> bool:
    """`CROSS JOIN … ON`: SQLite reads it as a join in this order."""
    for x in t[i + 2:]:
        if x.depth < t[i].depth or x.depth == t[i].depth and x.up in ("JOIN", "WHERE", "GROUP", "ORDER", "UNION", ","):
            return False
        if x.depth == t[i].depth and x.up == "ON":
            return True
    return False


def _table(t: list[_Token]) -> str:
    i = next(i for i, x in enumerate(t) if x.up == "INTO")
    return t[i + 3].text if t[i + 2].text == "." else t[i + 1].text


def _nulls(t: list[_Token], start: int, put: Callable[[int, str], None]) -> None:
    """For SQLite, NULL is less than everything; for PostgreSQL, more."""
    depth, i, down = t[start].depth, start, False
    while True:
        over = i >= len(t) or t[i].depth < depth or t[i].depth == depth and t[i].up in _ENDS_ORDER
        if over or t[i].depth == depth and t[i].text == ",":
            if t[i - 1].up not in ("FIRST", "LAST"):
                put(i, " NULLS LAST" if down else " NULLS FIRST")
            down = False
        elif t[i].depth == depth and t[i].up == "DESC":
            down = True
        if over:
            return
        i += 1


def _is_a_comparison(t: list[_Token], i: int) -> bool:
    j = i + 2 if i + 1 < len(t) and t[i + 1].up == "NOT" else i + 1
    return j < len(t) and t[j].up not in ("NULL", "TRUE", "FALSE", "DISTINCT", "JSON")


def _cast(t: list[_Token], i: int, instead: dict[int, Any], left_out: set[int]) -> None:
    """A text that is no number is 0 for SQLite, and an error for PostgreSQL."""
    end = _closing(t, i + 1)
    how = {"INTEGER": "fsh.whole", "BLOB": "fsh.bytes"}.get(t[end - 1].up)
    if how and t[end - 2].up == "AS":
        instead[i] = how
        left_out |= {end - 2, end - 1}
    elif t[end - 1].up == "REAL":
        instead[end - 1] = "double precision"
    elif t[end - 1].up == "TEXT":
        instead[end] = ') COLLATE "C"'


# --- words ----------------------------------------------------------------------------------------------------------------

def _index(t: list[_Token], i: int) -> tuple[str, str, int]:
    """The index left of MATCH, the name that its table has here, and where that begins."""
    table = t[i - 1].text
    if i >= 3 and t[i - 2].text == ".":
        return table, t[i - 3].text, i - 3
    for j in range(len(t) - 1):
        if t[j].text == table and j and t[j - 1].up in ("FROM", "JOIN", ".") and t[j + 1].kind == "word" and t[j].depth == t[i].depth and t[j + 1].up not in _AFTER_TABLE:
            return table, t[j + 1].text, i - 1
    return table, table, i - 1


def _asked(t: list[_Token], i: int, args: Args, marks: dict[int, Any]) -> str:
    """What is looked for: a value, or words that stand in the statement."""
    return t[i + 1].text[1:-1].replace("''", "'") if t[i + 1].kind == "text" else args[marks[i + 1]] or ""


def _match(t: list[_Token], i: int, args: Args, marks: dict[int, Any], instead: dict[int, Any], left_out: set[int]) -> None:
    table, name, start = _index(t, i)
    node = words.read(table, _asked(t, i, args, marks))
    left_out |= set(range(start, i)) | {i + 1}

    def said(out: _Out) -> None:
        out.say(" ")
        _condition(out, table, name, node)
    instead[i] = said


def _condition(out: _Out, table: str, name: str, node: words.Node) -> None:
    if node.kind == "none":
        out.say("FALSE")
    elif node.kind == "word":
        _holds(out, name, node.parts[0])
    elif node.kind == "ask":  # only FTS5 knows it: it is asked about the rows that have the words
        out.say(f"{name}.rowid = ANY(%s::bigint[])", ("ask", (table, node)))
    else:
        out.say("(")
        _condition(out, table, name, node.parts[0])
        out.say({"and": " AND ", "or": " OR ", "not": " AND NOT "}[node.kind])
        _condition(out, table, name, node.parts[1])
        out.say(")")


def _holds(out: _Out, name: str, p: words.Phrase) -> None:
    if not p.columns:
        out.say("FALSE")
    elif len(p.words) == 1 and not p.prefix:
        out.say(f"{name}.words && %s::text[]", ("is", [c + p.words[0] for c in p.columns]))
    else:
        out.say("(")
        for n, c in enumerate(p.columns):
            row = [c + w for w in p.words]
            sure = row[:-1] if p.prefix else row
            out.say(" OR " if n else "")
            if sure:
                out.say(f"{name}.words @> %s::text[] AND ", ("is", sure))
            out.say(f"fsh.times({name}.words, %s::text[], %s) > 0", ("is", row), ("is", int(p.prefix)))
        out.say(")")


def _counted(node: words.Node, only: tuple[words.Node, ...]) -> list[tuple[words.Phrase, tuple[words.Node, ...]]]:
    """The phrases that count in a row that is found, each with the parts of the query that have to hold for it. FTS5 leaves out what stands in a part of an
    `OR` that does not hold as a whole, and what stands behind `NOT`."""
    if node.kind in ("word", "ask"):
        return [(p, only) for p in node.parts]
    if node.kind == "none":
        return []
    left, right = node.parts
    if node.kind == "or":
        return [c for part in (left, right) for c in _counted(part, only if part.kind == "word" else (*only, part))]
    return _counted(left, only) + (_counted(right, only) if node.kind == "and" else [])


def _score(t: list[_Token], i: int, args: Args, marks: dict[int, Any], instead: dict[int, Any], left_out: set[int]) -> None:
    """The formula of FTS5: k1 = 1.2, b = 0.75, the weight of a word by how many rows have it, and the length of a row against the average."""
    end = _closing(t, i + 1)
    table, weights = t[i + 2].text, [float(x.text) for x in t[i + 3:end] if x.kind == "number"]
    at = next(j for j, x in enumerate(t) if x.up == "MATCH" and x.depth == t[i].depth and _index(t, j)[0] == table)
    name = _index(t, at)[1]
    counted = _counted(words.read(table, _asked(t, at, args, marks)), ())
    left_out |= set(range(i + 1, end + 1))

    def said(out: _Out) -> None:
        out.say(" (-(0.0::float8")
        for p, only in counted:
            if not p.words or not p.columns:
                continue
            out.say(" + ")
            for node in only:
                out.say("(")
                _condition(out, table, name, node)
                out.say(")::int * ")
            out.say("fsh.weight((SELECT COUNT(*) FROM fsh." + table + " WHERE ")
            _holds(out, table, p)
            out.say(f"), (SELECT COUNT(*) FROM fsh.{table})) * fsh.often((0.0::float8")
            for c in p.columns:
                n = ord(c) - 97
                out.say(f" + {weights[n] if n < len(weights) else 1.0}::float8 * fsh.times({name}.words, %s::text[], %s)", ("is", [c + w for w in p.words]), ("is", int(p.prefix)))
            out.say(f"), {name}.size, (SELECT SUM(size)::float8 / COUNT(*) FROM fsh.{table}))")
        out.say("))")
    instead[i] = said
