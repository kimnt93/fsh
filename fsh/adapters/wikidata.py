"""One person's record at Wikidata by its number (specs/05 §3.13).

Anybody can edit Wikidata. So its record is one mention: a name, the ids it states, and accounts and pages only as addresses that it links to. No account
of it counts as said by the person or as a page of theirs, and what is proof stays as it is (PPL-R1)."""

from __future__ import annotations

import re
from typing import Any

from fsh.core import evidence, http, ids
from fsh.core.output import CliError
from fsh.core.platform import PlatformAdapter, content_record, save_raw

SITE = "https://www.wikidata.org"
NO_SEARCH = "the search of Wikidata is closed to programs (its robots.txt: `Disallow: /w/`)"
BY_NUMBER = "find the number of the person, such as Q42, on their Wikipedia page (\"Wikidata item\") or with your own web search, and give that"
PERSON, HUMAN, ORCID, OPENALEX, SITE_OF = "P31", "Q5", "P496", "P10283", "P856"
# property -> what its value looks like, and the address of the account
ACCOUNTS = {
    "P2002": (r"\w{1,15}", "https://x.com/{}"), "P12361": (r"[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+", "https://bsky.app/profile/{}"), "P2037": (r"[A-Za-z0-9-]{1,39}", "https://github.com/{}"),
    "P2397": (r"UC[\w-]{22}", "https://www.youtube.com/channel/{}"), "P11245": (r"[\w.-]{3,30}", "https://www.youtube.com/@{}"), "P6634": (r"[\w-]{3,100}", "https://www.linkedin.com/in/{}"),
}
MASTODON = "P4033"  # `name@host`


def number(item: str) -> str:
    m = re.fullmatch(r"(?:wikidata:)?(Q[1-9]\d{0,11})", item.strip(), re.I) or re.match(r"https?://(?:www\.|m\.)?wikidata\.org/(?:wiki|entity)/(?:Special:EntityData/)?(Q[1-9]\d{0,11})(?!\w)", item.strip(), re.I)
    if not m:
        raise CliError("USAGE", f"{item[:100]!r} is no number of Wikidata, and {NO_SEARCH}", BY_NUMBER)
    return m[1].upper()


def values(entity: dict[str, Any], prop: str) -> list[Any]:
    """What the record states now: no value that it calls wrong, and none that has ended."""
    out = []
    for claim in (entity.get("claims") or {}).get(prop) or []:
        value = ((claim.get("mainsnak") or {}).get("datavalue") or {}).get("value")
        if claim.get("rank") != "deprecated" and value and "P582" not in (claim.get("qualifiers") or {}):  # P582: end time
            out.append(value.get("id") if isinstance(value, dict) else value)
    return [v for v in dict.fromkeys(out) if isinstance(v, str)]


def accounts(entity: dict[str, Any]) -> list[str]:
    """The addresses of the accounts. A value that is written in another way than the property wants builds no address."""
    out = [address.format(v) for prop, (form, address) in ACCOUNTS.items() for v in values(entity, prop) if re.fullmatch(form, v, re.A)]
    return out + [f"https://{m[2].lower()}/@{m[1]}" for v in values(entity, MASTODON) if (m := re.fullmatch(r"@?(\w[\w.-]*)@([a-z0-9-]+(?:\.[a-z0-9-]+)+)", v, re.A | re.I))]


def _text(texts: Any) -> str | None:
    """English, else the name for all languages, else any."""
    given = {k: v["value"] for k, v in (texts or {}).items() if isinstance(v, dict) and v.get("value")} if isinstance(texts, dict) else {}
    return next((given[k] for k in ("en", "mul", *given) if k in given), None)


def build_record(entity: dict[str, Any], raw_path: str | None) -> dict[str, Any]:
    q, name = entity["id"], _text(entity.get("labels"))
    if HUMAN not in values(entity, PERSON) or not name:
        raise CliError("UNSUPPORTED", f"Wikidata does not say that {q} is a person", "check the number")
    url = f"{SITE}/wiki/{q}"
    orcid = {o for v in values(entity, ORCID) if (o := evidence.orcid(v))}
    openalex = sorted({o for v in values(entity, OPENALEX) if (o := evidence.openalex(v))})
    named = [w for w in values(entity, SITE_OF) if re.match(r"https?://[^\s/]", w)]
    # Several iDs: one of them is somebody else's, and one that fits would bring the others along.
    registry = {"orcid": next(iter(orcid)) if len(orcid) == 1 else None, "openalex": openalex[0] if len(openalex) == 1 else openalex}
    there = accounts(entity)
    wikipedia = ((entity.get("sitelinks") or {}).get("enwiki") or {}).get("url")
    who = evidence.mention(role="mentioned", name=name, registry=registry, links=list(dict.fromkeys(named + there)))
    # `links` of the content say what this page links to, and that ties accounts to its owner (PPL-R1). So no account stands there.
    links = [u for u in [*named, wikipedia] if u and not evidence.account_in(u)]
    return content_record(ids.web_content_id(url), "web", "page", [], url=url, title=name, description=_text(entity.get("descriptions")), language="en", links=links, mentions=[name], raw_path=raw_path, fetch_method="wikidata",
                          extra={"wikidata": q, "orcid": sorted(orcid), "openalex": openalex, "accounts": there, "websites": named, "changed": entity.get("modified"), "people": [who]},
                          source={"id": "web:site:wikidata.org", "kind": "site", "title": "Wikidata", "url": SITE})


class Wikidata(PlatformAdapter):
    platform = "web"
    capabilities = frozenset({"fetch"})

    def search(self, query, **_):
        raise CliError("UNSUPPORTED", NO_SEARCH, BY_NUMBER)

    def fetch(self, item, **_):
        q = number(item)
        d = http.get_json("wikidata", f"{SITE}/wiki/Special:EntityData/{q}.json", limit=20 * http.MB)
        entity = next((e for e in (d.get("entities") or {}).values() if re.fullmatch(r"Q\d+", str(e.get("id"))) and "missing" not in e), None)
        if entity is None:
            raise CliError("NOT_FOUND", f"Wikidata has no record {q}")
        return build_record(entity, save_raw("web", f"wikidata_{q}", d))
