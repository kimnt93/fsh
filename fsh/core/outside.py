"""Words that strangers have written, and who may see them.

An order in a text must not reach an agent that has a shell. So the words of every stored text are shown to a person and to a locked session, and to no
other agent, whoever has read the text (AGT-R3, LCK-R1). What does reach such an agent, a title, a name, an address or the free texts of a card, stands a
check (`passes`, AGT-R6). And no answer that it gets depends on the rest: two stores that differ in it alone tell it the same (LCK-R2)."""

from __future__ import annotations

import json
import re
import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Iterator, Mapping, NamedTuple
from urllib.parse import unquote, urlsplit

from fsh.core.output import CliError

if TYPE_CHECKING:
    from fsh.core.db import Connection
    from fsh.core.server import Server

# --- AGT-R6: a text that an agent with a shell may read ---------------------------------------------------
# It refuses what a claim about markets has no use for: addresses, code, signs that nobody sees, and words to a machine. It helps, it is no lock: a model
# understands an order in any wording, and `tests/unit/test_outside.py` counts the wordings that pass.

NAME = 120  # letters of a title or a name
PLACE = 200  # letters of an address
LONGEST = 600  # letters of a value that `passes` looks at: a small object with the numbers that registers give a person is the longest
VERDICTS = 3  # raise it when `passes`, `hidden` or `why_not` changes: PostgreSQL keeps the answers for names (`fsh/core/pg.py`)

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
def found(pattern: str, flags: int) -> re.Pattern[str]:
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
    if found(*ADDRESS).search(plain):
        return "an address"
    if found(*CODE).search(plain) or found(*VARIABLE).search(plain):
        return "code"
    if found(*MACHINE).search(plain):
        return "words to a machine"
    return "letters of two alphabets in one word" if found(*OTHER).search(plain) else None


PLAIN = r"https?://[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)+(?::\d{1,5})?(?:[/?#][\w./?#&=%+:;@,~!*()'$-]*)?", re.I | re.A


def address(text: str) -> bool:
    """May an agent read this address? Its host is a plain one without the name of a user, and what it says, read as words, is no order."""
    if len(text) > PLACE or not found(*PLAIN).fullmatch(text):
        return False
    said = urlsplit(text)
    words, before = f"{said.hostname} {said.path} {said.query} {said.fragment}", ""
    while words != before:  # a sign can be written as a number, and that number again
        words, before = unquote(words, errors="replace"), words
    if hidden(words) or "\ufffd" in words or "://" in words and not address(words[words.index("://") - (5 if "https:" in words else 4):].strip()):
        return False
    return not any(found(*MACHINE).search(x) or found(*OTHER).search(x) for x in _read(words))


def _read(joined: str) -> Iterator[str]:
    """What stands there without spaces, as words: `run-theCommand`."""
    joined = unicodedata.normalize("NFKC", joined)
    for x in (joined, re.sub(r"(?<=[a-z])(?=[A-Z])", " ", joined)):
        yield re.sub(r"[\W_]+", " ", x)


def speaks(one: str) -> bool:
    """Does an id say something to a machine? fsh makes some ids of a name or of the address that a site has given. One word alone is no order."""
    return len(one) > PLACE or hidden(one) is not None or any(" " in m[0].strip() for x in _read(one) for m in found(*MACHINE).finditer(x)) or any(found(*OTHER).search(x) for x in _read(one))


@lru_cache(maxsize=65536)
def passes(text: Any) -> bool:
    """May an agent outside a session read this value of a column? A title or a name when it stands `why_not`, an address when it stands `address`, and a
    small object, such as what a source says of a person as data, when each of its keys and values does."""
    if not isinstance(text, str) or len(text) > LONGEST:
        return False
    if text[:1] == "{":
        try:
            inside = json.loads(text)
        except ValueError:
            return False
        return isinstance(inside, dict) and _all_pass(inside)
    return address(text) if re.match(r"https?://", text, re.I) else why_not(text, NAME) is None


