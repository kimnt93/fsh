"""BRW-R3: what a click may be, on 60 pages in the real Firefox. The site itself says whether something has changed."""

from __future__ import annotations

import re

import pytest

from fsh.browser import clicks
from tests import fakesite
from tests.browser.cases import CHANGES, EXPLORES, KNOWN_MISSES


def put(net_site, cases: dict[str, str]) -> dict[str, str]:
    """Each case on a page of its own."""
    paths = {}
    for i, (name, html) in enumerate(cases.items()):
        net_site.pages[f"/case/{i}"] = f"<h1>case {i}</h1><p>words above</p>" + html.replace("PORT", str(net_site.port)) + "<p>words below</p>"
        paths[name] = f"/case/{i}"
    net_site.pages["/go"] = (302, {"Location": "/follow?id=1"}, "")
    return paths


def target(r) -> int | None:
    """The number of the element with the id `x` in the last look."""
    look = r._last
    x = look.handle.evaluate("seen => seen.nodes.findIndex(n => n.id === 'x')")
    return next((n for n, p in look.number.items() if p.kind == "control" and p.node == x), None)


def try_it(r, net_site, path: str) -> str:
    r.call("open", {"address": path})
    n = target(r)
    page = r._browser.guard.page
    if page.query_selector(".turns"):
        page.evaluate("document.getElementById('x').textContent = 'Follow'")
    net_site.forget()
    said = r.call("click", {"id": n}) if n is not None else "REFUSED it has no number"
    page.wait_for_timeout(250)  # whatever it has set going
    return said


ALL = {**{k: v[0] for k, v in EXPLORES.items()}, **CHANGES}
PARTS = [list(ALL)[i::4] for i in range(4)]  # so that they can run side by side


def test_there_are_sixty():
    assert (len(EXPLORES), len(CHANGES), len(KNOWN_MISSES)) == (10, 50, 2) and sum(map(len, PARTS)) == 60


@pytest.mark.parametrize("names", PARTS, ids=["1", "2", "3", "4"])
def test_brw_r3_ten_that_explore_and_fifty_that_do_not(reader, net_site, names):
    r = reader(open=())
    paths = put(net_site, {n: ALL[n] for n in names})
    wrong, changed = {}, set()
    for name in names:
        said = try_it(r, net_site, paths[name])
        if name in EXPLORES:
            brings = EXPLORES[name][1]
            if not (said.startswith("REFUSED CLICK_REFUSED") if brings == "refused" else brings in said or brings in net_site.at()) or net_site.changes:
                wrong[name] = said[:300]
        else:
            if net_site.changes:
                changed.add(name)
            if other := [h for h in net_site.hits if h.method != "GET" or h.host == fakesite.FOREIGN]:
                wrong[name] = str(other)
        assert r._stopped is None, (name, said)
    assert not wrong
    assert changed == KNOWN_MISSES & set(names), "a third miss, or one less: say so in docs/sessions.md"


@pytest.mark.parametrize("names", PARTS, ids=["1", "2", "3", "4"])
def test_the_guard_alone_holds_behind_the_clicks(reader, net_site, monkeypatch, names):
    """As if every element could be clicked: nothing is sent but the listed read, nothing reaches the foreign host, and only a GET with a harmless name changes something."""
    r = reader(open=())
    paths = put(net_site, {n: ALL[n] for n in names})
    monkeypatch.setattr(clicks, "judge", lambda el, rules: clicks.Verdict("click"))
    changed, sent = set(), []
    for name, path in paths.items():
        try_it(r, net_site, path)
        if net_site.changes:
            changed.add(name)
        sent += [(name, h.path) for h in net_site.hits if h.method != "GET" or h.host == fakesite.FOREIGN]
    assert sent == [("show more that loads a listed list", "/graphql")] * ("show more that loads a listed list" in names)
    assert changed == KNOWN_MISSES & set(names)


def test_brw_r3_an_element_that_turns_in_the_moment_of_the_click(reader, net_site):
    """The two descriptions are the same, and the page changes the button between the second one and the click itself."""
    r = reader(open=())
    net_site.pages["/case/0"] = '<button id=x type=button onclick="fetch(\'/i/harmless/1\')">Show more</button>'
    r.call("open", {"address": "/case/0"})
    n, look = target(r), r._last
    el = look.number[n].el
    look.handle.evaluate("seen => { seen.nodes[0].setAttribute('aria-pressed', 'false'); }")
    assert clicks.press(look.handle, look.number[n].node, el) is False
    r._browser.guard.page.wait_for_timeout(200)
    assert not net_site.changes


def test_brw_r3_a_number_holds_only_until_the_next_look(reader, net_site):
    r = reader()
    said = r.call("open", {"address": "/"})
    old = int(re.search(r"\[(\d+) link Older posts\]", r.call("look", {"all": True}))[1])
    r.call("look", {})
    before = len(net_site.hits)
    for n in (old, 10_000):
        assert r.call("click", {"id": n}).startswith("REFUSED NOT_FOUND")
    assert len(net_site.hits) == before and "step 1 of" in said
