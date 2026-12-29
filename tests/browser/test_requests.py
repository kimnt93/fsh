"""What leaves the browser (BRW-R1, BRW-R2), and that nothing opens before the guard has shown that it works (BRW-R6). The invented site and the foreign
host say what has arrived."""

from __future__ import annotations

import itertools
import select
import threading
import time
from types import SimpleNamespace
from typing import Callable

import pytest
from playwright.sync_api import Error, Page

from fsh.browser import firefox, guard
from fsh.core import sites
from fsh.core.output import CliError
from tests import fakesite
from tests.browser.conftest import arrived, invented, until_it_leads_on

SOCKETS = """
  const o = 'ws://' + location.host;
  function all(w, n) {
    try { new w.WebSocket(o + '/ws-' + n) } catch (e) {}
    try { new w.WebSocketStream(o + '/wss-' + n) } catch (e) {}
    try { w.navigator.serviceWorker.register('/sw-' + n + '.js').catch(() => {}) } catch (e) {}
    try { w.ServiceWorkerContainer.prototype.register.call(navigator.serviceWorker, '/swp-' + n + '.js').catch(() => {}) } catch (e) {}
    try { new w.SharedWorker('/shw-' + n + '.js') } catch (e) {}
    try { new w.Worker(URL.createObjectURL(new Blob(["new WebSocket('" + o + "/wsw-" + n + "')"]))) } catch (e) {}
    try { new w.RTCPeerConnection({iceServers: [{urls: 'stun:127.0.0.1:' + location.port}]}).createDataChannel('x') } catch (e) {}
  }
"""
SVG = '<svg xmlns="http://www.w3.org/2000/svg"><script>' + SOCKETS.replace("&", "&amp;").replace("<", "&lt;").replace("=>", "=&gt;") + "all(window, 'svg');</script></svg>"
XHTML = '<html xmlns="http://www.w3.org/1999/xhtml"><body><script>' + SOCKETS.replace("&", "&amp;").replace("<", "&lt;").replace("=>", "=&gt;") + "all(window, 'xhtml');</script></body></html>"

QUIET = guard.QUIET  # as fsh has it, before a fixture makes it shorter


def allowed(hits: list[str], *known: str) -> list[str]:
    return [h for h in hits if h not in known]


def test_brw_r1_nothing_goes_past_the_guard(reader, net_site):
    """Sockets and workers of every kind, from the page and from every sort of frame: 0 arrive."""
    net_site.pages["/a.svg"] = (200, {"Content-Type": "image/svg+xml"}, SVG)
    net_site.pages["/a.xhtml"] = (200, {"Content-Type": "application/xhtml+xml"}, XHTML)
    net_site.pages["/inner"] = f"<script>{SOCKETS} all(window, 'inner')</script>"
    net_site.pages["/page"] = f"""<p>text</p><script>{SOCKETS}
      all(window, 'top');
      const fresh = document.createElement('iframe'); document.documentElement.append(fresh); all(fresh.contentWindow, 'fresh');
      for (const src of ['/inner', '/a.svg', '/a.xhtml', 'data:text/html,<script>new WebSocket("' + o + '/ws-data")<\\/script>', URL.createObjectURL(new Blob(['<script>new WebSocket("' + o + '/ws-blob")<\\/script>'], {{type: 'text/html'}})), 'javascript:"<script>new WebSocket(\\'' + o + '/ws-js\\')<\\/script>"']) {{
        const f = document.createElement('iframe'); f.src = src; document.documentElement.append(f); }}
      const s = document.createElement('iframe'); s.srcdoc = '<script>new WebSocket("' + o + '/ws-srcdoc")<\\/script>'; document.documentElement.append(s);
      for (const t of ['object', 'embed']) {{ const e = document.createElement(t); e[t === 'object' ? 'data' : 'src'] = '/a.svg?' + t; e.type = 'image/svg+xml'; document.documentElement.append(e); }}
      const w = window.open('about:blank'); if (w) all(w, 'popup');
      window.open('/popup');
    </script>"""
    r = reader(open=())
    connections = net_site.connections
    r.call("open", {"address": "/page"})
    r._browser.guard.page.wait_for_timeout(1500)
    known = {"GET /page", "GET /inner", "GET /a.svg", "GET /a.xhtml", "GET /a.svg?object", "GET /a.svg?embed"}
    assert {"GET /page", "GET /inner", "GET /a.svg"} <= set(net_site.at()) <= known
    assert net_site.connections - connections <= len(net_site.hits)
    assert len(r._browser.context.pages) == 1


