"""Canonical persons, aliases, appearances, merge (specs/03-pipelines.md §5–§6, 01 §2.3)."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from fsh.core import fts, runs
from fsh.core.db import loads, transaction
from fsh.core.ids import utc_now
from fsh.core.normalize import alias_key
from fsh.core.output import CliError
from fsh.core.records import schema_errors

ROLES = ("owner", "guest", "host", "co_host", "author", "co_author", "commenter", "member", "archive", "mentioned")
MATCH_STATUSES = ("confirmed", "needs_review", "rejected")
LINK_KINDS = ("website", "social", "video", "audio", "newsletter", "code", "paper", "scholar", "wiki", "course", "book", "store", "other")


def resolve_id(conn: sqlite3.Connection, person_id: str) -> str:
    """Follow `merged_into` chains."""
    seen: set[str] = set()
    while person_id not in seen:
        seen.add(person_id)
        r = conn.execute("SELECT status, merged_into FROM persons WHERE id = ?", (person_id,)).fetchone()
        if r is None or r["status"] != "merged" or not r["merged_into"]:
            break
        person_id = r["merged_into"]
    return person_id


def candidates(conn: sqlite3.Connection, name: str | None = None, handle: str | None = None, platform: str | None = None,
               context: str | None = None, content_id: str | None = None) -> list[dict[str, Any]]:
    """Score persons for a name/handle (03 §5.1); top 5 with reasons."""
    scores: dict[str, dict[str, Any]] = {}

    def bump(pid: str, score: float, reason: str) -> None:
        pid = resolve_id(conn, pid)
        e = scores.setdefault(pid, {"score": 0.0, "reasons": []})
        e["reasons"].append(reason)
        e["score"] = max(e["score"], score)

    for label, text in (("handle", handle), ("name", name)):
        if not text:
            continue
        key = alias_key(text)
        for r in conn.execute("SELECT person_id, platform, alias FROM person_aliases WHERE alias_key = ?", (key,)):
            if platform and r["platform"] == platform:
                bump(r["person_id"], 1.0, f"{label} alias '{r['alias']}' on {platform}")
            elif r["platform"] == "":
                bump(r["person_id"], 0.9, f"{label} alias '{r['alias']}' (any platform)")
    if content_id:
        r = conn.execute("SELECT s.person_id FROM contents c JOIN sources s ON s.id = c.source_id WHERE c.id = ? AND s.person_id IS NOT NULL", (content_id,)).fetchone()
        if r:
            bump(r["person_id"], 0.9, "owner of the content's source")
    q = fts.match_text(" ".join(t for t in (name, (handle or "").lstrip("@")) if t), "or")
    if q:
        try:
            rows = conn.execute("SELECT person_id FROM persons_fts WHERE persons_fts MATCH ? ORDER BY bm25(persons_fts, 0.0, 3.0, 1.0) LIMIT 5", (q,)).fetchall()
        except sqlite3.OperationalError:
            rows = []
        for rank, r in enumerate(rows, 1):
            bump(r["person_id"], 0.6 if rank == 1 else 0.4, f"name search rank {rank}")
    out = []
    low = (context or "").lower()
    for pid, e in scores.items():
        p = conn.execute("SELECT canonical_name, status FROM persons WHERE id = ?", (pid,)).fetchone()
        if p is None or p["status"] != "active":
            continue
        if low and p["canonical_name"].lower() in low:
            e["score"] += 0.1
            e["reasons"].append("context mentions the canonical name")
        out.append({"person": {"id": pid, "canonical_name": p["canonical_name"]}, "score": round(e["score"], 2), "reasons": e["reasons"]})
    out.sort(key=lambda x: (-x["score"], x["person"]["id"]))
    return out[:5]


def upsert(conn: sqlite3.Connection, person: dict[str, Any], run_id: int) -> dict[str, Any]:
    errs = schema_errors("person", person)
    if errs:
        raise CliError("VALIDATION_ERROR", f"person failed validation ({len(errs)} problem(s))", details=errs)
    pid = person["id"]
    cols = ("canonical_name", "moniker", "bio", "avatar_url", "trading_style", "primary_markets", "verified_records", "visibility",
            "profession", "affiliation", "domains", "homepage", "relevance")
    if "external_ids" in person:
        person = {**person, "external_ids": json.dumps(person["external_ids"], ensure_ascii=False, sort_keys=True)}
        cols += ("external_ids",)
    with transaction(conn):
        existing = conn.execute("SELECT * FROM persons WHERE id = ?", (pid,)).fetchone()
        if existing is None:
            vals = {c: person.get(c) for c in cols}
            vals["visibility"] = vals["visibility"] or "public"
            vals["profession"] = vals["profession"] or "other"  # static classification: unknown is `other` (core/classes.py)
            conn.execute(f"INSERT INTO persons (id, {', '.join(cols)}) VALUES (?, {', '.join('?' * len(cols))})", [pid, *vals.values()])
            status = "created"
        else:
            sets = {c: person[c] for c in cols if c in person}
            if sets:
                conn.execute(f"UPDATE persons SET {', '.join(f'{k} = ?' for k in sets)}, updated_at = ? WHERE id = ?", [*sets.values(), utc_now(), pid])
            status = "updated"
        added = [add_alias(conn, pid, a["alias"], a.get("platform", "")) for a in person.get("aliases", [])]
        # the canonical name and moniker always resolve to the person
        add_alias(conn, pid, person.get("canonical_name") or existing["canonical_name"], "", quiet=True)
    return {"id": pid, "status": status, "aliases_added": sum(1 for a in added if a)}


def add_alias(conn: sqlite3.Connection, person_id: str, alias: str, platform: str = "", quiet: bool = False) -> bool:
    key = alias_key(alias)
    if not key:
        raise CliError("VALIDATION_ERROR", "alias is empty")
    if conn.execute("SELECT 1 FROM persons WHERE id = ?", (person_id,)).fetchone() is None:
        raise CliError("NOT_FOUND", f"person {person_id} not found")
    row = conn.execute("SELECT person_id FROM person_aliases WHERE alias_key = ? AND platform = ?", (key, platform)).fetchone()
    if row:
        if row["person_id"] != person_id and not quiet:
            raise CliError("CONFLICT", f"alias '{alias}' on '{platform or 'any'}' already belongs to {row['person_id']}",
                           "use `kb person merge` if these are the same person")
        return False
    conn.execute("INSERT INTO person_aliases (alias_key, alias, platform, person_id) VALUES (?, ?, ?, ?)", (key, alias, platform, person_id))
    return True


def _norm_url(url: str) -> str:
    return url.strip().rstrip("/")


def link_add(conn: sqlite3.Connection, link: dict[str, Any], run_id: int) -> dict[str, Any]:
    """One place of a person (specs/16 §3): website, social account, newsletter, channel, paper page... with confidence and evidence.
    A link with platform and handle also becomes an alias (unless it belongs to someone else)."""
    details = []
    url = _norm_url(link.get("url") or "")
    if not url.startswith(("http://", "https://")):
        details.append({"path": "/url", "problem": "must be an http(s) URL"})
    if link.get("kind") not in LINK_KINDS:
        details.append({"path": "/kind", "problem": f"kind must be one of {', '.join(LINK_KINDS)}"})
    conf = link.get("confidence", 1.0)
    if not isinstance(conf, (int, float)) or not 0 <= conf <= 1:
        details.append({"path": "/confidence", "problem": "must be between 0 and 1"})
    status = link.get("match_status") or ("confirmed" if conf >= 0.7 else "needs_review")
    if status not in MATCH_STATUSES:
        details.append({"path": "/match_status", "problem": f"must be one of {', '.join(MATCH_STATUSES)}"})
    if status != "rejected" and not (link.get("evidence") or "").strip():
        details.append({"path": "/evidence", "problem": "one sentence of evidence that this is the person's (e.g. 'the bio of their X account links here')"})
    if details:
        raise CliError("VALIDATION_ERROR", "link failed validation", details=details)
    pid = resolve_id(conn, link["person_id"])
    if conn.execute("SELECT 1 FROM persons WHERE id = ?", (pid,)).fetchone() is None:
        raise CliError("NOT_FOUND", f"person {link['person_id']} not found")
    if link.get("source_id") and conn.execute("SELECT 1 FROM sources WHERE id = ?", (link["source_id"],)).fetchone() is None:
        raise CliError("NOT_FOUND", f"source {link['source_id']} not found")
    platform = link.get("platform") or ""
    handle = (link.get("handle") or "").strip() or None
    alias_added = None
    with transaction(conn):
        row = conn.execute("SELECT id FROM person_links WHERE person_id = ? AND url = ?", (pid, url)).fetchone()
        vals = (link["kind"], platform, handle, link.get("label"), conf, status, link.get("evidence"), link.get("source_id"), run_id, utc_now())
        if row:
            conn.execute("UPDATE person_links SET kind = ?, platform = ?, handle = COALESCE(?, handle), label = COALESCE(?, label), confidence = ?, match_status = ?, "
                         "evidence = COALESCE(?, evidence), source_id = COALESCE(?, source_id), run_id = ?, updated_at = ? WHERE id = ?", (*vals, row["id"]))
            res = {"link_id": row["id"], "status": "updated"}
        else:
            cur = conn.execute("INSERT INTO person_links (person_id, url, kind, platform, handle, label, confidence, match_status, evidence, source_id, run_id, updated_at) "
                               "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (pid, url, *vals))
            res = {"link_id": cur.lastrowid, "status": "created"}
        if handle and platform and status == "confirmed":
            try:
                alias_added = add_alias(conn, pid, handle, platform)
            except CliError as e:  # the handle belongs to another person: the link stays, the conflict is reported
                res["alias_conflict"] = e.message
    if alias_added is not None:
        res["alias_added"] = alias_added
    return res


def link_list(conn: sqlite3.Connection, person_id: str, include_rejected: bool = False) -> list[dict[str, Any]]:
    pid = resolve_id(conn, person_id)
    sql = "SELECT id, url, kind, platform, handle, label, confidence, match_status, evidence, source_id FROM person_links WHERE person_id = ?"
    if not include_rejected:
        sql += " AND match_status != 'rejected'"
    return [dict(r) for r in conn.execute(sql + " ORDER BY kind, platform, id", (pid,))]


def alias_add(conn: sqlite3.Connection, person_id: str, alias: str, platform: str = "") -> dict[str, Any]:
    with transaction(conn):
        return {"person_id": person_id, "alias": alias, "platform": platform, "added": add_alias(conn, person_id, alias, platform)}


def add_appearance(conn: sqlite3.Connection, a: dict[str, Any], run_id: int) -> dict[str, Any]:
    details = []
    if a.get("role") not in ROLES:
        details.append({"path": "/role", "problem": f"role must be one of {', '.join(ROLES)}"})
    conf = a.get("match_confidence", 1.0)
    if not isinstance(conf, (int, float)) or not 0 <= conf <= 1:
        details.append({"path": "/match_confidence", "problem": "must be between 0 and 1"})
    status = a.get("match_status") or ("confirmed" if conf >= 0.7 else "needs_review")
    if status not in MATCH_STATUSES:
        details.append({"path": "/match_status", "problem": f"must be one of {', '.join(MATCH_STATUSES)}"})
    if not a.get("content_id") and not a.get("source_id"):
        details.append({"path": "/", "problem": "content_id or source_id is required"})
    if details:
        raise CliError("VALIDATION_ERROR", "appearance failed validation", details=details)
    pid = a.get("person_id")
    for table, col, val in (("persons", "id", pid), ("contents", "id", a.get("content_id")), ("sources", "id", a.get("source_id"))):
        if val and conn.execute(f"SELECT 1 FROM {table} WHERE {col} = ?", (val,)).fetchone() is None:
            raise CliError("NOT_FOUND", f"{table[:-1]} {val} not found")
    with transaction(conn):
        dup = conn.execute("SELECT id FROM person_appearances WHERE person_id = ? AND content_id IS ? AND source_id IS ? AND role = ?",
                           (pid, a.get("content_id"), a.get("source_id"), a["role"])).fetchone()
        if dup:
            conn.execute("UPDATE person_appearances SET match_confidence = ?, match_status = ?, evidence = COALESCE(?, evidence) WHERE id = ?",
                         (conf, status, a.get("evidence"), dup["id"]))
            return {"appearance_id": dup["id"], "status": "updated"}
        cur = conn.execute("INSERT INTO person_appearances (person_id, content_id, source_id, role, match_confidence, match_status, evidence, run_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                           (pid, a.get("content_id"), a.get("source_id"), a["role"], conf, status, a.get("evidence"), run_id))
        if a["role"] == "owner" and a.get("source_id") and status == "confirmed":
            conn.execute("UPDATE sources SET person_id = ? WHERE id = ? AND person_id IS NULL", (pid, a["source_id"]))
        if a["role"] in ("owner", "author") and a.get("content_id") and status == "confirmed":
            conn.execute("UPDATE contents SET person_id = ? WHERE id = ? AND person_id IS NULL", (pid, a["content_id"]))
    return {"appearance_id": int(cur.lastrowid), "status": "created"}


def get(conn: sqlite3.Connection, person_id: str) -> dict[str, Any]:
    r = conn.execute("SELECT * FROM persons WHERE id = ?", (person_id,)).fetchone()
    if r is None:
        raise CliError("NOT_FOUND", f"person {person_id} not found")
    d = dict(r)
    d["external_ids"] = loads(d.get("external_ids"), {}) if d.get("external_ids") else {}
    d["aliases"] = [dict(x) for x in conn.execute("SELECT alias, platform FROM person_aliases WHERE person_id = ? ORDER BY platform, alias", (person_id,))]
    s = conn.execute("SELECT cards, appearances, sources FROM person_stats WHERE person_id = ?", (person_id,)).fetchone()
    d["stats"] = dict(s) if s else {}
    d["links"] = link_list(conn, person_id)
    d["images"] = [dict(x) for x in conn.execute("SELECT id, kind, platform, source_url, path, sha256, mime, width, height FROM person_images WHERE person_id = ? ORDER BY kind, id", (person_id,))]
    d["sources"] = [dict(x) for x in conn.execute(
        "SELECT s.id, s.title, s.status, s.platform, s.kind, s.url, "
        "(SELECT COUNT(*) FROM contents c WHERE c.source_id = s.id) AS contents, "
        "(SELECT COUNT(*) FROM contents c WHERE c.source_id = s.id AND c.fetch_method IS NOT NULL AND c.process_status != 'metadata_only') AS fetched, "
        "(SELECT COUNT(*) FROM contents c WHERE c.source_id = s.id AND c.process_status = 'processed') AS mined "
        "FROM sources s WHERE s.person_id = ? ORDER BY contents DESC", (person_id,))]
    d["appearances"] = [dict(x) for x in conn.execute(
        "SELECT a.id, a.content_id, a.source_id, a.role, a.match_confidence, a.match_status, c.title, c.url, c.platform FROM person_appearances a "
        "LEFT JOIN contents c ON c.id = a.content_id WHERE a.person_id = ? ORDER BY a.id LIMIT 100", (person_id,))]
    return d


MISSING_FIELDS = {
    "bio": "(p.bio IS NULL OR TRIM(p.bio) = '')", "affiliation": "(p.affiliation IS NULL OR TRIM(p.affiliation) = '')",
    "domains": "(p.domains IS NULL OR TRIM(p.domains) = '')", "homepage": "(p.homepage IS NULL OR TRIM(p.homepage) = '')",
    "relevance": "(p.relevance IS NULL OR TRIM(p.relevance) = '')", "moniker": "(p.moniker IS NULL OR TRIM(p.moniker) = '')",
    "avatar": "p.avatar_path IS NULL", "profession": "p.profession IS NULL",
    "links": "NOT EXISTS (SELECT 1 FROM person_links l WHERE l.person_id = p.id AND l.match_status = 'confirmed')",
}


def list_persons(conn: sqlite3.Connection, needs_review: bool = False, limit: int = 100, profession: str | None = None, search: str | None = None,
                 no_cards: bool = False, no_sources: bool = False, missing: str | None = None, sort: str = "cards") -> list[dict[str, Any]]:
    """People with counts. Filters: class (`profession`), text, no cards, no sources, or a missing field (bio, avatar, homepage, links, ...)."""
    if needs_review:
        return [dict(r) for r in conn.execute(
            "SELECT a.id AS appearance_id, a.person_id, p.canonical_name, a.content_id, a.source_id, a.role, a.match_confidence, a.evidence "
            "FROM person_appearances a JOIN persons p ON p.id = a.person_id WHERE a.match_status = 'needs_review' ORDER BY a.id LIMIT ?", (limit,))]
    where, args = ["p.status = 'active'"], []
    if profession:
        where.append("COALESCE(p.profession, 'other') = ?")
        args.append(profession)
    if search:
        where.append("(p.canonical_name LIKE ? OR p.moniker LIKE ? OR p.affiliation LIKE ? OR p.domains LIKE ? OR p.id LIKE ?)")
        args += [f"%{search}%"] * 5
    if no_cards:
        where.append("s.cards = 0")
    if no_sources:
        where.append("s.sources = 0")
    if missing:
        if missing not in MISSING_FIELDS:
            raise CliError("VALIDATION_ERROR", f"--missing must be one of {', '.join(MISSING_FIELDS)}")
        where.append(MISSING_FIELDS[missing])
    order = {"cards": "s.cards DESC, p.id", "name": "p.canonical_name", "sources": "s.sources DESC, p.id", "recent": "p.updated_at DESC"}.get(sort, "s.cards DESC, p.id")
    return [dict(r) for r in conn.execute(
        "SELECT p.id, p.canonical_name, p.moniker, p.visibility, p.status, p.trading_style, p.primary_markets, p.verified_records, p.avatar_path, "
        "COALESCE(p.profession, 'other') AS profession, p.affiliation, p.domains, p.homepage, p.relevance, s.cards, s.appearances, s.sources, "
        f"s.cards AS cards_count FROM persons p JOIN person_stats s ON s.person_id = p.id WHERE {' AND '.join(where)} ORDER BY {order} LIMIT ?", [*args, limit])]


CONTENT_GROUPS = {"video": "video/talk", "short": "video/talk", "stream": "video/talk", "episode": "podcast", "article": "article/post", "page": "article/post",
                  "post": "article/post", "paper": "paper", "book": "book", "repo": "code", "file": "document"}
WANTED = ("article/post", "video/talk", "paper", "book", "podcast")


def coverage(conn: sqlite3.Connection, person_id: str) -> dict[str, Any]:
    """What we hold about a person and what is still missing: profile fields, links by kind, content by type (listed / fetched / mined), cards.
    The `gaps` list is the agent's to-do for this person (docs/agent-guide.md)."""
    pid = resolve_id(conn, person_id)
    p = conn.execute("SELECT * FROM persons WHERE id = ?", (pid,)).fetchone()
    if p is None:
        raise CliError("NOT_FOUND", f"person {person_id} not found")
    fields = {f: bool(conn.execute(f"SELECT 1 FROM persons p WHERE p.id = ? AND NOT {cond}", (pid,)).fetchone()) for f, cond in MISSING_FIELDS.items()}
    links: dict[str, int] = {}
    for r in conn.execute("SELECT kind, COUNT(*) FROM person_links WHERE person_id = ? AND match_status = 'confirmed' GROUP BY 1", (pid,)):
        links[r[0]] = r[1]
    review = conn.execute("SELECT COUNT(*) FROM person_links WHERE person_id = ? AND match_status = 'needs_review'", (pid,)).fetchone()[0]
    by_type: dict[str, dict[str, int]] = {}
    by_platform: dict[str, dict[str, int]] = {}
    for r in conn.execute(
            "SELECT c.platform, c.content_type, COUNT(*) AS listed, SUM(c.fetch_method IS NOT NULL AND c.process_status != 'metadata_only') AS fetched, "
            "SUM(c.process_status = 'processed') AS mined FROM contents c LEFT JOIN sources s ON s.id = c.source_id "
            "WHERE s.person_id = ? OR c.person_id = ? OR c.id IN (SELECT content_id FROM person_appearances WHERE person_id = ? AND content_id IS NOT NULL) "
            "GROUP BY 1, 2", (pid, pid, pid)):
        grp = CONTENT_GROUPS.get(r["content_type"], r["content_type"])
        for d, k in ((by_type, grp), (by_platform, r["platform"])):
            e = d.setdefault(k, {"listed": 0, "fetched": 0, "mined": 0})
            e["listed"] += r["listed"]
            e["fetched"] += r["fetched"] or 0
            e["mined"] += r["mined"] or 0
    cards = conn.execute("SELECT COUNT(DISTINCT cc.card_id) FROM card_citations cc JOIN knowledge_cards k ON k.id = cc.card_id WHERE cc.person_id = ? AND k.status = 'active'", (pid,)).fetchone()[0]
    rulebook = conn.execute("SELECT COUNT(*) FROM person_skills WHERE person_id = ?", (pid,)).fetchone()[0]
    sources = [dict(r) for r in conn.execute("SELECT id, platform, kind, title FROM sources WHERE person_id = ?", (pid,))]
    gaps: list[str] = [f"profile field missing: {f}" for f, ok in fields.items() if not ok and f != "moniker"]
    for kind in ("website", "social"):
        if links.get(kind, 0) == 0:
            gaps.append(f"no confirmed {kind} link")
    if review:
        gaps.append(f"{review} links wait for review")
    for grp in WANTED:
        e = by_type.get(grp)
        if e is None:
            gaps.append(f"no {grp} content known: search for it (books, papers, talks, articles, interviews, newspaper pieces)")
        elif e["fetched"] == 0:
            gaps.append(f"{grp}: {e['listed']} listed, none fetched")
        elif e["mined"] == 0:
            gaps.append(f"{grp}: fetched but not mined")
        elif e["listed"] >= 10 and e["fetched"] < 10:
            gaps.append(f"{grp}: only {e['fetched']} of {e['listed']} fetched: fetch the most important ones")
    if cards == 0:
        gaps.append("no active card")
    if cards >= 5 and rulebook == 0:
        gaps.append("no rulebook (person-skill-synthesizer)")
    return {"person_id": pid, "name": p["canonical_name"], "class": p["profession"] or "other", "profile": fields, "links_confirmed": links, "links_needs_review": review,
            "content_by_type": by_type, "content_by_platform": by_platform, "sources": sources, "cards": cards, "rulebooks": rulebook, "gaps": gaps,
            "complete": not gaps}


