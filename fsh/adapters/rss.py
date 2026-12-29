"""Any RSS/Atom feed (specs/05 §3.7). Items use `web:<sha1(canonical_url)[:16]>` ids, the same as a page. What a feed says is data: no address or path
in it is opened here."""

from __future__ import annotations

import base64
import hashlib
import io
import re
from datetime import datetime, timezone
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urljoin

import feedparser
import httpx

from fsh.core import evidence, http, ids
from fsh.core.output import CliError
from fsh.core.platform import PlatformAdapter, content_record, item_ref, list_result, save_raw
from fsh.core.segments import html_paragraphs, refs

ACCEPT = "application/rss+xml, application/atom+xml, application/xml;q=0.9, text/xml;q=0.9, text/html;q=0.5, */*;q=0.1"
COMMON_PATHS = ["/feed", "/rss", "/atom.xml", "/index.xml", "/feed.xml", "/rss.xml"]


def load(url: str, mark: str | None = None) -> httpx.Response:
    return http.get(None, url, accept=ACCEPT, mark=mark)


def parse(r: httpx.Response) -> Any:
    """The feed in an answer. The parser gets the bytes and never a text: a text it would open, when a page answers with the path of a file or with an
    address (it asks for that itself, past the client)."""
    f = feedparser.parse(io.BytesIO(r.content), response_headers={"content-type": f"application/xml; charset={r.charset_encoding}" if r.charset_encoding else "application/xml"})
    if not f.get("version") and not f.entries:
        raise CliError("UNSUPPORTED", f"{r.request.url} is no feed", "give the address of the feed; `fsh read page discover <address>` lists the feeds that a page names")
    return f


