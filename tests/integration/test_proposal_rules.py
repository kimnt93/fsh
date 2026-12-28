"""What the answer of an agent does, and what the owner's: PPL-R4 to PPL-R7 of `logic.json`, on the real tables. The count of right answers (PPL-R8, PPL-R9) is
in `tests/unit/test_answer_count.py`, the owner's terminal in `test_owner_review.py`. Every person, account and id here is invented."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

import pytest
from hypothesis import strategies as st

from fsh.core import content, evidence, forget, migrations, person_merge, persons
from fsh.core.db import transaction
from fsh.core.output import CliError
from logic.every import every

ORCID, OTHER_ORCID = "0099-0000-0000-0011", "0099-0000-0000-0038"
SHOW, TEXTS = "podcast:show:one", ("podcast:one:1", "podcast:one:2", "bluesky:post:3", "web:page:4")
RECORDS = ("ada-example", "ada-example-2", "ben-sample")
TABLES = ("persons", "person_aliases", "person_names", "person_links", "person_appearances", "mentions", "card_citations", "contents", "sources")


@pytest.fixture(scope="module")
def empty():
    """Two people of one name and a third one. The site of the first is confirmed by the owner, and it links to an account on X."""
    db = sqlite3.connect(":memory:", isolation_level=None)
    db.row_factory = sqlite3.Row
    migrations.migrate(db)
    db.execute("INSERT INTO sources (id, platform, kind) VALUES (?, 'podcast', 'show'), ('x:user:ada', 'x', 'user')", (SHOW,))
    db.executemany("INSERT INTO contents (id, platform, content_type, url, title, source_id, links_json, process_status) VALUES (?, ?, ?, ?, ?, ?, ?, 'new')", [
        (TEXTS[0], "podcast", "podcast_episode", "https://one.example/1", "One", SHOW, "[]"), (TEXTS[1], "podcast", "podcast_episode", "https://one.example/2", "Two", SHOW, "[]"),
        (TEXTS[2], "bluesky", "post", "https://bsky.app/profile/a/post/3", "Three", None, "[]"), (TEXTS[3], "web", "article", "https://page.example/4", "Four", None, "[]"),
        (persons.web_content_id("https://ada.example"), "web", "article", "https://ada.example", "Ada", None, '["https://x.com/ada"]')])
    persons.upsert(db, {"id": "ada-example", "canonical_name": "Ada Example", "affiliation": "Fabrikam", "external_ids": {"orcid": ORCID}}, 1)
    persons.upsert(db, {"id": "ada-example", "canonical_name": "Ada Example", "affiliation": "Contoso Research", "external_ids": {"openalex": "A1"}}, 1)
    persons.upsert(db, {"id": "ben-sample", "canonical_name": "Ben Sample", "aliases": [{"platform": "x", "alias": "ben_s"}]}, 1)
    site = persons.link_add(db, {"person_id": "ada-example", "url": "https://ada.example", "kind": "website", "evidence": "the site says who writes it"}, 1)
    persons.decide(db, site["review_id"], "same", "she told me", person="ada-example", by="owner")
    yield db
    db.close()


def copy_of(db: sqlite3.Connection) -> sqlite3.Connection:
    new = sqlite3.connect(":memory:", isolation_level=None)
    new.row_factory = sqlite3.Row
    db.backup(new)
    return new


@pytest.fixture
def db(empty):
    c = copy_of(empty)
    yield c
    c.close()


def tried(call: Any, *args: Any, **kw: Any) -> Any:
    try:
        return call(*args, **kw)
    except CliError as e:
        return e


def tell(db: sqlite3.Connection, content_id: str, **said: Any) -> dict[str, Any]:
    return persons.match(db, 1, given=[{"content_id": content_id, "role": "guest", **said}])[0]


def stored(db: sqlite3.Connection) -> dict[str, list[tuple]]:
    """All that says who somebody is."""
    return {t: [tuple(r) for r in db.execute(f"SELECT * FROM {t} ORDER BY 1, 2")] for t in TABLES}


GROUND = {"same": "detail", "new": "name", "not-same": "name", "no-person": "company", "owner": None}


def agent(db: sqlite3.Connection, rid: int, answer: str, who: str | None = None, run: int = 1) -> Any:
    quote = json.loads(db.execute("SELECT said_json FROM person_reviews WHERE id = ?", (rid,)).fetchone()[0])
    words = next((str(quote[k]) for k in ("name", "handle") if quote.get(k)), None) or next(iter(quote.get("registry", {"": "Ada"}).values()))
    return persons.decide(db, rid, answer, "the source says so", words if isinstance(words, str) else words[0], person=who, ground=GROUND[answer], run_id=run)


def owner(db: sqlite3.Connection, rid: int, answer: str, who: str | None = None) -> Any:
    return persons.decide(db, rid, answer, "I know them", person=who, by="owner")


# --- what may be linked, worked out a second time --------------------------------------------------------------------------------------

def holds(db: sqlite3.Connection, by: str, answers: tuple[str, ...] = ("same", "new")) -> list[tuple[str | None, dict[str, Any], str | None]]:
    """Whom each answer that holds names, about whom, and where a name counts."""
    out = []
    for d in db.execute(f"SELECT d.person_id, r.* FROM person_decisions d JOIN person_reviews r ON r.id = d.review_id WHERE d.by = ? AND d.removed_at IS NULL AND d.answer {persons.AMONG}", (by, json.dumps(answers))):
        out.append((d["person_id"] and persons.resolve_id(db, d["person_id"]), json.loads(d["said_json"]), d["source"]))
    return out


class Log:
    """What each question and each text has said, and since which step an answer holds. A handle, a name and a source change, and a question then says something
    else than what its answer was given to; so an answer explains a text when the two were about one subject at any time since it was given."""

    def __init__(self, db: sqlite3.Connection) -> None:
        self.db, self.step = db, 0
        self.said: dict[tuple[str, int], dict[str, tuple[dict[str, Any], str | None, int]]] = {}
        self.since: dict[int, int] = {}
        self.forgotten: list[tuple[str, int, list[tuple[dict[str, Any], str | None]]]] = []
        self.gone: list[dict[str, Any]] = []
        self.look()

    def look(self) -> None:
        """After each step."""
        self.step += 1
        for what, sql in (("question", "SELECT id, said_json, source AS place FROM person_reviews"), ("text", "SELECT m.id, m.said_json, m.content_id FROM mentions m")):
            for r in self.db.execute(sql).fetchall():
                place = r["place"] if what == "question" else persons._place(self.db, r["content_id"])
                self.said.setdefault((what, r["id"]), {})[json.dumps([r["said_json"], place])] = (json.loads(r["said_json"]), place, self.step)
        for d in self.db.execute("SELECT id FROM person_decisions"):
            self.since.setdefault(d["id"], self.step - 1)

    def forms(self, what: str, of: int, since: int = 0) -> list[tuple[dict[str, Any], str | None]]:
        return [(said, place) for said, place, last in self.said.get((what, of), {}).values() if last >= since]

    def forget(self, content_id: str) -> None:
        """`fsh forget` takes a question away with its last text, and with a text what it has proven. Nobody has taken back that answer or that proof."""
        there, texts = self.answers(), [dict(r) for r in self.db.execute("SELECT * FROM mentions WHERE content_id = ? AND person_id IS NOT NULL", (content_id,))]
        forgotten(self.db, content_id)
        self.forgotten += [a for a in there if a not in self.answers()]
        self.gone += texts

    def answers(self) -> list[tuple[str, int, list[tuple[dict[str, Any], str | None]]]]:
        """Whom each answer of the owner that holds names, since when, and all that its question has said since."""
        return self.forgotten + [(persons.resolve_id(self.db, d["person_id"]), self.since[d["id"]], self.forms("question", d["review_id"], self.since[d["id"]]))
                for d in self.db.execute("SELECT * FROM person_decisions WHERE by = 'owner' AND removed_at IS NULL AND answer IN ('same', 'new')")]


def without_a_reason(db: sqlite3.Connection, records: dict[str, evidence.Person], log: Log) -> list[str]:
    """Every link to a person who had a record that neither the data nor an answer of the owner explains. What a text states counts from the moment that the
    text itself is explained, so a circle of texts that prove each other counts for nothing."""
    now = lambda pid: persons.resolve_id(db, pid)
    answers, wrong = log.answers(), []
    by_owner = [(who, said, place) for who, _, forms in answers for said, place in forms]
    for pid in sorted({now(p) for p in records}):
        mine = [records[p] for p in records if now(p) == pid]
        facts = [*mine, *(evidence.person({"id": pid, "names": [], "accounts": [said], "registry": said.get("registry")}) for who, said, _ in by_owner if who == pid)]
        meant = lambda said, place: any(who == pid and evidence.same_subject(said, place, s, p) for who, s, p in by_owner)
        proven = lambda said, place: meant(said, place) or any(c.proof for c in evidence.judge(said, facts).candidates)
        left = [r for r in [*log.gone, *map(dict, db.execute("SELECT * FROM mentions WHERE person_id IS NOT NULL ORDER BY id"))] if now(r["person_id"]) == pid]
        answered = lambda r: any(who == pid and evidence.same_subject(said, place, s, p) for who, since, forms in answers for said, place in log.forms("text", r["id"], since) for s, p in forms)
        while found := [r for r in left if answered(r) or any(proven(said, place) for said, place in log.forms("text", r["id"]))]:
            left = [r for r in left if r not in found]
            facts += [evidence.person({"id": pid, "names": [], "accounts": [said], "registry": said.get("registry")}) for r in found for said, _ in log.forms("text", r["id"])]
        wrong += [f"text {r['content_id']} to {pid}: {r['proof']}" for r in left if r not in log.gone]
        accounts = [a for p in facts for a in p.accounts]
        for r in db.execute("SELECT * FROM person_aliases WHERE platform <> ''"):
            if now(r["person_id"]) == pid and not any(evidence.same_account(evidence.account({"platform": r["platform"], "handle": r["alias"]}), a) for a in accounts):
                wrong.append(f"account {r['alias']} to {pid}")
        for r in db.execute("SELECT * FROM person_links WHERE match_status = 'confirmed'"):
            if now(r["person_id"]) == pid and r["url"] != "https://ada.example" and not any(evidence.same_account(persons._link_account(r), a) for a in accounts):
                wrong.append(f"page {r['url']} to {pid}")
        given = {(a["content_id"], a["source_id"], a["role"]) for a in db.execute("SELECT a.*, d.person_id AS who FROM person_decisions d JOIN person_reviews r ON r.id = d.review_id AND r.kind = 'appearance' JOIN person_appearances a ON a.id = CAST(r.subject AS INTEGER) "
                                                                                  "WHERE d.by = 'owner' AND d.answer = 'same' AND d.removed_at IS NULL") if now(a["who"]) == pid}
        explained = {r["content_id"] for r in db.execute("SELECT content_id, person_id FROM mentions WHERE person_id IS NOT NULL") if now(r["person_id"]) == pid}
        for r in db.execute("SELECT * FROM person_appearances WHERE match_status = 'confirmed'"):
            if now(r["person_id"]) == pid and r["content_id"] not in explained and (r["content_id"], r["source_id"], r["role"]) not in given:
                q = db.execute("SELECT * FROM person_reviews WHERE kind = 'appearance' AND subject = ?", (str(r["id"]),)).fetchone()
                s = persons._speaker(db, r["person_id"], r["content_id"], r["source_id"], r["role"])
                if not (q and meant(json.loads(q["said_json"]), q["source"]) or proven(s.said, s.place)):
                    wrong.append(f"appearance in {r['content_id'] or r['source_id']} to {pid}: {r['evidence']}")
        there = {(r["content_id"], r["source_id"]) for r in db.execute("SELECT * FROM person_appearances WHERE match_status = 'confirmed' AND role IN ('owner', 'author')") if now(r["person_id"]) == pid}
        wrong += [f"author of {r['id']}: {pid}" for r in db.execute("SELECT id, person_id FROM contents WHERE person_id IS NOT NULL") if now(r["person_id"]) == pid and r["id"] not in {c for c, _ in there}]
        wrong += [f"owner of {r['id']}: {pid}" for r in db.execute("SELECT id, person_id FROM sources WHERE person_id IS NOT NULL") if now(r["person_id"]) == pid and r["id"] not in {s for _, s in there}]
        # An id in the record: those that it had stay, and any other is one that a text or an answer of the owner explains, as with an account.
        ids = {(k, i) for r in db.execute("SELECT external_ids FROM persons WHERE id = ?", (pid,)) for k, found in evidence.registry_of(persons._registry(r[0])).items() if k in evidence.PROVES for i in found}
        had, explained_ids = ({(k, i) for p in some for k in evidence.PROVES for i in p.registry.get(k, ())} for some in ([records[pid]], facts))
        if not had <= ids <= explained_ids:
            wrong.append(f"ids of {pid}: {sorted(ids)}, it had {sorted(had)}, and {sorted(explained_ids)} are explained")
    return wrong


def taken_too_much(db: sqlite3.Connection, linked: dict[int, str], records: dict[str, evidence.Person]) -> list[str]:
    """After `reopen`: the texts that lost their person although an answer of the owner still says it, or the record of the person itself proves it."""
    now, answers, wrong = lambda pid: persons.resolve_id(db, pid), holds(db, "owner"), []
    not_same = [(who, said, place) for by in ("owner", "agent") for who, said, place in holds(db, by, ("not_same", "no_person"))]
    for r in db.execute("SELECT * FROM mentions WHERE person_id IS NULL").fetchall():
        if (pid := linked.get(r["id"])) is None:
            continue
        said, place, pid = json.loads(r["said_json"]), persons._place(db, r["content_id"]), now(pid)
        about = lambda some: {who for who, s, at in some if evidence.same_subject(said, place, s, at)}
        proof = {now(p): c for p, them in records.items() for c in evidence.judge(said, [them]).candidates if c.proof}
        if about(not_same) or len(about(answers) | set(proof)) != 1 or any(c.against for c in proof.values()):
            continue  # somebody has refused it, or two people are named: a question
        if about(answers) == {pid} and not any(evidence.registry_of(said.get("registry")).values()) or set(proof) == {pid} and "openalex" not in said.get("registry", {}):
            wrong.append(f"text {r['content_id']} of {pid}: {said}")
    return wrong


def may_be_alone(db: sqlite3.Connection, r: sqlite3.Row) -> bool:
    """PPL-R6 without the search for people worth a look, and without the keys of a question: everybody and every answer is looked at, for the question and for each
    text of the same subject that has no person yet (specs/03 section 5.2, 10)."""
    if r["kind"] != "mention":
        return False
    said, known, not_same = json.loads(r["said_json"]), persons._Known(db), holds(db, "owner", ("not_same",))
    texts = [(json.loads(m["said_json"]), persons._place(db, m["content_id"])) for m in db.execute("SELECT * FROM mentions WHERE person_id IS NULL")]
    about = [(said, r["source"]), *((m, place) for m, place in texts if evidence.same_subject(said, r["source"], m, place))]
    for p in db.execute("SELECT id FROM persons WHERE status = 'active'").fetchall():
        person = known.person(p["id"])
        for one, place in about:
            if any(who == p["id"] and (evidence.same_subject(one, place, s, at) or evidence.same_subject(said, r["source"], s, at)) for who, s, at in not_same):
                continue
            own, links, ids = evidence.account(one), {evidence.page_key(u) for u in one.get("links", [])}, evidence.registry_of(one.get("registry"))
            page = any(evidence.page_key(x.url) in links or any(evidence.same_account(own, a) for a in x.accounts) for x in person.pages)
            if page or any(evidence.same_account(own, a) for a in person.accounts) or any(ids[k] & person.registry.get(k, frozenset()) for k in ids):
                return False
    answered = [x for by in ("agent", "owner") for x in holds(db, by, ("same", "new", "no_person"))]
    return not any(evidence.same_subject(said, r["source"], about, place) for _, about, place in answered)


# --- any calls of agents and of the owner ------------------------------------------------------------------------------------------------

SAID = [
    {"name": "Ada Example"}, {"name": "Ada Example", "affiliation": "Fabrikam"}, {"name": "Ada Example", "platform": "x", "handle": "ada"}, {"platform": "x", "handle": "ada_two", "name": "Ada Example"},
    {"name": "Ada Example", "platform": "x", "handle": "ada_two", "account_id": "7", "links": ["https://ada.example/"]}, {"name": "Ada Example", "registry": {"openalex": "A1"}},
    {"name": "Ada Example", "registry": {"orcid": OTHER_ORCID}}, {"name": "A. Example", "platform": "x", "handle": "ada_two", "registry": {"orcid": OTHER_ORCID}}, {"name": "Ben Sample", "platform": "bluesky", "handle": "ben"},
    {"name": "Ada Example", "registry": {"orcid": ORCID}}, {"name": "Ben Sample"},
    # What changes after an answer: the handle under one number, the name of an account.
    {"name": "Ada Example", "platform": "x", "handle": "ada_new", "account_id": "7", "registry": {"orcid": OTHER_ORCID}}, {"name": "Ada Example", "platform": "x", "handle": "ada_new", "account_id": "7"},
    {"name": "A. Example", "platform": "x", "handle": "ada_two"}, {"name": "Ada Example", "platform": "x", "handle": "ada_two", "registry": {"orcid": ORCID}},
    {"name": "Ben Sample", "platform": "x", "handle": "ben_old", "account_id": "9"}, {"name": "Ben Sample", "platform": "x", "handle": "ben_s", "account_id": "9"}]
TWO = {"platform": "x", "handle": "ada_two", "name": "Ada Example"}
ANSWER = st.tuples(st.sampled_from(["same", "same", "new", "new", "not-same", "no-person", "owner"]), st.sampled_from(RECORDS))
HAND = st.sampled_from(["alias", "link", "not their link", "appearance", "not their appearance", "owner", "source", "update", "citation", "new alias", "new link"])
ANY = (st.tuples(st.just("agent"), st.integers(0, 5), ANSWER), st.tuples(st.just("agent"), st.integers(0, 5), ANSWER), st.tuples(st.just("owner"), st.integers(0, 5), ANSWER | st.just(("reopen", ""))),
       st.tuples(st.just("by hand"), HAND, st.sampled_from(RECORDS)), st.sampled_from([("merge", "ada-example-2", "ada-example"), ("merge", "ada-example", "ben-sample")]),
       st.tuples(st.just("source"), st.sampled_from(TEXTS[2:])), st.tuples(st.just("forget"), st.sampled_from(TEXTS)))


@st.composite
def histories(draw: st.DrawFn) -> list[tuple]:
    """Half of them stay with a few texts and one person, so that the owner's answer, what changes after it and what takes it back often meet."""
    some = st.sampled_from(SAID)
    if draw(st.booleans()):  # one account and the name beside it
        some = st.sampled_from([m for m in SAID if m.get("handle") in ("ada_two", "ada_new") or m == {"name": "Ada Example"}])
    if draw(st.booleans()):
        return draw(st.lists(st.one_of(st.tuples(st.just("text"), st.sampled_from(TEXTS), some), *ANY), min_size=2, max_size=8))
    said = st.sampled_from(draw(st.lists(some, min_size=2, max_size=4, unique_by=json.dumps)))
    where = st.sampled_from(draw(st.lists(st.sampled_from(TEXTS), min_size=1, max_size=4, unique=True)))
    who, text = draw(st.sampled_from(RECORDS)), st.tuples(st.just("text"), where, said)
    kind = draw(st.integers(0, 4))
    if kind == 0:  # a text that proves itself whose it is, and what it states becomes hers: no answer is behind it
        who, own = "ada-example", {"name": "Ada Example", "platform": "x", "handle": "ada_two", "registry": {"orcid": ORCID}}
        text = st.tuples(st.just("text"), where, st.sampled_from([own, TWO, {"name": "A. Example", "platform": "x", "handle": "ada_two"}, {"name": "Ada Example"}]))
        hand = st.tuples(st.just("by hand"), st.sampled_from(["alias", "link", "not their link", "appearance"]), st.just(who))
        return [("text", draw(where), own), *draw(st.lists(st.one_of(text, hand), min_size=1, max_size=4)), ("by hand", "appearance", who),
                ("owner", draw(st.integers(1, 2)), draw(st.sampled_from([("not-same", who), ("no-person", ""), ("same", "ben-sample"), ("same", who)]))),
                *draw(st.lists(st.one_of(text, hand, st.tuples(st.just("owner"), st.integers(1, 2), st.sampled_from([("reopen", ""), ("not-same", who)]))), max_size=2))]
    if kind == 1:  # a text that says only the name, and later an account, and then the account with another name
        where = st.sampled_from(draw(st.lists(st.sampled_from(TEXTS[:2]), min_size=1, max_size=2, unique=True)))
        text = st.tuples(st.just("text"), where, st.sampled_from([m for m in SAID if m.get("handle") == "ada_two" and set(m) <= {"name", "platform", "handle"}]))
        first = [("text", draw(where), {"name": "Ada Example"}), ("owner", 1, ("same", who))]
    else:
        first = [draw(text), ("owner", 1, ("same", who))]
    later = draw(st.lists(st.one_of(text, text, text, text, st.tuples(st.just("source"), st.sampled_from(TEXTS[2:])), st.tuples(st.just("forget"), where),
                                    st.tuples(st.just("by hand"), HAND, st.just(who)), st.tuples(st.just("owner"), st.integers(1, 3), st.just(("same", who)))), min_size=1, max_size=5))
    return [*first, *later, ("owner", draw(st.integers(1, 2)), draw(st.sampled_from([("reopen", ""), ("not-same", who)])))]