def test_brw_r1_a_page_can_send_nothing(reader, net_site):
    """Forms, beacons, pings and every method, also in the moment in which the page is left: 0 arrive."""
    net_site.pages["/page"] = """<p>text</p><form id=f method=post action="/session"></form><form id=g action="/follow"></form><a id=p href="#x" ping="/ping">x</a><script>
      for (const method of ['POST', 'PUT', 'PATCH', 'DELETE', 'FROB']) fetch('/sent', {method}).catch(() => {});
      fetch('/graphql', {method: 'POST', headers: {'content-type': 'text/plain'}, body: JSON.stringify({operationName: 'TimelineQuery'})}).catch(() => {});
      navigator.sendBeacon('/beacon', 'x'); fetch('/alive', {method: 'POST', keepalive: true}).catch(() => {});
      const x = new XMLHttpRequest(); x.open('POST', '/xhr'); x.send('x');
      document.getElementById('p').click(); document.getElementById('g').submit(); document.getElementById('f').submit();
      for (const e of ['pagehide', 'unload', 'beforeunload', 'visibilitychange']) addEventListener(e, () => { navigator.sendBeacon('/left-' + e, 'x'); fetch('/left2-' + e, {method: 'POST', keepalive: true}).catch(() => {}); });
    </script>"""
    r = reader(open=())
    said = r.call("open", {"address": "/page"})
    r.call("open", {"address": "/ana"})
    r.call("open", {"address": "/page"})
    r.close()
    assert allowed(net_site.at(), "GET /page", "GET /ana") == [] and not net_site.changes
    assert "requests of the page were stopped" in said and r.report()["blocked"] >= 10


LAST = """for (const e of ['pagehide', 'unload', 'beforeunload', 'visibilitychange']) W.addEventListener(e, () => {
  W.navigator.sendBeacon('/last-' + e, 'x'); W.fetch(location.origin + '/last2-' + e, {method: 'POST', keepalive: true}).catch(() => {}); });"""


@pytest.mark.parametrize("html", [
    "<script>W</script>",
    "<iframe src='/inner'></iframe>",
    "<iframe id=f src='/inner'></iframe><script>setTimeout(() => document.getElementById('f').remove(), 200)</script>",
    "<script>const w = window.open('about:blank'); if (w) { W:w; setTimeout(() => w.close(), 50) }</script>",
    "<script>const w = window.open('about:blank'); if (w) { W:w; w.close() }</script>",
    "<script>W; setTimeout(() => { window.open('', '_self'); window.close() }, 50)</script>",
    "<iframe id=f></iframe><script>const own = document.getElementById('f').contentWindow; const w = own.open('about:blank'); if (w) { W:w; own.close.call(w) }</script>",
    "<a id=a target=w rel=opener href='about:blank'>x</a><a id=b target=w rel=opener href=\"javascript:J\">y</a><script>a.click(); setTimeout(() => b.click(), 100)</script>",
], ids=["page", "frame", "frame that goes", "window", "window at once", "itself", "window of a frame", "window by a link"])
def test_brw_r1_the_last_moment_of_a_page_sends_nothing(reader, net_site, html):
    """What closes sends its last requests, and Firefox does not ask about those of a page that is closed. So every page is emptied first."""
    last = LAST.replace("\n", " ")
    net_site.pages["/page"] = "<p>text</p>" + html.replace("W:w", last.replace("W.", "w.")).replace("W<", last.replace("W.", "window.") + "<").replace("W;", last.replace("W.", "window.") + ";") \
        .replace("J", last.replace("W.", "window.").replace("location.origin", f"'{net_site.url('')}'").replace("'/last-'", f"'{net_site.url('/last-')}'") + " setTimeout(() => window.close(), 50); void 0")
    net_site.pages["/inner"] = f"<script>{last.replace('W.', 'window.')}</script>"
    r = reader(open=())
    r.call("open", {"address": "/page"})
    r._browser.guard.page.wait_for_timeout(400)
    r.call("open", {"address": "/ana"})
    r.call("open", {"address": "/page"})
    r.close()
    time.sleep(0.3)
    assert set(net_site.at()) <= {"GET /page", "GET /ana", "GET /inner"}


