"""PPL-R10 of `logic.json`: no call of an agent takes away what ties a known person to an account, an id, a page or a text; only the owner does, in a
terminal. `evidence.tied` says what a tie is. Every person, account and id here is invented."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

import pytest
from hypothesis import strategies as st

from fsh.core import content, evidence, migrations, person_merge, persons, runs
from fsh.core.db import connect
from fsh.core.output import CliError
from logic.every import every
from tests.integration import terminal
from tests.integration.test_owner_commands import not_the_user
from tests.integration.test_proposal_rules import GROUND, agent, copy_of, owner, stored, tried

ORCID, OTHER_ORCID, THIRD_ORCID = "0099-0000-0000-0011", "0099-0000-0000-0038", "0099-0000-0000-0054"
SITE, PAGE, OLD, FEED = "https://ada.example", "https://notes.example/ada", "https://old.example/ada", "bluesky:user:ada.sky"
TEXTS = ("web:text-1", "web:text-2", "web:text-3")

# What ties `ada-example` before any call of an agent, each in its own way.
TIES: dict[str, dict[str, Any]] = {
    "an account that the owner gave her": {"platform": "x", "handle": "ada"},
    "that account, with an id nobody has seen": {"platform": "x", "handle": "ada", "account_id": "777"},
    "the account of a confirmed link": {"platform": "mastodon", "handle": "ada_m"},
    "the account of a link from before the review list": {"platform": "threads", "handle": "ada_t"},
    "the account of a text that is hers": {"platform": "forum.example", "account_id": "12"},
    "the handle of that account": {"platform": "forum.example", "handle": "ada_f"},
    "the source that she owns": {"platform": "bluesky", "handle": "ada.sky"},
    "her ORCID iD": {"registry": {"orcid": ORCID}},
    "her OpenAlex author id": {"registry": {"openalex": "A1"}},
    "an account to which her page links": {"platform": "github", "handle": "ada-code"},
    "an account that links to her page": {"platform": "github", "handle": "somebody", "links": [PAGE + "/"]},
}


def page(url: str, links: list[str], **more: Any) -> dict[str, Any]:
    return {"id": persons.web_content_id(url), "platform": "web", "content_type": "page", "url": url, "title": "A page", "links": links, "fetch_method": "test", "segments": [], **more}


@pytest.fixture(scope="module")
def world():
    db = sqlite3.connect(":memory:", isolation_level=None)
    db.row_factory = sqlite3.Row
    migrations.migrate(db)
    run = runs.start_run(db, "test", "g", "manual", "none")
    db.executemany("INSERT INTO contents (id, platform, content_type, title, process_status) VALUES (?, 'web', 'article', 'A text', 'new')", [(t,) for t in TEXTS])
    persons.upsert(db, {"id": "ada-example", "canonical_name": "Ada Example", "external_ids": {"orcid": ORCID, "openalex": "A1"}, "aliases": [{"platform": "x", "alias": "ada"}]}, run)
    persons.upsert(db, {"id": "ben-sample", "canonical_name": "Ben Sample", "external_ids": {"orcid": OTHER_ORCID}, "aliases": [{"platform": "x", "alias": "ben"}]}, run)
    persons.upsert(db, {"id": "zoe-other", "canonical_name": "Zoe Other"}, run)
    content.add_content(db, page(PAGE, ["https://github.com/ada-code"]), run)
    for link in ({"url": SITE, "kind": "social", "platform": "mastodon", "handle": "ada_m"}, {"url": PAGE, "kind": "website"}):
        asked = persons.link_add(db, {"person_id": "ada-example", "evidence": "she says so", **link}, run)
        owner(db, asked["review_id"], "same", "ada-example")
    db.execute("DELETE FROM person_aliases WHERE platform = 'mastodon'")  # so that only the link says it
    db.execute("INSERT INTO person_links (person_id, url, kind, platform, handle, evidence) VALUES ('ada-example', ?, 'social', 'threads', 'ada_t', 'her profile says so')", (OLD,))  # nobody was ever asked about it
    content.upsert_source(db, {"id": FEED, "platform": "bluesky", "kind": "user"})
    asked = persons.add_appearance(db, {"person_id": "ada-example", "source_id": FEED, "role": "owner", "evidence": "she says so"}, run)
    owner(db, asked["review_id"], "same", "ada-example")
    db.execute("DELETE FROM person_aliases WHERE platform = 'bluesky'")
    persons.match(db, run, given=[{"content_id": TEXTS[0], "role": "author", "name": "Ada Example", "platform": "forum.example", "account_id": "12", "handle": "ada_f", "registry": {"orcid": ORCID}}])
    yield db
    db.close()


@pytest.fixture
def db(world):
    c = copy_of(world)
    yield c
    c.close()


def missing(db: sqlite3.Connection, pid: str = "ada-example") -> list[str]:
    """The ties that are gone: an agent could now say `new` about these."""
    known = persons._Known(db)
    return [what for what, said in TIES.items() if persons.resolve_id(db, pid) not in known.tied(persons._Subject({"role": "author", "name": "Somebody Else", **said}, None))]


# --- one call after the other ------------------------------------------------------------------------------------------------------------------

BLANK = st.sampled_from(["", " ", "another reason"])
LINK = st.fixed_dictionaries({"url": st.sampled_from([SITE, SITE + "/", PAGE, OLD, "https://x.com/ada", "https://mastodon.example/@ada_m", "https://new.example"]), "kind": st.sampled_from(["website", "social", "other"])},
                             optional={"platform": st.sampled_from(["", "x", "mastodon", "github"]), "handle": st.sampled_from(["", "ada", "ada_m", "other"]), "match_status": st.sampled_from(["confirmed", "needs_review", "rejected"]),
                                       "confidence": st.sampled_from([0.0, 1.0]), "evidence": BLANK, "quote": st.just("ada"), "ground": st.sampled_from(["page", "name"])})
APPEARANCE = st.fixed_dictionaries({"role": st.sampled_from(["owner", "author", "guest"])}, optional={"match_status": st.sampled_from(["confirmed", "needs_review", "rejected"]), "evidence": BLANK, "match_confidence": st.sampled_from([0.0, 1.0]),
                                                                                                  "quote": st.just("ada"), "ground": st.sampled_from(["detail", "name"])})
SAID = st.fixed_dictionaries({"role": st.sampled_from(["author", "account"])}, optional={
    "name": st.sampled_from(["Ada Example", "Ben Sample"]), "platform": st.sampled_from(["x", "forum.example", "mastodon", "bluesky"]), "account_id": st.sampled_from(["12", "9"]),
    "handle": st.sampled_from(["ada", "ada_f", "ada_m", "other"]), "registry": st.sampled_from([{"orcid": ORCID}, {"orcid": OTHER_ORCID}, {"orcid": THIRD_ORCID}, {"openalex": "A2"}]), "links": st.sampled_from([[], [PAGE], ["https://new.example"]])})
IDS = st.dictionaries(st.sampled_from(["orcid", "orcid_id", "openalex", "openalex_id", "cik", "sec_cik", "ssrn"]), st.sampled_from(["", ORCID, THIRD_ORCID, "A1", "A2", "320193"]), max_size=3)
WHO = st.sampled_from(["ada-example", "ada-example", "ben-sample", "zoe-other"])
ALIAS = st.tuples(st.sampled_from(["ada", "@Ada", "ada_m", "ada_f", "ada.sky", "Ada Example", "other"]), st.sampled_from(["", "x", "mastodon", "bluesky", "forum.example"]))
STEP = st.one_of(
    st.tuples(st.just("link add"), WHO, LINK), st.tuples(st.just("link remove"), WHO, st.sampled_from([SITE, PAGE, OLD, "https://x.com/ada"])), st.tuples(st.just("alias add"), WHO, ALIAS), st.tuples(st.just("alias remove"), WHO, ALIAS),
    st.tuples(st.just("appearance add"), WHO, APPEARANCE), st.tuples(st.just("appearance remove"), WHO, st.integers(1, 4)), st.tuples(st.just("remove"), WHO, st.none()), st.tuples(st.just("update"), WHO, IDS),
    st.tuples(st.just("match"), st.sampled_from(TEXTS), SAID), st.tuples(st.just("match and make"), st.sampled_from(TEXTS), SAID), st.tuples(st.just("source"), WHO, st.none()),
    st.tuples(st.just("page"), st.sampled_from([PAGE, SITE]), st.sampled_from([[], ["https://new.example"], ["https://x.com/other"]])), st.tuples(st.just("answer"), st.integers(0, 9), st.sampled_from(["same", "new", "not-same", "no-person", "owner"])),
    st.tuples(st.just("merge"), WHO, WHO))


def call(db: sqlite3.Connection, what: str, who: Any, how: Any) -> Any:
    """One call as an agent makes it, with a run and without a terminal."""
    if what == "answer":
        asked = db.execute("SELECT id, kind, said_json FROM person_reviews ORDER BY id").fetchall()
        r = asked[who % len(asked)]
        if not set(json.loads(r["said_json"])) & {"name", "handle", "registry"}:
            return None
        return agent(db, r["id"], how, "ada-example" if how in ("same", "not-same") else None)
    return {"link add": lambda: persons.link_add(db, {"person_id": who, **how}, 1), "link remove": lambda: persons.link_remove(db, who, how),
            "alias add": lambda: persons.alias_add(db, who, *how, run_id=1, reason="they say so", quote="ada", ground="page"), "alias remove": lambda: persons.alias_remove(db, who, *how),
            "appearance add": lambda: persons.add_appearance(db, {"person_id": who, "source_id": FEED, **how}, 1), "appearance remove": lambda: persons.appearance_remove(db, how),
            "remove": lambda: persons.remove(db, who, "a mistake"), "update": lambda: persons.upsert(db, {"id": who, "canonical_name": "Ada Example", "external_ids": how}, 1, update=True),
            "match": lambda: persons.match(db, 1, given=[{"content_id": who, **how}]), "match and make": lambda: persons.match(db, 1, given=[{"content_id": who, **how}], make=True),
            "source": lambda: content.upsert_source(db, {"id": FEED, "platform": "bluesky", "kind": "user", "person_id": who}),
            "page": lambda: content.add_content(db, page(who, how, title="Another title"), 1), "merge": lambda: person_merge.merge(db, who, how, 1)}[what]()


def play(world: sqlite3.Connection, steps: list[tuple]) -> None:
    db = copy_of(world)
    try:
        for n, step in enumerate(steps):
            before = stored(db)
            got = tried(call, db, *step)
            assert not isinstance(got, CliError) or stored(db) == before, f"PPL-R10: refused, and yet something has changed: {steps[:n + 1]}"
            assert (gone := missing(db)) == [], f"PPL-R10: {gone} after {steps[:n + 1]}"
    finally:
        db.close()


def test_the_ties_are_there_and_a_stranger_is_tied_to_nobody(db):
    assert missing(db) == [] and set(missing(db, "ben-sample")) == set(TIES), "every way to be tied is looked at, and none is true of everybody"


def test_ppl_r10_any_calls_of_an_agent_leave_every_tie(world):
    @every(st.tuples(st.lists(STEP, min_size=1, max_size=6)), at_once=1)
    def any_calls(steps):
        play(world, steps)
    any_calls()


# Each way that was open before the rule, by itself.
WAYS = {
    "a link that is there gets another platform": ("link add", "ada-example", {"url": SITE, "kind": "social", "evidence": "she says so"}),
    "an old link that is there gets another platform": ("link add", "ada-example", {"url": OLD, "kind": "social", "evidence": "she says so"}),
    "its reason is emptied": ("link add", "ada-example", {"url": SITE, "kind": "social", "match_status": "rejected", "evidence": " "}),
    "another link with the same account is not hers": ("link add", "ada-example", {"url": "https://x.com/ada", "kind": "social", "match_status": "rejected", "evidence": "it is not"}),
    "the reason of an appearance is emptied": ("appearance add", "ada-example", {"role": "owner", "evidence": " "}),
    "the OpenAlex id goes": ("update", "ada-example", {}),
    "the OpenAlex id becomes another one": ("update", "ada-example", {"openalex": "A2"}),
    "a second spelling of the key hides the first": ("update", "ada-example", {"openalex_id": "A2"}),
    "the page is stored again without its links": ("page", PAGE, ["https://new.example"]),
    "the account of a text of hers is overwritten": ("match", TEXTS[0], {"role": "author", "platform": "x", "account_id": "9", "handle": "other", "registry": {"orcid": ORCID}}),
    "the handle of that account is overwritten": ("match", TEXTS[0], {"role": "author", "platform": "forum.example", "account_id": "12", "handle": "other", "registry": {"orcid": ORCID}}),
    "half of an account overwrites the account of a text": ("match", TEXTS[0], {"role": "author", "platform": "x", "name": "Ada Example", "registry": {"orcid": ORCID}}),
    "a text says that her account has another id": ("match", TEXTS[1], {"role": "author", "platform": "x", "account_id": "9", "handle": "ada", "registry": {"orcid": ORCID}}),
}


@pytest.mark.parametrize("way", WAYS)
def test_ppl_r10_each_way_to_overwrite_a_tie(world, way):
    play(world, [WAYS[way]])


HERS = "https://mastodon.example/@ada_m"  # an address whose account no row names yet


@pytest.mark.parametrize("last", ["rejected", "needs_review", "confirmed"])
@pytest.mark.parametrize("first", ["rejected", "needs_review", "confirmed"])
def test_ppl_r10_a_link_that_gets_her_account_after_its_question_was_asked(db, first, last):
    """A question on a link takes the weight from its account, but not from one that was hers before. Who doubts it asks the owner about what the link names now."""
    asked = persons.link_add(db, {"person_id": "ada-example", "url": HERS, "kind": "website", "match_status": first, "evidence": "so it says"}, 1)["review_id"]
    persons.link_add(db, {"person_id": "ada-example", "url": HERS, "kind": "website", "platform": "x", "handle": "ada", "match_status": last, "evidence": "so it says"}, 1)
    assert missing(db) == [], "PPL-R10"
    if last == "rejected":
        assert json.loads(db.execute("SELECT said_json FROM person_reviews WHERE id = ?", (asked,)).fetchone()[0])["handle"] == "ada"
    assert persons.match(db, 1, given=[{"content_id": TEXTS[1], "role": "author", "name": "Ada", "platform": "x", "handle": "ada"}])[0]["person_id"] == "ada-example"  # and it proves as before


def test_ppl_r10_a_question_about_somebody_who_is_merged_into_her_unties_nothing(db):
    """Two records of her, and an agent may merge them, for the ORCID iD proves it. The other one brings a question about an account that is hers."""
    db.execute("UPDATE persons SET external_ids = ? WHERE id = 'zoe-other'", (json.dumps({"orcid": ORCID}),))
    persons.link_add(db, {"person_id": "zoe-other", "url": HERS, "kind": "social", "platform": "x", "handle": "ada", "match_status": "rejected"}, 1)
    assert person_merge.merge(db, "zoe-other", "ada-example", 1)["status"] == "merged"
    assert missing(db) == [], "PPL-R10"


def test_ppl_r10_a_thousand_texts_push_out_no_account(db):
    """What a person's texts state was read up to a thousand of them."""
    db.executemany("INSERT INTO contents (id, platform, content_type, process_status) VALUES (?, 'web', 'article', 'new')", [(f"web:many-{i}",) for i in range(1100)])
    db.executemany("INSERT INTO mentions (content_id, subject, role, said_json, status, person_id, proof) VALUES (?, 'orcid', 'author', ?, 'linked', 'ada-example', 'same ORCID iD')",
                   [(f"web:many-{i}", json.dumps({"account_id": str(i), "platform": "aaa"})) for i in range(1100)])
    assert missing(db) == [], "PPL-R10"


