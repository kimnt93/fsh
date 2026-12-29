"""Numbers about the whole database: `stats`, `audit`, `taxonomy`."""

from __future__ import annotations

from typing import Any

from fsh.commands._call import Call, Leaves
from fsh.core.db import Connection
from fsh.core.output import Result


def _count_by(conn: Connection, sql: str) -> dict[str, int]:
    return {str(r[0]): r[1] for r in conn.execute(sql)}


STAT_TABLES = ["sources", "contents", "content_segments", "knowledge_cards", "card_citations", "card_links",
               "dedup_decisions", "vocabulary", "persons", "person_aliases", "person_appearances", "person_skills",
               "explore_queue", "knowledge_gaps", "agent_runs", "lessons", "feedback", "browser_sessions"]


def _stats(call: Call) -> Result:
    conn = call.conn()
    data: dict[str, Any] = {"tables": {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in STAT_TABLES}}
    data["contents_by_status"] = _count_by(conn, "SELECT process_status, COUNT(*) FROM contents GROUP BY 1")
    data["contents_by_platform"] = _count_by(conn, "SELECT platform, COUNT(*) FROM contents GROUP BY 1")
    data["sources_by_platform"] = _count_by(conn, "SELECT platform, COUNT(*) FROM sources GROUP BY 1")
    data["links_by_platform"] = _count_by(conn, "SELECT platform, COUNT(*) FROM person_links WHERE platform IS NOT NULL AND platform != '' GROUP BY 1")
    data["cards_by_status"] = _count_by(conn, "SELECT status, COUNT(*) FROM knowledge_cards GROUP BY 1")
    data["cards_by_category"] = _count_by(conn, "SELECT category, COUNT(*) FROM knowledge_cards WHERE status = 'active' GROUP BY 1")
    data["top_persons"] = [dict(r) for r in conn.execute(
        "SELECT p.id, p.canonical_name, s.cards, s.appearances FROM person_stats s JOIN persons p ON p.id = s.person_id ORDER BY s.cards DESC, p.id LIMIT 10")]
    data["open_gaps"] = conn.execute("SELECT COUNT(*) FROM knowledge_gaps WHERE status = 'open'").fetchone()[0]
    data["queue_by_status"] = _count_by(conn, "SELECT status, COUNT(*) FROM explore_queue GROUP BY 1")
    data["sessions"] = {"domains": conn.execute("SELECT COUNT(*) FROM browser_sessions").fetchone()[0],
                        "by_login_state": _count_by(conn, "SELECT login_state, COUNT(*) FROM browser_sessions GROUP BY 1")}
    if call.args.support:
        from fsh.core import cards
        data["cards_by_support"] = cards.by_support(conn, call.ctx.now)
    return Result(data)


def _audit(call: Call) -> Result:
    """Read-only completeness and provenance report; the numbers to trust instead of an agent's summary."""
    from fsh.core import audit
    return Result(audit.run(call.conn(), call.args.limit))


def _taxonomy(call: Call) -> Result:
    from fsh.core import taxonomy
    data = taxonomy.build(call.conn(), call.args.entity)
    if call.args.entity in (None, "skills"):
        data["_skill_group"] = taxonomy.skill_groups()
    return Result(data, [f"{k}: values outside the static list counted as catch-all: {', '.join(v['unlisted_values'][:8])}" for k, v in data.items() if isinstance(v, dict) and v.get("unlisted_values")])


def stats(g: Leaves) -> None:
    p = g.single(_stats)
    p.add_argument("--support", action="store_true", help="also the active cards by the tens of their support today; of more than 4,000 cards it is an estimate from 2,000 of them (`looked_at` and `of` say so)")


def audit(g: Leaves) -> None:
    p = g.single(_audit)
    p.add_argument("--limit", type=int, default=15, help="rows of the per-person backlog")


def taxonomy(g: Leaves) -> None:
    p = g.single(_taxonomy)
    p.add_argument("--entity", choices=["people", "cards", "content", "sources", "skills", "vocab", "rulebooks"])
