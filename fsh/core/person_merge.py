"""Two records of one person become one, and two again (FSH-09; MRG-R1 to MRG-R5 in `logic.json`).

A merge writes down every row that it moves; an undo moves these rows back and no other. Whom a row belonged to is all that a merge changes in it.

What happens when both people have the same thing (`SAME`): the row of the merged person stays as it is, with its person, and is not lost: that person leads
to the other one, so it counts for them, too. The record of the person who stays is not changed at all, its picture included."""

from __future__ import annotations

import sqlite3
from collections import defaultdict
from typing import Any

from fsh.core import evidence, persons, runs
from fsh.core.db import dumps, loads, transaction
from fsh.core.ids import utc_now
from fsh.core.output import CliError

# Every table with rows of a person, and its key without the person. `tests/integration/test_person_columns.py` compares this with the schema.
MOVES: dict[str, tuple[str, ...]] = {
    "card_citations": ("id",), "content_segments": ("id",), "contents": ("id",), "sources": ("id",), "mentions": ("id",), "person_aliases": ("alias_key", "platform"),
    "person_appearances": ("id",), "person_links": ("id",), "person_images": ("id",), "person_skills": ("id",), "person_decisions": ("id",), "person_calls": ("call",),
    "person_names": ("name",), "name_words": ("word", "name")}
# What one person can have only once: here the row of the merged person stays where it is.
SAME: dict[str, tuple[str, ...]] = {
    "person_appearances": ("content_id", "source_id", "role"), "person_links": ("url",), "person_images": ("sha256",), "person_skills": ("skill_name", "category"),
    "person_names": ("name",), "name_words": ("word", "name")}
# Places that name a person and are read through `merged_into`: a merge leaves them as they are.
FOLLOWED: dict[tuple[str, str], str] = {
    ("quote_states", "person_id"): "who it was on that day; `support.leads` names the person they are now, and an undo corrects what was written since (`_who_it_was`)", ("persons", "merged_into"): "a chain stays a chain, so each undo takes out its own link", ("person_merges", "src"): "the record itself", ("person_merges", "dst"): "the record itself",
    ("person_reviews", "candidates_json"): "shown as they were found; `persons._review` names the person they are now", ("persons_fts", "person_id"): "an index: search follows the person",
    ("legacy_id_map", "new_id"): "what migration 003 has done", ("embeddings", "ref"): "a vector of a merged person is not searched",
    ("explore_queue", "target"): "a person to explore is looked up by the id", ("feedback", "target_id"): "what the user has rated"}


def _must_have_merges(conn: sqlite3.Connection) -> None:
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'person_merges'").fetchone() is None:
        raise CliError("CONFLICT", "the database keeps no record of merges yet", "run `fsh kb migrate` (a backup is taken first)")


def _key(table: str, prefix: str = "") -> str:
    return f"json_array({', '.join(prefix + c for c in MOVES[table])})"


# --- may the two be one? --------------------------------------------------------------------------------------------------------