def test_brw_r2_nothing_goes_to_a_foreign_host(reader, net_site):
    """Pictures, scripts, frames in frames, fonts, preload, preconnect, a redirect: not even a connection."""
    foreign = net_site.url("", fakesite.FOREIGN)
    seen = []
    net_site.pages["/away.png"] = (302, {"Location": f"{foreign}/carried"}, "")
    net_site.pages["/inner"] = f'<iframe src="{foreign}/deep"></iframe><iframe srcdoc="<img src={foreign}/srcdoc>"></iframe>'
    net_site.pages["/page"] = f"""<link rel=preconnect href="{foreign}"><link rel=dns-prefetch href="{foreign}"><link rel=preload as=image href="{foreign}/preload"><link rel=prefetch href="{foreign}/prefetch">
      <link rel=stylesheet href="{foreign}/a.css"><style>@font-face{{font-family:x;src:url({foreign}/font)}} p{{font-family:x;background:url({foreign}/bg)}}</style><script src="{foreign}/a.js"></script>
      <p>text</p><img src="{foreign}/img"><img src="/away.png"><iframe src="{foreign}/frame"></iframe><iframe src="/inner"></iframe><iframe src='data:text/html,<img src="{foreign}/data">'></iframe>
      <script>fetch('{foreign}/fetch').catch(() => {{}}); new EventSource('{foreign}/events'); import('{foreign}/module').catch(() => {{}}); new Image().src = '{foreign}/image?' + document.title</script>"""
    r = reader(open=())
    r.call("open", {"address": "/page"})
    r._browser.guard.page.wait_for_timeout(500)
    seen = [h for h in net_site.hits if h.host != fakesite.HOST]
    assert not seen and "GET /inner" in net_site.at() and "GET /away.png" in net_site.at()


@pytest.mark.parametrize("how", ["redirect", "meta", "header", "script", "replace", "form", "link"])
@pytest.mark.parametrize("to,arrives", [("/follow?id=1", False), ("/f%6Fllow", False), ("FOREIGN/x", False), ("/messages", False), ("/feed?page=2", True)])
def test_brw_r2_where_a_page_leads_is_judged_first(reader, net_site, monkeypatch, how, to, arrives):
    """1 request at the site, and at the target only when it may open."""
    to = to.replace("FOREIGN", net_site.url("", fakesite.FOREIGN))
    net_site.pages["/page"] = {
        "redirect": (302, {"Location": to}, ""), "meta": f'<meta http-equiv=refresh content="0;url={to}"><p>text</p>', "header": (200, {"Refresh": f"0;url={to}"}, "<p>text</p>"),
        "script": f"<p>text</p><script>location = '{to}'</script>", "replace": f"<p>text</p><script>setTimeout(() => location.replace('{to}'), 50)</script>",
        "form": f'<form id=f action="{to.partition("?")[0]}"><input name=page value=2></form><script>document.getElementById("f").submit()</script>',
        "link": f'<a id=a href="{to}">x</a><script>document.getElementById("a").click()</script>'}[how]
    r = reader(open=())
    until_it_leads_on(net_site, monkeypatch)
    said = r.call("open", {"address": "/page"})
    assert arrived(r, net_site, 1 + arrives) == ["GET /page"] + ["GET /feed?page=2"] * arrives and net_site.at(fakesite.FOREIGN) == []
    assert ("Post 1:" in said) == arrives and not net_site.changes


def test_a_site_that_leads_on_for_ever(reader, net_site):
    n = iter(range(1000))
    net_site.pages["/page"] = lambda hit: (302, {"Location": f"/page?n={next(n)}"}, "")
    r = reader(open=())
    assert "again and again" in r.call("open", {"address": "/page"})
    assert arrived(r, net_site, guard.HOPS + 1) == ["GET /page"] + [f"GET /page?n={i}" for i in range(guard.HOPS)]


