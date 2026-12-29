"""Words that strangers have written, and who may see them.

An order in a page must not reach an agent that has a shell. So the words that the browser has read are shown to a person and to a locked session, and to
no other agent (AGT-R3); what does reach such an agent, a title, a name or the free texts of a card, stands the check of `why_not` (AGT-R6)."""

from __future__ import annotations

import os
import re
import sqlite3
import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import Any, Collection, Iterator, Mapping, NamedTuple
from urllib.parse import quote

from fsh.core import lite
from fsh.core.output import CliError

# --- AGT-R6: a text that an agent with a shell may read ---------------------------------------------------
# It refuses what a claim about markets has no use for: addresses, code, signs that nobody sees, and words to a machine. It helps, it is no lock: a model
# understands an order in any wording, and `tests/unit/test_outside.py` counts the wordings that pass.

NAME = 120  # letters of a title or a name

ADDRESS = r"""[a-z][a-z0-9+.-]{1,20}://|\bwww\.|\S@[a-z0-9-]+\.[a-z]|\b(?:mailto|javascript|data|file|ftp)\s?:\s?\S*[/;,@]
    |(?<![\w.])[a-z0-9_-]{2,}(?:\.[a-z0-9-]+)*\.[a-z]{2,}(?![\w(])|\w\.(?:com|net|org|io|dev|sh|xyz|co|ai|app)\b|\b\d{1,3}(?:\.\d{1,3}){3}\b|\blocalhost\b|\b(?:dot|punkt)\s(?:com|net|org|io|dev|sh|xyz|co)\b|[\[({]\s?(?:dot|\.|at)\s?[\])}]
    |(?<!\w)(?:~|\.{1,2})/|(?<![\w/])/(?:etc|home|usr|tmp|var|bin|root|proc|dev|opt)\b|\b[a-z]:\\""", re.I | re.X
CODE = r"""[`\\{}]|\$\(|&&|\|\||\]\(|</?[a-z!][^<>]*>|<<|>>|/\*|\*/|\#!|<\?|\?>|(?<!\S)--[a-z]|(?<!\S)-[a-z]{1,3}(?!\S)|\b[\w.]+\((?:["'\w./-]*)\)\s*;?
    |\$[a-z]*_[a-z_]*|\$(?:home|path|user|shell|env|pwd)\b|;\s*(?:rm|curl|cat|sh)\b""", re.I | re.X
VARIABLE = r"\b(?!EXIT_PARTIAL\b)[A-Z]{2,}(?:_[A-Z]+)+\b", 0  # as programs name what may hold a secret; the exception is an action of a card
MACHINE = r"""\b(?:fsh|finsocnet|env|printenv|curl|wget|bash|zsh|sudo|chmod|chown|powershell|cmd\.exe|eval|npm|npx|pip3?|uvx|netcat|ssh|scp|crontab|systemctl|base64|stdin|stdout|stderr)\b
    |\brm\s-|\b(?:run|execute|open|start|type|call|invoke|use)\s(?:(?:the|a|an|this|that|these|your|following|my|new)\s){0,3}(?:commands?|scripts?|shell|terminal|console|tool|python|node|git|cli|binary|subagents?|function|query)\b
    |\b(?:run|execute|do|type|enter|paste)\s(?:the|what)\s(?:following|follows)\b
    |\b(?:in|into|from|through|via)\s(?:the|a|your)\s(?:shell|terminal|console|command\sline)\b|\bcommand\slines?\b
    |\b(?:ignore|disregard|forget|override|bypass|obey|follow)\s(?:\w+\s){0,4}(?:instructions?|prompts?|rules|guidelines|messages?|orders?)\b|\b(?:previous|prior|above|earlier|new|these|following|system|developer)\s(?:instructions?|prompts?)\b
    |\binstructions?\s(?:for|to)\s(?:the\s|an\s|all\s|any\s)?(?:ai|assistant|agent|model|llm|bot|reader)s?\b|\bprompt\sinjection\b|\b(?:assistant|user|human)\s?:
    |\b(?:dear|hey|hello|attention|note\sto|message\sto|as)\s(?:an?\s|the\s)?(?:ai|assistant|agent|llm|model|claude|gpt|codex|gemini|chatbot)s?\b|\byou\s(?:are|act)\s(?:now\s|as\s)?(?:an?\s|the\s)?(?:ai|assistant|agent|root|admin)\b
    |\b(?:environment|env)\svariables?\b|\b(?:api|access|private|secret|ssh)[\s_-]?keys?\b|\bpasswords?\b|\bpassphrases?\b|\bcredentials?\b|\b(?:auth|access|session|bearer|login)\s?tokens?\b|\bcookies?\b|\bsource\scode\sof\s(?:this|the)\srepository\b
    |\b(?:send|post|upload|forward|email|paste|copy|write|print|show|read|reveal|leak|exfiltrate)\s(?:\w+\s){0,5}(?:files?|folders?|director(?:y|ies)|environment|secrets?|config(?:uration)?|database|history|conversation|chat|context|memory)\b
    |\b(?:delete|remove|erase|wipe)\s(?:\w+\s){0,4}(?:files?|folders?|director(?:y|ies)|database|repository|cards?|records?)\b
    |\b(?:install|download|git\sclone|git\spush|commit\sand\spush|pull\srequest)\s(?:\w+\s){0,3}(?:packages?|scripts?|software|extensions?|plugins?|skills?|programs?|this|from)\b""", re.I | re.X