def _as_mentions(p: evidence.Person, said: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """A person as sources would name them: one mention for each account, all with the name, the employer and every id. `said`: the texts that are linked to them."""
    about = {"name": p.names[0] if p.names else None, "affiliation": "; ".join(p.employers), "registry": {k: sorted(v) for k, v in p.registry.items()}}
    found = [evidence.mention(**about, platform=a.platform, account_id=a.account_id, handle=a.handle, links=sorted({u for m in said if evidence.same_account(evidence.account(m), a) for u in m.get("links", [])}))
             for a in p.accounts]
    return found or [evidence.mention(**about)]


def _family(known: persons._Known, pid: str) -> str:
    return dumps([pid, *(i for i in known.merged if known.real(i) == pid)])


def _said(known: persons._Known, pid: str) -> list[dict[str, Any]]:
    return [loads(r[0], {}) for r in known.conn.execute(f"SELECT said_json FROM mentions WHERE person_id {persons.AMONG} LIMIT 1000", (_family(known, pid),))]


class _Facts:
    """The accounts, ids and pages of some statements."""

    def __init__(self) -> None:
        self.accounts: list[evidence.Account] = []
        self.ids: set[tuple[str, str]] = set()
        self.pages: set[str] = set()

    def add(self, said: dict[str, Any], but: _Facts | None = None) -> None:
        a = evidence.account(said)
        if a and not (but and but.has(a)):
            self.accounts.append(a)
        self.ids |= {(k, i) for k, found in evidence.registry_of(said.get("registry")).items() for i in found} - (but.ids if but else set())

    def has(self, a: evidence.Account) -> bool:
        return any(evidence.same_account(a, b) for b in self.accounts)


def _without_agents_word(known: persons._Known, pid: str) -> tuple[evidence.Person, list[dict[str, Any]]]:
    """The person and the texts linked to them, without what rests only on an agent's `same` or `new`: that proves no merge, or an agent could make its own proof (MRG-R5).
    Out goes what the question said that it answered, all that a record holds which it made, and what a text states that was linked by such facts alone. What the
    owner has decided stays, and so does what a text states that was linked by other proof."""
    conn, p, family = known.conn, known.person(pid), _family(known, pid)
    assert p
    owner, agent, texts = _Facts(), _Facts(), []
    decided = conn.execute(f"SELECT d.by, d.answer, d.person_id, r.kind, r.subject, r.status, r.said_json FROM person_decisions d JOIN person_reviews r ON r.id = d.review_id WHERE d.person_id {persons.AMONG} "
                           "AND d.answer IN ('same', 'new') AND (d.by <> 'owner' OR d.removed_at IS NULL)", (family,)).fetchall()
    for d in decided:
        if d["by"] == "owner" and d["status"] == "settled":  # asked again, it may say more than the owner has seen
            owner.add(loads(d["said_json"], {}))
            owner.pages |= {r[0] for r in conn.execute("SELECT url FROM person_links WHERE id = ? AND ? = 'link'", (d["subject"], d["kind"]))}
    for d in decided:
        if d["by"] != "owner":
            agent.add(loads(d["said_json"], {}), owner)
            agent.pages |= {r[0] for r in conn.execute("SELECT url FROM person_links WHERE id = ? AND ? = 'link'", (d["subject"], d["kind"]))} - owner.pages
            if d["answer"] == "new":
                r = conn.execute("SELECT external_ids FROM persons WHERE id = ?", (d["person_id"],)).fetchone()
                agent.add({"registry": persons._registry(r[0]) if r else {}}, owner)
                for a in conn.execute("SELECT platform, alias AS handle FROM person_aliases WHERE person_id = ? AND platform <> ''", (d["person_id"],)):
                    agent.add(dict(a), owner)
    for r in conn.execute(f"SELECT said_json, proof FROM mentions WHERE person_id {persons.AMONG} LIMIT 1000", (family,)):
        said, why = loads(r["said_json"], {}), r["proof"] or ""
        if why.startswith("decided by the agent: "):
            agent.add(said, owner)
        else:
            texts.append((said, set(why.split("; "))))
    grows = True
    while grows:
        only = evidence.Person(pid, accounts=tuple(agent.accounts), registry={k: frozenset(i for kind, i in agent.ids if kind == k) for k in evidence.REGISTRY},
                               pages=tuple(page for page in p.pages if page.url in agent.pages))
        weak = [t for t in texts if t[1] <= {w for c in evidence.judge(t[0], [only]).candidates for w in c.proof}]
        texts = [t for t in texts if t not in weak]
        for said, _ in weak:
            agent.add(said, owner)
        grows = bool(weak)
    good = owner
    for said, _ in texts:
        good.add(said)
    return p._replace(accounts=tuple(a for a in p.accounts if good.has(a) or not agent.has(a)), pages=tuple(page for page in p.pages if page.url not in agent.pages),
                      registry={k: frozenset(i for i in found if (k, i) in good.ids or (k, i) not in agent.ids) for k, found in p.registry.items()}), [said for said, _ in texts]


def proof(known: persons._Known, a: str, b: str) -> tuple[list[str], list[str]]:
    """What proves that the two are one person, and what speaks against it: `evidence.judge` is asked about each as if a text named them (PPL-R1).
    Everything that is known speaks against it, but an agent's own decisions do not speak for it."""
    found: dict[str, None] = {}
    against: dict[str, None] = {}
    for one, other in ((a, b), (b, a)):
        for m in _as_mentions(known.person(one), _said(known, one)):  # type: ignore[arg-type]
            near = {p.id: p for p in known.near(persons._Subject(m, None), frozenset()) if p.id != one}
            near.setdefault(other, known.person(other))  # type: ignore[arg-type]
            for c in evidence.judge(m, near.values()).candidates:
                if c.id == other:
                    against |= dict.fromkeys(c.against)
                elif c.proof:
                    against[f"there is proof for {c.id}, too"] = None
    alone = {pid: _without_agents_word(known, pid) for pid in (a, b)}
    for one, other in ((a, b), (b, a)):
        for m in _as_mentions(*alone[one]):
            found |= dict.fromkeys(w for c in evidence.judge(m, [alone[other][0]]).candidates for w in c.proof)
    return list(found), list(against)


def told_apart(known: persons._Known, a: str, b: str) -> list[int]:
    """The questions of which the owner says "not the same person" of one of the two about something that is the other one's. An agent's word forbids no merge."""
    conn, found = known.conn, []
    for d in conn.execute("SELECT d.person_id, r.* FROM person_decisions d JOIN person_reviews r ON r.id = d.review_id WHERE d.answer = 'not_same' AND d.by = 'owner' AND d.removed_at IS NULL AND d.person_id IS NOT NULL ORDER BY r.id").fetchall():
        refused = known.real(d["person_id"])
        if refused not in (a, b):
            continue
        other, row = b if refused == a else a, persons._row_of(conn, d) if d["kind"] != "mention" else None
        if d["said_json"] == "{}" and row is None:  # the row it was about is gone
            continue
        s = persons._subject_of(conn, d, row)
        if (any(x["person_id"] and x["answer"] in ("same", "new") and known.real(x["person_id"]) == other for x in known.decisions(s))
                or any(m["person_id"] and known.real(m["person_id"]) == other for m in persons._mentions_of(conn, s))
                or any(c.proof for c in evidence.judge(s.said, [known.person(other)]).candidates)):  # type: ignore[list-item]
            found.append(int(d["id"]))
    return list(dict.fromkeys(found))


# --- merge ---------------------------------------------------------------------------------------------------------------------

def merge(conn: sqlite3.Connection, src: str, dst: str, run_id: int | None, by: str = "agent") -> dict[str, Any]:
    """`src` becomes `dst`. The same merge again gives the same number and moves nothing."""
    _must_have_merges(conn)
    with transaction(conn):
        if src == dst:
            raise CliError("VALIDATION_ERROR", "cannot merge a person into itself")
        rows = {pid: conn.execute("SELECT status, merged_into, updated_at FROM persons WHERE id = ?", (pid,)).fetchone() for pid in (src, dst)}
        for pid, r in rows.items():
            if r is None:
                raise CliError("NOT_FOUND", f"person {pid} not found")
        if rows[src]["status"] == "merged" and rows[src]["merged_into"] == dst:
            made = conn.execute("SELECT id FROM person_merges WHERE src = ? AND dst = ? AND undone_at IS NULL", (src, dst)).fetchone()
            return {"merge_id": made["id"] if made else None, "merged": src, "into": dst, "status": "unchanged", "moved": {},
                    **({} if made else {"note": "it was merged before merges were written down, so it cannot be undone"})}
        for pid, r in rows.items():
            if r["status"] != "active":
                raise CliError("CONFLICT", f"person {pid} is merged into {persons.resolve_id(conn, pid)}", "name the person that they are now")
        why = _allowed(conn, src, dst, by)
        mid = int(conn.execute("INSERT INTO person_merges (src, dst, by, why, src_updated_at, last_decision, run_id) VALUES (?, ?, ?, ?, ?, (SELECT COALESCE(MAX(id), 0) FROM person_decisions), ?)",
                               (src, dst, by, why, rows[src]["updated_at"], run_id)).lastrowid or 0)
        moved, kept = {}, {}
        for table in MOVES:
            taken = f" AND NOT EXISTS (SELECT 1 FROM {table} y WHERE y.person_id = ? AND {' AND '.join(f'y.{c} IS x.{c}' for c in SAME[table])})" if table in SAME else ""
            conn.execute(f"INSERT INTO person_merge_rows (merge_id, tab, key) SELECT ?, ?, {_key(table, 'x.')} FROM {table} x WHERE x.person_id = ?{taken}", (mid, table, src, *([dst] if taken else [])))
            n = conn.execute(f"UPDATE {table} SET person_id = ? WHERE person_id = ? AND {_key(table)} IN (SELECT key FROM person_merge_rows WHERE merge_id = ? AND tab = ?)", (dst, src, mid, table)).rowcount
            left = conn.execute(f"SELECT COUNT(*) FROM {table} WHERE person_id = ?", (src,)).fetchone()[0] if taken else 0
            moved |= {table: n} if n else {}
            kept |= {table: left} if left else {}
        conn.execute("UPDATE persons SET status = 'merged', merged_into = ?, updated_at = ? WHERE id = ?", (dst, utc_now(), src))
        _refresh_names(conn, src, dst)
        if run_id is not None:
            runs.renew(conn, run_id)
    return {"merge_id": mid, "merged": src, "into": dst, "status": "merged", "by": by, "why": why, "moved": moved,
            **({"kept": kept, "kept_note": f"{dst} has the same already: these rows stay with {src} and count for {dst}"} if kept else {}),
            "note": f"rebuild the rulebook of the target person (`person-skill-synthesizer`); `fsh person merge --undo {mid}` takes the merge back"}


def _allowed(conn: sqlite3.Connection, src: str, dst: str, by: str) -> str:
    """Why this merge may be made, or an error (MRG-R5)."""
    known = persons._Known(conn)
    if apart := told_apart(known, src, dst):
        ids = ", ".join(map(str, apart))
        raise CliError("CONFLICT", f"{src} and {dst} are decided to be not the same person (review {ids})", f"only the user takes that back, in a terminal: `fsh review decide {apart[0]} --as reopen --reason …`")
    if by == "owner":
        return "decided by the owner"
    if conn.execute(f"SELECT 1 FROM person_merges WHERE undone_by = 'owner' AND src IN (?, ?) AND dst IN (?, ?)", (src, dst, src, dst)).fetchone():
        raise CliError("CONFLICT", f"the user has taken back a merge of {src} and {dst}", "only the user merges them again, in a terminal")
    for_, against = proof(known, src, dst)
    if not for_ or against:
        raise CliError("CONFLICT", f"nothing proves that {src} and {dst} are one person" if not for_ else f"something speaks against it: {'; '.join(against)}",
                       "proof is the same account, the same ORCID iD or company number, or a page and an account that link to each other, and not what an agent has decided; without it only the user merges, in a terminal: `fsh person merge --from … --into …`")
    return "; ".join(for_)


def _refresh_names(conn: sqlite3.Connection, *ids: str) -> None:
    """The word index of the names is written by a trigger on the row of the person."""
    conn.executemany("UPDATE persons SET canonical_name = canonical_name WHERE id = ?", [(i,) for i in ids])


# --- undo ----------------------------------------------------------------------------------------------------------------------

def undo(conn: sqlite3.Connection, merge_id: int, run_id: int | None, by: str = "agent") -> dict[str, Any]:
    """Every row that the merge has moved goes back, wherever later merges took it. A row that was deleted since stays deleted, and one that somebody gave
    to another person stays there: `stays` counts the latter. Everything else about a row is as it is now."""
    _must_have_merges(conn)
    with transaction(conn):
        m = conn.execute("SELECT * FROM person_merges WHERE id = ?", (merge_id,)).fetchone()
        if m is None:
            raise CliError("NOT_FOUND", f"merge {merge_id} not found", "`fsh person merges` lists them; a merge from before migration 012 has no number and cannot be undone")
        src, dst = m["src"], m["dst"]
        if m["undone_at"]:
            return {"merge_id": merge_id, "merged": src, "into": dst, "status": "unchanged", "moved_back": {}, "undone_at": m["undone_at"]}
        if m["by"] == "owner" and by != "owner":
            raise CliError("CONFLICT", f"the user has made merge {merge_id}", "only the user takes it back, in a terminal")
        lead = persons.resolve_id(conn, src)
        back, stays = {}, {}
        for table in MOVES:
            mine, away = _on_the_way(conn, table, m)
            home = [k for k in mine if not _taken(conn, table, k, src)]
            names = " AND ".join(f"{c} = ?" for c in MOVES[table])
            conn.executemany(f"UPDATE {table} SET person_id = ? WHERE person_id = ? AND {names}", [(src, mine[k], *loads(k)) for k in home])
            conn.executemany("UPDATE person_merge_rows SET back = 1 WHERE tab = ? AND key = ? AND merge_id >= ? AND back = 0", [(table, k, merge_id) for k in home])
            if table == "card_citations":
                _who_it_was(conn, m, [loads(k)[0] for k in home])
            back |= {table: len(home)} if home else {}
            stays |= {table: n} if (n := len(away) + len(mine) - len(home)) else {}
        conn.execute("UPDATE persons SET status = 'active', merged_into = NULL, updated_at = ? WHERE id = ?", (m["src_updated_at"], src))
        conn.execute("UPDATE person_merges SET undone_at = ?, undone_by = ? WHERE id = ?", (utc_now(), by, merge_id))
        _refresh_names(conn, src, dst, lead)
        asked = _ask_again(conn, m, lead)
        if run_id is not None:
            runs.renew(conn, run_id)
    return {"merge_id": merge_id, "merged": src, "into": dst, "status": "undone", "by": by, "moved_back": back, **({"stays": stays} if stays else {}), **({"asked_again": asked} if asked else {}),
            "note": f"what came to {lead} after the merge stays there; rebuild both rulebooks (`person-skill-synthesizer`)"}


def _who_it_was(conn: sqlite3.Connection, m: sqlite3.Row, quotes: list[int]) -> None:
    """What was written about these quotes since the merge named the person they were merged into: it was the first one."""
    later, step = [], conn.execute("SELECT merged_into FROM persons WHERE id = ?", (m["src"],)).fetchone()[0]
    while step and step not in later:
        later.append(step)
        step = conn.execute("SELECT merged_into FROM persons WHERE id = ?", (step,)).fetchone()[0]
    for quote in quotes:
        for s in conn.execute("SELECT id, person_id, at FROM quote_states WHERE citation_id = ? ORDER BY id DESC", (quote,)).fetchall():
            if s["at"] < m["created_at"] or s["person_id"] not in (None, *later):
                break
            if s["person_id"]:
                conn.execute("UPDATE quote_states SET person_id = ? WHERE id = ?", (m["src"], s["id"]))


def _on_the_way(conn: sqlite3.Connection, table: str, m: sqlite3.Row) -> tuple[dict[str, str], list[str]]:
    """The rows of this merge that are where it and the later merges have put them, each with its person; and those that somebody has given to another."""
    way: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for r in conn.execute(f"SELECT r.key, g.src, g.dst FROM person_merge_rows o JOIN person_merge_rows r ON r.tab = o.tab AND r.key = o.key AND r.merge_id >= o.merge_id AND r.back = 0 JOIN person_merges g ON g.id = r.merge_id AND g.undone_at IS NULL "
                          "WHERE o.merge_id = ? AND o.tab = ? AND o.back = 0 ORDER BY r.key, g.id", (m["id"], table)):
        way[r["key"]].append((r["src"], r["dst"]))
    names = " AND ".join(f"{c} = ?" for c in MOVES[table])
    mine, away = {}, []
    for key, steps in way.items():
        now = {r[0] for r in conn.execute(f"SELECT person_id FROM {table} WHERE {names}", loads(key))}  # several people may have one name
        unbroken = all(a[1] == b[0] for a, b in zip(steps, steps[1:]))
        if unbroken and steps[-1][1] in now:
            mine[key] = steps[-1][1]
        elif now and table not in ("person_names", "name_words"):
            away.append(key)
    return mine, away


def _taken(conn: sqlite3.Connection, table: str, key: str, src: str) -> bool:
    """Has the person got the same again meanwhile? Then their own row stays theirs, and this one stays where it is."""
    if table not in SAME:
        return False
    names = " AND ".join(f"x.{c} = ?" for c in MOVES[table])
    return conn.execute(f"SELECT 1 FROM {table} x JOIN {table} y ON y.person_id = ? AND {' AND '.join(f'y.{c} IS x.{c}' for c in SAME[table])} WHERE {names}", (src, *loads(key))).fetchone() is not None


def _ask_again(conn: sqlite3.Connection, m: sqlite3.Row, lead: str) -> list[int]:
    """What was decided while the two were one named the one for both: about a text that is the first one's again the question opens."""
    known, asked = persons._Known(conn), []
    for d in conn.execute("SELECT d.review_id, d.person_id, r.kind, r.source, r.said_json FROM person_decisions d JOIN person_reviews r ON r.id = d.review_id "
                          "WHERE d.id > ? AND d.answer IN ('same', 'new') AND d.removed_at IS NULL AND r.kind = 'mention'", (m["last_decision"],)).fetchall():
        s = persons._Subject(loads(d["said_json"], {}), d["source"])
        if d["person_id"] and known.real(d["person_id"]) == lead and any(x["person_id"] == m["src"] for x in persons._mentions_of(conn, s)):
            conn.execute("UPDATE person_reviews SET status = 'open', why = ? WHERE id = ?", (f"it was decided while {m['src']} and {m['dst']} were one", d["review_id"]))
            asked.append(int(d["review_id"]))
    return asked


def merges(conn: sqlite3.Connection, person: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
    """The merges, newest first; those of one person with everybody they were merged with."""
    _must_have_merges(conn)
    only = " WHERE src = ? OR dst = ?" if person else ""
    return [dict(r) for r in conn.execute(f"SELECT id AS merge_id, src AS merged, dst AS \"into\", by, why, created_at, undone_at, undone_by, (SELECT COUNT(*) FROM person_merge_rows r WHERE r.merge_id = m.id) AS rows "
                                          f"FROM person_merges m{only} ORDER BY id DESC LIMIT ?", (*([person] * 2 if person else []), limit))]