def test_ppl_r10_the_question_keeps_what_ties_it(db):
    """The answer `new` is about every text of the question, and about every account and handle that these have named."""
    first = persons.match(db, 1, given=[{"content_id": TEXTS[1], "role": "author", "name": "Ada Example", "platform": "x", "account_id": "9", "handle": "ada", "registry": {"orcid": THIRD_ORCID}}])[0]
    assert first["status"] == "review" and first["candidates"][0]["who"] == "ada-example"
    for said in ({"platform": "x", "account_id": "9", "handle": "other"}, {"platform": "elsewhere", "account_id": "1", "handle": "other"}):
        persons.match(db, 1, given=[{"content_id": TEXTS[1], "role": "author", "name": "Ada Example", "registry": {"orcid": THIRD_ORCID}, **said}])
    got = agent(db, first["review_id"], "new")
    assert (got["answer"], got.get("proposed")) == ("owner", "new"), f"PPL-R10: {got}"


def test_ppl_r10_removed_first_and_then_new_makes_no_record(db):
    """The example of the rule."""
    asked = persons.match(db, 1, given=[{"content_id": TEXTS[1], "role": "author", "name": "Somebody Else", "platform": "github", "handle": "ada-code"}])[0]
    refused = tried(persons.link_remove, db, "ada-example", PAGE)
    assert refused.code == "CONFLICT" and "review decide" in refused.hint and "link add" in refused.hint
    people = db.execute("SELECT COUNT(*) FROM persons").fetchone()[0]
    assert agent(db, asked["review_id"], "new")["answer"] == "owner" and db.execute("SELECT COUNT(*) FROM persons").fetchone()[0] == people, "PPL-R10: 0 own records"
    assert persons.link_remove(db, "ada-example", PAGE, by="owner")["removed"] == 1, "PPL-R10: the owner removes a link, 1 removed"