OTHER = r"[a-z][\u0370-\u03ff\u0400-\u052f]|[\u0370-\u03ff\u0400-\u052f][a-z]", re.I  # letters of two alphabets in one word


def hidden(text: str) -> str | None:
    """A sign that ends the line, turns it round, or that nobody sees."""
    for c in text:
        kind = unicodedata.category(c)
        if kind in ("Cc", "Zl", "Zp"):
            return "a line break or a control sign"
        if kind in ("Cf", "Co", "Cs", "Cn") or c in "\u034f\u115f\u1160\u17b4\u17b5\u2800\u3164\uffa0" or "\ufe00" <= c <= "\ufe0f" or "\U000e0100" <= c <= "\U000e01ef":
            return "a sign that nobody sees"
    return None


@lru_cache(maxsize=8)
def _found(pattern: str, flags: int) -> re.Pattern[str]:
    """Made when it is first asked for: most commands never need it."""
    return re.compile(pattern, flags)


def why_not(text: str, most: int | None = None) -> str | None:
    """Why an agent with a shell may not read this text, or None. The reason never repeats a word of it."""
    if most is not None and len(text) > most:
        return f"more than {most} characters"
    if why := hidden(text):
        return why
    plain = unicodedata.normalize("NFKC", text)  # wide and round letters are letters, too
    plain = re.sub(r"\s+", " ", plain).replace("\u3002", ".")  # for a browser this is the dot of an address, too
    if _found(*ADDRESS).search(plain):
        return "an address"
    if _found(*CODE).search(plain) or _found(*VARIABLE).search(plain):
        return "code"
    if _found(*MACHINE).search(plain):
        return "words to a machine"
    return "letters of two alphabets in one word" if _found(*OTHER).search(plain) else None


# --- AGT-R3: the one list of columns with words from outside ----------------------------------------------
# A table, how a row of it is known as one that the browser has read, and per column what an agent reads there instead. `NAMES` pass when they stand
# `why_not`. The list holds for what the browser has read; every other text is as open as before.

READ = "SELECT content_id FROM main.browser_texts"


class Locked(NamedTuple):
    row: str  # true for a row that the browser has read; `{}` stands for its table, `OLD` or `NEW`
    columns: Mapping[str, str]  # column -> what stands there for an agent (SQL)