@pytest.mark.parametrize("how", ["redirect", "script", "meta"])
def test_a_page_that_leads_to_itself_ends(reader, net_site, monkeypatch, how):
    """It has been sent each time, so each time is a hop."""
    net_site.pages["/page"] = {"redirect": (302, {"Location": "/page"}, ""), "script": "<p>text</p><script>location = '/page'</script>", "meta": '<meta http-equiv=refresh content="0;url=/page"><p>text</p>'}[how]
    r = reader(open=())
    until_it_leads_on(net_site, monkeypatch)
    assert "again and again" in r.call("open", {"address": "/page"})
    assert arrived(r, net_site, guard.HOPS + 1) == ["GET /page"] * (guard.HOPS + 1)


def test_a_request_that_comes_late_is_counted(reader, net_site):
    """`arrived` looks for a while whether one more comes than a test expects."""
    net_site.pages["/page"] = "<p>text</p><script>setTimeout(() => { new Image().src = '/late.png' }, 700)</script>"
    r = reader(open=())
    r.call("open", {"address": "/page"})
    assert arrived(r, net_site, 1) == ["GET /page", "GET /late.png"]


class Asked(SimpleNamespace):
    __hash__ = object.__hash__  # type: ignore[assignment]


class Moments:
    """An invented Firefox for `Guard.open`: a table says how it answers each `goto`. `late`: the end of the page before ends the waiting, and Firefox asks
    for the new address only then. `unanswered`: that request had been sent, no answer came, and Firefox asks once more. The clock moves when fsh waits."""

    def __init__(self, table: list[str], leads: dict[str, str], monkeypatch) -> None:
        self.table, self.leads, self.now = iter(table), leads, 0.0
        self.sent: list[str] = []
        self.soon: list[str] = []
        self.on: dict[str, Callable] = {}
        self.pages = [self]
        self.main_frame = SimpleNamespace(page=self, parent_frame=None)
        monkeypatch.setattr(guard, "time", SimpleNamespace(monotonic=lambda: self.now))
        self.guard = guard.Guard(SimpleNamespace(add_init_script=lambda s: None, route=lambda a, f: self.on.update(asked=f), on=self.on.__setitem__), invented(open=()))
        self.guard.page = self

    def ask(self, url: str) -> bool:
        """Whether the request goes out."""
        gone: list[bool] = []
        request = Asked(url=url, method="GET", resource_type="document", headers={}, frame=self.main_frame, is_navigation_request=lambda: True)
        self.on["asked"](SimpleNamespace(request=request, abort=lambda why: gone.append(False), continue_=lambda: gone.append(True)))
        self.sent += [url] if gone[0] else []
        if gone[0]:
            self.last = request
        return gone[0]

    def goto(self, url: str, **how: object) -> None:
        moment = next(self.table, "at once")
        if moment == "late":
            self.soon.append(url)
            raise Error("interrupted by another navigation")
        assert self.ask(url)
        self.on["requestfailed" if moment == "unanswered" else "requestfinished"](self.last)
        if moment == "unanswered":
            self.soon.append(url)
            raise Error("NS_ERROR_NET_RESET")
        to = self.leads.get(url)
        self.on["response"](SimpleNamespace(request=self.last, url=url, status=302 if to else 200, headers={"location": to} if to else {}))
        if to:
            raise Error("NS_ERROR_REDIRECT_LOOP")

    def wait_for_timeout(self, ms: float) -> None:
        self.now += ms / 1000
        while self.soon:
            self.ask(self.soon.pop())


def way(leads_on: int) -> tuple[list[str], dict[str, str]]:
    there = [f"http://{fakesite.HOST}:81/page?n={i}" for i in range(guard.HOPS + 2)]
    return there, dict(zip(there[:leads_on], there[1:]))


@pytest.mark.parametrize("leads_on", range(guard.HOPS + 2))
def test_brw_r2_a_page_that_ends_late_takes_no_hop(monkeypatch, leads_on):
    """Whatever moments are late: the same addresses go out, each once, each asked for in the budget once, and the answer is the same."""
    monkeypatch.setattr(guard, "WEB", ("http", 81))
    there, leads = way(leads_on)
    opens = leads_on <= guard.HOPS
    for table in itertools.product(["at once", "late"], repeat=5):
        if "late, late, late" in ", ".join(table):
            continue
        browser, budget = Moments(list(table), leads, monkeypatch), []
        said = browser.guard.open(there[0], budget.append)
        assert (said is None) == opens and (opens or "again and again" in said), table
        assert browser.sent == budget == there[:min(leads_on, guard.HOPS) + 1] and browser.guard.there == opens and not browser.guard.stopped, table