def link_remove(conn: sqlite3.Connection, person_id: str, url: str) -> dict[str, Any]:
    pid = resolve_id(conn, person_id)
    with transaction(conn):
        n = conn.execute("DELETE FROM person_links WHERE person_id = ? AND url = ?", (pid, _norm_url(url))).rowcount
    if not n:
        raise CliError("NOT_FOUND", f"no link {url} for {pid}", "see `kb person link list --person ID --all`")
    return {"person_id": pid, "url": url, "removed": n}


def alias_remove(conn: sqlite3.Connection, person_id: str, alias: str, platform: str = "") -> dict[str, Any]:
    pid = resolve_id(conn, person_id)
    with transaction(conn):
        n = conn.execute("DELETE FROM person_aliases WHERE person_id = ? AND alias = ? AND COALESCE(platform, '') = ?", (pid, alias, platform or "")).rowcount
    if not n:
        raise CliError("NOT_FOUND", f"alias {alias!r} ({platform or 'any platform'}) not found for {pid}")
    return {"person_id": pid, "alias": alias, "platform": platform, "removed": n}


def appearance_list(conn: sqlite3.Connection, person_id: str, limit: int = 200) -> list[dict[str, Any]]:
    pid = resolve_id(conn, person_id)
    return [dict(r) for r in conn.execute(
        "SELECT a.id, a.content_id, a.source_id, a.role, a.match_confidence, a.match_status, a.evidence, c.title, c.url, c.platform "
        "FROM person_appearances a LEFT JOIN contents c ON c.id = a.content_id WHERE a.person_id = ? ORDER BY a.id LIMIT ?", (pid, limit))]