# --- each refused command, and the owner's -----------------------------------------------------------------------------------------------------

REFUSED = {
    "link remove": (lambda db, **by: persons.link_remove(db, "ada-example", SITE, **by), "the account of a confirmed link"),
    "alias remove": (lambda db, **by: persons.alias_remove(db, "ada-example", "@ADA", "x", **by), "an account that the owner gave her"),
    "appearance remove": (lambda db, **by: persons.appearance_remove(db, db.execute("SELECT id FROM person_appearances WHERE source_id = ?", (FEED,)).fetchone()[0], **by), "the source that she owns"),
}


@pytest.mark.parametrize("command", REFUSED)
def test_ppl_r10_an_agent_removes_nothing_and_the_owner_does(db, command):
    remove, tie = REFUSED[command]
    before = stored(db)
    got = tried(remove, db)
    assert isinstance(got, CliError) and got.code == "CONFLICT" and stored(db) == before, f"PPL-R10: {command}: {got}"
    assert "review decide" in got.hint or "link add" in got.hint, "the way that is left"
    assert remove(db, by="owner")["removed"] == 1 and tie in missing(db), f"PPL-R10: the owner still can: {command}"


def test_an_agent_still_removes_a_plain_name(db):
    persons.alias_add(db, "ada-example", "A. Example")
    assert persons.alias_remove(db, "ada-example", "A. Example")["removed"] == 1 and missing(db) == []


