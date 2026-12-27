"""PPL-R11 of `logic.json`: no call of an agent makes an own record for somebody whom the data tie to a known person; only the owner does, in a terminal.
`evidence.tied` says what a tie is. Every person, account and id here is invented."""

from __future__ import annotations

import json
import sqlite3
from typing import Any, NamedTuple

import pytest
from hypothesis import strategies as st

from fsh.core import content, evidence, person_merge, persons
from fsh.core.db import connect
from fsh.core.output import CliError
from logic.every import every
from tests.integration import terminal
from tests.integration.test_owner_commands import not_the_user
from tests.integration.test_proposal_rules import copy_of, owner, stored, tried
from tests.integration.test_tie_rules import LINK, ORCID, OTHER_ORCID, PAGE, SITE, TEXTS, THIRD_ORCID, WHO, page
from tests.integration.test_tie_rules import call as other_call
from tests.integration.test_tie_rules import rows, world  # noqa: F401 - `world` is a fixture

ALL = ("person_calls", "person_reviews", "person_review_keys", "person_decisions", "mention_keys", "name_words")


class Fact(NamedTuple):
    """One thing that a record says about its person: an account, a page or an id."""

    account: evidence.Account | None = None
    page: str | None = None
    id: tuple[str, str] | None = None


def account(platform: str, handle: str = "", number: str = "") -> Fact:
    return Fact(account=evidence.Account(platform, number, handle))


# Each fact with the ways in which a record may write it. The check reads the fact, the product what was written.
WRITTEN: list[tuple[Fact, list[dict[str, Any]]]] = [
    (account("x", "ada"), [{"aliases": [{"platform": p, "alias": a}]} for p, a in (("x", "ada"), ("Twitter", "@ADA"), ("x.com", " @Ada "), ("x", "https://x.com/Ada/"), ("", "https://twitter.com/ada"))]
     + [{"homepage": "https://x.com/ada/"}, {"external_ids": {"twitter": "@ada"}}, {"external_ids": {"profile": "https://x.com/ada"}}]),
    (account("mastodon", "ada_m"), [{"aliases": [{"platform": "Mastodon", "alias": "@ada_m"}]}]),
    (account("threads", "ada_t"), [{"aliases": [{"platform": "threads", "alias": "https://www.threads.net/@ada_t"}]}, {"homepage": "threads.net/@ada_t"}]),
    (account("forum.example", "ada_f"), [{"aliases": [{"platform": "forum.example", "alias": "u/Ada_F"}]}]),
    (account("forum.example", number="12"), [{"aliases": [{"platform": "forum.example", "alias": "12"}]}]),
    (account("bluesky", "ada.sky"), [{"aliases": [{"platform": "bsky", "alias": "Ada.sky"}]}, {"homepage": "https://bsky.app/profile/ada.sky"}]),
    (account("github", "ada-code"), [{"aliases": [{"platform": "github", "alias": "Ada-Code"}]}, {"homepage": "https://github.com/ada-code"}, {"external_ids": {"github": "ada-code"}}]),
    (account("x", "ben"), [{"aliases": [{"platform": "x", "alias": "ben"}]}]),
    (account("x", "nobody_yet"), [{"aliases": [{"platform": "x", "alias": "nobody_yet"}]}, {"homepage": "https://x.com/nobody_yet"}]),
    (account("github", "nobody-too"), [{"aliases": [{"platform": "github", "alias": "@nobody-too"}]}]),
    (Fact(page=PAGE), [{"homepage": PAGE}, {"homepage": PAGE.replace("https://", "http://www.") + "/"}, {"external_ids": {"site": PAGE + "/#top"}}]),
    (Fact(page=SITE), [{"homepage": SITE.replace("ada", "ADA") + "/"}]),
    (Fact(page="https://nobody.example"), [{"homepage": "https://nobody.example"}]),
    (Fact(id=("orcid", ORCID)), [{"external_ids": {"orcid": ORCID}}, {"external_ids": {"ORCID_id": "https://orcid.org/" + ORCID}}]),
    (Fact(id=("orcid", THIRD_ORCID)), [{"external_ids": {"orcid": THIRD_ORCID}}]),
    (Fact(id=("openalex", "A1")), [{"external_ids": {"openalex": "a1"}}, {"external_ids": {"openalex_id": "https://openalex.org/A1"}}]),
    (Fact(id=("openalex", "A7")), [{"external_ids": {"openalex": "A7"}}])]
