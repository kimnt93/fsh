"""Sources, contents and segments: add_content(), get_content(), view, chunks, status changes, search.

Write semantics follow specs/01-database.md §3.1. Contents, segments and citations are never deleted.
"""

from __future__ import annotations

import json
from collections import Counter
from typing import Any, Callable

from fsh.core import fts, outside, runs, shown
from fsh.core.db import Connection, Row, dumps, loads, savepoint, snippet, transaction
from fsh.core.ids import utc_now
from fsh.core.normalize import clean_text, hash_text
from fsh.core.output import CliError
from fsh.core.records import check_contiguous, schema_errors

DUPLICATE_MIN_CHARS = 500
IDENTITY_KEYS = ("comment_id", "message_id", "start_sec", "page", "para")
SOURCE_STATUSES = ("active", "paused", "blocked", "gone", "needs_review")


def _json_cols(row: dict[str, Any]) -> dict[str, Any]:
    for col in [c for c in row if c.endswith("_json")]:
        row[col[:-5]] = loads(row.pop(col), None)
    return row


# --- sources --------------------------------------------------------------------------------------------

def upsert_source(conn: Connection, src: dict[str, Any]) -> dict[str, Any]:
    """Insert a source; update title/url (and status/notes when given) if it exists. An owner is named only with proof, else that waits in the review list."""
    from fsh.core import forget
    forget.refuse(conn, forget.source_keys(src))
    if not src.get("person_id"):
        return _upsert_source(conn, src)
    from fsh.core import persons
    with savepoint(conn, "source"):
        done = _upsert_source(conn, {k: v for k, v in src.items() if k != "person_id"})
        return {**done, **persons.own(conn, src["person_id"], done["id"])}


