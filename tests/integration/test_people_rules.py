"""Whom a text means, on the real tables: PPL-R1 to PPL-R3 of `logic.json`. `evidence.judge` alone is tested in `tests/unit/test_evidence.py`,
the commands, the terminal and two processes at once in `test_people_review.py`. Every person, account and id here is invented."""

from __future__ import annotations

import sqlite3
from typing import Any

import pytest
from hypothesis import strategies as st

from fsh.core import content, evidence, migrations, person_merge, persons
from fsh.core.output import CliError
from logic.every import every

ORCID, OTHER_ORCID = "0099-0000-0000-0011", "0099-0000-0000-0038"
SHOW = "podcast:show:one"
TEXTS = ("podcast:one:1", "podcast:one:2", "bluesky:post:3", "web:page:4")


@pytest.fixture(scope="module")
def empty():
    """All migrations (they leave a run), two texts of one show, a post and a page."""
    db = sqlite3.connect(":memory:", isolation_level=None)
    db.row_factory = sqlite3.Row
    migrations.migrate(db)
    db.execute("INSERT INTO sources (id, platform, kind) VALUES (?, 'podcast', 'show')", (SHOW,))
    db.execute("INSERT INTO sources (id, platform, kind) VALUES ('x:user:ada_x', 'x', 'user')")
    db.executemany("INSERT INTO contents (id, platform, content_type, url, title, source_id, process_status) VALUES (?, ?, ?, ?, ?, ?, 'new')", [
        (TEXTS[0], "podcast", "podcast_episode", "https://one.example/1", "One", SHOW), (TEXTS[1], "podcast", "podcast_episode", "https://one.example/2", "Two", SHOW),
        (TEXTS[2], "bluesky", "post", "https://bsky.app/profile/a/post/3", "Three", None), (TEXTS[3], "web", "article", "https://page.example/4", "Four", None)])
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


def person(pid: str, name: str, **more: Any) -> dict[str, Any]:
    return {"id": pid, "canonical_name": name, **more}


def tell(db: sqlite3.Connection, content_id: str, **said: Any) -> dict[str, Any]:
    """A mention as the source or the agent states it, matched."""
    return persons.match(db, 1, given=[{"content_id": content_id, "role": "guest", **said}])[0]


def tried(call: Any, *args: Any, **kw: Any) -> Any:
    try:
        return call(*args, **kw)
    except CliError as e:
        return e


# --- PPL-R1: in the database as in the pure rule -------------------------------------------------------------------------------------

NAME = st.sampled_from(["Ada Example", "Example, Ada", "A. Example", "Áda Example", "Ada Newname", "Ben Sample", "Benjamin Sample", "Łuk Müller", "Luk Mueller"])
FIRM = st.none() | st.sampled_from(["Fabrikam", "Fabrikam Inc.", "Contoso Research"])
HANDLE = st.sampled_from(["ada", "@Ada", "ben_s", "luk"])
PLATFORM = st.sampled_from(["x", "twitter", "bluesky"])
REGISTRY = st.fixed_dictionaries({}, optional={"orcid": st.sampled_from([ORCID, OTHER_ORCID]), "openalex": st.sampled_from(["A1", "A2"])})
RECORD = st.fixed_dictionaries({"name": NAME, "firm": FIRM, "ids": REGISTRY, "handle": st.none() | st.tuples(PLATFORM, HANDLE), "page": st.sampled_from([None, None, "https://ada.example", "https://x.com/ada"]), "site": st.booleans()})
SAID = st.fixed_dictionaries({"name": st.none() | NAME, "affiliation": FIRM, "registry": REGISTRY, "account": st.none() | st.tuples(PLATFORM, st.sampled_from([None, "1", "2"]), HANDLE),
                              "links": st.sampled_from([[], [], ["https://ada.example/"], ["https://ben.example"]])})