ONE = st.sampled_from([(fact, way) for fact, ways in WRITTEN for way in ways])
NAMES = st.sampled_from(["Ada Example", "Zoe Other", "Somebody Else"])


def written(name: str, said: list[tuple[Fact, dict[str, Any]]]) -> tuple[dict[str, Any], list[Fact]]:
    """The record, and the facts that stand in it: of two homepages only one is left."""
    out: dict[str, Any] = {"id": persons.slugify(name), "canonical_name": name}
    facts = []
    for fact, way in said:
        (key, value), = way.items()
        if key == "aliases":
            out[key] = [*out.get(key, []), *value]
        elif key == "homepage" and key not in out:
            out[key] = value
        elif key == "external_ids" and not set(value) & set(out.get(key, {})):
            out[key] = {**out.get(key, {}), **value}
        else:
            continue
        facts.append(fact)
    return out, facts


RECORD = st.builds(written, NAMES, st.lists(ONE, max_size=3))


def tied_to(db: sqlite3.Connection, facts: list[Fact], accounts: tuple[evidence.Account, ...] = ()) -> set[str]:
    """Worked out a second time: every known person is looked at, whoever the matcher finds worth a look."""
    known, mine = persons._Known(db), [f.account for f in facts if f.account]
    refused = [(persons.resolve_id(db, d["person_id"]), json.loads(d["said_json"])) for d in db.execute(
        "SELECT d.person_id, r.said_json FROM person_decisions d JOIN person_reviews r ON r.id = d.review_id WHERE d.by = 'owner' AND d.answer = 'not_same' AND d.removed_at IS NULL")]
    found = set()
    for r in db.execute("SELECT id FROM persons WHERE status = 'active'").fetchall():
        known.person(r["id"])
        p, not_her = known._stored[r["id"]], [said for who, said in refused if who == r["id"]]
        held = [*p.accounts, *(a for x in p.pages for a in x.accounts)]
        told_apart = [a for a in (*mine, *accounts) if any(evidence.same_account(a, evidence.account(said)) for said in not_her)]
        if any(evidence.same_account(a, h) for a in mine if a not in told_apart for h in held):
            found.add(r["id"])
        pages, ids = {evidence.page_key(f.page) for f in facts if f.page}, [f.id for f in facts if f.id]
        if not told_apart and (pages & {evidence.page_key(x.url) for x in p.pages} or any(i in p.registry.get(kind, ()) for kind, i in ids)):
            found.add(r["id"])
    return found


def everything(db: sqlite3.Connection) -> dict[str, list[tuple]]:
    return {**stored(db), **{t: [tuple(r) for r in db.execute(f"SELECT * FROM {t} ORDER BY 1, 2")] for t in ALL}}


def people(db: sqlite3.Connection) -> set[str]:
    return {r[0] for r in db.execute("SELECT id FROM persons")}


@pytest.fixture
def db(world):  # noqa: F811
    c = copy_of(world)
    yield c
    c.close()


# --- any mix of calls ---------------------------------------------------------------------------------------------------------------------------

STEP = st.one_of(
    st.tuples(st.just("upsert"), RECORD), st.tuples(st.just("upsert"), RECORD), st.tuples(st.just("file"), st.lists(RECORD, min_size=2, max_size=3)), st.tuples(st.just("complete"), RECORD), st.tuples(st.just("complete"), RECORD),
    st.tuples(st.just("text and make"), st.sampled_from(TEXTS), ONE, NAMES), st.tuples(st.just("text"), st.sampled_from(TEXTS), ONE, NAMES), st.tuples(st.just("new"), st.integers(0, 9), st.none() | RECORD),
    st.tuples(st.just("other"), st.sampled_from(["link add"]), WHO, LINK), st.tuples(st.just("other"), st.just("merge"), WHO, WHO), st.tuples(st.just("page"), st.sampled_from([["https://x.com/nobody_yet"], ["https://github.com/nobody-too"], []])))


def mention(content_id: str, one: tuple[Fact, dict[str, Any]], name: str) -> tuple[dict[str, Any], list[Fact]]:
    """What an agent hands in who writes the account of a text as it writes that of a record."""
    fact, way = one
    said: dict[str, Any] = {"content_id": content_id, "role": "author", "name": name}
    if fact.id:
        return {**said, "registry": {fact.id[0]: fact.id[1]}}, [fact]
    if fact.page:
        return {**said, "links": [fact.page + "/"]}, [fact]
    if "aliases" in way and way["aliases"][0]["platform"] and not fact.account.account_id:  # type: ignore[union-attr]
        return {**said, "platform": way["aliases"][0]["platform"], "handle": way["aliases"][0]["alias"]}, [fact]
    return {**said, **{k: v for k, v in fact.account._asdict().items() if v}}, [fact]  # type: ignore[union-attr]


