"""Hacker News via the Algolia API (specs/05 §4). No session."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from typing import Any, Callable, Iterable, NamedTuple

from fsh.core import evidence, http, sources
from fsh.core.output import CliError
from fsh.core.platform import PlatformAdapter, content_record, item_ref, list_result, profile_record, save_raw
from fsh.core.segments import html_to_markdown, refs

API = "https://hn.algolia.com/api/v1"


# --- only what is new, for the readers whose source counts its entries by time (also Bluesky, Stack Exchange and GitHub) -------------------

LATE = 3600  # seconds: an entry may appear this much later than the time it carries
Entry = tuple[int, str, dict[str, Any]]  # when, what names it at its source, the item
Newest = Callable[[int, str], tuple[list[Entry], str]]
Older = Callable[[int | None, str, int], tuple[list[Entry], str | None]]


class Position(NamedTuple):
    """Everything from `low` to `top` was taken. `then` is where the older entries go on, None when none is left. `near` are the entries at the two
    borders, where the time alone does not say whether an entry was taken."""

    top: int
    low: int
    then: str | None
    near: dict[str, int]
    mark: str = ""

    def text(self) -> str:
        return "api1:" + json.dumps(self, separators=(",", ":"))


def read_position(text: str) -> Position | None:
    if not text.startswith("api1:"):
        return None
    try:
        p = Position(*json.loads(text[5:]))
        return p if isinstance(p.near, dict) and isinstance(p.top, int) and isinstance(p.low, int) and isinstance(p.mark, str) else None
    except (ValueError, TypeError):
        return None


def _short(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()[:8]


def take_new(text: str, limit: int, since: str | None, newest: Newest, older: Older) -> tuple[list[dict[str, Any]], str]:
    """At most `limit` entries that were not taken before, and the position once they are stored (SRC-R8): first what came since the last time, the
    oldest of it first, so that nothing between is left behind; then the older entries that an earlier limit cut off.

    `newest(after, mark)` gives all entries from that time on. `older(low, then, wanted)` gives one page of those up to `low`, the newest first, and
    where the next page is: None at the end, the same place again when `low` alone leads on."""
    p, floor = read_position(text), stamp(since) if since else 0
    then, near, mark = (p.then, dict(p.near), p.mark) if p else ("", {}, "")
    took: list[Entry] = []

    def take(found: Iterable[Entry]) -> bool:
        """Takes what is wanted while there is room. Did it leave anything out?"""
        left = False
        for e in found:
            if _short(e[1]) in near:
                continue
            if e[0] < floor or len(took) == limit:
                left = True
                continue
            took.append(e)
            near[_short(e[1])] = e[0]
        return left

    if p:
        found, mark = newest(p.top - LATE, mark)
        if take(sorted((e for e in found if e[0] >= (p.top - LATE if then is None else max(p.top - LATE, p.low))), key=lambda e: e[0])):
            mark = ""  # an unchanged answer has to come again as long as something of it is missing
    low = p.low if p else None
    while then is not None and len(took) < limit:
        page, following = older(low, then, limit - len(took))
        before = len(took)
        left = take(e for e in page if low is None or e[0] <= low)
        low = min((e[0] for e in took[before:]), default=low)
        if left or following == then and len(took) == before:
            break
        then = following
    if low is None:  # nothing was ever there
        return [], text
    # One time from a wrong clock, far ahead, must not hide what comes until then: the border is never later than now.
    top = min(max([*([p.top] if p else []), *(e[0] for e in took)]), int(sources.clock()))
    low = min(low, top)
    return [ref for _, _, ref in sorted(took, key=lambda e: -e[0])], Position(top, low, then, {k: n for k, n in near.items() if n >= top - LATE or n == low}, mark).text()


def stamp(day: str) -> int:
    return int(datetime.fromisoformat(day).replace(tzinfo=timezone.utc).timestamp())


Ask = Callable[[int | None, int | None, int], tuple[list[Entry], bool]]  # `ask(after, until, page)`: the newest first, and whether more is there


def by_time(ask: Ask, after: int) -> list[Entry]:
    """Everything from `after` on. When one second holds more than a page, its next page follows, for the time alone does not lead past it."""
    found: list[Entry] = []
    until, number = None, 0
    while True:
        page, more = ask(after, until, number)
        found += page
        if not more or not page:
            return found
        lowest = min(e[0] for e in page)
        until, number = (until, number + 1) if until is not None and lowest >= until else (lowest, 0)


def back_in_time(ask: Ask, low: int | None, then: str) -> tuple[list[Entry], str | None]:
    """One page for `older`. `then` names the page inside one second as `<second>:<page>`; for any other `low` it says nothing."""
    at, _, n = then.partition(":")
    number = int(n) if n.isdigit() and at == str(low) else 0
    page, more = ask(None, low, number)
    if not more or not page:
        return page, None
    return page, f"{low}:{number + 1}" if low is not None and min(e[0] for e in page) >= low else ""


# --- Hacker News ------------------------------------------------------------------------------------------

def hn_id(item_id: Any) -> str:
    return f"hn:{item_id}"


def parse_item_id(ref: str) -> str:
    m = re.search(r"(?:id=|hn:|^)(\d+)$", ref.strip())
    if not m:
        raise CliError("USAGE", f"cannot read a Hacker News item id from {ref!r}", "give an item id or https://news.ycombinator.com/item?id=<id>")
    return m.group(1)


def parse_search(data: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for h in data.get("hits", []):
        oid = h.get("objectID") or h.get("story_id")
        title = h.get("title") or h.get("story_title")
        out.append(item_ref(f"https://news.ycombinator.com/item?id={oid}", hn_id(oid), "story" if h.get("title") else "comment", title, h.get("author"), h.get("created_at"),
                            h.get("story_text") or h.get("comment_text") or h.get("url"), {"points": h.get("points"), "comments": h.get("num_comments")}))
    return out


def parse_item(data: dict[str, Any], raw_path: str | None = None) -> dict[str, Any]:
    segments: list[dict[str, Any]] = []
    all_text: list[str] = []

    def walk(node: dict[str, Any], parent: Any, depth: int) -> None:
        text = html_to_markdown(node.get("text") or "") if node.get("text") else ""
        if node is not data and text:
            segments.append({"seq": len(segments), "kind": "comment", "locator": {"comment_id": str(node["id"]), "parent_id": str(parent), "depth": depth, "score": node.get("points")},
                             "author": {"handle": node.get("author")}, "text": text})
            all_text.append(text)
        for c in node.get("children", []):
            walk(c, node["id"], depth + 1)

    head = [data.get("title") or ""]
    if data.get("text"):
        head.append(html_to_markdown(data["text"]))
    if data.get("url"):
        head.append(data["url"])
    first = "\n\n".join(h for h in head if h)
    segments.append({"seq": 0, "kind": "post", "locator": {"comment_id": str(data["id"])}, "author": {"handle": data.get("author")}, "text": first or f"HN item {data['id']}"})
    for c in data.get("children", []):
        walk(c, data["id"], 1)
    r = refs(first + "\n" + "\n".join(all_text))
    created = data.get("created_at")
    return content_record(
        hn_id(data["id"]), "hackernews", "thread" if data.get("children") else "post", segments, url=f"https://news.ycombinator.com/item?id={data['id']}", title=data.get("title"),
        author={"handle": data.get("author")}, published_at=created, language="en", metrics={"score": data.get("points"), "comments": len(segments) - 1},
        links=r["links"], mentions=r["mentions"], raw_path=raw_path, fetch_method="algolia", extra=evidence.posters("hackernews", segments), source={"id": "hackernews:site:news.ycombinator.com", "kind": "site", "title": "Hacker News"})


class HackerNews(PlatformAdapter):
    platform = "hackernews"
    capabilities = frozenset({"search", "profile", "list", "fetch"})
    opts = {"search": [(("--comments",), {"action": "store_true", "help": "search comments instead of stories"})]}

    def search(self, query, *, limit=20, since=None, comments=False, **_):
        params: dict[str, Any] = {"query": query, "tags": "comment" if comments else "story", "hitsPerPage": min(limit, 100)}
        if since:
            params["numericFilters"] = f"created_at_i>{stamp(since)}"
        return parse_search(http.get_json("hackernews", f"{API}/search", params=params))[:limit]

    def profile(self, target, **_):
        name = target.rsplit("=", 1)[-1].strip("/")
        d = http.get_json("hackernews", f"{API}/users/{name}")
        return profile_record("hackernews", f"hackernews:user:{name.lower()}", name, display_name=name, bio=html_to_markdown(d.get("about") or "") or None,
                              followers=None, profile_url=f"https://news.ycombinator.com/user?id={name}")

    def goes_on_at(self, source, **_):
        return f"hackernews:user:{self._name(source).lower()}"

    @staticmethod
    def _name(source: str) -> str:
        return source.rsplit("=", 1)[-1].strip("/")

    def list(self, source, *, limit=50, cursor=None, since=None, position=None, **_):
        name = self._name(source)
        src = {"id": self.goes_on_at(source)}

        def ask(size: int, filters: list[str], **more: Any) -> dict[str, Any]:
            return http.get_json("hackernews", f"{API}/search_by_date", params={"tags": f"author_{name},story", "hitsPerPage": size, "numericFilters": ",".join(filters) or None, **more})
        if position is None:
            d = ask(min(limit, 100), [f"created_at_i>={stamp(since)}"] if since else [], page=int(cursor or 0))
            return list_result(parse_search(d)[:limit], str(d["page"] + 1) if d.get("page", 0) + 1 < d.get("nbPages", 0) else None, src)

        def part(after: int | None, until: int | None, page: int) -> tuple[list[Entry], bool]:
            size = 100 if after is None else 1000
            d = ask(size, [*([f"created_at_i>={after}"] if after is not None else []), *([f"created_at_i<={until}"] if until is not None else [])], page=page or None)
            hits = d.get("hits", [])
            # `nbPages` counts only what one search shows, which may end at 1000; `nbHits` counts all, but may be an estimate.
            more = d.get("nbPages", 0) > page + 1 or d.get("nbHits", 0) > page * size + len(hits)
            return [(int(h["created_at_i"]), ref["id"], ref) for h, ref in zip(hits, parse_search(d))], more
        items, after = take_new(position, limit, since, lambda a, mark: (by_time(part, a), mark), lambda low, then, wanted: back_in_time(part, low, then))
        return {**list_result(items, None, src), "position": after}

    def fetch(self, item, **_):
        iid = parse_item_id(item)
        data = http.get_json("hackernews", f"{API}/items/{iid}")
        return parse_item(data, save_raw("hackernews", iid, data))