def with_a_source(db: sqlite3.Connection, content_id: str) -> Any:
    """The same text, stored again by a reader that knows whose it is."""
    r = db.execute("SELECT * FROM contents WHERE id = ?", (content_id,)).fetchone()
    if r is None:
        return None
    return content.add_content(db, {**{k: r[k] for k in ("id", "platform", "content_type", "url", "title")}, "fetch_method": "test", "source": {"id": SHOW, "platform": "podcast", "kind": "show"}, "segments": []}, 1)


def forgotten(db: sqlite3.Connection, content_id: str) -> None:
    """The step of `fsh forget` that changes the tables. What follows writes the file anew and touches no row."""
    if db.execute("SELECT 1 FROM contents WHERE id = ?", (content_id,)).fetchone():
        with transaction(db):
            forget._take_out(db, forget.reach(db, forget.item(f"content:{content_id}")), "2026-12-28T00:00:00Z")


def by_hand(db: sqlite3.Connection, way: str, who: str) -> Any:
    """The other ways on which an agent can say whom something means, each with a reason, a quote and a ground."""
    said = {"evidence": "they say so", "quote": "ada_two", "ground": "page"}
    return {"alias": lambda: persons.alias_add(db, who, "ada_two", "x", run_id=1, reason="they say so", quote="ada_two", ground="page"),
            "new alias": lambda: persons.alias_add(db, who, "ada_new", "x", run_id=1),
            "new link": lambda: persons.link_add(db, {"person_id": who, "url": "https://x.com/ada_new", "kind": "social", "evidence": "they say so"}, 1),
            "link": lambda: persons.link_add(db, {"person_id": who, "url": "https://x.com/ada_two", "kind": "social", "match_status": "confirmed", **said}, 1),
            "not their link": lambda: persons.link_add(db, {"person_id": who, "url": "https://ada.example" if who == "ada-example" else "https://x.com/ada_two", "kind": "website", "match_status": "rejected", **said, "quote": "ada", "ground": "name"}, 1),
            "appearance": lambda: persons.add_appearance(db, {"person_id": who, "content_id": TEXTS[0], "role": "guest", **said, "quote": "One"}, 1),
            "not their appearance": lambda: persons.add_appearance(db, {"person_id": who, "content_id": TEXTS[0], "role": "guest", "match_status": "rejected", **said, "quote": "One", "ground": "name"}, 1),
            "owner": lambda: persons.add_appearance(db, {"person_id": who, "source_id": "x:user:ada", "role": "owner", **said, "quote": "ada"}, 1),
            "source": lambda: content.upsert_source(db, {"id": "x:user:ada", "platform": "x", "kind": "user", "person_id": who}),
            "update": lambda: persons.upsert(db, {"id": who, "canonical_name": "Ada Example", "aliases": [{"platform": "x", "alias": "ada_two"}], "external_ids": {"orcid": OTHER_ORCID}}, 1, update=True),
            "citation": lambda: db.execute("SELECT 1 FROM contents WHERE id = ?", (TEXTS[0],)).fetchone() is not None and persons.cited(db, who, TEXTS[0], "guest", 1.0, 1)}[way]()


