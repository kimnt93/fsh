"""Podcasts: a show by its feed or by its number at Apple, its episodes, Podcasting 2.0 transcripts and persons (specs/05 §2.3)."""

from __future__ import annotations

import hashlib
import json
import re
from functools import lru_cache
from typing import Any

from fsh.adapters import rss
from fsh.core import evidence, http, transcribe
from fsh.core.output import CliError
from fsh.core.platform import PlatformAdapter, content_record, item_ref, list_result, profile_record, save_raw
from fsh.core.segments import html_paragraphs, refs, transcript_windows

LOOKUP = "https://itunes.apple.com/lookup"
SHOW = re.compile(r"https?://(?:podcasts|itunes)\.apple\.com/(?:[^?#]*/)?id(\d{1,15})(?![\d/])[^#]*(?:#.*)?", re.I)
NO_SEARCH = "there is no search for podcasts: the robots.txt of itunes.apple.com closes it to programs (`Disallow: /search*`)"
BY_FEED = "find the show with your own web search, and give its feed address or its page at podcasts.apple.com (…/id<number>)"
GUEST_RE = re.compile(r"(?:\bwith|\bft\.?|\bfeat\.?|\bfeaturing|\bw/)\s+([A-Z][\w.'-]+(?:\s+[A-Z][\w.'-]+){0,3})")
VTT_TIME = re.compile(r"(?:(\d+):)?(\d{2}):(\d{2})[.,](\d{3})\s*-->\s*(?:(\d+):)?(\d{2}):(\d{2})[.,](\d{3})")


def feed_of(show: str) -> str:
    """The feed address. A page at Apple names a show by its number, and Apple's `lookup` knows its feed; the page itself is not loaded."""
    m = SHOW.fullmatch(show.strip())
    if not m:
        return show
    d = http.get_json("podcast", LOOKUP, params={"id": m[1]})
    found = next((r["feedUrl"] for r in d.get("results") or [] if r.get("feedUrl")), None)
    if not found:
        raise CliError("NOT_FOUND", f"Apple names no feed for the show {m[1]}", "the show's own site often links to its feed")
    return found


def feed_key(feed_url: str) -> str:
    return hashlib.sha1(feed_url.encode()).hexdigest()[:12]


def episode_id(feed_url: str, guid: str) -> str:
    return f"podcast:{feed_key(feed_url)}:{hashlib.sha1(guid.encode()).hexdigest()[:12]}"


def guests_hint(title: str, description: str = "") -> list[str]:
    return list(dict.fromkeys(m.strip(" .") for part in (title, description[:500]) for m in GUEST_RE.findall(part)))


def parse_vtt_srt(text: str) -> list[dict[str, Any]]:
    entries, cur_t, buf = [], None, []
    for line in text.splitlines() + [""]:
        m = VTT_TIME.search(line)
        if m:
            g = m.groups()
            cur_t = (int(g[0] or 0) * 3600 + int(g[1]) * 60 + int(g[2]) + int(g[3]) / 1000, int(g[4] or 0) * 3600 + int(g[5]) * 60 + int(g[6]) + int(g[7]) / 1000)
            buf = []
        elif not line.strip():
            if cur_t and buf:
                entries.append({"start": cur_t[0], "end": cur_t[1], "text": " ".join(buf)})
            cur_t, buf = None, []
        elif cur_t and not line.strip().isdigit():
            buf.append(re.sub(r"<[^>]+>", "", line.strip()))
    return entries


def parse_json_transcript(text: str) -> list[dict[str, Any]]:
    d = json.loads(text, parse_constant=lambda name: 0)  # no NaN
    segs = d if isinstance(d, list) else d.get("segments", [])
    return [{"start": float(s.get("startTime", s.get("start", 0))), "end": float(s.get("endTime", s.get("end", 0))), "text": str(s.get("body", s.get("text", "")))} for s in segs]


def _items(xml: bytes) -> tuple[Any, list[Any]]:
    """The channel and its episodes. No entity is replaced and nothing is loaded."""
    from lxml import etree
    root = etree.fromstring(xml, etree.XMLParser(recover=True, resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False))
    channel = root.find("channel") if root is not None else None
    return channel, [] if channel is None else channel.findall("item")


def _tags(element: Any, name: str) -> list[Any]:
    """The Podcasting 2.0 tags of this name directly in the element. The feed parser keeps only the last of several."""
    return [] if element is None else [c for c in element if isinstance(c.tag, str) and re.fullmatch(rf"\{{[^}}]*podcast[^}}]*\}}{name}", c.tag, re.I)]


def stated(xml: bytes, entry: Any) -> tuple[list[dict[str, Any]], list[tuple[str, str]]]:
    """Whom the feed names as host or guest of this episode, and `(address, type)` of its published transcripts. The persons of an episode stand in
    place of those of the show, and one without a role is a host: so the standard says (podcast:person)."""
    channel, items = _items(xml)
    guid = rss.guid_of(entry).strip()
    item = next((i for i in items if guid in ((i.findtext("guid") or "").strip(), (i.findtext("link") or "").strip())), None)
    people = []
    for p in _tags(item, "person") or _tags(channel, "person"):
        role, name, page = (p.get("role") or "host").strip().lower(), " ".join("".join(p.itertext()).split()), (p.get("href") or "").strip()
        if name and role in ("host", "guest"):
            people.append(evidence.mention(role=role, name=name, links=[page] if re.match(r"https?://", page, re.I) else []))
    return people, [(t.get("url") or "", t.get("type") or "") for t in _tags(item, "transcript")]


