"""Bluesky via the public AppView (specs/05 §3.11)."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from fsh.adapters.hackernews import Entry, take_new
from fsh.core import evidence, http
from fsh.core.output import CliError
from fsh.core.platform import PlatformAdapter, content_record, item_ref, list_result, profile_record, save_raw
from fsh.core.segments import refs

API = "https://public.api.bsky.app/xrpc"
MAX_REPLIES = 100


def rkey(uri: str) -> str:
    return uri.rsplit("/", 1)[-1]


def did_of(uri: str) -> str:
    return uri.split("/")[2]


def post_url(post: dict[str, Any]) -> str:
    return f"https://bsky.app/profile/{post['author']['handle']}/post/{rkey(post['uri'])}"


def cid(post: dict[str, Any]) -> str:
    return f"bluesky:{did_of(post['uri'])}:{rkey(post['uri'])}"


def parse_ref(item: str) -> str:
    """`https://bsky.app/profile/<handle>/post/<rkey>` or an `at://` URI -> at:// URI (handles stay as handle for the API)."""
    m = re.search(r"bsky\.app/profile/([^/]+)/post/([A-Za-z0-9]+)", item)
    if m:
        return f"at://{m.group(1)}/app.bsky.feed.post/{m.group(2)}"
    if item.startswith("at://"):
        return item
    raise CliError("USAGE", f"cannot read a Bluesky post from {item!r}")


def when(post: dict[str, Any], reason: dict[str, Any] | None = None) -> int:
    """Where Bluesky puts a post in a feed: at the time that its author states, but never later than Bluesky got it. A repost stands at its own time, a
    pinned post at the top."""
    def seconds(said: Any) -> int | None:
        try:
            return int(datetime.fromisoformat(str(said).replace("Z", "+00:00")).timestamp())
        except (ValueError, OverflowError, OSError):
            return None
    if reason:
        return seconds(reason.get("indexedAt")) or 1 << 40
    got = seconds(post.get("indexedAt")) or 0
    return min(got, seconds((post.get("record") or {}).get("createdAt")) or got)


