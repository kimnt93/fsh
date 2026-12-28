"""The marks of the three open sites on one real page each, with the real Firefox, robots.txt and pace. By hand: `uv run pytest -m live -k steps -s`.

What is stored goes into a list in memory and is thrown away. No word, name or address from a page is printed: numbers and names of fields only."""

from __future__ import annotations

import sys
from collections import Counter

import pytest

from fsh.browser import steps
from fsh.browser.reader import Reader
from fsh.core import sites, sources
from tests import conftest
from tests.browser.conftest import link_browser

PAGES = {"arxiv": "https://arxiv.org/abs/1706.03762", "hackernews": "https://news.ycombinator.com/item?id=8863", "bluesky": "https://bsky.app/profile/bsky.app"}


@pytest.mark.live
@pytest.mark.parametrize("name", PAGES)
def test_the_marks_of_an_open_site_fit(name, user_home, monkeypatch, tmp_path):
    """The page of steps begins as a draft here, whatever fsh ships: after this run it is tested, by the rule that every run goes through."""
    for its in (conftest._guard, sys.modules.get("sitecustomize")):  # this test alone may leave the machine
        if hasattr(its, "local"):
            monkeypatch.setattr(its, "local", lambda host: True)
    link_browser(user_home)
    monkeypatch.setenv("FSH_HOME", str(tmp_path / "data"))
    draft = steps.shipped(name)._replace(state="draft", checked=None)
    monkeypatch.setattr(steps, "shipped", lambda site: draft if site == name else None)
    kept: list[dict] = []
    r = Reader(sites.of_entry(sources.entries()[name]), 1, lambda record: kept.append(record) or record["id"])
    try:
        first = r.call("open", {"address": PAGES[name]}).split("\n")[0]
        r.call("look", {"all": True})
        look = r._last
        assert look, first
        ids = [n for n, p in look.number.items() if p.kind == "post"][:50]
        said = r.call("read", {"ids": ids or [look.whole]})
        lacks = Counter(f for p in look.posts for f in p.missing)
        told = f"{first}; {len(look.posts)} posts, {sum(not p.missing for p in look.posts)} complete, without: {dict(lacks)}; {len(kept)} stored; {said.split(':')[0] if said.startswith('REFUSED') else 'read'}"
        r.call("done", {"result": "found"})
    finally:
        r.close()
    print(f"\n{name}: {told}")
    assert steps.of(name).state == "tested", told
    assert len(kept) >= draft.least and all(k["author"]["handle"] and k["url"] and (k["published_at"] or k["extra"]["time_said"]) and k["segments"][0]["text"] for k in kept), told
