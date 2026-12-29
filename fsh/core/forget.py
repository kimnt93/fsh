"""`fsh forget`: take a text, or a person with their texts, out of the store for good, and never read them again (FSH-09; FGT-R1 in `logic.json`).

What goes and what stays is decided for every column that can hold a word (`COLUMNS`); a test compares the list with the schema. In short: the rows of
the item go; what agents have written loses the words that no other text has; other people's texts stay as they are, and those that name a forgotten
person are listed. The decision record in `specs/README.md` says why, what a mark is, and what this cannot reach.

The order, so that it can stop anywhere: (1) one transaction takes everything out of the tables and leaves the marks and a note of the rest; (2) the
files; (3) the word indexes are built again; (4) the whole file is written again and the log is emptied; (5) the bytes are searched. Only then is the
item marked as done. The same call goes on after an interruption."""

from __future__ import annotations

import json
import mmap
import re
import sqlite3
import unicodedata
from collections import Counter
from functools import lru_cache
from hashlib import scrypt
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator, Mapping, NamedTuple

from fsh.core import config, evidence
from fsh.core.db import db_file, dumps, loads, transaction
from fsh.core.fts import GRAMMAR_KEYWORDS, STOPWORDS
from fsh.core.ids import canonical_url, utc_now
from fsh.core.output import CliError

GONE = "[forgotten]"
AMONG = "IN (SELECT value FROM json_each(?))"
FIRST_TERMS = "(run_id IS NULL OR run_id IN (SELECT id FROM agent_runs WHERE skill IN ('init', 'migration')))"  # they came with fsh, not from a text

# --- what happens to each column ------------------------------------------------------------------------------------------
# free   an agent or fsh wrote it: it loses the words that no other text has, and the ids, addresses and titles of the item
# row    the row says nothing without this value: it goes when the value names the item or holds such a word
# clear  a value that is useless when a part of it is missing: it is emptied
# term   a term of the vocabulary; one that an agent has added gets another name
# kept   what others say, or who they are: it stays, and its words count as words of others. In the rows of the item itself it goes with the row
# fixed  a date, a number, a hash, a choice from a list, or the name of a program, a skill or a model; an id of the item there is a mistake of this file

COLUMNS: dict[str, dict[str, str]] = {t: {c: how for how, cs in given.items() for c in cs.split()} for t, given in {
    "agent_runs": {"free": "goal stats_json errors_json", "fixed": "skill harness model started_at finished_at outcome"},
    "agent_sessions": {"kept": "content_id", "free": "task", "fixed": "kind site program program_version model prompt_version started_at finished_at result stopped"},  # the database empties `content_id`
    "browser_sessions": {"fixed": "domain platform earliest_expiry bundle_id imported_at verified_at login_state"},
    "browser_texts": {"kept": "content_id", "fixed": "site read_at"},
    "budget_usage": {"fixed": "platform window_kind window_start"},
    "card_citations": {"kept": "content_id locator_json person_id author_handle quote", "fixed": "speaker_role stance added_at evidence_level said_on withdrawn_at"},
    "card_history": {"free": "snapshot_json reason", "fixed": "at"},
    "card_links": {"free": "rationale", "fixed": "relation created_at"},
    "card_suspensions": {"free": "why", "fixed": "suspended_at ended_at"},
    "contradiction_moves": {"free": "reason when_a when_b", "fixed": "state by at"},
    "common_words": {"row": "word", "fixed": "counted_at"},
    "content_segments": {"kept": "content_id locator_json author_handle person_id speaker_hint text", "fixed": "kind"},
    "contents": {"kept": "id source_id url title description author_handle author_platform_user_id person_id metrics_json links_json mentions_json media_json extra_json parent_content_id raw_path duplicate_of",
                 "free": "process_error summary", "fixed": "platform content_type published_at language fetch_method fetched_at content_hash process_status processed_with processed_at created_at updated_at"},
    "dedup_decisions": {"free": "new_card_json rationale review_note", "fixed": "fingerprint candidate_ids_json decision produced_by reviewed created_at transformer_version"},
    "embeddings": {"row": "ref", "fixed": "kind model text_hash vector created_at"},
    "explore_queue": {"row": "target", "free": "origin_ref reason last_error", "fixed": "target_kind platform action origin status not_before created_at updated_at"},
    "feedback": {"free": "target_id comment", "fixed": "target_type status created_at"},
    "forget_salt": {"fixed": "salt"},
    "forget_work": {"fixed": "mark work_json"},
    "forgotten": {"fixed": "mark kind at"},
    "history_entries": {"row": "url", "free": "title", "fixed": "last_visit_at bundle_id triage"},
    "knowledge_cards": {"free": "subject claim conditions_json instruments_json regime_json terms_json aliases_json entities_json numbers_json invalidation notes",
                        "fixed": "kind domain category action horizon evidence_level status transformer_version produced_by created_at updated_at"},
    "knowledge_gaps": {"free": "query query_card_json", "fixed": "verdict status filled_by_cards_json created_at updated_at"},
    "leases": {"row": "ref", "free": "answer_json", "fixed": "kind ends_at result"},
    "legacy_contents": {"kept": "id user_id title url description transcript_path raw_text", "free": "summary", "fixed": "platform content_type published_date created_at"},
    "legacy_hypotheses": {"kept": "content_id user_id verbatim_quote", "free": "title instrument hypothesis_statement setup_conditions holding_period statistical_claim invalidation_risk",
                          "fixed": "category direction timestamp_formatted created_at"},
    "legacy_id_map": {"row": "old_id new_id", "fixed": "kind"},
    "legacy_skills": {"kept": "user_id", "free": "skill_name skill_dir description author", "fixed": "platform created_at skill_type version"},
    "legacy_users": {"kept": "id name handle profile_url", "free": "topics", "fixed": "platform created_at updated_at"},
    "lessons": {"free": "observation evidence proposal ref", "fixed": "skill kind status created_at updated_at"},
    "mention_keys": {"kept": "key"},
    "mentions": {"kept": "content_id subject said_json person_id", "free": "proof", "fixed": "role status created_at"},
    "name_words": {"row": "word name", "kept": "person_id"},
    "page_accounts": {"kept": "key content_id"},
    "person_aliases": {"kept": "alias_key alias person_id", "fixed": "platform"},
    "person_appearances": {"kept": "person_id content_id source_id", "free": "evidence", "fixed": "role match_status created_at"},
    "person_calls": {"kept": "person_id", "fixed": "call"},
    "person_decisions": {"kept": "person_id", "free": "reason quote *", "fixed": "answer by created_at removed_at"},  # *: and every column that a later migration adds
    "person_images": {"kept": "person_id source_url path", "fixed": "kind platform sha256 mime fetched_at"},
    "person_links": {"kept": "person_id url handle source_id", "free": "label evidence", "fixed": "kind platform match_status created_at updated_at"},
    "person_merge_rows": {"row": "key", "fixed": "tab"},
    "person_merges": {"kept": "src dst", "free": "why", "fixed": "by src_updated_at created_at undone_at undone_by"},
    "person_names": {"row": "name", "kept": "person_id"},
    "person_review_keys": {"kept": "key"},
    "person_reviews": {"kept": "subject source said_json", "free": "candidates_json why", "fixed": "kind status created_at"},
    "person_skills": {"kept": "person_id", "free": "skill_name title summary content_markdown rules_json", "fixed": "category source_card_ids_json produced_by updated_at"},
    "persons": {"kept": "id canonical_name moniker avatar_url merged_into avatar_path homepage external_ids", "free": "bio trading_style primary_markets verified_records affiliation domains relevance",
                "fixed": "visibility status created_at updated_at avatar_sha256 avatar_mime avatar_fetched_at profession"},
    "quote_states": {"kept": "person_id", "fixed": "at said_on stance evidence_level kind"},
    "schema_migrations": {"fixed": "name applied_at"},
    "seen_items": {"row": "key url", "free": "title source_id note", "fixed": "platform kind status first_seen last_seen"},
    "segment_translations": {"kept": "content_id text_en", "fixed": "source_lang created_at"},
    "sources": {"kept": "id url title person_id avatar_url avatar_path", "clear": "crawl_cursor", "free": "notes", "fixed": "platform kind last_crawled_at status created_at avatar_sha256"},
    "vector_log": {"fixed": "kind ref model"},
    "vocabulary": {"term": "term broader merged_into", "free": "label aliases_json definition", "fixed": "facet status created_at"},
}.items()}
CARD_TEXT = {"subject": GONE, "claim": GONE, "conditions_json": "[]", "action": "NONE", "horizon": "n/a", "instruments_json": "[]", "regime_json": "[]", "terms_json": '["forgotten"]', "aliases_json": "[]",
             "entities_json": "[]", "numbers_json": "{}", "invalidation": None, "notes": None}


