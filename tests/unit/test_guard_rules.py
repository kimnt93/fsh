"""BRW-R1 and BRW-R2 on the pure part of the guard: every address and every request, without a browser. The same with the real one: `tests/browser/`."""

from __future__ import annotations

import json
from urllib.parse import quote

import pytest
from hypothesis import strategies as st

from fsh.browser import guard
from fsh.browser.guard import ACTIONS, PRIVATE, Ask, Rules
from fsh.core import sites, sources
from fsh.core.sources import Read
from logic.every import every

SITE = sites.of_entry(sources.entries()["invented"])._replace(open=(), never=("/chat", "#drawer"), also=("pictures.example",), reads=())
RULES = Rules(SITE)
AT = "https://invented.localhost"


# --- BRW-R2: words ----------------------------------------------------------------------------------------

def test_the_words_are_those_of_the_plan():
    assert len(ACTIONS) == 65 and len(PRIVATE) == 18
    for word in "follow unfollow like vote join leave subscribe reply send tweet share delete save pay logout mutation".split():
        assert word in ACTIONS
    for word in "messages inbox dm chat settings login oauth intent".split():
        assert word in PRIVATE


WORDS = st.sampled_from(sorted(ACTIONS | PRIVATE))
ALIKE = {"o": "о", "e": "е", "a": "а", "i": "і", "c": "с", "p": "р"}
WRITE = {
    "plain": str, "capital": str.capitalize, "large": str.upper, "a longer name": lambda w: w + "User", "with a line": lambda w: w + "_user", "with a number": lambda w: w + "7", "coded": lambda w: "".join(f"%{ord(c):02X}" for c in w),
    "coded twice": lambda w: "".join(f"%25{ord(c):02x}" for c in w), "one letter coded": lambda w: f"{w[:1]}%{ord(w[1]):02x}{w[2:]}", "another alphabet": lambda w: "".join(ALIKE.get(c, c) for c in w), "another alphabet, coded": lambda w: quote("".join(ALIKE.get(c, c) for c in w)),
    "an invisible letter": lambda w: w[:1] + "%E2%80%8B" + w[1:], "wide letters": lambda w: "".join(chr(ord(c) + 0xFEE0) for c in w), "with a file ending": lambda w: w + ".php", "behind a dot": lambda w: "api." + w, "two words": lambda w: w + "-user",
}
PLACES = ["/{}", "/{}/", "/a/{}/7", "/a?{}=1", "/a?x={}", "/a?x=1&{}", "/a?x=1;y={}", "/a#/{}", "/a#x?y={}", "/a?next=%2F{}%3Fid%3D1", "/a?next=https%3A%2F%2Fother.example%2F{}", "/a;{}/b", "/a?x=+{}+"]


@every(st.tuples(WORDS, st.sampled_from(sorted(WRITE)), st.sampled_from(PLACES)), ("follow", "one letter coded", "/{}"), ("follow", "a longer name", "/a?x={}"))
def test_brw_r2_a_word_that_acts_or_is_private_closes_an_address(word, how, where):
    url = AT + where.format(WRITE[how](word))
    assert RULES.page(url), f"BRW-R2: {url}, expected a refusal, got a pass"
    if word in ACTIONS:
        assert RULES.request(Ask("GET", url, "fetch")), f"BRW-R2: a request to {url}, expected a refusal, got a pass"


@pytest.mark.parametrize("path", ["/", "/feed?page=2", "/ana", "/ana/status/7", "/followers", "/likes", "/posting", "/replying-to-critics-of-bonds", "/how-to-pay-less-tax", "/search?q=how+to+follow+the+fed", "/search?q=buy%20or%20sell", "/topics/voters", "/a?order", "/sharesight",
                                  "/account-of-a-trader-in-1987", "/%C3%BCber", "/news/2026/12/27/rates.html", "/v1.2/list", "/chats", "/paper?sort=new"])
def test_brw_r2_what_stays_open(path):
    got = RULES.page(AT + path)
    assert got is None if path != "/a?order" else got  # `order` alone acts: a cost of the rule


