"""Canonical persons, aliases, appearances (specs/03-pipelines.md §5–§6, 01 §2.3). `person_merge.py` makes two of them one."""

from __future__ import annotations

import json
import re
import unicodedata
from hashlib import sha256
from itertools import chain, count
from typing import Any, Collection, Iterable, Iterator, Mapping, NamedTuple

from fsh.core import evidence, forget, fts, runs, shown, support, versions
from fsh.core.db import Connection, Row, columns, dumps, has, loads, savepoint, transaction
from fsh.core.ids import slugify, utc_now, web_content_id
from fsh.core.normalize import alias_key, quote_in
from fsh.core.output import CliError
from fsh.core.records import schema_errors

ROLES = ("owner", "guest", "host", "co_host", "author", "co_author", "commenter", "member", "archive", "mentioned")
MATCH_STATUSES = ("confirmed", "needs_review", "rejected")
LINK_KINDS = ("website", "social", "video", "audio", "newsletter", "code", "paper", "scholar", "wiki", "course", "book", "store", "other")


def resolve_id(conn: Connection, person_id: str) -> str:
    """Follow `merged_into` chains."""
    seen: set[str] = set()
    while person_id not in seen:
        seen.add(person_id)
        r = conn.execute("SELECT status, merged_into FROM persons WHERE id = ?", (person_id,)).fetchone()
        if r is None or r["status"] != "merged" or not r["merged_into"]:
            break
        person_id = r["merged_into"]
    return person_id


def candidates(conn: Connection, name: str | None = None, handle: str | None = None, platform: str | None = None,
               context: str | None = None, content_id: str | None = None, limit: int = 5) -> list[dict[str, Any]]:
    """Who may be meant (03 §5.1), best first. The score is 1.0 with proof, else the points of the hints / 100: a name alone is 0.2 and proves nothing."""
    known = _Known(conn)
    if content_id:
        _must_be(conn, "contents", content_id)
    said = evidence.mention(name=name or (handle or "").lstrip("@"), platform=platform if handle else None, handle=handle if platform else None, affiliation=context)
    s = _Subject(said, _place(conn, content_id) if content_id else None, content_id)
    beside, topics = _around(conn, content_id, said) if content_id else (frozenset(), [])
    refused = known.refused(s)
    v = evidence.judge(said, known.near(s, beside), beside=beside, topics=topics, refused=refused)
    out = {c.id: {"score": 1.0 if c.proof else round(c.points / 100, 2), "reasons": [*c.proof, *(f"{what} ({points})" for what, points in c.hints)], **({"against": list(c.against)} if c.against else {})} for c in v.candidates}
    weak: dict[str, str] = {}
    if handle and not platform:
        weak |= {known.real(r["person_id"]): f"handle on {r['platform']} (no platform was given)" for r in conn.execute("SELECT person_id, platform FROM person_aliases WHERE alias_key = ? AND platform <> ''", (alias_key(handle),))}
    if content_id and (r := conn.execute("SELECT s.person_id FROM contents c JOIN sources s ON s.id = c.source_id WHERE c.id = ? AND s.person_id IS NOT NULL", (content_id,)).fetchone()):
        weak[known.real(r["person_id"])] = "owner of the content's source"
    for pid, reason in weak.items():
        if pid not in refused and known.person(pid):
            out.setdefault(pid, {"score": 0.0, "reasons": []})["reasons"].append(reason)
    found = [{"person": {"id": pid, "canonical_name": p.names[0]}, **e} for pid, e in out.items() if (p := known.person(pid))]
    found.sort(key=lambda x: (-x["score"], x["person"]["id"]))
    return found[:limit]


COLUMNS = ("canonical_name", "moniker", "bio", "avatar_url", "trading_style", "primary_markets", "verified_records", "visibility",
           "profession", "affiliation", "domains", "homepage", "relevance", "external_ids")
DEFAULTS = {"visibility": "public", "profession": "other", "external_ids": "{}"}  # static classification: unknown is `other` (core/classes.py)


def _columns(person: dict[str, Any]) -> dict[str, Any]:
    given = {c: person[c] for c in COLUMNS if c in person}
    if "external_ids" in given:
        given["external_ids"] = json.dumps(given["external_ids"], ensure_ascii=False, sort_keys=True)
    return given


class Tied(CliError):
    """What an agent wants to store is tied to a known person (PPL-R11). `ties`: the place in the file, the id that was sent, and whom the data tie it to."""

    def __init__(self, conn: Connection, ties: list[tuple[int, str, tuple[str, ...]]], new: set[str], total: int) -> None:
        self.ties = ties
        who = lambda i: "another person of this file" if i in new else f"{i} ({name_of(conn, i)})"
        said = [f"{sent} to {', '.join(map(who, them))}" for _, sent, them in ties]
        super().__init__("CONFLICT", f"an account, a page or an id ties {'; '.join(said)}, and only the user makes a second record{f': none of {total} people was stored' if total > 1 else ''}", MENTION,
                         details=[{"path": f"/{at}" if total > 1 else "/", "problem": f"tied: {what}"} for (at, *_), what in zip(ties, said)])


MENTION = ("the same person: complete the known record (`fsh person upsert --update` with its id). Perhaps somebody else: hand in what the text says as a mention (`fsh person match --file`), leave its question "
           "to the user with `fsh review decide <number> --as owner`, and it waits for them; or they type this command themselves, in a terminal")


def upsert(conn: Connection, person: dict[str, Any], run_id: int, update: bool = False, by: str = "agent") -> dict[str, Any]:
    return upsert_all(conn, [person], run_id, update, by)[0]


def upsert_all(conn: Connection, people: list[dict[str, Any]], run_id: int, update: bool = False, by: str = "agent", agreed: list[tuple[int, str, tuple[str, ...]]] | None = None) -> list[dict[str, Any]]:
    """Store people, all or none (PPL-R3). Without `update` nothing that is there changes: the same proof is the same person, the same call again makes nothing new,
    and everybody else gets a record of their own, with the next free id when the id is taken. `update` completes the record with this id.
    Somebody whom the data tie to a known person gets one from the owner alone (PPL-R11). `agreed`: the ties that the owner has seen before they typed."""
    done, ties = [], []
    with transaction(conn):
        known = _Known(conn)
        for i, person in enumerate(people):
            try:
                _checked(person)
                forget.refuse_person(conn, person)
                got, them = _update(known, person, run_id) if update else _store(known, person, run_id)
            except CliError as e:
                if len(people) == 1:
                    raise
                raise CliError(e.code, f"person {i} of the file: {e.message}; none of {len(people)} people was stored", e.hint, details=e.details)
            done.append(got)
            if them:
                ties.append((i, str(person["id"]), tuple(them)))
        if ties and by != "owner":  # after all of them, so that one answer names every tie; what was written goes back with the error
            raise Tied(conn, ties, {d["id"] for d in done if d["status"] == "created"}, len(people))
        if agreed is not None and ties != agreed:
            raise CliError("CONFLICT", "what the data tie them to has changed since it was shown", "look at it again")
    return done


def _store(known: _Known, person: dict[str, Any], run_id: int) -> tuple[dict[str, Any], list[str]]:
    """The answer for a person without `--update`, and whom the data tie a new record to."""
    conn, call = known.conn, _call(person)
    r = conn.execute("SELECT person_id FROM person_calls WHERE call = ?", (call,)).fetchone() or _made_before(conn, person)
    if r:
        pid = known.real(r[0])
        return {"id": pid, "status": "unchanged", "aliases_added": 0, **_namesakes(known, person["canonical_name"], pid)}, []
    proven: dict[str, evidence.Candidate] = {c.id: c for s in _subjects(person) for c in known.judge(s).candidates if c.proof and c.id not in known.refused(s, by=("owner",))}
    if len(proven) > 1:
        raise CliError("CONFLICT", f"there is proof for {len(proven)} people: {', '.join(sorted(proven))}", "look at them first; `fsh kb person merge` when they are one person")
    if proven:
        (pid, c), = proven.items()
        return {"id": pid, "status": "exists", "aliases_added": 0, "proof": list(c.proof), "note": f"nothing was changed; to complete this record send the id {pid} with --update"}, []
    ties = known.tied_to(_facts(person))
    done = _create(known, person, run_id)
    conn.execute("INSERT INTO person_calls (call, person_id) VALUES (?, ?)", (call, done["id"]))
    return done, ties


def _checked(person: dict[str, Any]) -> dict[str, Any]:
    if errs := schema_errors("person", person):
        raise CliError("VALIDATION_ERROR", f"person failed validation ({len(errs)} problem(s))", details=errs)
    return person


