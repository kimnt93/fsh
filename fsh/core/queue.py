"""Exploration frontier, knowledge gaps and browsing history (specs/01 §2.7, §6.7; 06 §1)."""

from __future__ import annotations

import re
from datetime import timedelta
from typing import Any, Callable
from urllib.parse import unquote, urlsplit

from fsh.core import budgets, outside, runs
from fsh.core.db import Connection, Row, dumps, loads, transaction
from fsh.core.ids import utc_now
from fsh.core.normalize import quote_key
from fsh.core.output import CliError

TARGET_KINDS = ("url", "handle", "source", "content", "query", "person", "book", "paper")
ACTIONS = ("fetch", "list", "profile", "search", "crawl_source")
ORIGINS = ("user", "mention", "gap", "history", "citation", "person_crosslink", "search_result", "source_refresh", "retry")
STATUSES = ("pending", "in_progress", "done", "failed", "deferred", "skipped")
VERDICTS = ("no_answer", "weak_answer", "conflicting")
SESSION = "session:"  # `origin_ref` of an item that a locked session has named: its address comes from a page
GAP_STATUSES = ("open", "exploring", "filled", "wont_fill")


# --- whom an address names ---------------------------------------------------------------------------------

PEOPLE = frozenset("user users u in profile company channel c author a".split())  # in an address a name stands behind these
WORDS = PEOPLE | frozenset("status post posts p r t watch shorts video videos comment comments item abs pub feed update permalink groups thread story article articles news note notes archive".split())
NOBODY = frozenset("home search explore hashtag tags tag topics i login about".split())


def name_in(address: str) -> str:
    """The name of an author in the address of their page or of one of their posts, or ""."""
    try:
        parts = [p for p in unquote(urlsplit(address).path).split("/") if p]
    except ValueError:
        return ""
    if parts and parts[0].lower() in PEOPLE:
        name = parts[1] if len(parts) > 1 else ""
    else:
        name = parts[0] if parts and (len(parts) == 1 or parts[1].lower() in WORDS) else ""
    return "" if name.lower() in WORDS | NOBODY or re.search(r"\s", name) or len(name) > 100 else name


# --- the items --------------------------------------------------------------------------------------------