def _upsert_source(conn: Connection, src: dict[str, Any]) -> dict[str, Any]:
    sid = src.get("id")
    if not sid or ":" not in sid:
        raise CliError("VALIDATION_ERROR", "source needs an id like '<platform>:<kind>:<native>'",
                       details=[{"path": "/id", "problem": "missing or malformed"}])
    status = src.get("status")
    sid = shown.stored(conn, sid)
    if status is not None and status not in SOURCE_STATUSES:
        raise CliError("VALIDATION_ERROR", f"source status must be one of {', '.join(SOURCE_STATUSES)}")
    parts = sid.split(":")
    platform = src.get("platform") or parts[0]
    kind = src.get("kind") or (parts[1] if len(parts) > 2 else "site")
    existing = conn.execute("SELECT * FROM sources WHERE id = ?", (sid,)).fetchone()
    if existing is None:
        conn.execute(
            """INSERT INTO sources (id, platform, kind, url, title, requires_session, status, notes, avatar_url, avatar_path, avatar_sha256)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (sid, platform, kind, src.get("url"), src.get("title"),
             1 if src.get("requires_session") else 0, status or "active", src.get("notes"), src.get("avatar_url"), src.get("avatar_path"), src.get("avatar_sha256")),
        )
        return {"id": sid, "status": "created"}
    changes = {}
    for col in ("url", "title", "notes", "avatar_url", "avatar_path", "avatar_sha256"):
        if src.get(col) and src[col] != existing[col]:
            changes[col] = src[col]
    if status and status != existing["status"]:
        changes["status"] = status
    if src.get("requires_session") is not None and int(bool(src["requires_session"])) != existing["requires_session"]:
        changes["requires_session"] = int(bool(src["requires_session"]))
    if changes:
        sets = ", ".join(f"{k} = ?" for k in changes)
        conn.execute(f"UPDATE sources SET {sets} WHERE id = ?", [*changes.values(), sid])
    return {"id": sid, "status": "updated" if changes else "unchanged"}


def get_source(conn: Connection, source_id: str) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM sources WHERE id = ?", (source_id,)).fetchone()
    if row is None:
        raise CliError("NOT_FOUND", f"source {source_id} not found")
    d = dict(row)
    d["contents"] = conn.execute("SELECT COUNT(*) FROM contents WHERE source_id = ?", (source_id,)).fetchone()[0]
    return d


def list_sources(conn: Connection, platform: str | None = None, person: str | None = None,
                 status: str | None = None, limit: int = 100, no_person: bool = False, search: str | None = None, kind: str | None = None, medium: str | None = None) -> list[dict[str, Any]]:
    from fsh.core import taxonomy
    sql, args = f"SELECT *, {taxonomy.DIMENSIONS['sources.medium']['column']} AS medium FROM sources WHERE 1=1", []
    d_fmt = taxonomy.DIMENSIONS["sources.medium"]
    for col, val, dim in (("platform", platform, None), (d_fmt["column"], medium, "sources.medium"), ("kind", kind, "sources.kind"), ("person_id", person, None), ("status", status, None)):
        if val:
            clause, a = taxonomy.clause(dim, col, val) if dim else (f"{col} = ?", [val])
            sql += f" AND {clause}"
            args += a
    if no_person:
        sql += " AND person_id IS NULL"
    if search:
        sql += " AND (id LIKE ? OR title LIKE ? OR url LIKE ?)"
        args += [f"%{search}%"] * 3
    sql += " ORDER BY id LIMIT ?"
    args.append(limit)
    return [dict(r) for r in conn.execute(sql, args)]


def set_source_cursor(conn: Connection, source_id: str, cursor: str | None) -> dict[str, Any]:
    source_id = shown.stored(conn, source_id)
    if conn.execute("SELECT 1 FROM sources WHERE id = ?", (source_id,)).fetchone() is None:
        raise CliError("NOT_FOUND", f"source {source_id} not found")
    conn.execute("UPDATE sources SET crawl_cursor = ?, last_crawled_at = ? WHERE id = ?", (cursor, utc_now(), source_id))
    return {"id": source_id, "crawl_cursor": cursor}


# --- add_content ----------------------------------------------------------------------------------------

def locator_key(kind: str, locator: dict[str, Any]) -> str:
    """Identity key used to match re-fetched segments to stored ones. A paragraph is counted in its chapter, and in the whole text apart from the abstract."""
    for k in IDENTITY_KEYS:
        if k in locator and locator[k] is not None:
            return "|".join(f"{w}={locator[w]}" for w in ("of", "chapter", k) if locator.get(w) is not None)
    return "loc=" + json.dumps(locator, sort_keys=True, separators=(",", ":"))


def _content_hash(texts: list[str]) -> str | None:
    return hash_text("\n".join(texts)) if texts else None


# --- one text of a register and of a file ---------------------------------------------------------------
# A paper is read twice: its record with the abstract, and its whole text from a file, in any order and again. Both stand in one row, and the better word stays (PAP-R1):
# what a register or another source says of the text, then what the caller of `fsh read document` says, then what the file says of itself, then the last part of its
# address. Of two that are worth the same the newer one stays, so a correction by the register comes through. `extra.said_by` names the columns that no register has given;
# what is known of the file stands under `extra.whole_text` as soon as the numbers of a register stand beside it.

RANK = {"address": 1, "file": 2, "call": 3, "source": 4}
WHOLE, OF_WHOLE = "whole_text", "whole text"
SAID = ("title", "description", "author_handle", "author_platform_user_id", "published_at", "language", "duration_sec")
FIXED = ("source_id", "platform", "content_type", "url", "raw_path")  # what the text is and where it stands: as the register has it


def _from_file(method: str | None) -> bool:
    return (method or "").startswith("document:")


def _said_by(one: dict[str, Any]) -> dict[str, str]:
    """Who has given each column of this row or record that is not empty."""
    extra, alone = one["extra"], _only_file(one)
    given = (extra if alone else extra.get(WHOLE) or {}).get("said_by") or {}
    out = {c: given.get(c, "file" if alone else "source") for c in SAID if one[c] not in (None, "")}
    if alone and not given and one["title"] == str(extra.get("file")).rpartition(".")[0]:
        out["title"] = "address"  # until FSH-40 the name of the file on this computer took the place of a missing title
    return out


def _only_file(one: dict[str, Any]) -> bool:
    """Has nobody but its file said something of this text?"""
    return _from_file(one["fetch_method"]) and WHOLE not in one["extra"]


def joined(old: dict[str, Any], new: dict[str, Any]) -> dict[str, Any]:
    """What a stored text and a record of it make together, when one of the two is of a file (PAP-R1). Both hold SAID, FIXED, `fetch_method` and `extra`."""
    was, now, out = _said_by(old), _said_by(new), {}
    said = {}
    for c in SAID:
        first, second = (new, old) if RANK.get(now.get(c, ""), 0) >= RANK.get(was.get(c, ""), 0) else (old, new)
        out[c] = first[c]
        if who := (now if first is new else was).get(c):
            said[c] = who
    said = {c: who for c, who in said.items() if who != "source"}
    first, second = (old, new) if _from_file(new["fetch_method"]) and not _only_file(old) else (new, old)
    out |= {c: first[c] or second[c] for c in FIXED}
    how, other = first["fetch_method"], second["fetch_method"]
    out["fetch_method"] = other if how in (None, "list-catalog") or _from_file(how) and _from_file(other) and first is old else how
    if _only_file(new) and _only_file(old):
        return {**out, "extra": {**new["extra"], "said_by": said}}
    file = {**new["extra"], "url": new["url"]} if _only_file(new) else old["extra"].get(WHOLE) or {**old["extra"], "url": old["url"]}
    return {**out, "extra": {**{k: v for k, v in first["extra"].items() if k != WHOLE}, WHOLE: {**{k: v for k, v in file.items() if v is not None}, "said_by": said}}}


def _counted_apart(segments: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The first paragraph of a file is another one than the first of the abstract, whichever was there before (PAP-R4)."""
    return [{**s, "locator": {**s["locator"], "of": OF_WHOLE}} if "para" in s["locator"] else s for s in segments]


def add_content(conn: Connection, record: dict[str, Any], run_id: int, beside: Callable[[str], object] | None = None, by_hand: bool = False) -> dict[str, Any]:
    """Store a ContentRecord. Returns `{id, status: created|updated|duplicate, segments_added, duplicate_of, warnings}`. `beside` writes in the same
    transaction what belongs to this content. `by_hand`: an agent outside a session has given the words, and it hears nothing of those that are there."""
    errs = schema_errors("content_record", record) + check_contiguous(record.get("segments", []))
    if errs:
        raise CliError("VALIDATION_ERROR", f"content record failed validation ({len(errs)} problem(s))", details=errs)
    from fsh.core import forget
    record = forget.without(conn, record)
    record = {**record, "id": shown.stored(conn, record["id"]), **({"source": {**record["source"], "id": shown.stored(conn, record["source"]["id"])}} if (record.get("source") or {}).get("id") else {})}

    segments = []
    for i, s in enumerate(record["segments"]):
        text = clean_text(s["text"])
        if not text:
            raise CliError("VALIDATION_ERROR", f"segment {i} is empty after cleaning",
                           details=[{"path": f"/segments/{i}/text", "problem": "empty after clean_text"}])
        segments.append({**s, "text": text, "locator": s.get("locator") or {}})

    cid = record["id"]
    if _from_file(record.get("fetch_method")) and not cid.startswith("file:"):
        segments = _counted_apart(segments)
    warnings: list[str] = []
    author = record.get("author") or {}
    people = (record.get("extra") or {}).get("people")  # contract C5, what the source states as data: it has a table of its own
    record = {**record, "extra": {k: v for k, v in (record.get("extra") or {}).items() if k != "people"}}
    with transaction(conn):
        source_id = None
        if record.get("source"):
            upsert_source(conn, record["source"])
            source_id = record["source"]["id"]

        from fsh.core import persons
        existing = conn.execute("SELECT * FROM contents WHERE id = ?", (cid,)).fetchone()
        if existing is None:
            result = _insert_content(conn, record, segments, source_id, author)
        elif by_hand and conn.execute("SELECT 1 FROM content_segments WHERE content_id = ?", (cid,)).fetchone():
            raise outside.error(f"the text {cid} is stored, and only its reader takes a new state of it", "`fsh read <source> fetch <address> --ingest` reads it again")  # LCK-R2: whether it is the same is not said
        else:
            persons.store_mentions(conn, cid, None, loads(existing["links_json"], []), run_id)  # a page from before migration 011 has its links nowhere else (PPL-R10)
            result = _update_content(conn, existing, record, segments, source_id, author, warnings)
        persons.store_mentions(conn, cid, people, record.get("links") or [], run_id)
        if beside:
            beside(cid)
        runs.renew(conn, run_id)
    result["warnings"] = warnings
    return result


def add_read(conn: Connection, record: dict[str, Any], run_id: int, session: int | None = None) -> str | None:
    """Store what the browser has read from a page: its id, or None when it is there already (BRW-R5). A text that stands under a second address of the
    same site, from the same author and time, is the same text. Beside it stand the site, the version of the steps and the session."""
    seen = record["extra"]["browser"]
    text = _content_hash([clean_text(s["text"]) for s in record["segments"]])
    if conn.execute("SELECT 1 FROM contents WHERE id = ?", (record["id"],)).fetchone() or conn.execute(
            "SELECT 1 FROM contents c JOIN browser_texts b ON b.content_id = c.id WHERE c.content_hash = ? AND b.site = ? AND c.author_handle IS ? AND c.published_at IS ?",
            (text, seen["site"], (record.get("author") or {}).get("handle"), record.get("published_at"))).fetchone():
        return None
    row = (seen["site"], seen["steps_version"], session, utc_now())
    return add_content(conn, {**record, "extra": {k: v for k, v in record["extra"].items() if k != "browser"}}, run_id,
                       lambda cid: conn.execute("INSERT INTO browser_texts (content_id, site, steps_version, session, read_at) VALUES (?, ?, ?, ?, ?)", (cid, *row)))["id"]


def _insert_content(conn, record, segments, source_id, author) -> dict[str, Any]:
    cid = record["id"]
    texts = [s["text"] for s in segments]
    h = _content_hash(texts)
    total = sum(len(t) for t in texts)
    duplicate_of = None
    status = "metadata_only" if not segments else "new"
    if h and total >= DUPLICATE_MIN_CHARS:
        dup = conn.execute("SELECT id FROM contents WHERE content_hash = ? AND id <> ? AND duplicate_of IS NULL ORDER BY created_at LIMIT 1", (h, cid)).fetchone()
        if dup:
            duplicate_of, status = dup["id"], "skipped_duplicate"
    conn.execute(
        """INSERT INTO contents (id, source_id, platform, content_type, url, title, description, author_handle,
               author_platform_user_id, published_at, language, duration_sec, metrics_json, links_json, mentions_json,
               media_json, extra_json, parent_content_id, raw_path, fetch_method, fetched_at, content_hash,
               duplicate_of, process_status)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (cid, source_id, record["platform"], record["content_type"], record.get("url"), record.get("title"),
         record.get("description"), author.get("handle"), author.get("platform_user_id"), record.get("published_at"),
         record.get("language"), record.get("duration_sec"), dumps(record.get("metrics") or {}),
         dumps(record.get("links") or []), dumps(record.get("mentions") or []), dumps(record.get("media") or []),
         dumps(record.get("extra") or {}), record.get("parent_content_id"), record.get("raw_path"),
         record.get("fetch_method"), record.get("fetched_at") or utc_now(), h, duplicate_of, status),
    )
    for seq, s in enumerate(segments):
        _insert_segment(conn, cid, seq, s)
    return {"id": cid, "status": "duplicate" if duplicate_of else "created", "segments_added": len(segments),
            "duplicate_of": duplicate_of, "process_status": status}


def _insert_segment(conn: Connection, cid: str, seq: int, s: dict[str, Any]) -> None:
    conn.execute(
        "INSERT INTO content_segments (content_id, seq, kind, locator_json, author_handle, speaker_hint, text) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (cid, seq, s["kind"], dumps(s["locator"]), (s.get("author") or {}).get("handle"), s.get("speaker_hint"), s["text"]),
    )


def _update_content(conn, existing, record, segments, source_id, author, warnings) -> dict[str, Any]:
    cid = existing["id"]
    row = {**{c: existing[c] for c in (*SAID, *FIXED, "fetch_method")}, "extra": loads(existing["extra_json"], {})}
    given = {**{c: record.get(c) for c in (*SAID, *FIXED, "fetch_method")}, "source_id": source_id, "author_handle": author.get("handle"), "author_platform_user_id": author.get("platform_user_id"), "extra": record.get("extra") or {}}
    of_file, links = _from_file(given["fetch_method"]), record.get("links") or loads(existing["links_json"], [])
    if of_file or _from_file(row["fetch_method"]) or WHOLE in row["extra"]:
        if _only_file(row) and not cid.startswith("file:") and row["extra"].get("kind") != "pdf":  # its paragraphs were not counted apart until FSH-40; those beside a PDF, which has pages, are the abstract
            for r in conn.execute("SELECT seq, locator_json FROM content_segments WHERE content_id = ?", (cid,)).fetchall():
                if "para" in (locator := loads(r["locator_json"], {})) and "of" not in locator:
                    conn.execute("UPDATE content_segments SET locator_json = ? WHERE content_id = ? AND seq = ?", (dumps({**locator, "of": OF_WHOLE}), cid, r["seq"]))
        given = joined(row, given)
        links = list(dict.fromkeys([*loads(existing["links_json"], []), *links]))
    else:
        given |= {"platform": existing["platform"], "content_type": existing["content_type"]}
    stored = conn.execute("SELECT seq, kind, locator_json, text FROM content_segments WHERE content_id = ? ORDER BY seq", (cid,)).fetchall()
    # Two chapters of a file can have one name: there the second paragraph with a key is the second one that is stored.
    before: Counter[str] = Counter()
    now: Counter[str] = Counter()

    def place(s: Any, locator: dict[str, Any], seen: Counter[str]) -> tuple[str, int]:
        key = locator_key(s["kind"], locator)
        seen[key] += 1
        return key, seen[key] if of_file else 0
    by_key = {place(r, loads(r["locator_json"], {}), before): r for r in stored}
    next_seq = (stored[-1]["seq"] + 1) if stored else 0
    cited = {r[0] for r in conn.execute("SELECT segment_seq FROM card_citations WHERE content_id = ? AND segment_seq IS NOT NULL", (cid,))}

    added = 0
    for s in segments:
        key = place(s, s["locator"], now)
        match = by_key.get(key)
        if match is None:
            _insert_segment(conn, cid, next_seq, s)
            by_key[key] = {"seq": next_seq, "text": s["text"]}
            next_seq += 1
            added += 1
        elif match["text"] != s["text"]:
            if match["seq"] in cited:
                warnings.append(f"segment {match['seq']} changed upstream but is cited; stored text kept")
            else:
                conn.execute("UPDATE content_segments SET text = ? WHERE content_id = ? AND seq = ?", (s["text"], cid, match["seq"]))

    texts = [r[0] for r in conn.execute("SELECT text FROM content_segments WHERE content_id = ? ORDER BY seq", (cid,))]
    status = existing["process_status"]
    if added and status in ("processed", "metadata_only"):
        status = "new"
        if runs.has_leases(conn):  # new work: its hand-outs count from 0
            runs.by_hand(conn, "content", cid, runs.lease_of(conn, "content", cid, False), utc_now(), afresh=True)
    elif not texts and status != "processing":
        status = "metadata_only"
    conn.execute(
        """UPDATE contents SET source_id = COALESCE(?, source_id), url = COALESCE(?, url), title = COALESCE(?, title),
               description = COALESCE(?, description), author_handle = COALESCE(?, author_handle),
               author_platform_user_id = COALESCE(?, author_platform_user_id), published_at = COALESCE(?, published_at),
               language = COALESCE(?, language), duration_sec = COALESCE(?, duration_sec), metrics_json = ?,
               links_json = ?, mentions_json = ?, media_json = ?, extra_json = ?, raw_path = COALESCE(?, raw_path),
               fetch_method = COALESCE(?, fetch_method), fetched_at = ?, content_hash = ?, process_status = ?,
               updated_at = ?, platform = ?, content_type = ? WHERE id = ?""",
        (*(given[c] for c in ("source_id", "url", "title", "description", "author_handle", "author_platform_user_id", "published_at", "language", "duration_sec")),
         dumps(record.get("metrics") or loads(existing["metrics_json"], {})), dumps(links),
         dumps(record.get("mentions") or loads(existing["mentions_json"], [])), dumps(record.get("media") or loads(existing["media_json"], [])),
         dumps(given["extra"]), given["raw_path"], given["fetch_method"], record.get("fetched_at") or utc_now(),
         _content_hash(texts), status, utc_now(), given["platform"], given["content_type"], cid),
    )
    return {"id": cid, "status": "updated", "segments_added": added, "duplicate_of": existing["duplicate_of"],
            "process_status": status}


# --- reading --------------------------------------------------------------------------------------------

def _require(conn: Connection, content_id: str) -> Row:
    row = conn.execute("SELECT * FROM contents WHERE id = ?", (content_id,)).fetchone()
    if row is None:
        raise CliError("NOT_FOUND", f"content {content_id} not found")
    return row


def _people(conn: Connection, content_id: str) -> list[dict[str, Any]]:
    return [
        dict(r) for r in conn.execute(
            "SELECT person_id, role, match_confidence, match_status FROM person_appearances "
            "WHERE content_id = ? AND match_status <> 'rejected' ORDER BY id", (content_id,))
    ]


def get_content(conn: Connection, content_id: str, meta_only: bool = False) -> dict[str, Any]:
    row = _require(conn, content_id)
    d = _json_cols(dict(row))
    d.pop("content_hash", None)
    d["extra"] = {k: v for k, v in (d.get("extra") or {}).items() if not k.startswith("_")}
    stats = conn.execute("SELECT COUNT(*) AS n, COALESCE(MAX(seq), -1) AS max_seq FROM content_segments WHERE content_id = ?", (content_id,)).fetchone()
    d["segment_count"], d["max_seq"] = stats["n"], stats["max_seq"]
    d["people"] = _people(conn, content_id)
    if meta_only:
        for k in ("description", "links", "mentions", "media", "extra", "summary", "metrics"):
            d.pop(k, None)
    return d


def _fmt_time(sec: float) -> str:
    sec = int(sec)
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def describe_locator(kind: str, locator: dict[str, Any], author: str | None) -> str:
    if "start_sec" in locator:
        return f"{_fmt_time(locator['start_sec'])}-{_fmt_time(locator.get('end_sec', locator['start_sec']))}"
    if "comment_id" in locator:
        bits = [f"comment {locator['comment_id']}"]
        if author:
            bits.append(author)
        if locator.get("score") is not None:
            bits.append(f"score {locator['score']}")
        return " | ".join(bits)
    if "message_id" in locator:
        return " | ".join([f"message {locator['message_id']}"] + ([author] if author else []))
    if "page" in locator:
        return f"page {locator['page']}"
    if "line_start" in locator:
        path = locator.get("path") or ""
        return f"code {path}:{locator['line_start']}-{locator.get('line_end', locator['line_start'])}"
    if "para" in locator:
        ch = f"{locator['chapter']} " if locator.get("chapter") else ""
        return f"{ch}para {locator['para']}"
    return kind


def view_content(conn: Connection, content_id: str, from_seq: int | None = None, to_seq: int | None = None) -> dict[str, Any]:
    """Render segments for the agent (specs/03-pipelines.md §1.2)."""
    c = _require(conn, content_id)
    bounds = conn.execute("SELECT COALESCE(MIN(seq), 0) AS lo, COALESCE(MAX(seq), -1) AS hi FROM content_segments WHERE content_id = ?", (content_id,)).fetchone()
    lo = bounds["lo"] if from_seq is None else from_seq
    hi = bounds["hi"] if to_seq is None else to_seq
    rows = conn.execute("SELECT * FROM content_segments WHERE content_id = ? AND seq BETWEEN ? AND ? ORDER BY seq", (content_id, lo, hi)).fetchall()

    src = conn.execute("SELECT title, person_id FROM sources WHERE id = ?", (c["source_id"],)).fetchone() if c["source_id"] else None
    people = _people(conn, content_id)
    date = (c["published_at"] or "")[:10]
    lines = [f'CONTENT {c["id"]} | {c["content_type"]} | "{c["title"] or ""}" | {date}']
    if c["source_id"]:
        owner = f" | owner person: {src['person_id']}" if src and src["person_id"] else ""
        lines.append(f'SOURCE  {c["source_id"]} ({src["title"] if src else ""}){owner}')
    if people:
        lines.append("PEOPLE  " + ", ".join(f"{p['person_id']} ({p['role']})" for p in people))
    lines.append(f"SEGMENTS {rows[0]['seq'] if rows else lo}-{rows[-1]['seq'] if rows else hi} of {bounds['lo']}-{bounds['hi']}")
    upto = c["processed_upto_seq"]
    for r in rows:
        loc = loads(r["locator_json"], {})
        desc = describe_locator(r["kind"], loc, r["author_handle"])
        speaker = r["person_id"] or r["speaker_hint"] or "?"
        ctx = "(context) " if r["seq"] <= upto else ""
        if "start_sec" in loc:
            lines.append(f"{ctx}[#{r['seq']} | {desc} | speaker {speaker}] {r['text']}")
        else:
            lines.append(f"{ctx}[#{r['seq']} | {desc}] {r['text']}")
    return {"content_id": content_id, "from_seq": rows[0]["seq"] if rows else None,
            "to_seq": rows[-1]["seq"] if rows else None, "segments": len(rows), "text": "\n".join(lines)}


def chunks(conn: Connection, content_id: str, max_chars: int = 12000, overlap: int = 2) -> list[dict[str, Any]]:
    """Chunk plan starting at `processed_upto_seq + 1`; later chunks repeat `overlap` segments as context."""
    c = _require(conn, content_id)
    start = c["processed_upto_seq"] + 1
    segs = conn.execute(
        "SELECT seq, LENGTH(text) AS n FROM content_segments WHERE content_id = ? AND seq >= ? ORDER BY seq", (content_id, start)
    ).fetchall()
    out: list[dict[str, Any]] = []
    i = 0
    while i < len(segs):
        j, chars = i, 0
        while j < len(segs) and (j == i or chars + segs[j]["n"] <= max_chars):
            chars += segs[j]["n"]
            j += 1
        out.append({"chunk": len(out) + 1, "from_seq": segs[i]["seq"], "to_seq": segs[j - 1]["seq"], "chars": chars})
        if j >= len(segs):
            break
        i = max(j - overlap, i + 1)
    return out


# --- status changes -------------------------------------------------------------------------------------

NO_CLAIM = "json_remove(extra_json, '$._claim')"  # where a claim stood before migration 010
CLAIM_FIRST = "Claim it first: `fsh kb content claim <id> --run <run>` answers with the number and the end of the lease."


def _no_claim(conn: Connection) -> str:
    """An agent outside a session changes nothing of `extra_json`, which it does not see. Nobody reads the old claim any more."""
    return "" if outside.is_locked(conn) else f", extra_json = {NO_CLAIM}"


def claim_content(conn: Connection, content_id: str, run_id: int, reprocess: bool = False, now: str | None = None) -> dict[str, Any]:
    """Hands the content to the run for 30 minutes, which each of its writes begins anew. The run that holds it keeps its lease; every other one
    waits for the end. `reprocess` begins again at the first segment; for a content that is processed or failed it is new work."""
    with transaction(conn):
        now = now or utc_now()
        c = _require(conn, content_id)
        status = c["process_status"]
        if status in ("metadata_only", "skipped_duplicate"):
            raise CliError("CONFLICT", f"{content_id} is {status} and cannot be mined",
                           "metadata_only has no text yet; skipped_duplicate points to duplicate_of.")
        if status == "processed" and not reprocess:
            raise CliError("CONFLICT", f"{content_id} is already processed", "Use --reprocess to mine it again (decisions are idempotent).")
        if status == "failed" and not reprocess:
            raise CliError("CONFLICT", f"{content_id} has failed: {c['process_error']}", "Use --reprocess to mine it all the same.")
        old = runs.lease_of(conn, "content", content_id, status == "processing")
        if status in ("processed", "failed"):
            old = old._replace(hand_outs=0)
        if old.held(now) and old.run == run_id:
            said, lease = "handed", old._replace(ends_at=runs.later(now, runs.LEASE))
        else:
            said, lease = runs.ask(old, run_id, now)
        if lease != old:
            runs.keep_lease(conn, "content", content_id, lease, now)
        if said == "handed":
            upto = -1 if reprocess else c["processed_upto_seq"]
            conn.execute(f"UPDATE contents SET process_status = 'processing'{_no_claim(conn)}, processed_upto_seq = ?, updated_at = ? WHERE id = ?", (upto, now, content_id))
        elif said == "spent":
            why = f"handed out {lease.hand_outs} times and never finished" + (f"; before that: {c['process_error']}" if c["process_error"] else "")
            conn.execute(f"UPDATE contents SET process_status = 'failed', process_error = ?{_no_claim(conn)}, updated_at = ? WHERE id = ?", (why, now, content_id))
    if said == "held":
        raise CliError("CONFLICT", f"{content_id} is being processed by run {lease.run} until {lease.ends_at}", "Pick another content: each write of that run gives it 30 more minutes.")
    if said == "spent":
        raise CliError("CONFLICT", f"{content_id} has failed: {why}", "Use --reprocess to mine it all the same.")
    return {"id": content_id, "process_status": "processing", "processed_upto_seq": upto, "lease": lease.number, "lease_until": lease.ends_at}


def set_done(conn: Connection, content_id: str, upto_seq: int, cards: int, transformer: str | None, run_id: int, lease: int | None = None, now: str | None = None) -> dict[str, Any]:
    """The holder has mined the segments up to `upto_seq`. Below the last segment that is a checkpoint, which renews the lease; at the last one the
    content is processed and the lease is over."""
    with transaction(conn):
        now = now or utc_now()
        c = _require(conn, content_id)
        max_seq = conn.execute("SELECT COALESCE(MAX(seq), -1) FROM content_segments WHERE content_id = ?", (content_id,)).fetchone()[0]
        if upto_seq > max_seq:
            raise CliError("VALIDATION_ERROR", f"upto-seq {upto_seq} is beyond the last segment ({max_seq})")
        held = runs.lease_of(conn, "content", content_id, c["process_status"] == "processing")
        said = runs.speak(held, run_id, lease, "done")
        if said == "again" and upto_seq <= held.answer["processed_upto_seq"]:
            return held.answer
        if said != "yes":
            raise runs.not_yours(content_id, held, lease, now, CLAIM_FIRST)
        upto = max(upto_seq, c["processed_upto_seq"])
        finished = upto >= max_seq
        status = "processed" if finished else "processing"
        conn.execute(
            """UPDATE contents SET processed_upto_seq = ?, cards_count = ?, process_status = ?,
                   processed_with = COALESCE(?, processed_with), processed_at = CASE WHEN ? = 1 THEN ? ELSE processed_at END,
                   process_error = NULL, updated_at = ? WHERE id = ?""",
            (upto, cards, status, transformer, 1 if finished else 0, now, now, content_id),
        )
        answer = {"id": content_id, "process_status": status, "processed_upto_seq": upto, "max_seq": max_seq, "cards_count": cards}
        if finished:
            runs.end_lease(conn, "content", content_id, held, "done", answer, now)
        else:
            answer["lease_until"] = runs.later(now, runs.LEASE)
            runs.keep_lease(conn, "content", content_id, held._replace(ends_at=answer["lease_until"]), now)
    return answer


def set_failed(conn: Connection, content_id: str, error: str, run_id: int, lease: int | None = None, now: str | None = None) -> dict[str, Any]:
    with transaction(conn):
        now = now or utc_now()
        c = _require(conn, content_id)
        held = runs.lease_of(conn, "content", content_id, c["process_status"] == "processing")
        said = runs.speak(held, run_id, lease, "failed")
        if said == "again":
            return held.answer
        if said == "no":
            raise runs.not_yours(content_id, held, lease, now, CLAIM_FIRST)
        conn.execute("UPDATE contents SET process_status = 'failed', process_error = ?, updated_at = ? WHERE id = ?", (error, now, content_id))
        answer = {"id": content_id, "process_status": "failed"}
        runs.end_lease(conn, "content", content_id, held, "failed", answer, now)
    return answer


def link_duplicate(conn: Connection, content_id: str, of: str, run_id: int, now: str | None = None) -> dict[str, Any]:
    """An end of the work on the content: also for one that nobody holds, but not while another run does."""
    if content_id == of:
        raise CliError("VALIDATION_ERROR", "a content cannot duplicate itself")
    with transaction(conn):
        now = now or utc_now()
        c = _require(conn, content_id)
        _require(conn, of)
        result = f"duplicate of {of}"
        held = runs.lease_of(conn, "content", content_id, c["process_status"] == "processing") if runs.has_leases(conn) else runs.Lease()
        said = runs.speak(held, run_id, None, result)
        if said == "again":
            return held.answer
        if said == "no" and held.held(now):
            raise runs.not_yours(content_id, held, None, now, "Wait until its lease has ended.")
        conn.execute("UPDATE contents SET duplicate_of = ?, process_status = 'skipped_duplicate', updated_at = ? WHERE id = ?", (of, now, content_id))
        answer = {"id": content_id, "duplicate_of": of, "process_status": "skipped_duplicate"}
        if said == "yes":
            runs.end_lease(conn, "content", content_id, held, result, answer, now)
        else:
            runs.by_hand(conn, "content", content_id, held, now, afresh=False)
    return answer


# --- listing and search ---------------------------------------------------------------------------------

def list_contents(conn: Connection, status: str | None = None, platform: str | None = None,
                  source: str | None = None, person: str | None = None, limit: int = 50, provenance: str | None = None,
                  search: str | None = None, content_type: str | None = None, medium: str | None = None) -> list[dict[str, Any]]:
    from fsh.core import taxonomy
    sql = ("SELECT id, platform, content_type, " + taxonomy._type_case() + " AS medium, title, url, source_id, person_id, published_at, process_status, cards_count, fetch_method, "
           "(SELECT COUNT(*) FROM content_segments s WHERE s.content_id = c.id) AS segments" +
           (", CASE WHEN process_status = 'processing' THEN (SELECT ends_at FROM leases l WHERE l.kind = 'content' AND l.ref = c.id AND l.result IS NULL) END AS lease_until"
            if runs.has_leases(conn) else "") + " FROM contents c WHERE 1=1")
    args: list[Any] = []
    for col, val, dim in (("process_status", status, None), ("platform", platform, None), ("source_id", source, None), ("person_id", person, None),
                          ("content_type", content_type, "content.type"), (taxonomy.DIMENSIONS["content.medium"]["column"], medium, "content.medium")):
        if val:
            clause, a = taxonomy.clause(dim, col, val) if dim else (f"{col} = ?", [val])
            sql += f" AND {clause}"
            args += a
    if provenance == "fetched":
        sql += " AND fetch_method IS NOT NULL AND process_status != 'metadata_only'"
    elif provenance == "missing":
        sql += " AND fetch_method IS NULL AND process_status != 'metadata_only'"
    elif provenance == "metadata_only":
        sql += " AND process_status = 'metadata_only'"
    if search:
        sql += " AND (id LIKE ? OR title LIKE ? OR url LIKE ?)"
        args += [f"%{search}%"] * 3
    sql += " ORDER BY COALESCE(published_at, created_at) DESC, id LIMIT ?"
    args.append(limit)
    return [dict(r) for r in conn.execute(sql, args)]


def search_segments(conn: Connection, text: str, platform: str | None = None, person: str | None = None,
                    content: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
    """BM25 search over segments_fts. All terms must match; falls back to any term when nothing matches."""
    sql = """SELECT s.content_id, s.seq, s.kind, s.locator_json, s.author_handle,
                    s.id AS snippet, c.title, bm25(segments_fts) AS rank
             FROM segments_fts
             JOIN content_segments s ON s.id = segments_fts.rowid
             JOIN contents c ON c.id = s.content_id
             WHERE segments_fts MATCH ?"""
    tail, args = "", []
    if platform:
        tail += " AND c.platform = ?"
        args.append(platform)
    if person:
        tail += " AND COALESCE(s.person_id, c.person_id) = ?"
        args.append(person)
    if content:
        tail += " AND s.content_id = ?"
        args.append(content)
    tail += " ORDER BY rank LIMIT ?"
    for mode in ("and", "or"):
        expr = fts.match_text(text, mode)
        if expr is None:
            return []
        rows = conn.execute(sql + tail, [expr, *args, limit]).fetchall()
        if rows:
            break
    out = []
    for r in rows:
        d = dict(r)
        d["snippet"] = snippet(conn, "segments_fts", expr, d["snippet"], ("[", "]", "…"), 16)
        d["locator"] = loads(d.pop("locator_json"), {})
        out.append(d)
    return out