def appearance_remove(conn: sqlite3.Connection, appearance_id: int) -> dict[str, Any]:
    with transaction(conn):
        n = conn.execute("DELETE FROM person_appearances WHERE id = ?", (appearance_id,)).rowcount
    if not n:
        raise CliError("NOT_FOUND", f"appearance {appearance_id} not found")
    return {"id": appearance_id, "removed": n}


def remove(conn: sqlite3.Connection, person_id: str, reason: str) -> dict[str, Any]:
    """Delete a person created by mistake. Refused when anything cites them (use `merge` into the right person instead)."""
    pid = resolve_id(conn, person_id)
    if conn.execute("SELECT 1 FROM persons WHERE id = ?", (pid,)).fetchone() is None:
        raise CliError("NOT_FOUND", f"person {person_id} not found")
    n = conn.execute("SELECT COUNT(*) FROM card_citations WHERE person_id = ?", (pid,)).fetchone()[0]
    if n:
        raise CliError("CONFLICT", f"{pid} is cited by {n} citation(s) and cannot be removed", "merge them into the right person: kb person merge --from ID --into ID")
    with transaction(conn):
        conn.execute("UPDATE sources SET person_id = NULL WHERE person_id = ?", (pid,))
        conn.execute("UPDATE contents SET person_id = NULL WHERE person_id = ?", (pid,))
        conn.execute("UPDATE content_segments SET person_id = NULL WHERE person_id = ?", (pid,))
        counts = {t: conn.execute(f"DELETE FROM {t} WHERE person_id = ?", (pid,)).rowcount for t in ("person_aliases", "person_links", "person_appearances", "person_images", "person_skills")}
        conn.execute("DELETE FROM persons WHERE id = ?", (pid,))
    return {"person_id": pid, "removed": True, "reason": reason, "deleted_rows": counts}