SCENE = st.tuples(st.lists(RECORD, min_size=1, max_size=3), st.lists(st.tuples(st.sampled_from(TEXTS), SAID), min_size=1, max_size=4))
OF_ITSELF = ("same account on", "same ORCID iD", "same company number", "a page of the person and the account link to each other")
DECIDED = "decided by the owner: they say so"  # the link to the page


@pytest.fixture(scope="module")
def scene(empty):
    def play(records: list[dict], texts: list[tuple]) -> None:
        db = copy_of(empty)
        try:
            db.execute("INSERT INTO contents (id, platform, content_type, url, title, links_json, process_status) VALUES (?, 'web', 'article', 'https://ada.example', 'Ada', '[\"https://x.com/ada\"]', 'new')", (persons.web_content_id("https://ada.example"),))
            given_by_the_owner: list[tuple[str, Any]] = []  # a person, and the account whose page is theirs as the owner says
            for i, r in enumerate(records):
                given = person(f"p{i}", r["name"], affiliation=r["firm"], external_ids=r["ids"], aliases=[{"platform": r["handle"][0], "alias": r["handle"][1]}] if r["handle"] else [])
                done = tried(persons.upsert, db, {k: v for k, v in given.items() if v is not None}, 1)
                if r["page"] and not isinstance(done, CliError):
                    asked = tried(persons.link_add, db, {"person_id": done["id"], "url": r["page"], "kind": "website", "evidence": "they say so"}, 1)
                    if not isinstance(asked, CliError) and "review_id" in asked:
                        persons.decide(db, asked["review_id"], "same", "they say so", person=done["id"], by="owner")
                        given_by_the_owner.append((done["id"], evidence.account_in(r["page"])))
            for content_id, said in texts:
                own = dict(zip(("platform", "account_id", "handle"), said["account"])) if said["account"] else {}
                m = evidence.mention(role="guest", name=said["name"], affiliation=said["affiliation"], registry=said["registry"], links=said["links"], **own)
                if not evidence.keys(m, content_id):
                    continue
                before = db.execute("SELECT person_id FROM mentions WHERE content_id = ? AND subject = ?", (content_id, evidence.keys(m, persons._place(db, content_id))[0])).fetchone()
                if before:  # merged with what the same subject said before: another mention than `m`
                    continue
                known = persons._Known(db)
                s = persons._Subject(m, persons._place(db, content_id), content_id)
                everybody = [known.seen(r[0], content_id) for r in db.execute("SELECT id FROM persons ORDER BY id")]
                beside, topics = persons._around(db, content_id, m)
                want = evidence.judge(m, everybody, beside=beside, topics=topics)
                got = tell(db, content_id, **{k: v for k, v in m.items() if k != "role"})
                if got.get("proof") == [DECIDED]:  # not by itself: the owner has answered about just this account, also when somebody else is known to have it
                    assert any(pid == got["person_id"] and evidence.same_account(evidence.account(m), a) for pid, a in given_by_the_owner), f"PPL-R1: linked by an answer about something else: {got}"
                    continue
                assert got["status"] == want.status and got.get("person_id") == want.person, f"PPL-R1: the database says {got}, the rule says {want}"
                assert want.status == "linked" or [c["who"] for c in got.get("candidates", [])] == [c.id for c in want.candidates], f"PPL-R1: not all are shown: {got}, {want}"
            for r in db.execute("SELECT * FROM mentions WHERE person_id IS NOT NULL"):
                assert r["proof"].startswith((*OF_ITSELF, DECIDED)), f"PPL-R1: linked by itself without proof: {dict(r)}"
            for r in db.execute("SELECT * FROM person_appearances WHERE match_status = 'confirmed'"):
                assert r["evidence"].startswith((*OF_ITSELF, DECIDED)), f"PPL-R1: an appearance without proof: {dict(r)}"
        finally:
            db.close()
    return play