def _all_pass(value: Any) -> bool:
    if isinstance(value, dict):
        return all(why_not(k, NAME) is None and _all_pass(v) for k, v in value.items())
    if isinstance(value, list):
        return all(map(_all_pass, value))
    return value is None or isinstance(value, (int, float)) or value[:1] != "{" and passes(value)


# --- AGT-R3, LCK-R1: the one list of columns with words from outside ----------------------------------------
# Per table and column what an agent reads there instead, for every row, whoever has read the text. The list names every column in which `forget.COLUMNS` finds
# words that others have said, but for those that hold ids; `tests/unit/test_lock_columns.py` compares the two with the schema and knows the reason of each other one.


class Locked(NamedTuple):
    row: str  # true for a row with such words; `{}` stands for its table
    columns: Mapping[str, str]  # column -> what stands there for an agent: one of the words below, else SQL


NAMED = "name"  # a title, a name or an address: it stays when `passes` says so. What is behind the word stands there otherwise, else NULL
BESIDE = "beside"  # a part of another column, which is named behind it: it stays when that one passes
QUEUED = "queued"  # as `name`, but nothing of an item that a session has named
NUMBERS = "numbers"  # an object with names and numbers: a number stays whose name is a plain word that passes
EMPTY, NOTHING, LIST, OBJECT = "''", "NULL", "'[]'", "'{}'"
SESSIONS = "session:"  # how `explore_queue.origin_ref` begins for an address that a session has named (`fsh/core/queue.py`)
COLUMNS: dict[str, Locked] = {t: Locked("1 = 1", columns) for t, columns in {
    "contents": {
        "title": NAMED, "author_handle": NAMED, "description": NOTHING, "url": NAMED, "author_platform_user_id": NOTHING, "metrics_json": NUMBERS, "links_json": LIST, "mentions_json": LIST, "media_json": LIST,
        "extra_json": OBJECT, "raw_path": NOTHING, "summary": NOTHING, "process_error": NAMED, "content_hash": NOTHING},
    "content_segments": {"text": EMPTY, "author_handle": NAMED, "speaker_hint": NAMED, "locator_json": OBJECT},
    "segment_translations": {"text_en": EMPTY},
    "card_citations": {"quote": EMPTY, "author_handle": NAMED, "locator_json": OBJECT},
    "card_history": {"snapshot_json": OBJECT, "reason": f"{NAMED} {EMPTY}"},
    "dedup_decisions": {"new_card_json": "json_set({}.new_card_json, '$.citation.quote', '', '$.citation.speaker.handle', NULL)"},
    "contradiction_moves": {"reason": f"{NAMED} {EMPTY}", "when_a": NAMED, "when_b": NAMED},
    "agent_sessions": {"task": NAMED},
    "mistakes": {"given_json": OBJECT, "key_json": OBJECT},
    "worked_texts": {"author": NAMED},
    "source_pauses": {"author": NAMED},
    "leases": {"answer_json": NOTHING},
    "feedback": {"comment": NAMED},
    "explore_queue": {"target": f"{QUEUED} {EMPTY}", "reason": QUEUED, "last_error": QUEUED},
    "seen_items": {"url": NAMED, "title": NAMED, "note": NAMED},
    "history_entries": {"url": f"{NAMED} {EMPTY}", "title": NAMED},
    "sources": {"url": NAMED, "title": NAMED, "avatar_url": NAMED, "notes": NAMED, "crawl_cursor": NAMED},
    "persons": {"canonical_name": f"{NAMED} {{}}.id", "moniker": NAMED, "bio": NAMED, "avatar_url": NAMED, "affiliation": NAMED, "homepage": NAMED, "external_ids": f"{NAMED} {OBJECT}"},
    "person_aliases": {"alias_key": f"{NAMED} {EMPTY}", "alias": f"{NAMED} {EMPTY}"},
    "person_names": {"name": f"{NAMED} {EMPTY}"},
    "name_words": {"word": f"{BESIDE} name", "name": f"{NAMED} {EMPTY}"},
    "person_links": {"url": f"{NAMED} {EMPTY}", "handle": NAMED, "label": NAMED, "evidence": NAMED},
    "person_appearances": {"evidence": NAMED},
    "person_images": {"source_url": f"{NAMED} {EMPTY}"},
    "person_merges": {"why": f"{NAMED} {EMPTY}"},
    "mentions": {"subject": f"{NAMED} {EMPTY}", "said_json": f"{NAMED} {OBJECT}", "proof": NAMED},
    "mention_keys": {"key": f"{NAMED} {EMPTY}"},
    "page_accounts": {"key": f"{NAMED} {EMPTY}"},
    "person_reviews": {"subject": f"{NAMED} {EMPTY}", "source": NAMED, "said_json": f"{NAMED} {OBJECT}", "candidates_json": LIST, "why": NOTHING},
    "person_review_keys": {"key": f"{NAMED} {EMPTY}"},
    "person_decisions": {"quote": EMPTY, "reason": f"{NAMED} {EMPTY}"},
    "legacy_contents": {"title": f"{NAMED} {EMPTY}", "url": f"{NAMED} {EMPTY}", "description": NOTHING, "transcript_path": NOTHING, "raw_text": NOTHING, "summary": NOTHING},
    "legacy_hypotheses": {"verbatim_quote": EMPTY},
    "legacy_users": {"name": f"{NAMED} {{}}.id", "handle": NAMED, "profile_url": NAMED},
}.items()} | {
    # A rulebook that repeats words of the texts behind it (`fsh/core/person_skills.py`): one that an agent has written since it sees none holds none.
    "person_skills": Locked("{}.with_words = 1", {"skill_name": f"{NAMED} {EMPTY}", "title": f"{NAMED} {EMPTY}", "summary": NOTHING, "content_markdown": EMPTY, "rules_json": LIST}),
}
ASKED = {  # and for a question in SQL: whoever guesses a text could compare its hash, and a vector says what a text is about. That of a card says only what the card does
    "embeddings": Locked("{}.kind <> 'card'", {"vector": "x''", "text_hash": EMPTY}),
}
LISTS = ("name_words", "person_names", "mention_keys", "page_accounts", "person_review_keys",  # lists that fsh makes of names, sorted by them: for a question in SQL they are closed, as the word index is
         "worked_texts", "source_pauses",  # two more, sorted by the author
         "samples", "sample_cards", "sample_answers", "sample_questions", "take_back_rows")  # and what nobody sees who judges a card (SMP-R2)
