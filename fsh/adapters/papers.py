"""arXiv and Hugging Face Papers (specs/05 §2.13). A paper is read by its number from its page on arxiv.org; the interface at another host is closed to
programs by its robots.txt, so the search asks Hugging Face."""

from __future__ import annotations

import re
from typing import Any

from lxml import html as lhtml

from fsh.core import evidence, http
from fsh.core.output import CliError
from fsh.core.platform import PlatformAdapter, content_record, item_ref, save_raw, whole_text_hint
from fsh.core.segments import paragraph_segments, refs

ARXIV = "https://arxiv.org"
HF = "https://huggingface.co/api"
# Numbers until March 2007 carry the name of their archive (`math/0211159`, also written `math.GT/0211159`), later ones do not (`1706.03762`).
ARCHIVES = ("acc-phys adap-org alg-geom ao-sci astro-ph atom-ph bayes-an chao-dyn chem-ph cmp-lg comp-gas cond-mat cs dg-ga funct-an gr-qc hep-ex hep-lat hep-ph hep-th "
            "math math-ph mtrl-th nlin nucl-ex nucl-th patt-sol physics plasm-ph q-alg q-bio quant-ph solv-int supr-con").split()
ID_RE = re.compile(rf"(?:(?<!\d)(?P<new>\d{{2}}(?:0[1-9]|1[0-2])\.\d{{4,5}})|(?<![\w-])(?P<archive>{'|'.join(sorted(ARCHIVES, key=len, reverse=True))})(?:\.[a-z-]+)?/(?P<old>\d{{2}}(?:0[1-9]|1[0-2])\d{{3}}))(?!\d)(?P<version>v[1-9]\d*(?!\w))?", re.I)


def find_id(text: str) -> tuple[str, str | None] | None:
    """The arXiv number in a text or an address and its version: `1706.03762`, `math/0211159`."""
    m = ID_RE.search(text)
    if not m:
        return None
    return m["new"] or f"{m['archive'].lower()}/{m['old']}", (m["version"] or "").lower() or None


def arxiv_id(ref: str) -> tuple[str, str | None]:
    if not (found := find_id(ref)):
        raise CliError("USAGE", f"cannot read an arXiv id from {ref!r}", "use 2401.01234, math/0211159 or an arxiv.org URL")
    return found


def hf_ref(p: dict[str, Any]) -> dict[str, Any]:
    paper = p.get("paper", p)
    return item_ref(f"https://arxiv.org/abs/{paper['id']}", f"arxiv:{paper['id']}", "paper", paper.get("title"), (paper.get("authors") or [{}])[0].get("name"),
                    (paper.get("publishedAt") or "")[:10], paper.get("summary"), {"upvotes": paper.get("upvotes"), "github_repo": paper.get("githubRepo")})


def _in_order(name: str) -> str:
    """`Vaswani, Ashish` -> `Ashish Vaswani`."""
    last, comma, first = name.partition(", ")
    return f"{first} {last}" if comma else name


def parse_page(page: str, aid: str) -> dict[str, Any]:
    """The marks (`<meta name="citation_…">`) of the page of a paper. A page without them, or of another paper, is an error and never an empty record."""
    try:
        root = lhtml.fromstring(page)
    except (ValueError, lhtml.etree.LxmlError):
        root = lhtml.fromstring("<html></html>")

    def marks(name: str) -> list[str]:
        return [t for v in root.xpath("//meta[@name=$name]/@content", name=name) if (t := " ".join(v.split()))]

    title, summary, stated = (next(iter(marks(f"citation_{k}")), "") for k in ("title", "abstract", "arxiv_id"))
    if not title or not summary or (find_id(stated) or ("",))[0] != aid:
        raise CliError("UNSUPPORTED", f"the page of arXiv paper {aid} does not have the marks that fsh reads", "arXiv may have changed its pages: `fsh kb lesson add --kind platform_change`")
    day = re.fullmatch(r"(\d{4})[/-](\d{2})[/-](\d{2})", next(iter(marks("citation_date")), ""))
    history = " ".join(root.xpath("string((//*[contains(concat(' ', @class, ' '), ' submission-history ')])[1])").split())
    category = re.search(r"\(([\w.-]+)\)$", root.xpath("normalize-space((//*[contains(concat(' ', @class, ' '), ' primary-subject ')])[1])"))
    versions = re.findall(r"\[(v[1-9]\d*)\]", history)
    return {"id": aid, "version": versions[-1] if versions else None, "title": title, "summary": summary, "authors": [_in_order(a) for a in marks("citation_author")],
            "published": "-".join(day.groups()) if day else None, "category": category[1] if category else None, "pdf": f"{ARXIV}/pdf/{aid}"}


def build_record(p: dict[str, Any], github: str | None, raw_path: str | None) -> dict[str, Any]:
    segs = paragraph_segments(p["summary"], min_len=1)
    r = refs(p["summary"])
    links = list(dict.fromkeys(r["links"] + ([github] if github else [])))
    return content_record(f"arxiv:{p['id']}", "arxiv", "paper", segs, url=f"{ARXIV}/abs/{p['id']}", title=p["title"], author={"handle": p["authors"][0] if p["authors"] else None},
                          published_at=p["published"], language="en", links=links, mentions=p["authors"], raw_path=raw_path, fetch_method="arxiv_page",
                          extra={"authors": p["authors"], "version": p["version"], "category": p["category"], "pdf_url": p["pdf"], "github_repo": github, **evidence.authors(p["authors"])},
                          source={"id": "arxiv:site:arxiv.org", "kind": "site", "title": "arXiv"})


class Papers(PlatformAdapter):
    platform = "arxiv"
    capabilities = frozenset({"search", "fetch", "trending"})
    opts = {"search": [(("--has-code",), {"action": "store_true"})], "fetch": [(("--pdf",), {"action": "store_true", "help": "name the command that reads the whole paper"})]}

    def search(self, query, *, limit=20, since=None, has_code=False, **_):
        d = http.get_json("huggingface", f"{HF}/papers/search", params={"q": query, "limit": min(limit, 50)})
        items = [hf_ref(p) for p in d]
        if has_code:
            items = [i for i in items if i["metrics"].get("github_repo")]
        return [i for i in items if not since or (i["published_at"] or "") >= since][:limit]

    def trending(self, *, limit=10, has_code=False, **_):
        d = http.get_json("huggingface", f"{HF}/daily_papers", params={"limit": min(limit * 3 if has_code else limit, 100)})
        items = [hf_ref(p) for p in d]
        return [i for i in items if not has_code or i["metrics"].get("github_repo")][:limit]

    def fetch(self, item, *, pdf=False, **_):
        aid, _version = arxiv_id(item)
        page = http.get_text("arxiv", f"{ARXIV}/abs/{aid}", accept="text/html")
        raw = save_raw("arxiv", aid, page, "html")
        paper, github, unknown = parse_page(page, aid), None, None
        if "/" not in aid:  # Hugging Face has no pages for the old numbers
            try:
                github = http.get_json("huggingface", f"{HF}/papers/{aid}").get("githubRepo")
            except CliError as e:
                unknown = None if e.code == "NOT_FOUND" else e.message
        rec = build_record(paper, github, raw)
        if unknown:
            rec["extra"]["github_repo_unknown"] = unknown
        if pdf:
            rec["extra"]["pdf_download_hint"] = whole_text_hint(paper["pdf"], f"arxiv:{aid}")
        return rec

    verbs = {"trending": ([(("--limit",), {"type": int, "default": 10}), (("--has-code",), {"action": "store_true"})], lambda self, args, conn: {"items": self.trending(limit=args.limit, has_code=args.has_code)})}