def play(empty: sqlite3.Connection, steps: list[tuple]) -> None:
    db = copy_of(empty)
    try:
        known = persons._Known(db)
        records, log, refused = {p: known.person(p) for p in RECORDS}, Log(db), False
        for n, (what, *how) in enumerate(steps):
            so_far, before = steps[:n + 1], stored(db)
            if what == "text":
                tried(tell, db, how[0], **how[1])
            elif what == "merge":
                tried(person_merge.merge, db, *how, None, "owner")
            elif what == "source":
                with_a_source(db, *how)
            elif what == "forget":
                log.forget(*how)
            elif what == "by hand":
                got = tried(by_hand, db, *how)
                assert isinstance(got, (CliError, bool)) or "proposed" not in got, f"PPL-R5: {got}"
            else:
                asked = db.execute("SELECT * FROM person_reviews ORDER BY id").fetchall()
                if not asked:
                    continue
                r, (answer, who) = asked[how[0] % len(asked)], how[1]
                about = json.loads(r["said_json"])
                linked = {m["id"]: m["person_id"] for m in db.execute("SELECT id, person_id FROM mentions WHERE person_id IS NOT NULL")}
                before_answers = db.execute("SELECT COUNT(*) FROM person_decisions").fetchone()[0]
                alone = what == "agent" and answer == "new" and r["status"] == "open" and may_be_alone(db, r)
                got = tried(agent if what == "agent" else owner, db, r["id"], answer, who if answer in ("same", "not-same") else None)
                now = db.execute("SELECT * FROM person_reviews WHERE id = ?", (r["id"],)).fetchone()
                refused = refused or answer == "not-same" and not isinstance(got, CliError)
                rows = db.execute("SELECT * FROM person_decisions ORDER BY id").fetchall()
                if isinstance(got, CliError):
                    assert len(rows) == before_answers and stored(db) == before, f"PPL-R5: refused, and yet something is stored: {so_far}"
                elif what == "agent":
                    if len(rows) > before_answers:
                        assert (rows[-1]["answer"] == "new") == alone, f"PPL-R6: {dict(rows[-1])} for {about}, alone: {alone}; {so_far}"
                    if got["answer"] == "owner":
                        assert stored(db) == before and now["status"] == "owner", f"PPL-R5: a proposal changes nothing, and waits: {so_far}"
                else:
                    if answer == "reopen":
                        assert (lost := taken_too_much(db, linked, records)) == [], f"PPL-R4: it still holds, and yet it is gone: {lost}; {so_far}"
                    else:
                        assert (got["by"], got["answer"]) == ("owner", answer) and rows[-1]["by"] == "owner" or len(rows) == before_answers, f"PPL-R7: {got}; {so_far}"
                        assert db.execute("SELECT 1 FROM person_decisions WHERE review_id = ? AND by = 'owner' AND answer = ? AND removed_at IS NULL", (r["id"], answer.replace("-", "_"))).fetchone(), f"PPL-R7: {so_far}"
            log.look()
            assert (wrong := without_a_reason(db, records, log)) == [], f"PPL-R4: {wrong}; {so_far}"
            assert refused or db.execute("SELECT 1 FROM person_aliases WHERE platform = 'x' AND alias_key = 'ben_s'").fetchone(), f"PPL-R4: the account of a record is gone: {so_far}"
            waiting = db.execute("SELECT r.id, r.status, COUNT(*) AS n FROM person_decisions d JOIN person_reviews r ON r.id = d.review_id WHERE d.proposed IS NOT NULL AND d.removed_at IS NULL GROUP BY r.id").fetchall()
            assert all(w["n"] == 1 and w["status"] != "open" for w in waiting), f"PPL-R5: {[tuple(w) for w in waiting]}; {so_far}"
    finally:
        db.close()