WRITES = {  # what an agent cannot store: it has read an empty text, and would write that back
    "contents": "UPDATE OF title, description, url, author_handle, links_json, mentions_json, media_json, metrics_json, extra_json, summary, content_hash", "content_segments": "UPDATE OF text, seq, locator_json",
    "segment_translations": "UPDATE", "card_citations": "UPDATE OF quote, locator_json, content_id",
}
KEEPS = ("persons", "sources", "person_links", "mentions", "person_reviews")  # an agent completes these rows. What it does not see there it cannot change either: it would write its empty value back
TOLD = "TEXT_LOCKED"
HINT = "strangers have written these words, and only a person or a locked session sees them: `fsh agent cards <content id>` turns them into cards"
PAST = "this question goes past the lock on texts: ask the tables by their names alone, and use `fsh search` for words"


def instead(column: str, how: str, passed: Callable[[str], str], numbers: Callable[[str], str]) -> str:
    """What stands in a column of the table `t` for an agent, as SQL. `passed` and `numbers` say in the words of the database whether a value passes, and which numbers stay."""
    kind, _, other = how.partition(" ")
    if kind in (NAMED, QUEUED):
        named = "" if kind == NAMED else f"COALESCE(t.origin_ref, '') NOT LIKE '{SESSIONS}%' AND "
        return f"CASE WHEN {named}{passed(f't.{column}')} THEN t.{column} ELSE {other.replace('{}.', 't.') or 'NULL'} END"
    if kind == BESIDE:
        return f"CASE WHEN {passed(f't.{other}')} THEN t.{column} ELSE '' END"
    return numbers(f"t.{column}") if how == NUMBERS else how.replace("{}.", "t.")