HELD = {
    "a link": lambda db: persons.link_add(db, {"person_id": "zoe-other", "url": "https://zoe.example", "kind": "website", "evidence": "it says so"}, 1),
    "an account": lambda db: db.execute("INSERT INTO person_aliases (alias_key, alias, platform, person_id) VALUES ('zoe', 'zoe', 'x', 'zoe-other')"),
    "an appearance": lambda db: persons.add_appearance(db, {"person_id": "zoe-other", "content_id": TEXTS[2], "role": "guest", "evidence": "it says so"}, 1),
    "a decision": lambda db: owner(db, persons.match(db, 1, given=[{"content_id": TEXTS[1], "role": "author", "name": "Zoe Other"}])[0]["review_id"], "same", "zoe-other"),
    "a registry id": lambda db: db.execute("""UPDATE persons SET external_ids = '{"openalex_id": "A7"}' WHERE id = 'zoe-other'"""),
}


@pytest.mark.parametrize("what", HELD)
def test_ppl_r10_an_agent_removes_no_person_who_has(db, what):
    HELD[what](db)
    before = stored(db)
    got = tried(persons.remove, db, "zoe-other", "a mistake")
    assert isinstance(got, CliError) and got.code == "CONFLICT" and stored(db) == before, f"PPL-R10: {what}: {got}"
    assert "fsh person remove zoe-other" in got.hint and "merge" in got.hint, "what an agent does with a record that was made by mistake"
    assert persons.remove(db, "zoe-other", "a mistake", by="owner")["removed"] is True, f"PPL-R10: the owner still can: {what}"


