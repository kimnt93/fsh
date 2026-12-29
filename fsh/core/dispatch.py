"""What somebody has pasted, an address, an account, a person or words, as an item of the queue (specs/06 §1.3)."""

from __future__ import annotations

import re
from urllib.parse import urlsplit

from fsh.core import config

# (regex on the full URL, platform key, default action)
URL_RULES: list[tuple[str, str, str]] = [
    (r"(youtube\.com/(watch|shorts|live)|youtu\.be/)", "youtube", "fetch"),
    (r"youtube\.com/(@|channel/|c/)", "youtube", "profile"),
    (r"(x|twitter)\.com/[^/]+/status/", "x", "fetch"),
    (r"(x|twitter)\.com/[^/?#]+/?$", "x", "profile"),
    (r"reddit\.com/r/[^/]+/comments/", "reddit", "fetch"),
    (r"reddit\.com/(r|user)/", "reddit", "profile"),
    (r"medium\.com/.*-[0-9a-f]{10,12}(\?|$|/)", "medium", "fetch"),
    (r"medium\.com/", "medium", "list"),
    (r"([\w-]+\.)?substack\.com/p/|/p/[\w-]+$", "substack", "fetch"),
    (r"substack\.com", "substack", "list"),
    (r"(discord\.com/channels|discord\.gg)/", "discord", "fetch"),
    (r"t\.me/", "telegram", "list"),
    (r"(stackexchange\.com|stackoverflow\.com)/(questions/tagged/|users/\d+)", "stackexchange", "list"),
    (r"(stackexchange\.com|stackoverflow\.com)/(questions|q)/", "stackexchange", "fetch"),
    (r"tradingview\.com/(chart|script)/", "tradingview", "fetch"),
    (r"tradingview\.com/u/", "tradingview", "profile"),
    (r"(facebook\.com|fb\.com)/", "facebook", "fetch"),
    (r"sec\.gov/", "sec", "fetch"),
    (r"arxiv\.org/(abs|pdf)/", "arxiv", "fetch"),
    (r"(ssrn\.com|doi\.org|openalex\.org)/", "paper", "fetch"),
    (r"github\.com/", "github", "fetch"),
    (r"bsky\.app/profile/[^/]+/post/", "bluesky", "fetch"),
    (r"bsky\.app/profile/", "bluesky", "profile"),
    (r"(podcasts\.apple\.com|/feed/?$|\.rss$|feeds\.)", "podcast", "list"),
    (r"stocktwits\.com/", "stocktwits", "list"),
    (r"tiktok\.com/", "tiktok", "fetch"),
    (r"instagram\.com/", "instagram", "fetch"),
    (r"threads\.(net|com)/", "threads", "fetch"),
    (r"linkedin\.com/", "linkedin", "fetch"),
    (r"seekingalpha\.com/", "seekingalpha", "fetch"),
    (r"news\.ycombinator\.com/item", "hackernews", "fetch"),
    (r"\.(pdf|epub|docx)(\?|$)", "file", "fetch"),
]
READ = "fsh-read"  # the skill that says how to go on


def forum_hosts() -> set[str]:
    try:
        import yaml
        p = config.repo_root() / "config" / "forums.yaml"
        return {f["host"] for f in (yaml.safe_load(p.read_text()) or {}).get("forums", [])} if p.exists() else set()
    except Exception:  # noqa: BLE001
        return set()


def classify(target: str, known_person_ids: set[str] | None = None) -> dict[str, str]:
    """`{target_kind, platform, skill, action}` for a user seed (url, @handle, person id or free-text query)."""
    t = target.strip()
    if re.match(r"^https?://", t):
        host = urlsplit(t).netloc.lower().removeprefix("www.")
        if host in forum_hosts():
            return {"target_kind": "url", "platform": "forum", "skill": READ, "action": "fetch"}
        for rx, platform, action in URL_RULES:
            if re.search(rx, t):
                return {"target_kind": "url", "platform": platform, "skill": READ, "action": action}
        return {"target_kind": "url", "platform": "web", "skill": READ, "action": "fetch"}
    if known_person_ids and t in known_person_ids:
        return {"target_kind": "person", "platform": "", "skill": "fsh-people", "action": "profile"}
    if re.match(r"^@[\w.]{2,30}$", t):
        return {"target_kind": "handle", "platform": "", "skill": READ, "action": "profile"}
    if re.match(r"^(book|isbn):", t, re.I):
        return {"target_kind": "book", "platform": "book", "skill": READ, "action": "search"}
    return {"target_kind": "query", "platform": "", "skill": READ, "action": "search"}