@pytest.mark.parametrize("path", ["/chat", "/chat/7", "/CHAT/", "/%63hat", "/a/../chat", "/a/%2e%2e/chat", "/file.pdf", "/a/file.ZIP", "/a\\b", "/a b", "/a\nb"])
def test_brw_r2_what_is_closed_without_a_word(path):
    assert RULES.page(AT + path)


def test_a_list_of_pages_closes_the_others():
    rules = Rules(SITE._replace(open=("/{name}", "/{name}/status/{id}"), find=AT + "/search?q={words}"))
    for path, fine in {"/": True, "/ana": True, "/ana/": True, "/ana/status/7": True, "/search?q=x": True, "/ana/status": False, "/ana/status/7/8": False, "/ana%2Fstatus%2F7": True, "/a/b": False, "/ana/likes": False}.items():
        assert (rules.page(AT + path) is None) == fine, path
    assert rules.page(AT + "/settings") and rules.page(AT + "/follow")  # the list never opens more than the rule


# --- BRW-R2: hosts ----------------------------------------------------------------------------------------

LABEL = st.sampled_from(["invented", "localhost", "a", "notinvented", "www", "INVENTED", "Localhost", "xn--a", "1", "example", "com", "pictures"])


@every(st.tuples(st.lists(LABEL, min_size=1, max_size=4), st.sampled_from(["", "."]), st.sampled_from(["", ":443", ":80", ":8443", "@invented.localhost"]), st.sampled_from(["https", "http", "HTTPS", "ftp", "data", "javascript", "blob"])),
       (["invented", "localhost"], "", "", "https"), (["notinvented", "localhost"], "", "", "https"), (["invented", "localhost", "example"], "", "", "https"), (["example", "com"], "", "@invented.localhost", "https"))
def test_brw_r2_a_page_stays_on_the_hosts_of_the_site(labels, dot, behind, scheme):
    url = f"{scheme}://{'.'.join(labels)}{dot}{behind}/feed"
    belongs = [w.lower() for w in labels][-2:] == ["invented", "localhost"] and behind in ("", ":443") and scheme.lower() == "https"
    got = RULES.page(url)
    assert (got is None) == belongs, f"BRW-R2: {url}, expected {'a pass' if belongs else 'a refusal'}, got {got}"


def test_brw_r2_pictures_may_come_from_the_listed_hosts_and_pages_not():
    picture = Ask("GET", "https://pictures.example/a.png", "image")
    assert RULES.request(picture) is None and RULES.request(picture._replace(url="https://other.example/a.png")) and RULES.request(picture._replace(kind="document", page=True))


# --- BRW-R1 -----------------------------------------------------------------------------------------------

READ = Read("POST", f"{AT}/graphql", "operationName", "[A-Za-z]+Query")
LISTED = Rules(SITE._replace(reads=(READ,)))


def sent(given: object, **change: object) -> Ask:
    data = given if isinstance(given, bytes) else (given if isinstance(given, str) else json.dumps(given)).encode()
    return Ask("POST", f"{AT}/graphql", "fetch", body=data, content_type="application/json")._replace(**change)