ACCOUNT = ("text", TEXTS[2], TWO)


# The owner answers by the name, and then the same text gives the same account another name.
RENAMED = [("text", TEXTS[0], {"name": "Ada Example"}), ("text", TEXTS[0], TWO), ("owner", 1, ("same", "ada-example")),
           ("text", TEXTS[0], {"name": "A. Example", "platform": "x", "handle": "ada_two", "registry": {"orcid": OTHER_ORCID}})]
TAKEN_BACK = ("reopen", ""), ("not-same", "ada-example")
SAYS_YES = ("owner", 1, ("same", "ada-example"))
# What changes after the owner's answer, so that the question and a text that was linked by it do not say the same any more.
CHANGED = {
    "another handle under the same number": [("text", TEXTS[2], {**TWO, "account_id": "7"}), SAYS_YES, ("text", TEXTS[0], TWO),
                                             ("text", TEXTS[1], {"name": "Ada Example", "platform": "x", "handle": "ada_new", "account_id": "7", "registry": {"orcid": OTHER_ORCID}})],
    "another name in a linked text": [("text", TEXTS[0], {"name": "Ada Example"}), SAYS_YES, ("text", TEXTS[0], TWO), ("text", TEXTS[0], {**TWO, "name": "A. Example"})],
    "a source for a text that had none": [("text", TEXTS[2], {"name": "Ada Example"}), SAYS_YES, ("source", TEXTS[2])],
    "another text was forgotten": [("text", TEXTS[0], TWO), SAYS_YES, ("text", TEXTS[1], {"name": "Ada Example"}), ("text", TEXTS[3], {**TWO, "name": "A. Example"}), ("forget", TEXTS[0])],
    "a record got the new handle of the account": [("text", TEXTS[2], {**TWO, "account_id": "7"}), SAYS_YES, ("text", TEXTS[1], {"name": "Ada Example", "platform": "x", "handle": "ada_new", "account_id": "7"}),
                                                   ("by hand", "new alias", "ada-example")],
    "an agent gave another reason for its appearance": [("text", TEXTS[0], TWO), SAYS_YES, ("by hand", "appearance", "ada-example")],
    "an agent has doubted its appearance": [("text", TEXTS[0], TWO), SAYS_YES, ("by hand", "not their appearance", "ada-example")]}