def play(world: sqlite3.Connection, steps: list[tuple]) -> None:  # noqa: F811
    db = copy_of(world)
    try:
        for n, (what, *how) in enumerate(steps):
            so_far, before, had = steps[:n + 1], everything(db), people(db)
            facts: list[list[Fact]] = []  # of each person that the call may store
            if what in ("upsert", "file"):
                given = how if what == "upsert" else how[0]
                facts = [f for _, f in given]
                ties = [tied_to(db, f) for f in facts]
                got = tried(persons.upsert_all, db, [record for record, _ in given], 1)
                if what == "upsert":
                    called = got if isinstance(got, CliError) else got[0]
                    if not isinstance(called, CliError) and called["status"] == "created" or isinstance(called, persons.Tied):
                        assert isinstance(called, persons.Tied) == bool(ties[0]), f"PPL-R11: tied to {ties[0] or 'nobody'}, and the answer is {called}; {so_far}"
                if isinstance(got, persons.Tied):
                    assert got.code == "CONFLICT" and all(i in str(got) for i in set().union(*(t for t, (at, *_) in zip(ties, got.ties) if at == 0))), f"PPL-R11: it names the known person: {got}"
            elif what == "complete":
                record, said = how[0]
                bare = "zoe-other" if "zoe-other" in had else next(iter(had))
                p = persons._Known(db).person(bare)
                held = db.execute("SELECT external_ids, homepage FROM persons WHERE id = ?", (bare,)).fetchone()
                got = tried(persons.upsert, db, {**record, "id": bare, "canonical_name": "Zoe Other", "aliases": []}, 1, True)
                if not isinstance(got, CliError) and p:
                    # What an update writes at once: an OpenAlex id that it did not have, and the homepage with the account that this may be.
                    news = [f for f in said if f.id and f.id[0] == "openalex" and f.id[1] not in p.registry.get("openalex", ()) or f.page or f.account and "homepage" in record and evidence.account_in(record["homepage"]) == f.account]
                    if record.get("homepage") and not held["homepage"]:
                        now = db.execute("SELECT external_ids, homepage FROM persons WHERE id = ?", (bare,)).fetchone()
                        assert not tied_to(db, news, p.accounts) - {persons.resolve_id(db, bare)}, f"PPL-R11: a bare record was completed into a second one: {dict(now)}; {so_far}"
            elif what in ("text", "text and make"):
                said, f = mention(*how)
                facts = [f]
                ties = [tied_to(db, f)]
                got = tried(persons.match, db, 1, given=[said], make=what == "text and make")
            elif what == "new":
                asked = [r for r in db.execute("SELECT * FROM person_reviews ORDER BY id") if set(json.loads(r["said_json"])) & {"name", "handle"}]
                r = asked[how[0] % len(asked)]
                about = json.loads(r["said_json"])
                own = evidence.account(about)
                f = [Fact(account=own)] * bool(own) + [Fact(page=u) for u in about.get("links", [])] + [Fact(id=(k, i)) for k, ids in evidence.registry_of(about.get("registry")).items() for i in ids]
                facts = [f]
                ties = [tied_to(db, f) | (tied_to(db, how[1][1]) if how[1] else set())]
                got = tried(persons.decide, db, r["id"], "new", "the source says so", str(about.get("name") or about["handle"]), ground="name", record=how[1][0] if how[1] else None, run_id=1)
            elif what == "page":
                got = tried(content.add_content, db, page(PAGE, how[0]), 1)
            else:
                got = tried(other_call, db, *how)
            assert not isinstance(got, CliError) or everything(db) == before, f"PPL-R11: refused, and yet something has changed: {got}; {so_far}"
            made = people(db) - had
            assert not made or facts, f"PPL-R11: {what} made {made}; {so_far}"
            assert len(made) <= sum(not t for t in ties) if made else True, f"PPL-R11: {made} beside {ties}; {so_far}"
    finally:
        db.close()


def said(name: str, *ways: tuple[int, int]) -> tuple[dict[str, Any], list[Fact]]:
    return written(name, [(WRITTEN[i][0], WRITTEN[i][1][j]) for i, j in ways])


