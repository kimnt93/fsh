"""PPL-R11 of `logic.json`: the quick way to the pages that link to an account (`_Known.linking`) answers as the way that read every page of everybody.
Every person, account, page and id here is invented."""

from __future__ import annotations

import json
import sqlite3
from collections import Counter
from typing import Any

import pytest
from hypothesis import strategies as st

from fsh.core import content, evidence, migrations, persons, runs
from fsh.core.db import dumps, loads
from logic.every import every
from tests.integration.test_proposal_rules import copy_of

CHANNEL, OTHER_CHANNEL, DID = "UCabcdefghijklmnopqrstuv", "UCabcdefghijklmnopqrstuV", "did:plc:Ada123"
ORCID, OTHER_ORCID = "0099-0000-0000-0011", "0099-0000-0000-0038"
PEOPLE = ("ada", "ben", "zoe")

# The same few accounts in every writing that a page may have for them, and what only looks like them.
LINKS = ["https://x.com/strasse", "http://www.X.com/@STRASSE/", "https://twitter.com/Straße?s=1", "https://x.com/ｓtrasse", "https://x.com/Stra\tsse", "https://x.com/strasse/status/1", "https://x.com/strasse2",
         "https://x.com/kim", "https://x.com/\u212aim", 'https://x.com/a"b', "https://x.com/a\\b", "https://strasse.substack.com", "https://strasse.substack.com/p/one", "https://reddit.com/u/Kim", "https://old.reddit.com/user/kim/",
         "https://news.ycombinator.com/user?id=Kim", "https://www.youtube.com/@Kim", f"https://youtube.com/channel/{CHANNEL}", f"https://youtube.com/channel/{OTHER_CHANNEL}", f"https://bsky.app/profile/{DID}",
         "https://bsky.app/profile/kim.sky", "https://elsewhere.example/strasse", "https://github.com/kim", "not an address", ""]
OWN = [{"platform": p, "handle": h} for p, h in [("x", "strasse"), ("twitter", "@Straße"), ("x", "KIM"), ("x", 'a"b'), ("x", "a\\b"), ("substack", "strasse"), ("reddit", "u/kim"), ("hackernews", "kim"), ("youtube", "kim"),
                                               ("bluesky", "kim.sky"), ("github", "kim"), ("github", "nobody"), ("forum.example", "kim")]]
OWN += [{"platform": "youtube", "account_id": CHANNEL}, {"platform": "youtube", "account_id": CHANNEL, "handle": "kim"}, {"platform": "youtube", "account_id": "UC-of-somebody-else", "handle": "kim"},
        {"platform": "bluesky", "account_id": DID}, {"platform": "bluesky", "account_id": DID.lower(), "handle": "kim.sky"}, {"platform": "x", "account_id": "77", "handle": "strasse"}]
PAGES = [f"https://page-{i}.example/about" for i in range(4)]
WRITTEN = ["{}", "{}/", "{}?utm_source=a", "{}#part"]  # as the address of a link may be written, for one page

some = lambda values, most: st.lists(st.sampled_from(values), max_size=most)  # noqa: E731
PAGE = st.tuples(st.sampled_from(["stored", "stored", "before the index", "in ASCII", "gone since"]), some(LINKS, 4), some(LINKS, 2))
LINK = st.tuples(st.sampled_from(PEOPLE), st.integers(0, len(PAGES) - 1), st.sampled_from(WRITTEN), st.sampled_from(["confirmed", "confirmed", "confirmed", "needs_review", "rejected"]), st.sampled_from([None, None, *OWN[:13]]))
OTHER = st.one_of(st.tuples(st.just("alias"), st.sampled_from(PEOPLE), st.sampled_from(OWN[:13])), st.tuples(st.just("text"), st.sampled_from(PEOPLE), st.sampled_from(OWN)), st.tuples(st.just("id"), st.sampled_from(PEOPLE), st.sampled_from([{"orcid": ORCID}, {"openalex": "A1"}])),
                  st.tuples(st.just("source"), st.sampled_from(PEOPLE), st.sampled_from(OWN[:13])), st.tuples(st.just("merge"), st.just("zoe"), st.just("ben")))
RECORD = st.fixed_dictionaries({"accounts": st.lists(st.sampled_from(OWN), max_size=3)}, optional={"links": some([*PAGES, *(p + "/" for p in PAGES), "https://x.com/kim"], 2), "registry": st.sampled_from([{"orcid": ORCID}, {"orcid": OTHER_ORCID}, {"openalex": "A1"}])})


class Whole(persons._Known):
    """As it was: every page of every confirmed link is read and parsed for each command."""

    def linking(self, own: evidence.Account) -> set[str]:
        owners: dict[str, set[str]] = {}
        for r in self.conn.execute("SELECT DISTINCT person_id, url FROM person_links WHERE match_status = 'confirmed'"):
            owners.setdefault(persons.web_content_id(r["url"]), set()).add(r["person_id"])
        found = set()
        for page, them in owners.items():
            linked = [a for r in self.conn.execute("SELECT links_json FROM contents WHERE id = ?", (page,)) for link in loads(r[0], []) if (a := evidence.account_in(link))]
            linked += persons._accounts_in(r[0] for r in self.conn.execute("SELECT key FROM page_accounts WHERE content_id = ?", (page,)))
            found |= them if any(evidence.same_account(own, a) for a in linked) else set()
        return found