def test_ppl_r1_the_database_links_what_the_rule_links(scene):
    ada = {"name": "Ada Example", "firm": "Fabrikam", "ids": {}, "handle": None, "page": "https://ada.example", "site": True}
    said = {"name": "Ada Example", "affiliation": "Fabrikam", "registry": {}, "account": ("x", None, "elsewhere"), "links": ["https://ada.example/"]}
    every(SCENE, ([ada], [(TEXTS[0], said)]), ([{**ada, "ids": {"orcid": ORCID}}], [(TEXTS[0], {**said, "account": None, "registry": {"orcid": ORCID}})]),
          ([ada], [(TEXTS[0], {**said, "name": "Cleo Invented", "affiliation": None})]),  # only the address speaks for her
          ([{**ada, "handle": ("x", "ada"), "page": None}, {**ada, "name": "Ben Sample", "page": "https://x.com/ada"}], [(TEXTS[0], {**said, "name": None, "account": ("x", None, "ada"), "links": []})]), at_once=1)(scene)()


def test_ppl_r1_allowed_the_same_orcid_and_refused_55_points(db):
    persons.upsert(db, person("ada-example", "Ada Example", affiliation="Fabrikam", external_ids={"orcid": ORCID}), 1)
    site = persons.link_add(db, {"person_id": "ada-example", "url": "https://ada.example", "kind": "website", "evidence": "the site says who writes it"}, 1)
    persons.decide(db, site["review_id"], "same", "she told me", person="ada-example", by="owner")
    got = tell(db, TEXTS[0], name="A. Example", registry={"orcid": f"https://orcid.org/{ORCID}"})
    assert (got["status"], got["person_id"], got["proof"]) == ("linked", "ada-example", ["same ORCID iD"]), f"PPL-R1: {got}"
    got = tell(db, TEXTS[2], name="Ada Example", affiliation="Fabrikam", platform="bluesky", handle="ada", links=["https://ada.example/"])
    assert (got["status"], got["candidates"][0]["points"]) == ("review", 55), f"PPL-R1: {got}"
    assert db.execute("SELECT person_id FROM mentions WHERE id = ?", (got["mention_id"],)).fetchone()[0] is None, "PPL-R1: 55 points are no proof"


@pytest.mark.parametrize("call", [
    lambda db: persons.add_appearance(db, {"person_id": "ada-example", "content_id": TEXTS[0], "role": "guest", "match_confidence": 1.0, "match_status": "confirmed", "evidence": "the same name"}, 1),
    lambda db: persons.add_appearance(db, {"person_id": "ada-example", "source_id": "x:user:ada_x", "role": "owner", "match_confidence": 1.0, "evidence": "the same name"}, 1),
    lambda db: persons.link_add(db, {"person_id": "ada-example", "url": "https://x.com/ada_x", "kind": "social", "confidence": 1.0, "match_status": "confirmed", "evidence": "the same name"}, 1),
    lambda db: persons.alias_add(db, "ada-example", "@ada_x", "x", run_id=1),
    lambda db: content.upsert_source(db, {"id": "x:user:ada_x", "platform": "x", "kind": "user", "person_id": "ada-example"}),
    lambda db: content.upsert_source(db, {"id": "rss:feed:1", "title": "Ada Example", "person_id": "ada-example"}),
    lambda db: persons.upsert(db, person("ada-example", "Ada Example", aliases=[{"platform": "x", "alias": "ada_x"}], external_ids={"orcid": ORCID}), 1, update=True),
    lambda db: persons.cited(db, "ada-example", TEXTS[0], "guest", 1.0, 1)], ids=["appearance", "owner", "link", "alias", "source", "feed", "update", "citation"])
