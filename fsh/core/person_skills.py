"""Person rulebooks stored in `person_skills` (specs/03-pipelines.md §7). Nothing is written to disk (P7)."""

from __future__ import annotations

import re
from typing import Any, Iterable

from fsh.core.cards import TIMESTAMP_RE
from fsh.core.db import Connection, dumps, loads, transaction
from fsh.core.ids import utc_now
from fsh.core.output import CliError
from fsh.core.outside import is_locked
from fsh.core.persons import resolve_id
from fsh.core.records import schema_errors
from fsh.core.runs import produced_by

ORDER = ["overview", "setup_and_screening", "entry_and_execution", "trade_management", "risk_and_sizing", "psychology_and_review", "checklists"]


def validate_skill(conn: Connection, skill: dict[str, Any]) -> tuple[list[dict[str, str]], set[int]]:
    problems = [{"path": e["path"], "problem": e["problem"]} for e in schema_errors("person_skill", skill)]
    ids: set[int] = set()
    if problems:
        return problems, ids
    pid = skill["person_id"]
    if conn.execute("SELECT 1 FROM persons WHERE id = ?", (pid,)).fetchone() is None:
        problems.append({"path": "/person_id", "problem": f"person {pid} does not exist"})
    for i, rule in enumerate(skill["rules"]):
        for cid in rule["card_ids"]:
            ids.add(cid)
            row = conn.execute("SELECT status FROM knowledge_cards WHERE id = ?", (cid,)).fetchone()
            if row is None:
                problems.append({"path": f"/rules/{i}/card_ids", "problem": f"card {cid} does not exist"})
            elif row["status"] != "active":
                problems.append({"path": f"/rules/{i}/card_ids", "problem": f"card {cid} is {row['status']}"})
            elif not conn.execute("SELECT 1 FROM card_backing WHERE card_id = ? AND person_id = ?", (cid, pid)).fetchone():
                problems.append({"path": f"/rules/{i}/card_ids", "problem": f"card {cid} has no citation by {pid}"})
    for field in ("title", "summary", "content_markdown"):
        if TIMESTAMP_RE.search(skill.get(field) or ""):
            problems.append({"path": f"/{field}", "problem": "timestamps are not allowed in rulebooks (use card ids)"})
    for i, rule in enumerate(skill["rules"]):
        if TIMESTAMP_RE.search(rule["rule"]):
            problems.append({"path": f"/rules/{i}/rule", "problem": "timestamps are not allowed in rulebooks"})
    return problems, ids


UNSEEN = "this rulebook repeats words of the texts behind it, so only a person or a locked session reads it. Make it anew from the cards: skill fsh-answer"
RUN = 6  # so many words in a row that a text has, too, were taken from it


def _words(text: str) -> list[str]:
    return re.findall(r"\w+", text.casefold())


def repeats(book: Iterable[str | None], texts: Iterable[str | None]) -> bool:
    """Does a rulebook hold a run of words of one of these texts, or the whole of a short one?"""
    said = [_words(b) for b in book if b]
    runs = {tuple(b[i:i + RUN]) for b in said for i in range(len(b) - RUN + 1)}
    joined = [f" {' '.join(b)} " for b in said]
    for text in texts:
        w = _words(text or "")
        if 2 < len(w) < RUN and any(f" {' '.join(w)} " in b for b in joined) or any(tuple(w[i:i + RUN]) in runs for i in range(len(w) - RUN + 1)):
            return True
    return False


def _behind(conn: Connection, card_ids: Iterable[int]) -> list[str]:
    """The quotes of these cards, and what stands in the texts and translations that they are from."""
    among = (dumps(list(card_ids)),)
    texts = "SELECT content_id FROM card_citations WHERE card_id IN (SELECT value FROM json_each(?))"
    return [r[0] for sql in (f"SELECT quote FROM card_citations WHERE card_id IN (SELECT value FROM json_each(?))", f"SELECT text FROM content_segments WHERE content_id IN ({texts})",
                             f"SELECT text_en FROM segment_translations WHERE content_id IN ({texts})") for r in conn.execute(sql, among)]


def look_at_all(conn: Connection) -> int:
    """For the migration: which of the stored rulebooks an agent outside a session may read (LCK-R1)."""
    found = [r["id"] for r in conn.execute("SELECT id, skill_name, title, summary, content_markdown, rules_json, source_card_ids_json FROM person_skills").fetchall()
             if repeats([r["skill_name"], r["title"], r["summary"], r["content_markdown"], *(str(x.get("rule")) for x in loads(r["rules_json"], []))], _behind(conn, loads(r["source_card_ids_json"], [])))]
    conn.execute("UPDATE person_skills SET with_words = 1 WHERE id IN (SELECT value FROM json_each(?))", (dumps(found),))
    return len(found)