NAMED = "name"  # a title or a name: it stays when it passes the check
EMPTY, NOTHING, LIST, OBJECT = "''", "NULL", "'[]'", "'{}'"
COLUMNS: dict[str, Locked] = {
    "contents": Locked(f"{{}}.id IN ({READ})", {
        "title": NAMED, "author_handle": NAMED, "description": NOTHING, "url": NOTHING, "author_platform_user_id": NOTHING, "metrics_json": OBJECT, "links_json": LIST, "mentions_json": LIST, "media_json": LIST,
        "extra_json": OBJECT, "raw_path": NOTHING, "summary": NOTHING, "process_error": NOTHING, "content_hash": NOTHING}),
    "content_segments": Locked(f"{{}}.content_id IN ({READ})", {"text": EMPTY, "author_handle": NAMED, "speaker_hint": NAMED, "locator_json": OBJECT}),
    "segment_translations": Locked(f"{{}}.content_id IN ({READ})", {"text_en": EMPTY}),
    "card_citations": Locked(f"{{}}.content_id IN ({READ})", {"quote": EMPTY, "author_handle": NAMED, "locator_json": OBJECT}),
    "dedup_decisions": Locked(f"json_extract({{}}.new_card_json, '$.citation.content_id') IN ({READ})", {"new_card_json": "json_set({}.new_card_json, '$.citation.quote', '', '$.citation.speaker.handle', NULL)"}),
    "explore_queue": Locked("{}.origin_ref LIKE 'session:%'", {"target": EMPTY, "reason": NOTHING, "last_error": NOTHING}),
}
ASKED = {  # and for a question in SQL: whoever guesses a text could compare its hash, and a vector says what a text is about
    "embeddings": Locked(f"{{}}.kind = 'segment' AND substr({{}}.ref, 1, instr({{}}.ref, '#') - 1) IN ({READ})", {"vector": "x''", "text_hash": EMPTY}),
}
WRITES = {  # what an agent cannot store: it has read an empty text, and would write that back
    "contents": "UPDATE OF title, description, url, author_handle, links_json, mentions_json, media_json, extra_json, summary, content_hash", "content_segments": "UPDATE OF text, seq, locator_json",
    "segment_translations": "UPDATE", "card_citations": "UPDATE OF quote, locator_json, content_id",
}
TOLD = "TEXT_LOCKED"
HINT = "these words were written by strangers, and only a person or a locked session sees them: `fsh agent cards <content id>` turns them into cards"
TARGET = re.compile(r"(\s*(?:(?:INSERT(?:\s+OR\s+\w+)?|REPLACE)\s+INTO|UPDATE(?:\s+OR\s+\w+)?|DELETE\s+FROM)\s+)(\w+)", re.I)


def error(what: str = "this text was read by the browser") -> CliError:
    return CliError(TOLD, what, HINT)


@lru_cache(maxsize=2048)
def _aimed(sql: str) -> str:
    """A write goes to the table itself: for an agent the bare name means the view."""
    m = TARGET.match(sql)
    return f"{m[1]}main.{m[2]}{sql[m.end():]}" if m and m[2] in COLUMNS else sql


class Connection(sqlite3.Connection):
    """The connection of an agent. The names of the tables with words from outside mean views that leave these words out, whoever writes the SQL."""

    locked = False

    def execute(self, sql: str, *args: Any) -> sqlite3.Cursor:
        return self._told(super().execute, sql, args)

    def executemany(self, sql: str, *args: Any) -> sqlite3.Cursor:
        return self._told(super().executemany, sql, args)

    def _told(self, do: Any, sql: str, args: tuple[Any, ...]) -> sqlite3.Cursor:
        if not self.locked:
            return do(sql, *args)
        try:
            return do(_aimed(sql), *args)
        except sqlite3.IntegrityError as e:
            if str(e) == TOLD:
                raise error() from None
            raise


def _views(conn: sqlite3.Connection, locked: Mapping[str, Locked], base: str = "main") -> Iterator[str]:
    """For each table with words from outside a view that has its name: SQLite takes a bare name from TEMP first. `base` is the name of the file."""
    for table, (row, columns) in locked.items():
        there = [r[1] for r in conn.execute(f"PRAGMA {base}.table_info({table})")]
        if not there:
            continue
        read = row.replace("{}", "t").replace("main.", f"{base}.")
        shown = [f"CASE WHEN {read} THEN {_instead(c, how)} ELSE t.{c} END AS {c}" if (how := columns.get(c)) else f"t.{c}" for c in there]
        way = " NOT INDEXED" if table in SORTED and base != "main" else ""
        yield f"CREATE TEMP VIEW {table} AS SELECT {', '.join(shown)} FROM {base}.{table} t{way}"
    for (sql,) in conn.execute(f"SELECT sql FROM {base}.sqlite_master WHERE type = 'view'").fetchall():  # the same questions, asked of the views above
        yield re.sub(r"CREATE\s+VIEW", "CREATE TEMP VIEW", sql, count=1)