def test_ppl_r1_no_other_way_to_a_link_goes_without_proof_or_the_owner(db, call):
    persons.upsert(db, person("ada-example", "Ada Example"), 1)
    call(db)
    facts = {"appearances": "SELECT COUNT(*) FROM person_appearances WHERE match_status = 'confirmed'", "links": "SELECT COUNT(*) FROM person_links WHERE match_status = 'confirmed'",
             "accounts": "SELECT COUNT(*) FROM person_aliases WHERE platform <> ''", "sources": "SELECT COUNT(*) FROM sources WHERE person_id IS NOT NULL",
             "contents": "SELECT COUNT(*) FROM contents WHERE person_id IS NOT NULL", "ids": "SELECT COUNT(*) FROM persons WHERE external_ids <> '{}'"}
    assert {k: db.execute(sql).fetchone()[0] for k, sql in facts.items()} == dict.fromkeys(facts, 0), "PPL-R1: linked although only the name speaks for it"
    assert persons.review_list(db)["waiting"]["open"] >= 1, "PPL-R1: it waits in the review list"


def test_the_owner_of_a_source_is_named_with_proof_or_by_a_decision(db):
    persons.upsert(db, person("ada-example", "Ada Example", aliases=[{"platform": "x", "alias": "ada_x"}]), 1)
    src = {"id": "x:user:ada_x", "platform": "x", "kind": "user", "person_id": "ada-example"}
    assert content.upsert_source(db, src)["owner"] == {"match_status": "confirmed", "proof": ["same account on x"]} and content.upsert_source(db, src) == {"id": "x:user:ada_x", "status": "unchanged"}
    feed = {"id": "rss:feed:1", "title": "Ada Example", "person_id": "ada-example"}
    owner = lambda: db.execute("SELECT person_id FROM sources WHERE id = 'rss:feed:1'").fetchone()[0]
    asked = content.upsert_source(db, feed)["owner"]
    assert asked["match_status"] == "needs_review" and owner() is None
    persons.decide(db, asked["review_id"], "same", "the feed is the one on their site", person="ada-example", by="owner")
    assert owner() == "ada-example" and content.upsert_source(db, feed)["status"] == "unchanged"


def test_ppl_r1_proof_for_two_people_or_against_one_goes_to_review(db):
    persons.upsert(db, person("ada-example", "Ada Example", external_ids={"orcid": ORCID}), 1)
    persons.upsert(db, person("ben-sample", "Ben Sample", aliases=[{"platform": "x", "alias": "ben_s"}]), 1)
    got = tell(db, TEXTS[0], name="Ada Example", registry={"orcid": ORCID}, platform="x", handle="ben_s")
    assert got["status"] == "review" and {c["who"] for c in got["candidates"]} == {"ada-example", "ben-sample"}, f"PPL-R1: {got}"
    persons.upsert(db, person("ben-sample", "Ben Sample", external_ids={"orcid": OTHER_ORCID}), 1, update=True)
    question = next(r for r in persons.review_list(db)["reviews"] if r["mention"].get("registry") == {"orcid": OTHER_ORCID})
    persons.decide(db, question["id"], "same", "their page shows it", person="ben-sample", by="owner")
    got = tell(db, TEXTS[1], name="Ben Sample", registry={"orcid": ORCID}, platform="x", handle="ben_s")
    assert got["status"] == "review", f"PPL-R1: {got}"


# --- PPL-R2: "not the same person" holds ----------------------------------------------------------------------------------------------

SUBJECTS = {"account": {"name": "Ada Example", "platform": "x", "account_id": "7", "handle": "ada_x"}, "handle": {"name": "Ada Example", "platform": "x", "handle": "ada_x"},
            "orcid": {"name": "Ada Example", "registry": {"orcid": OTHER_ORCID}}, "name": {"name": "Ada Example"}}
STEPS = ("again", "next text", "more proof", "alias", "link", "appearance", "guest", "source", "update", "decide", "citation", "owner of a source", "reader", "merge away", "merge into", "same call", "other")
HISTORY = st.tuples(st.sampled_from(sorted(SUBJECTS)), st.lists(st.sampled_from(STEPS), max_size=12))


