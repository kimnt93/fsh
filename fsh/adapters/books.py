"""Books: the record of a book, never its text (specs/05 §3.12). Crossref answers a search and a DOI, Open Library an ISBN or a number of its own.
The search of Open Library is closed to programs by its robots.txt, so a title or an author is searched at Crossref alone."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any
from urllib.parse import quote

from fsh.core import evidence, http
from fsh.core.output import CliError
from fsh.core.platform import PlatformAdapter, content_record, item_ref, save_raw

CROSSREF = "https://api.crossref.org"
OPEN_LIBRARY = "https://openlibrary.org"
KINDS = ("book", "monograph", "edited-book", "reference-book")  # what Crossref calls a book, without chapters and series
FIELDS = "DOI,title,subtitle,author,editor,publisher,issued,ISBN,type"
MOST_AUTHORS = 5  # each name at Open Library is a request of its own
DOI_RE = re.compile(r"10\.\d{4,9}/\S+")
HOW = "give an ISBN, a DOI or an openlibrary.org/books/OL…M address; a title is found with `fsh read crossref search \"<title or author>\"`"


def isbn(text: str) -> str | None:
    """The 13 digits of an ISBN of 10 or 13, or None when its check digit is wrong."""
    s = re.sub(r"[\s-]", "", text).upper()
    if re.fullmatch(r"97[89]\d{10}", s):
        return s if sum(int(c) * (3 if i % 2 else 1) for i, c in enumerate(s)) % 10 == 0 else None
    if re.fullmatch(r"\d{9}[\dX]", s) and sum((10 if c == "X" else int(c)) * (10 - i) for i, c in enumerate(s)) % 11 == 0:
        body = "978" + s[:9]
        return body + str(-sum(int(c) * (3 if i % 2 else 1) for i, c in enumerate(body)) % 10)
    return None


def meant(item: str) -> tuple[str, str]:
    """`("isbn", "978…")`, `("doi", "10.…")` or `("ol", "OL…M")`."""
    s = re.sub(r"^book:", "", item.strip(), flags=re.I)
    if m := re.fullmatch(r"(?:ol:)?(OL\d+M)", s, re.I) or re.match(r"(?:https?://)?(?:www\.)?openlibrary\.org/books/(OL\d+M)(?![^/.?#])", s, re.I):
        return "ol", m[1].upper()
    given = re.sub(r"^(isbn[:\s]*|(?:https?://)?(?:www\.)?openlibrary\.org/isbn/)", "", s, flags=re.I)
    if found := isbn(given):
        return "isbn", found
    if re.fullmatch(r"[\dXx\s-]{10,17}", given):
        raise CliError("USAGE", f"{given} is no ISBN: its check digit or its length is wrong", HOW)
    s = re.sub(r"^(doi:|https?://(?:dx\.)?doi\.org/)", "", s, flags=re.I)
    if DOI_RE.fullmatch(s):
        return "doi", s.lower()
    raise CliError("USAGE", f"cannot read an ISBN or a DOI from {item[:100]!r}", HOW)


# --- Crossref -------------------------------------------------------------------------------------------------------------------

def _first(values: Any) -> str | None:
    return next((t for v in values or [] if isinstance(v, str) and (t := " ".join(v.split()))), None)


def _name(who: dict[str, Any]) -> str:
    return " ".join(str(who.get(k) or "").strip() for k in ("given", "family")).strip() or str(who.get("name") or "").strip()


def _day(work: dict[str, Any]) -> str:
    """As exact as it is stated: `2008`, `2008-02` or `2008-02-01`."""
    parts = next(iter((work.get("issued") or {}).get("date-parts") or []), None) or []
    return "-".join(f"{p:04d}" if i == 0 else f"{p:02d}" for i, p in enumerate(parts) if isinstance(p, int))


def crossref_ref(w: dict[str, Any]) -> dict[str, Any]:
    doi = w["DOI"].lower()
    return item_ref(f"https://doi.org/{doi}", f"book:doi:{doi}", "book", _first(w.get("title")), next((n for a in w.get("author") or w.get("editor") or [] if (n := _name(a))), None), _day(w) or None,
                    "; ".join(filter(None, (_first(w.get("subtitle")), w.get("publisher"), _first(w.get("ISBN"))))))


def crossref_record(w: dict[str, Any], raw_path: str | None) -> dict[str, Any]:
    doi, day = w["DOI"].lower(), _day(w)
    people = [evidence.mention(role="author", name=n, affiliation="; ".join(x["name"] for x in a.get("affiliation") or [] if x.get("name")), registry={"orcid": a.get("ORCID")})
              for a in w.get("author") or [] if (n := _name(a))]
    return _record(f"book:doi:{doi}", f"https://doi.org/{doi}", _first(w.get("title")), _first(w.get("subtitle")), people, day, raw_path, "crossref", "Crossref",
                   {"doi": doi, "isbn": sorted({i for x in w.get("ISBN") or [] if (i := isbn(x))}), "publishers": [w["publisher"]] if w.get("publisher") else [],
                    "editors": [n for e in w.get("editor") or [] if (n := _name(e))], "kind": w.get("type")})


# --- Open Library ---------------------------------------------------------------------------------------------------------------

def _their_day(text: str) -> str:
    """`October 1, 1988` -> `1988-10-01`; else the year, if one is stated."""
    for form in ("%B %d, %Y", "%b %d, %Y", "%d %B %Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(text.strip(), form).strftime("%Y-%m-%d")
        except ValueError:
            pass
    year = re.search(r"(?<!\d)(1[4-9]|20)\d\d(?!\d)", text)
    return year[0] if year else ""


def _keys(rows: Any, kind: str) -> list[str]:
    """`/authors/OL34184A` from `[{"key": …}]`; anything else in the answer leads to no request."""
    found = (r.get("author", r) if isinstance(r, dict) else {} for r in rows or [])
    return list(dict.fromkeys(k for r in found if isinstance(r, dict) and re.fullmatch(rf"/{kind}/OL\d+[AMW]", k := str(r.get("key")))))


def open_library_record(edition: dict[str, Any], authors: list[dict[str, Any]], raw_path: str | None) -> dict[str, Any]:
    number = edition["key"].rsplit("/", 1)[-1]
    isbns = sorted({i for k in ("isbn_13", "isbn_10") for x in edition.get(k) or [] if (i := isbn(str(x)))})
    names = [n for a in authors if (n := " ".join(str(a.get("name") or "").split()))]
    return _record(f"book:isbn:{isbns[0]}" if isbns else f"book:ol:{number}", f"{OPEN_LIBRARY}/books/{number}", edition.get("title"), edition.get("subtitle"), [evidence.mention(role="author", name=n) for n in names],
                   _their_day(str(edition.get("publish_date") or "")), raw_path, "openlibrary", "Open Library",
                   {"openlibrary": number, "isbn": isbns, "publishers": [p for p in edition.get("publishers") or [] if isinstance(p, str)], "pages": edition.get("number_of_pages"), "by": edition.get("by_statement"),
                    # The search of Wikidata is closed to programs; these numbers lead to a person's record there.
                    "wikidata": {str(a["name"]): q for a in authors if a.get("name") and re.fullmatch(r"Q\d+", q := str((a.get("remote_ids") or {}).get("wikidata")))}})


def _record(id: str, url: str, title: str | None, subtitle: str | None, people: list[dict[str, Any]], day: str, raw_path: str | None, source: str, called: str, extra: dict[str, Any]) -> dict[str, Any]:
    """Without segments: a record says that a book exists and who wrote it, and nothing in it can be quoted as the book."""
    if not title:
        raise CliError("UNSUPPORTED", f"{called} gives no title for {id}", "look for another edition")
    names = [p["name"] for p in people]
    return content_record(id, "book", "book", [], url=url, title=title, description=subtitle, author={"handle": names[0] if names else None}, published_at=day if len(day) == 10 else None, mentions=names,
                          raw_path=raw_path, fetch_method=source, source={"id": f"book:site:{url.split('/')[2]}", "kind": "site", "title": called},
                          extra={"authors": names, "year": int(day[:4]) if day else None, **{k: v for k, v in extra.items() if v}, **({"people": people} if people else {})})


class Books(PlatformAdapter):
    platform = "book"
    capabilities = frozenset({"search", "fetch"})
    opts = {"search": [(("--author",), {"help": "only books with an author whose name has one of these words; the family name alone finds the fewest others"})]}

    def search(self, query, *, limit=20, since=None, author=None, **_):
        if found := isbn(re.sub(r"^isbn[:\s]*", "", query.strip(), flags=re.I)):
            rec = self.fetch(found)
            return [item_ref(rec["url"], rec["id"], "book", rec["title"], rec["author"]["handle"], rec.get("published_at") or str(rec["extra"].get("year") or "") or None, rec.get("description"))]
        only = [f"type:{k}" for k in KINDS] + ([f"from-pub-date:{since}"] if since else [])
        d = http.get_json("crossref", f"{CROSSREF}/works", params={"query.bibliographic": query, "query.author": author, "filter": ",".join(only), "rows": min(limit, 100), "select": FIELDS})
        return [crossref_ref(w) for w in (d.get("message") or {}).get("items") or [] if w.get("DOI")][:limit]

    def fetch(self, item, **_):
        kind, value = meant(item)
        if kind == "doi":
            w = http.get_json("crossref", f"{CROSSREF}/works/{quote(value, safe='')}").get("message") or {}
            if w.get("type") not in KINDS:
                raise CliError("UNSUPPORTED", f"{value} is no book at Crossref but `{w.get('type')}`", f"uv run .agents/skills/research-explorer/scripts/research.py fetch doi:{value}")
            return crossref_record(w, save_raw("book", f"doi_{value}", w))
        edition = self._open("isbn" if kind == "isbn" else "books", value)
        raw = save_raw("book", edition["key"].rsplit("/", 1)[-1], edition)
        return open_library_record(edition, self._authors(edition), raw)

    def _open(self, kind: str, value: str) -> dict[str, Any]:
        """One record of Open Library. A record that was joined with another one names it."""
        for _ in range(2):
            d = http.get_json("openlibrary", f"{OPEN_LIBRARY}/{kind}/{value}.json")
            there = re.fullmatch(rf"/{kind if kind != 'isbn' else 'books'}/(OL\d+[AMW])", str(d.get("location")))
            if (d.get("type") or {}).get("key") != "/type/redirect" or not there:
                break
            kind, value = "books" if kind == "isbn" else kind, there[1]
        if (d.get("type") or {}).get("key") in ("/type/redirect", "/type/delete") or not re.fullmatch(r"/(authors|books|works)/OL\d+[AMW]", str(d.get("key"))):
            raise CliError("NOT_FOUND", f"Open Library has no record any more for {value}")
        return d

    def _authors(self, edition: dict[str, Any]) -> list[dict[str, Any]]:
        """An edition names its authors by number, or leaves them to its work."""
        keys = _keys(edition.get("authors"), "authors")
        if not keys and (works := _keys(edition.get("works"), "works")):
            keys = _keys(self._open(*works[0].split("/")[1:]).get("authors"), "authors")
        out = []
        for key in keys[:MOST_AUTHORS]:
            try:
                out.append(self._open(*key.split("/")[1:]))
            except CliError as e:
                if e.code != "NOT_FOUND":
                    raise
        return out
