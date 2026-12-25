"""The readers of open web pages and forums: plain HTTP, no script of a page runs. The pages are written by hand."""

from __future__ import annotations

import httpx
import pytest

from fsh.core import http
from fsh.core.output import CliError
from tests.integration.test_adapters_api import valid

ARTICLE_HTML = """<!doctype html><html><head><title>Trailing stops explained</title><link rel="canonical" href="https://example.org/blog/trailing-stops/?utm_source=x">
<meta name="author" content="Jane Trader"><meta name="description" content="How to trail"></head><body><nav>Menu Home About</nav><article><h1>Trailing stops explained</h1>
<p>A trailing stop follows the price and locks in gains once a trade works. Many swing traders trail the 10-day moving average and exit on a close below it.</p>
<p>Others prefer structure: raise the stop under each higher low. Whatever the method, write it down before entering the trade, and follow https://example.org/rules for details.</p>
<iframe src="https://www.youtube.com/embed/B1ALxAVtFfI"></iframe><video><track src="/captions/en.vtt" kind="captions"></video>
<a href="https://other.com/guide.pdf">Guide PDF</a><a href="https://other.com/page">Other</a></article><footer>Copyright</footer></body></html>"""


def test_web_page_record_and_discovery(repo):
    from fsh.adapters import web
    rec = valid(web.page_record("https://example.org/blog/trailing-stops/", ARTICLE_HTML))
    assert rec["platform"] == "web" and rec["title"] == "Trailing stops explained" and rec["url"] == "https://example.org/blog/trailing-stops"
    assert rec["id"].startswith("web:") and "Menu Home" not in " ".join(s["text"] for s in rec["segments"]) and "https://example.org/rules" in rec["links"]
    assert {m["kind"] for m in rec["media"]} == {"embed", "caption_track"} and rec["source"]["id"] == "web:site:example.org"
    items = web.discover_page(ARTICLE_HTML, "https://example.org/blog/")
    kinds = {i["kind"] for i in items}
    assert {"document", "outbound", "media", "caption_track"} <= kinds
    thin = web.page_record("https://x.org/a", "<html><body><div>tiny</div></body></html>")
    assert valid(thin)["segments"][0]["text"]


def test_forum_discourse_and_xenforo_parsers():
    from fsh.adapters import forum
    topic = {"id": 42, "title": "Position sizing", "slug": "position-sizing", "created_at": "2026-09-01T10:00:00Z", "views": 100, "posts_count": 2, "like_count": 5, "category_id": 7, "tags": ["risk"],
             "post_stream": {"posts": [{"id": 1, "post_number": 1, "username": "alice", "name": "Alice", "user_id": 1, "cooked": "<p>I risk 1% per trade and never more.</p>"},
                                       {"id": 2, "post_number": 2, "username": "bob", "user_id": 2, "cooked": "<p>Same, but I scale in after confirmation.</p>", "reply_to_post_number": 1}], "stream": [1, 2]}}
    rec = valid(forum.parse_discourse_topic(topic, "forums.babypips.com"))
    assert rec["id"] == "forum:forums.babypips.com:42" and [s["kind"] for s in rec["segments"]] == ["post", "reply"] and rec["segments"][1]["locator"] == {"post_id": 2, "page": 1, "parent_id": 1}
    xf = """<html><head><meta name="generator" content="XenForo"></head><body><h1 class="p-title-value">Stop loss rules</h1><ul class="pageNav-main"><li><a>1</a></li><li><a>3</a></li></ul>
    <article class="message" data-content="post-901" data-author="nhadautu"><time datetime="2026-09-02T08:00:00+0700"></time><div class="bbWrapper"><blockquote>old quote</blockquote><p>Mua sai thì cắt lỗ 7% không bàn cãi.</p></div></article>
    <article class="message" data-content="post-902" data-author="trader2"><div class="bbWrapper"><p>Agree, discipline first.</p></div></article></body></html>"""
    assert forum.detect_engine(xf, "https://f319.com/threads/stop.885500/") == "xenforo" and forum.detect_engine("<html></html>", "https://futures.io/x") == "generic"
    pg = forum.parse_xenforo_page(xf, 1)
    assert pg["title"] == "Stop loss rules" and pg["last_page"] == 3 and pg["posts"][0]["quotes"] == ["old quote"] and "old quote" not in pg["posts"][0]["text"]
    rec2 = valid(forum.xenforo_record("f319.com", "885500", pg["title"], [pg], "https://f319.com/threads/stop.885500", []))
    assert rec2["id"] == "forum:f319.com:885500" and rec2["segments"][0]["author"]["handle"] == "nhadautu" and rec2["segments"][0]["locator"]["post_id"] == "901"
    assert forum.thread_id_of("https://f319.com/threads/stop.885500/page-2") == "885500" and forum.thread_id_of("https://forums.babypips.com/t/position-sizing/42") == "42"