def upsert_skill(conn: Connection, skill: dict[str, Any], run_id: int) -> dict[str, Any]:
    if isinstance(skill, dict) and isinstance(skill.get("person_id"), str):
        skill = {**skill, "person_id": resolve_id(conn, skill["person_id"])}
    problems, ids = validate_skill(conn, skill)
    if problems:
        raise CliError("VALIDATION_ERROR", f"person skill failed validation ({len(problems)} problem(s))", details=problems)
    # An agent outside a session has seen no text, so its rulebook holds none. To compare it would tell it whether a guess is right.
    with_words = not is_locked(conn) and repeats([skill["skill_name"], skill["title"], skill.get("summary"), skill["content_markdown"], *(r["rule"] for r in skill["rules"])], _behind(conn, ids))
    with transaction(conn):
        existing = conn.execute("SELECT id FROM main.person_skills WHERE person_id = ? AND skill_name = ? AND category = ?",
                                (skill["person_id"], skill["skill_name"], skill["category"])).fetchone()
        vals = (skill["title"], skill.get("summary"), skill["content_markdown"], dumps(skill["rules"]), dumps(sorted(ids)),
                produced_by(conn, run_id), run_id, utc_now(), int(with_words))
        if existing:
            conn.execute("UPDATE person_skills SET title = ?, summary = ?, content_markdown = ?, rules_json = ?, source_card_ids_json = ?, produced_by = ?, run_id = ?, updated_at = ?, with_words = ? WHERE id = ?",
                         (*vals, existing["id"]))
            return {"id": existing["id"], "status": "updated"}
        cur = conn.execute("INSERT INTO person_skills (title, summary, content_markdown, rules_json, source_card_ids_json, produced_by, run_id, updated_at, with_words, person_id, skill_name, category) "
                           "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (*vals, skill["person_id"], skill["skill_name"], skill["category"]))
    return {"id": int(cur.lastrowid), "status": "created"}


def get_skills(conn: Connection, person_id: str, skill_name: str | None = None, category: str | None = None) -> list[dict[str, Any]]:
    sql, args = "SELECT id, person_id, skill_name, category, title, summary, content_markdown, rules_json, source_card_ids_json, produced_by, run_id, updated_at, with_words FROM person_skills WHERE person_id = ?", [resolve_id(conn, person_id)]
    if skill_name:
        sql += " AND skill_name = ?"
        args.append(skill_name)
    if category:
        sql += " AND category = ?"
        args.append(category)
    rows = []
    for r in conn.execute(sql, args):
        d = dict(r)
        d["rules"] = loads(d.pop("rules_json"), [])
        d["source_card_ids"] = loads(d.pop("source_card_ids_json"), [])
        d = {k: v for k, v in d.items() if k != "with_words"} if not d["with_words"] else {**d, "with_words": True, **({"note": UNSEEN} if is_locked(conn) else {})}
        rows.append(d)
    rows.sort(key=lambda d: (ORDER.index(d["category"]), d["skill_name"]))
    return rows


def render_markdown(conn: Connection, person_id: str, skill_name: str | None = None, category: str | None = None) -> str:
    p = conn.execute("SELECT canonical_name FROM persons WHERE id = ?", (person_id,)).fetchone()
    if p is None:
        raise CliError("NOT_FOUND", f"person {person_id} not found")
    rows = get_skills(conn, person_id, skill_name, category)
    if not rows:
        raise CliError("NOT_FOUND", f"no rulebook for {person_id}", "the skill fsh-answer says how to write it")
    out = [f"# {p['canonical_name']} — rulebook ({person_id})", ""]
    for r in rows:
        out += [f"## {r['title']}", f"_{r['skill_name']} · {r['category']}_", ""]
        if r["summary"]:
            out += [r["summary"], ""]
        out += [r["content_markdown"].strip() or r.get("note", ""), ""]
    return "\n".join(out).rstrip() + "\n"


def list_skills(conn: Connection, person_id: str | None = None) -> list[dict[str, Any]]:
    sql = "SELECT person_id, skill_name, category, title, updated_at, json_array_length(source_card_ids_json) AS cards FROM person_skills"
    args: list[Any] = []
    if person_id:
        sql += " WHERE person_id = ?"
        args.append(person_id)
    return [dict(r) for r in conn.execute(sql + " ORDER BY person_id, skill_name, category", args)]
