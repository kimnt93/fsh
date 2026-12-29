"""`kb audit`: read-only measurement of how complete and how trustworthy the database is.

An agent's own report is not evidence; this is. Provenance means a content was fetched by a platform skill
(`fetch_method` set, usually a stored raw record); text an agent wrote itself has neither."""

from __future__ import annotations

from collections import defaultdict
from math import comb
from typing import Any, Iterable, NamedTuple

from fsh.core import cards, contradictions, persons
from fsh.core.db import Connection, Row
from fsh.core.ids import parse_since

PROFILE_FIELDS = ("bio", "moniker", "profession", "affiliation", "domains", "homepage", "relevance")


def _n(conn: Connection, sql: str, *a: Any) -> int:
    return conn.execute(sql, a).fetchone()[0]


# --- how good the answers of agents about people are -----------------------------------------------------------

READ_AT = (59, 181)  # judged answers. A count that is looked at after every answer gives luck more chances (PPL-R9)


def shows(judged: int, wrong: int) -> bool:
    """Do that many wrong ones show more than 95 % right? Somebody with a true 95 % makes so few mistakes in at most 5 % of the runs (PPL-R8). Whole numbers only."""
    return 20 * sum(comb(judged, i) * 19 ** (judged - i) for i in range(wrong + 1)) <= 20 ** judged


def most_wrong(judged: int) -> int | None:
    """The most wrong ones that still show it; None: that many answers can show nothing."""
    k, tail = -1, 0
    while k < judged and 20 * (tail := tail + comb(judged, k + 1) * 19 ** (judged - k - 1)) <= 20 ** judged:
        k += 1
    return k if k >= 0 else None


def read(right: Iterable[bool]) -> dict[str, Any]:
    """The answers of one kind in the order in which the owner judged them: how many, and what they show at the last of the two moments."""
    order = list(right)
    at = next((n for n in reversed(READ_AT) if len(order) >= n), None)
    return {"judged": len(order), "wrong": order.count(False), "shows_more_than_95_percent": at is not None and shows(at, order[:at].count(False)), "read_at": at}


class Compared(NamedTuple):
    """An answer of an agent beside that of the owner, who did not see it. `what` and `said` are words of `persons.ANSWERS`."""

    review: int
    kind: str  # what the question is about: mention, appearance or link
    first: int  # the first answer of the owner
    model: str
    what: str
    ground: str
    said: str
    person: str | None  # whom the owner means, or does not
    at: str
    right: bool


def compared(conn: Connection) -> list[Compared]:
    """A case is a question that the owner has answered in `fsh persons review`, where the answer of the agent is hidden (`seconds` is set). The agent's last answer
    before the first of the owner is compared with the last one of the owner; who was merged since is one person."""
    if not persons.has_proposals(conn):
        return []
    rows: dict[int, list[Row]] = defaultdict(list)
    for d in conn.execute("SELECT d.*, a.model, r.kind FROM person_decisions d JOIN person_reviews r ON r.id = d.review_id LEFT JOIN agent_runs a ON a.id = d.run_id "
                          "WHERE d.review_id IN (SELECT review_id FROM person_decisions WHERE seconds IS NOT NULL AND by = 'owner' AND answer <> 'owner') ORDER BY d.id"):
        rows[d["review_id"]].append(d)
    out = []
    for answers in rows.values():
        first = next(d for d in answers if d["by"] == "owner" and d["seconds"] is not None and d["answer"] != "owner")
        last = [d for d in answers if d["by"] == "owner" and d["answer"] != "owner"][-1]
        said = [d for d in answers if d["by"] == "agent" and d["id"] < first["id"]]
        if said and said[-1]["ground"]:  # else the agent has left it to the owner, or it is an answer from before migration 017
            agent, what = said[-1], said[-1]["proposed"] or said[-1]["answer"]
            who = [persons.resolve_id(conn, d["person_id"]) if d["person_id"] else None for d in (agent, last)]
            out.append(Compared(first["review_id"], first["kind"], first["id"], (agent["model"] or "").strip() or "not stated", what.replace("_", "-"), agent["ground"], last["answer"].replace("_", "-"), who[1],
                                last["created_at"], what == last["answer"] and (what not in ("same", "not_same") or who[0] == who[1])))
    return sorted(out, key=lambda c: c.first)


def answers_of_agents(conn: Connection) -> dict[str, dict[str, Any]]:
    """For each model: how often the owner agreed (`compared`)."""
    out: dict[str, dict[str, Any]] = {}
    for c in compared(conn):
        entry = out.setdefault(c.model, {}).setdefault(c.what, {"right": [], "by_ground": {}})
        entry["right"].append(c.right)
        of = entry["by_ground"].setdefault(c.ground, {"judged": 0, "wrong": 0})
        of["judged"], of["wrong"] = of["judged"] + 1, of["wrong"] + (not c.right)
    return {model: {what: {**read(e["right"]), "by_ground": e["by_ground"]} for what, e in kinds.items()} for model, kinds in out.items()}