def step(db: sqlite3.Connection, what: str, said: dict[str, Any], ada: str) -> Any:
    """One try to link the two, by one of the ways that there are."""
    name = said["name"]
    if what in ("again", "next text"):
        return tried(tell, db, TEXTS[what == "next text"], **said)
    if what == "more proof":  # the source now states the ORCID iD of the refused person, too
        return tried(tell, db, TEXTS[1], **{**said, "registry": {"orcid": [*said.get("registry", {}).values(), ORCID]}})
    if what == "alias":
        return tried(persons.alias_add, db, ada, "@Ada_X", "twitter", run_id=1, reason="they say so", quote="Ada", ground="page")
    if what == "link":
        return tried(persons.link_add, db, {"person_id": ada, "url": "https://twitter.com/ada_x", "kind": "social", "evidence": "they say so", "quote": "Ada", "ground": "page"}, 1)
    if what in ("appearance", "guest"):
        return tried(persons.add_appearance, db, {"person_id": ada, "content_id": TEXTS[0], "role": "author" if what == "appearance" else "guest", "evidence": "they say so", "quote": name, "ground": "detail"}, 1)
    if what == "source":
        return tried(persons.add_appearance, db, {"person_id": ada, "source_id": "x:user:ada_x", "role": "owner", "evidence": "they say so", "quote": "ada_x", "ground": "page"}, 1)
    if what == "update":
        return tried(persons.upsert, db, person(ada, "Ada Example", aliases=[{"platform": "x", "alias": "ada_x"}], external_ids={"orcid": OTHER_ORCID}), 1, update=True)
    if what == "decide":
        return [tried(persons.decide, db, r[0], "same", "I think so", "Ada", person=ada, ground="detail", run_id=1) for r in db.execute("SELECT id FROM person_reviews ORDER BY id").fetchall()]
    if what == "citation":
        return tried(persons.cited, db, ada, TEXTS[0], "author", 1.0, 1)
    if what == "owner of a source":
        return tried(content.upsert_source, db, {"id": "x:user:ada_x", "platform": "x", "kind": "user", "person_id": ada})
    if what == "reader":  # a reader stores the text again, with what its source states
        persons.store_mentions(db, TEXTS[0], [evidence.mention(role="author", **said)], [], 1)
    if what == "merge away":
        return tried(person_merge.merge, db, ada, "cleo", 1, "owner")
    if what == "merge into":
        return tried(person_merge.merge, db, "ben", ada, 1, "owner")
    if what == "same call":
        return tried(persons.upsert, db, person("ada-example", "Ada Example", external_ids={"orcid": ORCID}), 1)
    if what == "other":
        return tried(tell, db, TEXTS[2], name="Ben Sample")


def links_between(db: sqlite3.Connection, said: dict[str, Any], pid: str) -> list[str]:
    """Every row that says that the refused person is the one meant."""
    is_pid = lambda other: other is not None and persons.resolve_id(db, other) == pid
    keys = [k for t in TEXTS[:2] for k in evidence.keys(evidence.mention(role="guest", **said), persons._place(db, t))]
    found = [f"mention {r['id']}" for r in db.execute(f"SELECT DISTINCT m.id, m.person_id FROM mentions m JOIN mention_keys k ON k.mention_id = m.id WHERE k.key {persons.AMONG}", (persons.dumps(keys),)) if is_pid(r["person_id"])]
    found += [f"appearance {r['id']} ({r['role']})" for r in db.execute("SELECT * FROM person_appearances WHERE match_status = 'confirmed' AND content_id IN (?, ?)", TEXTS[:2]) if is_pid(r["person_id"])]
    found += [f"content {r['id']}" for r in db.execute("SELECT id, person_id FROM contents") if is_pid(r["person_id"])]
    if said.get("handle"):
        found += [f"alias {r['alias']}" for r in db.execute("SELECT * FROM person_aliases WHERE alias_key = 'ada_x' AND platform <> ''") if is_pid(r["person_id"])]
        found += [f"link {r['url']}" for r in db.execute("SELECT * FROM person_links WHERE match_status = 'confirmed' AND url LIKE '%ada_x'") if is_pid(r["person_id"])]
        found += [f"owner {r['id']}" for r in db.execute("SELECT * FROM person_appearances WHERE match_status = 'confirmed' AND source_id = 'x:user:ada_x'") if is_pid(r["person_id"])]
        found += [f"source {r['id']}" for r in db.execute("SELECT id, person_id FROM sources") if is_pid(r["person_id"])]
    if "orcid" in said.get("registry", {}):
        found += [f"ORCID iD of {r['id']}" for r in db.execute("SELECT id, external_ids FROM persons") if is_pid(r["id"]) and OTHER_ORCID in r["external_ids"]]
    return found