def person_cards(conn: sqlite3.Connection, person_id: str, category: str | None = None) -> dict[str, Any]:
    """Active cards with at least one citation by the person, grouped by category (input of the rulebook synthesizer)."""
    if conn.execute("SELECT 1 FROM persons WHERE id = ?", (person_id,)).fetchone() is None:
        raise CliError("NOT_FOUND", f"person {person_id} not found")
    sql = ("SELECT DISTINCT k.id FROM knowledge_cards k JOIN card_citations c ON c.card_id = k.id "
           "WHERE c.person_id = ? AND k.status = 'active'")
    args: list[Any] = [person_id]
    if category:
        sql += " AND k.category = ?"
        args.append(category)
    from fsh.core import cards as cards_mod
    groups: dict[str, list[dict[str, Any]]] = {}
    for r in conn.execute(sql + " ORDER BY k.id", args):
        card = cards_mod.card_row(conn, r["id"])
        card["citations"] = [c for c in cards_mod._citations(conn, r["id"]) if c["person_id"] == person_id]
        card["stats"] = cards_mod._stats(conn, r["id"])
        groups.setdefault(card["category"], []).append(card)
    return {"person_id": person_id, "total": sum(len(v) for v in groups.values()), "categories": groups}


def merge(conn: sqlite3.Connection, src: str, dst: str, run_id: int) -> dict[str, Any]:
    if src == dst:
        raise CliError("VALIDATION_ERROR", "cannot merge a person into itself")
    moved: dict[str, int] = {}
    with transaction(conn):
        for pid in (src, dst):
            r = conn.execute("SELECT status FROM persons WHERE id = ?", (pid,)).fetchone()
            if r is None:
                raise CliError("NOT_FOUND", f"person {pid} not found")
            if r["status"] != "active":
                raise CliError("CONFLICT", f"person {pid} is {r['status']}")
        conn.execute("UPDATE person_aliases SET person_id = ? WHERE person_id = ?", (dst, src))  # (alias_key, platform) is globally unique, so no clashes
        moved["aliases"] = conn.execute("SELECT COUNT(*) FROM person_aliases WHERE person_id = ?", (dst,)).fetchone()[0]
        for a in conn.execute("SELECT id, content_id, source_id, role FROM person_appearances WHERE person_id = ?", (src,)).fetchall():
            if conn.execute("SELECT 1 FROM person_appearances WHERE person_id = ? AND content_id IS ? AND source_id IS ? AND role = ?",
                            (dst, a["content_id"], a["source_id"], a["role"])).fetchone():
                conn.execute("UPDATE person_appearances SET match_status = 'rejected', evidence = COALESCE(evidence, '') || ' [merged duplicate]' WHERE id = ?", (a["id"],))
            else:
                conn.execute("UPDATE person_appearances SET person_id = ? WHERE id = ?", (dst, a["id"]))
        for table in ("card_citations", "content_segments", "contents", "sources"):
            cur = conn.execute(f"UPDATE {table} SET person_id = ? WHERE person_id = ?", (dst, src))
            moved[table] = cur.rowcount
        skipped = 0
        for sk in conn.execute("SELECT id, skill_name, category FROM person_skills WHERE person_id = ?", (src,)).fetchall():
            if conn.execute("SELECT 1 FROM person_skills WHERE person_id = ? AND skill_name = ? AND category = ?", (dst, sk["skill_name"], sk["category"])).fetchone():
                skipped += 1
            else:
                conn.execute("UPDATE person_skills SET person_id = ? WHERE id = ?", (dst, sk["id"]))
        moved["person_skills_skipped"] = skipped
        moved["links"] = conn.execute("UPDATE OR IGNORE person_links SET person_id = ? WHERE person_id = ?", (dst, src)).rowcount
        moved["images"] = conn.execute("UPDATE OR IGNORE person_images SET person_id = ? WHERE person_id = ?", (dst, src)).rowcount
        if not conn.execute("SELECT avatar_path FROM persons WHERE id = ?", (dst,)).fetchone()[0]:
            conn.execute("UPDATE persons SET avatar_path = (SELECT avatar_path FROM persons WHERE id = ?), avatar_sha256 = (SELECT avatar_sha256 FROM persons WHERE id = ?), "
                         "avatar_mime = (SELECT avatar_mime FROM persons WHERE id = ?) WHERE id = ?", (src, src, src, dst))
        conn.execute("UPDATE persons SET status = 'merged', merged_into = ?, updated_at = ? WHERE id = ?", (dst, utc_now(), src))
        conn.execute("UPDATE persons SET updated_at = ? WHERE id = ?", (utc_now(), dst))  # fires the persons_fts refresh trigger (aliases moved)
        runs.renew(conn, run_id)
    return {"merged": src, "into": dst, "moved": moved, "note": "rebuild the rulebook of the target person (`person-skill-synthesizer`)"}