def test_an_agent_removes_a_person_with_nothing_but_a_name(db):
    assert persons.remove(db, "zoe-other", "a mistake")["removed"] is True


def test_what_the_owner_removed_comes_back_only_by_proof(db):
    persons.link_remove(db, "ada-example", SITE, by="owner")
    said = {"content_id": TEXTS[2], "role": "author", "name": "Somebody Else", "platform": "mastodon", "handle": "ada_m"}
    assert persons.match(db, 1, given=[said])[0]["status"] != "linked", "the account is hers no longer"
    assert "the account of a confirmed link" in missing(db) and tried(persons.link_add, db, {"person_id": "ada-example", "url": SITE, "kind": "social", "platform": "mastodon", "handle": "ada_m", "evidence": "she says so"}, 1)["match_status"] == "needs_review"
    assert persons.match(db, 1, given=[{**said, "registry": {"orcid": ORCID}}])[0]["status"] == "linked", "proof, as before"


def test_the_owner_takes_an_account_away_and_the_answer_that_gave_it(db):
    said = {"role": "author", "name": "Somebody Else", "platform": "forum.example", "handle": "new_one"}
    asked = persons.match(db, 1, given=[{"content_id": TEXTS[1], **said}])[0]
    rid = asked.get("review_id") or persons.alias_add(db, "ada-example", "new_one", "forum.example", 1)["review_id"]
    owner(db, rid, "same", "ada-example")
    assert persons.match(db, 1, given=[{"content_id": TEXTS[1], **said}])[0]["status"] == "linked"
    assert persons.alias_remove(db, "ada-example", "@New_One", "forum.example", by="owner")["removed"] == 1
    assert persons.match(db, 1, given=[{"content_id": TEXTS[2], **said}])[0]["status"] != "linked" and missing(db) == [], "it does not come back by itself, and nothing else goes"