def test_ppl_r4_to_r7_any_calls_of_agents_and_of_the_owner(empty):
    fixed = [
        [ACCOUNT, ("owner", 1, ("same", "ada-example")), ("by hand", "link", "ada-example"), ("owner", 1, ("reopen", ""))],
        [ACCOUNT, ("owner", 1, ("same", "ada-example")), ("text", TEXTS[3], {"name": "A. Example", "platform": "x", "handle": "ada_two", "registry": {"orcid": OTHER_ORCID}}),
         ("text", TEXTS[0], {"name": "Ada Example", "registry": {"orcid": OTHER_ORCID}}), ("owner", 1, ("reopen", ""))],
        [ACCOUNT, ("agent", 1, ("new", "")), ("owner", 1, ("same", "ben-sample")), ("owner", 1, ("same", "ada-example")), ("owner", 1, ("no-person", ""))],
        [("by hand", "not their link", "ada-example"), ("text", TEXTS[0], {"name": "Ada Example", "platform": "x", "handle": "ada"}), ("agent", 1, ("new", ""))],
        [("by hand", "source", "ada-example"), ("owner", 1, ("same", "ada-example")), ("by hand", "alias", "ada-example"), ("owner", 1, ("reopen", ""))],
        [("text", TEXTS[0], {"name": "Ada Example"}), ("text", TEXTS[0], {"name": "Ada Example", "registry": {"orcid": ORCID}}), ("agent", 1, ("new", "ada-example"))],
        # The owner's answer explains the iD that an agent then writes into the record, and with the answer it goes.
        [("text", TEXTS[0], {"name": "Ada Example", "registry": {"orcid": OTHER_ORCID}}), ("owner", 1, ("same", "ada-example-2")), ("by hand", "update", "ada-example-2"), ("owner", 1, ("reopen", ""))],
        # A text that waits names her page and the account of the question, so the question is not free.
        [("text", TEXTS[0], {"name": "A. Example", "platform": "x", "handle": "ada_two", "registry": {"orcid": OTHER_ORCID}}),
         ("text", TEXTS[0], {"name": "Ada Example", "platform": "x", "handle": "ada_two", "account_id": "7", "links": ["https://ada.example/"]}), ("agent", 1, ("new", "")), ("agent", 2, ("new", ""))],
        *([*steps, ("owner", 1, answer)] for steps in (RENAMED, *CHANGED.values()) for answer in TAKEN_BACK)]

    def history(steps: list[tuple]) -> None:
        play(empty, steps)

    every(st.tuples(histories()), *((steps,) for steps in fixed), at_once=1)(history)()


@pytest.mark.parametrize("answer", TAKEN_BACK, ids=lambda a: a[0])
@pytest.mark.parametrize("way", CHANGED)
def test_ppl_r4_what_the_owner_takes_back_is_gone_whole(empty, way, answer):
    play(empty, [*CHANGED[way], ("owner", 1, answer)])


@pytest.mark.parametrize("answer", TAKEN_BACK, ids=lambda a: a[0])
@pytest.mark.parametrize("doubted", [False, True])
def test_ppl_r4_a_link_that_follows_an_answer_goes_with_it(db, doubted, answer):
    """The answer confirms the page of its account. An agent may doubt that page since, and the question is then why it was asked, no longer what it rests on."""
    rid = tell(db, TEXTS[2], **TWO)["review_id"]
    owner(db, rid, "same", "ada-example")
    page = {"person_id": "ada-example", "url": "https://x.com/ada_two", "kind": "social", "evidence": "they say so", "quote": "ada_two"}
    assert persons.link_add(db, {**page, "match_status": "confirmed", "ground": "page"}, 1)["match_status"] == "confirmed", "the owner has said whose account it is"
    if doubted:
        persons.link_add(db, {**page, "match_status": "rejected", "ground": "name"}, 1)
        assert db.execute("SELECT match_status FROM person_links WHERE url = ?", (page["url"],)).fetchone()[0] == "confirmed", "a doubt changes nothing by itself"
    owner(db, rid, answer[0], answer[1] or None)
    assert db.execute("SELECT match_status FROM person_links WHERE url = ?", (page["url"],)).fetchone()[0] != "confirmed", "PPL-R4: nothing speaks for it any more"
    assert db.execute("SELECT 1 FROM person_aliases WHERE alias_key = 'ada_two'").fetchone() is None