def entry_date(e: Any) -> str | None:
    for name in ("published_parsed", "updated_parsed"):
        try:
            if t := e.get(name):
                return datetime(*t[:6], tzinfo=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        except ValueError:  # a day that does not exist
            pass
    return None


def web_link(e: Any) -> str:
    """The address of an entry. Only of the web: an entry may name a file of this computer."""
    link = (e.get("link") or "").strip()
    return link if re.match(r"https?://", link, re.I) else ""


def entry_html(e: Any) -> str:
    c = e.get("content")
    return (c[0].get("value") if c else None) or e.get("summary") or e.get("description") or ""


def guid_of(e: Any) -> str:
    return e.get("id") or e.get("link") or e.get("title") or ""


def entry_id(e: Any, feed_url: str) -> str:
    """An entry without an address of its own is known by its feed and its guid."""
    link = web_link(e)
    return ids.web_content_id(link) if link else ids.content_id("web", hashlib.sha1(f"{feed_url}#{guid_of(e)}".encode()).hexdigest()[:16])


def feed_items(f: Any, feed_url: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    src = {"id": ids.rss_source_id(feed_url), "kind": "feed", "title": f.feed.get("title"), "url": feed_url}
    items = [{"entry": e, "guid": guid_of(e), "ref": item_ref(web_link(e) or f"{feed_url}#{guid_of(e)}", entry_id(e, feed_url), "article", e.get("title"), e.get("author"), entry_date(e),
                                                              re.sub(r"<[^>]+>", " ", entry_html(e))[:300])} for e in f.entries]
    return src, items


def entry_record(e: Any, feed_url: str, src: dict[str, Any], body_html: str | None = None, raw_path: str | None = None) -> dict[str, Any]:
    link = web_link(e) or feed_url
    html_body = body_html if body_html is not None else entry_html(e)
    segs = html_paragraphs(html_body) or [{"seq": 0, "kind": "paragraph", "locator": {"para": 0}, "text": e.get("title") or link}]
    r = refs(re.sub(r"<[^>]+>", " ", html_body) + " " + " ".join(re.findall(r'href="([^"]+)"', html_body)))
    return content_record(entry_id(e, feed_url), "web", "article", segs, url=link, title=e.get("title"), author={"handle": e.get("author")}, published_at=entry_date(e),
                          links=r["links"], mentions=r["mentions"], raw_path=raw_path, fetch_method="rss", extra={"feed": feed_url, "guid": e.get("id"), **evidence.authors(a.get("name") for a in e.get("authors") or [{"name": e.get("author")}])}, source=src)


# --- only what is new -------------------------------------------------------------------------------------
# A feed names no order that holds: an entry can be pinned, come late, have no day or one from a wrong clock. So a position names every entry of the feed
# that was taken, by a short hash, and what it does not name is new (SRC-R8). An entry that left the feed leaves the position too.

POSITION = re.compile(r"feed1:([0-9a-f]*):([\w-]*)", re.A)


def _short(e: Any) -> bytes:
    return hashlib.sha256("\0".join(str(e.get(k) or "") for k in ("id", "link", "title")).encode()).digest()[:4]


def _read_position(position: str) -> tuple[str, set[bytes]]:
    """The mark of the answer that was taken as a whole ("" for none), and what was taken. Another text is none of these positions: all is new."""
    m = POSITION.fullmatch(position)
    raw = base64.urlsafe_b64decode(m[2] + "=" * (-len(m[2]) % 4)) if m and len(m[2]) % 4 != 1 else b""
    return (m[1] if m else "", {raw[i:i + 4] for i in range(0, len(raw), 4)})


def only_new(entries: list[Any], position: str, mark: str, limit: int, since: str | None) -> tuple[list[Any], str]:
    """What to take now, and the position once that is stored. What `limit` or `since` leaves out stays new, and then the mark of the feed is not kept:
    an unchanged feed must come again as long as something of it is missing."""
    before = _read_position(position)[1]
    new = [e for e in entries if _short(e) not in before]
    take = [e for e in new if wanted(e, since)][:max(limit, 0)]
    taken = {_short(e) for e in take} | before
    there = dict.fromkeys(_short(e) for e in entries)
    whole = all(k in taken for k in there)
    return take, f"feed1:{mark if whole else ''}:{base64.urlsafe_b64encode(b''.join(k for k in there if k in taken)).decode().rstrip('=')}"


def wanted(e: Any, since: str | None) -> bool:
    """An entry without a day stays: nothing says that it is old."""
    return not since or (entry_date(e) or since)[:10] >= since


def listed(url: str, *, limit: int, cursor: str | None, since: str | None, position: str | None) -> tuple[httpx.Response | None, Any, list[Any], str | None]:
    """`list` of a feed: the answer, the feed, the entries to show and the next position. No answer: nothing changed since the last time."""
    r = load(url, None if position is None else _read_position(position)[0])
    if r.status_code == 304:
        return None, None, [], position
    f = parse(r)
    if position is not None:
        take, after = only_new(f.entries, position, r.extensions["mark"], limit, since)
        return r, f, take, after
    seen = next((i for i, e in enumerate(f.entries) if cursor and guid_of(e) == cursor), None)
    return r, f, [e for e in f.entries[:seen] if wanted(e, since)][:limit], None


class _LinkFinder(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.feeds: list[dict[str, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = dict(attrs)
        if tag == "link" and a.get("rel") == "alternate" and (a.get("type") or "").endswith(("rss+xml", "atom+xml")) and a.get("href"):
            self.feeds.append({"href": a["href"], "title": a.get("title") or "", "type": a["type"]})


def discover_feeds(html: str, base_url: str) -> list[dict[str, str]]:
    p = _LinkFinder()
    p.feed(html)
    return [{**f, "href": urljoin(base_url, f["href"])} for f in p.feeds]


class RSS(PlatformAdapter):
    platform = "rss"
    capabilities = frozenset({"list", "fetch", "discover", "profile"})
    opts = {"fetch": [(("--feed",), {"help": "feed URL when fetching an entry that is not a URL"})]}

    def goes_on_at(self, source, **_):
        return ids.rss_source_id(source)

    def profile(self, target, **_):
        from fsh.core.platform import profile_record
        f = parse(load(target)).feed
        return profile_record("rss", ids.rss_source_id(target), target, display_name=f.get("title"), bio=f.get("subtitle") or f.get("description"), profile_url=f.get("link") or target,
                              avatar_url=(f.get("image") or {}).get("href") or (f.get("image") or {}).get("url"))

    def list(self, source, *, limit=50, cursor=None, since=None, position=None, **_):
        r, f, entries, after = listed(source, limit=limit, cursor=cursor, since=since, position=position)
        if r is None:
            return {**list_result([], None, {"id": ids.rss_source_id(source)}), "position": after}
        save_raw("rss", ids.rss_source_id(source), r.text, "xml")
        src, items = feed_items(f, source)
        shown = {id(e) for e in entries}
        return {**list_result([i["ref"] for i in items if id(i["entry"]) in shown], items[0]["guid"] if items else None, src), "position": after}

    def fetch(self, item, *, feed=None, **_):
        """`item` is an entry URL; `--feed` points at the feed that lists it (full `content:encoded` is used when present). An entry without an address of
        its own is `<feed>#<guid>`."""
        if feed is None and "#" in item:
            feed = item.partition("#")[0]
        if feed:
            r = load(feed)
            src, items = feed_items(parse(r), feed)
            for it in items:
                if it["ref"]["ref"].rstrip("/") == item.rstrip("/") or it["ref"]["id"] == item:
                    if len(re.sub(r"<[^>]+>", "", entry_html(it["entry"]))) > 400 or not web_link(it["entry"]):
                        return entry_record(it["entry"], feed, src, raw_path=save_raw("rss", it["ref"]["id"], r.text, "xml"))
                    break
        raise CliError("UNSUPPORTED", "this entry has only a summary in the feed", "`fsh read page fetch <link>` reads the page itself")

    def discover(self, url: str) -> dict[str, Any]:
        html = http.get_text(None, url, accept=ACCEPT)
        found = discover_feeds(html, url)
        if not found:
            for path in COMMON_PATHS:
                u = urljoin(url, path)
                try:
                    txt = http.get_text(None, u, retries=0)
                except CliError:
                    continue
                if "<rss" in txt[:2000] or "<feed" in txt[:2000]:
                    found.append({"href": u, "title": "", "type": "guess"})
        return {"url": url, "feeds": found}

    verbs = {"discover": ([(("url",), {})], lambda self, args, conn: self.discover(args.url))}