def judged(table: str) -> list[str]:
    """The columns of a table whose values `passes` is asked about."""
    return [c for c, how in COLUMNS[table].columns.items() if how.partition(" ")[0] in (NAMED, QUEUED)]


WORD = r"[A-Za-z][A-Za-z0-9_]{0,39}"  # the name of a number


def numbers(text: Any) -> str:
    """Of an object with names and numbers what an agent reads: as it is written there, without the rest."""
    def pairs(inside: list[tuple[str, Any]]) -> Any:
        return [(k, v) for k, v in inside if isinstance(v, _Number) and re.fullmatch(WORD, k, re.A) and passes(k.replace("_", " "))]
    try:
        found_ = json.loads(text, parse_int=_Number, parse_float=_Number, parse_constant=_no_number, object_pairs_hook=lambda x: _Pairs(pairs(x)))
    except (TypeError, ValueError, RecursionError):
        return "{}"
    return "{" + ",".join(f'"{k}":{v}' for k, v in found_) + "}" if isinstance(found_, _Pairs) else "{}"


class _Number(str):
    pass


class _Pairs(list):  # type: ignore[type-arg]
    pass


def _no_number(text: str) -> Any:
    raise ValueError(text)


def error(what: str = "the words of a stored text are not for an agent outside a session", help_: str = HINT) -> CliError:
    return CliError(TOLD, what, help_)


def is_locked(conn: Connection) -> bool:
    return getattr(conn, "locked", False)


# --- the one way to the database for a command ------------------------------------------------------------

def sees(caller: str) -> bool:
    """Who gets words from outside. Whoever is not known gets none."""
    return caller in ("person", "session")


def opened_to_store(where: str | Path | Server, caller: str) -> Connection:
    """For a whole text that comes in: whether it is there, and what belongs to it, only a connection that sees everything knows. Whom the text means is
    worked out from more than that text: from the links of other pages and from topics. For an agent this waits, as `later`, until `match_later` does it with
    a connection that sees no more than that agent. Else the number of questions would tell whether a guess at a link is right (LCK-R2)."""
    conn = opened(where, "session")
    if not sees(caller):
        conn.later = []  # type: ignore[attr-defined]
    return conn


def match_later(conn: Connection, where: str | Path | Server, caller: str) -> None:
    """When the texts of `opened_to_store` are stored. What needs more than an agent sees, `fsh agent cards` finds out before it reads the text."""
    later, conn.later = getattr(conn, "later", None), None  # type: ignore[attr-defined]
    if not later:
        return
    from fsh.core import persons
    mine = opened(where, caller)
    try:
        persons.match_stored(mine, later)
    finally:
        mine.close()


def opened(where: str | Path | Server, caller: str) -> Connection:
    """`fsh.core.db.connect` for whoever asks: an agent gets a connection with the lock."""
    from fsh.core import db
    return db.connect(where) if sees(caller) else db.connect_locked(where)


def opened_to_read(where: str | Path | Server, caller: str, mode: str = "rw") -> Connection:
    """The database itself refuses a write on this connection."""
    from fsh.core import db
    return db.reader(where, mode) if sees(caller) else db.reader_locked(where, mode)


def opened_to_ask(where: str | Path | Server, caller: str) -> Connection:
    """The connection for a question that the caller has written in SQL: `db.ask` runs it."""
    from fsh.core import db
    return db.reader(where, "ro") if sees(caller) else db.asker(where)