def refused_once(db: sqlite3.Connection, said: dict[str, Any]) -> int:
    persons.upsert(db, person("ada-example", "Ada Example", external_ids={"orcid": ORCID}), 1)
    persons.upsert(db, person("ben", "Ben Sample"), 1)
    persons.upsert(db, person("cleo", "Cleo Invented"), 1)
    asked = tell(db, TEXTS[0], **said)
    assert asked["status"] == "review"
    persons.decide(db, asked["review_id"], "not-same", "another employer", person="ada-example", by="owner")
    return asked["review_id"]


def test_ppl_r2_not_the_same_person_holds_whatever_comes_later(empty):
    def play(subject: str, steps: list[str]) -> None:
        db, said = copy_of(empty), SUBJECTS[subject]
        try:
            refused_once(db, said)
            for n, what in enumerate(steps):
                step(db, what, said, persons.resolve_id(db, "ada-example"))
                pid = persons.resolve_id(db, "ada-example")
                assert (found := links_between(db, said, pid)) == [], f"PPL-R2: {steps[:n + 1]} linked the two again: {found}"
        finally:
            db.close()

    one_by_one = [(subject, [what]) for subject in SUBJECTS for what in STEPS]
    after_a_merge = [(subject, [merge, what]) for subject in SUBJECTS for merge in ("merge away", "merge into") for what in STEPS]
    every(HISTORY, *one_by_one, *after_a_merge, at_once=1)(play)()


@pytest.mark.parametrize("subject", sorted(SUBJECTS))
def test_ppl_r2_a_later_run_is_refused_and_after_a_human_removed_it_the_two_are_proposed_again(db, subject):
    said = SUBJECTS[subject]
    rid = refused_once(db, said)
    e = tried(persons.decide, db, rid, "same", "I think so", "Ada", person="ada-example", ground="detail", run_id=1)
    assert isinstance(e, CliError) and e.code == "CONFLICT", f"PPL-R2: {e}"
    e = tried(persons.decide, db, rid, "reopen", "I think so", "", run_id=1)
    assert isinstance(e, CliError) and e.code == "USAGE", f"PPL-R2: only a human takes it back: {e}"
    assert persons.decide(db, rid, "reopen", "I was wrong", by="owner")["status"] == "open", "PPL-R2"
    got = tell(db, TEXTS[1], **said)
    assert got["status"] == "review" and [c["who"] for c in got["candidates"]] == ["ada-example"], f"PPL-R2: proposed again after that: {got}"
    persons.decide(db, got["review_id"], "same", "she says so", person="ada-example", by="owner")
    assert db.execute("SELECT COUNT(*) FROM mentions WHERE person_id = 'ada-example'").fetchone()[0] == 2, "PPL-R2: and linked when somebody decides it"
    assert db.execute("SELECT COUNT(*) FROM person_decisions WHERE answer = 'not_same' AND removed_at IS NOT NULL").fetchone()[0] == 1, "PPL-R2: the old decision is kept"


