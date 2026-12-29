"""One page each of three open sources, with the real Firefox and the real rules. By hand: `uv run pytest -m live -k browser -s`.

A page of a stranger loads once, so one load has to tell enough when it goes wrong: what went out, what was stopped and by which rule, and when the first
text stood there. No word of the page is printed."""

from __future__ import annotations

import sys
import threading
import time
from collections import Counter
from collections.abc import Callable
from urllib.parse import urlsplit

import pytest

from fsh.browser import guard
from fsh.browser.reader import Reader
from fsh.core import sites, sources
from tests import conftest, fakesite
from tests.browser.conftest import link_browser

PAGES = {"arxiv": ("https://arxiv.org/abs/1706.03762", "Attention Is All You Need"), "hackernews": ("https://news.ycombinator.com/item?id=1", "Y Combinator"),
         "bluesky": ("https://bsky.app/profile/bsky.app", "Bluesky")}
PATIENCE = 20  # seconds in which a text may still come after `open` has answered
SEEN = "() => (document.body ? document.body.innerText : '').trim().length"
PAINTED = "() => { const p = performance.getEntriesByName('first-contentful-paint')[0]; return [document.readyState, p ? Math.round(p.startTime) : null]; }"


def load(r: Reader, address: str, words: str, counted: Callable[[], None] = lambda: None) -> tuple[bool, str]:
    """Opens one page. Were the words in the answer, and the report: numbers, addresses without their query, and rules. `counted` is called when it knows how
    much text was there with the answer."""
    g, page = r._browser.guard, r._browser.guard.page
    assert page
    answers: Counter[str] = Counter()
    page.on("response", lambda a: answers.update([str(a.status)]))
    page.on("requestfailed", lambda q: answers.update(["no answer, or stopped"]))
    page.on("pageerror", lambda e: answers.update(["errors of its scripts"]))
    began = time.monotonic()
    said = r.call("open", {"address": address})
    opened = time.monotonic() - began
    at_once = length = page.evaluate(SEEN)
    counted()
    while not length and time.monotonic() - began < opened + PATIENCE:
        page.wait_for_timeout(200)
        length = page.evaluate(SEEN)
    first = time.monotonic() - began
    state, painted = page.evaluate(PAINTED)
    lines = [f"answered after {opened:.1f} s, {len(said)} characters, refused: {said.split(':')[0] if said.startswith('REFUSED') else 'no'}, HTTP {g.status}",
             f"text on the page: {at_once} characters then" + ("" if at_once else f", {length} after {first:.1f} s" if length else f", still none after {first:.1f} s") + f"; first painted after {painted} ms; {state}",
             f"requests: {g.sent} allowed, {len(g.stopped)} stopped, {len(g._open)} without an end; {dict(answers)}"]
    for (method, where, why), times in Counter((s.method, "{0.netloc}{0.path}".format(urlsplit(s.url))[:120], s.why) for s in g.stopped).items():
        lines.append(f"stopped {times} times: {method} {where}: {why}")
    return words in said, "\n  ".join(lines)


@pytest.mark.live
@pytest.mark.parametrize("name", PAGES)
def test_the_browser_reads_one_page(name, user_home, monkeypatch, tmp_path):
    """A person's view of the page comes back. Whatever the page wanted to send besides reading was stopped."""
    for its in (conftest._guard, sys.modules.get("sitecustomize")):  # this test alone may leave the machine
        if hasattr(its, "local"):
            monkeypatch.setattr(its, "local", lambda host: True)
    link_browser(user_home)
    monkeypatch.setenv("FSH_HOME", str(tmp_path / "data"))
    r = Reader(sites.of_entry(sources.entries()[name]), 1, lambda record: record["id"])
    try:
        found, told = load(r, *PAGES[name])
        print(f"\n{name}: {told}")
    finally:
        r.close()
    assert found, told


@pytest.mark.parametrize("late", [False, True])
def test_the_report_of_a_page_says_what_was_stopped_and_when_a_text_came(reader, net_site, monkeypatch, late):
    """The same on the invented site: a text that comes only after the answer is told apart from one that never comes, and no word of the page is told."""
    monkeypatch.setattr(guard, "LATE", 0 if late else guard.LATE)
    answered = threading.Event()

    def script(hit):
        answered.wait(PATIENCE) if late else time.sleep(1.5)  # on a busy computer fsh looks at the page later than after any time that stands here
        return (200, {"Content-Type": "text/javascript"}, "document.querySelector('main').innerHTML = '<p>built by the script</p>'")
    net_site.pages["/ana"] = '<link rel="stylesheet" href="/static/ReactCrop-718b.css?v=secret"><main></main><script src="/static/app.js" defer></script>'
    net_site.pages["/static/app.js"] = script
    found, told = load(reader(), "/ana", "built by the script", answered.set)
    assert found is not late, told
    assert "2 allowed, 1 stopped" in told and f"{fakesite.HOST}:{net_site.port}/static/ReactCrop-718b.css: `react` in it acts" in told and "HTTP 200" in told
    assert ("0 characters then, 19 after " in told) is late and "built" not in told and "secret" not in told, told