def review_appearance(conn: sqlite3.Connection, appearance_id: int, action: str, to_person: str | None = None) -> dict[str, Any]:
    """Resolve a `needs_review` appearance: confirm, reject, or reassign it to another person."""
    if action not in ("confirm", "reject", "reassign"):
        raise CliError("USAGE", "action must be confirm, reject or reassign")
    with transaction(conn):
        a = conn.execute("SELECT * FROM person_appearances WHERE id = ?", (appearance_id,)).fetchone()
        if a is None:
            raise CliError("NOT_FOUND", f"appearance {appearance_id} not found")
        if action == "confirm":
            conn.execute("UPDATE person_appearances SET match_status = 'confirmed', match_confidence = MAX(match_confidence, 0.9) WHERE id = ?", (appearance_id,))
        elif action == "reject":
            conn.execute("UPDATE person_appearances SET match_status = 'rejected' WHERE id = ?", (appearance_id,))
            if a["content_id"]:
                conn.execute("UPDATE card_citations SET person_id = NULL WHERE content_id = ? AND person_id = ?", (a["content_id"], a["person_id"]))
        else:
            if not to_person or conn.execute("SELECT 1 FROM persons WHERE id = ?", (to_person,)).fetchone() is None:
                raise CliError("NOT_FOUND", f"person {to_person} not found")
            conn.execute("UPDATE person_appearances SET match_status = 'rejected' WHERE id = ?", (appearance_id,))
            if a["content_id"]:
                conn.execute("UPDATE card_citations SET person_id = ? WHERE content_id = ? AND person_id = ?", (to_person, a["content_id"], a["person_id"]))
            dup = conn.execute("SELECT id FROM person_appearances WHERE person_id = ? AND content_id IS ? AND source_id IS ? AND role = ?", (to_person, a["content_id"], a["source_id"], a["role"])).fetchone()
            if dup is None:
                conn.execute("INSERT INTO person_appearances (person_id, content_id, source_id, role, match_confidence, match_status, evidence) VALUES (?, ?, ?, ?, 1.0, 'confirmed', 'reassigned by user')",
                             (to_person, a["content_id"], a["source_id"], a["role"]))
    return {"appearance_id": appearance_id, "action": action, "to": to_person}