BY_HAND = {
    "alias": lambda db, more: persons.alias_add(db, "ada-example", "@Ada_X", "twitter", run_id=1, **({"reason": "they say so", **more} if more else {})),
    "link": lambda db, more: persons.link_add(db, {"person_id": "ada-example", "url": "https://twitter.com/ada_x", "kind": "social", "evidence": "they say so", **more}, 1),
    "appearance": lambda db, more: persons.add_appearance(db, {"person_id": "ada-example", "content_id": TEXTS[0], "role": "author", "evidence": "they say so", **more}, 1),
    "source": lambda db, more: persons.add_appearance(db, {"person_id": "ada-example", "source_id": "x:user:ada_x", "role": "owner", "evidence": "they say so", **more}, 1),
    "owner of a source": lambda db, more: content.upsert_source(db, {"id": "x:user:ada_x", "platform": "x", "kind": "user", "person_id": "ada-example"}),
    "update": lambda db, more: persons.upsert(db, person("ada-example", "Ada Example", aliases=[{"platform": "x", "alias": "ada_x"}]), 1, update=True)}


@pytest.mark.parametrize("quote", ({}, {"quote": "Ada Example", "ground": "page"}), ids=("without a quote", "with a quote"))
@pytest.mark.parametrize("way", BY_HAND)
def test_ppl_r2_every_way_by_hand_is_refused_and_asks_nothing_again(db, way, quote):
    """The caller is told at once; a question that is settled does not come back to the list."""
    refused_once(db, SUBJECTS["handle"])
    questions = lambda: [tuple(r) for r in db.execute("SELECT id, kind, subject FROM person_reviews ORDER BY id")]
    before = questions()
    e = tried(BY_HAND[way], db, quote)
    assert isinstance(e, CliError) and e.code == "CONFLICT", f"PPL-R2: {way}: {e}"
    assert questions() == before and links_between(db, SUBJECTS["handle"], "ada-example") == [], f"PPL-R2: {way}"


def test_ppl_r2_a_link_that_was_made_is_taken_back(db):
    persons.upsert(db, person("ada-example", "Ada Example", aliases=[{"platform": "x", "alias": "ada_x"}]), 1)
    linked = tell(db, TEXTS[0], **SUBJECTS["handle"])
    assert linked["person_id"] == "ada-example"
    persons.link_add(db, {"person_id": "ada-example", "url": "https://x.com/ada_x", "kind": "social", "evidence": "their account"}, 1)
    a = db.execute("SELECT id FROM person_appearances").fetchone()[0]
    persons.review_appearance(db, a, "reject")
    assert links_between(db, SUBJECTS["handle"], "ada-example") == [], "PPL-R2"
    assert tell(db, TEXTS[1], **SUBJECTS["handle"])["status"] != "linked", "PPL-R2: the account's next text"
    assert tell(db, TEXTS[1], name="Ada Example", platform="x", account_id="9", handle="ada_new")["candidates"][0]["who"] == "ada-example"  # another account of that name is another question


# --- PPL-R3: a new person with an existing name ----------------------------------------------------------------------------------------

WHO = st.fixed_dictionaries({"id": st.sampled_from(["lee-oskarson", "lee-oskarson-2", "l-oskarson"]), "canonical_name": st.sampled_from(["Lee Oskarson", "Oskarson, Lee", "Leé Oskarson"])},
                            optional={"affiliation": st.sampled_from(["Fabrikam", "Contoso Research"]), "bio": st.sampled_from(["Economist", "Trader"]), "external_ids": st.sampled_from([{"orcid": ORCID}, {"orcid": OTHER_ORCID}]),
                                      "aliases": st.sampled_from([[{"platform": "x", "alias": "@lee"}], [{"platform": "", "alias": "Lee O"}]])})
FIRST = {"id": "lee-oskarson", "canonical_name": "Lee Oskarson", "affiliation": "Fabrikam"}
SECOND = {"id": "lee-oskarson", "canonical_name": "Lee Oskarson", "affiliation": "Contoso Research"}


def everything_about(db: sqlite3.Connection) -> dict[str, Any]:
    names = {r["person_id"]: set() for r in db.execute("SELECT id AS person_id FROM persons")}
    for r in db.execute("SELECT person_id, alias, platform FROM person_aliases UNION SELECT person_id, name, '' FROM person_names"):
        names[r["person_id"]].add((r["alias"], r["platform"]))
    return {r["id"]: (dict(r), names[r["id"]]) for r in db.execute("SELECT * FROM persons")}