def feed_refs(posts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [item_ref(post_url(p), cid(p), "post", None, p["author"]["handle"], p["record"].get("createdAt"), p["record"].get("text"),
                     {"likes": p.get("likeCount"), "reposts": p.get("repostCount"), "replies": p.get("replyCount")}) for p in posts]


def build_record(thread: dict[str, Any], raw_path: str | None) -> dict[str, Any]:
    root = thread["post"]
    author_did = root["author"]["did"]
    segs: list[dict[str, Any]] = []

    def seg(post: dict[str, Any], kind: str, parent: str | None) -> dict[str, Any]:
        return {"seq": len(segs), "kind": kind, "locator": {"comment_id": rkey(post["uri"]), "parent_id": parent, "score": post.get("likeCount")},
                "author": {"handle": post["author"]["handle"], "display_name": post["author"].get("displayName"), "platform_user_id": post["author"]["did"]},
                "text": post["record"].get("text", "")}

    segs.append(seg(root, "post", None))
    cur = thread
    while True:  # the author's self-thread: consecutive replies by the same author
        nxt = next((r for r in cur.get("replies", []) if r.get("post", {}).get("author", {}).get("did") == author_did), None)
        if not nxt:
            break
        segs.append(seg(nxt["post"], "post", rkey(cur["post"]["uri"])))
        cur = nxt
    others = [r for r in thread.get("replies", []) if r.get("post", {}).get("author", {}).get("did") != author_did]
    others.sort(key=lambda r: -(r["post"].get("likeCount") or 0))
    for r in others[:MAX_REPLIES]:
        segs.append(seg(r["post"], "reply", rkey(root["uri"])))
    segs = [s for s in segs if s["text"].strip()] or [{"seq": 0, "kind": "post", "locator": {}, "text": "(no text)"}]
    r = refs("\n".join(s["text"] for s in segs))
    media = [{"kind": "image", "url": i.get("fullsize")} for i in (root.get("embed") or {}).get("images", [])]
    return content_record(cid(root), "bluesky", "thread" if len(segs) > 1 else "post", segs, url=post_url(root), author={"handle": root["author"]["handle"], "platform_user_id": author_did},
                          published_at=root["record"].get("createdAt"), language=(root["record"].get("langs") or [None])[0], metrics={"likes": root.get("likeCount"), "reposts": root.get("repostCount"), "replies": root.get("replyCount")},
                          links=r["links"], mentions=r["mentions"], media=media, raw_path=raw_path, fetch_method="appview", extra=evidence.posters("bluesky", segs),
                          source={"id": f"bluesky:user:{root['author']['handle'].lower()}", "kind": "user", "title": root["author"].get("displayName") or root["author"]["handle"]})


class Bluesky(PlatformAdapter):
    platform = "bluesky"
    capabilities = frozenset({"search", "profile", "list", "fetch"})

    def search(self, query, *, limit=20, since=None, **_):
        # Not asked: the public AppView answers 403 (verified 2026-10-28), and a refusal closes the whole source for 24 hours.
        raise CliError("LOGIN_REQUIRED", "there is no search for posts: Bluesky shows it only to accounts that are logged in, and fsh logs in nowhere",
                       "find the handle with your own web search, then `list <handle>` or `fetch <address of the post>`")

    def profile(self, target, **_):
        h = target.rsplit("/", 1)[-1].lstrip("@")
        p = http.get_json("bluesky", f"{API}/app.bsky.actor.getProfile", params={"actor": h})
        return profile_record("bluesky", f"bluesky:user:{p['handle'].lower()}", p["handle"], display_name=p.get("displayName"), bio=p.get("description"), followers=p.get("followersCount"),
                              avatar_url=p.get("avatar"), profile_url=f"https://bsky.app/profile/{p['handle']}", joined_at=(p.get("createdAt") or "")[:10] or None,
                              links=refs(p.get("description") or "")["links"])

    def goes_on_at(self, source, **_):
        return f"bluesky:user:{self._handle(source).lower()}"

    @staticmethod
    def _handle(source: str) -> str:
        return source.rsplit("/", 1)[-1].lstrip("@")

    def list(self, source, *, limit=50, cursor=None, since=None, position=None, **_):
        src = {"id": self.goes_on_at(source)}

        def ask(size: int, at: str | None) -> dict[str, Any]:
            return http.get_json("bluesky", f"{API}/app.bsky.feed.getAuthorFeed", params={"actor": self._handle(source), "limit": min(size, 100), "filter": "posts_no_replies", "cursor": at or None})

        def posts(d: dict[str, Any]) -> list[dict[str, Any]]:
            return [f["post"] for f in d.get("feed", []) if not f.get("reason")]
        if position is None:
            d = ask(limit, cursor)
            return list_result([i for i in feed_refs(posts(d)) if (not since or (i["published_at"] or "")[:10] >= since)], d.get("cursor"), src)

        def entries(d: dict[str, Any], low: int | None) -> list[Entry]:
            """In the order of Bluesky, which is that of `when` below; should a post stand out of it, it counts as old as the one before it."""
            out = []
            for p, ref in zip(posts(d), feed_refs(posts(d))):
                low = when(p) if low is None else min(low, when(p))
                out.append((low, ref["id"], ref))
            return out

        def newest(after: int, mark: str) -> tuple[list[Entry], str]:
            found: list[Entry] = []
            at = None
            while True:
                d = ask(100, at)
                found += entries(d, None)
                at = d.get("cursor")
                if not at or any(when(f["post"], f.get("reason")) < after for f in d.get("feed", [])):
                    return found, ""

        def older(low: int | None, then: str, wanted: int) -> tuple[list[Entry], str | None]:
            d = ask(wanted, then)
            return entries(d, low), d.get("cursor")
        items, after = take_new(position, limit, since, newest, older)
        return {**list_result(items, None, src), "position": after}

    def fetch(self, item, **_):
        uri = parse_ref(item)
        d = http.get_json("bluesky", f"{API}/app.bsky.feed.getPostThread", params={"uri": uri, "depth": 10})
        return build_record(d["thread"], save_raw("bluesky", rkey(uri), d))