@pytest.fixture
def site(repo):
    """`site({path: (status, headers, body)})` answers instead of the network; it returns the requests."""
    def install(pages):
        asked = []

        def handler(request):
            asked.append(request)
            code, headers, body = pages.get(request.url.raw_path.decode(), (404, {}, b""))
            return httpx.Response(code, headers=headers, content=body if isinstance(body, bytes) else body.encode())
        http.set_transport(httpx.MockTransport(handler))
        return asked
    yield install
    http.set_transport(None)


HTML = {"content-type": "text/html; charset=utf-8"}


def test_a_page_is_read_over_plain_http(site):
    from fsh.adapters import web
    asked = site({"/old": (301, {"location": "https://example.org/blog/trailing-stops/"}, ""), "/blog/trailing-stops/": (200, HTML, ARTICLE_HTML)})
    rec = valid(web.Web().fetch("https://example.org/old"))
    assert rec["title"] == "Trailing stops explained" and rec["fetch_method"] == "http+trafilatura" and rec["extra"]["final_url"] == "https://example.org/blog/trailing-stops/"
    assert "Cookie" not in asked[-1].headers and asked[-1].headers["User-Agent"].startswith("fsh/")
    assert {i["kind"] for i in web.Web().discover("https://example.org/blog/trailing-stops/")} >= {"document", "outbound", "media"}


def test_the_letters_of_a_page_without_a_named_charset(site):
    from fsh.adapters import web
    page = "<html><head><meta charset='windows-1252'><title>Café</title></head><body><article><p>" + "The café où traders meet is small but it has a long history. " * 5 + "</p></article></body></html>"
    site({"/a": (200, {"content-type": "text/html"}, page.encode("windows-1252"))})
    assert "café où traders" in web.Web().fetch("https://example.org/a")["segments"][0]["text"]


@pytest.mark.parametrize("page, code", [
    ((200, HTML, "<html><head><title>App</title></head><body><div id='root'></div><script src='/app.js'></script></body></html>"), "UNSUPPORTED"),
    ((200, {"content-type": "application/pdf"}, "%PDF"), "UNSUPPORTED"), ((403, HTML, "no"), "LOGIN_REQUIRED"), ((404, HTML, "no"), "NOT_FOUND"), ((429, HTML, "no"), "RATE_LIMITED")])
def test_a_page_that_cannot_be_read_says_so_and_proposes_no_other_way(site, page, code):
    from fsh.adapters import web
    site({"/a": page})
    with pytest.raises(CliError) as e:
        web.Web().fetch("https://example.org/a")
    assert e.value.code == code and not any(w in f"{e.value.message} {e.value.hint}".lower() for w in ("session", "cookie", "proxy", "network", "browser"))


def test_a_forum_is_read_over_plain_http(site):
    from fsh.adapters import forum
    thread = """<html><head><meta name="generator" content="XenForo"></head><body><h1 class="p-title-value">Stops</h1><ul class="pageNav-main"><li><a>1</a></li><li><a>2</a></li></ul>
    <article class="message" data-content="post-%d" data-author="alice"><div class="bbWrapper"><p>Discipline first, number %d.</p></div></article></body></html>"""
    site({"/threads/stops.77": (200, HTML, thread % (1, 1)), "/threads/stops.77/page-2": (200, HTML, thread % (2, 2))})
    rec = valid(forum.Forum().fetch("https://forum.example/threads/stops.77"))
    assert rec["id"] == "forum:forum.example:77" and [s["text"] for s in rec["segments"]] == ["Discipline first, number 1.", "Discipline first, number 2."]
    topic = '{"id": 42, "title": "T", "slug": "t", "post_stream": {"posts": [{"id": 1, "post_number": 1, "username": "bob", "cooked": "<p>One percent.</p>"}], "stream": [1]}}'
    site({"/t/t/42": (200, HTML, '<html><head><meta name="generator" content="Discourse 3"></head></html>'), "/t/42.json": (200, {"content-type": "application/json"}, topic)})
    assert valid(forum.Forum().fetch("https://talk.example/t/t/42"))["segments"][0]["text"] == "One percent."
    site({"/t/t/42": (200, HTML, '<html><head><meta name="generator" content="Discourse 3"></head></html>'), "/t/42.json": (200, HTML, "<html>wait</html>")})
    with pytest.raises(CliError, match="did not answer with JSON"):
        forum.Forum().fetch("https://talk.example/t/t/42")