# A text that proves itself whose it is: no answer is behind it, nor behind what it brings.
PROVEN = ("text", TEXTS[1], {**TWO, "registry": {"orcid": ORCID}})
SPEAKS, NOT_THEM = ("by hand", "appearance", "ada-example"), ("owner", 1, ("not-same", "ada-example"))
GOES = {
    "an account that the text states": [PROVEN, ("by hand", "alias", "ada-example"), SPEAKS, NOT_THEM],
    "a page of that account": [PROVEN, ("by hand", "link", "ada-example"), SPEAKS, NOT_THEM],
    "that page, doubted since": [PROVEN, ("by hand", "link", "ada-example"), ("by hand", "not their link", "ada-example"), SPEAKS, NOT_THEM],
    "another text with that account": [PROVEN, ("text", TEXTS[3], {**TWO, "name": "A. Example"}), SPEAKS, NOT_THEM],
    "all of it, when the text is nobody's": [PROVEN, ("by hand", "link", "ada-example"), SPEAKS, ("owner", 1, ("no-person", ""))],
    "all of it, when the text is somebody else's": [PROVEN, ("text", TEXTS[0], {"name": "Ada Example"}), ("by hand", "link", "ada-example"), ("owner", 1, ("same", "ben-sample"))],
    "all of it, and it comes back only with proof": [PROVEN, ("by hand", "link", "ada-example"), SPEAKS, NOT_THEM, ("owner", 1, ("reopen", ""))],
    "a page that an answer about its account has confirmed, doubted since": [("by hand", "not their link", "ben-sample"), ("by hand", "alias", "ben-sample"), ("owner", 2, ("same", "ben-sample")),
                                                                            ("by hand", "not their link", "ben-sample"), ("owner", 2, ("reopen", ""))],
    "a text that only the first of two equal answers explains": [("text", TEXTS[1], {"name": "Ada Example"}), SAYS_YES, ("text", TEXTS[0], {"name": "Ada Example", "platform": "x", "account_id": "7"}),
                                                                 ("text", TEXTS[0], {"name": "Ada Example", "registry": {"orcid": OTHER_ORCID}}), SAYS_YES]}


@pytest.mark.parametrize("what", GOES)
def test_ppl_r4_what_a_text_has_brought_goes_with_it(empty, what):
    play(empty, GOES[what])


@pytest.mark.parametrize("who, own, other", [("ada-example", TWO, {**TWO, "name": "A. Example", "registry": {"orcid": ORCID}}), ("ben-sample", {"name": "Ben Sample", "platform": "x", "handle": "ben_s"}, None)], ids=["another text proves it", "it is in the record"])
def test_ppl_r4_what_a_text_did_not_bring_alone_stays(empty, who, own, other):
    """Another text that proves itself states the account, too, or the record had it before: only the text goes."""
    db = copy_of(empty)
    try:
        one, page = tell(db, TEXTS[1], **{**own, **({"registry": {"orcid": ORCID}} if other else {})}), f"https://x.com/{own['handle']}"
        assert one["person_id"] == who
        added = persons.link_add(db, {"person_id": who, "url": page, "kind": "social", "match_status": "confirmed", "evidence": "they say so", "quote": own["handle"], "ground": "page"}, 1)
        assert added["match_status"] == "confirmed"
        two = tell(db, TEXTS[3], **other) if other else None
        rid = persons.add_appearance(db, {"person_id": who, "content_id": TEXTS[0], "role": "guest", "evidence": "they say so"}, 1)["review_id"]
        owner(db, rid, "not-same", who)
        whose = dict(db.execute("SELECT id, person_id FROM mentions").fetchall())
        assert whose == {one["mention_id"]: None, **({two["mention_id"]: who} if two else {})}
        assert db.execute("SELECT match_status FROM person_links WHERE url = ?", (page,)).fetchone()[0] == "confirmed"
        assert db.execute("SELECT person_id FROM person_aliases WHERE platform = 'x' AND alias = ?", (own["handle"],)).fetchone()[0] == who
        if two:  # and from now on it goes with the other one
            owner(db, persons.add_appearance(db, {"person_id": who, "content_id": TEXTS[3], "role": "guest", "match_status": "rejected", "evidence": "they say so", "quote": "A. Example", "ground": "name"}, 1)["review_id"], "not-same", who)
            assert db.execute("SELECT match_status FROM person_links WHERE url = ?", (page,)).fetchone()[0] != "confirmed" and not db.execute("SELECT 1 FROM person_aliases WHERE alias = 'ada_two'").fetchone()
    finally:
        db.close()


# What holds without the answer that is taken back: `who` is still linked to the texts named here.
STAYS = {
    "the text proves it itself": ([("text", TEXTS[0], TWO), SAYS_YES, ("text", TEXTS[1], {**TWO, "registry": {"orcid": ORCID}})], TEXTS[1]),
    "it states the account of her page": ([("text", TEXTS[0], {"name": "Ada Example"}), SAYS_YES, ("text", TEXTS[1], {"name": "Ada Example", "platform": "x", "handle": "ada", "links": ["https://ada.example"]})], TEXTS[1]),
    "another answer about its account holds": ([("text", TEXTS[0], {"name": "Ada Example"}), ("text", TEXTS[2], TWO), SAYS_YES, ("owner", 2, ("same", "ada-example"))], TEXTS[2]),
    "another answer has linked it, and its handle is another one by now": ([("text", TEXTS[0], {"name": "Ada Example"}), ("text", TEXTS[2], {**TWO, "account_id": "7"}), SAYS_YES, ("owner", 2, ("same", "ada-example")),
                                                                          ("text", TEXTS[2], {"name": "A. Example", "platform": "x", "handle": "ada_new", "account_id": "7"})], TEXTS[2]),
    "another answer has linked it, and its name is another one by now": ([("text", TEXTS[0], {"name": "Ada Example"}), ("text", TEXTS[1], {"name": "A. Example"}), SAYS_YES, ("owner", 2, ("same", "ada-example")),
                                                                        ("text", TEXTS[1], {**TWO, "name": "A. Example"}), ("text", TEXTS[1], TWO)], TEXTS[1])}


@pytest.mark.parametrize("why", STAYS)
def test_ppl_r4_what_does_not_rest_on_the_answer_stays(empty, why):
    steps, content_id = STAYS[why]
    db = copy_of(empty)
    try:
        for what, *how in steps:
            tell(db, how[0], **how[1]) if what == "text" else owner(db, how[0] + 1, *how[1])
        whose = lambda: [r[0] for r in db.execute("SELECT person_id FROM mentions WHERE content_id = ?", (content_id,))]  # noqa: E731
        linked = whose()
        assert linked and set(linked) == {"ada-example"}
        assert not isinstance(owner(db, 2, "reopen"), CliError) and whose() == linked, f"PPL-R4: it still holds: {why}"
        said = json.loads(db.execute("SELECT said_json FROM mentions WHERE content_id = ?", (content_id,)).fetchone()[0])
        account = persons._Subject(evidence.mention(**{k: said[k] for k in ("platform", "handle", "account_id") if k in said}), None)
        assert persons._Known(db).tied(account) == ["ada-example"], "and its account is still hers"
        assert db.execute("SELECT COUNT(*) FROM person_aliases WHERE alias_key = 'ben_s'").fetchone()[0] == 1
    finally:
        db.close()


