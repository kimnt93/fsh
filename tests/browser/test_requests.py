"""What leaves the browser (BRW-R1, BRW-R2), and that nothing opens before the guard has shown that it works (BRW-R6). The invented site and the foreign
host say what has arrived."""

from __future__ import annotations

import threading
import time

import pytest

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


def test_a_request_that_comes_late_is_counted(reader, net_site):
    """`arrived` looks for a while whether one more comes than a test expects."""
    net_site.pages["/page"] = "<p>text</p><script>setTimeout(() => { new Image().src = '/late.png' }, 700)</script>"
    r = reader(open=())
    r.call("open", {"address": "/page"})
    assert arrived(r, net_site, 1) == ["GET /page", "GET /late.png"]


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


@pytest.mark.parametrize("stylesheet", ["", "/static/ReactCrop-718b.css"])
def test_a_page_counts_as_loaded_only_when_its_answers_are_there(reader, net_site, stylesheet):
    """An application that a slow script builds: no request starts while it loads, and still nothing is shown before. A part that is stopped does not matter."""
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