def _tables(conn: sqlite3.Connection) -> list[str]:
    """Every table with rows of its own; those of the word indexes are built from them."""
    return [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite\\_%' ESCAPE '\\' AND name NOT LIKE '%\\_fts%' ESCAPE '\\' ORDER BY name")]


def _columns(conn: sqlite3.Connection, table: str) -> dict[str, str]:
    """The columns of a table that can hold a word, and what happens to them. A column that nobody has decided about stops the command."""
    out = {}
    for c in conn.execute(f'PRAGMA table_info("{table}")'):
        if c["type"].upper() in ("INTEGER", "REAL"):
            continue
        if (how := COLUMNS.get(table, {}).get(c["name"], COLUMNS.get(table, {}).get("*"))) is None:
            raise CliError("INTERNAL", f"nobody has decided what `forget` does with {table}.{c['name']}", "report this; nothing was changed")
        out[c["name"]] = how
    return out


# --- marks -----------------------------------------------------------------------------------------------------------------

def _ready(conn: sqlite3.Connection | None) -> bool:
    """Only a database with migration 012 can forget, and one without a mark has nothing to refuse."""
    if conn is None:
        return False
    try:
        return conn.execute("SELECT 1 FROM forgotten LIMIT 1").fetchone() is not None
    except sqlite3.OperationalError:
        return False


@lru_cache(maxsize=65536)
def _mark(salt: bytes, key: str) -> str:
    return scrypt(key.encode("utf-8", "surrogatepass"), salt=salt, n=4096, r=8, p=1, dklen=20).hex()


def _marks(conn: sqlite3.Connection, keys: Iterable[str]) -> dict[str, str]:
    salt = bytes(conn.execute("SELECT salt FROM forget_salt").fetchone()[0])
    return {k: _mark(salt, k) for k in dict.fromkeys(keys)}


def marked(conn: sqlite3.Connection, keys: Iterable[str]) -> set[str]:
    """Which of these keys were forgotten. Costs nothing while nothing was."""
    if not _ready(conn):
        return set()
    found = _marks(conn, keys)
    gone = {r[0] for r in conn.execute(f"SELECT mark FROM forgotten WHERE mark {AMONG}", (dumps(list(found.values())),))}
    return {k for k, m in found.items() if m in gone}


def _account_keys(a: evidence.Account | None) -> list[str]:
    if a is None:
        return []
    return [f"account {a.platform} {part}" for part in dict.fromkeys((a.account_id, a.handle)) if part]


def _page_keys(url: str | None) -> list[str]:
    """An address, and the account whose page it is."""
    if not url or "://" not in url:
        return []
    try:
        return list(dict.fromkeys([f"page {evidence.page_key(url)}", f"page {evidence.page_key(canonical_url(url))}", *_account_keys(evidence.account_in(url))]))
    except ValueError:
        return []


def _name_keys(name: str | None) -> list[str]:
    return [f"called {key}"] if (key := evidence.name_key(name)) else []


def _said_keys(m: Mapping[str, Any]) -> list[str]:
    """What tells who is meant, without the name."""
    return [*_account_keys(evidence.account(m)), *(f"{kind} {i}" for kind, ids in evidence.registry_of(m.get("registry")).items() for i in sorted(ids))]


# --- not read again --------------------------------------------------------------------------------------------------------

def refuse(conn: sqlite3.Connection | None, keys: Iterable[str]) -> None:
    if conn is not None and marked(conn, keys):
        raise CliError("GONE", "somebody has asked to forget this, so fsh does not store or read it again", "leave it alone; only the owner of this database could say why")


def item_keys(target: str, platform: str = "") -> list[str]:
    """What a target of the queue, a key of `seen_items` or a word on the command line may name."""
    return [f"content {target}", f"person {target}", f"source {target}", *_page_keys(target), *([f"content {platform}:{target}", *_account_keys(evidence.account({"platform": platform, "handle": target}))] if platform else [])]


def refuse_item(conn: sqlite3.Connection | None, target: str, platform: str = "") -> None:
    refuse(conn, item_keys(target, platform))


def allowed(conn: sqlite3.Connection | None, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The hits of a search or a list without those that were forgotten."""
    if conn is None or not _ready(conn):
        return items
    gone = marked(conn, [k for i in items for k in (f"content {i['id']}", *_page_keys(i.get("ref")))])
    return [i for i in items if not gone & {f"content {i['id']}", *_page_keys(i.get("ref"))}]


def refuse_record(conn: sqlite3.Connection | None, record: Mapping[str, Any]) -> None:
    """Before anything of a record is stored. The original answer that the reader has just saved goes, too."""
    if conn is None or not _ready(conn):
        return
    source, author = record.get("source") or {}, record.get("author") or {}
    account = evidence.account({"platform": record.get("platform"), "account_id": author.get("platform_user_id"), "handle": author.get("handle")})
    try:
        refuse(conn, [f"content {record.get('id')}", *_page_keys(record.get("url")), *_account_keys(account), *source_keys(source)])
    except CliError:
        _delete_files([record["raw_path"]] if record.get("raw_path") else [])
        raise


def source_keys(source: Mapping[str, Any]) -> list[str]:
    return [f"source {source['id']}", *_page_keys(source.get("url"))] if source.get("id") else []


def without(conn: sqlite3.Connection, record: dict[str, Any]) -> dict[str, Any]:
    """A record of others without the posts of the people who were forgotten: each stays as an empty place, without its words, its author and its id, which can hold the account."""
    refuse_record(conn, record)
    if not _ready(conn):
        return record

    def keys(author: Mapping[str, Any] | None) -> list[str]:
        a = author or {}
        return _account_keys(evidence.account({"platform": record.get("platform"), "account_id": a.get("platform_user_id"), "handle": a.get("handle")}))
    gone = marked(conn, [k for s in record.get("segments", []) for k in keys(s.get("author"))])
    if not gone:
        return record
    return {**record, "segments": [{**{k: v for k, v in s.items() if k not in ("author", "speaker_hint")}, "text": GONE, "locator": {}} if gone & set(keys(s.get("author"))) else s for s in record["segments"]]}


def meant(conn: sqlite3.Connection, m: Mapping[str, Any]) -> bool:
    """Does a mention mean somebody who was forgotten? By the account or id; by the name only when it says nothing else."""
    if not _ready(conn):
        return False
    own = _said_keys(m)
    return bool(marked(conn, own or _name_keys(m.get("name"))))


def refuse_mention(conn: sqlite3.Connection, m: Mapping[str, Any]) -> None:
    if meant(conn, m):
        raise CliError("GONE", "somebody has asked to forget this person", "leave the mention out")


def refuse_person(conn: sqlite3.Connection, person: Mapping[str, Any]) -> None:
    """A record of a person. An equal name is enough unless the record has an account or an id that tells its person apart."""
    if not _ready(conn):
        return
    own = [k for a in person.get("aliases", []) for k in _account_keys(evidence.account({"platform": a.get("platform"), "handle": a["alias"]}))]
    own += _said_keys({"registry": person.get("external_ids") or {}})
    refuse(conn, [*own, *_page_keys(person.get("homepage"))])
    if not own and marked(conn, [f"person {person['id']}", *(k for n in (person["canonical_name"], person.get("moniker")) for k in _name_keys(n))]):
        raise CliError("GONE", "a person with this name was forgotten because somebody asked for it", "if this is somebody else, add an account or an id that tells them apart (`aliases`, `external_ids`)")


def refuse_place(conn: sqlite3.Connection, url: str | None = None, platform: str | None = None, handle: str | None = None) -> None:
    """A link or an account that somebody wants to add."""
    refuse(conn, [*_page_keys(url), *_account_keys(evidence.account({"platform": platform, "handle": handle}))])


# --- what goes -------------------------------------------------------------------------------------------------------------

class Item(NamedTuple):
    kind: str  # content or person
    id: str


class Reach(NamedTuple):
    """Everything that belongs to the item, as it stands in the tables now."""
    people: list[str]    # the person and everybody merged into them
    contents: list[str]
    sources: list[str]
    segments: list[int]  # their parts in the texts of others
    shared: list[str]    # texts that others have written with them: they stay
    accounts: list[evidence.Account]
    names: list[str]
    marks: list[str]


def item(given: str) -> Item:
    kind, _, rest = given.partition(":")
    if kind not in ("content", "person") or not rest.strip():
        raise CliError("USAGE", "say what to forget: content:<id> or person:<id>", "find the id with `fsh search`, `fsh content get` or `fsh person list`")
    return Item(kind, rest.strip())


def _ids(conn: sqlite3.Connection, sql: str, *args: Any) -> list[Any]:
    return [r[0] for r in conn.execute(sql, args)]


def _family(conn: sqlite3.Connection, pid: str) -> list[str]:
    from fsh.core.persons import resolve_id
    return _ids(conn, "WITH RECURSIVE f(id) AS (SELECT ? UNION SELECT p.id FROM persons p JOIN f ON p.merged_into = f.id) SELECT f.id FROM f JOIN persons USING (id) ORDER BY f.id", resolve_id(conn, pid))


def _with_copies(conn: sqlite3.Connection, contents: Iterable[str]) -> list[str]:
    """And the same text under other addresses."""
    return _ids(conn, f"WITH RECURSIVE f(id) AS (SELECT value FROM json_each(?) UNION SELECT c.id FROM contents c JOIN f ON c.duplicate_of = f.id UNION SELECT c.duplicate_of FROM contents c JOIN f ON c.id = f.id WHERE c.duplicate_of IS NOT NULL) "
                "SELECT f.id FROM f JOIN contents USING (id) ORDER BY f.id", dumps(list(contents)))


def reach(conn: sqlite3.Connection, it: Item) -> Reach:
    if it.kind == "content":
        contents = _with_copies(conn, [it.id])
        if not contents:
            raise CliError("NOT_FOUND", f"content {it.id} not found")
        urls = _ids(conn, f"SELECT url FROM contents WHERE id {AMONG} AND url IS NOT NULL", dumps(contents))
        return Reach([], contents, [], [], [], [], [], [*(f"content {c}" for c in contents), *(k for u in urls for k in _page_keys(u) if k.startswith("page "))])
    people = _family(conn, it.id)
    if not people:
        raise CliError("NOT_FOUND", f"person {it.id} not found")
    from fsh.core import persons
    who, folk = persons._Known(conn).person(people[0]), dumps(people)
    assert who is not None
    sources = _ids(conn, f"SELECT id FROM sources WHERE person_id {AMONG} UNION SELECT source_id FROM person_appearances WHERE person_id {AMONG} AND source_id IS NOT NULL AND content_id IS NULL AND role = 'owner' AND match_status = 'confirmed' ORDER BY 1", folk, folk)
    theirs = _ids(conn, f"SELECT id FROM contents WHERE person_id {AMONG} OR source_id {AMONG} UNION SELECT content_id FROM person_appearances WHERE person_id {AMONG} AND content_id IS NOT NULL "
                  "AND role IN ('owner', 'author', 'co_author') AND match_status = 'confirmed'", folk, dumps(sources), folk)
    shared = _ids(conn, f"SELECT DISTINCT content_id FROM person_appearances WHERE content_id {AMONG} AND person_id NOT {AMONG} AND role IN ('owner', 'author', 'co_author') AND match_status = 'confirmed' ORDER BY 1", dumps(theirs), folk)
    contents = _with_copies(conn, set(theirs) - set(shared))
    accounts = [a for a in who.accounts if a.platform]
    parts = set(_ids(conn, f"SELECT id FROM content_segments WHERE person_id {AMONG} AND content_id NOT {AMONG}", folk, dumps(contents)))
    for a in accounts:
        if a.handle:
            parts |= {r["id"] for r in conn.execute(f"SELECT s.id, s.author_handle FROM content_segments s JOIN contents c ON c.id = s.content_id WHERE c.platform {AMONG} AND s.author_handle IS NOT NULL AND s.content_id NOT {AMONG} "
                                                    "AND LOWER(s.author_handle) LIKE '%' || ?", (dumps(evidence.platform_names(a.platform)), dumps(contents), a.handle)) if evidence.handle_of(r["author_handle"]) == a.handle}
    urls = _ids(conn, f"SELECT url FROM contents WHERE id {AMONG} AND url IS NOT NULL UNION SELECT url FROM sources WHERE id {AMONG} AND url IS NOT NULL UNION SELECT url FROM person_links WHERE person_id {AMONG} AND match_status = 'confirmed' "
                f"UNION SELECT homepage FROM persons WHERE id {AMONG} AND homepage IS NOT NULL", dumps(contents), dumps(sources), folk, folk)
    marks = [*(f"person {p}" for p in people), *(f"content {c}" for c in contents), *(f"source {s}" for s in sources), *(k for u in urls for k in _page_keys(u)), *(k for a in accounts for k in _account_keys(a)),
             *(f"{kind} {i}" for kind, ids in who.registry.items() for i in sorted(ids)), *(k for n in who.names for k in _name_keys(n))]
    return Reach(people, contents, sources, sorted(parts), shared, accounts, list(who.names), list(dict.fromkeys(marks)))


# --- words -----------------------------------------------------------------------------------------------------------------

_WORD = re.compile(r"[^\W_]+")


def _plain(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c)).casefold()


def _words(text: str) -> set[str]:
    return set(_WORD.findall(_plain(text)))


def _strings(value: Any, names: bool) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for k, v in value.items():
            if names:
                yield k
            yield from _strings(v, names)
    elif isinstance(value, list):
        for v in value:
            yield from _strings(v, names)


def _text(column: str, value: Any, names: bool = True) -> str:
    """The words of one value; of JSON without its escapes, and without the names of its fields if `names` is off."""
    if not isinstance(value, str):
        return ""
    if column.endswith("_json") or column == "external_ids":
        try:
            return "\n".join(_strings(json.loads(value), names))
        except ValueError:
            pass
    return value


class Cleaner:
    """Takes words and names out of what agents have written. `words` are those of the item that no other text has. `ids` stand only for the item: an entry
    of a list or an object that names one goes as a whole."""

    def __init__(self, words: set[str], ids: Iterable[str], phrases: Iterable[str], terms: Mapping[str, str]) -> None:
        self.words, self.ids, self.terms = words, frozenset(ids), dict(terms)
        known = sorted({p for p in (*self.ids, *phrases) if len(p) >= 4}, key=len, reverse=True)
        self._phrase = re.compile(r"(?<![^\W_])(?:https?://(?:www\.)?)?@?(?:" + "|".join(map(re.escape, known)) + r")(?![^\W_]|/\w)", re.I) if known else None

    def text(self, text: str) -> str:
        if text in self.terms:
            return self.terms[text]
        if self._phrase:
            text = self._phrase.sub("…", text)
        if self.words.isdisjoint(_words(text)):
            return text
        return re.sub(r"[^\W_]+(?:[\u0300-\u036f]+[^\W_]*)*", lambda m: m[0] if self.words.isdisjoint(_words(m[0])) else "…", text)

    def value(self, value: Any) -> Any:
        if isinstance(value, str):
            return self.text(value)
        if isinstance(value, list):
            return [self.value(v) for v in value if not self._names(v)]
        if isinstance(value, dict):
            return {} if self._names(value) else {self.text(k): self.value(v) for k, v in value.items()}
        return value

    def _names(self, value: Any) -> bool:
        return isinstance(value, dict) and any(isinstance(v, str) and v in self.ids for v in value.values())

    def column(self, name: str, value: Any) -> Any:
        if not isinstance(value, str) or not value:
            return value
        if name.endswith("_json"):
            old = json.loads(value)
            new = self.value(old)
            return value if new == old else dumps(new)
        return self.text(value)


def _own_words(conn: sqlite3.Connection, r: Reach) -> set[str]:
    """The words of the rows that go."""
    found: set[str] = set()
    about = [("contents", "id", r.contents), ("content_segments", "content_id", r.contents), ("content_segments", "id", r.segments), ("segment_translations", "content_id", r.contents), ("mentions", "content_id", r.contents),
             ("sources", "id", r.sources), ("persons", "id", r.people), *((t, "person_id", r.people) for t in ("person_links", "person_aliases", "person_names", "mentions"))]
    for table, key, ids in about:
        columns = [c for c, how in _columns(conn, table).items() if how in ("kept", "free", "row")]
        for row in conn.execute(f"SELECT {', '.join(columns)} FROM {table} WHERE {key} {AMONG}", (dumps(ids),)):
            for c in columns:
                found |= _words(_text(c, row[c], names=False))
    return found


def _words_of_others(conn: sqlite3.Connection, words: set[str]) -> set[str]:
    """Those of the words that something else has, too: a text, a person, a source, the first vocabulary, or fsh itself. Asked after the rows of the item are gone."""
    left = {w for w in words if len(w) < 3 or w.isdigit() or w in STOPWORDS}
    left |= words & _words(" ".join(GRAMMAR_KEYWORDS)) | words & _words("\n".join(_ids(conn, "SELECT sql FROM sqlite_master WHERE sql IS NOT NULL")))
    left |= {w for w in words - left if conn.execute("SELECT 1 FROM segments_fts WHERE segments_fts MATCH ? LIMIT 1", (f'"{w}"',)).fetchone()}
    for table in _tables(conn):
        columns = [c for c, how in _columns(conn, table).items() if how == "kept" and not (table, c) in (("content_segments", "text"), ("card_citations", "quote"))]
        if columns:
            for row in conn.execute(f"SELECT {', '.join(columns)} FROM {table}"):
                left |= words & _words("\n".join(_text(c, row[c]) for c in columns if row[c]))
    for row in conn.execute(f"SELECT term, label, aliases_json, definition FROM vocabulary WHERE {FIRST_TERMS}"):
        left |= words & _words(" ".join(filter(None, row)))
    return left


# --- the transaction ---------------------------------------------------------------------------------------------------------

def _delete(conn: sqlite3.Connection, table: str, where: str, *args: Any) -> int:
    return conn.execute(f"DELETE FROM {table} WHERE {where}", args).rowcount


def suspend(conn: sqlite3.Connection, card_id: int, why: str, now: str) -> bool:
    """A card without a quote that counts is not found any more (CNF-R4). Part of the caller's transaction."""
    if conn.execute("UPDATE knowledge_cards SET status = 'retired', updated_at = ? WHERE id = ? AND status = 'active'", (now, card_id)).rowcount == 0:
        return False
    conn.execute("INSERT INTO card_suspensions (card_id, why, suspended_at) VALUES (?, ?, ?)", (card_id, why, now))
    return True


def _files(conn: sqlite3.Connection, r: Reach) -> list[str]:
    """The files that only the item has. Two people can have the same picture."""
    out = _ids(conn, f"SELECT raw_path FROM contents WHERE id {AMONG} AND raw_path IS NOT NULL AND raw_path NOT IN (SELECT raw_path FROM contents WHERE id NOT {AMONG} AND raw_path IS NOT NULL)", *[dumps(r.contents)] * 2)
    pictures = _ids(conn, f"SELECT path FROM person_images WHERE person_id {AMONG} UNION SELECT avatar_path FROM persons WHERE id {AMONG} AND avatar_path IS NOT NULL UNION SELECT avatar_path FROM sources WHERE id {AMONG} AND avatar_path IS NOT NULL",
                    dumps(r.people), dumps(r.people), dumps(r.sources))
    used = set(_ids(conn, f"SELECT path FROM person_images WHERE person_id NOT {AMONG} UNION SELECT avatar_path FROM persons WHERE id NOT {AMONG} UNION SELECT avatar_path FROM sources WHERE id NOT {AMONG}",
                    dumps(r.people), dumps(r.people), dumps(r.sources)))
    return [*out, *(p for p in pictures if p not in used), *(_record_file(c) for c in r.contents if ":" in c)]


def _record_file(content_id: str) -> str:
    """Where `platform.write_record` puts the record of a content."""
    platform, _, native = content_id.partition(":")
    return f"data/records/{platform}/{''.join(c if c.isalnum() or c in '-_.' else '_' for c in native)[:120]}.json"


class _Rows(NamedTuple):
    """The ids of the item, as SQL reads them."""
    contents: str
    people: str
    sources: str
    parts: str


def _quotes(conn: sqlite3.Connection, at: _Rows, took: Counter[str], now: str) -> tuple[list[int], list[int]]:
    """The quotes go. A card that loses its last one is suspended, and its text, which an agent has made of that quote, goes too. Answers the cards that had such a quote, and those that are empty now."""
    theirs = f"content_id {AMONG} OR person_id {AMONG} OR EXISTS (SELECT 1 FROM content_segments s WHERE s.id {AMONG} AND s.content_id = card_citations.content_id AND s.seq = card_citations.segment_seq)"
    args = (at.contents, at.people, at.parts)
    touched = _ids(conn, f"SELECT DISTINCT card_id FROM card_citations WHERE {theirs} ORDER BY card_id", *args)
    decisions = _ids(conn, f"SELECT d.id FROM dedup_decisions d WHERE json_extract(new_card_json, '$.citation.content_id') {AMONG} OR json_extract(new_card_json, '$.citation.speaker.person_id') {AMONG} OR EXISTS (SELECT 1 FROM content_segments s "
                     f"WHERE s.id {AMONG} AND s.content_id = json_extract(d.new_card_json, '$.citation.content_id') AND s.seq = json_extract(d.new_card_json, '$.citation.segment_seq'))", *args)
    _delete(conn, "quote_states", f"citation_id IN (SELECT id FROM card_citations WHERE {theirs})", *args)
    took["quotes"] = _delete(conn, "card_citations", theirs, *args)
    without = lambda which: _ids(conn, f"SELECT id FROM knowledge_cards k WHERE id {AMONG} AND NOT EXISTS (SELECT 1 FROM card_citations c WHERE c.card_id = k.id{which})", dumps(touched))
    took["cards suspended"] = sum(suspend(conn, c, "its last quote was forgotten", now) for c in without(" AND c.withdrawn_at IS NULL"))
    empty = without("")
    took["cards that keep other quotes"] = len(set(touched) - set(empty))
    blank = _ids(conn, "WITH RECURSIVE f(id) AS (SELECT value FROM json_each(?) UNION SELECT k.id FROM knowledge_cards k JOIN f ON k.merged_into = f.id) SELECT id FROM f", dumps(empty))
    cards = dumps(blank)
    conn.execute(f"UPDATE knowledge_cards SET {', '.join(f'{c} = ?' for c in CARD_TEXT)} WHERE id {AMONG}", (*CARD_TEXT.values(), cards))
    _delete(conn, "card_history", f"card_id {AMONG}", cards)
    conn.execute(f"UPDATE card_links SET rationale = ? WHERE from_card {AMONG} OR to_card {AMONG}", (GONE, cards, cards))
    conn.execute(f"UPDATE contradiction_moves SET reason = ?1, when_a = IIF(when_a IS NULL, NULL, ?1), when_b = IIF(when_b IS NULL, NULL, ?1) WHERE contradiction_id IN (SELECT id FROM contradictions WHERE card_a {AMONG.replace('?', '?2')} OR card_b {AMONG.replace('?', '?2')})", (GONE, cards))
    conn.execute(f"UPDATE dedup_decisions SET new_card_json = '{{}}', rationale = ?, review_note = NULL, fingerprint = 'forgotten:' || id WHERE id {AMONG} OR result_card {AMONG}", (GONE, dumps(decisions), cards))
    return touched, blank


def _who(conn: sqlite3.Connection, at: _Rows, took: Counter[str]) -> None:
    """Who was meant. A question and its decision go with the last text that asks it, and with the person whom they are about."""
    keys = dumps(_ids(conn, f"SELECT DISTINCT k.key FROM mention_keys k JOIN mentions m ON m.id = k.mention_id WHERE m.content_id {AMONG} OR m.person_id {AMONG}", at.contents, at.people))
    mentions = dumps(_ids(conn, f"SELECT id FROM mentions WHERE content_id {AMONG} OR person_id {AMONG}", at.contents, at.people))
    _delete(conn, "mention_keys", f"mention_id {AMONG}", mentions)
    took["mentions"] = _delete(conn, "mentions", f"id {AMONG}", mentions)
    appearances = dumps(_ids(conn, f"SELECT id FROM person_appearances WHERE person_id {AMONG} OR content_id {AMONG} OR content_id IS NULL AND source_id {AMONG}", at.people, at.contents, at.sources))
    links = dumps(_ids(conn, f"SELECT id FROM person_links WHERE person_id {AMONG}", at.people))
    asked = "EXISTS (SELECT 1 FROM person_review_keys k JOIN mention_keys m ON m.key = k.key WHERE k.review_id = person_reviews.id)"
    reviews = dumps(_ids(conn, f"SELECT id FROM person_reviews WHERE kind = 'appearance' AND CAST(subject AS INTEGER) {AMONG} OR kind = 'link' AND CAST(subject AS INTEGER) {AMONG} OR kind = 'mention' AND NOT {asked} "
                               f"AND id IN (SELECT review_id FROM person_review_keys WHERE key {AMONG}) OR id IN (SELECT review_id FROM person_decisions WHERE person_id {AMONG} AND answer IN ('same', 'new'))", appearances, links, keys, at.people))
    from fsh.core.persons import _together
    for rid in _ids(conn, f"SELECT DISTINCT review_id FROM person_review_keys WHERE key {AMONG} AND review_id NOT {AMONG}", keys, reviews):  # another text still asks it, without what this one said
        said: dict[str, Any] = {}
        for one in _ids(conn, "SELECT said_json FROM mentions WHERE id IN (SELECT m.mention_id FROM person_review_keys k JOIN mention_keys m ON m.key = k.key WHERE k.review_id = ?) ORDER BY id", rid):
            said = _together(said, loads(one, {})) if said else loads(one, {})
        if said:
            conn.execute("UPDATE person_reviews SET said_json = ? WHERE id = ?", (dumps(said), rid))
    _delete(conn, "person_decisions", f"review_id {AMONG} OR person_id {AMONG}", reviews, at.people)
    _delete(conn, "person_review_keys", f"review_id {AMONG}", reviews)
    took["questions about who is meant"] = _delete(conn, "person_reviews", f"id {AMONG}", reviews)
    _delete(conn, "person_appearances", f"id {AMONG}", appearances)
    took["links and accounts"] = _delete(conn, "person_links", f"id {AMONG}", links) + _delete(conn, "person_aliases", f"person_id {AMONG}", at.people)


def _texts(conn: sqlite3.Connection, r: Reach, at: _Rows, took: Counter[str], urls: list[str]) -> None:
    conn.execute(f"DELETE FROM segment_translations WHERE EXISTS (SELECT 1 FROM content_segments s WHERE s.id {AMONG} AND s.content_id = segment_translations.content_id AND s.seq = segment_translations.seq)", (at.parts,))
    for t in ("page_accounts", "segment_translations", "content_segments"):
        _delete(conn, t, f"content_id {AMONG}", at.contents)
    took["parts in the texts of others"] = conn.execute(f"UPDATE content_segments SET text = ?, locator_json = '{{}}', author_handle = NULL, speaker_hint = NULL, person_id = NULL WHERE id {AMONG}", (GONE, at.parts)).rowcount
    conn.execute(f"UPDATE contents SET content_hash = NULL WHERE id IN (SELECT content_id FROM content_segments WHERE id {AMONG})", (at.parts,))
    for column in ("parent_content_id", "duplicate_of"):
        conn.execute(f"UPDATE contents SET {column} = NULL WHERE {column} {AMONG}", (at.contents,))
    if "legacy_contents" in _tables(conn):
        old = dumps(_ids(conn, f"SELECT old_id FROM legacy_id_map WHERE new_id {AMONG} UNION SELECT id FROM legacy_contents WHERE url {AMONG}", dumps([*r.contents, *r.people, *r.sources]), dumps(urls)))
        for t, c in (("legacy_hypotheses", "content_id"), ("legacy_hypotheses", "user_id"), ("legacy_contents", "id"), ("legacy_contents", "user_id"), ("legacy_skills", "user_id"), ("legacy_users", "id"), ("legacy_id_map", "old_id")):
            _delete(conn, t, f"{c} {AMONG}", old)
    took["texts"] = _delete(conn, "contents", f"id {AMONG}", at.contents)


def _person(conn: sqlite3.Connection, at: _Rows, took: Counter[str]) -> None:
    took["rulebooks"] = _delete(conn, "person_skills", f"person_id {AMONG}", at.people)
    took["pictures"] = _delete(conn, "person_images", f"person_id {AMONG}", at.people)
    conn.execute(f"UPDATE quote_states SET person_id = NULL WHERE person_id {AMONG}", (at.people,))
    for t in ("person_names", "name_words", "person_calls"):
        _delete(conn, t, f"person_id {AMONG}", at.people)
    _delete(conn, "person_merge_rows", f"merge_id IN (SELECT id FROM person_merges WHERE src {AMONG} OR dst {AMONG})", at.people, at.people)
    _delete(conn, "person_merges", f"src {AMONG} OR dst {AMONG}", at.people, at.people)
    conn.execute(f"UPDATE contents SET person_id = NULL, author_handle = NULL, author_platform_user_id = NULL WHERE person_id {AMONG}", (at.people,))
    # A source with a text that others have written stays, without anything about its owner but its id.
    used = dumps(_ids(conn, f"SELECT source_id FROM contents WHERE source_id {AMONG} UNION SELECT source_id FROM person_appearances WHERE source_id {AMONG} UNION SELECT source_id FROM person_links WHERE source_id {AMONG}", *[at.sources] * 3))
    conn.execute(f"UPDATE sources SET person_id = NULL, title = ?, url = NULL, notes = NULL, crawl_cursor = NULL, avatar_url = NULL, avatar_path = NULL, avatar_sha256 = NULL, status = 'gone' WHERE id {AMONG}", (GONE, used))
    took["sources"] = _delete(conn, "sources", f"id {AMONG} AND id NOT {AMONG}", at.sources, used)
    took["people"] = _delete(conn, "persons", f"id {AMONG}", at.people)


def _phrases(conn: sqlite3.Connection, r: Reach, at: _Rows, urls: list[str]) -> list[str]:
    """What stands only for the item: titles, addresses, names of two words, accounts. A short handle may be a word of the language, so it counts only with its `@`."""
    titles = _ids(conn, f"SELECT title FROM contents WHERE id {AMONG} AND LENGTH(title) >= 12 AND INSTR(title, ' ') UNION SELECT title FROM sources WHERE id {AMONG} AND LENGTH(title) >= 8", at.contents, at.sources)
    return [*titles, *(evidence.page_key(u) for u in urls), *(n for n in r.names if " " in n.strip()), *(i for c in r.contents if len(i := c.split(":", 1)[-1]) >= 8), *(a.account_id for a in r.accounts if len(a.account_id) >= 6),
            *(a.handle if len(a.handle) >= 8 or not a.handle.isalpha() else f"@{a.handle}" for a in r.accounts if a.handle)]


def _take_out(conn: sqlite3.Connection, r: Reach, now: str) -> tuple[dict[str, int], dict[str, Any]]:
    """Every row of the item goes, then its words where agents have used them. Part of the caller's transaction."""
    conn.execute("PRAGMA defer_foreign_keys = ON")
    took: Counter[str] = Counter()
    at = _Rows(dumps(r.contents), dumps(r.people), dumps(r.sources), dumps(r.segments))
    words = _own_words(conn, r)
    urls = _ids(conn, f"SELECT url FROM contents WHERE id {AMONG} AND url IS NOT NULL UNION SELECT url FROM sources WHERE id {AMONG} AND url IS NOT NULL UNION SELECT url FROM person_links WHERE person_id {AMONG}", at.contents, at.sources, at.people)
    phrases = _phrases(conn, r, at, urls)
    segments = _ids(conn, f"SELECT id FROM content_segments WHERE content_id {AMONG}", at.contents)
    touched, blank = _quotes(conn, at, took, now)
    _who(conn, at, took)
    _texts(conn, r, at, took, urls)
    if r.people:
        _person(conn, at, took)

    alone = words - _words_of_others(conn, words)
    terms = {t["term"]: f"forgotten_{t['rowid']}" for t in conn.execute(f"SELECT rowid, term FROM vocabulary WHERE NOT {FIRST_TERMS}") if not alone.isdisjoint(_words(t["term"]))}
    clean = Cleaner(alone, (*r.contents, *r.people, *r.sources), phrases, terms)
    changed = _sweep(conn, clean)
    took["other rows that lost words"] = sum(len(v) for v in changed.values())

    # Vectors are made of words, too, and a helper process loads all of them again when the log says nothing about the ones it knows.
    for kind, refs in (("segment", [*segments, *r.segments]), ("card", [*blank, *touched, *(k[0] for k in changed.get("knowledge_cards", []))]), ("person", [*r.people, *(k[0] for k in changed.get("persons", []))]),
                       ("skill", [k[0] for k in changed.get("person_skills", [])])):
        _delete(conn, "embeddings", f"kind = ? AND ref {AMONG}", kind, dumps([str(x) for x in refs]))
    _delete(conn, "embeddings", "kind = 'skill' AND CAST(ref AS INTEGER) NOT IN (SELECT id FROM person_skills)")
    _delete(conn, "vector_log", "1")
    conn.execute("INSERT INTO vector_log (mark) VALUES (random())")
    conn.execute(f"UPDATE knowledge_cards SET id = id WHERE id {AMONG}", (dumps(touched),))  # the word index of a card holds its quotes
    return {k: v for k, v in took.items() if v}, {"named_in": _named_by(conn, clean, r), "words": sorted((w for w in alone if len(w) > 4), key=lambda w: (-len(w), w))[:20]}


def _sweep(conn: sqlite3.Connection, clean: Cleaner) -> dict[str, list[tuple[Any, ...]]]:
    """Go through every table once. Answers the keys of the rows that have changed."""
    changed: dict[str, list[tuple[Any, ...]]] = {}
    for table in _tables(conn):
        how = _columns(conn, table)
        work = {c: h for c, h in how.items() if h in ("free", "row", "clear", "term", "fixed")}
        if not work or table in ("forgotten", "forget_salt", "forget_work", "vector_log"):
            continue
        keys = [c["name"] for c in sorted((c for c in conn.execute(f'PRAGMA table_info("{table}")') if c["pk"]), key=lambda c: c["pk"])]
        at = " AND ".join(f"{k} = ?" for k in keys)
        todo = []
        for row in conn.execute(f"SELECT {', '.join(dict.fromkeys((*keys, *work)))} FROM {table}"):
            new: dict[str, Any] = {}
            drop = False
            for c, h in work.items():
                v = row[c]
                if not isinstance(v, str) or not v:
                    continue
                if h == "fixed":
                    if v in clean.ids:
                        raise CliError("INTERNAL", f"{table}.{c} holds the id of what is to be forgotten, and nobody expected it there", "report this; nothing was changed")
                elif h == "term":
                    if v in clean.terms:
                        new[c] = clean.terms[v]
                elif (done := clean.column(c, v)) != v or v in clean.ids:
                    drop = drop or h == "row"
                    new[c] = None if h == "clear" else done
            if new or drop:
                todo.append((tuple(row[k] for k in keys), None if drop else new))
        for key, new_values in todo:
            if new_values is None:
                conn.execute(f"DELETE FROM {table} WHERE {at}", key)
            else:
                conn.execute(f"UPDATE {table} SET {', '.join(f'{c} = ?' for c in new_values)} WHERE {at}", (*new_values.values(), *key))
        if todo:
            changed[table] = [k for k, _ in todo]
    if "leases" in changed or "explore_queue" in changed:
        conn.execute("DELETE FROM leases WHERE kind = 'queue' AND CAST(ref AS INTEGER) NOT IN (SELECT id FROM explore_queue)")
    return changed


def _named_by(conn: sqlite3.Connection, clean: Cleaner, r: Reach) -> list[str]:
    """The texts of others that name the person or link to the item: fsh does not change what others have written."""
    found = {*r.shared, *_ids(conn, f"SELECT id FROM contents WHERE source_id {AMONG}", dumps(r.sources))}
    for name in r.names:
        if words := [w for w in _WORD.findall(name) if w]:
            q = '"' + " ".join(words) + '"'
            found |= set(_ids(conn, "SELECT DISTINCT s.content_id FROM segments_fts f JOIN content_segments s ON s.id = f.rowid WHERE segments_fts MATCH ? LIMIT 500", q))
    if clean._phrase:
        for c in conn.execute("SELECT id, title, description, author_handle, links_json, mentions_json, extra_json FROM contents"):
            if clean._phrase.search("\n".join(filter(None, c[1:]))):
                found.add(c["id"])
    return sorted(found)


# --- the file --------------------------------------------------------------------------------------------------------------

def _delete_files(paths: Iterable[str]) -> int:
    n = 0
    for p in paths:
        f = config.resolve_path(p)
        if f.is_relative_to(config.data_dir()) and f.is_file():
            f.unlink()
            n += 1
    return n


def _build_indexes(conn: sqlite3.Connection) -> None:
    for t in _ids(conn, "SELECT name FROM sqlite_master WHERE type = 'table' AND sql LIKE 'CREATE VIRTUAL TABLE%fts5%'"):
        conn.execute(f"INSERT INTO {t}({t}) VALUES ('rebuild')")


def write_anew(conn: sqlite3.Connection) -> None:
    """The file without what was deleted: SQLite writes it again from the rows that are there, and the log is emptied."""
    try:
        conn.execute("VACUUM")
    except sqlite3.OperationalError as e:
        raise _unfinished(str(e)) from e
    _empty_log(conn)


def _empty_log(conn: sqlite3.Connection) -> None:
    try:
        busy = conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0]
    except sqlite3.OperationalError as e:
        raise _unfinished(str(e)) from e
    if busy:
        raise _unfinished("another process is reading the database")


def _unfinished(why: str) -> CliError:
    return CliError("CONFLICT", f"not finished: it is out of the tables, but its words may still be in the file ({why})",
                    "VACUUM needs free space of twice the database and a moment without another process; then type the same command again")


def _forms(needle: str) -> set[bytes]:
    return {f.encode("utf-8", "surrogatepass") for f in (needle, needle.lower(), needle.upper(), needle.capitalize(), json.dumps(needle)[1:-1])}


def found_in(path: Path, needles: Iterable[str]) -> set[str]:
    """Which of these stand in the bytes of a file."""
    if not path.is_file() or path.stat().st_size == 0:
        return set()
    with open(path, "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as m:
        return {n for n in needles if any(m.find(form) >= 0 for form in _forms(n))}


def _as_a_word(path: Path, needle: str) -> bool:
    """Does it stand there with no letter beside it? Values lie in the file without a gap, so the end of one and the start of the next can spell a word by chance."""
    if not needle.isalpha():
        return bool(found_in(path, [needle]))
    if not path.is_file() or path.stat().st_size == 0:
        return False
    with open(path, "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as m:
        for form in _forms(needle):
            i = m.find(form)
            while i >= 0:
                if not (m[max(i - 1, 0):i].isalpha() or m[i + len(form):i + len(form) + 1].isalpha()):
                    return True
                i = m.find(form, i + 1)
    return False


def database_files(conn: sqlite3.Connection) -> list[Path]:
    db = db_file(conn)
    return [db, db.with_name(db.name + "-wal"), db.with_name(db.name + "-shm"), db.with_name(db.name + "-journal")]


def _is_left(conn: sqlite3.Connection, needle: str) -> bool:
    """Is a word that the file holds one of the item? Not where fsh leaves things as they are: in the text of somebody else, as a part of a longer word, or in
    the comments of fsh's own tables. When no row holds it, it is a rest of what was deleted, unless two values spell it by chance."""
    low, alone = needle.lower(), re.compile(r"(?<![^\W_])" + re.escape(needle) + r"(?![^\W_])", re.I)
    there = conn.execute("SELECT 1 FROM sqlite_master WHERE INSTR(LOWER(sql), ?)", (low,)).fetchone() is not None
    for table in _tables(conn):
        for c, how in _columns(conn, table).items():
            for (value,) in conn.execute(f"SELECT {c} FROM {table} WHERE INSTR(LOWER({c}), ?)", (low,)):
                there = True
                if how != "kept" and isinstance(value, str) and alone.search(value):
                    return True
                if how == "kept":
                    return False
    return not there and any(_as_a_word(f, needle) for f in database_files(conn))


# --- the command -------------------------------------------------------------------------------------------------------------

def _must_have_marks(conn: sqlite3.Connection) -> None:
    if conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'forgotten'").fetchone() is None:
        raise CliError("CONFLICT", "this database has no migration 012 yet", "run `fsh migrate`")


def _own_key(it: Item) -> str:
    return f"{it.kind} {it.id}"


def begun(conn: sqlite3.Connection, it: Item) -> bool | None:
    """None: never forgotten; False: interrupted; True: done."""
    _must_have_marks(conn)
    mark = _marks(conn, [_own_key(it)])[_own_key(it)]
    r = conn.execute("SELECT done FROM forgotten WHERE mark = ?", (mark,)).fetchone()
    return None if r is None else bool(r[0])


def _wait_for_the_others(conn: sqlite3.Connection) -> None:
    try:
        with transaction(conn):
            pass
    except sqlite3.OperationalError as e:
        raise CliError("CONFLICT", f"another process is writing ({e}): nothing was changed", "type the same command again when it has ended") from e


def look(conn: sqlite3.Connection, it: Item) -> dict[str, Any]:
    """What would go, for the question. Changes nothing."""
    _must_have_marks(conn)
    r = reach(conn, it)
    contents, people = dumps(r.contents), dumps(r.people)
    quotes = f"FROM card_citations c WHERE c.content_id {AMONG} OR c.person_id {AMONG}"
    return {"people": r.people, "texts": r.contents, "sources": r.sources, "accounts": [f"{a.platform} {a.handle or a.account_id}" for a in r.accounts], "parts_in_texts_of_others": len(r.segments),
            "quotes": conn.execute(f"SELECT COUNT(*) {quotes}", (contents, people)).fetchone()[0],
            "cards_without_a_quote_then": conn.execute(f"SELECT COUNT(*) FROM knowledge_cards k WHERE k.status = 'active' AND id IN (SELECT card_id {quotes}) AND NOT EXISTS "
                                                       f"(SELECT 1 FROM card_citations o WHERE o.card_id = k.id AND o.content_id NOT {AMONG} AND (o.person_id IS NULL OR o.person_id NOT {AMONG}))", (contents, people, contents, people)).fetchone()[0],
            "files": len([f for f in _files(conn, r) if config.resolve_path(f).is_file()]), "written_with_others": r.shared, "titles": _ids(conn, f"SELECT title FROM contents WHERE id {AMONG} AND title IS NOT NULL ORDER BY id LIMIT 10", contents)}


def forget(conn: sqlite3.Connection, it: Item, at: Callable[[str], None] = lambda step: None) -> dict[str, Any]:
    """Forget it, or finish what was interrupted. `at` hears of each step: the tests stop there."""
    state = begun(conn, it)
    if state:
        raise CliError("GONE", f"{it.kind}:{it.id} was forgotten before", "nothing is left to do")
    now = utc_now()
    own = _marks(conn, [_own_key(it)])[_own_key(it)]
    if state is None:
        _wait_for_the_others(conn)
        with transaction(conn):
            r = reach(conn, it)
            files = _files(conn, r)
            took, rest = _take_out(conn, r, now)
            conn.executemany("INSERT OR IGNORE INTO forgotten (mark, kind, at) VALUES (?, ?, ?)", [(m, it.kind, now) for m in _marks(conn, [_own_key(it), *r.marks]).values()])
            needles = [i for i in (*r.contents, *r.people, *r.sources, *(n for n in r.names if len(n) > 4), *rest["words"]) if len(i) > 4]
            work = {"files": files, "needles": needles, "named_in": rest["named_in"], "took": took}
            conn.execute("INSERT INTO forget_work (mark, work_json) VALUES (?, ?)", (own, dumps(dumps(work).encode().hex())))
            at("before the commit")
        at("out of the tables")
    row = conn.execute("SELECT work_json FROM forget_work WHERE mark = ?", (own,)).fetchone()
    # In hexadecimal, so that the words are not in the file as words while it is searched. Without a note only the last steps were left.
    work = json.loads(bytes.fromhex(loads(row[0]))) if row else {"files": [], "needles": [it.id], "named_in": [], "took": {}}
    deleted = _delete_files(work["files"])
    at("files deleted")
    with transaction(conn):
        _build_indexes(conn)
    at("indexes built")
    write_anew(conn)
    at("written anew")
    left = {n for f in database_files(conn) for n in found_in(f, work["needles"])}
    if stays := [n for n in left if _is_left(conn, n)]:
        raise _unfinished(f"{len(stays)} of {len(work['needles'])} words are still there")
    conn.execute("PRAGMA secure_delete = ON")  # the note itself leaves only zeros
    with transaction(conn):
        conn.execute("DELETE FROM forget_work WHERE mark = ?", (own,))
    _empty_log(conn)
    at("note deleted")
    with transaction(conn):
        conn.execute("UPDATE forgotten SET done = 1 WHERE mark = ? OR NOT EXISTS (SELECT 1 FROM forget_work)", (own,))
    beside = [f for f in backups(conn) if f not in database_files(conn)]
    return {"forgotten": f"{it.kind}:{it.id}", "took": work["took"], "files_deleted": deleted, "left_in_texts_of_others": work["named_in"], "backups_that_still_hold_it": holding(beside, work["needles"]),
            "files_that_still_hold_it": holding(notes(db_file(conn).parent), work["needles"])}


def backups(conn: sqlite3.Connection) -> list[Path]:
    """Copies of the database that fsh has made, and other databases beside it. A copy elsewhere is not found. In the folder that dth, hph and fsh share only those
    of fsh: nobody looks into the files of the others."""
    db, home = db_file(conn), config.data_dir()
    mine = "fsh[.-]*" if db.name == config.SHARED_DB else "*"
    found = {p for p in (db.parent / "backups").rglob(mine) if p.is_file()} | set(db.parent.glob("fsh.db*" if mine != "*" else "*.db*"))
    return sorted(found | {p for p in (home / "backups").rglob("*") if p.is_file()} | set(home.glob("*.db*")))


def notes(beside: Path) -> list[Path]:
    """What readers and agents have written, in the home folder or beside the database. Pictures, sound and models hold no words that can be searched."""
    found = [p for home in {beside, config.data_dir()} for d in ("raw", "records", "transcripts", "papers", "inbox", "work", "evals") if (home / d).is_dir() for p in (home / d).rglob("*") if p.is_file()]
    return sorted(p for p in found if p.suffix not in (".png", ".jpg", ".webp", ".gif", ".mp3", ".m4a", ".wav"))


def holding(files: Iterable[Path], needles: list[str]) -> list[str]:
    return [str(f) for f in files if found_in(f, needles)]