# --- images ---------------------------------------------------------------------------------------------------------

def _record_image(conn: sqlite3.Connection, person_id: str, img: dict[str, Any], kind: str, platform: str | None, primary: bool | None, run_id: int) -> dict[str, Any]:
    with transaction(conn):
        cur = conn.execute(
            """INSERT OR IGNORE INTO person_images (person_id, kind, platform, source_url, path, sha256, mime, width, height, bytes, run_id)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (person_id, kind, platform, img["source_url"], img["path"], img["sha256"], img["mime"], img["width"], img["height"], img["bytes"], run_id))
        new = bool(cur.rowcount)
        has = conn.execute("SELECT avatar_path FROM persons WHERE id = ?", (person_id,)).fetchone()[0]
        made_primary = False
        if kind == "avatar" and (primary or (primary is None and not has)):
            conn.execute("UPDATE persons SET avatar_path = ?, avatar_sha256 = ?, avatar_mime = ?, avatar_fetched_at = ?, updated_at = ? WHERE id = ?",
                         (img["path"], img["sha256"], img["mime"], utc_now(), utc_now(), person_id))
            made_primary = True
    return {"person_id": person_id, "kind": kind, "path": img["path"], "sha256": img["sha256"], "width": img["width"], "height": img["height"],
            "new": new, "primary": made_primary}


def image_add(conn: sqlite3.Connection, person_id: str, run_id: int, *, url: str | None = None, file: str | None = None, kind: str = "avatar",
              platform: str | None = None, primary: bool | None = None) -> dict[str, Any]:
    """Store a picture for a person from a URL or a local file. The first avatar becomes the primary one unless `primary` says otherwise."""
    from fsh.core import media
    pid = resolve_id(conn, person_id)
    if (url is None) == (file is None):
        raise CliError("USAGE", "give exactly one of --url or --file")
    img = media.download_image(url, f"persons/{pid}") if url else media.read_file_image(file, f"persons/{pid}")
    return _record_image(conn, pid, img, kind, platform, primary, run_id)


def image_fetch(conn: sqlite3.Connection, person_id: str, run_id: int) -> dict[str, Any]:
    """Download every known avatar URL of a person: `persons.avatar_url` and the `avatar_url` of the sources linked to them. Errors are reported, not raised."""
    pid = resolve_id(conn, person_id)
    urls: list[tuple[str, str | None]] = []
    p = conn.execute("SELECT avatar_url FROM persons WHERE id = ?", (pid,)).fetchone()
    if p and p["avatar_url"]:
        urls.append((p["avatar_url"], None))
    for r in conn.execute("SELECT platform, avatar_url FROM sources WHERE person_id = ? AND avatar_url IS NOT NULL ORDER BY platform, id", (pid,)):
        urls.append((r["avatar_url"], r["platform"]))
    have = {r[0] for r in conn.execute("SELECT source_url FROM person_images WHERE person_id = ?", (pid,))}
    stored, errors, skipped = [], [], 0
    for url, platform in dict.fromkeys(urls):
        if url in have:
            skipped += 1
            continue
        try:
            stored.append(image_add(conn, pid, run_id, url=url, platform=platform))
        except CliError as e:
            errors.append({"url": url, "code": e.code, "message": e.message})
    return {"person_id": pid, "candidates": len(dict.fromkeys(urls)), "stored": stored, "already_stored": skipped, "errors": errors,
            "hint": None if urls else "no avatar_url known: run `profile` for the person's handles with --ingest, link the source with `kb source upsert` (person_id), or give --url/--file"}


def image_list(conn: sqlite3.Connection, person_id: str) -> list[dict[str, Any]]:
    pid = resolve_id(conn, person_id)
    return [dict(r) for r in conn.execute("SELECT * FROM person_images WHERE person_id = ? ORDER BY kind, id", (pid,))]