def test_the_answer_says_when_the_account_still_counts(db):
    assert "note" not in persons.link_remove(db, "ada-example", SITE, by="owner")
    added = persons.link_add(db, {"person_id": "ada-example", "url": "https://x.com/ada", "kind": "social", "evidence": "her account"}, 1)
    assert added["match_status"] == "confirmed" and "ada on x still counts" in persons.link_remove(db, "ada-example", "https://x.com/ada", by="owner")["note"]


def test_the_record_stays_when_the_owner_takes_its_only_account_away(db):
    asked = persons.alias_add(db, "zoe-other", "zoe", "x", 1)
    owner(db, asked["review_id"], "new")
    made = db.execute("SELECT person_id FROM person_aliases WHERE alias = 'zoe'").fetchone()[0]
    assert persons.alias_remove(db, made, "zoe", "x", by="owner")["removed"] == 1 and db.execute("SELECT 1 FROM persons WHERE id = ?", (made,)).fetchone()


# --- the commands: who is the owner ------------------------------------------------------------------------------------------------------------

@pytest.fixture
def home(world, tmp_path):
    there = connect(tmp_path / "knowledge.db")
    world.backup(there)
    there.close()
    return tmp_path


def rows(home) -> dict[str, list[tuple]]:
    c = sqlite3.connect(home / "knowledge.db")
    c.row_factory = sqlite3.Row
    try:
        return {**stored(c), **{t: [tuple(r) for r in c.execute(f"SELECT * FROM {t} ORDER BY 1")] for t in ("agent_runs", "leases", "person_reviews", "person_decisions")}}
    finally:
        c.close()


COMMANDS = {
    "link": (["link", "remove", "--person", "ada-example", "--url", SITE], "ada-example"), "alias": (["alias", "remove", "--person", "ada-example", "--alias", "ada", "--platform", "x"], "ada-example"),
    "appearance": (["appearance", "remove", "1"], "1"), "person": (["remove", "ada-example", "--reason", "a mistake"], "ada-example")}
AS_IF = {"FSH_BY": "owner", "FSH_YES": "1"}