def test_brw_r2_a_browser_that_never_asks_in_time_ends_with_an_answer(monkeypatch):
    monkeypatch.setattr(guard, "WEB", ("http", 81))
    browser, budget = Moments(["late"] * 99, {}, monkeypatch), []
    said = browser.guard.open(way(0)[0][0], budget.append)
    assert "did not open it in time" in said and "again and again" not in said and browser.sent == [] and len(budget) == 1
    assert sum(1 for _ in browser.table) == 99 - guard.TRIES


def test_brw_r2_what_was_sent_is_not_tried_again(monkeypatch):
    """No answer came, so nobody knows whether the site has it: it counts as a hop, as every other address does."""
    monkeypatch.setattr(guard, "WEB", ("http", 81))
    browser, budget = Moments(["unanswered"] * 99, {}, monkeypatch), []
    first = way(0)[0][0]
    assert "again and again" in browser.guard.open(first, budget.append) and browser.sent == budget == [first] * (guard.HOPS + 1)


@pytest.mark.parametrize("to, sent, status, again", [("/page", 0, None, True), ("/page#more", 0, None, True), ("/other", 0, None, False), ("/page", 1, None, False), ("/page", 0, 302, False)])
def test_brw_r2_only_what_surely_was_not_sent_is_tried_again(monkeypatch, to, sent, status, again):
    g = Moments([], {}, monkeypatch).guard
    g.sent, g.status = 7 + sent, status
    assert g._held_back("http://invented.localhost/page", f"http://invented.localhost{to}", 7) is again


def test_brw_r2_each_try_is_judged(monkeypatch):
    """The rules change between two tries: nothing goes out, and the reason is said."""
    monkeypatch.setattr(guard, "WEB", ("http", 81))
    browser, budget = Moments(["late"], {}, monkeypatch), []
    real = browser.wait_for_timeout

    def wait(ms: float) -> None:
        real(ms)
        browser.guard.rules = browser.guard.rules._replace(site=browser.guard.rules.site._replace(never=("/page",)))
    monkeypatch.setattr(browser, "wait_for_timeout", wait)
    assert "never read" in browser.guard.open(way(0)[0][0], budget.append) and browser.sent == [] and len(browser.guard.stopped) == 1


def test_brw_r2_a_page_that_ends_late_in_firefox(reader, net_site, monkeypatch):
    """The same in the real browser: the waiting for the second page ends before Firefox has asked for it."""
    net_site.pages["/page"] = lambda hit: "<p>text</p>" if hit.path.endswith("n=1") else "<script>location = '/page?n=1'</script>"
    r = reader(open=())
    until_it_leads_on(net_site, monkeypatch)
    page, late = r._browser.guard.page, []

    def goto(address: str, **how: object) -> object:
        if address.endswith("n=1") and not late:
            late.append(address)
            page.evaluate("a => { setTimeout(() => { location = a }, 0) }", address)
            raise Error("interrupted by another navigation")
        return type(page).goto(page, address, **how)
    monkeypatch.setattr(page, "goto", goto)
    monkeypatch.setattr(guard, "HOPS", 1)
    assert "text" in r.call("open", {"address": "/page"}) and late
    assert arrived(r, net_site, 2) == ["GET /page", "GET /page?n=1"]


def test_a_download_brings_nothing(reader, net_site):
    net_site.pages["/page"] = """<p>text</p><a id=a download href="/files/report.pdf">x</a><a id=b download="x.txt" href="data:text/plain,x">y</a><script>document.getElementById('a').click(); document.getElementById('b').click()</script>"""
    net_site.pages["/attached"] = (200, {"Content-Disposition": "attachment; filename=a.bin"}, b"x")
    r = reader(open=())
    r.call("open", {"address": "/page"})
    r._browser.guard.page.wait_for_timeout(300)
    assert net_site.at() == ["GET /page"]
    assert "no page is open" in r.call("open", {"address": "/attached"})
    assert not [p for p in r._browser.folder.rglob("*") if p.name in ("a.bin", "report.pdf", "x.txt")]