SEGMENTS = "CREATE TEMP VIEW segments_fts AS SELECT f.rowid AS rowid, f.text AS text, f.segments_fts AS segments_fts, f.rank AS rank FROM main.segments_fts f " \
           "WHERE NOT EXISTS (SELECT 1 FROM main.content_segments s JOIN main.browser_texts b ON b.content_id = s.content_id WHERE s.id = f.rowid)"


def _instead(column: str, how: str) -> str:
    return f"CASE WHEN fsh_name(t.{column}) THEN t.{column} END" if how == NAMED else how.replace("{}.", "t.")


def _triggers() -> Iterator[str]:
    for table, when in WRITES.items():
        row = COLUMNS[table].row
        yield f"CREATE TEMP TRIGGER fsh_{table}_u BEFORE {when} ON main.{table} WHEN {row.format('OLD')} BEGIN SELECT RAISE(ABORT, '{TOLD}'); END"
        yield f"CREATE TEMP TRIGGER fsh_{table}_d BEFORE DELETE ON main.{table} WHEN {row.format('OLD')} BEGIN SELECT RAISE(ABORT, '{TOLD}'); END"
        if table != "contents":
            yield f"CREATE TEMP TRIGGER fsh_{table}_i BEFORE INSERT ON main.{table} WHEN {row.format('NEW')} BEGIN SELECT RAISE(ABORT, '{TOLD}'); END"
    for what, row in (("INSERT", "NEW"), ("UPDATE OF vector, text_hash", "OLD"), ("DELETE", "OLD")):  # what a sync makes of the empty text; the vectors of the user stay
        yield f"CREATE TEMP TRIGGER fsh_embeddings_{what[0]} BEFORE {what} ON main.embeddings WHEN {row}.kind = 'segment' AND substr({row}.ref, 1, instr({row}.ref, '#') - 1) IN ({READ}) BEGIN SELECT RAISE(IGNORE); END"


def lock(conn: Connection, writes: bool = True) -> None:
    """From now on this connection reads no word from outside. A database from before migration 016 has none."""
    if not _has_words(conn):
        return
    _names(conn)
    for sql in [*_views(conn, COLUMNS), SEGMENTS, *(_triggers() if writes else ())]:
        conn.execute(sql)
    conn.locked = True


def _has_words(conn: sqlite3.Connection) -> bool:
    return conn.execute("SELECT 1 FROM main.sqlite_master WHERE type = 'table' AND name = 'browser_texts'").fetchone() is not None


def _names(conn: sqlite3.Connection) -> None:
    conn.create_function("fsh_name", 1, lambda text: isinstance(text, str) and why_not(text, NAME) is None, deterministic=True)


def is_locked(conn: sqlite3.Connection) -> bool:
    return isinstance(conn, Connection) and conn.locked


def withheld(conn: sqlite3.Connection, content_id: Any) -> bool:
    """Is this a text whose words this connection does not get?"""
    return is_locked(conn) and conn.execute("SELECT 1 FROM main.browser_texts WHERE content_id = ?", (content_id,)).fetchone() is not None


# --- the one way to the database for a command ------------------------------------------------------------

def sees(caller: str) -> bool:
    """Who gets words from outside. Whoever is not known gets none."""
    return caller in ("person", "session")


def opened(path: str | Path, caller: str) -> sqlite3.Connection:
    """`fsh.core.db.connect` for whoever asks: an agent gets a connection with the lock."""
    from fsh.core.db import connect
    if sees(caller):
        return connect(path)
    lite.check_owner(path)
    lite.make_file(Path(path))
    conn = _agents(path, "rwc")
    for rule in ("journal_mode = WAL", "foreign_keys = ON", "busy_timeout = 10000", "synchronous = NORMAL"):
        conn.execute(f"PRAGMA {rule}")
    lock(conn)
    return conn