GOOD = {"operationName": "TimelineQuery"}
FORM = "application/x-www-form-urlencoded"
PASS = {
    "a listed read": sent(GOOD), "with its variables": sent({**GOOD, "variables": {"id": 7, "text": "follow the money"}}), "with its text": sent({**GOOD, "query": "query TimelineQuery { posts { id } }"}),
    "as a form": sent("operationName=TimelineQuery&x=1", content_type=FORM), "with the name of its letters": sent(GOOD, content_type="application/json; charset=UTF-8"),
    **{f"{m} without a list": Ask(m, f"{AT}/feed", "fetch") for m in ("GET", "HEAD", "OPTIONS")},
}
STOP = {
    "the same address with another operation": sent({"operationName": "FollowMutation"}), "no operation": sent({}), "an operation that is no text": sent({"operationName": ["TimelineQuery"]}), "two of them, the listed one first": sent('{"operationName":"TimelineQuery","operationName":"FollowMutation"}'),
    "two of them, in a form": sent("operationName=TimelineQuery&operationName=FollowMutation", content_type=FORM), "another one in the address": sent(GOOD, url=f"{AT}/graphql?operationName=FollowMutation"), "a list of operations": sent([GOOD, {"operationName": "FollowMutation"}]),
    "a read by its name, a change by its text": sent({**GOOD, "query": "mutation TimelineQuery { follow(id: 7) }"}), "the same behind a comment": sent({**GOOD, "query": "# query\nmutation { follow }"}), "a text inside a field": sent({"operationName": "TimelineQuery", "x": json.dumps({"query": "mutation { a }"})}),
    "deep inside": sent({**GOOD, "extensions": {"a": [{"b": "subscription { a }"}]}}), "part of the name": sent({"operationName": "TimelineQuery\nFollowMutation"}), "a name with a word that acts": sent({"operationName": "followQuery"}), "a name with more behind it": sent({"operationName": "TimelineQueryX"}),
    "another kind of content": sent(GOOD, content_type="text/plain"), "no kind of content": sent(GOOD, content_type=""), "other letters": sent(GOOD, content_type="application/json; charset=utf-16"), "several parts": sent(GOOD, content_type="multipart/form-data; boundary=x"),
    "too large": sent({**GOOD, "x": "a" * guard.BODY}), "no body": sent(GOOD, body=None), "no JSON": sent("{"), "no text": sent(b"\xff\xfe"), "as deep as it goes": sent("[" * 60_000), "another path": sent(GOOD, url=f"{AT}/graphql/x"),
    "a query in the address with the same field": sent(GOOD, url=f"{AT}/graphql?operationName=TimelineQuery"), "another host below": sent(GOOD, url="https://api.invented.localhost/graphql"), "a form that is sent as a page": sent(GOOD, kind="document", page=True), "a beacon": sent(GOOD, kind="ping"),
    "a beacon to a listed address": sent(GOOD, kind="beacon"), "another window": sent(GOOD, ours=False),
    **{f"{m}, listed address": sent(GOOD, method=m) for m in ("PUT", "PATCH", "DELETE", "post", "CONNECT", "TRACE", "PROPFIND", "")},
    **{f"GET as {k}": Ask("GET", f"{AT}/feed", k) for k in ("websocket", "ping", "beacon", "cspreport", "", "something new")},
    **{f"GET to {u[:20]}": Ask("GET", u, "fetch") for u in ("https://foreign.example/", "wss://invented.localhost/", "data:text/html,x", "blob:https://invented.localhost/1", "about:blank", "file:///etc/passwd", "https://", "", "https://invented.localhost:22/", "http://invented.localhost/", "x" * 9000)},
}


@pytest.mark.parametrize("name", [*PASS, *STOP])
def test_brw_r1_only_reading_requests_leave(name):
    ask = PASS.get(name) or STOP[name]
    got = LISTED.request(ask)
    assert (got is None) == (name in PASS), f"BRW-R1: {name}: expected {'a pass' if name in PASS else 'a stop'}, got {got}"


def test_brw_r1_a_list_of_the_user_counts_too():
    ask = sent({"operationName": "HomeQuery"})
    assert RULES.request(ask) and Rules(SITE, (Read("POST", f"{AT}/graphql", "operationName", "HomeQuery"),)).request(ask) is None
    assert Rules(SITE, (Read("POST", f"{AT}/graphql", "", ""),)).request(ask) is None  # without an operation the address alone counts
    assert Rules(SITE, (Read("POST", f"{AT}/graphql", "", ""),)).request(sent({"query": "mutation { a }"}))


def test_what_the_user_sees_of_a_stopped_request():
    for body, shown in (({"operationName": "HomeMutation", "secret": "PLANTED"}, "operationName=HomeMutation"), ({"secret": "PLANTED"}, ""), ({"action": "PLANTED with words"}, ""), ("PLANTED", "")):
        assert guard.shown_operation(sent(body)) == shown