def test_ppl_r11_any_calls_of_an_agent_make_no_second_record(world):  # noqa: F811
    @every(st.tuples(st.lists(STEP, min_size=1, max_size=5)), ([("upsert", said("Somebody Else", (6, 0)))],), ([("upsert", said("Somebody Else", (8, 0), (6, 0)))],), ([("upsert", said("Somebody Else", (8, 0))), ("complete", said("Zoe Other", (15, 0)))],), at_once=1)
    def any_calls(steps):
        play(world, steps)
    any_calls()


# --- each way, by itself ------------------------------------------------------------------------------------------------------------------------

HERS = [(i, j) for i, (fact, ways) in enumerate(WRITTEN) for j in range(len(ways)) if i in (0, 1, 2, 3, 4, 5, 6, 10, 11, 13, 15)]


@pytest.mark.parametrize("fact,way", HERS)
def test_ppl_r11_each_tie_in_each_writing_makes_no_record(db, fact, way):
    record, facts = said("Somebody Else", (fact, way))
    before, had = everything(db), people(db)
    assert tied_to(db, facts) == {"ada-example"}
    got = tried(persons.upsert, db, record, 1)
    if isinstance(got, CliError):
        assert got.code == "CONFLICT" and "ada-example (Ada Example)" in got.message and "person match" in got.hint and "--as owner" in got.hint, f"PPL-R11: {got}"
    else:
        assert (got["id"], got["status"]) == ("ada-example", "exists"), f"PPL-R11: with proof it is her: {got}"
    assert everything(db) == before and people(db) == had, "PPL-R11"


def test_ppl_r11_the_example_of_the_rule(db):
    had = people(db)
    made = persons.upsert(db, {"id": "new-one", "canonical_name": "New One", "aliases": [{"platform": "github", "alias": "nobody-has-it"}]}, 1)
    assert made["status"] == "created" and people(db) - had == {"new-one"}, "PPL-R11: allowed, 1 record"
    got = tried(persons.upsert, db, {"id": "new-two", "canonical_name": "New Two", "aliases": [{"platform": "github", "alias": "ada-code"}]}, 1)
    assert isinstance(got, persons.Tied) and people(db) - had == {"new-one"}, "PPL-R11: refused, 0 own records"


@pytest.mark.parametrize("fact", [6, 10, 15])
def test_ppl_r11_a_second_account_a_page_or_an_id_beside_a_free_account(db, fact):
    got = tried(persons.upsert, db, said("Somebody Else", (8, 0), (fact, 0))[0], 1)
    assert isinstance(got, persons.Tied) and got.ties == [(0, "somebody-else", ("ada-example",))], f"PPL-R11: {got}"


def test_ppl_r11_what_an_answer_brings_beside_the_question(db):
    """The question is free, and the record that comes with `new` names an account that is tied, or one that is known."""
    for n, (fact, there) in enumerate(((6, "tied"), (0, "known"), (10, "tied"), (15, "tied"))):
        rid = persons.match(db, 1, given=[{"content_id": TEXTS[1], "role": "author", "name": "Ada Example", "platform": "forum.example", "handle": f"somebody_{n}"}])[0]["review_id"]
        before, answer = everything(db), dict(ground="name", run_id=1)
        got = tried(persons.decide, db, rid, "new", "another one", "Ada Example", record=said("Somebody Else", (fact, 0))[0], **answer)
        assert isinstance(got, CliError) and got.code == "CONFLICT" and "ada-example" in got.message and everything(db) == before, f"PPL-R11: {there}: {got}"
        free = persons.decide(db, rid, "new", "another one", "Ada Example", record={"id": f"made-{n}", "canonical_name": "Ada Example", "aliases": [{"platform": "x", "alias": f"made_{n}"}]}, **answer)
        assert (free["answer"], free["person_id"]) == ("new", f"made-{n}"), "a record that ties nobody is made as before"


def test_ppl_r11_a_text_whose_account_is_written_as_an_address(db):
    for handle in ("https://github.com/ada-code", "github.com/Ada-Code/", "@ADA-code"):
        had = people(db)
        got = persons.match(db, 1, given=[{"content_id": TEXTS[1], "role": "author", "name": "Somebody Else", "platform": "github", "handle": handle}], make=True)[0]
        assert got["status"] == "review" and "ada-example" in [c["who"] for c in got["candidates"]], f"PPL-R11: {got}"
        assert people(db) == had and got["mention"]["handle"].lstrip("@").lower() == "ada-code", f"PPL-R11: {handle}: {got}"