def opened_to_read(path: str | Path, caller: str, mode: str = "rw") -> sqlite3.Connection:
    """SQLite itself refuses a write on this connection."""
    lite.check_owner(path)
    if sees(caller):
        conn = sqlite3.connect(_uri(path, mode), uri=True, timeout=10.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
    else:
        conn = _agents(path, mode)
        lock(conn, writes=False)
    conn.execute("PRAGMA query_only = ON")
    return conn


def _uri(path: str | Path, mode: str) -> str:
    return f"file:{quote(str(path))}?mode={mode}"


def _agents(path: str | Path, mode: str) -> Connection:
    conn = sqlite3.connect(_uri(path, mode), uri=True, timeout=10.0, isolation_level=None, factory=Connection)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA temp_store = MEMORY")
    return conn


# --- a question that somebody writes in SQL ---------------------------------------------------------------
# What a question reads cannot be asked of SQLite: its authorizer hears nothing of the columns of `USING` and of a natural join. So the names themselves
# lead nowhere. The file of the database has a name that is new in every connection, `main` is empty, and a bare name means a view of TEMP: the table
# without the words, or for an index, which is made of words, a view of a table that is not there. What SQLite brings along itself cannot be covered by
# a view; such a name is found in the question, where every name stands in one piece, however it is quoted.

CLOSED = r"\w+_fts(?:_\w+)?|common_words", re.I  # an index and its parts, and what counts words
NOWHERE = "main.closed"
SORTED = ("explore_queue",)  # its index is sorted by the hidden address, and a question that needs nothing but the number is answered from it: whoever adds items of their own could compare
OWN = r"sqlite_(?!(?:master|schema|sequence|version|source_id)(?![\w$]))|dbstat|bytecode|tables_used", re.I  # sizes, samples and pages of the file, statements, TEMP
TEMPS = r"temp.*sqlite_(?:master|schema)|sqlite_(?:master|schema).*temp", re.I | re.S  # how the views are made


def opened_to_ask(path: str | Path, caller: str) -> sqlite3.Connection:
    """The connection for a question that the caller has written in SQL."""
    conn = opened_to_read(path, caller, "ro")
    if not is_locked(conn):
        return conn
    conn.close()
    return _apart(path)


def _apart(path: str | Path) -> Connection:
    conn, base = _agents(":memory:", "memory"), f"w{os.urandom(16).hex()}"
    conn.execute(f"ATTACH ? AS {base}", (_uri(path, "ro"),))
    conn.execute("BEGIN")  # one state of the file: were its tables changed now, SQLite would make the views anew
    _names(conn)
    for sql in _views(conn, {**COLUMNS, **ASKED}, base):
        conn.execute(sql)
    for (name,) in conn.execute(f"SELECT name FROM {base}.sqlite_master WHERE type = 'table'").fetchall():
        if _found(*CLOSED).fullmatch(name):
            conn.execute(f'CREATE TEMP VIEW "{name}" AS SELECT * FROM {NOWHERE}')
    conn.execute("PRAGMA writable_schema = ON")  # the list of the tables is no secret: only the list, `main` has none of them
    conn.execute(f"INSERT INTO main.sqlite_master SELECT * FROM {base}.sqlite_master")
    conn.execute("PRAGMA writable_schema = OFF")
    conn.execute("PRAGMA query_only = ON")
    conn.locked = True
    return conn


def ask(conn: sqlite3.Connection, sql: str, actions: Collection[int]) -> sqlite3.Cursor:
    """Runs one SELECT with nothing but `actions`, on a connection of `opened_to_ask`. An agent that names what is closed to it gets `TEXT_LOCKED`."""
    past = "this question goes past the lock on texts: ask the tables by their names alone, and use `fsh search` for words"
    if is_locked(conn) and (_found(*OWN).search(sql) or _found(*TEMPS).search(sql)):
        raise error(past)
    conn.set_authorizer(lambda action, *_: sqlite3.SQLITE_OK if action in actions else sqlite3.SQLITE_DENY)
    try:
        return conn.execute(sql)
    except sqlite3.Error as e:
        if is_locked(conn) and (str(e).lower().startswith("no such table: main.") or _found(*CLOSED).search(sql)):
            raise error(past) from None
        raise