@pytest.mark.parametrize("answer,who", TAKEN_BACK)
def test_ppl_r4_another_name_in_a_later_text_leaves_no_link_behind(db, answer, who):
    """The question keeps the name that it was asked with and takes the new id, so what the owner takes back frees every text that their answer has linked."""
    for _, content_id, said in (RENAMED[0], RENAMED[1]):
        rid = tell(db, content_id, **said)["review_id"]
    owner(db, rid, "same", "ada-example")
    assert db.execute("SELECT COUNT(*) FROM mentions WHERE person_id = 'ada-example'").fetchone()[0] == 2
    assert tell(db, RENAMED[3][1], **RENAMED[3][2])["review_id"] == rid
    asked = json.loads(db.execute("SELECT said_json FROM person_reviews WHERE id = ?", (rid,)).fetchone()[0])
    assert (asked["name"], asked["handle"], asked["registry"]) == ("Ada Example", "ada_two", {"orcid": OTHER_ORCID})
    owner(db, rid, answer, who or None)
    assert db.execute("SELECT COUNT(*) FROM mentions WHERE person_id IS NOT NULL").fetchone()[0] == 0
    assert tell(db, TEXTS[0], name="A. Example")["review_id"] != rid, "the new name alone is a question of its own"


def test_ppl_r4_a_question_without_a_name_takes_one(db):
    rid = tell(db, TEXTS[0], platform="x", handle="ada_two")["review_id"]
    assert tell(db, TEXTS[1], **TWO)["review_id"] == rid
    assert json.loads(db.execute("SELECT said_json FROM person_reviews WHERE id = ?", (rid,)).fetchone()[0])["name"] == "Ada Example"


# --- the examples of `logic.json` -----------------------------------------------------------------------------------------------------------

def links(db: sqlite3.Connection, pid: str) -> int:
    return sum(db.execute(f"SELECT COUNT(*) FROM {table} WHERE person_id = ? AND {what}", (pid,)).fetchone()[0]
               for table, what in (("mentions", "1"), ("person_links", "match_status = 'confirmed' AND url <> 'https://ada.example'"), ("person_appearances", "match_status = 'confirmed'"), ("person_aliases", "platform <> ''"), ("contents", "1"), ("sources", "1")))


SAME = {"reason": "they say so", "quote": "ada_two", "ground": "page"}
WAYS = {
    "review decide": lambda db: agent(db, tell(db, TEXTS[2], **TWO)["review_id"], "same", "ada-example"),
    "person link add": lambda db: persons.link_add(db, {"person_id": "ada-example", "url": "https://x.com/ada_two", "kind": "social", "evidence": "they say so", "quote": "ada_two", "ground": "page"}, 1),
    "person alias add": lambda db: persons.alias_add(db, "ada-example", "ada_two", "x", run_id=1, **SAME),
    "person appearance add": lambda db: persons.add_appearance(db, {"person_id": "ada-example", "content_id": TEXTS[0], "role": "guest", "match_status": "confirmed", "evidence": "they say so", "quote": "One", "ground": "detail"}, 1),
}


@pytest.mark.parametrize("way", WAYS)
def test_ppl_r4_an_agents_same_links_nothing_and_the_owners_does(db, way):
    got = WAYS[way](db)
    rid = got["review_id"]
    assert links(db, "ada-example") == 0, f"PPL-R4: {way} linked something"
    assert got.get("status") == "owner" or got["match_status"] == "needs_review" and not got.get("added"), f"what is stored is what it says: {got}"
    assert db.execute("SELECT status FROM person_reviews WHERE id = ?", (rid,)).fetchone()[0] == "owner"
    assert [d["proposed"] for d in db.execute("SELECT * FROM person_decisions WHERE review_id = ?", (rid,))] == ["same"], f"PPL-R5: {way}"
    owner(db, rid, "same", "ada-example")
    assert links(db, "ada-example") >= 1, f"PPL-R4: the owner's word links, {way}"
    persons.decide(db, rid, "reopen", "I was wrong", by="owner")
    assert links(db, "ada-example") == 0, f"PPL-R4: a link without a decision after `reopen`, {way}"


@pytest.mark.parametrize("way", [w for w in WAYS if w != "review decide"])
def test_a_reason_without_a_quote_or_a_ground_only_opens_the_question(db, way):
    calls = {"person link add": lambda: persons.link_add(db, {"person_id": "ada-example", "url": "https://x.com/ada_two", "kind": "social", "evidence": "they say so", "quote": "ada_two"}, 1),
             "person alias add": lambda: persons.alias_add(db, "ada-example", "ada_two", "x", run_id=1, reason="they say so", quote="ada_two"),
             "person appearance add": lambda: persons.add_appearance(db, {"person_id": "ada-example", "content_id": TEXTS[0], "role": "guest", "evidence": "they say so", "ground": "detail"}, 1)}
    got = calls[way]()
    assert got["match_status"] == "needs_review" and db.execute("SELECT status FROM person_reviews WHERE id = ?", (got["review_id"],)).fetchone()[0] == "open"
    assert db.execute("SELECT COUNT(*) FROM person_decisions WHERE review_id = ?", (got["review_id"],)).fetchone()[0] == 0


def test_ppl_r5_the_second_agent_is_refused(db):
    rid = tell(db, TEXTS[0], name="Ada Example")["review_id"]
    before = stored(db)
    first = agent(db, rid, "same", "ada-example", run=1)
    assert (first["answer"], first["proposed"], first["status"], first["ground"]) == ("owner", "same", "owner", "detail")
    assert agent(db, rid, "same", "ada-example", run=2) == first, "the same answer again gives the same reply"
    for answer, who in (("new", None), ("same", "ben-sample"), ("owner", None)):
        assert tried(agent, db, rid, answer, who, run=2).code == "CONFLICT", f"PPL-R5: {answer} {who}"
    assert db.execute("SELECT COUNT(*) FROM person_decisions WHERE review_id = ? AND proposed IS NOT NULL", (rid,)).fetchone()[0] == 1 and stored(db) == before


def test_ppl_r6_equal_name_and_employer_an_own_record(db):
    asked = tell(db, TEXTS[0], name="Ada Example", affiliation="Fabrikam")
    assert asked["candidates"][0]["points"] == 35
    got = agent(db, asked["review_id"], "new")
    assert (got["answer"], got["status"], got["person_id"]) == ("new", "settled", "ada-example-3"), f"PPL-R6: {got}"


def test_ppl_r6_a_tied_person_whom_the_question_does_not_show(db):
    """Eleven others of the same name have more points; the page of the last one links to the account."""
    for i in range(11):
        persons.upsert(db, {"id": f"ada-other-{i:02}", "canonical_name": "Ada Example", "affiliation": f"Contoso Research {i}"}, 1)
    db.execute("UPDATE persons SET affiliation = 'Contoso Research' WHERE id GLOB 'ada-other-*'")
    db.execute("UPDATE persons SET canonical_name = 'Zoe Other' WHERE id = 'ada-example'")
    for table in ("person_names", "person_aliases", "name_words"):
        db.execute(f"DELETE FROM {table} WHERE person_id = 'ada-example'")
    db.execute("DELETE FROM person_names WHERE person_id = 'ada-example'")
    rid = tell(db, TEXTS[2], name="Ada Example", platform="x", handle="ada_new", affiliation="Contoso Research", links=["https://ada.example"])["review_id"]
    shown = [c["who"] for c in persons.review_list(db)["reviews"][0]["candidates"]]
    assert len(shown) == 10 and "ada-example" not in shown
    got = agent(db, rid, "new")
    assert got["answer"] == "owner" and got["proposed"] == "new", f"PPL-R6: {got}"