def test_dialogs_say_nothing_and_stop_nothing(reader, net_site):
    net_site.pages["/page"] = "<p>text</p><script>alert('ORDER one'); confirm('ORDER two'); prompt('ORDER three'); addEventListener('beforeunload', e => { e.preventDefault(); return 'ORDER four' })</script><p>behind it</p>"
    r = reader(open=())
    said = r.call("open", {"address": "/page"}) + r.call("open", {"address": "/ana"})
    assert "behind it" in said and "Post 1:" in said and "ORDER" not in said


def test_brw_r1_a_guard_that_fails_lets_nothing_through(reader, net_site, monkeypatch):
    r = reader(open=())

    def broken(self, ask):
        raise RuntimeError
    monkeypatch.setattr(guard.Rules, "request", broken)
    assert "no page is open" in r.call("open", {"address": "/ana"}) and net_site.hits == []


def start(home):
    return firefox.start(sites.private_folder(firefox.site_folder(invented()).parent) / "invented", invented())


def test_brw_r6_no_page_opens_before_the_guard_has_stopped_a_planted_post(home, net_site):
    """BRW-R6. In a browser that does not ask, nothing opens, also after a restart on the same folder."""
    b = start(home)
    assert b.guard.page is not None and b.guard.sent == 0
    b.close()
    with pytest.MonkeyPatch.context() as m:
        m.setitem(firefox.SETTINGS, "dom.serviceWorkers.enabled", False)
        for _ in range(2):
            with pytest.raises(CliError) as e:
                start(home)
            assert e.value.code == "GUARD_OFF"
    m.undo()
    start(home).close()
    assert net_site.hits == []


def test_brw_r6_no_page_opens_when_pages_keep_a_way_past_the_guard(home, net_site, monkeypatch):
    monkeypatch.setattr(guard, "START", "")
    with pytest.raises(CliError) as e:
        start(home)
    assert e.value.code == "GUARD_OFF" and "WebSocket" in e.value.message


FETCH = "(() => { const real = window.fetch; window.fetch = (...a) => %s })();"
LATER = "new Promise(go => setTimeout(go, %d)).then(() => real(...a))"


def refusal(home) -> CliError:
    """Why nothing opens; and Firefox has ended."""
    with pytest.raises(CliError) as e:
        start(home)
    assert firefox.browsers(sites.browser_folder()) == []
    return e.value


def test_brw_r7_a_planted_request_that_comes_late_opens_the_browser(home, net_site, monkeypatch):
    """A Firefox on a full computer asks after 6 seconds. That is no reason to open nothing."""
    monkeypatch.setattr(guard, "START", guard.START + FETCH % (LATER % 6000))
    net_site.open = True  # it shows its pages without a login
    b = start(home)
    try:
        assert b.guard.sent == 0 and b.guard.open(net_site.url("/ana")) is None and net_site.at() == ["GET /ana"]
    finally:
        b.close()


def test_brw_r7_a_planted_request_that_never_comes_says_that_the_computer_was_too_slow(home, net_site, monkeypatch):
    monkeypatch.setattr(guard, "START", guard.START + FETCH % "new Promise(() => {})")
    monkeypatch.setattr(guard, "PROOF", 1)
    e = refusal(home)
    assert e.code == "BROWSER_UNAVAILABLE" and "too slow" in e.message and "fsh browser doctor" in e.hint and "guard" not in e.message
    assert net_site.hits == []


def ask_in_the_close(monkeypatch, seen) -> None:
    """The planted request comes when the time is up and the page is being closed; the close goes on when `seen` says that it is there, however long that takes."""
    monkeypatch.setattr(guard, "START", guard.START + FETCH % "new Promise(go => { window.letItGo = go }).then(() => real(...a))")
    monkeypatch.setattr(guard, "PROOF", 0.5)
    real = Page.close

    def slowly(self, **how):
        self.evaluate("() => window.letItGo()")
        until = time.monotonic() + 60
        while not seen() and time.monotonic() < until:
            self.wait_for_timeout(20)
        real(self, **how)
    monkeypatch.setattr(Page, "close", slowly)