def _call(person: dict[str, Any]) -> str:
    return sha256(json.dumps(person, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _made_before(conn: Connection, person: dict[str, Any]) -> tuple[str] | None:
    """The record that this very call made before calls were kept: every column says what the call says."""
    r = conn.execute("SELECT * FROM persons WHERE id = ?", (person["id"],)).fetchone()
    given = _columns(person)
    if r is None or conn.execute("SELECT 1 FROM person_calls WHERE person_id = ?", (r["id"],)).fetchone():
        return None
    return (r["id"],) if all((r[c] or DEFAULTS.get(c)) == (given.get(c) or DEFAULTS.get(c)) for c in COLUMNS) else None


class _Facts(NamedTuple):
    """What tells the person of a record: every account that it names anywhere, its pages, its ids."""
    accounts: list[evidence.Account]
    links: list[str]
    registry: dict[str, Any]


PLATFORMS = frozenset((*evidence._HOSTS.values(), *evidence.ONE_NAME.values()))


def _account_as(platform: str | None, text: str) -> evidence.Account | None:
    """The account that somebody has written as a handle, as its number or as the address of its page."""
    text = text.strip()
    if "/" in text and (a := evidence.account_in(text)):
        return a
    number = text.startswith("did:") or evidence.platform_of(platform) == "youtube" and re.fullmatch(r"UC[\w-]{22}", text)
    return evidence.account({"platform": platform, "account_id" if number else "handle": text})


def _facts(person: Mapping[str, Any]) -> _Facts:
    ids = person.get("external_ids") or {}
    others = {k: v.strip() for k, v in ids.items() if isinstance(v, str) and not _registry(json.dumps({k: v})) and (v.strip().startswith(("http://", "https://")) or evidence.platform_of(k) in PLATFORMS)}
    links = [u for u in ((person.get("homepage") or "").strip(), *(v for v in others.values() if "://" in v)) if u]
    named = [*(_account_as(a.get("platform"), a["alias"]) for a in person.get("aliases", [])), *map(evidence.account_in, links), *(_account_as(k, v) for k, v in others.items() if v not in links)]
    return _Facts(list(dict.fromkeys(filter(None, named))), links, _registry(json.dumps(ids)))


def _subjects(person: dict[str, Any]) -> list[_Subject]:
    """What a record says about its person, as mentions: one for each account, with the name, the employer, the pages and the ids."""
    facts = _facts(person)
    about = {"name": person["canonical_name"], "affiliation": person.get("affiliation"), "registry": facts.registry, "links": facts.links}
    return [_Subject(evidence.mention(**about, **a._asdict()), None) for a in facts.accounts] or [_Subject(evidence.mention(**about), None)]


def _namesakes(known: _Known, name: str, pid: str) -> dict[str, Any]:
    """The others with an equal name, for the caller to look at."""
    others = [i for i in sorted({known.real(i) for i in known.named(name)} - {pid}) if (p := known.person(i)) and any(evidence.compare_names(name, n) == "equal" for n in p.names)]
    return {"same_name": [{"id": i, "affiliation": "; ".join(known.person(i).employers) or None} for i in others]} if others else {}  # type: ignore[union-attr]


def _free_id(conn: Connection, wanted: str) -> str:
    """This id, or the next free one. An id that a decision names stays taken after its person was removed."""
    taken = {r[0] for r in conn.execute("SELECT id FROM persons WHERE id = ? OR id GLOB ? UNION SELECT person_id FROM person_decisions WHERE person_id = ? OR person_id GLOB ?", (wanted, wanted + "-[0-9]*") * 2)}
    return next(i for i in chain([wanted], (f"{wanted}-{n}" for n in count(2))) if i not in taken and not forget.marked(conn, [f"person {i}"]))


def _create(known: _Known, person: dict[str, Any], run_id: int | None) -> dict[str, Any]:
    conn = known.conn
    pid, vals = _free_id(conn, shown.of_a_person(person["id"])), {**dict.fromkeys(COLUMNS), **_columns(person)}
    vals |= {c: vals[c] or v for c, v in DEFAULTS.items()}
    conn.execute(f"INSERT INTO persons (id, {', '.join(vals)}) VALUES (?, {', '.join('?' * len(vals))})", [pid, *vals.values()])
    added = [add_alias(conn, pid, a["alias"], a.get("platform") or "", quiet=True) for a in person.get("aliases", [])]
    add_alias(conn, pid, person["canonical_name"], "", quiet=True)  # the canonical name always resolves to the person
    known.forget(pid)
    return {"id": pid, "status": "created", "aliases_added": sum(added), **_namesakes(known, person["canonical_name"], pid)}


def _update(known: _Known, person: dict[str, Any], run_id: int) -> tuple[dict[str, Any], list[str]]:
    """Complete a record. An account or a registry id that it did not have proves texts from then on, so it waits for a decision. An OpenAlex id and a homepage are
    written at once. Also answers whom these newly tie the record to: else an agent could make a bare record first and complete it then (PPL-R11)."""
    conn, pid = known.conn, person["id"]
    _must_be(conn, "persons", pid)
    r = conn.execute("SELECT * FROM persons WHERE id = ?", (pid,)).fetchone()
    if r["status"] != "active":
        raise CliError("CONFLICT", f"person {pid} was merged into {r['merged_into']}", f"send the id {known.real(pid)}")
    ties = _new_ties(known, person, r)
    waiting: list[int] = []
    stays: list[str] = []
    if "external_ids" in person:
        old, new = loads(r["external_ids"], {}) or {}, dict(person["external_ids"])
        for k in [k for k in old if "openalex" in evidence.registry_of(_registry(json.dumps({k: old[k]})))]:  # it proves nothing, and yet it ties (PPL-R10)
            stays += [k] if new.get(k, old[k]) != old[k] else []
            new[k] = old[k]
        for k in [k for k in {**old, **new} if set(_registry(json.dumps({k: "1"}))) & set(evidence.PROVES)]:
            if k in new and not any(i in known.person(pid).registry.get(kind, ()) for kind, found in evidence.registry_of(_registry(json.dumps({k: new[k]}))).items() for i in found):  # type: ignore[union-attr]
                if evidence.registry_of(_registry(json.dumps({k: new[k]}))):
                    waiting.append(_propose(known, _Subject(evidence.mention(registry=_registry(json.dumps({k: new[k]}))), None), pid, run_id))
                del new[k]
            if k in old:
                new[k] = old[k]
        person = {**person, "external_ids": new}
        _gave_ids(known, pid, {k: v for k, v in new.items() if k not in old})
    sets = _columns(person)
    conn.execute(f"UPDATE persons SET {', '.join(f'{k} = ?' for k in sets)}, updated_at = ? WHERE id = ?", [*sets.values(), utc_now(), pid])
    added = 0
    for a in person.get("aliases", []):
        s = _Subject(evidence.mention(platform=a.get("platform"), handle=a["alias"]), None)
        if not a.get("platform") or any(evidence.same_account(evidence.account(s.said), x) for x in known.person(pid).accounts):  # type: ignore[union-attr]
            added += _give(known, s, pid, a["alias"], a.get("platform") or "")
        else:
            waiting.append(_propose(known, s, pid, run_id))
    add_alias(conn, pid, person["canonical_name"], "", quiet=True)
    known.forget(pid)
    return {"id": pid, "status": "updated", "aliases_added": added, **({"waiting": waiting, "note": "an account or an id counts when the user has decided: `fsh review list --type person`"} if waiting else {}),
            **({"not_changed": [f"/external_ids/{k}" for k in stays]} if stays else {})}, ties


def _new_ties(known: _Known, person: dict[str, Any], r: Row) -> list[str]:
    """The other known people to whom the OpenAlex ids and the homepage tie a record that did not have them."""
    old, new = _facts({"external_ids": loads(r["external_ids"], {}) or {}, "homepage": r["homepage"]}), _facts({"external_ids": person.get("external_ids"), "homepage": person.get("homepage")})
    had, ids = {evidence.page_key(u) for u in old.links}, evidence.registry_of(new.registry).get("openalex", frozenset()) - evidence.registry_of(old.registry).get("openalex", frozenset())
    links = [u for u in new.links if evidence.page_key(u) not in had]
    them = known.person(r["id"])
    found = known.tied_to(_Facts([a for u in links if (a := evidence.account_in(u))], links, {"openalex": sorted(ids)}), them.accounts if them else ()) if links or ids else []
    return [i for i in found if i != r["id"]]


def _record_of(said: dict[str, Any]) -> dict[str, Any]:
    """The record of somebody new, from what the source states."""
    own, name = evidence.account(said), re.sub(r"^([^,]+), ([^,]+)$", r"\2 \1", said.get("name") or "")  # Example, Ada
    handle = own and (own.handle or own.account_id)
    name = name or handle or "-".join(next(iter(evidence.registry_of(said.get("registry")).items()), ("person", ()))[1]) or "person"
    registry = {k: sorted(v)[0] for k, v in evidence.registry_of(said.get("registry")).items()}
    return {"id": slugify(name) or slugify(handle or "") or "person", "canonical_name": name, **({"affiliation": said["affiliation"]} if said.get("affiliation") else {}),
            **({"external_ids": registry} if registry else {}), **({"aliases": [{"alias": own.handle, "platform": own.platform}]} if own and own.handle else {})}


def add_alias(conn: Connection, person_id: str, alias: str, platform: str = "", quiet: bool = False) -> bool:
    """A handle belongs to one person on its platform. A name (no platform) may be that of several people."""
    key = alias_key(alias)
    if not key:
        raise CliError("VALIDATION_ERROR", "alias is empty")
    if conn.execute("SELECT 1 FROM persons WHERE id = ?", (person_id,)).fetchone() is None:
        raise CliError("NOT_FOUND", f"person {person_id} not found")
    row = conn.execute("SELECT person_id FROM person_aliases WHERE alias_key = ? AND platform = ?", (key, platform)).fetchone()
    if row is None:
        conn.execute("INSERT INTO person_aliases (alias_key, alias, platform, person_id) VALUES (?, ?, ?, ?)", (key, alias, platform, person_id))
        return True
    if row["person_id"] == person_id:
        return False
    if not platform:
        _index_name(conn, person_id, alias)
        return conn.execute("INSERT OR IGNORE INTO person_names (person_id, name) VALUES (?, ?)", (person_id, alias)).rowcount == 1
    if not quiet:
        raise CliError("CONFLICT", f"alias '{alias}' on '{platform}' already belongs to {row['person_id']}", "use `kb person merge` if these are the same person")
    return False


def _index_name(conn: Connection, person_id: str, name: str) -> None:
    conn.executemany("INSERT OR IGNORE INTO name_words (word, person_id, name) VALUES (?, ?, ?)", [(w, person_id, name) for w in sorted({w for form in evidence.spellings(name) for w in form})])


def _norm_url(url: str) -> str:
    return url.strip().rstrip("/")


def link_add(conn: Connection, link: dict[str, Any], run_id: int) -> dict[str, Any]:
    """One place of a person (specs/16 §3): website, social account, newsletter, channel, paper page... with confidence and evidence.
    A link with platform and handle also becomes an alias (unless it belongs to someone else)."""
    details = []
    link = {**link, "evidence": (link.get("evidence") or "").strip() or None}  # an empty reason replaces none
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
    _must_be(conn, "persons", pid)
    forget.refuse_place(conn, url, link.get("platform"), link.get("handle"))
    if link.get("source_id"):
        _must_be(conn, "sources", link["source_id"])
    on_page = evidence.account_in(url)
    platform = link.get("platform") or (on_page.platform if on_page else "")
    handle = (link.get("handle") or "").strip() or (on_page.handle if on_page and on_page.platform == evidence.platform_of(platform) else "") or None
    with transaction(conn):
        known, s = _Known(conn), _link_subject({"url": url, "platform": platform, "handle": handle})
        if status != "rejected":
            _refuse(known, s, pid)
        row = conn.execute("SELECT id, match_status FROM person_links WHERE person_id = ? AND url = ?", (pid, url)).fetchone()
        had = conn.execute("SELECT 1 FROM person_aliases WHERE alias_key = ? AND platform = ?", (alias_key(handle or ""), platform)).fetchone()
        held = row is not None and row["match_status"] == "confirmed" and not _in_doubt(conn, "link", row["id"])
        if row and row["match_status"] == "rejected" and status == "rejected":
            return {"link_id": row["id"], "status": "unchanged", "match_status": "rejected"}
        named = evidence.account({"platform": platform, "handle": handle})
        if held and named and not evidence.same_account(_link_account(conn.execute("SELECT * FROM person_links WHERE id = ?", (row["id"],)).fetchone()), named):
            raise CliError("CONFLICT", f"the link {url} is confirmed for another account, or for none", "another account of this person is a question of its own: `fsh person alias add`")
        if held:  # which account it names was decided, and a call that leaves it out does not take it away (PPL-R10)
            platform, handle = conn.execute("SELECT platform, handle FROM person_links WHERE id = ?", (row["id"],)).fetchone()
        vals = (link["kind"], platform, handle, link.get("label"), conf, "confirmed" if held else "needs_review", link.get("evidence"), link.get("source_id"), run_id, utc_now())
        before = _Known(conn).person(pid) if row and not held else None
        if row:
            lid, res = row["id"], {"link_id": row["id"], "status": "updated"}
            conn.execute("UPDATE person_links SET kind = ?, platform = ?, handle = COALESCE(?, handle), label = COALESCE(?, label), confidence = ?, match_status = ?, "
                         "evidence = COALESCE(?, evidence), source_id = COALESCE(?, source_id), run_id = ?, updated_at = ? WHERE id = ?", (*vals, lid))
        else:
            lid = conn.execute("INSERT INTO person_links (person_id, url, kind, platform, handle, label, confidence, match_status, evidence, source_id, run_id, updated_at) "
                               "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (pid, url, *vals)).lastrowid
            res = {"link_id": lid, "status": "created"}
        asked, own = _question(conn, "link", lid), _link_account(conn.execute("SELECT * FROM person_links WHERE id = ?", (lid,)).fetchone())
        if asked and before and any(evidence.same_account(own, a) for a in before.accounts):  # the open question is about this account from now on, and was not when it was asked
            conn.execute("INSERT OR IGNORE INTO person_review_keys (key, review_id) VALUES (?, ?)", (COUNTED, asked))
        if page := conn.execute("SELECT id, links_json FROM contents WHERE id = ?", (web_content_id(url),)).fetchone():  # stored before migration 011, perhaps
            _index_page(conn, page["id"], loads(page["links_json"], []))
        if status == "rejected":
            return {**res, **_doubt(known, "link", lid, s, pid, link.get("evidence"), link.get("quote"), link.get("quote_in"), link.get("ground"), run_id)}
        if held:
            settled = {"match_status": "confirmed"}
        else:
            settled = _settle(known, "link", lid, s, pid, link.get("evidence"), link.get("quote") if status == "confirmed" else None, link.get("quote_in"), link.get("ground"), run_id)
            conn.execute("UPDATE person_links SET match_status = ? WHERE id = ?", (settled["match_status"], lid))
        res |= settled
        if handle and platform and settled["match_status"] == "confirmed":
            try:
                res["alias_added"] = _give(_Known(conn), s, pid, handle, platform) or not had
            except CliError as e:  # the handle belongs to another person: the link stays, the conflict is reported
                res["alias_conflict"] = e.message
    return res


def link_list(conn: Connection, person_id: str, include_rejected: bool = False) -> list[dict[str, Any]]:
    pid = resolve_id(conn, person_id)
    sql = "SELECT id, url, kind, platform, handle, label, confidence, match_status, evidence, source_id FROM person_links WHERE person_id = ?"
    if not include_rejected:
        sql += " AND match_status != 'rejected'"
    return [dict(r) for r in conn.execute(sql + " ORDER BY kind, platform, id", (pid,))]


def alias_add(conn: Connection, person_id: str, alias: str, platform: str = "", run_id: int | None = None, reason: str | None = None, quote: str | None = None,
              within: str | None = None, ground: str | None = None) -> dict[str, Any]:
    """Another name, or an account. An account proves texts from then on: without proof it waits in the review list, with a reason, a quote and a ground as the
    proposal of an agent (PPL-R4)."""
    person_id = resolve_id(conn, person_id)
    forget.refuse_place(conn, platform=platform, handle=alias)
    with transaction(conn):
        out = {"person_id": person_id, "alias": alias, "platform": platform, "added": False}
        if not platform:
            return {**out, "added": add_alias(conn, person_id, alias)}
        _must_be(conn, "persons", person_id)
        known, s = _Known(conn), _Subject(evidence.mention(platform=platform, handle=alias), None)
        _refuse(known, s, person_id)
        row = conn.execute("SELECT person_id FROM person_aliases WHERE alias_key = ? AND platform = ?", (alias_key(alias), platform)).fetchone()
        if row or (v := known.judge(s)).status == "linked" and v.person == known.real(person_id):
            return {**out, "added": _give(known, s, person_id, alias, platform)}
        rid = _propose(known, s, person_id, run_id)
        if _complete(reason, quote, ground):
            _decide(conn, rid, "same", str(reason), str(quote), person=person_id, within=within, ground=ground, run_id=run_id)
        return {**out, "match_status": "needs_review", "review_id": rid}


def add_appearance(conn: Connection, a: dict[str, Any], run_id: int) -> dict[str, Any]:
    details = []
    a = {**a, "evidence": (a.get("evidence") or "").strip() or None}  # an empty reason replaces none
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
    pid, cid, sid, role = resolve_id(conn, a.get("person_id") or ""), a.get("content_id"), a.get("source_id"), a["role"]
    for table, value in (("persons", pid), *((t, v) for t, v in (("contents", cid), ("sources", sid)) if v)):
        _must_be(conn, table, value)
    with transaction(conn):
        known, s = _Known(conn), _speaker(conn, pid, cid, sid, role)
        if status != "rejected":
            _refuse(known, s, pid)
        r = conn.execute("SELECT id, match_status FROM person_appearances WHERE person_id = ? AND content_id IS ? AND source_id IS ? AND role = ?", (pid, cid, sid, role)).fetchone()
        held = r is not None and r["match_status"] == "confirmed" and not _in_doubt(conn, "appearance", r["id"])
        if r and r["match_status"] == "rejected" and status == "rejected":
            return {"appearance_id": r["id"], "status": "unchanged", "match_status": "rejected"}
        # What stands as the reason of a confirmed one stays: `_take_back` reads there whether it rests on an answer.
        said = None if held and conn.execute("SELECT 1 FROM person_appearances WHERE id = ? AND TRIM(COALESCE(evidence, '')) <> ''", (r["id"],)).fetchone() else a.get("evidence")
        aid, new = _appear(conn, pid, cid, sid, role, conf, "confirmed" if held else "needs_review", said, run_id)
        out = {"appearance_id": aid, "status": "created" if new else "updated"}
        if status == "rejected":
            return {**out, **_doubt(known, "appearance", aid, s, pid, a.get("evidence"), a.get("quote"), a.get("quote_in"), a.get("ground"), run_id)}
        if held:
            return {**out, "match_status": "confirmed"}
        settled = _settle(known, "appearance", aid, s, pid, a.get("evidence"), a.get("quote") if status == "confirmed" else None, a.get("quote_in"), a.get("ground"), run_id)
        if settled["match_status"] == "confirmed":
            _appear(conn, pid, cid, sid, role, conf, "confirmed", a.get("evidence") or "; ".join(settled.get("proof", [])), run_id)
    return {**out, **settled}


def get(conn: Connection, person_id: str, blind: bool = False) -> dict[str, Any]:
    """Everything about one person. `blind`: of an appearance or a link that is still in question neither why somebody thinks that it is theirs nor how sure they
    are: that is the word of an agent, and the owner has not answered yet (DSH-R11)."""
    r = conn.execute("SELECT * FROM persons WHERE id = ?", (person_id,)).fetchone()
    if r is None:
        raise CliError("NOT_FOUND", f"person {person_id} not found")
    d = dict(r)
    d["external_ids"] = loads(d.get("external_ids"), {}) if d.get("external_ids") else {}
    d["avatar_path"] = d["avatar_path"] or next((x[0] for x in conn.execute(FIRST_PICTURE, (person_id,))), None)
    d["aliases"] = [dict(x) for x in conn.execute("SELECT alias, platform FROM person_aliases WHERE person_id = ? ORDER BY platform, alias", (person_id,))]
    if has_reviews(conn):  # a name that somebody else had first
        d["aliases"] += [{"alias": r[0], "platform": ""} for r in conn.execute("SELECT name FROM person_names WHERE person_id = ? ORDER BY name", (person_id,))]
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
    d["settled"] = _settled_by_owner(conn, person_id)
    if blind:
        asked = {(r["kind"], r["subject"]) for r in conn.execute("SELECT kind, subject FROM person_reviews WHERE kind <> 'mention' AND status <> 'settled'")} if has_reviews(conn) else set()
        for kind, rows, said in (("link", d["links"], ("confidence", "evidence")), ("appearance", d["appearances"], ("match_confidence",))):
            for r in rows:
                if r["match_status"] == "needs_review" or (kind, str(r["id"])) in asked:
                    r.update(dict.fromkeys(said), match_status="needs_review")
    return d


def _settled_by_owner(conn: Connection, person_id: str) -> list[dict[str, Any]]:
    """What the owner has decided about this person, or about somebody who was merged into them, the last first. The number of the question is there to take it
    back; `proof` is what spoke for this person when it was asked."""
    if not has_reviews(conn):
        return []
    family = set(_family(conn, person_id))
    rows = conn.execute(f"SELECT r.*, d.answer, d.created_at AS decided_at FROM person_decisions d JOIN person_reviews r ON r.id = d.review_id WHERE d.person_id {AMONG} AND d.by = 'owner' AND d.answer IN ('same', 'not_same') "
                        "AND d.removed_at IS NULL ORDER BY d.id DESC", (dumps(sorted(family)),)).fetchall()
    out = []
    for r in rows:
        proof = next((c.get("speaks_for") or [] for c in loads(r["candidates_json"], []) if c["who"] in family), [])
        if r["kind"] != "mention" and (row := _row_of(conn, r)) and row["evidence"]:
            proof = [row["evidence"]]
        out.append({"review_id": r["id"], "answer": r["answer"].replace("_", "-"), "about": r["kind"], "mention": loads(r["said_json"], {}), "proof": proof, "at": r["decided_at"]})
    return out


FIRST_PICTURE = "SELECT path FROM person_images WHERE person_id = ? AND kind = 'avatar' ORDER BY id LIMIT 1"  # of somebody without a main one: it may have come with a merge
MISSING_FIELDS = {
    "bio": "(p.bio IS NULL OR TRIM(p.bio) = '')", "affiliation": "(p.affiliation IS NULL OR TRIM(p.affiliation) = '')",
    "domains": "(p.domains IS NULL OR TRIM(p.domains) = '')", "homepage": "(p.homepage IS NULL OR TRIM(p.homepage) = '')",
    "relevance": "(p.relevance IS NULL OR TRIM(p.relevance) = '')", "moniker": "(p.moniker IS NULL OR TRIM(p.moniker) = '')",
    "avatar": "p.avatar_path IS NULL", "profession": "p.profession IS NULL",
    "links": "NOT EXISTS (SELECT 1 FROM person_links l WHERE l.person_id = p.id AND l.match_status = 'confirmed')",
}


def list_persons(conn: Connection, needs_review: bool = False, limit: int = 100, profession: str | None = None, search: str | None = None,
                 no_cards: bool = False, no_sources: bool = False, missing: str | None = None, sort: str = "cards") -> list[dict[str, Any]]:
    """People with counts; `questions` are those about them that wait for the owner. Filters: class (`profession`), text, no cards, no sources, or a missing field (bio, avatar, homepage, links, ...)."""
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
    asked = _asked_about(conn, "owner")
    order = {"cards": "s.cards DESC, p.id", "name": "p.canonical_name", "sources": "s.sources DESC, p.id", "recent": "p.updated_at DESC"}.get(sort, "s.cards DESC, p.id")
    return [{**dict(r), "questions": len(asked.get(r["id"], ()))} for r in conn.execute(
        "SELECT p.id, p.canonical_name, p.moniker, p.visibility, p.status, p.trading_style, p.primary_markets, p.verified_records, "
        "COALESCE(p.avatar_path, (SELECT path FROM person_images i WHERE i.person_id = p.id AND i.kind = 'avatar' ORDER BY i.id LIMIT 1)) AS avatar_path, COALESCE(p.profession, 'other') AS profession, p.affiliation, p.domains, p.homepage, p.relevance, s.cards, s.appearances, s.sources, "
        f"s.cards AS cards_count FROM persons p JOIN person_stats s ON s.person_id = p.id WHERE {' AND '.join(where)} ORDER BY {order} LIMIT ?", [*args, limit])]


CONTENT_GROUPS = {"video": "video/talk", "short": "video/talk", "stream": "video/talk", "episode": "podcast", "article": "article/post", "page": "article/post",
                  "post": "article/post", "paper": "paper", "book": "book", "repo": "code", "file": "document"}
WANTED = ("article/post", "video/talk", "paper", "book", "podcast")


def coverage(conn: Connection, person_id: str) -> dict[str, Any]:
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
    cards = conn.execute("SELECT COUNT(DISTINCT cc.card_id) FROM card_backing cc JOIN knowledge_cards k ON k.id = cc.card_id WHERE cc.person_id = ? AND k.status = 'active'", (pid,)).fetchone()[0]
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
        gaps.append("no rulebook (skill fsh-answer)")
    return {"person_id": pid, "name": p["canonical_name"], "class": p["profession"] or "other", "profile": fields, "links_confirmed": links, "links_needs_review": review,
            "content_by_type": by_type, "content_by_platform": by_platform, "sources": sources, "cards": cards, "rulebooks": rulebook, "gaps": gaps,
            "complete": not gaps}


LEFT = "say what you know, and the user decides: "  # what an agent does instead of a removal
PROPOSE = {"link": "`fsh person link add` with this url, `match_status` rejected, a reason, a quote and a ground", "appearance": "`fsh person appearance add` with `match_status` rejected, a reason, a quote and a ground",
           "account": "`fsh person link add` with the page of this account, `match_status` rejected, a reason, a quote and a ground"}


def _only_the_owner(by: str, what: str, instead: str, command: str) -> None:
    """PPL-R10: an agent takes no tie away. Else it could remove one first, and then say that the person is somebody new."""
    if by != "owner":
        raise CliError("CONFLICT", f"{what} ties a person to an account, a page or a text, and only the user takes that away", f"{instead}. Or ask the user to type `{command}`")


def _withdraw(conn: Connection, pid: str, s: _Subject) -> None:
    """The owner takes a tie away: the answers that gave it hold no longer. Else the next text of this account would be linked by them, and the tie be back."""
    if not has_reviews(conn):
        return
    known = _Known(conn)
    held = [d for d in known.decisions(s) if d["answer"] in ("same", "new") and d["person_id"] and known.real(d["person_id"]) == known.real(pid)]
    conn.execute(f"UPDATE person_decisions SET removed_at = ? WHERE id {AMONG}", (utc_now(), dumps([d["id"] for d in held])))
    _judge_again(conn, None, None, [m for d in held for m in _take_back(conn, d, 0, None, keep=True)])


def link_remove(conn: Connection, person_id: str, url: str, by: str = "agent") -> dict[str, Any]:
    pid = resolve_id(conn, person_id)
    with transaction(conn):
        r = conn.execute("SELECT * FROM person_links WHERE person_id = ? AND url = ?", (pid, _norm_url(url))).fetchone()
        if r is None:
            raise CliError("NOT_FOUND", f"no link {url} for {pid}", "see `kb person link list --person ID --all`")
        if r["match_status"] == "rejected":
            raise CliError("CONFLICT", "this link is decided to be not theirs, and that holds", "only the user takes that back, in a terminal")
        _only_the_owner(by, f"the link {_norm_url(url)}", f"{LEFT}{PROPOSE['link']}, or `fsh review decide` when a question about it is open", f"fsh person link remove --person {pid} --url …")
        _withdraw(conn, pid, _link_subject(dict(r)))
        n = conn.execute("DELETE FROM person_links WHERE id = ?", (r["id"],)).rowcount
        own, them = _link_account(r), _Known(conn).person(resolve_id(conn, pid)) if has_reviews(conn) else None
    still = bool(them) and any(evidence.same_account(own, a) for a in them.accounts)  # type: ignore[union-attr]
    return {"person_id": pid, "url": url, "removed": n, **({"note": f"the account {own.handle or own.account_id} on {own.platform} still counts as theirs, from another row: see `fsh person get {pid}`"} if still and own else {})}


def alias_remove(conn: Connection, person_id: str, alias: str, platform: str = "", by: str = "agent") -> dict[str, Any]:
    """A plain name ties nobody, so an agent may remove one; an account (with a platform) only the owner."""
    pid = resolve_id(conn, person_id)
    this = "person_id = ? AND (alias = ? OR platform <> '' AND alias_key = ?) AND platform = ?", (pid, alias, alias_key(alias), platform)
    with transaction(conn):
        held = platform and conn.execute(f"SELECT COUNT(*) FROM person_aliases WHERE {this[0]}", this[1]).fetchone()[0]
        if held:
            _only_the_owner(by, f"the account {alias} on {platform}", f"{LEFT}{PROPOSE['account']}, or `fsh review decide` when a question about it is open", f"fsh person alias remove --person {pid} --alias … --platform …")
            _withdraw(conn, pid, _Subject(evidence.mention(platform=platform, handle=alias), None))
        n = max(held or 0, conn.execute(f"DELETE FROM person_aliases WHERE {this[0]}", this[1]).rowcount)
        if not platform and has_reviews(conn):
            n += conn.execute("DELETE FROM person_names WHERE person_id = ? AND name = ?", (pid, alias)).rowcount
    if not n:
        raise CliError("NOT_FOUND", f"alias {alias!r} ({platform or 'any platform'}) not found for {pid}")
    return {"person_id": pid, "alias": alias, "platform": platform, "removed": n}


def appearance_list(conn: Connection, person_id: str, limit: int = 200) -> list[dict[str, Any]]:
    pid = resolve_id(conn, person_id)
    return [dict(r) for r in conn.execute(
        "SELECT a.id, a.content_id, a.source_id, a.role, a.match_confidence, a.match_status, a.evidence, c.title, c.url, c.platform "
        "FROM person_appearances a LEFT JOIN contents c ON c.id = a.content_id WHERE a.person_id = ? ORDER BY a.id LIMIT ?", (pid, limit))]


def appearance_remove(conn: Connection, appearance_id: int, by: str = "agent") -> dict[str, Any]:
    with transaction(conn):
        if conn.execute("SELECT 1 FROM person_appearances WHERE id = ?", (appearance_id,)).fetchone() is None:
            raise CliError("NOT_FOUND", f"appearance {appearance_id} not found")
        if conn.execute(f"SELECT 1 FROM person_appearances a WHERE a.id = ? AND a.match_status = 'rejected' AND {NO_DUPLICATE}", (appearance_id,)).fetchone():
            raise CliError("CONFLICT", "this appearance is decided to be somebody else's, and that holds", "only the user takes that back, in a terminal")
        _only_the_owner(by, f"appearance {appearance_id}", f"{LEFT}{PROPOSE['appearance']}, or `fsh review decide` when a question about it is open", f"fsh person appearance remove {appearance_id}")
        if (q := _question(conn, "appearance", appearance_id)) is not None:
            r = conn.execute("SELECT * FROM person_reviews WHERE id = ?", (q,)).fetchone()
            row = _row_of(conn, r)
            if row:
                _withdraw(conn, row["person_id"], _subject_of(conn, r, row))
        n = conn.execute("DELETE FROM person_appearances WHERE id = ?", (appearance_id,)).rowcount
    return {"id": appearance_id, "removed": n}


def _ties_of(conn: Connection, pid: str) -> str | None:
    """What an agent would take away with this person; None: nothing but names."""
    asks = {"a link": "SELECT 1 FROM person_links WHERE person_id = ?", "an account": "SELECT 1 FROM person_aliases WHERE person_id = ? AND platform <> ''", "an appearance": "SELECT 1 FROM person_appearances WHERE person_id = ?",
            "a source": "SELECT 1 FROM sources WHERE person_id = ?"}
    if has_reviews(conn):
        asks |= {"a text": "SELECT 1 FROM mentions WHERE person_id = ?", "a decision": "SELECT 1 FROM person_decisions WHERE person_id = ? AND removed_at IS NULL"}
    ids = conn.execute("SELECT external_ids FROM persons WHERE id = ?", (pid,)).fetchone()[0]
    return next((what for what, sql in asks.items() if conn.execute(sql, (pid,)).fetchone()), None) or ("a registry id" if evidence.registry_of(_registry(ids)) else None)


def remove(conn: Connection, person_id: str, reason: str, by: str = "agent") -> dict[str, Any]:
    """Delete a person created by mistake. Refused when anything cites them (use `merge` into the right person instead), and for an agent when anything ties them."""
    pid = resolve_id(conn, person_id)
    if conn.execute("SELECT 1 FROM persons WHERE id = ?", (pid,)).fetchone() is None:
        raise CliError("NOT_FOUND", f"person {person_id} not found")
    if has_merges(conn) and conn.execute("SELECT 1 FROM person_merges WHERE ? IN (src, dst)", (pid,)).fetchone() or conn.execute("SELECT 1 FROM persons WHERE merged_into = ?", (pid,)).fetchone():
        raise CliError("CONFLICT", f"{pid} is part of a merge and cannot be removed", "`fsh person merge --undo <number>` takes the merge back; `fsh forget person:<id>` is for the user")
    n = conn.execute("SELECT COUNT(*) FROM card_citations WHERE person_id = ?", (pid,)).fetchone()[0]
    if n:
        raise CliError("CONFLICT", f"{pid} is cited by {n} citation(s) and cannot be removed", "merge them into the right person: kb person merge --from ID --into ID")
    with transaction(conn):
        if by != "owner" and (held := _ties_of(conn, pid)):
            raise CliError("CONFLICT", f"{pid} has {held}, and only the user takes that away",
                           f"a record made by mistake: tell the user, who types `fsh person remove {pid} --reason …`; when it is somebody who has a record, `fsh person merge --from {pid} --into <id>` with proof, else the user")
        conn.execute("UPDATE sources SET person_id = NULL WHERE person_id = ?", (pid,))
        conn.execute("UPDATE contents SET person_id = NULL WHERE person_id = ?", (pid,))
        conn.execute("UPDATE content_segments SET person_id = NULL WHERE person_id = ?", (pid,))
        if has_reviews(conn):
            conn.execute("UPDATE mentions SET status = 'open', person_id = NULL, proof = NULL WHERE person_id = ?", (pid,))
            for t in ("person_names", "name_words", "person_calls"):
                conn.execute(f"DELETE FROM {t} WHERE person_id = ?", (pid,))
        counts = {t: conn.execute(f"DELETE FROM {t} WHERE person_id = ?", (pid,)).rowcount for t in ("person_aliases", "person_links", "person_appearances", "person_images", "person_skills")}
        conn.execute("DELETE FROM persons WHERE id = ?", (pid,))
    return {"person_id": pid, "removed": True, "reason": reason, "deleted_rows": counts}


def person_cards(conn: Connection, person_id: str, category: str | None = None, short: bool = False, today: str | None = None) -> dict[str, Any]:
    """Active cards with at least one citation by the person, grouped by category (input of the rulebook synthesizer). `short`: the same cards, each with its
    support today and the side on which the person stands, which their newest quote says, and without the quotes."""
    if conn.execute("SELECT 1 FROM persons WHERE id = ?", (person_id,)).fetchone() is None:
        raise CliError("NOT_FOUND", f"person {person_id} not found")
    person_id = resolve_id(conn, person_id)
    sql = ("SELECT DISTINCT k.id FROM knowledge_cards k JOIN card_backing c ON c.card_id = k.id "
           "WHERE c.person_id = ? AND k.status = 'active'")
    args: list[Any] = [person_id]
    if category:
        sql += " AND k.category = ?"
        args.append(category)
    from fsh.core import cards as cards_mod
    groups: dict[str, list[dict[str, Any]]] = {}
    if short:
        ids = [r[0] for r in conn.execute(sql, args)]
        stance = {r["card_id"]: r["stance"] for r in conn.execute("SELECT card_id, stance FROM card_citations WHERE person_id = ? AND withdrawn_at IS NULL ORDER BY said_on, id", (person_id,))}
        value = support.of_cards(conn, ids, support.day_number(today or utc_now()))
        for r in conn.execute(f"SELECT id, category, subject, claim, kind, evidence_level FROM knowledge_cards WHERE id {AMONG} ORDER BY id", (dumps(ids),)):
            groups.setdefault(r["category"], []).append({**{k: r[k] for k in ("id", "subject", "claim", "kind", "evidence_level")}, "support": value[r["id"]], "stance": "disputes" if stance[r["id"]] == "disputes" else "supports"})
        return {"person_id": person_id, "total": len(ids), "categories": groups}
    for r in conn.execute(sql + " ORDER BY k.id", args):
        card = cards_mod.card_row(conn, r["id"])
        card["citations"] = [c for c in cards_mod._citations(conn, r["id"]) if c["person_id"] == person_id]
        card["stats"] = cards_mod._stats(conn, r["id"])
        groups.setdefault(card["category"], []).append(card)
    return {"person_id": person_id, "total": sum(len(v) for v in groups.values()), "categories": groups}


def review_appearance(conn: Connection, appearance_id: int, action: str, to_person: str | None = None, run_id: int | None = None) -> dict[str, Any]:
    """`fsh persons review --confirm`, `--reject` and `--reassign`: the owner has typed it in a terminal. The same decisions as `fsh review decide`."""
    if action not in ("confirm", "reject", "reassign"):
        raise CliError("USAGE", "action must be confirm, reject or reassign")
    with transaction(conn):
        a = conn.execute("SELECT * FROM person_appearances WHERE id = ?", (appearance_id,)).fetchone()
        if a is None:
            raise CliError("NOT_FOUND", f"appearance {appearance_id} not found")
        if action == "reassign":
            _must_be(conn, "persons", to_person)
        known, s = _Known(conn), _speaker(conn, a["person_id"], a["content_id"], a["source_id"], a["role"])
        rid = _question(conn, "appearance", appearance_id) or _ask_row(conn, "appearance", appearance_id, s, "reviewed by hand", 0, run_id)
        who = to_person if action == "reassign" else known.real(a["person_id"])
        _decide(conn, rid, "not-same" if action == "reject" else "same", f"fsh persons review: {action}", _own_words(s), person=who, by="owner", run_id=run_id)
    return {"appearance_id": appearance_id, "action": action, "to": to_person}


# --- who is meant (FSH-08) ------------------------------------------------------------------------------------------
# `evidence.judge` decides; this part reads what is known, and stores mentions, questions and decisions (migrations 011 and 017). PPL-R1 to PPL-R9 in logic.json.

APPEARS_AS = {"account": "author", "filer": "author", "speaker": "guest"}  # the role of an appearance for a role of a mention; any other is the same word
ANSWERS = ("same", "new", "not-same", "no-person", "owner", "reopen")
NO_DUPLICATE = "COALESCE(a.evidence, '') NOT LIKE '%[merged duplicate]'"  # `merge` leaves such a rejected row behind
AMONG = "IN (SELECT value FROM json_each(?))"
NEWER, AT_ODDS = "a text states something that speaks against the decision", "the decisions about it contradict each other"
DOUBTED = "an agent says that this is not theirs"  # of what was confirmed: it stays so, and stays evidence, until the owner has decided (PPL-R5)
PROPOSED = "somebody has proposed it"  # why a question about an account is asked, when only somebody's word speaks for it
FOLLOWS = "as decided in review {}"  # of a row that is confirmed because a decision holds for its account
TIED = "a known person was tied to it before"  # why nobody new is made of it without the owner (PPL-R10)
COUNTED = "counted"  # among the keys of a question about a link: its account was the person's already, so that the question hides nothing (PPL-R10)
DECIDED = "decided by the "  # `agent: …` or `owner: …`: the proof of a link that rests on an answer
PROVING = ("id ", "handle ", *(f"{kind} " for kind in evidence.PROVES))  # the keys of a mention that can prove something
# A question that is asked again: it waits for the owner when it did before, also when another answer had settled it meanwhile.
ASKED = "CASE WHEN status = 'owner' OR EXISTS (SELECT 1 FROM person_decisions d WHERE d.review_id = person_reviews.id AND d.answer = 'owner' AND d.removed_at IS NULL) THEN 'owner' ELSE 'open' END"
LINKED = "linked {}"  # among the keys of a question: the link of this text rests on its answer, whatever the two say since: a handle, a name and a source change (PPL-R4)
FOLLOWED = "confirmed {} {}"  # the same of an appearance or a link
BROUGHT = "brought "  # among the keys of a text, before one of the marks above: its person has this because the text states it, and no answer is behind it
NO_LONGER = "the answer on which it rested was taken back"  # why a row waits that somebody had doubted before
GIVES = "gives"  # among them, too: every account and id that its answer brings is written there as `gave …`, so any other one was the person's before
MOST_SECONDS = 300  # a question that stood longer before the owner was left standing
UNSETTLED = f"r.status <> 'settled' AND r.why IS NOT '{DOUBTED}'"  # a question that takes the weight from an appearance or a link


def has_reviews(conn: Connection) -> bool:
    """False before migration 011."""
    return has(conn, "person_reviews")


def has_merges(conn: Connection) -> bool:
    """False before migration 012."""
    return has(conn, "person_merges")


def has_proposals(conn: Connection) -> bool:
    """False before migration 017."""
    return any(c.name == "proposed" for c in columns(conn, "person_decisions"))


def has_versions(conn: Connection) -> bool:
    """False before migration 020."""
    return has(conn, "skill_versions")


def _must_have_proposals(conn: Connection) -> None:
    _must_have_reviews(conn)
    if not has_proposals(conn):
        raise CliError("CONFLICT", "the database cannot keep who proposed what yet", "run `fsh kb migrate` (a backup is taken first)")


def _must_have_reviews(conn: Connection) -> None:
    if not has_reviews(conn):
        raise CliError("CONFLICT", "the database has no review list yet", "run `fsh kb migrate` (a backup is taken first)")


class _Subject(NamedTuple):
    """Whom a text means, and where a name without an account counts: its source, or its content when the source is a whole site."""
    said: dict[str, Any]
    place: str | None
    content_id: str | None = None

    @property
    def keys(self) -> list[str]:
        return evidence.keys(self.said, self.place)


class _Known:
    """What is known of people, read once for one command."""

    def __init__(self, conn: Connection) -> None:
        _must_have_reviews(conn)
        self.conn = conn
        self.merged = {r[0]: r[1] for r in conn.execute("SELECT id, merged_into FROM persons WHERE status = 'merged' AND merged_into IS NOT NULL")}
        self._people: dict[str, evidence.Person | None] = {}
        self._stored: dict[str, evidence.Person] = {}
        self._elsewhere: dict[str, dict[str, set[str]]] = {}
        self._linked: dict[str, list[evidence.Account]] = {}  # of the pages that `_look_for` has found
        self._looked_for: set[str] = set()
        self._page_owners: dict[str, set[str]] | None = None
        self._odd: tuple[int, set[str]] = -1, set()

    def real(self, pid: str) -> str:
        seen: set[str] = set()
        while pid in self.merged and pid not in seen:
            seen.add(pid)
            pid = self.merged[pid]
        return pid

    def person(self, pid: str) -> evidence.Person | None:
        """None for a person that is not there any more. A merged one counts as the one it was merged into."""
        pid = self.real(pid)
        if pid not in self._people:
            self._people[pid] = self._read(pid)
        return self._people[pid]

    def forget(self, pid: str) -> None:
        """It has changed; read it again."""
        self._people.pop(pid, None)
        self._elsewhere.pop(pid, None)

    def seen(self, pid: str, content_id: str | None) -> evidence.Person | None:
        """The person for a mention in this content. Who stands beside them there says nothing about it: only what other contents say is a hint."""
        p = self.person(pid)
        there = self._elsewhere.get(self.real(pid), {})
        if p is None or not any(content_id in contents for contents in there.values()):
            return p
        return p._replace(beside=frozenset(who for who, contents in there.items() if contents - {content_id}))

    def _read(self, pid: str) -> evidence.Person | None:
        p = self.conn.execute("SELECT * FROM persons WHERE id = ? AND status = 'active'", (pid,)).fetchone()
        if p is None:
            return None
        family = dumps([pid, *(i for i in self.merged if self.real(i) == pid)])
        # Every account and id that a text or an answer has given them, each once: with a limit, a thousand new texts would push an old account out (PPL-R10).
        only = "json_object('name', json_extract({0}, '$.name'), 'platform', json_extract({0}, '$.platform'), 'account_id', json_extract({0}, '$.account_id'), 'handle', json_extract({0}, '$.handle'), 'registry', json_extract({0}, '$.registry'))"
        said = [loads(r[0], {}) for r in self.conn.execute(
            f"SELECT {only.format('said_json')} FROM mentions WHERE person_id {AMONG} UNION SELECT {only.format('r.said_json')} FROM person_reviews r JOIN person_decisions d ON d.review_id = r.id "
            f"WHERE d.person_id {AMONG} AND d.answer IN ('same', 'new') AND d.removed_at IS NULL", (family, family))]
        links = self.conn.execute(f"SELECT l.url, l.platform, l.handle FROM person_links l WHERE l.person_id {AMONG} AND l.match_status = 'confirmed' AND TRIM(COALESCE(l.evidence, '')) <> '' "
                                  f"AND NOT EXISTS (SELECT 1 FROM person_reviews r WHERE r.kind = 'link' AND r.subject = CAST(l.id AS TEXT) AND {UNSETTLED}) ORDER BY l.id", (family,)).fetchall()
        doubted = [_link_account(r) for r in self.conn.execute(
            f"SELECT l.url, l.platform, l.handle FROM person_links l JOIN person_reviews r ON r.kind = 'link' AND r.subject = CAST(l.id AS TEXT) AND {UNSETTLED} WHERE l.person_id {AMONG} "
            f"AND NOT EXISTS (SELECT 1 FROM person_review_keys k WHERE k.review_id = r.id AND k.key = '{COUNTED}')", (family,))]
        aliases = self.conn.execute(f"SELECT alias, platform FROM person_aliases WHERE person_id {AMONG} ORDER BY platform, alias", (family,)).fetchall()
        accounts = [a for r in aliases if r["platform"] and (a := {"platform": r["platform"], "handle": r["alias"]}) and not any(evidence.same_account(evidence.account(a), d) for d in doubted)]
        stored = [a for r in aliases if r["platform"] and (a := evidence.account({"platform": r["platform"], "handle": r["alias"]}))]  # also one in doubt: a question is no proof, but it unties nobody (PPL-R10)
        accounts += [a._asdict() for r in links if (a := _link_account(r))] + [m for m in said if evidence.account(m)] + self._renamed(family)
        accounts += [a._asdict() for r in self.conn.execute(
            f"SELECT s.id, s.platform, s.kind FROM person_appearances a JOIN sources s ON s.id = a.source_id WHERE a.person_id {AMONG} AND a.role = 'owner' AND a.match_status = 'confirmed' AND TRIM(COALESCE(a.evidence, '')) <> '' "
            f"AND NOT EXISTS (SELECT 1 FROM person_reviews r WHERE r.kind = 'appearance' AND r.subject = CAST(a.id AS TEXT) AND {UNSETTLED})", (family,)) if (a := _source_account(r))]
        ids: dict[str, list[str]] = {}
        for given in [*(_registry(r[0]) for r in self.conn.execute(f"SELECT external_ids FROM persons WHERE id {AMONG}", (family,))), *(m.get("registry") or {} for m in said)]:
            for kind, value in given.items():
                ids.setdefault(kind, []).extend(value if isinstance(value, list) else [value])
        names = [p["canonical_name"], p["moniker"], *(r["alias"] for r in aliases if not r["platform"]),
                 *(r[0] for r in self.conn.execute(f"SELECT name FROM person_names WHERE person_id {AMONG} UNION SELECT canonical_name FROM persons WHERE id {AMONG}", (family, family))), *(m.get("name") for m in said)]
        them = evidence.person({"id": pid, "names": list(dict.fromkeys(filter(None, names))), "accounts": accounts, "pages": [{"url": r["url"], "accounts": self._linked_from(r["url"])} for r in links],
                                "registry": ids, "employer": [p["affiliation"]] if p["affiliation"] else [], "topics": [t for t in re.split(r"[,;/]", p["domains"] or "") if t.strip()], "beside": self._beside_person(pid, family)})
        self._stored[pid] = them._replace(accounts=tuple(dict.fromkeys((*them.accounts, *stored))), pages=tuple(page._replace(accounts=tuple(dict.fromkeys((*page.accounts, *self._ever_linked_from(page.url))))) for page in them.pages))
        return them

    def _renamed(self, family: str) -> list[dict[str, str]]:
        """The earlier handles of the accounts in their texts: a text keeps the newest one, and its keys keep all."""
        rows = self.conn.execute(f"SELECT k.mention_id, k.key FROM mention_keys k WHERE k.mention_id IN (SELECT m.id FROM mentions m JOIN mention_keys h ON h.mention_id = m.id AND h.key GLOB 'handle *' WHERE m.person_id {AMONG} GROUP BY m.id HAVING COUNT(*) > 1) "
                                 "AND (k.key GLOB 'handle *' OR k.key GLOB 'id *') ORDER BY k.mention_id, k.key", (family,)).fetchall()
        texts: dict[int, list[str]] = {}
        for r in rows:
            texts.setdefault(r["mention_id"], []).append(r["key"])
        return [a._asdict() for keys in texts.values() for a in _accounts_in(keys)]

    def _ever_linked_from(self, url: str) -> list[evidence.Account]:
        """The accounts to which a page has linked since it was stored first, also when it was stored again without them."""
        return _accounts_in(r[0] for r in self.conn.execute("SELECT key FROM page_accounts WHERE content_id = ?", (web_content_id(url),)))

    def linking(self, own: evidence.Account) -> set[str]:
        """The people with a page that links or has ever linked to this account. By the address of each link: its page may be stored under another one by now, or have been
        stored before pages were indexed. Read once: no command changes a link or a page and asks the same `_Known` again."""
        self._look_for([own])
        pages = {page for page, accounts in self._linked.items() if any(evidence.same_account(own, a) for a in accounts)}
        for r in self.conn.execute(f"SELECT DISTINCT content_id FROM page_accounts WHERE key {AMONG}", (dumps(evidence.keys(own._asdict(), None)),)).fetchall():
            if r[0] not in pages:  # with every number that the page has given an account of this platform: a handle beside another number is somebody else's
                ids = self.conn.execute("SELECT key FROM page_accounts WHERE key >= ? AND key < ? AND content_id = ?", (f"id {own.platform} ", f"id {own.platform}!", r[0])).fetchall()
                pages |= {r[0]} if not own.account_id or not ids or f"id {own.platform} {own.account_id}" in [i[0] for i in ids] else set()
        if pages and self._page_owners is None:
            self._page_owners = {}
            for r in self.conn.execute("SELECT DISTINCT person_id, url FROM person_links WHERE match_status = 'confirmed'"):
                self._page_owners.setdefault(web_content_id(r["url"]), set()).add(r["person_id"])
        return {pid for page in pages for pid in (self._page_owners or {}).get(page, ())}

    def _look_for(self, accounts: Iterable[evidence.Account]) -> None:
        """Reads the links of the stored pages that may lead to one of these accounts, in one go. They are parsed only where the text can hold it: a handle in ASCII
        stands there as it is, in capitals or not, or it comes from letters that are no ASCII, or that JSON writes with a backslash."""
        words = sorted({w[:100] for a in accounts for w in (a.account_id, a.handle) if w} - self._looked_for)
        for i in range(0, len(words), 100):
            some = ["%" + re.sub(r"([%_!])", r"!\1", w) + "%" for w in words[i:i + 100]]
            named = " OR links_json LIKE ? ESCAPE '!'" * len(some)
            for r in self.conn.execute("SELECT id, links_json FROM contents WHERE links_json <> '[]' AND SUBSTR(id, 1, 4) = 'web:' AND (INSTR(links_json, '\\') > 0 "
                                       f"OR LENGTH(links_json) <> LENGTH(CAST(links_json AS BLOB)){named})", some):
                self._linked[r["id"]] = [a for link in loads(r["links_json"], []) if isinstance(link, str) and (a := evidence.account_in(link))]
        self._looked_for |= set(words)

    def _linked_from(self, url: str) -> list[dict[str, str]]:
        """The accounts to which a page links, when the page is stored."""
        r = self.conn.execute("SELECT links_json FROM contents WHERE id = ?", (web_content_id(url),)).fetchone()
        return [a._asdict() for link in loads(r[0], []) if (a := evidence.account_in(link))] if r else []

    def _beside_person(self, pid: str, family: str) -> list[str]:
        rows = self.conn.execute(
            f"SELECT DISTINCT k.key, own.content_id FROM mentions own JOIN mentions other ON other.content_id = own.content_id AND other.id <> own.id JOIN mention_keys k ON k.mention_id = other.id AND k.key LIKE 'called %' "
            f"WHERE own.person_id {AMONG} LIMIT 500", (family,)).fetchall()
        shows = self.conn.execute(
            f"SELECT DISTINCT s.id, c.id FROM person_appearances a JOIN contents c ON c.id = a.content_id JOIN sources s ON s.id = c.source_id AND s.kind <> 'site' "
            f"WHERE a.person_id {AMONG} AND a.match_status = 'confirmed' LIMIT 100", (family,)).fetchall()
        there = self._elsewhere[pid] = {}
        for who, content_id in (*rows, *shows):
            there.setdefault("with " + who.removeprefix("called "), set()).add(content_id)
        return list(there)

    def tied_to(self, facts: _Facts, also: Iterable[evidence.Account] = ()) -> list[str]:
        """The known people whom the data tie to the person of a record (PPL-R11): `tied` asked about each account, and about its pages and ids. Whoever the owner has
        said not to be this person is none of them. `also`: accounts of the person that are no news."""
        shared = {"registry": facts.registry, "links": facts.links}
        self._look_for(facts.accounts)
        whole = lambda a: _Subject(evidence.mention(**shared, **a._asdict()), None)
        refused = {a: self.refused(whole(a), by=("owner",)) for a in dict.fromkeys((*facts.accounts, *also))}
        found = dict.fromkeys(self.tied(_Subject(evidence.mention(**shared), None), set().union(*refused.values())) if evidence.mention(**shared) else ())
        for a in facts.accounts:
            found |= dict.fromkeys(self.tied(_Subject(evidence.mention(**a._asdict()), None), refused[a]))
            if a.handle.isdecimal():  # perhaps it is the number of the account
                found |= dict.fromkeys(self.tied(_Subject(evidence.mention(platform=a.platform, account_id=a.handle), None), refused[a]))
        return list(found)

    # --- finding the people worth a look

    def near(self, s: _Subject, beside: frozenset[str]) -> list[evidence.Person]:
        """Everybody for whom proof or a hint about the one person may stand in the data. `judge` looks at them closely."""
        m, found = s.said, set()
        own = evidence.account(m)
        found |= {r[0] for r in self.conn.execute(f"SELECT m.person_id FROM mention_keys k JOIN mentions m ON m.id = k.mention_id WHERE k.key {AMONG} AND m.person_id IS NOT NULL", (dumps(s.keys),))}
        found |= {d["person_id"] for d in self.decisions(s) if d["person_id"]}
        if own:
            names = dumps(evidence.platform_names(own.platform))
            if own.handle:
                found |= {r[0] for r in self.conn.execute(f"SELECT person_id FROM person_aliases WHERE alias_key = ? AND LOWER(TRIM(platform)) {AMONG}", (alias_key(own.handle), names))}
                found |= {r[0] for r in self.conn.execute(f"SELECT person_id FROM person_links WHERE handle IS NOT NULL AND LTRIM(LOWER(handle), '@') = ? AND LOWER(TRIM(platform)) {AMONG}", (own.handle, names))}
            for native in filter(None, (own.account_id, own.handle)):
                found |= {r[0] for r in self.conn.execute(f"SELECT person_id FROM sources WHERE id {AMONG} AND person_id IS NOT NULL", (dumps([f"{own.platform}:{k}:{native}" for k in ("user", "channel")]),))}
            pages = [r[0] for r in self.conn.execute(f"SELECT c.url FROM page_accounts p JOIN contents c ON c.id = p.content_id WHERE p.key {AMONG}", (dumps([k for k in s.keys if k.startswith(("id ", "handle "))]),))]
            found |= self._owners_of(pages)
        found |= self._owners_of(m.get("links", []))
        for ids in evidence.registry_of(m.get("registry")).values():
            for i in ids:
                found |= {r[0] for r in self.conn.execute("SELECT id FROM persons WHERE external_ids LIKE ?", (f"%{i}%",))}
        if m.get("name"):
            found |= self.named(m["name"])
        together: set[str] = set()
        if beside:
            together = {r[0] for r in self.conn.execute(
                f"SELECT DISTINCT m.person_id FROM mention_keys k JOIN mentions there ON there.id = k.mention_id JOIN mentions m ON m.content_id = there.content_id AND m.person_id IS NOT NULL WHERE k.key {AMONG} LIMIT 500",
                (dumps(["called " + b.removeprefix("with ") for b in beside]),))}
            together |= {r[0] for r in self.conn.execute(
                f"SELECT DISTINCT a.person_id FROM contents c JOIN person_appearances a ON a.content_id = c.id AND a.match_status = 'confirmed' WHERE c.source_id {AMONG} LIMIT 5000", (dumps([b.removeprefix("with ") for b in beside]),))}
        found |= together
        if m.get("affiliation"):
            found |= {r["id"] for r in self.conn.execute("SELECT id, affiliation FROM persons WHERE status = 'active' AND affiliation IS NOT NULL") if evidence.same_employer(m["affiliation"], r["affiliation"])}
        return [p for i in sorted({self.real(i) for i in found}) if (p := self.seen(i, s.content_id))]

    def _owners_of(self, urls: Iterable[str]) -> set[str]:
        keys = {evidence.page_key(u) for u in urls if u}
        if len(keys) > 20:
            return {r[0] for r in self.conn.execute("SELECT person_id, url FROM person_links WHERE match_status = 'confirmed'") if evidence.page_key(r[1]) in keys}
        return {r[0] for u in keys for r in self.conn.execute("SELECT person_id, url FROM person_links WHERE match_status = 'confirmed' AND INSTR(LOWER(url), ?) > 0", (u.lower(),)) if evidence.page_key(r[1]) == u}

    def _by_word(self, name: str) -> set[str]:
        """People with a word of this name in one of theirs, or a short form of it, and perhaps a few more."""
        found, words = set(), {w for form in evidence.spellings(name) for w in form if len(w) > 1}
        if q := fts.match_any(sorted({*fts.tokens(name.casefold()), *words, *(x for w in words for x in evidence.short_or_long(w))}), "names"):
            found = {r[0] for r in self.conn.execute("SELECT person_id FROM persons_fts WHERE persons_fts MATCH ?", (q,))}
        # That index keeps letters such as `ł`, which are no `l` with an accent.
        if self._odd[0] != self.conn.total_changes:  # nothing was written since they were read
            odd = "*[łŁđĐøØæÆœŒßðÐþÞıäöüÄÖÜåÅ''’-]*"
            self._odd = self.conn.total_changes, {r[0] for r in self.conn.execute("SELECT id FROM persons WHERE canonical_name GLOB ? OR moniker GLOB ? UNION SELECT person_id FROM person_aliases WHERE platform = '' AND alias GLOB ?", (odd,) * 3)}
        return found | self._odd[1] | {r[0] for r in self.conn.execute(f"SELECT person_id FROM name_words WHERE word {AMONG}", (dumps(sorted(words)),))}

    def named(self, name: str) -> set[str]:
        """People with an equal or similar name."""
        found = dumps(sorted(self._by_word(name)))
        rows = self.conn.execute(f"SELECT id, canonical_name AS name FROM persons WHERE id {AMONG} UNION SELECT id, moniker FROM persons WHERE id {AMONG} AND moniker IS NOT NULL "
                                 f"UNION SELECT person_id, alias FROM person_aliases WHERE platform = '' AND person_id {AMONG} UNION SELECT person_id, name FROM name_words WHERE word {AMONG}",
                                 (found, found, found, dumps(sorted({w for form in evidence.spellings(name) for w in form}))))
        return {r["id"] for r in rows if evidence.compare_names(name, r["name"])}

    # --- what was decided

    def decisions(self, s: _Subject) -> list[Row]:
        """The decisions that hold for this account, id, or name in its source. A proposal is none."""
        rows = self.conn.execute(f"SELECT DISTINCT d.*, r.said_json, r.source, r.status FROM person_review_keys k JOIN person_reviews r ON r.id = k.review_id JOIN person_decisions d ON d.review_id = r.id "
                                 f"WHERE k.key {AMONG} AND d.removed_at IS NULL AND d.answer <> 'owner' ORDER BY d.id", (dumps(s.keys),)).fetchall()
        found = [r for r in rows if evidence.same_subject(s.said, s.place, loads(r["said_json"], {}), r["source"])]
        # An old appearance or link that was rejected has only its row.
        if s.content_id:
            role = APPEARS_AS.get(s.said.get("role", ""), s.said.get("role"))
            found += self.conn.execute(f"SELECT d.*, a.role FROM person_appearances a JOIN person_reviews r ON r.kind = 'appearance' AND r.subject = CAST(a.id AS TEXT) JOIN person_decisions d ON d.review_id = r.id "
                                       f"WHERE a.content_id = ? AND a.role = ? AND r.said_json = '{{}}' AND d.removed_at IS NULL AND d.answer <> 'owner' AND {NO_DUPLICATE}", (s.content_id, role)).fetchall()
        if own := evidence.account(s.said):
            found += [r for r in self.conn.execute(f"SELECT d.*, l.url, l.platform, l.handle FROM person_links l JOIN person_reviews r ON r.kind = 'link' AND r.subject = CAST(l.id AS TEXT) JOIN person_decisions d ON d.review_id = r.id "
                                                   f"WHERE l.platform {AMONG} AND r.said_json = '{{}}' AND d.removed_at IS NULL AND d.answer <> 'owner'", (dumps(evidence.platform_names(own.platform)),)) if evidence.same_account(own, _link_account(r))]
        return found

    def refused(self, s: _Subject, by: tuple[str, ...] = ("agent", "owner")) -> set[str]:
        return {self.real(d["person_id"]) for d in self.decisions(s) if d["answer"] == "not_same" and d["person_id"] and d["by"] in by}

    def free(self, s: _Subject) -> bool:
        """May an agent alone say that this is somebody new? Nobody known is tied to it, and no earlier answer holds for it (PPL-R6)."""
        return not self.tied(s) and not any(d["answer"] in ("same", "new", "no_person") for d in self.decisions(s))

    def tied(self, s: _Subject, but: Collection[str] = ()) -> list[str]:
        """The known people whom the data tie to what this question is about (`evidence.tied`): to any text that waits for it, and to every account and handle that these
        have named. What an agent has overwritten since counts as if it still stood there (PPL-R10). `but`: whom the owner has refused about something else of the same person."""
        rows = [m for m in _mentions_of(self.conn, s) if m["person_id"] is None]  # a text that is linked keeps its person whatever is answered here
        about = {dumps(said): _Subject(said, s.place) for said in [s.said, *(loads(m["said_json"], {}) for m in rows)]}
        keys = [r[0] for r in self.conn.execute(f"SELECT DISTINCT o.key FROM person_review_keys k JOIN person_reviews r ON r.id = k.review_id AND r.kind = 'mention' JOIN person_review_keys o ON o.review_id = r.id WHERE k.key {AMONG} "
                                                f"AND r.said_json = ?", (dumps(s.keys), dumps(s.said)))]
        keys += [r[0] for m in rows for r in self.conn.execute("SELECT key FROM mention_keys WHERE mention_id = ?", (m["id"],))]
        for a in _accounts_in(keys):
            said = evidence.mention(**{**s.said, **a._asdict()})
            about.setdefault(dumps(said), _Subject(said, s.place))
        not_them = self.refused(s, by=("owner",)) | set(but)
        found: dict[str, None] = {}
        for one in about.values():
            own, near = evidence.account(one.said), {p.id for p in self.near(one, frozenset())}
            near |= {self.real(pid) for pid in (self.linking(own) if own else ())}
            found |= dict.fromkeys(evidence.tied(one.said, [self._stored[i] for i in sorted(near) if self.person(i)], not_them | self.refused(one, by=("owner",))))
        return list(found)

    def _changed_hands(self, s: _Subject, d: Row) -> bool:
        """The decision was about a handle, and the person is known by now to hold it with another account id than this one."""
        own, then, p = evidence.account(s.said), evidence.account(loads(d["said_json"], {}) if "said_json" in d.keys() else {}), self.person(d["person_id"])
        if not own or not own.account_id or not then or then.account_id or p is None:
            return False
        return any(a.platform == own.platform and a.handle == then.handle and a.account_id not in ("", own.account_id) for a in p.accounts)

    def judge(self, s: _Subject, beside: frozenset[str] = frozenset(), topics: Iterable[str] = ()) -> evidence.Verdict:
        """`linked` also by a decision that holds; `no_person` only by one."""
        held = self.decisions(s)
        refused = {self.real(d["person_id"]) for d in held if d["answer"] == "not_same" and d["person_id"]}
        same = {self.real(d["person_id"]): d for d in held if d["answer"] in ("same", "new") and self.person(d["person_id"]) and not self._changed_hands(s, d)}
        v = evidence.judge(s.said, self.near(s, beside), beside=beside, topics=list(topics), refused=refused)
        if len(same) == 1 and not refused & set(same):
            (pid, d), = same.items()
            # What a text states since then may speak against it. A question that is settled again was settled with that in view.
            seen = _stated(loads(d["said_json"], {})) if "said_json" in d.keys() and d["status"] == "settled" else set()
            if _stated(s.said) - seen and any(c.against if c.id == pid else c.proof for c in v.candidates):
                return v._replace(status="review", person=None, why=NEWER)
            return evidence.Verdict("linked", pid, (evidence.Candidate(pid, (f"{DECIDED}{d['by']}: {d['reason']}",), (), ()),))
        if not same and any(d["answer"] == "no_person" for d in held) and not any(c.proof for c in v.candidates):
            return evidence.Verdict("no_person", None, ())
        return v if not same else v._replace(status="review", person=None, why=AT_ODDS)


def _stated(said: dict[str, Any]) -> set[str]:
    """What can prove something."""
    return {*evidence.keys(said, None), *map(evidence.page_key, said.get("links", []))}


def _together(old: dict[str, Any], new: dict[str, Any]) -> dict[str, Any]:
    """Two mentions of one subject as one, without losing an id or a link of the first."""
    one, two = (evidence.registry_of(m.get("registry")) for m in (old, new))
    ids = {k: sorted(one.get(k, frozenset()) | two.get(k, frozenset())) for k in evidence.REGISTRY if k in one or k in two}
    then, now = evidence.account(old), evidence.account(new)
    if then and not evidence.same_account(then, now):  # another account of the same subject, or half of one, does not replace the first
        new = {k: v for k, v in new.items() if k not in ("platform", "account_id", "handle")}
    return evidence.mention(**{**old, **new, "registry": {k: v[0] if len(v) == 1 else v for k, v in ids.items()}, "links": list(dict.fromkeys([*old.get("links", []), *new.get("links", [])]))})


def _accounts_in(keys: Iterable[str]) -> list[evidence.Account]:
    """The accounts in the keys of one mention or one page: `id x 42`, `handle x name`. A handle goes with the id on the same platform."""
    ids: dict[str, list[str]] = {}
    handles: dict[str, list[str]] = {}
    for key in keys:
        what, _, rest = key.partition(" ")
        platform, _, value = rest.partition(" ")
        if value and what in ("id", "handle"):
            (ids if what == "id" else handles).setdefault(platform, []).append(value)
    return [evidence.Account(p, i, h) for p in dict.fromkeys((*ids, *handles)) for i in dict.fromkeys(ids.get(p, [""])) for h in dict.fromkeys(handles.get(p, [""]))]


def _link_account(r: Row) -> evidence.Account | None:
    return evidence.account({"platform": r["platform"], "handle": r["handle"]}) or evidence.account_in(r["url"])


def _source_account(r: Row) -> evidence.Account | None:
    """The account that a source is, as `bluesky:user:name` or `youtube:channel:UC…`."""
    native = r["id"].split(":", 2)[2] if r["id"].count(":") >= 2 else ""
    if r["kind"] not in ("user", "channel") or not native:
        return None
    return evidence.account({"platform": r["platform"], "account_id" if r["kind"] == "channel" else "handle": native})


def _registry(external_ids: str | None) -> dict[str, Any]:
    """The ids of a person that the matcher reads, whatever spelling of the key: `openalex_id`, `sec_cik`."""
    given: dict[str, Any] = {}
    for key, value in (loads(external_ids, {}) or {}).items():
        if (k := key.lower().removesuffix("_id").removeprefix("sec_")) in evidence.REGISTRY:  # two spellings of a key hide nothing of each other
            given[k] = value if given.get(k, value) == value else list(dict.fromkeys(v for x in (given[k], value) for v in (x if isinstance(x, list) else [x])))
    return given


def _place(conn: Connection, content_id: str | None) -> str | None:
    r = conn.execute("SELECT s.id, s.kind FROM contents c JOIN sources s ON s.id = c.source_id WHERE c.id = ?", (content_id,)).fetchone()
    return r["id"] if r and r["kind"] != "site" else content_id


def _around(conn: Connection, content_id: str, said: dict[str, Any]) -> tuple[frozenset[str], list[str]]:
    """The others that this text names and its show, and its topics."""
    others = conn.execute("SELECT DISTINCT k.key FROM mentions m JOIN mention_keys k ON k.mention_id = m.id AND k.key LIKE 'called %' WHERE m.content_id = ? LIMIT 200", (content_id,)).fetchall()
    me, place = evidence.beside_key(said.get("name", "")), _place(conn, content_id)
    topics = loads(conn.execute("SELECT extra_json FROM contents WHERE id = ?", (content_id,)).fetchone()[0], {}).get("topics") or []
    return frozenset({"with " + r[0].removeprefix("called ") for r in others} - {me} | ({"with " + place} if place and place != content_id else set())), [t for t in topics if isinstance(t, str)]


# --- mentions

def store_mentions(conn: Connection, content_id: str, people: Any, links: Iterable[str], run_id: int) -> None:
    """Keep the people whom a source states as data, and link those with proof. Part of the transaction of `add_content`."""
    if not has_reviews(conn):
        return
    if content_id.startswith("web:"):
        _index_page(conn, content_id, links)
    if not isinstance(people, list) or not people:
        return
    ids = list(dict.fromkeys(i for m in people if (i := _store_mention(conn, content_id, m, run_id))))
    if (later := getattr(conn, "later", None)) is not None:  # an agent has asked: `outside.match_later`
        later.extend((i, run_id) for i in ids)
        return
    known = _Known(conn)
    for i in ids:
        _match_one(known, i, run_id, ask=False)


def match_stored(conn: Connection, those: Iterable[tuple[int, int]]) -> None:
    """The mentions of texts that `store_mentions` has only stored, each with its run."""
    with transaction(conn):
        known = _Known(conn)
        for i, run_id in dict.fromkeys(those):
            if conn.execute("SELECT 1 FROM mentions WHERE id = ?", (i,)).fetchone():
                _match_one(known, i, run_id, ask=False)


def _index_page(conn: Connection, content_id: str, links: Iterable[str]) -> None:
    keys = {k for link in links if (a := evidence.account_in(link)) for k in evidence.keys(a._asdict(), None)}
    conn.executemany("INSERT OR IGNORE INTO page_accounts (key, content_id) VALUES (?, ?)", [(k, content_id) for k in sorted(keys)])


def _store_mention(conn: Connection, content_id: str, given: dict[str, Any], run_id: int) -> int | None:
    m = evidence.mention(**{k: v for k, v in given.items() if k != "content_id"})
    if forget.meant(conn, m):
        return None
    keys = evidence.keys(m, _place(conn, content_id))
    if not keys:
        return None
    subject, own = keys[0], evidence.account(m)
    for n in count(2):  # one text may name two accounts of one person: each is a mention of its own, and neither overwrites the other
        r = conn.execute("SELECT id, said_json FROM mentions WHERE content_id = ? AND subject = ?", (content_id, subject)).fetchone()
        there = evidence.account(loads(r["said_json"], {})) if r else None
        if not own or not there or evidence.same_account(own, there):
            break
        subject = f"{keys[0]} ({n})"
    said = _together(loads(r["said_json"], {}), m) if r else m
    if r:
        conn.execute("UPDATE mentions SET said_json = ? WHERE id = ?", (dumps(said), r["id"]))
    mid = r["id"] if r else int(conn.execute("INSERT INTO mentions (content_id, subject, role, said_json, run_id) VALUES (?, ?, ?, ?, ?)", (content_id, subject, m.get("role", "speaker"), dumps(said), run_id)).lastrowid or 0)
    called = [f"called {evidence.name_key(m['name'])}"] if m.get("name") else []
    conn.executemany("INSERT OR IGNORE INTO mention_keys (key, mention_id) VALUES (?, ?)", [(k, mid) for k in (*keys, *called)])
    return mid


def _match_one(known: _Known, mention_id: int, run_id: int, ask: bool, make: bool = False) -> dict[str, Any]:
    """`ask`: put also a question without a candidate into the review list; `make`: a new person gets a record."""
    conn = known.conn
    r = conn.execute("SELECT * FROM mentions WHERE id = ?", (mention_id,)).fetchone()
    s = _Subject(loads(r["said_json"], {}), _place(conn, r["content_id"]), r["content_id"])
    out: dict[str, Any] = {"mention_id": mention_id, "content_id": r["content_id"], "mention": s.said}
    if not s.said:  # its words are not for whoever asks (LCK-R1): `fsh agent cards` matches the people of a text before it reads
        return {**out, "status": "left_out"}
    beside, topics = _around(conn, r["content_id"], s.said)
    v = known.judge(s, beside, topics)
    if r["person_id"]:  # linked before: it stays, unless something speaks against it now
        pid = known.real(r["person_id"])
        if v.status != "review" or v.why not in (NEWER, AT_ODDS) and not any(c.id == pid and c.against for c in v.candidates):
            return {**out, "status": "linked", "person_id": pid, "proof": [r["proof"]]}
        return {**out, "status": "linked", "person_id": pid, "proof": [r["proof"]], "review_id": _ask(known, s, v, run_id)}
    if v.status == "linked" and v.person:
        proof = "; ".join(v.candidates[0].proof)
        _link(conn, mention_id, v.person, proof, run_id, _rests_on(known, s, v.person))
        return {**out, "status": "linked", "person_id": v.person, "proof": list(v.candidates[0].proof)}
    if v.status == "new" and make and not known.free(s):
        v = v._replace(status="review", why=TIED)
    if v.status == "new" and make:
        done = _create(known, _record_of(s.said), run_id)
        _link(conn, mention_id, done["id"], "a new person: no proof and no hints pointed to anybody", run_id)
        return {**out, "status": "linked", "person_id": done["id"], "created": True, **({"same_name": done["same_name"]} if done.get("same_name") else {})}
    if v.status == "review" and (v.candidates or ask):
        out["review_id"] = _ask(known, s, v, run_id)
        conn.execute("UPDATE mentions SET status = 'review' WHERE id = ?", (mention_id,))
    else:
        conn.execute("UPDATE mentions SET status = ? WHERE id = ?", ("no_person" if v.status == "no_person" else "open", mention_id))
    return {**out, "status": v.status, **({"why": v.why} if v.why else {}), **({"candidates": _shown(known, v, r["content_id"])} if v.candidates else {})}


def _shown(known: _Known, v: evidence.Verdict, content_id: str | None) -> list[dict[str, Any]]:
    return [evidence.shown(c, p) for c in v.candidates if (p := known.seen(c.id, content_id))]


def _link(conn: Connection, mention_id: int, pid: str, proof: str, run_id: int | None, answer: int | None = None) -> None:
    """`answer`: the question on whose answer it rests."""
    r = conn.execute("SELECT content_id, role, said_json FROM mentions WHERE id = ?", (mention_id,)).fetchone()
    conn.execute("UPDATE mentions SET status = 'linked', person_id = ?, proof = ? WHERE id = ?", (pid, proof, mention_id))
    _linked_by(conn, mention_id, answer)
    role, said = APPEARS_AS.get(r["role"], r["role"]), loads(r["said_json"], {})
    if said.get("name"):
        _index_name(conn, pid, said["name"])
    if r["role"] == "account" and said.get("seq"):
        role = "commenter"  # an account further down in a thread
    _appear(conn, pid, r["content_id"], None, role if role in ROLES else "mentioned", 1.0, "confirmed", proof, run_id)


def _appear(conn: Connection, pid: str, content_id: str | None, source_id: str | None, role: str, confidence: float, status: str, why: str | None, run_id: int | None) -> tuple[int, bool]:
    """The row of this appearance, and whether it is new. A confirmed one also names the owner of a source or the author of a content that have none."""
    r = conn.execute("SELECT id, match_status, evidence FROM person_appearances WHERE person_id = ? AND content_id IS ? AND source_id IS ? AND role = ?", (pid, content_id, source_id, role)).fetchone()
    if r:
        if _decided(why) and r["match_status"] == "confirmed" and r["evidence"] and not _decided(r["evidence"]):
            why = None  # it does not rest on the decision, so it stays when that is taken back
        conn.execute("UPDATE person_appearances SET match_confidence = ?, match_status = ?, evidence = COALESCE(?, evidence) WHERE id = ?", (confidence, status, why, r["id"]))
        aid = int(r["id"])
    else:
        aid = int(conn.execute("INSERT INTO person_appearances (person_id, content_id, source_id, role, match_confidence, match_status, evidence, run_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                               (pid, content_id, source_id, role, confidence, status, why, run_id)).lastrowid or 0)
    if status == "confirmed":
        conn.execute(f"UPDATE person_reviews AS r SET status = 'settled' WHERE kind = 'appearance' AND subject = ? AND {UNSETTLED}", (str(aid),))
        if role == "owner" and source_id:
            conn.execute("UPDATE sources SET person_id = ? WHERE id = ? AND person_id IS NULL", (pid, source_id))
        if role in ("owner", "author") and content_id:
            conn.execute("UPDATE contents SET person_id = ? WHERE id = ? AND person_id IS NULL", (pid, content_id))
    return aid, r is None


def match(conn: Connection, run_id: int, content_id: str | None = None, given: list[dict[str, Any]] | None = None, make: bool = False) -> list[dict[str, Any]]:
    """Match the mentions of one content again, or those that the agent has read out of a text (contract C5)."""
    _must_have_reviews(conn)
    with transaction(conn):
        ids = []
        for i, m in enumerate(given or []):
            if not isinstance(m, dict) or set(m) - set(evidence.FIELDS):
                raise CliError("VALIDATION_ERROR", f"mention {i} has unknown fields", details=[{"path": f"/{i}", "problem": f"a mention has only {', '.join(evidence.FIELDS)}"}])
            if isinstance(m.get("handle"), str) and (own := _account_as(m.get("platform"), m["handle"])) and own != evidence.account({"platform": m.get("platform"), "handle": m["handle"]}):
                m = {**m, "platform": own.platform, "handle": own.handle, "account_id": m.get("account_id") or own.account_id}  # the handle was written as an address or a number (PPL-R11)
            if m.get("role") not in evidence.ROLES:
                raise CliError("VALIDATION_ERROR", f"mention {i} has no role", details=[{"path": f"/{i}/role", "problem": f"must be one of {', '.join(evidence.ROLES)}"}])
            _must_be(conn, "contents", m.get("content_id"))
            forget.refuse_mention(conn, m)
            if (mid := _store_mention(conn, m["content_id"], m, run_id)) is None:
                raise CliError("VALIDATION_ERROR", f"mention {i} names nobody", details=[{"path": f"/{i}", "problem": "give a name, an account or an id"}])
            ids.append(mid)
        if content_id:
            _must_be(conn, "contents", content_id)
            ids += [r[0] for r in conn.execute("SELECT id FROM mentions WHERE content_id = ? ORDER BY id", (content_id,))]
        known, out = _Known(conn), []
        for i in dict.fromkeys(ids):
            out.append(_match_one(known, i, run_id, ask=True, make=make))
            if out[-1]["status"] == "linked":
                known.forget(out[-1]["person_id"])  # it knows more now
        runs.renew(conn, run_id)
    return out


def _must_be(conn: Connection, table: str, value: Any) -> None:
    if not value or conn.execute(f"SELECT 1 FROM {table} WHERE id = ?", (value,)).fetchone() is None:
        raise CliError("NOT_FOUND", f"{table[:-1]} {value} not found")


# --- the review list

def _asked_before(conn: Connection, s: _Subject) -> Row | None:
    """The question about this subject, when there is one."""
    rows = conn.execute(f"SELECT DISTINCT r.* FROM person_review_keys k JOIN person_reviews r ON r.id = k.review_id WHERE k.key {AMONG} AND r.kind = 'mention' ORDER BY r.id", (dumps(s.keys),)).fetchall()
    return next((r for r in rows if evidence.same_subject(s.said, s.place, loads(r["said_json"], {}), r["source"])), None)


def _ask(known: _Known, s: _Subject, v: evidence.Verdict, run_id: int | None) -> int:
    """One question for each subject; a new text of the same account changes only what is shown."""
    conn, keys, r = known.conn, s.keys, _asked_before(known.conn, s)
    points = max([c.points + 1000 * bool(c.proof) for c in v.candidates], default=0)
    if r:
        rid, then = int(r["id"]), loads(r["said_json"], {})
        said = {**_together(then, s.said), **({"name": then["name"]} if then.get("name") else {})}  # an answer about this name also covers the texts that say nothing else (PPL-R4)
        conn.execute(f"UPDATE person_reviews SET said_json = ?, candidates_json = ?, why = ?, points = ?, status = {ASKED} WHERE id = ?",
                     (dumps(said), dumps(_shown(known, v, s.content_id)), v.why, points, rid))
    else:  # an account that has changed its handle leaves the old one to somebody else: then the subject is taken
        subject = next(x for n in count(1) if conn.execute("SELECT 1 FROM person_reviews WHERE kind = 'mention' AND subject = ?", (x := f"{keys[0]} ({n})" if n > 1 else keys[0],)).fetchone() is None)
        rid = int(conn.execute("INSERT INTO person_reviews (kind, subject, source, said_json, candidates_json, why, points, run_id) VALUES ('mention', ?, ?, ?, ?, ?, ?, ?)",
                               (subject, s.place, dumps(s.said), dumps(_shown(known, v, s.content_id)), v.why, points, run_id)).lastrowid or 0)
    conn.executemany("INSERT OR IGNORE INTO person_review_keys (key, review_id) VALUES (?, ?)", [(k, rid) for k in keys])
    return rid


def _question(conn: Connection, kind: str, row_id: int) -> int | None:
    r = conn.execute("SELECT id FROM person_reviews WHERE kind = ? AND subject = ?", (kind, str(row_id))).fetchone()
    return int(r["id"]) if r else None


def _own_words(s: _Subject) -> str:
    return str(s.said.get("name") or s.said.get("handle") or s.said.get("account_id"))


def _propose(known: _Known, s: _Subject, pid: str, run_id: int | None) -> int:
    """The question whether this account or id is this person's, although nothing in the data says so yet. One that a text has asked stays as it is and only gets
    the name to it: the owner reads the same words, whatever was claimed (DSH-R11)."""
    _refuse(known, s, pid)
    if (r := _asked_before(known.conn, s)) and r["status"] != "settled" and r["why"] != PROPOSED:
        there = [c for c in loads(r["candidates_json"], []) if _speaks(c)]
        if known.real(pid) not in {known.real(c["who"]) for c in there}:
            there += _shown(known, evidence.Verdict("review", None, (evidence.Candidate(known.real(pid), (), (), ()),)), s.content_id)
        known.conn.execute(f"UPDATE person_reviews SET candidates_json = ?, status = {ASKED} WHERE id = ?", (dumps(there), r["id"]))
        known.conn.executemany("INSERT OR IGNORE INTO person_review_keys (key, review_id) VALUES (?, ?)", [(k, r["id"]) for k in s.keys])
        return int(r["id"])
    v = evidence.judge(s.said, known.near(s, frozenset()), refused=known.refused(s))
    if not any(c.id == known.real(pid) for c in v.candidates):
        v = v._replace(candidates=(*v.candidates, evidence.Candidate(known.real(pid), (), (), ())))
    return _ask(known, s, v._replace(why=PROPOSED), run_id)


def _ask_row(conn: Connection, kind: str, row_id: int, s: _Subject, why: str, points: int, run_id: int | None) -> int:
    """The question about one appearance or one link that somebody has proposed."""
    known, theirs = _Known(conn), conn.execute("SELECT person_id FROM person_links WHERE id = ?", (row_id,)).fetchone() if kind == "link" else None
    them, own = known.person(theirs[0]) if theirs else None, evidence.account(s.said)
    counted = bool(them) and any(evidence.same_account(own, a) for a in them.accounts)  # type: ignore[union-attr]
    r = conn.execute("SELECT id FROM person_reviews WHERE kind = ? AND subject = ?", (kind, str(row_id))).fetchone()
    if r:
        rid = int(r["id"])
        conn.execute(f"UPDATE person_reviews SET said_json = ?, source = ?, why = ?, points = ?, status = {ASKED} WHERE id = ?", (dumps(s.said), s.place, why, points, rid))
    else:
        rid = int(conn.execute("INSERT INTO person_reviews (kind, subject, source, said_json, why, points, run_id) VALUES (?, ?, ?, ?, ?, ?, ?)", (kind, str(row_id), s.place, dumps(s.said), why, points, run_id)).lastrowid or 0)
    conn.executemany("INSERT OR IGNORE INTO person_review_keys (key, review_id) VALUES (?, ?)", [(k, rid) for k in (*s.keys, *([COUNTED] if counted else []))])
    return rid


GONE = ("(r.kind = 'appearance' AND NOT EXISTS (SELECT 1 FROM person_appearances a WHERE a.id = CAST(r.subject AS INTEGER) AND a.match_status <> 'rejected')"
        " OR r.kind = 'link' AND NOT EXISTS (SELECT 1 FROM person_links l WHERE l.id = CAST(r.subject AS INTEGER) AND l.match_status <> 'rejected'))")


def _speaks(candidate: Mapping[str, Any]) -> bool:
    """Whether anything but the word of an agent says something about them."""
    return bool(candidate["speaks_for"] or candidate["speaks_against"])


def _asked_about(conn: Connection, status: str) -> dict[str, set[int]]:
    """For each person the questions in this state that may mean them: those that name them as a candidate, and those about an appearance or a link of theirs. A
    candidate for whom only an agent speaks counts when the question is settled, not before: else the number beside a name tells what was proposed (DSH-R11). Of a
    settled one also whom the decision names."""
    if not has_reviews(conn):
        return {}
    only = "" if status == "settled" else " <> 'rejected'"
    spoken = "" if status == "settled" else " AND json_array_length(c.value, '$.speaks_for') + json_array_length(c.value, '$.speaks_against') > 0"  # as `_speaks`
    parts = [f"SELECT r.id, json_extract(c.value, '$.who') AS who FROM person_reviews r, json_each(r.candidates_json) c WHERE r.status = :s AND r.kind = 'mention'{spoken}",
             *(f"SELECT r.id, x.person_id FROM person_reviews r JOIN {table} x ON x.id = CAST(r.subject AS INTEGER) WHERE r.status = :s AND r.kind = '{kind}'{f' AND x.match_status{only}' if only else ''}"
               for kind, table in (("appearance", "person_appearances"), ("link", "person_links"))),
             *(["SELECT d.review_id, d.person_id FROM person_decisions d JOIN person_reviews r ON r.id = d.review_id WHERE r.status = :s AND d.person_id IS NOT NULL AND d.removed_at IS NULL"] if status == "settled" else [])]
    rows = conn.execute(" UNION ".join(parts), {"s": status}).fetchall()
    now = support.leads(conn, "persons", {r["who"] for r in rows})
    out: dict[str, set[int]] = {}
    for r in rows:
        out.setdefault(now[r["who"]], set()).add(r["id"])
    return out


def review_list(conn: Connection, status: str = "open", limit: int = 20, after: int = 0, person: str | None = None, by_owner: bool = False, blind: bool = False) -> dict[str, Any]:
    """The questions, best hints first. The number of a question stays the same until it is settled and after that. `owner`: they wait for the owner, with
    what an agent has proposed among the `decisions`. `person`: only those that may mean this person, and `waiting` counts these alone. `by_owner`: of the
    settled ones those that the owner has answered, the last answer first. `blind`: those that wait for the owner as `for_owner` gives them, each with its
    `mark` and, apart from it, the `proposal`."""
    _must_have_reviews(conn)
    only, args = "" if status == "settled" else f" AND NOT {GONE}", [status]
    if person is not None:
        pid = resolve_id(conn, person)
        if conn.execute("SELECT 1 FROM persons WHERE id = ?", (pid,)).fetchone() is None:
            raise CliError("NOT_FOUND", f"person {person} not found")
        theirs = {s: _asked_about(conn, s).get(pid, set()) for s in dict.fromkeys(("open", "owner", status))}
        only, args = f"{only} AND r.id {AMONG}", [status, dumps(sorted(theirs[status]))]
    order = "r.points DESC, r.id"
    if by_owner:
        last = "(SELECT MAX(d.id) FROM person_decisions d WHERE d.review_id = r.id AND d.by = 'owner' AND d.answer <> 'owner' AND d.removed_at IS NULL)"
        only, order = f"{only} AND {last} IS NOT NULL", f"{last} DESC"
    waiting = {s: len(theirs[s]) if person is not None else conn.execute(f"SELECT COUNT(*) FROM person_reviews r WHERE r.status = ? AND NOT {GONE}", (s,)).fetchone()[0] for s in ("open", "owner")}
    if blind:
        reviews = [_with_mark(conn, r) for r in _in_their_order(conn, only.removeprefix(" AND "), args[1:])[after:after + limit]]
    else:
        reviews = [_review(conn, r) for r in conn.execute(f"SELECT r.* FROM person_reviews r WHERE r.status = ?{only} ORDER BY {order} LIMIT ? OFFSET ?", (*args, limit, after))]
    return {"type": "person", "status": status, "waiting": waiting, "reviews": reviews}


def _with_mark(conn: Connection, r: Row) -> dict[str, Any]:
    """A question as `for_owner` gives it, with its mark. Beside it stand the points of those whom it names as candidates of a text, and what an agent has
    proposed. The points of a question about a row are left out: with them one sees whether an agent said yes or no."""
    q = _for_owner(conn, r)
    points = {c["who"]: c["points"] for c in _as_they_are_now(conn, loads(r["candidates_json"], []))} if r["kind"] == "mention" else {}
    return {**q, "candidates": [{**c, **({"points": points[c["who"]]} if c["who"] in points else {})} for c in q["candidates"]], "mark": mark(q), "proposal": proposal(conn, r["id"])}


def mark(question: Mapping[str, Any]) -> str:
    """What tells a question from the same one with anything else in it (contract C15): worked out from what `for_owner` gives this caller, so it says nothing
    about words that they may not read."""
    return sha256(json.dumps(question, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:12]


def _review(conn: Connection, r: Row) -> dict[str, Any]:
    out: dict[str, Any] = {"id": r["id"], "about": r["kind"], "status": r["status"], "points": r["points"], "mention": loads(r["said_json"], {}), "candidates": _as_they_are_now(conn, loads(r["candidates_json"], []))}
    if r["why"]:
        out["why"] = r["why"]
    keys, row = (dumps(evidence.keys(out["mention"], r["source"])),), _row_of(conn, r)
    texts = f"FROM mention_keys k JOIN mentions m ON m.id = k.mention_id JOIN contents c ON c.id = m.content_id WHERE k.key {AMONG}"
    if r["kind"] == "mention":
        out["texts"] = conn.execute(f"SELECT COUNT(DISTINCT m.id) {texts}", keys).fetchone()[0]
        out["examples"] = [{**dict(x), "text": text_around(conn, x["content_id"], out["mention"])} for x in conn.execute(f"SELECT c.id AS content_id, c.title, c.url {texts} GROUP BY c.id, c.title, c.url ORDER BY MAX(m.id) DESC LIMIT 3", keys)]
    else:
        out[r["kind"]] = row
        if row and not out["candidates"]:
            out["candidates"] = [{"who": row["person_id"], "points": r["points"], "speaks_for": [row["evidence"]] if row["evidence"] else [], "speaks_against": [], "known": {"names": [row["name"]]}}]
        if row and row.get("content_id"):
            out["text"] = text_around(conn, row["content_id"], out["mention"] or {"name": row["name"]})
    out["cards"] = _cards(conn, r, row)
    if held := [_decision(d) for d in conn.execute("SELECT * FROM person_decisions WHERE review_id = ? AND removed_at IS NULL ORDER BY id", (r["id"],))]:
        out["decisions"] = held
    return out


def _cards(conn: Connection, r: Row, row: Mapping[str, Any] | None) -> int:
    """How many cards cite a text of this question."""
    quotes = "card_backing" if has(conn, "card_backing") else "card_citations"
    own = ((row or {}).get("content_id"), (row or {}).get("source_id"))
    return conn.execute(f"SELECT COUNT(DISTINCT q.card_id) FROM {quotes} q WHERE q.content_id IN (SELECT m.content_id FROM mention_keys k JOIN mentions m ON m.id = k.mention_id WHERE k.key {AMONG} "
                        "UNION SELECT ? UNION SELECT id FROM contents WHERE source_id = ?)", (dumps(evidence.keys(loads(r["said_json"], {}), r["source"])), *own)).fetchone()[0]


def name_of(conn: Connection, person_id: str) -> str:
    r = conn.execute("SELECT canonical_name FROM persons WHERE id = ?", (person_id,)).fetchone()
    return r[0] if r else person_id


def for_owner(conn: Connection, skip: Iterable[int] = (), limit: int = 1) -> dict[str, Any]:
    """What waits for the owner, how many and the first of them, in their order: what they left open before comes last, then what most cards rest on, then mention, appearance, link."""
    _must_have_proposals(conn)
    rows = _in_their_order(conn, f"r.id NOT {AMONG} AND NOT {GONE}", [dumps(sorted(skip))])
    return {"waiting": len(rows), "reviews": [_for_owner(conn, r) for r in rows[:limit]]}


def _in_their_order(conn: Connection, only: str, args: Iterable[Any]) -> list[Row]:
    """The questions that wait for the owner. Nothing of an agent counts for their order."""
    _must_have_proposals(conn)
    rows = conn.execute(f"SELECT r.*, EXISTS (SELECT 1 FROM person_decisions d WHERE d.review_id = r.id AND d.by = 'owner' AND d.answer = 'owner' AND d.removed_at IS NULL) AS left_open "
                        f"FROM person_reviews r WHERE r.status = 'owner' AND {only}", list(args)).fetchall()
    return sorted(rows, key=lambda r: (r["left_open"], -_cards(conn, r, _row_of(conn, r)), ("mention", "appearance", "link").index(r["kind"]), r["id"]))


def _for_owner(conn: Connection, r: Row) -> dict[str, Any]:
    """A question as the owner sees it before they have answered: without a word of an agent, and without a sign of whom it means. What an agent claims also stands
    in the reason of the question, in the evidence of the row, and in a candidate for whom nothing else speaks."""
    q = _review(conn, r)
    row = q.get(r["kind"]) if r["kind"] != "mention" else None
    kept = {k: q[k] for k in ("id", "about", "mention", "cards", "texts", "examples", "text") if k in q}
    if r["kind"] == "mention" and q.get("why") != PROPOSED and q.get("why"):
        kept["why"] = q["why"]
    if row:
        kept[r["kind"]] = {k: v for k, v in row.items() if k not in ("evidence", "match_status")}
        return {**kept, "candidates": [{"who": row["person_id"], "known": {"names": [row["name"]]}}]}
    return {**kept, "candidates": [{k: v for k, v in c.items() if k != "points"} for c in q["candidates"] if _speaks(c)]}


def asked_as(conn: Connection, review_id: int) -> dict[str, Any] | None:
    """A question without any answer, whatever has become of it since: how a session is asked it once more (`fsh/core/mistakes.py`). None: nothing asks it any more."""
    r = conn.execute("SELECT r.* FROM person_reviews r WHERE r.id = ?", (review_id,)).fetchone()
    return _for_owner(conn, r) if r and (r["kind"] == "mention" or _row_of(conn, r)) else None


def question(conn: Connection, review_id: int) -> dict[str, Any] | None:
    """An open question for a session that answers it: what the user would see, so no agent reads what another one has claimed. None: it is not open any more."""
    r = conn.execute(f"SELECT r.* FROM person_reviews r WHERE r.id = ? AND r.status = 'open' AND NOT {GONE}", (review_id,)).fetchone()
    return _for_owner(conn, r) if r else None


def proposal(conn: Connection, review_id: int) -> dict[str, Any] | None:
    """What an agent has answered to a question that waits for the owner. Only for after the owner's answer. One that was drawn for the sample of the week has the same
    form, else it would say that the answer was `new` (SMP-R2)."""
    drawn = " OR id IN (SELECT decision_id FROM sample_questions)" if has(conn, "sample_questions") else ""
    d = conn.execute(f"SELECT * FROM person_decisions WHERE review_id = ? AND (proposed IS NOT NULL{drawn}) AND removed_at IS NULL ORDER BY id DESC", (review_id,)).fetchone()
    return {"answer": (d["proposed"] or d["answer"]).replace("_", "-"), "person_id": d["person_id"] and d["proposed"] and resolve_id(conn, d["person_id"]), "ground": d["ground"], "reason": d["reason"], "quote": d["quote"]} if d else None


def owner_seconds(conn: Connection, since: str) -> int:
    """How long questions stood before the owner."""
    return int(conn.execute("SELECT COALESCE(SUM(seconds), 0) FROM person_decisions WHERE by = 'owner' AND created_at >= ?", (since,)).fetchone()[0]) if has_proposals(conn) else 0


def _decision(d: Row) -> dict[str, Any]:
    """Without the two columns of migration 017 when they say nothing, or are not there yet."""
    more = {k: d[k] for k in ("proposed", "ground") if k in d.keys() and d[k]}
    return {**{k: d[k] for k in ("answer", "person_id", "reason", "quote", "by", "created_at")}, **more}


AROUND, MOST_OTHERS = 300, 8  # characters; people


def text_around(conn: Connection, content_id: str, said: Mapping[str, Any]) -> dict[str, Any]:
    """What a text says around a name: its title, up to 300 characters around the name, its topics, and the others whom it names. What it does not have is left out."""
    c = conn.execute("SELECT title, description, extra_json FROM contents WHERE id = ?", (content_id,)).fetchone()
    whole = " ".join(r[0] for r in conn.execute("SELECT text FROM content_segments WHERE content_id = ? ORDER BY seq", (content_id,)))
    topics = [t for t in loads(c["extra_json"], {}).get("topics") or [] if isinstance(t, str)]
    place, others = _place(conn, content_id), []
    for m in conn.execute("SELECT said_json FROM mentions WHERE content_id = ? ORDER BY id", (content_id,)):
        other = loads(m[0], {})
        if not evidence.same_subject(dict(said), place, other, place) and (name := other.get("name") or other.get("handle")) and name != said.get("name"):
            others.append(str(name))
    out = {"title": c["title"], "around": around(whole, said) or around(c["description"] or "", said), "topics": topics[:12], "others": list(dict.fromkeys(others))[:MOST_OTHERS]}
    return {k: v for k, v in out.items() if v}


def around(text: str, said: Mapping[str, Any]) -> str | None:
    """Up to 300 characters of the text around the name, else around the handle; None when neither stands there."""
    flat = " ".join(unicodedata.normalize("NFC", text).split())
    name, handle = (" ".join(unicodedata.normalize("NFC", str(said.get(k) or "")).split()) for k in ("name", "handle"))
    for words in dict.fromkeys(filter(None, (name, re.sub(r"^([^,]+), ([^,]+)$", r"\2 \1", name), handle, handle.lstrip("@")))):
        edge = [r"(?<!\w)" if unicodedata.category(words[0]) != "Lo" else "", r"(?!\w)" if unicodedata.category(words[-1]) != "Lo" else ""]  # a script without spaces has no word ends
        if hit := re.search(edge[0] + re.escape(words) + edge[1], flat, re.IGNORECASE):
            start = max(0, min(hit.start() - max(0, AROUND - len(words)) // 2, len(flat) - AROUND))
            end = min(len(flat), start + AROUND)
            if start and (cut := flat.find(" ", start - 1, hit.start())) >= 0:  # whole words, where there are any
                start = cut + 1
            if end < len(flat) and (cut := flat.rfind(" ", hit.end(), end + 1)) >= 0:
                end = cut
            return flat[start:end]
    return None


def _as_they_are_now(conn: Connection, candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Candidates as they were shown; somebody who was merged since is named by the person they are now, and nobody twice."""
    out: dict[str, dict[str, Any]] = {}
    for c in candidates:
        now = resolve_id(conn, c["who"])
        out.setdefault(now, c if now == c["who"] else {**c, "who": now, "was": c["who"]})
    return list(out.values())


def _row_of(conn: Connection, r: Row | Mapping[str, Any]) -> dict[str, Any] | None:
    if r["kind"] == "mention":
        return None
    sql = {"appearance": "SELECT x.id, x.person_id, p.canonical_name AS name, x.content_id, x.source_id, x.role, x.match_status, x.evidence, c.title, c.url FROM person_appearances x LEFT JOIN contents c ON c.id = x.content_id",
           "link": "SELECT x.id, x.person_id, p.canonical_name AS name, x.url, x.kind, x.platform, x.handle, x.match_status, x.evidence FROM person_links x"}[r["kind"]]
    row = conn.execute(f"{sql} JOIN persons p ON p.id = x.person_id WHERE x.id = ?", (int(r["subject"]),)).fetchone()
    return dict(row) if row else None


# --- decisions

def decide(conn: Connection, review_id: int, answer: str, reason: str, quote: str = "", *, person: str | None = None, record: dict[str, Any] | None = None, within: str | None = None,
           ground: str | None = None, by: str = "agent", run_id: int | None = None, seconds: int | None = None, shown: dict[str, Any] | None = None,
           made_by: versions.Follows | None = None, proposes: bool = False) -> dict[str, Any]:
    """Answer one question. An agent's answer is a proposal, but for what `evidence.ALONE` names (PPL-R4 to PPL-R6). The same answer again gives the same reply;
    another one is a `CONFLICT`, unless the owner types it (PPL-R2). `seconds`: how long the question stood before the owner; `shown`: what they saw of it, which
    must be as it is now. `made_by`: the instructions of the session that answers; they are asked in the same step whether they still may (SKL-R9). `proposes`: the session began while their version was frozen,
    so each of its answers waits for the owner, `new`, too."""
    _must_have_reviews(conn)
    with transaction(conn):
        version, last = made_by.version if proposes and made_by else versions.may_store(conn, made_by, run_id or 0), conn.execute("SELECT COALESCE(MAX(id), 0) FROM person_decisions").fetchone()[0]
        if shown is not None:
            r = conn.execute(f"SELECT r.* FROM person_reviews r WHERE r.id = ? AND r.status = 'owner' AND NOT {GONE}", (review_id,)).fetchone()
            if r is None or _for_owner(conn, r) != shown:
                raise CliError("CONFLICT", f"review {review_id} has changed since it was shown", "look at it again")
        out = _decide(conn, review_id, answer, reason, quote, person=person, record=record, within=within, ground=ground, by=by, run_id=run_id, seconds=seconds, proposes=proposes)
        if has_versions(conn):
            conn.execute("UPDATE person_decisions SET skill_version = ? WHERE id > ? AND review_id = ?", (version, last, review_id))
        if run_id is not None:
            runs.renew(conn, run_id)
    return out


class Answer(NamedTuple):
    """What the owner has answered on the page of the dashboard (contract C15)."""

    review_id: int
    mark: str  # of the question as they saw it
    answer: str
    person: str | None = None
    seconds: int | None = None  # None: they had seen the answer of the agent before


def as_it_was(conn: Connection, a: Answer) -> dict[str, Any]:
    """The question of an answer, when it still waits and reads as the owner saw it (DSH-R9), and the answer can be given to it. Else a `CONFLICT` that says why."""
    _must_have_proposals(conn)
    r = conn.execute(f"SELECT r.* FROM person_reviews r WHERE r.id = ? AND r.status = 'owner' AND NOT {GONE}", (a.review_id,)).fetchone()
    if r is None:
        raise CliError("CONFLICT", "no such question waits for you")
    q = _for_owner(conn, r)
    if mark(q) != a.mark:
        raise CliError("CONFLICT", "the question has changed since you saw it")
    if a.person:
        if (them := _Known(conn).person(a.person)) is None:
            raise CliError("CONFLICT", "there is no such person any more")
        if a.answer == "not-same" and them.id not in [c["who"] for c in q["candidates"]]:
            raise CliError("CONFLICT", "the question does not name this person")
    return q


def decide_all(conn: Connection, answers: Iterable[Answer], reason: str, run_id: int) -> dict[str, Any]:
    """The owner's answers in one step. First every question is compared with what they saw, because the first answer often changes or settles a second question;
    then each is stored, whole or not at all. An answer that says the opposite of an earlier one of this list is not stored, and one that says the same again
    about a question that is settled by now is no failure."""
    done: list[int] = []
    failed: list[dict[str, Any]] = []
    took: dict[int, int] = {}  # decision: its question
    with transaction(conn):
        there = []
        for a in answers:
            try:
                as_it_was(conn, a)
                there.append(a)
            except CliError as e:
                failed.append({"id": a.review_id, "code": e.code, "message": e.message})
        for a in there:
            try:
                with savepoint(conn, "answer"):
                    if out := _after_the_others(conn, a, reason, run_id, took):
                        took[out["decision_id"]] = a.review_id
                done.append(a.review_id)
            except CliError as e:
                failed.append({"id": a.review_id, "code": e.code, "message": e.message})
        runs.renew(conn, run_id)
    return {"answered": len(done), "failed": failed}


def _after_the_others(conn: Connection, a: Answer, reason: str, run_id: int, took: Mapping[int, int]) -> dict[str, Any] | None:
    """Stores one answer of a list. `took`: the decisions of this list so far. None: they have settled this question, too, and as this answer says."""
    r = conn.execute("SELECT * FROM person_reviews WHERE id = ?", (a.review_id,)).fetchone()
    known, made = _Known(conn), None
    pid = known.real(a.person) if a.person else None
    row = _row_of(conn, r)
    if r["kind"] == "mention" or row:
        for d in known.decisions(_subject_of(conn, r, row)):
            if d["id"] not in took:
                continue
            them, one = known.real(d["person_id"]) if d["person_id"] else None, d["answer"] in ("same", "new")
            if (a.answer == "same" and (them != pid if one else d["answer"] == "no_person" or them == pid) or a.answer == "new" and d["answer"] in ("same", "no_person")
                    or a.answer == "not-same" and one and them == pid or a.answer == "no-person" and one):
                raise CliError("CONFLICT", f"it says something else than your answer to question {took[d['id']]}")
            made = them if d["answer"] == "new" else made
    if conn.execute(f"SELECT 1 FROM person_reviews r WHERE r.id = ? AND r.status = 'owner' AND NOT {GONE}", (a.review_id,)).fetchone() is None:
        return None
    return _decide(conn, a.review_id, a.answer, reason, person=a.person, by="owner", run_id=run_id, seconds=a.seconds, made=made)


def _decide(conn: Connection, review_id: int, answer: str, reason: str, quote: str = "", *, person: str | None = None, record: dict[str, Any] | None = None, within: str | None = None,
            ground: str | None = None, by: str = "agent", run_id: int | None = None, seconds: int | None = None, made: str | None = None, proposes: bool = False) -> dict[str, Any]:
    """Every answer to a question goes through here, whichever command it came with. `made`: the record of this very person, when the owner has just said `new` to
    another question about them."""
    _must_have_proposals(conn)
    if answer not in ANSWERS:
        raise CliError("USAGE", f"the answer must be one of {', '.join(ANSWERS)}")
    r = conn.execute("SELECT * FROM person_reviews WHERE id = ?", (review_id,)).fetchone()
    if r is None:
        raise CliError("NOT_FOUND", f"review {review_id} not found", "see `fsh review list --type person`")
    if not reason.strip() or not quote.strip() and answer not in ("owner", "reopen") and by != "owner":
        raise CliError("VALIDATION_ERROR", "a decision needs a reason and a quote", details=[{"path": "/reason" if not reason.strip() else "/quote", "problem": "missing"}])
    if ground is None and by != "owner" and answer in evidence.GROUNDS or ground is not None and ground not in evidence.GROUNDS.get(answer, ()):
        allowed = ", ".join(evidence.GROUNDS.get(answer, ())) or "nothing: leave it out"
        raise CliError("VALIDATION_ERROR", f"`{answer}` needs a ground: {allowed}", "`skills/fsh-people/session/review.md` says what each one means", details=[{"path": "/ground", "problem": f"must be {allowed}"}])
    if (answer in ("same", "not-same")) != bool(person):
        raise CliError("USAGE", "`same` and `not-same` name a person, the other answers do not")
    if answer == "reopen" and by != "owner":
        raise CliError("USAGE", "only the user takes a decision back, in a terminal", f"ask the user to type `fsh review decide {review_id} --as reopen --reason …`")
    if answer == "not-same" and by != "owner" and r["kind"] == "mention":
        raise CliError("USAGE", "`not-same` is an answer to a question about one appearance or one link", "about a mention say whom it means (`same`), that it is somebody `new` or `no-person`, or leave it to the `owner`")
    known, stored = _Known(conn), answer.replace("-", "_")
    if person and known.person(person) is None:
        raise CliError("CONFLICT", f"person {person} is not there any more", "see `fsh review list --type person` again")
    pid = known.real(person) if person else None
    held = conn.execute("SELECT * FROM person_decisions WHERE review_id = ? AND removed_at IS NULL ORDER BY id", (review_id,)).fetchall()
    if (seconds is None or answer != "owner") and (said_before := _said_before(known, r, held, stored, pid, by)):  # left open once more: the time counts
        return _reply(conn, said_before)
    row = _row_of(conn, r)
    if r["kind"] != "mention" and row is None:
        raise CliError("CONFLICT", f"the {r['kind']} of review {review_id} is not there any more", "see `fsh review list --type person` again")
    if answer == "not-same" and row and known.real(row["person_id"]) != pid:
        raise CliError("USAGE", f"review {review_id} asks about {known.real(row['person_id'])}", "`not-same` names the person of the appearance or of the link")
    s = _subject_of(conn, r, row)
    if record and answer == "new":
        forget.refuse_person(conn, _checked(record))  # whatever way a record comes, nobody who was forgotten comes back with it (FGT-R1)
    if by != "owner":
        if r["status"] != "open":
            raise CliError("CONFLICT", f"review {review_id} {'waits for the owner' if r['status'] == 'owner' else 'is settled'}", f"`fsh review list --type person --status {r['status']}` shows it")
        if pid and answer == "same" and pid in known.refused(s):
            raise CliError("CONFLICT", f"{pid} is decided to be not the same person", "only the user takes that back, in a terminal")
        _must_quote(conn, r, quote, within)
        if answer == "owner" or proposes or not (answer in evidence.ALONE and r["kind"] == "mention" and known.free(s)):
            return _wait(conn, review_id, answer, pid, reason, quote, ground, run_id)
        if record and (ties := known.tied_to(_facts(_checked(record)))):  # the question is free, and yet the record names more than it does (PPL-R11)
            raise CliError("CONFLICT", f"the record names an account, a page or an id that is tied to {', '.join(f'{i} ({name_of(conn, i)})' for i in ties)}, and only the user makes a second record for them",
                           "answer without `--record`, or leave the question to the user with `--as owner`")
    waiting: list[int] = []
    if by == "owner":
        if answer == "new" and (made := made or next((d["person_id"] for d in reversed(held) if d["answer"] == "new" and known.person(d["person_id"])), None)):
            if record:
                raise CliError("CONFLICT", f"the record is there already: {known.real(made)}", "answer without `--record`; `fsh person upsert --update` completes the record")
            pid = known.real(made)  # an agent has made it (PPL-R7)
        # The owner's word replaces what stands against it; of whom it was said that it is not them, that stays until the question is opened again.
        undo = {d["id"]: d for d in held if answer == "reopen" or answer != "owner" and d["answer"] != "not_same"}
        if answer == "not-same":  # nor does it take back that somebody else is the one
            undo = {i: d for i, d in undo.items() if d["answer"] == "owner" or d["person_id"] and known.real(d["person_id"]) == pid}
        if person:
            undo |= {d["id"]: d for d in known.decisions(s) if d["person_id"] and known.real(d["person_id"]) == pid and (d["answer"] == "not_same") != (stored == "not_same")}
        conn.execute(f"UPDATE person_decisions SET removed_at = ? WHERE id {AMONG}", (utc_now(), dumps(sorted(undo))))
        for _, d in sorted(undo.items()):
            if d["person_id"] and d["answer"] != "owner" and (answer not in ("same", "new") or known.real(d["person_id"]) != pid or d["answer"] == "not_same"):
                waiting += _take_back(conn, d, review_id, run_id)
        known = _Known(conn)
    if answer == "reopen":
        conn.execute("UPDATE person_reviews SET status = 'open' WHERE id = ?", (review_id,))
        _judge_again(conn, s, run_id, waiting)
        if r["kind"] == "mention" and (texts := _mentions_of(conn, s)) and all(m["person_id"] for m in texts):  # what the data prove has linked itself again
            conn.execute("UPDATE person_reviews SET status = 'settled' WHERE id = ?", (review_id,))
        return {"review_id": review_id, "answer": "reopen", "by": by, "status": conn.execute("SELECT status FROM person_reviews WHERE id = ?", (review_id,)).fetchone()[0]}
    made_now = answer == "new" and pid is None
    if made_now:
        pid = _create(known, _checked(record) if record else _record_of(s.said), run_id)["id"]
    did = _keep(conn, review_id, stored, pid, reason, quote, by, run_id, ground, seconds)
    if r["said_json"] == "{}":  # an old row: from now on the decision holds for its account, or for the name in its source
        conn.execute("UPDATE person_reviews SET said_json = ?, source = ? WHERE id = ?", (dumps(s.said), s.place, review_id))
        conn.executemany("INSERT OR IGNORE INTO person_review_keys (key, review_id) VALUES (?, ?)", [(k, review_id) for k in s.keys])
    conn.execute("UPDATE person_reviews SET status = ? WHERE id = ?", ("owner" if answer == "owner" else "settled", review_id))
    if answer in ("same", "new") and pid:
        if not any(d["answer"] in ("same", "new") and known.real(d["person_id"]) == pid for d in held):
            _mark(conn, review_id, s, pid, made_now)
        _is(conn, s, pid, r, row, f"{DECIDED}{by}: {reason.strip()}", run_id, waiting)
        if any(d["removed_at"] is None and d["answer"] in ("same", "new") for d in held):  # said once more: what only the earlier answer explains waits, since the question says something else by now
            waiting += _go_with(conn, pid, _without_a_reason(conn, review_id, _keys_of(conn, review_id), pid), run_id)
    elif answer == "not-same" and pid:
        waiting += _is_not(known, s, pid, r, run_id)
    elif answer == "no-person":
        texts = _mentions_of(conn, s)
        for m in texts:
            _give_up(conn, m, None, None)
            conn.execute("UPDATE mentions SET status = 'no_person', person_id = NULL, proof = NULL WHERE id = ?", (m["id"],))
        if row:
            _is_not(known, s, row["person_id"], r, run_id)
        waiting += _lost(conn, texts, run_id)
    if answer == "not-same" or waiting:
        _judge_again(conn, s if answer == "not-same" else None, run_id, waiting)
    if by == "owner" and answer != "owner":
        _settle_others(conn, s, review_id, run_id)
        from fsh.core import drift
        drift.looked_at_a_person(conn, review_id)
    return _reply(conn, did)


def _said_before(known: _Known, r: Row, held: list[Row], stored: str, pid: str | None, by: str) -> int | None:
    """The row that says just this already. What an agent has said is no answer of the owner (PPL-R7), and a proposal is no `owner`."""
    for d in reversed(held):
        if d["proposed"]:
            same = by != "owner" and r["status"] == "owner" and d["proposed"] == stored
        else:
            same = d["answer"] == stored and (by != "owner" or d["by"] == "owner") and (stored == "not_same" or r["status"] == ("owner" if stored == "owner" else "settled"))
        if same and (pid is None or d["person_id"] and known.real(d["person_id"]) == pid):
            return int(d["id"])
    return None


def _keep(conn: Connection, review_id: int, answer: str, pid: str | None, reason: str, quote: str, by: str, run_id: int | None, ground: str | None, seconds: int | None = None, proposed: str | None = None) -> int:
    return int(conn.execute("INSERT INTO person_decisions (review_id, answer, person_id, reason, quote, by, run_id, ground, seconds, proposed) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                            (review_id, answer, pid, reason.strip(), quote.strip(), by, run_id, ground, None if seconds is None else max(0, min(MOST_SECONDS, seconds)), proposed)).lastrowid or 0)


def _wait(conn: Connection, review_id: int, answer: str, pid: str | None, reason: str, quote: str, ground: str | None, run_id: int | None) -> dict[str, Any]:
    """An agent's answer that takes no effect: it is written down, the question waits for the owner, and nothing else changes (PPL-R5)."""
    did = _keep(conn, review_id, "owner", pid, reason, quote, "agent", run_id, ground, proposed=None if answer == "owner" else answer.replace("-", "_"))
    conn.execute("UPDATE person_reviews SET status = 'owner' WHERE id = ?", (review_id,))
    return _reply(conn, did)


def _reply(conn: Connection, decision_id: int) -> dict[str, Any]:
    d = conn.execute("SELECT d.*, r.status FROM person_decisions d JOIN person_reviews r ON r.id = d.review_id WHERE d.id = ?", (decision_id,)).fetchone()
    known = _Known(conn)
    p = known.person(d["person_id"]) if d["answer"] == "new" else None
    return {"review_id": d["review_id"], "decision_id": d["id"], "answer": d["answer"].replace("_", "-"), **({"proposed": d["proposed"].replace("_", "-")} if d["proposed"] else {}),
            "person_id": d["person_id"], **({"ground": d["ground"]} if d["ground"] else {}), "by": d["by"], "status": d["status"], **(_namesakes(known, p.names[0], p.id) if p else {})}


# --- what a decision has changed, and how it is taken back

def _decided(why: str | None) -> bool:
    return (why or "").startswith(DECIDED)


def _accounts_of(conn: Connection, pid: str) -> list[tuple[Row, evidence.Account | None]]:
    rows = conn.execute(f"SELECT rowid, * FROM person_aliases WHERE person_id {AMONG} AND platform <> ''", (dumps(_family(conn, pid)),)).fetchall()
    return [(a, evidence.account({"platform": a["platform"], "handle": a["alias"]})) for a in rows]


def _mark(conn: Connection, review_id: int, s: _Subject, pid: str, made: bool) -> None:
    """Before an answer gives a person an account or an id: from now on each one that it brings is marked as `gave …`, and those that come with a record that it has
    just `made` are. The marks stand among the keys of the question, where nothing is ever looked up with them, and tell `_take_accounts` what to take."""
    marks = [GIVES]
    if made:
        had = evidence.registry_of(_registry(conn.execute("SELECT external_ids FROM persons WHERE id = ?", (pid,)).fetchone()[0]))
        stated = evidence.registry_of(s.said.get("registry"))
        marks += [_gave(a["platform"], a["alias_key"]) for a, _ in _accounts_of(conn, pid)] + [_gave(k, i) for k in evidence.PROVES for i in stated.get(k, frozenset()) & had.get(k, frozenset())]
    _key(conn, review_id, *marks)


def _key(conn: Connection, review_id: int, *keys: str) -> None:
    conn.executemany("INSERT OR IGNORE INTO person_review_keys (key, review_id) VALUES (?, ?)", [(k, review_id) for k in keys])


def _gave(what: str, which: str) -> str:
    return f"gave {what} {which}"


def _keys_of(conn: Connection, review_id: int) -> list[str]:
    return [r[0] for r in conn.execute("SELECT key FROM person_review_keys WHERE review_id = ?", (review_id,))]


def _linked_by(conn: Connection, mention_id: int, review_id: int | None) -> None:
    """The question on whose answer the link of this text rests, and no other one. None: on none."""
    conn.execute("DELETE FROM person_review_keys WHERE key = ?", (LINKED.format(mention_id),))
    if review_id is not None:
        _key(conn, review_id, LINKED.format(mention_id))


def _answered(known: _Known, s: _Subject, pid: str) -> int | None:
    """The question whose answer says now that this is the person."""
    return next((int(d["review_id"]) for d in known.decisions(s) if d["answer"] in ("same", "new") and d["person_id"] and known.real(d["person_id"]) == known.real(pid)), None)


def _rests_on(known: _Known, s: _Subject, pid: str) -> int | None:
    """The question on whose answer it rests that this account or id is the person's: one about it, or one that has linked a text that states it. Between such a text
    and this one others may stand that prove each other. None: no answer is behind it."""
    conn, pid = known.conn, known.real(pid)
    if (rid := _answered(known, s, pid)) is not None:
        return rid
    family, asked = dumps(_family(conn, pid)), set[str]()
    keys = {k for k in s.keys if k.startswith(PROVING)}
    while keys:
        asked |= keys
        rows = conn.execute(f"SELECT DISTINCT m.id FROM mention_keys k JOIN mentions m ON m.id = k.mention_id WHERE k.key {AMONG} AND m.person_id {AMONG} ORDER BY m.id", (dumps(sorted(keys)), family)).fetchall()
        for m in rows:
            if r := conn.execute("SELECT review_id FROM person_review_keys WHERE key = ?", (LINKED.format(m["id"]),)).fetchone():
                return int(r[0])
        keys = _proving(conn, [m["id"] for m in rows]) - asked
    return None


def _proving(conn: Connection, mentions: Iterable[int]) -> set[str]:
    """Everything that these texts have ever stated and that can prove something."""
    return {r[0] for r in conn.execute(f"SELECT DISTINCT key FROM mention_keys WHERE mention_id {AMONG}", (dumps(sorted(mentions)),)) if r[0].startswith(PROVING)}


def _write_down(known: _Known, s: _Subject, pid: str, mark: str) -> int | None:
    """On what it rests that the person has this account or id, or a row that names it: on an answer, else on the linked texts that state it. It goes with them.
    Answers the question."""
    if (rid := _rests_on(known, s, pid)) is not None:
        _key(known.conn, rid, mark)
        return rid
    keys = dumps([k for k in s.keys if k.startswith(PROVING)])
    known.conn.execute(f"INSERT OR IGNORE INTO mention_keys (key, mention_id) SELECT DISTINCT ?, m.id FROM mention_keys k JOIN mentions m ON m.id = k.mention_id WHERE k.key {AMONG} AND m.person_id {AMONG}",
                       (BROUGHT + mark, keys, dumps(_family(known.conn, known.real(pid)))))
    return None


def _give(known: _Known, s: _Subject, pid: str, alias: str, platform: str) -> bool:
    """A name or an account that the data or an answer say is the person's. It goes with what says so."""
    if new := add_alias(known.conn, pid, alias, platform):
        if platform:
            _write_down(known, s, pid, _gave(platform, alias_key(alias)))
    return new


def _gave_ids(known: _Known, pid: str, ids: dict[str, Any]) -> None:
    """The same for the ids that a record gets."""
    for kind, found in evidence.registry_of(_registry(json.dumps(ids))).items():
        for i in found if kind in evidence.PROVES else ():
            _write_down(known, _Subject(evidence.mention(registry={kind: i}), None), pid, _gave(kind, i))


def _waits(conn: Connection, a: Row) -> None:
    """An appearance that nothing confirms any more. The owner of its source and the author of its text go with it."""
    conn.execute("UPDATE person_appearances SET match_status = 'needs_review' WHERE id = ?", (a["id"],))
    for table, column, roles in (("contents", "content_id", ("owner", "author")), ("sources", "source_id", ("owner",))):
        if a[column] and a["role"] in roles and conn.execute(f"SELECT 1 FROM person_appearances WHERE person_id = ? AND {column} = ? AND role {AMONG} AND match_status = 'confirmed'", (a["person_id"], a[column], dumps(roles))).fetchone() is None:
            conn.execute(f"UPDATE {table} SET person_id = NULL WHERE id = ? AND person_id = ?", (a[column], a["person_id"]))


def _take_back(conn: Connection, d: Row, asked: int, run_id: int | None, keep: bool = False) -> list[int]:
    """What a decision has changed that does not hold any more. Its texts are open again and their appearances wait; an account that only this decision gave the
    person goes, and so do a record that it made and nobody has used since, and what was linked because of it. What the data prove without it stays.
    Answers the texts to look at again. `asked`: the question that is being answered; `keep`: the record stays, whoever made it."""
    r = conn.execute("SELECT * FROM person_reviews WHERE id = ?", (d["review_id"],)).fetchone()
    row = _row_of(conn, r)
    if r["kind"] == "link" and row:
        conn.execute("UPDATE person_links SET match_status = 'needs_review' WHERE id = ?", (row["id"],))
    if r["kind"] == "appearance" and row:
        _waits(conn, conn.execute("SELECT * FROM person_appearances WHERE id = ?", (row["id"],)).fetchone())
    if r["id"] != asked and conn.execute("SELECT 1 FROM person_decisions WHERE review_id = ? AND removed_at IS NULL AND answer IN ('same', 'new', 'no_person')", (r["id"],)).fetchone() is None:
        conn.execute(f"UPDATE person_reviews SET status = {ASKED} WHERE id = ?", (r["id"],))
    if d["answer"] == "not_same" or r["said_json"] == "{}" and row is None:
        return []
    s, known = _subject_of(conn, r, row), _Known(conn)
    pid = known.real(d["person_id"])
    family = dumps([pid, *(i for i in known.merged if known.real(i) == pid)])
    if row and r["kind"] == "appearance":
        for a in conn.execute(f"SELECT * FROM person_appearances WHERE person_id {AMONG} AND content_id IS ? AND source_id IS ? AND role = ? AND match_status = 'confirmed'", (family, row["content_id"], row["source_id"], row["role"])).fetchall():
            if _decided(a["evidence"]):
                _waits(conn, a)

    asks = {*s.keys, *_keys_of(conn, r["id"])}
    texts = _go_with(conn, pid, _without_a_reason(conn, r["id"], asks, pid), run_id, r, s, asks)
    if d["answer"] == "new" and not keep:
        _drop_unused(conn, pid)
    return texts


def _still(known: _Known, m: Row, pid: str, but: int | None = None) -> bool:
    """Whether an answer that holds says of this text that it means the person, or has linked it. `but`: this question counts for what it says today."""
    by = known.conn.execute(f"SELECT k.review_id FROM person_review_keys k JOIN person_decisions x ON x.review_id = k.review_id AND x.removed_at IS NULL AND x.answer IN ('same', 'new') "
                            f"WHERE k.key = ? AND x.person_id {AMONG} AND k.review_id IS NOT ?", (LINKED.format(m["id"]), dumps(_family(known.conn, pid)), but)).fetchone()
    rid = by[0] if by else _answered(known, _Subject(loads(m["said_json"], {}), _place(known.conn, m["content_id"])), pid)
    if rid is not None and by is None:
        _linked_by(known.conn, m["id"], rid)
    return rid is not None


def _without_a_reason(conn: Connection, review_id: int, asks: Collection[str], pid: str) -> list[Row]:
    """The texts that an answer to this question has linked and that no answer explains now. The question and its texts are compared by all that they have ever said: a
    handle, a name or a source that has changed since takes no text out of it."""
    known, family = _Known(conn), dumps(_family(conn, pid))
    rows = conn.execute(f"SELECT DISTINCT m.* FROM mention_keys k JOIN mentions m ON m.id = k.mention_id WHERE k.key {AMONG} AND m.person_id {AMONG}", (dumps(sorted(asks)), family)).fetchall()
    rest = conn.execute(f"SELECT * FROM mentions WHERE id {AMONG} AND person_id {AMONG}", (dumps([int(k.split()[1]) for k in asks if k.startswith("linked ")]), family)).fetchall()
    found = {m["id"]: m for m in (*(m for m in rows if _decided(m["proof"])), *rest)}
    return [m for m in found.values() if not (_decided(m["proof"]) and _still(known, m, pid, review_id))]


def _go_with(conn: Connection, pid: str, found: list[Row], run_id: int | None, r: Row | None = None, s: _Subject | None = None, asks: Collection[str] = (), done: bool = False) -> list[int]:
    """These texts are the person's no longer, and with them goes what they have brought: texts that were linked by what they state, and an account, an id, a link or an
    appearance that rests on them. What anything else proves or says stays, and that is written down there. Answers the texts to look at again.
    `r` about `s`, with the keys `asks`: an answer to this question was taken back, and what it has brought goes, too. `done`: the owner has just given these very texts to
    somebody else or to nobody."""
    known, family = _Known(conn), dumps(_family(conn, pid))
    but, away = r["id"] if r else None, {m["id"] for m in found} if done else set()
    texts: dict[int, Row] = {}
    stated = {k for k in asks if k.startswith(PROVING)}
    while found or stated:
        texts |= {m["id"]: m for m in found}
        stated |= _proving(conn, [m["id"] for m in found])
        rows = conn.execute(f"SELECT DISTINCT m.* FROM mention_keys k JOIN mentions m ON m.id = k.mention_id WHERE k.key {AMONG} AND m.person_id {AMONG}", (dumps(sorted(stated)), family)).fetchall()
        found, stated = [m for m in rows if m["id"] not in texts and not (m["proof"] or "").startswith("a new person") and not (_decided(m["proof"]) and _still(known, m, pid, but))], set()
    brought = [k[0] for k in conn.execute(f"SELECT DISTINCT key FROM mention_keys WHERE mention_id {AMONG} AND key LIKE '{BROUGHT}%'", (dumps(list(texts)),))]
    conn.execute(f"DELETE FROM mention_keys WHERE mention_id {AMONG} AND key {AMONG}", (dumps(list(texts)), dumps(brought)))
    marks = {*asks, *(k.removeprefix(BROUGHT) for k in brought)}
    texts = {i: m for i, m in texts.items() if i not in away}
    held: dict[int, Row] = {}
    for m in texts.values():
        conn.execute("UPDATE mentions SET status = 'open', person_id = NULL, proof = NULL WHERE id = ?", (m["id"],))
        for a in conn.execute(f"SELECT * FROM person_appearances WHERE content_id = ? AND person_id {AMONG} AND match_status = 'confirmed'", (m["content_id"], family)).fetchall():
            if _decided(a["evidence"]) or a["evidence"] in (m["proof"], "card citation"):
                held[a["id"]] = a
                _waits(conn, a)

    # What was confirmed because the decision held for its account, or a text stated it. Somebody may have doubted it since, and that question goes on.
    followed = sorted({k.removeprefix("confirmed ") for k in marks if k.startswith("confirmed ")})
    if r:
        conn.execute(f"DELETE FROM person_review_keys WHERE review_id = ? AND key {AMONG}", (r["id"], dumps([f"confirmed {f}" for f in followed])))
    after = [dict(f) for f in conn.execute(f"SELECT * FROM person_reviews WHERE why = ? AND status = 'settled' OR kind || ' ' || subject {AMONG}", (FOLLOWS.format(r["id"]) if r else None, dumps(followed)))]
    after += [{"id": None, "kind": kind, "subject": i, "said_json": "{}", "source": None, "status": "settled", "why": None} for kind, i in map(str.split, followed) if _question(conn, kind, int(i)) is None]
    for f in after:
        if there := f["kind"] != "mention" and _row_of(conn, f):
            if f["kind"] == "link":
                conn.execute("UPDATE person_links SET match_status = 'needs_review' WHERE id = ? AND match_status = 'confirmed'", (there["id"],))
            elif there["match_status"] == "confirmed":
                _waits(conn, conn.execute("SELECT * FROM person_appearances WHERE id = ?", (there["id"],)).fetchone())
    taken = _take_accounts(conn, r, s, pid, marks)

    # What the data prove without the decision is linked as before.
    again = True
    while again:
        again, known = False, _Known(conn)
        for m in [m for m in texts.values() if not _decided(m["proof"])]:
            t = _Subject(loads(m["said_json"], {}), _place(conn, m["content_id"]), m["content_id"])
            if any(c.id == pid and c.proof for c in evidence.judge(t.said, known.near(t, frozenset())).candidates):
                conn.execute("UPDATE mentions SET status = 'linked', person_id = ?, proof = ? WHERE id = ?", (m["person_id"], m["proof"], m["id"]))
                _linked_by(conn, m["id"], _rests_on(known, t, pid))
                for a in held.values():
                    if a["content_id"] == m["content_id"]:
                        _appear(conn, a["person_id"], a["content_id"], a["source_id"], a["role"], a["match_confidence"], "confirmed", None, run_id)
                del texts[m["id"]]
                again = True
    for f in after:
        there = _row_of(conn, f) if f["kind"] != "mention" else None
        v = _Known(conn).judge(_subject_of(conn, f, there)) if there or f["kind"] == "mention" else None
        doubted = f["status"] != "settled" and f["why"] == DOUBTED
        if v and v.status == "linked" and v.person == pid:
            if doubted:
                conn.execute(f"UPDATE {'person_links' if f['kind'] == 'link' else 'person_appearances'} SET match_status = 'confirmed' WHERE id = ?", (int(f["subject"]),))
            other = _write_down(_Known(conn), _subject_of(conn, f, there), pid, FOLLOWED.format(f["kind"], f["subject"])) if there else _rests_on(_Known(conn), _subject_of(conn, f, None), pid)
            if not doubted:
                _confirm(conn, f, there, FOLLOWS.format(other) if other is not None else None, run_id)
        elif doubted:
            conn.execute("UPDATE person_reviews SET why = ? WHERE id = ?", (NO_LONGER, f["id"]))
        elif f["id"] is None and there:  # the data had confirmed it, and nobody was asked
            _ask_row(conn, f["kind"], int(f["subject"]), _subject_of(conn, f, there), NO_LONGER, 0, run_id)
        else:
            conn.execute(f"UPDATE person_reviews SET status = {ASKED} WHERE id = ?", (f["id"],))
    known = _Known(conn)
    p = known.person(pid)
    for a, account in taken if p else ():  # what is linked again, or was never in question, states it, too
        if any(evidence.same_account(account, x) for x in p.accounts):  # type: ignore[union-attr]
            conn.execute("INSERT INTO person_aliases (alias_key, alias, platform, person_id) VALUES (?, ?, ?, ?)", (a["alias_key"], a["alias"], a["platform"], a["person_id"]))
            _write_down(known, _Subject(evidence.mention(platform=a["platform"], handle=a["alias"]), None), pid, _gave(a["platform"], a["alias_key"]))
    return list(texts)


def _take_accounts(conn: Connection, r: Row | None, s: _Subject | None, pid: str, marks: Collection[str]) -> list[tuple[Row, evidence.Account | None]]:
    """Takes the accounts and ids away that the person has because of this question or of the texts with these marks. Answers the accounts: something else may give them, too."""
    marks = {k for k in marks if k in (GIVES, "marked") or k.startswith(("gave ", "had "))}
    if r:
        conn.execute(f"DELETE FROM person_review_keys WHERE review_id = ? AND key {AMONG}", (r["id"], dumps(sorted(marks))))
    gives = r is None or GIVES in marks
    if not marks and has_merges(conn):  # decided before migration 017: what a merge has brought is not from here
        marks = {f"had {key[1]} {key[0]}" for x in conn.execute("SELECT r.key FROM person_merge_rows r JOIN person_merges m ON m.id = r.merge_id AND m.undone_at IS NULL WHERE r.tab = 'person_aliases' AND r.back = 0") if (key := loads(x[0], []))}
    # Decided before each account that it brings was marked: all that the question says, but for what the person `had`.
    own, stated = (None, {}) if gives or s is None else (evidence.account(s.said), evidence.registry_of(s.said.get("registry")))
    gone = [(a, account) for a, account in _accounts_of(conn, pid) if _gave(a["platform"], a["alias_key"]) in marks or f"had {a['platform']} {a['alias_key']}" not in marks and evidence.same_account(own, account)]
    conn.executemany("DELETE FROM person_aliases WHERE rowid = ?", [(a["rowid"],) for a, _ in gone])
    for x in conn.execute(f"SELECT id, external_ids FROM persons WHERE id {AMONG}", (dumps(_family(conn, pid)),)).fetchall():
        ids = loads(x["external_ids"], {}) or {}
        taken = {k for k in ids for kind, found in evidence.registry_of(_registry(json.dumps({k: ids[k]}))).items() if kind in evidence.PROVES
                 and any(_gave(kind, i) in marks or i in stated.get(kind, ()) and f"had {kind} {i}" not in marks for i in found)}
        if taken:
            conn.execute("UPDATE persons SET external_ids = ? WHERE id = ?", (json.dumps({k: v for k, v in ids.items() if k not in taken}, ensure_ascii=False, sort_keys=True), x["id"]))
    return gone


def _drop_unused(conn: Connection, pid: str) -> None:
    """The record that a `new` made goes with it when nobody has used it for anything else. Else it stays, without the ids that the text had stated."""
    p = conn.execute("SELECT * FROM persons WHERE id = ?", (pid,)).fetchone()
    waits = f"match_status = 'needs_review' AND evidence LIKE '{DECIDED}%'"
    used = [f"SELECT 1 FROM {t} WHERE person_id = ?1" for t in ("card_citations", "content_segments", "contents", "sources", "mentions", "person_links", "person_images", "person_skills")]
    used += [f"SELECT 1 FROM person_appearances WHERE person_id = ?1 AND NOT ({waits})", "SELECT 1 FROM person_aliases WHERE person_id = ?1 AND platform <> ''", "SELECT 1 FROM persons WHERE merged_into = ?1",
             "SELECT 1 FROM person_decisions WHERE person_id = ?1 AND removed_at IS NULL"]
    used += ["SELECT 1 FROM person_merges WHERE ?1 IN (src, dst)"] if has_merges(conn) else []
    used += ["SELECT 1 FROM quote_states WHERE person_id = ?1"] if has(conn, "quote_states") else []
    if p["updated_at"] != p["created_at"] or any(conn.execute(sql, (pid,)).fetchone() for sql in used):
        ids = {k: v for k, v in (loads(p["external_ids"], {}) or {}).items() if not set(_registry(json.dumps({k: "1"}))) & set(evidence.PROVES)}
        conn.execute("UPDATE persons SET external_ids = ? WHERE id = ?", (json.dumps(ids, ensure_ascii=False, sort_keys=True), pid))
        return
    for t in ("person_appearances", "person_aliases", "person_names", "name_words", "person_calls"):
        conn.execute(f"DELETE FROM {t} WHERE person_id = ?", (pid,))
    conn.execute("DELETE FROM persons WHERE id = ?", (pid,))


def _confirm(conn: Connection, r: Row | Mapping[str, Any], row: Mapping[str, Any] | None, why: str | None, run_id: int | None) -> None:
    """The row of a question that another decision, or the data, have answered."""
    conn.execute("UPDATE person_reviews SET status = 'settled', why = COALESCE(?, why) WHERE id = ?", (why, r["id"]))
    if row and r["kind"] == "link":
        conn.execute("UPDATE person_links SET match_status = 'confirmed' WHERE id = ?", (row["id"],))
    elif row:
        _appear(conn, row["person_id"], row["content_id"], row["source_id"], row["role"], 1.0, "confirmed", None, run_id)


def _settle_others(conn: Connection, s: _Subject, review_id: int, run_id: int | None) -> None:
    """The owner's answer holds for the account, so the other questions about it are answered, too."""
    for r in conn.execute(f"SELECT DISTINCT r.* FROM person_review_keys k JOIN person_reviews r ON r.id = k.review_id WHERE k.key {AMONG} AND r.status <> 'settled' AND r.id <> ? ORDER BY r.id", (dumps(s.keys), review_id)).fetchall():
        row = _row_of(conn, r)
        if not evidence.same_subject(s.said, s.place, loads(r["said_json"], {}), r["source"]) or r["kind"] != "mention" and (row is None or row["match_status"] == "rejected"):
            continue
        other, known = _subject_of(conn, r, row), _Known(conn)
        v = known.judge(other)
        if row is None and v.status in ("linked", "no_person"):
            for m in [m for m in _mentions_of(conn, other) if m["status"] in ("open", "review")]:
                _match_one(_Known(conn), m["id"], run_id, ask=False)  # type: ignore[arg-type]
            if all(m["status"] in ("linked", "no_person") for m in _mentions_of(conn, other)):
                _confirm(conn, r, None, FOLLOWS.format(review_id), run_id)
        elif row and v.status == "linked" and v.person == known.real(row["person_id"]):
            _confirm(conn, r, row, FOLLOWS.format(review_id), run_id)
            _key(conn, review_id, FOLLOWED.format(r["kind"], r["subject"]))


def _subject_of(conn: Connection, r: Row | Mapping[str, Any], row: dict[str, Any] | None) -> _Subject:
    said = loads(r["said_json"], {})
    if said or row is None:
        return _Subject(said, r["source"], row.get("content_id") if row else None)
    if r["kind"] == "link":
        return _link_subject(row)
    return _speaker(conn, row["person_id"], row["content_id"], row["source_id"], row["role"])


def _link_subject(link: Mapping[str, Any]) -> _Subject:
    """The account of a link; a page without an account stands for itself."""
    a = evidence.account({"platform": link["platform"], "handle": link["handle"]}) or evidence.account_in(link["url"]) or evidence.Account("web", evidence.page_key(link["url"]))
    return _Subject(evidence.mention(platform=a.platform, account_id=a.account_id, handle=a.handle and (link["handle"] or a.handle), links=[link["url"]]), None)


def _speaker(conn: Connection, pid: str, content_id: str | None, source_id: str | None, role: str, handle: str | None = None) -> _Subject:
    """Whom somebody means who says that this person has this role in a text: the account of the author, else the person's name in that source."""
    place = _place(conn, content_id) or source_id
    if source_id and not content_id and (r := conn.execute("SELECT id, platform, kind FROM sources WHERE id = ?", (source_id,)).fetchone()) and (a := _source_account(r)):
        return _Subject(evidence.mention(role="account", **a._asdict()), place)
    if content_id:
        c = conn.execute("SELECT platform FROM contents WHERE id = ?", (content_id,)).fetchone()
        rows = conn.execute("SELECT said_json, role, person_id FROM mentions WHERE content_id = ? ORDER BY id", (content_id,)).fetchall()
        there = [(loads(r["said_json"], {}), r["role"]) for r in rows]
        if handle and (a := evidence.account({"platform": c["platform"], "handle": handle})):
            return _Subject(next((m for m, _ in there if evidence.same_account(evidence.account(m), a)), evidence.mention(role="account", platform=a.platform, handle=a.handle)), place, content_id)
        them = _Known(conn).person(pid)
        names = them.names if them else ()
        meant = [m for (m, _), r in zip(there, rows) if r["person_id"] and them and resolve_id(conn, r["person_id"]) == them.id] or [m for m, _ in there if any(evidence.compare_names(m.get("name", ""), n) == "equal" for n in names)]
        if meant:
            return _Subject(next((m for m in meant if APPEARS_AS.get(m.get("role", ""), m.get("role")) == role), meant[0]), place, content_id)
        first = [m for m, as_ in there if as_ == "account" and not m.get("seq")]
        if role in ("owner", "author") and first:
            return _Subject(first[0], place, content_id)
    name = conn.execute("SELECT canonical_name FROM persons WHERE id = ?", (pid,)).fetchone()[0]
    return _Subject(evidence.mention(role=role, name=name), place, content_id)


def _must_quote(conn: Connection, r: Row, quote: str, within: str | None) -> None:
    """The quote of an agent stands in what the question shows, or in the stored text that they name with it."""
    if not quote.strip():
        return
    if within:
        _must_be(conn, "contents", within)
    if any(quote_in(quote, t) for t in quotable(_review(conn, r))) or within and _in_text(conn, quote, [within]):
        return
    raise CliError("VALIDATION_ERROR", "the quote is not in the question and not in a stored text", "copy it word for word; name the text with `--in <content id>` (fetch it first with `--ingest`)",
                   details=[{"path": "/quote", "problem": "not found"}])


def quotable(question: dict[str, Any]) -> list[str]:
    """What a quote may come from: all that the question shows, but for what somebody has claimed and for earlier answers. One piece for each candidate and each
    text, so that a quote does not run from one into the next."""
    row = next((question[k] for k in ("appearance", "link") if question.get(k)), {})
    claimed = [c for c in question["candidates"] if row and "evidence" in row and c.get("speaks_for") == [row["evidence"]]]
    parts = [question["mention"], *({k: v for k, v in c.items() if k in ("who", "speaks_for", "speaks_against", "known") and not (c in claimed and k == "speaks_for")} for c in question["candidates"]),
             {k: v for k, v in row.items() if k != "evidence"}, question.get("text"), *question.get("examples", [])]
    return [" ".join(_texts(p)) for p in parts if p]


def _texts(value: Any) -> Iterator[str]:
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, list):
        for v in value:
            yield from _texts(v)
    elif value is not None:
        yield str(value)


def _in_text(conn: Connection, quote: str, content_ids: Iterable[str]) -> bool:
    for i in dict.fromkeys(content_ids):
        c = conn.execute("SELECT title, description, author_handle, links_json FROM contents WHERE id = ?", (i,)).fetchone()
        if c and (quote_in(quote, " ".join(filter(None, c))) or quote_in(quote, " ".join(x[0] for x in conn.execute("SELECT text FROM content_segments WHERE content_id = ? ORDER BY seq", (i,))))):
            return True
    return False


def _mentions_of(conn: Connection, s: _Subject) -> list[Row]:
    rows = conn.execute(f"SELECT DISTINCT m.* FROM mention_keys k JOIN mentions m ON m.id = k.mention_id WHERE k.key {AMONG} ORDER BY m.id", (dumps(s.keys),)).fetchall()
    return [m for m in rows if evidence.same_subject(s.said, s.place, loads(m["said_json"], {}), _place(conn, m["content_id"]))]


def _is(conn: Connection, s: _Subject, pid: str, r: Row, row: dict[str, Any] | None, why: str, run_id: int | None, waiting: list[int]) -> None:
    """Everything that a "same person" changes. The answer of an agent takes no text away from somebody. `waiting` gets the texts to look at again."""
    owner, away = why.startswith(f"{DECIDED}owner: "), []
    for m in _mentions_of(conn, s):
        if m["person_id"] and resolve_id(conn, m["person_id"]) == pid:
            if owner and (m["proof"] or "").startswith(f"{DECIDED}agent: "):
                conn.execute("UPDATE mentions SET proof = ? WHERE id = ?", (why, m["id"]))  # the link rests on the owner's word from now on
                _linked_by(conn, m["id"], r["id"])
            continue
        if owner:
            away.append(m)
            _give_up(conn, m, pid, pid)
        if owner or not m["person_id"]:
            _link(conn, m["id"], pid, why, run_id, r["id"])
    waiting += _lost(conn, away, run_id)
    if r["kind"] == "appearance" and row:
        if resolve_id(conn, row["person_id"]) != pid:
            _reject_appearance(conn, row["id"], pid)
        _appear(conn, pid, row["content_id"], row["source_id"], row["role"], 1.0, "confirmed", why, run_id)
    if r["kind"] == "link" and row:
        if resolve_id(conn, row["person_id"]) != pid:
            conn.execute("UPDATE person_links SET match_status = 'rejected' WHERE id = ?", (row["id"],))
        else:
            conn.execute("UPDATE person_links SET match_status = 'confirmed', evidence = COALESCE(NULLIF(TRIM(evidence), ''), ?) WHERE id = ?", (why, row["id"]))
    if (a := evidence.account(s.said)) and a.handle and a.platform != "web":
        if add_alias(conn, pid, s.said["handle"], a.platform, quiet=True):
            _key(conn, r["id"], _gave(a.platform, alias_key(s.said["handle"])))


def _lost(conn: Connection, texts: Iterable[Row], run_id: int | None) -> list[int]:
    """The owner has given these texts, as they were before, to somebody else or to nobody: what they had brought to their persons goes with them."""
    of: dict[str, list[Row]] = {}
    for m in texts:
        if m["person_id"]:
            of.setdefault(resolve_id(conn, m["person_id"]), []).append(m)
    return [i for pid, some in of.items() for i in _go_with(conn, pid, some, run_id, done=True)]


def _give_up(conn: Connection, m: Row, pid: str | None, to: str | None) -> None:
    """A text that is somebody else's now: the appearances of the one it was linked to, or of one whose decision was taken back, are theirs no longer."""
    roles = (APPEARS_AS.get(m["role"], m["role"]), "commenter")
    for a in conn.execute("SELECT * FROM person_appearances WHERE content_id = ? AND role IN (?, ?) AND match_status <> 'rejected'", (m["content_id"], *roles)).fetchall():
        who = resolve_id(conn, a["person_id"])
        if who != pid and (m["person_id"] and who == resolve_id(conn, m["person_id"]) or a["match_status"] == "needs_review" and _decided(a["evidence"])):
            _reject_appearance(conn, a["id"], to)


def _is_not(known: _Known, s: _Subject, pid: str, r: Row, run_id: int | None) -> list[int]:
    """Take back every link between the two that stands in the data, and what came with it; the rows stay, as rejected. Answers the texts to look at again."""
    conn, theirs = known.conn, [m for m in _mentions_of(known.conn, s) if m["person_id"]]
    family = [pid, *(i for i in known.merged if known.real(i) == pid)]
    for m in _mentions_of(conn, s):
        if m["person_id"] in family:
            conn.execute("UPDATE mentions SET status = 'open', person_id = NULL, proof = NULL WHERE id = ?", (m["id"],))
        role = APPEARS_AS.get(m["role"], m["role"])
        for a in conn.execute(f"SELECT id FROM person_appearances WHERE content_id = ? AND person_id {AMONG} AND role IN (?, 'commenter')", (m["content_id"], dumps(family), role)).fetchall():
            _reject_appearance(conn, a["id"], None)
    if r["kind"] == "appearance":
        _reject_appearance(conn, int(r["subject"]), None)
    if r["kind"] == "link":
        conn.execute("UPDATE person_links SET match_status = 'rejected' WHERE id = ?", (int(r["subject"]),))
    if own := evidence.account(s.said):
        for x in conn.execute(f"SELECT id, url, platform, handle FROM person_links WHERE person_id {AMONG} AND match_status <> 'rejected'", (dumps(family),)).fetchall():
            if evidence.same_account(own, _link_account(x)):
                conn.execute("UPDATE person_links SET match_status = 'rejected' WHERE id = ?", (x["id"],))
        for x in conn.execute(f"SELECT rowid, alias, platform FROM person_aliases WHERE person_id {AMONG} AND platform <> ''", (dumps(family),)).fetchall():
            if evidence.same_account(own, evidence.account({"platform": x["platform"], "handle": x["alias"]})):
                conn.execute("DELETE FROM person_aliases WHERE rowid = ?", (x["rowid"],))  # the decision keeps what it said
        for x in conn.execute(f"SELECT id, platform, kind FROM sources WHERE person_id {AMONG}", (dumps(family),)).fetchall():
            if evidence.same_account(own, _source_account(x)):
                conn.execute("UPDATE sources SET person_id = NULL WHERE id = ?", (x["id"],))
    return _lost(conn, [m for m in theirs if m["person_id"] in family], run_id)


def _reject_appearance(conn: Connection, appearance_id: int, to: str | None) -> None:
    a = conn.execute("SELECT * FROM person_appearances WHERE id = ?", (appearance_id,)).fetchone()
    if a is None:
        return
    conn.execute("UPDATE person_appearances SET match_status = 'rejected' WHERE id = ?", (appearance_id,))
    if a["content_id"]:
        conn.execute("UPDATE card_citations SET person_id = ? WHERE content_id = ? AND person_id = ?", (to, a["content_id"], a["person_id"]))
        conn.execute("UPDATE contents SET person_id = ? WHERE id = ? AND person_id = ?", (to, a["content_id"], a["person_id"]))


def _judge_again(conn: Connection, s: _Subject | None, run_id: int | None, more: Iterable[int] = ()) -> None:
    """After a "not the same", or when a decision was taken back: the question goes on about the other candidates, or it is over."""
    for i in dict.fromkeys([*(m["id"] for m in (_mentions_of(conn, s) if s else [])), *more]):
        if conn.execute("SELECT 1 FROM mentions WHERE id = ? AND person_id IS NULL", (i,)).fetchone():
            _match_one(_Known(conn), i, run_id, ask=False)  # type: ignore[arg-type]


# --- the other ways to a link: with proof, with a reason and a quote, or into the review list (PPL-R1)

def _refuse(known: _Known, s: _Subject, pid: str) -> None:
    if known.real(pid) in known.refused(s):
        raise CliError("CONFLICT", f"{pid} is decided to be not the same person", "only the user takes that back, in a terminal: `fsh review list --type person --status settled` shows the decision")


def _complete(*said: str | None) -> bool:
    """Reason, quote and ground: with less an agent only opens the question."""
    return all((x or "").strip() for x in said)


def _in_doubt(conn: Connection, kind: str, row_id: int) -> bool:
    return conn.execute(f"SELECT 1 FROM person_reviews r WHERE r.kind = ? AND r.subject = ? AND {UNSETTLED}", (kind, str(row_id))).fetchone() is not None


def _doubt(known: _Known, kind: str, row_id: int, s: _Subject, pid: str, reason: str | None, quote: str | None, within: str | None, ground: str | None, run_id: int | None) -> dict[str, Any]:
    """An agent says that an appearance or a link is not theirs. What is confirmed stays confirmed until the owner has decided: else an agent could first take
    away what ties somebody to an account, and then say that it is somebody new."""
    conn, table = known.conn, {"appearance": "person_appearances", "link": "person_links"}[kind]
    now = conn.execute(f"SELECT match_status FROM {table} WHERE id = ?", (row_id,)).fetchone()[0]
    rid = _question(conn, kind, row_id)
    if rid is not None and conn.execute("SELECT 1 FROM person_reviews r JOIN person_decisions d ON d.review_id = r.id AND d.removed_at IS NULL AND d.answer <> 'owner' WHERE r.id = ? AND r.status = 'settled'", (rid,)).fetchone():
        raise CliError("CONFLICT", f"review {rid} is settled", "only the user takes that back, in a terminal")
    if rid is None or conn.execute("SELECT 1 FROM person_reviews WHERE id = ? AND (status = 'settled' OR ? = 1 AND said_json <> ?)", (rid, now != "confirmed", dumps(s.said))).fetchone():
        rid = _ask_row(conn, kind, row_id, s, DOUBTED if now == "confirmed" else f"marked as not theirs: {(reason or '').strip() or 'no reason was given'}", 0, run_id)
    if _complete(reason, quote, ground):
        _decide(conn, rid, "not-same", str(reason), str(quote), person=pid, within=within, ground=ground, run_id=run_id)
    return {"match_status": now, "review_id": rid}


def _follow(known: _Known, kind: str, row_id: int, s: _Subject, pid: str, run_id: int | None) -> None:
    """A row that is confirmed because a decision holds for its account, or because a linked text states it: it waits again when these go."""
    answer = _rests_on(known, s, pid)
    if answer is not None and answer == _question(known.conn, kind, row_id):
        return
    if _write_down(known, s, pid, FOLLOWED.format(kind, row_id)) is not None:
        rid = _ask_row(known.conn, kind, row_id, s, FOLLOWS.format(answer), 0, run_id)
        known.conn.execute("UPDATE person_reviews SET status = 'settled' WHERE id = ?", (rid,))


def _settle(known: _Known, kind: str, row_id: int, s: _Subject, pid: str, reason: str | None, quote: str | None, within: str | None, ground: str | None, run_id: int | None) -> dict[str, Any]:
    """An appearance or a link that somebody proposes: what the data prove or a decision says is confirmed at once, the rest waits for the owner (PPL-R4)."""
    v = known.judge(s)
    if v.status == "linked" and v.person == pid:
        _follow(known, kind, row_id, s, pid, run_id)
        return {"match_status": "confirmed", "proof": list(v.candidates[0].proof)}
    rid = _ask_row(known.conn, kind, row_id, s, f"proposed: {(reason or '').strip() or 'no reason was given'}", max([c.points for c in v.candidates if c.id == pid], default=0), run_id)
    others = [c.id for c in v.candidates if c.proof and c.id != pid]
    if _complete(reason, quote, ground):
        _decide(known.conn, rid, "same", str(reason), str(quote), person=pid, within=within, ground=ground, run_id=run_id)
    return {"match_status": "needs_review", "review_id": rid, **({"note": f"there is proof for {', '.join(others)}"} if others else {})}


def cited(conn: Connection, person_id: str, content_id: str, role: str, confidence: float, run_id: int | None, handle: str | None = None, strict: bool = False) -> bool:
    """A citation says who speaks. The card is stored in any case; the link of the text to the person waits for a review when nothing proves it. After a
    "not the same person" the citation names nobody (the answer is False), or with `strict` the call is refused."""
    known = _Known(conn)
    pid, s = known.real(person_id), _speaker(conn, person_id, content_id, None, role, handle)
    if pid in known.refused(s):
        if strict:
            _refuse(known, s, pid)
        conn.execute("UPDATE card_citations SET person_id = NULL WHERE content_id = ? AND person_id = ?", (content_id, person_id))
        return False
    if conn.execute("SELECT 1 FROM person_appearances WHERE person_id = ? AND content_id = ? AND role = ?", (pid, content_id, role)).fetchone():
        return True
    settled = conn.execute("SELECT 1 FROM mentions WHERE content_id = ? AND person_id = ?", (content_id, pid)).fetchone() or conn.execute(
        f"SELECT 1 FROM person_appearances a WHERE a.person_id = ? AND a.content_id = ? AND a.match_status = 'confirmed' AND NOT EXISTS (SELECT 1 FROM person_reviews r WHERE r.kind = 'appearance' AND r.subject = CAST(a.id AS TEXT) AND {UNSETTLED})",
        (pid, content_id)).fetchone()
    aid, _ = _appear(conn, pid, content_id, None, role, confidence, "confirmed" if settled else "needs_review", "card citation", run_id)
    if not settled and _settle(known, "appearance", aid, s, pid, "card citation", None, None, None, run_id)["match_status"] == "confirmed":
        _appear(conn, pid, content_id, None, role, confidence, "confirmed", "card citation", run_id)
    return True


def speaks(conn: Connection, person_id: str | None, content_id: str) -> dict[str, Any]:
    """Is it settled that this person speaks in the text, and by what: `proof` (PPL-R1), a decision of the `owner` or of an `agent`, or `not recorded`. What
    somebody has written as evidence is shown as `reason`; it is not called proof."""
    family = dumps(_family(conn, person_id)) if person_id else "[]"
    a = conn.execute(f"SELECT * FROM person_appearances WHERE person_id {AMONG} AND content_id = ? ORDER BY match_status = 'confirmed' DESC, id LIMIT 1", (family, content_id)).fetchone() or conn.execute(
        f"SELECT a.* FROM contents c JOIN person_appearances a ON a.source_id = c.source_id AND a.content_id IS NULL WHERE a.person_id {AMONG} AND c.id = ? ORDER BY a.match_status = 'confirmed' DESC, a.id LIMIT 1", (family, content_id)).fetchone()
    if a is None or a["match_status"] != "confirmed":
        return {"link": a["match_status"] if a else None, "settled_by": None, "reason": None}
    m = conn.execute(f"SELECT proof FROM mentions WHERE person_id {AMONG} AND content_id = ? AND proof IS NOT NULL ORDER BY id LIMIT 1", (family, a["content_id"])).fetchone()
    d = conn.execute("SELECT d.by, d.reason FROM person_reviews r JOIN person_decisions d ON d.review_id = r.id WHERE r.kind = 'appearance' AND r.subject = ? AND d.answer IN ('same', 'new') AND d.removed_at IS NULL "
                     "ORDER BY d.id DESC LIMIT 1", (str(a["id"]),)).fetchone()
    if m:
        decided = re.match(r"decided by the (agent|owner): ", m["proof"])
        return {"link": "confirmed", "settled_by": decided[1] if decided else "proof", "reason": m["proof"][decided.end():] if decided else m["proof"]}
    return {"link": "confirmed", "settled_by": d["by"] if d else "not recorded", "reason": d["reason"] if d else a["evidence"]}


def _family(conn: Connection, person_id: str) -> list[str]:
    """The person and everybody who was merged into them."""
    return [r[0] for r in conn.execute("WITH RECURSIVE f(id) AS (SELECT CAST(? AS TEXT) UNION SELECT p.id FROM f JOIN persons p ON p.merged_into = f.id) SELECT id FROM f", (person_id,))]


def own(conn: Connection, person_id: str, source_id: str) -> dict[str, Any]:
    """`source upsert` with a `person_id`: the owner of a source, with proof or after a decision. Else the question waits. Part of the caller's savepoint."""
    _must_be(conn, "persons", person_id)
    if conn.execute("SELECT 1 FROM sources WHERE id = ? AND person_id = ?", (source_id, person_id)).fetchone():
        return {}
    known, s = _Known(conn), _speaker(conn, person_id, None, source_id, "owner")
    pid = known.real(person_id)
    _refuse(known, s, pid)
    r = conn.execute("SELECT id FROM person_appearances a WHERE person_id = ? AND source_id = ? AND content_id IS NULL AND role = 'owner' AND match_status = 'confirmed' AND NOT EXISTS "
                     f"(SELECT 1 FROM person_reviews r WHERE r.kind = 'appearance' AND r.subject = CAST(a.id AS TEXT) AND {UNSETTLED})", (pid, source_id)).fetchone()
    if r:
        conn.execute("UPDATE sources SET person_id = ? WHERE id = ?", (pid, source_id))
        return {"status": "updated"}
    aid, _ = _appear(conn, pid, None, source_id, "owner", 1.0, "needs_review", None, None)
    done = _settle(known, "appearance", aid, s, pid, None, None, None, None, None)
    if done["match_status"] != "confirmed":
        return {"owner": done, "note": "the owner counts when the user has decided: `fsh review list --type person`"}
    _appear(conn, pid, None, source_id, "owner", 1.0, "confirmed", "; ".join(done["proof"]), None)
    conn.execute("UPDATE sources SET person_id = ? WHERE id = ?", (pid, source_id))
    return {"status": "updated", "owner": done}


def known_account(conn: Connection, platform: str, profile: dict[str, Any]) -> str | None:
    """The person whose account this profile is, when the data prove it; never by the name alone."""
    if not has_reviews(conn):
        return None
    said = evidence.mention(role="account", name=profile.get("display_name"), platform=platform, handle=profile.get("handle"), links=[u for u in profile.get("links") or [] if isinstance(u, str)])
    v = _Known(conn).judge(_Subject(said, None))
    return v.person if v.status == "linked" else None


def named(conn: Connection, text: str) -> list[dict[str, str]]:
    """The person with this id, else everybody with this name or handle or whose id holds the text."""
    key = text.strip().lower()
    if r := conn.execute("SELECT id, canonical_name FROM persons WHERE id = ?", (key,)).fetchone():
        return [{"id": resolve_id(conn, r["id"]), "name": r["canonical_name"]}]
    if has_reviews(conn):
        found = {c["person"]["id"] for c in candidates(conn, name=text, handle=text, limit=20)}
    else:  # a database that waits for its migration can still be read
        found = {resolve_id(conn, r[0]) for r in conn.execute("SELECT id FROM persons WHERE LOWER(canonical_name) = ? UNION SELECT person_id FROM person_aliases WHERE LOWER(LTRIM(alias, '@')) = ?", (key, key.lstrip("@")))}
    found |= {resolve_id(conn, r[0]) for r in conn.execute("SELECT id FROM persons WHERE INSTR(id, ?) > 0 LIMIT 20", (slugify(text),))}
    return [{"id": r["id"], "name": r["canonical_name"]} for r in conn.execute(f"SELECT id, canonical_name FROM persons WHERE id {AMONG} ORDER BY id", (dumps(sorted(found)),))]


# --- images ---------------------------------------------------------------------------------------------------------

def _record_image(conn: Connection, person_id: str, img: dict[str, Any], kind: str, platform: str | None, primary: bool | None, run_id: int) -> dict[str, Any]:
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


def image_add(conn: Connection, person_id: str, run_id: int, *, url: str | None = None, file: str | None = None, kind: str = "avatar",
              platform: str | None = None, primary: bool | None = None) -> dict[str, Any]:
    """Store a picture for a person from a URL or a local file. The first avatar becomes the primary one unless `primary` says otherwise."""
    from fsh.core import media
    pid = resolve_id(conn, person_id)
    if (url is None) == (file is None):
        raise CliError("USAGE", "give exactly one of --url or --file")
    img = media.download_image(url, f"persons/{pid}") if url else media.read_file_image(file, f"persons/{pid}")
    return _record_image(conn, pid, img, kind, platform, primary, run_id)


def image_fetch(conn: Connection, person_id: str, run_id: int) -> dict[str, Any]:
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


def image_list(conn: Connection, person_id: str) -> list[dict[str, Any]]:
    pid = resolve_id(conn, person_id)
    return [dict(r) for r in conn.execute("SELECT * FROM person_images WHERE person_id = ? ORDER BY kind, id", (pid,))]