def run(conn: Connection, limit: int = 15) -> dict[str, Any]:
    out: dict[str, Any] = {}
    unsourced = [r[0] for r in conn.execute(
        "SELECT k.id FROM knowledge_cards k WHERE k.status = 'active' AND NOT EXISTS ("
        " SELECT 1 FROM card_citations cc JOIN contents c ON c.id = cc.content_id WHERE cc.card_id = k.id AND cc.withdrawn_at IS NULL AND c.fetch_method IS NOT NULL)")]
    quoteless = [r[0] for r in conn.execute("SELECT id FROM knowledge_cards k WHERE status = 'active' AND NOT EXISTS (SELECT 1 FROM card_citations WHERE card_id = k.id AND withdrawn_at IS NULL) ORDER BY id")]
    low = cards.too_low(conn, [r[0] for r in conn.execute("SELECT id FROM knowledge_cards WHERE status = 'active' ORDER BY id")])
    out["cards"] = {"active": _n(conn, "SELECT COUNT(*) FROM knowledge_cards WHERE status = 'active'"),
                    "retired": _n(conn, "SELECT COUNT(*) FROM knowledge_cards WHERE status = 'retired'"),
                    "unsourced_active": len(unsourced), "unsourced_ids": unsourced[:limit],
                    "active_without_live_quote": len(quoteless), "without_live_quote_ids": quoteless[:limit],
                    "evidence_too_low": len(low), "evidence_too_low_ids": low[:limit],
                    "suspended": _n(conn, "SELECT COUNT(*) FROM card_suspensions s JOIN knowledge_cards k ON k.id = s.card_id WHERE s.ended_at IS NULL AND k.status = 'retired'"),
                    "without_person": _n(conn, "SELECT COUNT(*) FROM knowledge_cards k WHERE k.status = 'active' AND NOT EXISTS (SELECT 1 FROM card_backing WHERE card_id = k.id AND person_id IS NOT NULL)")}
    out["contradictions"] = {s: 0 for s in contradictions.STATES} | {r[0]: r[1] for r in conn.execute(f"SELECT m.state, COUNT(*) FROM contradictions x JOIN contradiction_moves m ON m.id = {contradictions.LAST} GROUP BY 1")}
    out["contents"] = {
        "total": _n(conn, "SELECT COUNT(*) FROM contents"),
        "fetched_with_text": _n(conn, "SELECT COUNT(*) FROM contents WHERE fetch_method IS NOT NULL AND process_status != 'metadata_only'"),
        "metadata_only": _n(conn, "SELECT COUNT(*) FROM contents WHERE process_status = 'metadata_only'"),
        "without_provenance": _n(conn, "SELECT COUNT(*) FROM contents WHERE fetch_method IS NULL AND process_status != 'metadata_only'"),
        "mined_processed": _n(conn, "SELECT COUNT(*) FROM contents WHERE process_status = 'processed'"),
        "fetched_not_mined": _n(conn, "SELECT COUNT(*) FROM contents WHERE fetch_method IS NOT NULL AND process_status IN ('new','processing')"),
        "by_platform": {r[0]: {"total": r[1], "fetched": r[2], "processed": r[3]} for r in conn.execute(
            "SELECT platform, COUNT(*), SUM(fetch_method IS NOT NULL AND process_status != 'metadata_only'), SUM(process_status = 'processed') FROM contents GROUP BY 1 ORDER BY 2 DESC, 1")},
    }
    missing = {f: _n(conn, f"SELECT COUNT(*) FROM persons WHERE status = 'active' AND ({f} IS NULL OR TRIM({f}) = '')") for f in PROFILE_FIELDS}
    missing["avatar"] = _n(conn, "SELECT COUNT(*) FROM persons WHERE status = 'active' AND avatar_path IS NULL")
    out["persons"] = {
        "active": _n(conn, "SELECT COUNT(*) FROM persons WHERE status = 'active'"),
        "missing_field": missing,
        "without_confirmed_link": _n(conn, "SELECT COUNT(*) FROM persons p WHERE p.status = 'active' AND NOT EXISTS (SELECT 1 FROM person_links WHERE person_id = p.id AND match_status = 'confirmed')"),
        "without_source": _n(conn, "SELECT COUNT(*) FROM persons p WHERE p.status = 'active' AND NOT EXISTS (SELECT 1 FROM sources WHERE person_id = p.id)"),
        "without_active_card": _n(conn, "SELECT COUNT(*) FROM persons p WHERE p.status = 'active' AND NOT EXISTS (SELECT 1 FROM card_backing cc JOIN knowledge_cards k ON k.id = cc.card_id WHERE cc.person_id = p.id AND k.status = 'active')"),
        "without_rulebook": _n(conn, "SELECT COUNT(*) FROM persons p WHERE p.status = 'active' AND NOT EXISTS (SELECT 1 FROM person_skills WHERE person_id = p.id)"),
    }
    out["links"] = {
        "confirmed": _n(conn, "SELECT COUNT(*) FROM person_links WHERE match_status = 'confirmed'"),
        "needs_review": _n(conn, "SELECT COUNT(*) FROM person_links WHERE match_status = 'needs_review'"),
        "rejected": _n(conn, "SELECT COUNT(*) FROM person_links WHERE match_status = 'rejected'"),
        "confirmed_with_thin_evidence": _n(conn, "SELECT COUNT(*) FROM person_links WHERE match_status = 'confirmed' AND (LENGTH(COALESCE(evidence, '')) < 30 OR evidence LIKE 'Official homepage%' OR evidence LIKE 'Wikipedia biography%')"),
    }
    if persons.has_reviews(conn):
        waiting = persons.review_list(conn, limit=0)["waiting"]
        out["people_review"] = {"wait_for_an_agent": waiting["open"], "wait_for_the_owner": waiting["owner"], "owner_minutes_last_7_days": round(persons.owner_seconds(conn, parse_since("7d") or "") / 60, 1), "agents": answers_of_agents(conn)}
    out["sources"] = {"total": _n(conn, "SELECT COUNT(*) FROM sources"),
                      "without_person": _n(conn, "SELECT COUNT(*) FROM sources WHERE person_id IS NULL"),
                      "by_platform": {r[0]: r[1] for r in conn.execute("SELECT platform, COUNT(*) FROM sources GROUP BY 1 ORDER BY 2 DESC, 1")}}
    out["queue"] = {r[0]: r[1] for r in conn.execute("SELECT status, COUNT(*) FROM explore_queue GROUP BY 1")}
    out["backlog"] = [dict(r) for r in conn.execute(
        "SELECT p.id, p.canonical_name, "
        " (SELECT COUNT(*) FROM sources s WHERE s.person_id = p.id) AS sources, "
        " (SELECT COUNT(*) FROM contents c JOIN sources s ON s.id = c.source_id WHERE s.person_id = p.id) AS listed, "
        " (SELECT COUNT(*) FROM contents c JOIN sources s ON s.id = c.source_id WHERE s.person_id = p.id AND c.fetch_method IS NOT NULL AND c.process_status != 'metadata_only') AS fetched, "
        " (SELECT COUNT(DISTINCT cc.card_id) FROM card_backing cc JOIN knowledge_cards k ON k.id = cc.card_id WHERE cc.person_id = p.id AND k.status = 'active') AS cards, "
        " (SELECT COUNT(*) FROM person_links l WHERE l.person_id = p.id AND l.match_status = 'confirmed') AS links "
        "FROM persons p WHERE p.status = 'active' ORDER BY cards ASC, fetched ASC, listed DESC LIMIT ?", (limit,))]
    todo = []
    if quoteless:
        todo.append(f"{len(quoteless)} active cards have no live quote: bring a quote back (`card quote --restore`) or retire them")
    if low:
        todo.append(f"{len(low)} active cards show less evidence than their strongest quote: read it, then `fsh card update <id> --file patch.json --reason \"…\" --run R` with {{\"evidence_level_upgrade\": \"<level of that quote>\"}}")
    if out["contradictions"]["open"]:
        todo.append(f"{out['contradictions']['open']} contradictions are open: read both sources and decide (fsh review list --type contradiction)")
    if out["cards"]["unsourced_active"]:
        todo.append(f"{out['cards']['unsourced_active']} active cards cite no fetched content: retire them or re-mine from the real source")
    if out["contents"]["without_provenance"]:
        todo.append(f"{out['contents']['without_provenance']} contents have text but no fetch_method: re-fetch them with the platform skill")
    if out["links"]["confirmed_with_thin_evidence"]:
        todo.append(f"{out['links']['confirmed_with_thin_evidence']} confirmed links have thin evidence: open each page and write what you saw")
    if out["links"]["needs_review"]:
        todo.append(f"{out['links']['needs_review']} links wait for review: the user decides them with `fsh persons review`")
    if out["persons"]["without_active_card"]:
        todo.append(f"{out['persons']['without_active_card']} people have no active card: fetch and mine their best content")
    if out["contents"]["fetched_not_mined"]:
        todo.append(f"{out['contents']['fetched_not_mined']} fetched contents are not mined yet (skill fsh-cards)")
    if out["sources"]["without_person"]:
        todo.append(f"{out['sources']['without_person']} sources have no person: skill fsh-people")
    from fsh.core import taxonomy
    unlisted = {k: v["unlisted_values"] for k, v in taxonomy.build(conn).items() if v.get("unlisted_values") and not k.startswith("skills")}
    out["unlisted_values"] = unlisted
    if unlisted:
        todo.append("values outside the static classification (counted as `other`): " + "; ".join(f"{k}: {', '.join(v[:5])}" for k, v in unlisted.items()) + " (use a listed value; docs/agent-guide.md)")
    out["todo"] = todo
    return out
