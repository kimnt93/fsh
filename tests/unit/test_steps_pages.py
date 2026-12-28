"""The nine pages of steps that come with fsh, and the six entries of the list that are guesses: what they say is checked here without a request."""

from __future__ import annotations

import hashlib

import pytest

from fsh.browser import guard, steps
from fsh.core import sites, sources

SIX = ("youtube", "reddit", "substack", "x", "linkedin", "facebook")
OPEN = ("arxiv", "hackernews", "bluesky")
# The marks of each version. A change of marks needs a new version and a new line here: a stored text names the version by which it was read.
MARKS = {
    ("youtube", 1): "4f1f6ea8bf70",
    ("reddit", 1): "b17a66a900f0",
    ("substack", 1): "b864561d0110",
    ("x", 1): "6110c447c4c5",
    ("linkedin", 1): "eabebd66f46c",
    ("facebook", 1): "e5069fab8795",
    ("arxiv", 1): "ddd8d525eeed",
    ("hackernews", 1): "1615a97c1786",
    ("bluesky", 1): "a47080159ced",
}


def entry(site: str) -> sites.Site:
    return sites.of_entry(sources.entries()[site])


def test_there_are_nine_pages():
    assert {p.stem for p in steps.folder().glob("*")} == {*SIX, *OPEN}


@pytest.mark.parametrize("site", [*SIX, *OPEN])
def test_new_marks_have_a_new_version(site):
    page = steps.shipped(site)
    assert page and MARKS.get((site, page.version)) == hashlib.sha256(steps._written(page.kinds).encode()).hexdigest()[:12], "the marks have changed: give the page a new `version` and this table a new line"


@pytest.mark.parametrize("site", [*SIX, *OPEN])
def test_a_page_of_steps_is_short_and_says_what_is_a_guess(site):
    """Its words go into the form of a tool with every session. A site that nobody has tried is a draft and says so."""
    page = steps.shipped(site)
    assert page and 100 < len(page.words) < 700 and "\n---" not in page.words
    assert site in OPEN or page.state == "draft" and "Nobody has tried these marks yet; they are guesses." in page.words
    assert page.find == entry(site).find


@pytest.mark.parametrize("site", SIX)
def test_the_entry_of_a_site_that_nobody_has_tried(site):
    """No list that loads with POST is allowed by the list itself, and the login is named, so that an import can say what it looked for."""
    e = sources.entries()[site]
    assert e.own and e.reads == () and e.find and e.never and bool(e.session) is (e.login != "none")


# --- harmless addresses, none of them loaded: they are made up here -----------------------------------------

PASS = {
    "youtube": ["/", "/@ana", "/@ana/videos", "/watch?v=abcdefghijk", "/results?search_query=how+to+buy+bonds", "/playlist?list=PLabc", "/channel/UCabc"],
    "reddit": ["/r/bonds/", "/r/bonds/new/", "/r/bonds/comments/1abc/how_to_buy_bonds/", "/r/bonds/comments/1abc/why_i_follow_rates/", "/user/ana/submitted/", "/search/?q=how%20to%20buy%20bonds"],
    "substack": ["/@ana", "//ana.substack.com/", "//ana.substack.com/archive", "//ana.substack.com/p/how-rates-move", "//ana.substack.com/p/what-to-buy-now"],
    "x": ["/", "/ana", "/ana/status/12", "/search?q=how%20to%20buy%20bonds&f=live", "/ana/with_replies", "/reportana"],
    "linkedin": ["/in/ana-lee/recent-activity/all/", "/company/bonds/posts/", "/posts/ana-lee_rates-activity-12-abcd", "/search/results/content/?keywords=buy%20bonds"],
    "facebook": ["/ana", "/ana/posts/pfbid0abc", "/groups/12/posts/34/", "/search/posts/?q=buy%20bonds", "/permalink.php?story_fbid=1&id=2"],
}
# The guard refuses these although they are harmless: a word that acts stands where such words stand. The pull request names them.
LOST = {
    "youtube": ["/watch?v=vote-abcdef"], "reddit": ["/r/bonds/comments/1abc/buy_bonds_now/", "/r/bonds/comments/1abc/order_flow/", "/search/?q=report"], "substack": ["//ana.substack.com/p/buy-bonds", "//ana.substack.com/p/order-flow"],
    "x": ["/buy_side"], "linkedin": ["/feed/update/urn:li:activity:12/"], "facebook": ["/share/p/abc/"],
}
SHUT = {
    "youtube": ["/live_chat?v=x", "/account", "/feed/history"], "reddit": ["/message/inbox/", "/chat", "/notifications", "/submit", "/settings"], "substack": ["/chat", "/inbox", "/account/settings"],
    "x": ["/messages", "/notifications", "/i/bookmarks", "/compose/post", "/settings/account", "/intent/follow"], "linkedin": ["/messaging/thread/1/", "/notifications/", "/mynetwork/", "/me"],
    "facebook": ["/messages/t/1", "/notifications", "/friends", "/settings"],
}


def at(site: str, path: str) -> str:
    front = {"x": "x.com", "substack": "substack.com"}.get(site, f"www.{site}.com")
    return f"https:{path}" if path.startswith("//") else f"https://{front}{path}"


@pytest.mark.parametrize("site,path", [(s, p) for s in SIX for p in PASS[s]])
def test_a_harmless_address_opens(site, path):
    assert guard.Rules(entry(site)).page(at(site, path)) is None


@pytest.mark.parametrize("site,path", [(s, p) for s in SIX for p in LOST[s]])
def test_a_harmless_address_that_the_guard_refuses(site, path):
    """Known, and not repaired here: whoever changes the words of the guard sees it in this list."""
    assert "acts" in str(guard.Rules(entry(site)).page(at(site, path)))


@pytest.mark.parametrize("site,path", [(s, p) for s in SIX for p in SHUT[s]])
def test_the_private_parts_stay_shut(site, path):
    assert guard.Rules(entry(site)).page(at(site, path))


def test_the_warnings_have_not_changed():
    """The switch counts for the warning that the user has seen; the new fields are no part of it."""
    assert hashlib.sha256("\n".join(entry(s).warning for s in SIX).encode()).hexdigest()[:12] == WARNINGS


WARNINGS = "3fbac312fbb9"
