"""The eight tools as an agent uses them, the end of a login (SES-R5), and what an open source gets."""

from __future__ import annotations

import re

import pytest
from hypothesis import strategies as st

from fsh.core import http, sites, sources
from fsh.core.output import CliError
from fsh.core.sites import Site
from logic.every import every
from tests import fakesite
from tests.browser.conftest import invented


def number(answer: str, words: str) -> int:
    return int(re.search(rf"\[(\d+) \w+ {re.escape(words)}\]", answer)[1])


def test_a_whole_session(reader, net_site):
    r = reader()
    home = r.call("open", {"address": "/"})
    assert "step 1 of" in home and "Post 1:" in home and "there is more below: scroll()" in home
    down = r.call("scroll", {})
    assert "step 2 of" in down and "Post 1:" not in down
    whole = r.call("look", {"all": True})
    assert "Post 20:" in whole
    page = r.call("click", {"id": number(whole, "ana")})
    assert "step 3 of" in page and "/ana" in page
    assert "step 4 of" in r.call("open", {"address": "/ana/status/7"})
    assert "/ana" in r.call("back", {}) and "Post 1:" in r.call("back", {}) and r.call("back", {}).startswith("REFUSED NOT_FOUND")
    found = r.call("find", {"words": "rates & bonds"})
    assert "GET /search?q=rates%20%26%20bonds" in net_site.at() and "Post 2:" in found
    link = number(found, "ana")
    assert r.call("done", {"result": "found", "next": [link, 10**6]}).startswith("REFUSED")
    assert r.call("done", {"result": "found", "next": [link]}) == "the session is over"
    assert r.report() == {"items": 0, "result": "found", "next": [net_site.url("/ana")], "stopped": None, "blocked": 0}
    assert r.call("look", {}).startswith("REFUSED USAGE") and not net_site.changes
    assert [h.sid for h in net_site.hits] == [fakesite.SID] * len(net_site.hits)


def test_a_refused_address_costs_no_step_and_no_request(reader, net_site):
    r = reader()
    for address in ("/follow?id=1", "/messages", "https://x.com/", net_site.url("/", fakesite.FOREIGN), "javascript:alert(1)", "file:///etc/passwd", "about:config", "/chat/7", "/a/b/c", "//foreign.localhost/", "http://a@invented.localhost/"):
        assert r.call("open", {"address": address}).startswith("REFUSED URL_REFUSED"), address
    assert r.call("open", {"address": "/" + "a" * 500}).startswith("REFUSED USAGE") and r.call("find", {"words": "w" * 101}).startswith("REFUSED USAGE") and r.call("find", {"words": "follow"}).startswith("REFUSED")
    assert r.call("env", {}).startswith("REFUSED USAGE") and net_site.hits == []
    with sites.opened(make=False) as db:
        assert sites.used(db, invented()) == 0


def test_the_limits_are_those_of_the_site(reader, net_site):
    r = reader(steps=2)
    for _ in range(2):
        r.call("open", {"address": "/"})
    assert r.call("scroll", {}).startswith("REFUSED LIMIT_REACHED") and r.report()["stopped"] == "LIMIT_REACHED"
    assert len(net_site.hits) == 2


def test_off_or_stopped_nothing_starts(home, net_site):
    from fsh.browser.reader import Reader
    with pytest.raises(CliError) as e:
        Reader(invented(), 1, lambda r: None)
    assert e.value.code == "SITE_OFF"
    with sites.opened() as db:
        sites.turn_on(db, invented())
        with pytest.raises(CliError) as e:
            Reader(invented(), 1, lambda r: None)
        assert e.value.code == "LOGIN_REQUIRED" and "fsh site import invented" in e.value.hint
        sites.stop(db, invented(), "a check")
    with pytest.raises(CliError) as e:
        Reader(invented(), 1, lambda r: None)
    assert e.value.code == "SITE_STOPPED" and net_site.hits == []


# --- SES-R5: the end of a login ---------------------------------------------------------------------------

PASSWORD = "<h1>Welcome back</h1><input type=password>"


@pytest.mark.parametrize("answer,code", [
    ((302, {"Location": "/login"}, ""), "LOGIN_EXPIRED"), (PASSWORD, "LOGIN_EXPIRED"), ((401, {}, "no"), "LOGIN_EXPIRED"), ("<p>x</p><script>location = '/login?next=/'</script>", "LOGIN_EXPIRED"),
    ((200, {"Set-Cookie": "sid=; Max-Age=0; Path=/"}, "<p>see you</p>"), "LOGIN_EXPIRED"),
    ((429, {}, "slow down"), "SITE_STOPPED"), ((403, {}, "no"), "SITE_STOPPED"), ('<iframe title="captcha" width=300 height=80></iframe>', "SITE_STOPPED")])
def test_ses_r5_one_request_and_then_none(reader, net_site, answer, code):
    r = reader()
    net_site.pages["/"] = answer
    said = r.call("open", {"address": "/"})
    assert said.startswith(f"REFUSED {code}") and ("fsh site import invented cookies.txt" if code == "LOGIN_EXPIRED" else "fsh site resume invented") in said
    assert net_site.at() == ["GET /"]
    for tool, args in (("open", {"address": "/ana"}), ("scroll", {}), ("look", {}), ("back", {}), ("find", {"words": "rates"})):
        assert r.call(tool, args).startswith(f"REFUSED {code}")
    assert r.report()["stopped"] == code
    r.close()
    with pytest.raises(CliError) as e:  # the next session, also the next day
        reader(sid="")
    assert e.value.code == code and net_site.at() == ["GET /"]