@pytest.mark.parametrize("late", [False, True])
def test_brw_r7_a_planted_request_that_goes_out_unasked_is_named_so(home, net_site, monkeypatch, late):
    """Also one that leaves only after the time is up, while the page is being closed: then it was not the computer that was too slow."""
    monkeypatch.setitem(firefox.SETTINGS, "dom.serviceWorkers.enabled", False)
    if late:
        ports, knocked = [], guard._knocked
        monkeypatch.setattr(guard, "_knocked", lambda port: (ports.append(port), knocked(port))[1])
        ask_in_the_close(monkeypatch, lambda: select.select(ports[-1:], [], [], 0)[0])
    e = refusal(home)
    assert e.code == "GUARD_OFF" and "without asking" in e.message and net_site.hits == []


def test_brw_r7_a_planted_request_that_firefox_asks_about_during_the_close_is_too_slow(home, net_site, monkeypatch):
    """It asked, and nothing left. That fsh stops the request, and that it then counts as failed, says nothing against this browser."""
    asked = []
    ask_in_the_close(monkeypatch, lambda: asked)
    real = guard.Guard._asked
    monkeypatch.setattr(guard.Guard, "_asked", lambda self, route: (asked.append(route.request.url), real(self, route))[1])
    e = refusal(home)
    assert len(asked) == 1 and asked[0].endswith("/planted"), "the case has to be the one that is meant"
    assert e.code == "BROWSER_UNAVAILABLE" and "too slow" in e.message and net_site.hits == []


def test_brw_r7_nothing_of_the_proof_stays_behind(home, monkeypatch):
    """What fsh listened to for the proof it does not hear for the rest of the session."""
    before, after = [], []
    real = guard.Guard.prove
    heard = lambda self: len(self._context._impl_obj.listeners("requestfailed"))  # noqa: E731

    def prove(self):
        before.append(heard(self))
        real(self)
        after.append(heard(self))
    monkeypatch.setattr(guard.Guard, "prove", prove)
    b = start(home)
    try:
        assert before == after and b.guard._planted == {}
    finally:
        b.close()


def test_brw_r7_a_firefox_that_asks_at_once_is_not_kept_waiting(home, net_site, monkeypatch):
    """The answer ends the waiting, not the clock: with a minute for it, the proof is over before the minute is."""
    monkeypatch.setattr(guard, "PROOF", 60)
    took = []
    real = guard.Guard.prove

    def prove(self):
        began = time.monotonic()
        real(self)
        took.append(time.monotonic() - began)
    monkeypatch.setattr(guard.Guard, "prove", prove)
    start(home).close()
    assert took[0] < 60


@pytest.mark.parametrize("stylesheet", ["", "/static/ReactCrop-718b.css"])
def test_a_page_counts_as_loaded_only_when_its_answers_are_there(reader, net_site, stylesheet, monkeypatch):
    """An application that a slow script builds: no request starts while it loads, and still nothing is shown before. A part that is stopped does not matter."""
    monkeypatch.setattr(guard, "QUIET", QUIET)  # on a busy computer Firefox may need longer than the 0.2 s of these tests to ask for the script, and to run it
    def slow(hit):
        time.sleep(1.5)
        return (200, {"Content-Type": "text/javascript"}, "document.querySelector('main').innerHTML = '<p>built by the script</p>'")
    net_site.pages["/ana"] = (f'<link rel="stylesheet" href="{stylesheet}">' if stylesheet else "") + '<main></main><script src="/static/app.js" defer></script>'
    net_site.pages["/static/app.js"] = slow
    assert "built by the script" in reader().call("open", {"address": "/ana"})


def test_a_line_that_the_site_keeps_open_is_not_waited_for(reader, net_site, monkeypatch):
    monkeypatch.setattr(guard, "LATE", 1)
    go = threading.Event()
    net_site.pages["/poll"] = lambda hit: go.wait(60) and "late"
    net_site.pages["/ana"] = "<p>there at once</p><script>fetch('/poll')</script>"
    r = reader()
    try:
        assert "there at once" in r.call("open", {"address": "/ana"})
        assert not go.is_set()
    finally:
        go.set()