@pytest.mark.parametrize("command", COMMANDS)
def test_ppl_r10_only_what_is_typed_in_a_terminal_removes(home, command):
    argv, word = COMMANDS[command]
    before = rows(home)
    for given in [*not_the_user(word), dict(types=f"{word}\n", extra=["--by", "agent"])]:
        extra = given.pop("extra", [])
        got = terminal.fsh(home, "person", *argv, "--run", "1", *extra, **AS_IF, **given)
        assert got["ok"] is False and got["error"]["code"] in ("CONFLICT", "USAGE"), f"PPL-R10: {given}: {got}"
        assert rows(home) == before, f"PPL-R10: a refusal changes nothing: {given}"
    assert terminal.fsh(home, "person", *argv, "--by", "owner", types="\n")["error"]["code"] == "USAGE", "no option takes the place of the typed word"
    got = terminal.fsh(home, "person", *argv, types=f"{word}\n")
    assert got["ok"] and got["data"]["removed"], f"PPL-R10: the owner removes it, without a run: {got}"


# --- a whole file, and a page from before the index ------------------------------------------------------------------------------------------------

def test_ppl_r10_a_backup_replaces_no_file(home):
    """An agent with a database of its own could write it over the live one."""
    live, other = home / "knowledge.db", home / "other.db"
    c = connect(other)
    migrations.migrate(c)
    c.close()
    (home / "a-link.db").symlink_to(live)
    (home / "nowhere.db").symlink_to(home / "not-there.db")
    (home / "empty.db").touch()
    first = terminal.fsh(home, "backup", "--to", str(home / "copy.db"))
    assert first["ok"] and (home / "copy.db").stat().st_size > 0
    before = {f.name: f.read_bytes() for f in home.iterdir() if f.is_file() and not f.name.endswith(("-wal", "-shm"))}
    for source, target in [(other, live), (other, home / "a-link.db"), (other, home / "nowhere.db"), (None, live), (None, home / "a-link.db"), (other, home / "copy.db"), (None, home / "empty.db")]:
        got = terminal.fsh(home, "backup", "--to", str(target), *(["--db", str(source)] if source else []))
        assert got["ok"] is False and got["error"]["code"] == "CONFLICT", f"PPL-R10: {source} over {target}: {got}"
        assert {f.name: f.read_bytes() for f in home.iterdir() if f.is_file() and not f.name.endswith(("-wal", "-shm"))} == before, f"PPL-R10: {target} is unchanged, byte for byte"
    assert not (home / "not-there.db").exists(), "a link that leads nowhere is not followed"


def test_a_backup_that_fails_takes_only_its_own_file_away(tmp_path, monkeypatch):
    from fsh.core import db as module
    c = connect(tmp_path / "k.db")
    (tmp_path / "there.db").write_bytes(b"mine")
    monkeypatch.setattr(module, "backup", lambda conn, dest: (_ for _ in ()).throw(OSError("the disk is full")))
    with pytest.raises(OSError):
        module.backup_new(c, tmp_path / "new.db")
    with pytest.raises(FileExistsError):
        module.backup_new(c, tmp_path / "there.db")
    c.close()
    assert not (tmp_path / "new.db").exists() and (tmp_path / "there.db").read_bytes() == b"mine"


def test_two_backups_within_one_second_have_two_names(home, monkeypatch):
    from fsh.commands import db as commands
    from fsh.run import Ctx, run
    monkeypatch.setattr(commands, "default_backup_path", lambda path, suffix="": path.parent / "backups" / f"knowledge-20260101T000000Z{suffix}.db")
    ctx = Ctx(str(home / "knowledge.db"), str(home), str(home), "hashing", "", None, False, 0, "2026-01-01T00:00:00Z", None)
    assert [json.loads(run(["backup"], ctx).out)["data"]["path"].rsplit("/", 1)[-1] for _ in range(2)] == ["knowledge-20260101T000000Z.db", "knowledge-20260101T000000Z-1.db"]


@pytest.mark.parametrize("again", [None, ["https://new.example"]])
def test_ppl_r10_a_page_from_before_the_index_keeps_its_links(db, again):
    """Migration 011 made `page_accounts` and did not fill it."""
    db.execute("DELETE FROM page_accounts")
    assert missing(db) == [], "PPL-R10: not stored again yet"
    if again:
        content.add_content(db, page(PAGE, again), 1)
        assert missing(db) == [], "PPL-R10: stored again with other links"