def add(conn: Connection, item: dict[str, Any], run_id: int) -> dict[str, Any]:
    """Insert a queue item; duplicates (same target, platform, action) are ignored and returned as `existing`."""
    problems = []
    if item.get("target_kind") not in TARGET_KINDS:
        problems.append({"path": "/target_kind", "problem": f"must be one of {', '.join(TARGET_KINDS)}"})
    if item.get("origin") not in ORIGINS:
        problems.append({"path": "/origin", "problem": f"must be one of {', '.join(ORIGINS)}"})
    if item.get("action", "fetch") not in ACTIONS:
        problems.append({"path": "/action", "problem": f"must be one of {', '.join(ACTIONS)}"})
    pr = item.get("priority", 0.5)
    if not isinstance(pr, (int, float)) or not 0 <= pr <= 1:
        problems.append({"path": "/priority", "problem": "must be between 0 and 1"})
    if not item.get("target"):
        problems.append({"path": "/target", "problem": "required"})
    if problems:
        raise CliError("VALIDATION_ERROR", "queue item failed validation", details=problems)
    platform, action = item.get("platform", ""), item.get("action", "fetch")
    from fsh.core import forget
    forget.refuse_item(conn, item["target"], platform)
    with transaction(conn):
        # `main`: for an agent the address of an item that a session has named is empty in the view, and the table would refuse the second one
        row = conn.execute("SELECT id, status, origin_ref FROM main.explore_queue WHERE target = ? AND platform = ? AND action = ?", (item["target"], platform, action)).fetchone()
        if row and outside.is_locked(conn) and (row["origin_ref"] or "").startswith(SESSION):
            return {"id": row["id"], "status": "existing"}
        if row:
            return {"id": row["id"], "status": "existing", "queue_status": row["status"]}
        cur = conn.execute(
            "INSERT INTO explore_queue (target, target_kind, platform, action, origin, origin_ref, reason, priority, run_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (item["target"], item["target_kind"], platform, action, item["origin"], item.get("origin_ref"), item.get("reason"), pr, run_id))
    return {"id": int(cur.lastrowid), "status": "created"}


def next_items(conn: Connection, limit: int = 5, platform: str | None = None, run_id: int | None = None, now: str | None = None, only: Callable[[Row], bool] | None = None) -> list[dict[str, Any]]:
    """Hands out what waits and is due, and what a lease that has ended has left behind; highest priority first. Items of a source whose budget
    is used up stay where they are and are not counted, and so do those of a paused source (DRF-R3) and what `only` does not want. Without `run_id` the lease is held by its number alone."""
    out: list[dict[str, Any]] = []
    with transaction(conn):
        now = now or utc_now()  # only now: this process may have waited for another one
        _clock_was_ahead(conn, now)
        rows = conn.execute("SELECT * FROM explore_queue WHERE (status = 'in_progress' OR status IN ('pending', 'deferred') AND (not_before IS NULL OR not_before <= ?)) " +
                            ("AND platform = ? " if platform else "") + "ORDER BY priority DESC, id", ([now, platform] if platform else [now])).fetchall()
        blocked: dict[str, bool] = {}
        from fsh.core import drift
        paused = drift.Paused(conn)
        for r in rows:
            if len(out) >= limit:
                break
            if outside.is_locked(conn) and (r["origin_ref"] or "").startswith(SESSION):
                continue  # an agent does not see its address: `fsh agent read --item` and `fsh agent run` take it
            if paused.item(r) or only and not only(r):
                continue
            pf = r["platform"]
            if pf and pf not in blocked:
                blocked[pf] = budgets.exhausted(conn, pf)
            if pf and blocked.get(pf):
                continue
            old = runs.lease_of(conn, "queue", r["id"], r["status"] == "in_progress")
            said, lease = runs.ask(old, run_id, now)
            if lease != old:
                runs.keep_lease(conn, "queue", r["id"], lease, now)
            if said == "spent":
                why = f"handed out {lease.hand_outs} times and never finished" + (f"; before that: {r['last_error']}" if r["last_error"] else "")
                conn.execute("UPDATE explore_queue SET status = 'failed', last_error = ?, updated_at = ? WHERE id = ?", (why, now, r["id"]))
            elif said == "handed":
                conn.execute("UPDATE explore_queue SET status = 'in_progress', attempts = attempts + 1, updated_at = ? WHERE id = ?", (now, r["id"]))
                hidden = {"read_with": f"fsh read --item {r['id']}"} if not r["target"] else {}  # an agent outside a session does not see every address
                out.append({**dict(r), **hidden, "status": "in_progress", "attempts": r["attempts"] + 1, "lease": lease.number, "lease_until": lease.ends_at})
    return out


def _clock_was_ahead(conn: Connection, now: str) -> None:
    """An item that was put off "in the future" was put off by a clock that has been corrected since: it waits as long as was asked, from now."""
    conn.execute("UPDATE explore_queue SET not_before = strftime('%Y-%m-%dT%H:%M:%SZ', unixepoch(?) + unixepoch(not_before) - unixepoch(updated_at), 'unixepoch'), updated_at = ? "
                 "WHERE status = 'pending' AND not_before > ? AND updated_at > ?", (now, now, now, now))


BY_HAND = ("skipped", "pending")


def update(conn: Connection, queue_id: int, status: str, error: str | None = None, retry_after_sec: int | None = None, run_id: int | None = None,
           lease: int | None = None, now: str | None = None) -> dict[str, Any]:
    """Whoever holds the newest lease ends the item with any status but `in_progress`; the same lease again gets the same answer. An item that
    nobody holds can be set to `skipped` or `pending` by hand, and `pending` counts its hand-outs from 0 again."""
    if status not in STATUSES:
        raise CliError("USAGE", f"status must be one of {', '.join(STATUSES)}")
    if status == "in_progress":
        raise CliError("USAGE", "only `queue next` hands an item out", "`fsh kb queue next --run <id>` answers with the number and the end of the lease.")
    with transaction(conn):
        now = now or utc_now()
        row = conn.execute("SELECT status FROM explore_queue WHERE id = ?", (queue_id,)).fetchone()
        if row is None:
            raise CliError("NOT_FOUND", f"queue item {queue_id} not found")
        held = runs.lease_of(conn, "queue", queue_id, row["status"] == "in_progress")
        said = runs.speak(held, run_id, lease, status)
        if said == "again":
            return held.answer
        if said == "no" and (lease is not None or status not in BY_HAND or held.held(now)):
            raise runs.not_yours(f"queue item {queue_id}", held, lease, now, "`fsh kb queue next --run <id>` hands items out; only the newest lease ends one. What nobody holds can be set to `skipped` or `pending` by hand.")
        # a deferred item goes back to pending when it becomes due; without a time it is due at once
        not_before = runs.later(now, timedelta(seconds=retry_after_sec)) if retry_after_sec else None
        eff = "pending" if (status == "deferred" and not_before) else status
        conn.execute("UPDATE explore_queue SET status = ?, last_error = ?, not_before = ?, updated_at = ? WHERE id = ?", (eff, error, not_before, now, queue_id))
        answer = {"id": queue_id, "status": eff, "not_before": not_before}
        if said == "yes":
            runs.end_lease(conn, "queue", queue_id, held, status, answer, now)
        else:
            runs.by_hand(conn, "queue", queue_id, held, now, afresh=status == "pending")
    return answer


def remove(conn: Connection, queue_id: int, run_id: int | None = None, now: str | None = None) -> dict[str, Any]:
    with transaction(conn):
        now = now or utc_now()
        row = conn.execute("SELECT status FROM explore_queue WHERE id = ?", (queue_id,)).fetchone()
        if row is None:
            raise CliError("NOT_FOUND", f"queue item {queue_id} not found")
        if runs.has_leases(conn):
            held = runs.lease_of(conn, "queue", queue_id, row["status"] == "in_progress")
            if held.held(now) and held.run != run_id:
                raise runs.not_yours(f"queue item {queue_id}", held, None, now, "Wait until its lease has ended.")
            conn.execute("DELETE FROM leases WHERE kind = 'queue' AND ref = ?", (str(queue_id),))
        n = conn.execute("DELETE FROM explore_queue WHERE id = ?", (queue_id,)).rowcount
    return {"id": queue_id, "removed": n}


def list_items(conn: Connection, status: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
    """`lease_until` stands there while somebody has the item: once that time is over, `next` hands it out again."""
    sql, args = "SELECT * FROM explore_queue q WHERE 1=1", []
    if runs.has_leases(conn):
        sql = ("SELECT q.*, l.number AS lease, CASE WHEN q.status = 'in_progress' AND l.result IS NULL THEN l.ends_at END AS lease_until "
               "FROM explore_queue q LEFT JOIN leases l ON l.kind = 'queue' AND l.ref = CAST(q.id AS TEXT) WHERE 1=1")
    if status:
        sql += " AND status = ?"
        args.append(status)
    return [dict(r) for r in conn.execute(sql + " ORDER BY priority DESC, id LIMIT ?", [*args, limit])]


# --- gaps -------------------------------------------------------------------------------------------------

def gap_add(conn: Connection, query: str, verdict: str, query_card: dict[str, Any] | None, run_id: int) -> dict[str, Any]:
    if verdict not in VERDICTS:
        raise CliError("USAGE", f"verdict must be one of {', '.join(VERDICTS)}")
    key = quote_key(query)
    with transaction(conn):
        for r in conn.execute("SELECT id, query, asked_count FROM knowledge_gaps WHERE status IN ('open', 'exploring')"):
            if quote_key(r["query"]) == key:
                conn.execute("UPDATE knowledge_gaps SET asked_count = asked_count + 1, verdict = ?, updated_at = ? WHERE id = ?", (verdict, utc_now(), r["id"]))
                return {"id": r["id"], "status": "existing", "asked_count": r["asked_count"] + 1}
        cur = conn.execute("INSERT INTO knowledge_gaps (query, query_card_json, verdict, run_id) VALUES (?, ?, ?, ?)",
                           (query, dumps(query_card) if query_card else None, verdict, run_id))
    return {"id": int(cur.lastrowid), "status": "created", "asked_count": 1}


def gap_list(conn: Connection, status: str | None = "open", limit: int = 100) -> list[dict[str, Any]]:
    sql, args = "SELECT * FROM knowledge_gaps WHERE 1=1", []
    if status and status != "any":
        sql += " AND status = ?"
        args.append(status)
    out = []
    for r in conn.execute(sql + " ORDER BY asked_count DESC, id LIMIT ?", [*args, limit]):
        d = dict(r)
        d["query_card"] = loads(d.pop("query_card_json"), None)
        d["filled_by_cards"] = loads(d.pop("filled_by_cards_json"), [])
        out.append(d)
    return out


def gap_update(conn: Connection, gap_id: int, status: str, filled_by: list[int] | None = None) -> dict[str, Any]:
    if status not in GAP_STATUSES:
        raise CliError("USAGE", f"status must be one of {', '.join(GAP_STATUSES)}")
    if status == "filled" and not filled_by:
        raise CliError("VALIDATION_ERROR", "a filled gap needs --filled-by card ids")
    with transaction(conn):
        if conn.execute("SELECT 1 FROM knowledge_gaps WHERE id = ?", (gap_id,)).fetchone() is None:
            raise CliError("NOT_FOUND", f"gap {gap_id} not found")
        conn.execute("UPDATE knowledge_gaps SET status = ?, filled_by_cards_json = COALESCE(?, filled_by_cards_json), updated_at = ? WHERE id = ?",
                     (status, dumps(filled_by) if filled_by else None, utc_now(), gap_id))
    return {"id": gap_id, "status": status, "filled_by_cards": filled_by or []}


# --- history ----------------------------------------------------------------------------------------------

def history_pending(conn: Connection, limit: int = 200) -> list[dict[str, Any]]:
    return [dict(r) for r in conn.execute("SELECT url, title, visit_count, last_visit_at FROM history_entries WHERE triage = 'pending' ORDER BY visit_count DESC, url LIMIT ?", (limit,))]


def history_mark(conn: Connection, urls: list[str], triage: str) -> dict[str, Any]:
    if triage not in ("queued", "not_relevant", "pending"):
        raise CliError("USAGE", "triage must be queued, not_relevant or pending")
    with transaction(conn):
        n = sum(conn.execute("UPDATE history_entries SET triage = ? WHERE url = ?", (triage, u)).rowcount for u in urls)
    return {"marked": n, "triage": triage}