@pytest.mark.parametrize("more", [{"external_ids": {"openalex": "A1"}}, {"homepage": PAGE + "/"}, {"homepage": "https://github.com/ada-code"}])
def test_ppl_r11_a_bare_record_is_not_completed_into_a_second_one(db, more):
    assert persons.upsert(db, {"id": "ada-example", "canonical_name": "Ada Example"}, 1)["id"] == "ada-example-2"
    before = everything(db)
    got = tried(persons.upsert, db, {"id": "ada-example-2", "canonical_name": "Ada Example", **more}, 1, True)
    assert isinstance(got, persons.Tied) and everything(db) == before, f"PPL-R11: {got}"
    assert persons.upsert(db, {"id": "ada-example-2", "canonical_name": "Ada Example", **more}, 1, True, by="owner")["status"] == "updated"
    again = persons.upsert(db, {"id": "ada-example-2", "canonical_name": "Ada Example", "bio": "Writes", **more}, 1, True)
    assert again["status"] == "updated", "what it has is no news"
    assert persons.upsert(db, {"id": "ada-example", "canonical_name": "Ada Example", "homepage": PAGE}, 1, True)["status"] == "updated", "her own page"


def test_ppl_r11_a_text_that_waits_ties_its_account(db):
    """The account of a text that names her page. The record names only the account."""
    asked = persons.match(db, 1, given=[{"content_id": TEXTS[1], "role": "author", "name": "Somebody Else", "platform": "forum.example", "handle": "other", "links": [PAGE]}])[0]
    assert asked["status"] == "review"
    got = tried(persons.upsert, db, {"id": "somebody-else", "canonical_name": "Somebody Else", "aliases": [{"platform": "forum.example", "alias": "@Other"}]}, 1)
    assert isinstance(got, persons.Tied), f"PPL-R11: {got}"


def test_ppl_r11_somebody_who_was_merged_counts_as_the_one_they_are_now(db):
    person_merge.merge(db, "ada-example", "zoe-other", None, "owner")
    got = tried(persons.upsert, db, said("Somebody Else", (6, 0))[0], 1)
    assert isinstance(got, persons.Tied) and got.ties[0][2] == ("zoe-other",) and "zoe-other (Zoe Other)" in got.message, f"PPL-R11: {got}"


# --- what stays as it is ------------------------------------------------------------------------------------------------------------------------

def test_ppl_r11_a_namesake_without_a_tie_gets_an_own_record(db):
    got = persons.upsert(db, {"id": "ada-example", "canonical_name": "Ada Example", "affiliation": "Fabrikam", "homepage": "https://another.example", "aliases": [{"platform": "x", "alias": "another_ada"}]}, 1)
    assert (got["id"], got["status"], [p["id"] for p in got["same_name"]]) == ("ada-example-2", "created", ["ada-example"]), f"PPL-R3: {got}"


def test_ppl_r11_the_same_call_again_is_unchanged_also_when_the_data_have_tied_the_two_since(db):
    record = said("Somebody Else", (8, 0))[0]
    assert persons.upsert(db, record, 1)["status"] == "created"
    content.add_content(db, page(PAGE, ["https://x.com/nobody_yet"]), 1)
    assert tied_to(db, [account("x", "nobody_yet")]) == {"somebody-else", "ada-example"}
    before = everything(db)
    assert persons.upsert(db, record, 1)["status"] == "unchanged" and everything(db) == before


def test_ppl_r11_whom_the_owner_has_told_apart_is_free_again(db):
    asked = persons.match(db, 1, given=[{"content_id": TEXTS[1], "role": "author", "name": "Somebody Else", "platform": "github", "handle": "ada-code"}])[0]["review_id"]
    owner(db, asked, "not-same", "ada-example")
    for more in ({}, {"homepage": PAGE}, {"external_ids": {"openalex": "A1"}}, {"aliases": [{"platform": "x", "alias": "nobody_yet"}], "homepage": PAGE}):
        c = copy_of(db)
        record = {"id": "somebody-else", "canonical_name": "Somebody Else", **more, "aliases": [{"platform": "github", "alias": "ada-code"}, *more.get("aliases", [])]}
        assert persons.upsert(c, record, 1)["status"] == "created", f"the owner has said that it is not her: {more}"
        c.close()
    got = tried(persons.upsert, db, {"id": "somebody-else", "canonical_name": "Somebody Else", "homepage": PAGE}, 1)
    assert isinstance(got, persons.Tied), "PPL-R11: they have said it of that account, not of her page"


