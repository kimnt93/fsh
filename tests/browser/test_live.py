"""One page each of three open sources, with the real Firefox and the real rules. By hand: `uv run pytest -m live -k browser`."""

from __future__ import annotations

import sys

import pytest

from fsh.browser.reader import Reader
from fsh.core import sites, sources
from tests import conftest
from tests.browser.conftest import link_browser

PAGES = {"arxiv": ("https://arxiv.org/abs/1706.03762", "Attention Is All You Need"), "hackernews": ("https://news.ycombinator.com/item?id=1", "Y Combinator"),
         "bluesky": ("https://bsky.app/profile/bsky.app", "Bluesky")}


@pytest.mark.live
@pytest.mark.parametrize("name", PAGES)
def test_the_browser_reads_one_page(name, user_home, monkeypatch, tmp_path):
    """A person's view of the page comes back between the marks. Whatever the page wanted to send besides reading was stopped."""
    for its in (conftest._guard, sys.modules.get("sitecustomize")):  # this test alone may leave the machine
        if hasattr(its, "local"):
            monkeypatch.setattr(its, "local", lambda host: True)
    link_browser(user_home)
    monkeypatch.setenv("FSH_HOME", str(tmp_path / "data"))
    address, words = PAGES[name]
    kept: list[dict] = []
    r = Reader(sites.of_entry(sources.entries()[name]), 1, lambda record: kept.append(record) or record["id"])
    try:
        said = r.call("open", {"address": address})
        sent = r._browser.guard.sent
        stopped = r._browser.guard.stopped
        print(f"\n{name}: {len(said)} characters, {sent} requests, stopped: {[(s[0], s[1][:80]) if isinstance(s, tuple) else s for s in stopped]}\n{said[:600]}")
        assert words in said
        r.call("done", {"result": "found"})
    finally:
        r.close()