def episode_record(feed_url: str, feed: Any, entry: Any, transcript: list[dict[str, Any]] | None, raw_path: str | None, people: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    guid = rss.guid_of(entry)
    desc_html = entry.get("summary") or entry.get("description") or ""
    desc = re.sub(r"<[^>]+>", " ", desc_html)
    segs = transcript_windows(transcript) if transcript else (html_paragraphs(desc_html) if desc.strip() else [])
    # Only an address of the web: what stands here is loaded later, and a feed may name a file of this computer.
    enclosure = next((l["href"] for l in entry.get("links", []) if l.get("rel") == "enclosure" and re.match(r"https?://", l.get("href") or "", re.I)), None)
    people = [*(evidence.authors([feed.feed.get("author")]).get("people") or []), *(people or [])]
    r = refs(desc + " " + " ".join(re.findall(r'href="([^"]+)"', desc_html)))
    dur = entry.get("itunes_duration")
    seconds = None
    if dur:
        parts = [int(x) for x in str(dur).split(":") if x.isdigit()]
        seconds = sum(p * 60 ** i for i, p in enumerate(reversed(parts))) if parts else None
    return content_record(
        episode_id(feed_url, guid), "podcast", "episode", segs, url=rss.web_link(entry) or None, title=entry.get("title"), description=desc.strip()[:2000] or None,
        author={"handle": feed.feed.get("author")}, published_at=rss.entry_date(entry), duration_sec=seconds, links=r["links"], mentions=r["mentions"],
        media=[{"kind": "audio", "url": enclosure}] if enclosure else [], raw_path=raw_path, fetch_method="rss_transcript" if transcript else "rss_notes",
        extra={"show": feed.feed.get("title"), "guests_hint": guests_hint(entry.get("title", ""), desc), "has_transcript": bool(transcript), "needs_audio": not transcript, "enclosure": enclosure, "feed_url": feed_url, **({"people": people} if people else {})},
        source={"id": f"podcast:feed:{feed_key(feed_url)}", "kind": "feed", "title": feed.feed.get("title"), "url": feed_url})


class Podcast(PlatformAdapter):
    platform = "podcast"
    capabilities = frozenset({"search", "profile", "list", "fetch"})
    opts = {"fetch": [(("--feed",), {"required": False})]}

    def search(self, query, **_):
        raise CliError("UNSUPPORTED", NO_SEARCH, BY_FEED)

    def goes_on_at(self, source, **_):
        return f"podcast:feed:{feed_key(self._feed(source))}"

    @lru_cache(maxsize=1)  # one reader lives as long as its command, and asks Apple once
    def _feed(self, source: str) -> str:
        return feed_of(source)

    def profile(self, target, **_):
        url = self._feed(target)
        f = rss.parse(rss.load(url))
        return profile_record("podcast", f"podcast:feed:{feed_key(url)}", url, display_name=f.feed.get("title"), bio=re.sub(r"<[^>]+>", " ", f.feed.get("subtitle") or f.feed.get("summary") or "").strip() or None,
                              avatar_url=(f.feed.get("image") or {}).get("href"), profile_url=f.feed.get("link") or url,
                              links=[f.feed["link"]] if f.feed.get("link") else [])

    def list(self, source, *, limit=50, cursor=None, since=None, position=None, **_):
        url = self._feed(source)
        r, f, entries, after = rss.listed(url, limit=limit, cursor=cursor, since=since, position=position)
        src = {"id": f"podcast:feed:{feed_key(url)}", **({"title": f.feed.get("title")} if f else {})}
        if r is None:
            return {**list_result([], None, src), "position": after}
        out = [item_ref(f"{url}#{rss.guid_of(e)}", episode_id(url, rss.guid_of(e)), "episode", e.get("title"), f.feed.get("author"), rss.entry_date(e), re.sub(r"<[^>]+>", " ", e.get("summary", ""))[:300]) for e in entries]
        save_raw("podcast", feed_key(url), r.text, "xml")
        return {**list_result(out, rss.guid_of(f.entries[0]) if f.entries else None, src), "position": after}

    def fetch(self, item, *, feed=None, **_):
        feed_url, guid = (item.split("#", 1) + [None])[:2] if "#" in item else (feed, item)
        if not feed_url:
            raise CliError("USAGE", "give <feed_url>#<guid> or an item with --feed")
        feed_url = self._feed(feed_url)
        r = rss.load(feed_url)
        f = rss.parse(r)
        entry = next((e for e in f.entries if guid in (e.get("id"), e.get("link"), episode_id(feed_url, rss.guid_of(e)))), None)
        if entry is None:
            raise CliError("NOT_FOUND", f"episode {guid} is not in the feed")
        people, published = stated(r.content, entry)
        transcript = None
        for address, kind in published:
            try:
                body = http.get_text(None, address)
                transcript = parse_json_transcript(body) if "json" in kind else parse_vtt_srt(body)
                if transcript:
                    break
            except (CliError, KeyError, ValueError, TypeError, AttributeError):  # refused, gone or no transcript: the next one, or none
                continue
        return episode_record(feed_url, f, entry, transcript, save_raw("podcast", guid or "episode", r.text, "xml"), people)

    verbs = {"transcribe": ([(("audio",), {"help": "a file on this computer, or the address of an audio file such as the enclosure of an episode"}), (("--language",), {"default": "auto"}), (("--content-id",), {})],
                            lambda self, args, conn: transcribe.transcribe(args.audio, args.language, args.content_id))}