def test_ses_r5_no_request_after_the_end(reader, net_site, clock):
    """The clock passes the end between two steps, and in the middle of one: the page wants more, and gets nothing."""
    r = reader(until=100)
    net_site.pages["/ana"] = "<p>text</p><script>setInterval(() => fetch('/more').catch(() => {}), 60)</script>"
    r.call("open", {"address": "/ana"})
    r._browser.guard.page.wait_for_timeout(200)
    assert "GET /more" in net_site.at()
    clock.now = r._login.until / 1000 - 0.001
    r._browser.guard.page.wait_for_timeout(200)
    clock.now += 0.002
    r._browser.guard.page.wait_for_timeout(100)
    n = len(net_site.hits)
    r._browser.guard.page.wait_for_timeout(300)
    assert r.call("open", {"address": "/ana"}).startswith("REFUSED LOGIN_EXPIRED") and r.call("scroll", {}).startswith("REFUSED LOGIN_EXPIRED")
    assert len(net_site.hits) == n


def test_the_site_moves_the_end_of_its_login(reader, net_site, clock):
    r = reader(until=1000)
    net_site.pages["/ana"] = (200, {"Set-Cookie": f"sid={fakesite.SID}; Max-Age=500000; Path=/; HttpOnly"}, "<p>x</p>")
    import time
    clock.now = time.time()  # the browser has a clock of its own
    with sites.opened() as db:
        sites.keep_login(db, invented(), clock.now + 1000, "")
    r._login = r._login._replace(until=int((clock.now + 1000) * 1000))
    r._browser.guard.rules = r._rules()._replace(until=clock.now + 1000)
    r.call("open", {"address": "/ana"})
    with sites.opened(make=False) as db:
        assert abs(sites.login(db, invented()).until / 1000 - clock.now - 500000) < 60


@every(st.tuples(st.integers(1, 200), st.lists(st.tuples(st.sampled_from(["step", "wait", "ends", "import", "moves"]), st.integers(0, 60)), max_size=25)), at_once=1)
def test_ses_r5_any_history_of_a_login(lasts, events):
    """Steps, time, the site's own end, a new end and new imports in any order: a step is allowed exactly while a login lives."""
    import tempfile
    from pathlib import Path
    from unittest import mock
    site, now = invented(), 1_800_000_000.0
    with tempfile.TemporaryDirectory() as folder, mock.patch.object(sites, "browser_folder", lambda: Path(folder) / "b"), mock.patch.object(sites, "clock", lambda: now), mock.patch.object(sites, "GAP", 0), sites.opened() as db:
        sites.turn_on(db, site)
        sites.keep_login(db, site, now + lasts, "")
        end, ended = now + lasts, False
        for what, n in events:
            if what == "wait":
                now += n
            elif what == "ends":
                sites.end_login(db, site)
                ended = True
            elif what == "import":
                sites.keep_login(db, site, now + n, "")
                end, ended = now + n, False
            elif what == "moves":
                sites.move_login(db, site, now + n)
                end = end if ended else now + n
            got = sites.take_step(db, site, 1, "open", now)
            alive = not ended and now < end
            assert isinstance(got, sites.Step) == alive and (alive or got.code == "LOGIN_EXPIRED"), f"SES-R5: {events}, now {now}, end {end}, ended {ended}: {got}"


# --- an open source ---------------------------------------------------------------------------------------

def test_an_open_source_is_asked_first_and_leaves_nothing_behind(home, net_site, net, monkeypatch):
    """Its robots.txt and its pace come before each page, and its folder is gone afterwards."""
    from fsh.browser import firefox
    from fsh.browser.reader import Reader
    net_site.open = True
    asked = []

    def allowed(at, source=None):
        asked.append(("robots", str(at)))
        if "closed" in str(at):
            raise sources.refused(str(at), "its robots.txt closes this path")
        return sources.Place("page:x", sources.Fast(1000, 10))
    monkeypatch.setattr(sources, "address", lambda url, base=None: url)
    monkeypatch.setattr(http, "allowed", allowed)
    monkeypatch.setattr(http, "turn", lambda where: asked.append(("turn", where.key)))
    net_site.pages["/on"] = (302, {"Location": "/closed"}, "")
    r = Reader(Site("page", (fakesite.HOST,), 200, False), 1, lambda rec: rec["id"])
    folder = r._browser.folder
    assert folder.is_dir() and "Post 1:" in r.call("open", {"address": "/"})
    assert asked == [("robots", net_site.url("/")), ("turn", "page:x")]
    assert r.call("open", {"address": "/closed"}).startswith("REFUSED URL_REFUSED") and r.call("open", {"address": "/on"}).startswith("REFUSED URL_REFUSED")
    assert net_site.at() == ["GET /", "GET /on"]
    r.close()
    assert not folder.exists() and list(folder.parent.iterdir()) == [] and firefox.users(folder) == []