def test_ppl_r11_a_file_is_stored_whole_or_not_at_all(db):
    free, tied = said("New One", (8, 0))[0], said("Somebody Else", (6, 0))[0]
    before = everything(db)
    got = tried(persons.upsert_all, db, [free, tied, {**free, "id": "x", "aliases": [], "external_ids": {"openalex": "A1"}}], 1)
    assert isinstance(got, persons.Tied) and [d["path"] for d in got.details] == ["/1", "/2"] and "none of 3 people was stored" in got.message and everything(db) == before, f"PPL-R11: {got}"
    got = tried(persons.upsert_all, db, [free, {"id": "No"}], 1)
    assert got.code == "VALIDATION_ERROR" and got.message.startswith("person 1 of the file") and "none of 2" in got.message and everything(db) == before
    got = tried(persons.upsert_all, db, [{"id": "one", "canonical_name": "One", "external_ids": {"openalex": "A7"}}, {"id": "two", "canonical_name": "Two", "external_ids": {"openalex": "A7"}}], 1)
    assert isinstance(got, persons.Tied) and "another person of this file" in got.message and everything(db) == before
    assert [p["status"] for p in persons.upsert_all(db, [free, free], 1)] == ["created", "unchanged"]


# --- the command: who is the owner --------------------------------------------------------------------------------------------------------------

@pytest.fixture
def home(world, tmp_path):  # noqa: F811
    there = connect(tmp_path / "knowledge.db")
    world.backup(there)
    there.close()
    (tmp_path / "tied.json").write_text(json.dumps(said("Somebody Else", (6, 0))[0]))
    (tmp_path / "free.json").write_text(json.dumps(said("New One", (8, 0))[0]))
    (tmp_path / "all.json").write_text(json.dumps([said("New One", (8, 0))[0], said("Somebody Else", (6, 0))[0]]))
    return tmp_path


@pytest.mark.parametrize("file", ["tied", "all"])
def test_ppl_r11_only_what_is_typed_in_a_terminal_makes_the_record(home, file):
    argv, word = ("upsert", "--file", str(home / f"{file}.json"), "--run", "1"), "somebody-else"
    before = rows(home)
    for given in [*not_the_user(word), dict(types=f"{word}\n", extra=["--by", "agent"])]:
        extra = given.pop("extra", [])
        got = terminal.fsh(home, "person", *argv, *extra, FSH_BY="owner", FSH_YES="1", **given)
        assert got["ok"] is False and got["error"]["code"] in ("CONFLICT", "USAGE"), f"PPL-R11: {given}: {got}"
        assert {k: v for k, v in rows(home).items() if k not in ("agent_runs", "leases")} == {k: v for k, v in before.items() if k not in ("agent_runs", "leases")}, f"PPL-R11: a refusal changes nothing: {given}"
    assert terminal.fsh(home, "person", *argv, "--by", "owner", types="\n")["error"]["code"] == "USAGE", "no option takes the place of the typed word"
    text, got = terminal.talk(home, "person", *argv, steps=[("to go on", f"{word}\n")])
    assert "ada-example (Ada Example)" in text and got and got["ok"], got
    made = got["data"] if file == "tied" else got["data"]["persons"][-1]
    assert (made["id"], made["status"]) == (word, "created"), f"PPL-R11: the owner can: {got}"


def test_ppl_r11_in_a_terminal_nobody_is_asked_without_a_tie(home):
    got = terminal.fsh(home, "person", "upsert", "--file", str(home / "free.json"), "--run", "1")
    assert got["ok"] and got["data"]["status"] == "created", got
    assert terminal.fsh(home, "person", "upsert", "--file", str(home / "free.json"), "--run", "1")["data"]["status"] == "unchanged"


def test_ppl_r11_what_the_owner_has_seen_must_still_be_so(db):
    record = said("Somebody Else", (6, 0))[0]
    seen = tried(persons.upsert, db, record, 1).ties
    db.execute("UPDATE person_links SET person_id = 'zoe-other' WHERE url = ?", (PAGE,))
    before = everything(db)
    got = tried(persons.upsert_all, db, [record], 1, False, "owner", seen)
    assert got.code == "CONFLICT" and "has changed" in got.message and everything(db) == before