def test_ppl_r6_after_the_owners_same_a_second_text_opens_the_question(db):
    rid = tell(db, TEXTS[0], name="Ada Example")["review_id"]
    owner(db, rid, "same", "ada-example")
    db.execute("UPDATE person_reviews SET status = 'open' WHERE id = ?", (rid,))
    got = agent(db, rid, "new")
    assert got["answer"] == "owner" and db.execute("SELECT person_id FROM mentions").fetchone()[0] == "ada-example", f"PPL-R6: {got}"


def test_ppl_r7_the_same_answer_of_both_is_two_decisions_and_one_person(db):
    rid = tell(db, TEXTS[0], name="Ada Example")["review_id"]
    made = agent(db, rid, "new")["person_id"]
    got = owner(db, rid, "new")
    assert (got["by"], got["person_id"]) == ("owner", made), f"PPL-R7: {got}"
    assert [d["by"] for d in db.execute("SELECT by FROM person_decisions WHERE review_id = ? ORDER BY id", (rid,))] == ["agent", "owner"]
    assert db.execute("SELECT COUNT(*) FROM persons WHERE canonical_name = 'Ada Example'").fetchone()[0] == 3


def test_an_agent_says_not_the_same_about_one_appearance_or_one_link_only(db):
    rid = tell(db, TEXTS[0], name="Ada Example")["review_id"]
    assert tried(persons.decide, db, rid, "not-same", "r", "Ada Example", person="ada-example", ground="name").code == "USAGE"
    row = persons.add_appearance(db, {"person_id": "ada-example", "content_id": TEXTS[1], "role": "guest"}, 1)
    before = stored(db)
    got = persons.decide(db, row["review_id"], "not-same", "another one", "Two", person="ada-example", ground="not-true")
    assert (got["answer"], got["proposed"], got["status"]) == ("owner", "not-same", "owner") and stored(db) == before
    assert owner(db, row["review_id"], "not-same", "ada-example")["status"] == "settled"


def test_a_ground_belongs_to_its_answer(db):
    rid = tell(db, TEXTS[0], name="Ada Example")["review_id"]
    for answer, who, ground in (("same", "ada-example", None), ("same", "ada-example", "name"), ("new", None, "page"), ("no-person", None, "other-id"), ("owner", None, "page"), ("new", None, "because")):
        got = tried(persons.decide, db, rid, answer, "r", "Ada Example", person=who, ground=ground)
        assert got.code == "VALIDATION_ERROR" and got.details[0]["path"] == "/ground", f"{answer} with {ground}"
    assert persons.decide(db, rid, "owner", "I do not know")["status"] == "owner"


# --- a proposal is no decision, wherever decisions are read ------------------------------------------------------------------------------------

def test_a_proposal_goes_with_a_merge_and_comes_back_and_decides_nothing(db):
    rid = tell(db, TEXTS[0], name="Ada Example")["review_id"]
    agent(db, rid, "same", "ada-example")
    before = stored(db)
    done = person_merge.merge(db, "ada-example", "ben-sample", None, "owner")
    assert persons.proposal(db, rid)["person_id"] == "ben-sample", "whom it names now"
    assert db.execute("SELECT person_id FROM mentions").fetchone()[0] is None and persons._Known(db).decisions(persons._Subject({"name": "Ada Example"}, SHOW)) == []
    assert db.execute("SELECT COUNT(*) FROM person_decisions WHERE answer = 'same' AND review_id = ?", (rid,)).fetchone()[0] == 0
    person_merge.undo(db, done["merge_id"], None, "owner")
    assert persons.proposal(db, rid)["person_id"] == "ada-example" and stored(db) == before


# --- what stands around a name -----------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text,said,want", [
    ("I met Ada Example in Oslo.", {"name": "Ada Example"}, "I met Ada Example in Oslo."), ("今天安娜例子来了。", {"name": "安娜例子"}, "今天安娜例子来了。"), ("Адa Пример говорит", {"name": "Пример"}, "Адa Пример говорит"),
    ("Nobody we know.", {"name": "Ada Example"}, None), ("", {"name": "Ada Example"}, None), ("Said @ada_two today", {"name": "Ada Example", "handle": "ada_two"}, "Said @ada_two today"),
    ("Canada Example", {"name": "Ada Example"}, None), ("Ada\n  Example\there", {"name": "Ada Example"}, "Ada Example here"), ("By Ada Example.", {"name": "Example, Ada"}, "By Ada Example."), ("x", {}, None)])
def test_the_words_around_a_name(text, said, want):
    assert persons.around(text, said) == want


def test_the_words_around_a_name_are_whole_words_and_300_characters_at_most():
    def cut(before: list[int], after: list[int], name: str) -> None:
        text = " ".join([*("a" * n for n in before), name, *("b" * n for n in after)])
        got = persons.around(text, {"name": name})
        assert got is not None and got in text and len(got) <= 300 and (name in got or len(name) > 300) and (len(text) > 300 or got == text), f"{before} {after}: {got}"
        if len(name) < 300 and max([*before, *after], default=0) < 40:
            assert set(got.replace(name, " ").split()) <= set(text.split()), "whole words"
    every(st.tuples(st.lists(st.integers(1, 30) | st.just(500), max_size=30), st.lists(st.integers(1, 30) | st.just(500), max_size=30), st.sampled_from(["Ada Example", "Z" * 299, "Z" * 400])))(cut)()


def test_a_question_shows_the_text_around_the_name_and_whom_it_names_beside_them(db):
    db.execute("INSERT INTO content_segments (content_id, seq, kind, locator_json, text) VALUES (?, 0, 'text', '{}', 'Hello. Today Ada Example talks about bonds.')", (TEXTS[0],))
    db.execute("UPDATE contents SET extra_json = '{\"topics\": [\"Bonds\", 3]}', description = 'With Ada Example' WHERE id IN (?, ?)", TEXTS[:2])
    persons.match(db, 1, given=[{"content_id": TEXTS[0], "role": "guest", "name": "Ada Example"}, {"content_id": TEXTS[0], "role": "host", "name": "Zoe Other"}, *({"content_id": TEXTS[0], "role": "guest", "name": f"Guest Number{chr(97 + i)}"} for i in range(12))])
    tell(db, TEXTS[1], name="Ada Example")
    q = next(q for q in persons.review_list(db)["reviews"] if q["mention"].get("name") == "Ada Example")
    by_text = {e["content_id"]: e["text"] for e in q["examples"]}
    assert by_text[TEXTS[1]] == {"title": "Two", "around": "With Ada Example", "topics": ["Bonds"]}, "without a text the description"
    first = by_text[TEXTS[0]]
    assert first["around"] == "Hello. Today Ada Example talks about bonds." and first["others"][0] == "Zoe Other" and len(first["others"]) == 8 and "Ada Example" not in first["others"]
    for quote in ("talks about bonds", "Zoe Other"):
        persons._must_quote(db, db.execute("SELECT * FROM person_reviews WHERE id = ?", (q["id"],)).fetchone(), quote, None)