def test_ppl_r3_a_namesake_gets_an_own_record_and_the_first_stays_as_it_is(empty):
    def play(calls: list[dict]) -> None:
        db, made = copy_of(empty), []
        try:
            for given in calls:
                before = everything_about(db)
                got = tried(persons.upsert, db, given, 1)
                after = everything_about(db)
                assert {k: after[k] for k in before} == before, f"PPL-R3: an older record has changed: {given}"
                if isinstance(got, CliError):
                    assert got.code == "CONFLICT" and after == before, f"PPL-R3: {got}"
                    continue
                proof = [i for i, g in made if g.get("external_ids") and g["external_ids"] == given.get("external_ids") or any(a["platform"] and a in g.get("aliases", []) for a in given.get("aliases", []))]
                twice = [i for i, g in made if g == given]
                if twice or proof:
                    assert got["id"] in (twice or proof) and got["status"] == ("unchanged" if twice else "exists") and after == before, f"PPL-R3: {got} for {given}"
                    continue
                assert got["status"] == "created" and got["id"] not in before and set(after) == {*before, got["id"]}, f"PPL-R3: no record of its own: {got}"
                taken = given["id"] in before
                assert (got["id"] == given["id"]) != taken and got["id"].startswith(given["id"]), f"PPL-R3: the id {got['id']} for {given['id']}"
                assert {x["id"] for x in got.get("same_name", [])} == set(before), f"PPL-R3: the caller does not see the others: {got}"
                assert after[got["id"]][0]["affiliation"] == given.get("affiliation"), f"PPL-R3: {got}"
                made.append((got["id"], given))
        finally:
            db.close()

    every(st.tuples(st.lists(WHO, max_size=6)), ([FIRST, SECOND],), ([FIRST, SECOND, SECOND, FIRST],), at_once=1)(play)()


def test_ppl_r3_the_example_of_the_issue(db):
    assert persons.upsert(db, FIRST, 1)["id"] == "lee-oskarson"
    first = everything_about(db)["lee-oskarson"]
    got = persons.upsert(db, SECOND, 1)
    assert got["id"] == "lee-oskarson-2" and got["same_name"] == [{"id": "lee-oskarson", "affiliation": "Fabrikam"}], f"PPL-R3: {got}"
    assert everything_about(db)["lee-oskarson"] == first, "PPL-R3: the first record is not changed"
    assert persons.upsert(db, SECOND, 1) == {"id": "lee-oskarson-2", "status": "unchanged", "aliases_added": 0, "same_name": [{"id": "lee-oskarson", "affiliation": "Fabrikam"}]}, "PPL-R3: the same call makes no third record"


@pytest.mark.parametrize("way", ["match", "decide"])
def test_ppl_r3_also_when_a_text_makes_the_new_person(db, way):
    persons.upsert(db, FIRST, 1)
    first = everything_about(db)["lee-oskarson"]
    if way == "match":  # the name of the known one is not in the text's own words: no hint, so somebody new
        db.execute("UPDATE persons SET canonical_name = 'Somebody Else' WHERE id = 'lee-oskarson'")
        db.execute("DELETE FROM person_aliases")
        got = persons.match(db, 1, given=[{"content_id": TEXTS[0], "role": "guest", "name": "Lee Oskarson"}], make=True)[0]
    else:
        asked = tell(db, TEXTS[0], name="Lee Oskarson")
        got = persons.decide(db, asked["review_id"], "new", "another employer", "Lee Oskarson", ground="not-true", run_id=1)
        assert everything_about(db)["lee-oskarson"] == first and got["same_name"][0]["id"] == "lee-oskarson", f"PPL-R3: {got}"
    assert got["person_id"] == "lee-oskarson-2", f"PPL-R3: {got}"