@pytest.fixture(scope="module")
def world():
    db = sqlite3.connect(":memory:", isolation_level=None)
    db.row_factory = sqlite3.Row
    migrations.migrate(db)
    run = runs.start_run(db, "test", "g", "manual", "none")
    for pid in PEOPLE:
        persons.upsert(db, {"id": pid, "canonical_name": f"{pid.title()} Example"}, run)
    db.execute("INSERT INTO contents (id, platform, content_type, title, process_status) VALUES ('web:text', 'web', 'article', 'A text', 'new')")
    yield db
    db.close()


def fill(db: sqlite3.Connection, pages: list[tuple], links: list[tuple], others: list[tuple]) -> None:
    for i, (how, first, then) in enumerate(pages):
        url, cid = PAGES[i], persons.web_content_id(PAGES[i])
        if how in ("stored", "gone since"):
            for of in (first, then) if how == "gone since" else (first,):
                content.add_content(db, {"id": cid, "platform": "web", "content_type": "page", "url": url, "title": f"{len(of)} links", "links": of, "fetch_method": "test", "segments": []}, 1)
        else:
            db.execute("INSERT INTO contents (id, platform, content_type, url, title, links_json) VALUES (?, 'web', 'page', ?, 'A page', ?)", (cid, url, json.dumps(first, ensure_ascii=how == "in ASCII")))
    for pid, i, written, status, account in links:
        db.execute("INSERT OR IGNORE INTO person_links (person_id, url, kind, platform, handle, match_status, evidence) VALUES (?, ?, 'website', ?, ?, ?, 'she says so')",
                   (pid, written.format(PAGES[i]), account["platform"] if account else "", account["handle"] if account else None, status))
    for n, (what, pid, given) in enumerate(others):
        if what == "alias":
            db.execute("INSERT OR IGNORE INTO person_aliases (alias_key, alias, platform, person_id) VALUES (?, ?, ?, ?)", (persons.alias_key(given["handle"]), given["handle"], given["platform"], pid))
        elif what == "text":
            m = evidence.mention(role="author", **given)
            keys = evidence.keys(m, None)
            mid = db.execute("INSERT INTO mentions (content_id, subject, role, said_json, status, person_id, proof) VALUES ('web:text', ?, 'author', ?, 'linked', ?, 'x')", (f"{keys[0]} {n}", dumps(m), pid)).lastrowid
            db.executemany("INSERT INTO mention_keys (key, mention_id) VALUES (?, ?)", [(k, mid) for k in keys])
        elif what == "id":
            db.execute("UPDATE persons SET external_ids = ? WHERE id = ?", (json.dumps(given), pid))
        elif what == "source":
            sid = f"{evidence.platform_of(given['platform'])}:user:{evidence.handle_of(given['handle'])}"
            db.execute("INSERT OR IGNORE INTO sources (id, platform, kind, person_id) VALUES (?, ?, 'user', ?)", (sid, given["platform"], pid))
            db.execute("INSERT INTO person_appearances (person_id, source_id, role, match_status, evidence) VALUES (?, ?, 'owner', 'confirmed', 'x')", (pid, sid))
        else:
            db.execute("UPDATE persons SET merged_into = ?, status = 'merged' WHERE id = ?", (given, pid))


def test_ppl_r11_the_quick_way_to_a_page_ties_the_same_people(world):
    met: Counter[str] = Counter()

    # Since her page was stored anew only the index says to whom it linked: to a number and a handle, and so not to that handle beside another number.
    gone = ([("gone since", ["https://www.youtube.com/@Kim", f"https://youtube.com/channel/{CHANNEL}"], ["https://elsewhere.example/strasse"])], [("ada", 0, "{}", "confirmed", None)], [])

    by_id = [([("stored", [], [])], [("ada", 0, "{}", "confirmed", None)], [("id", "ada", i)], {"accounts": [], "registry": i}) for i in ({"orcid": ORCID}, {"openalex": "A1"})]

    @every(st.tuples(st.lists(PAGE, min_size=1, max_size=4), st.lists(LINK, min_size=1, max_size=4), st.lists(OTHER, max_size=3), RECORD), *((*gone, {"accounts": [own]}) for own in OWN if own["platform"] == "youtube"), *by_id, at_once=1)
    def the_same(pages, links, others, record):
        db = copy_of(world)
        try:
            fill(db, pages, links, others)
            quick, whole = persons._Known(db), Whole(db)
            for given in OWN:
                own = evidence.account(given)
                assert (got := quick.linking(own)) == (want := whole.linking(own)), f"PPL-R11: {own}: {got} and not {want}"
                met["by a page"] += bool(want)
            accounts = list(filter(None, map(evidence.account, record["accounts"])))
            facts = persons._Facts(accounts, record.get("links", []), record.get("registry", {}))
            got, want = quick.tied_to(facts), whole.tied_to(facts)
            assert got == want, f"PPL-R11: {facts}: {got} and not {want}"
            met["tied"] += bool(want)
            for pid in want:
                for a in accounts or [None]:
                    c = evidence._weigh(evidence.mention(links=facts.links, registry=facts.registry, **(a._asdict() if a else {})), quick._stored[pid], frozenset(), frozenset())
                    met.update([*c.proof, *(what for what, _ in c.hints if what in evidence.TIES)])
        finally:
            db.close()
    the_same()
    kinds = {"tied", "by a page", "same ORCID iD", *evidence.TIES}
    assert kinds <= set(met) and any(k.startswith("same account on ") for k in met), f"every kind of tie is among the stores: {met}"
