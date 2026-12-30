"""A paper that a register names and its whole text, which stands in a file at an address: what the file is, one text with one id, the better word of the two
(PAP-R1 to PAP-R4 of `logic.json`), the command that an agent copies, and every command of the pages that stores a paper. The sites and papers are invented."""

from __future__ import annotations

import html
import json
import re
import shlex
from collections import Counter
from contextlib import closing
from functools import lru_cache
from pathlib import Path
from typing import Any

import httpx
import pytest
from hypothesis import strategies as st

from fsh.adapters import document, papers, research
from fsh.commands import read
from fsh.core import caller, config, content, outside, shown
from fsh.core.db import loads
from fsh.core.output import CliError
from fsh.core.runs import start_run
from logic.every import every
from tests import stores
from tests.integration import documents, support_world
from tests.integration.test_downloads import say

PAGES = Path(__file__).resolve().parents[2] / "skills" / "fsh-read" / "references"
LONG = "is a sentence of an invented paper that is long enough to be kept as one paragraph."
AUTHORS = ["Ada Example", "Bo Sample"]
ABSTRACT = f"This abstract {LONG}"
PDF = documents.pdf([f"Page one {LONG}", f"Page two {LONG}"], info={"Title": "Draft of a paper", "Author": "somebody at a desk", "CreationDate": "D:20240102030405Z"})
RUBBISH = documents.pdf([f"Page one {LONG}", f"Page two {LONG}"], info={"Title": "Microsoft Word - final2.doc", "Author": "Administrator"})
HTML = f"<!DOCTYPE html>\n<html><head><title>A web title</title></head><body><p>Web one {LONG}</p><p>Web two {LONG}</p></body></html>".encode()
EPUB = documents.epub([("one.xhtml", f"<h1>Entries</h1><p>Book one {LONG}</p><p>Book two {LONG}</p>"), ("two.xhtml", f"<h1>Exits</h1><p>Book three {LONG}</p>")], title="A bound title", author="Jane Writer")


def docx() -> bytes:
    import io

    import docx as library
    d, out = library.Document(), io.BytesIO()
    d.core_properties.title = "My notes"
    d.add_paragraph(f"Word one {LONG}")
    d.save(out)
    return out.getvalue()


def arxiv_page(number: str, title: str = "A Real Title", abstract: str = ABSTRACT, versions: int = 1, day: str = "2009/04/09") -> str:
    marks = [("title", title), *(("author", ", ".join(reversed(a.split(" ")))) for a in AUTHORS), ("date", day), ("arxiv_id", number), ("abstract", abstract)]
    history = "".join(f"<br/>[v{n}] Thu, 9 Apr 2009" for n in range(1, versions + 1))
    return "<html><head>" + "".join(f'<meta name="citation_{k}" content="{html.escape(v)}"/>' for k, v in marks) + f'</head><body><div class="submission-history">{history}</div></body></html>'


def work(number: str = "W77", pdf: str | None = "https://files.example/open/77", doi: str | None = "https://doi.org/10.9999/ABC.77") -> dict[str, Any]:
    return {"id": f"https://openalex.org/{number}", "doi": doi, "display_name": "A Real Title", "publication_date": "2009-04-09", "publication_year": 2009, "language": "en", "cited_by_count": 3,
            "abstract_inverted_index": {w: [i] for i, w in enumerate(dict.fromkeys(ABSTRACT.split()))}, "authorships": [{"author": {"display_name": a, "id": f"https://openalex.org/A{n}"}} for n, a in enumerate(AUTHORS, 1)],
            "open_access": {"oa_url": pdf}, "topics": [{"display_name": "Momentum"}]}


@pytest.fixture
def web(conn, net):
    """`{address: (bytes, content-type)}`; what is not there is a 404."""
    def install(pages: dict[str, Any]):
        def handler(r: httpx.Request) -> httpx.Response:
            a = pages.get(str(r.url))
            if a is None:
                return httpx.Response(404)
            if isinstance(a, dict):
                return httpx.Response(200, json=a)
            body, kind = a if isinstance(a, tuple) else (a, "text/html; charset=utf-8")
            return httpx.Response(200, content=body, headers={"content-type": kind} if kind else {})
        return net.answer(handler)
    return install


@pytest.fixture
def as_(monkeypatch):
    return lambda who: monkeypatch.setattr(caller, "caller", lambda: who)


def row(conn, cid: str) -> dict[str, Any]:
    r = dict(conn.execute("SELECT * FROM contents WHERE id = ?", (cid,)).fetchone())
    return {**r, "extra": loads(r["extra_json"], {}), "links": loads(r["links_json"], [])}


def texts(conn, cid: str) -> list[str]:
    return [r[0] for r in conn.execute("SELECT text FROM content_segments WHERE content_id = ? ORDER BY seq", (cid,))]


def ids(conn) -> list[str]:
    return [r[0] for r in conn.execute("SELECT id FROM contents ORDER BY id")]


def shell(command: str) -> list[str]:
    """The words that a shell makes of a command of fsh, without `fsh read`."""
    words = shlex.split(command)
    assert words[:2] == ["fsh", "read"], command
    return words[2:]


# --- what a file from the web is -----------------------------------------------------------------------------------------------------------

WITHOUT_END = ["https://files.example/pdf/0904.1500", "https://files.example/pdf/2307.15196v2", "https://files.example/download", "https://files.example/open/?id=7.5&x=a.b#page=2", "https://files.example/open/"]


BODIES = {"pdf": (PDF, "Draft of a paper"), "html": (HTML, "A web title"), "epub": (EPUB, "A bound title"), "docx": (docx(), "My notes")}


@pytest.mark.parametrize("url", WITHOUT_END)
@pytest.mark.parametrize("what", BODIES)
def test_a_file_at_an_address_without_an_ending_is_read_as_what_it_is(web, url, what):
    body, title = BODIES[what]
    net = web({url.partition("#")[0]: (body, "application/octet-stream")})
    rec = document.Document().fetch(url)
    assert (rec["extra"]["kind"], rec["title"]) == (what, title) and rec["segments"][-1]["text"].endswith(LONG)
    assert len(net.pages) == 1, "one request, and no second one to find the kind"


@pytest.mark.parametrize("what", BODIES)
def test_the_first_bytes_go_before_the_server_and_the_address(web, what):
    for url in (WITHOUT_END[0], "https://files.example/wrong.html", "https://files.example/a.pdf", "https://files.example/a.epub", "https://files.example/a.mp3"):
        for said in (None, "application/octet-stream", "text/html", "application/pdf", "text/plain; charset=utf-8") if what in ("pdf", "html") else ("text/html",):
            web({url: (BODIES[what][0], said)})
            assert document.download(url).suffix == f".{what}", (url, said)


@pytest.mark.parametrize("start", ["", "\ufeff", "\n\n  ", '<?xml version="1.0" encoding="utf-8"?>\n', "<!-- a -->\n<!-- b --> <!-- c -->", "<!--" + " x -->\n<!-- " * 2000 + "-->"])
@pytest.mark.parametrize("tag", ['<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.0 Strict//EN" "x">', "<html lang='en'>", "<HTML>", "<!doctype html>"])
def test_a_page_begins_in_many_ways(web, start, tag):
    web({"https://files.example/7.5": (f"{start}{tag}<body><p>One {LONG}</p></body>".encode(), "application/octet-stream")})
    assert document.download("https://files.example/7.5").suffix == ".html"


@pytest.mark.parametrize(("url", "said", "body", "end"), [
    ("https://files.example/notes.md", "text/plain", b"# Notes", ".md"), ("https://files.example/notes.md", "text/html", b"# Notes\n\nplain words", ".md"), ("https://files.example/notes.txt", None, b"plain", ".txt"),
    ("https://files.example/notes.TXT?raw=1", "application/octet-stream", b"plain", ".txt"), ("https://files.example/7.5", "text/plain", b"plain", ".txt"), ("https://files.example/7.5", "text/markdown", b"plain", ".md"),
    ("https://files.example/table.csv", "text/csv", b"a,b", ".csv"), ("https://files.example/talk.mp3", "application/octet-stream", b"ID3\0", ".mp3"), ("https://files.example/7.5", "audio/mpeg", b"ID3\0", ".mp3"),
    ("https://files.example/talk.mp4", "video/mp4", b"\0\0\0", ".mp4"), ("https://files.example/talk.mkv", "video/x-strange", b"\0", ".mkv"), ("https://files.example/paper", "text/html", b"<p>a part of a page", ".html"),
    ("https://files.example/about-pdf", "text/plain", b"The line %PDF-1.7 begins such a file", ".txt"), ("https://files.example/7.5", None, b"\r\n%PDF-1.4\n", ".pdf"), ("https://files.example/a.docx", "text/html", b"plain words", ".html")])
def test_the_server_says_it_when_the_bytes_do_not_and_the_address_last(web, url, said, body, end):
    web({url: (body, said)})
    assert document.download(url).suffix == end


@pytest.mark.parametrize(("url", "said", "body"), [
    ("https://files.example/7.5", None, b"plain words"), ("https://files.example/7.5", "application/octet-stream", b"plain words"), ("https://files.example/a.exe", "application/octet-stream", b"MZ\0\0"), ("https://files.example/7.5", "text/plain", b"\x89PNG\0\0"),
    ("https://files.example/table.xlsx", "application/zip", documents.packed({"xl/workbook.xml": "<a/>"})), ("https://files.example/7.5", "text/plain", documents.packed({"a.txt": "words"})), ("https://files.example/7.5", "text/html", b"PK\x03\x04 and no zip"),
    ("https://files.example/7.5", "image/png", b"\x89PNG\0"), ("https://files.example/a.json", "application/json", b"{}"), ("https://files.example/7.5", "application/pdf; x=y", b"")])
def test_what_nobody_can_tell_is_refused_and_leaves_no_file(web, url, said, body):
    web({url: (body, said)})
    if said and "pdf" in said:  # the server says what it is, and it is broken
        assert document.download(url).suffix == ".pdf"
        return
    e = pytest.raises(CliError, document.Document().fetch, url).value
    assert e.code == "UNSUPPORTED" and url in e.message and "load-" not in e.message and "PDF" in (e.hint or "")
    assert list((config.data_dir() / "papers").iterdir()) == []


def test_a_zip_with_too_many_parts_keeps_its_limit(web, monkeypatch):
    monkeypatch.setattr(document, "PARTS", 3)
    web({"https://files.example/7.5": (EPUB, None)})
    assert pytest.raises(CliError, document.Document().fetch, "https://files.example/7.5").value.code == "LIMIT_REACHED"
    assert list((config.data_dir() / "papers").iterdir()) == []


def test_one_address_has_one_file_and_no_part_of_it_is_a_path(web):
    url = "https://files.example/x/..%2f..%2fevil.sh%00?a=/../../b.pdf"
    folder = config.data_dir() / "papers"
    web({url: (PDF, None)})
    first = document.download(url)
    old = first.with_suffix(".1500")  # as the version before left it
    old.write_bytes(b"old")
    other = folder / "0123456789abcdef.pdf"
    other.write_bytes(b"of another address")
    web({url: (HTML, None)})
    second = document.download(url)
    assert first.parent == second.parent == folder and re.fullmatch(r"[0-9a-f]{16}\.html", second.name) and first.stem == second.stem
    assert sorted(folder.iterdir()) == sorted([second, other]) and second.read_bytes() == HTML


def test_a_file_on_this_computer_keeps_its_ending(conn, tmp_path):
    for name, kind in (("a.txt", "text"), ("paper", "text")):
        (tmp_path / name).write_bytes(HTML)
        assert document.Document().fetch(str(tmp_path / name))["extra"]["kind"] == kind
    (tmp_path / "0904.1500").write_bytes(PDF)
    assert pytest.raises(CliError, document.Document().fetch, str(tmp_path / "0904.1500")).value.code == "UNSUPPORTED"


# --- its title ----------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("title", ["", "   ", "untitled", "Untitled-1", "Microsoft Word - x.doc", "Microsoft PowerPoint - Talk", "0904.1500", "12", "arXiv:0904.1500v2  [q-fin.TR]  9 Apr 2009", "C:\\\\Users\\\\bo\\\\x.doc", "/home/bo/x", "file:///tmp/a",
                                   "https://files.example/a", "paper_final.tex", "main.dvi", "Document1", "PowerPoint Presentation", "\x01\x02", "Title", "x" * 600, "a4"])
def test_a_title_that_says_nothing_gives_way_to_the_address(web, title):
    web({"https://files.example/open/On%20Trends_2.pdf?x=1": (documents.pdf([f"One {LONG}"], info={"Title": title, "Author": title}), None)})
    rec = document.Document().fetch("https://files.example/open/On%20Trends_2.pdf?x=1")
    assert rec["title"] == "On Trends_2" and rec["author"]["handle"] is None and "people" not in rec["extra"]


@pytest.mark.parametrize(("title", "kept"), [("Trends  in\x02 1987", "Trends in 1987"), ("Paper Money", "Paper Money"), ("VaR", "VaR"), ("1984: a year of trades", "1984: a year of trades"), ("Untitled masterpieces of the market", "Untitled masterpieces of the market")])
def test_a_title_that_says_something_stays(web, title, kept):
    web({"https://files.example/7.5": (documents.pdf([f"One {LONG}"], info={"Title": title}), None)})
    assert document.Document().fetch("https://files.example/7.5")["title"] == kept


@pytest.mark.parametrize(("url", "title"), [("https://files.example/pdf/0904.1500", "0904.1500"), ("https://files.example/open/", "open"), ("https://files.example/", "files.example"), ("https://files.example/a%2Fb%0Ac.pdf", "a/b c"), ("https://files.example/v1.2/%E6%80%BB%E7%BB%93.PDF", "总结")])
def test_the_last_part_of_the_address_is_the_title_when_the_file_has_none(web, url, title):
    web({url: (RUBBISH, "application/pdf")})
    rec = document.Document().fetch(url)
    assert rec["title"] == title and rec.get("published_at") is None, "the day on which a PDF was made is not the day of the paper"


# --- PAP-R2: one paper has one id ---------------------------------------------------------------------------------------------------------

NUMBERS = st.one_of(st.tuples(st.just(""), st.from_regex(r"(0[7-9]|1\d|2[0-9])(0[1-9]|1[0-2])\.\d{4,5}", fullmatch=True)), st.tuples(st.sampled_from(["math", "hep-th", "q-bio", "cond-mat"]), st.from_regex(r"9\d(0[1-9]|1[0-2])\d{3}", fullmatch=True)))


@every(st.tuples(NUMBERS, st.sampled_from(["", ".GT", ".gt"]), st.sampled_from(["", "v1", "V2", "v12"]), st.sampled_from(["arxiv:", "arXiv:", "ARXIV:", "arxiv:https://arxiv.org/abs/", "paper:doi:10.48550/arXiv.", "paper:doi:10.48550/ARXIV."]),
                 st.sampled_from(["https://arxiv.org/pdf/{}", "https://arxiv.org/pdf/{}.pdf", "http://www.arxiv.org/pdf/{}?download=1", "https://arxiv.org/html/{}#S2", "https://export.arxiv.org/pdf/{}"])))
def test_pap_r2_every_way_to_name_a_paper_is_one_id(number, category, version, named, address):
    archive, digits = number
    said = f"{archive}{category}/{digits}" if archive else digits
    one = f"arxiv:{papers.arxiv_id(said + version)[0]}"
    assert one == (f"arxiv:{archive}/{digits}" if archive else f"arxiv:{digits}")
    assert document.one_id(named + said + version, "https://files.example/x.pdf") == one, "PAP-R2: as `fsh read arxiv fetch` names it"
    assert document.one_id(None, address.format(said + version)) == one, "PAP-R2: the address of a paper at arXiv names it, too"
    assert document.one_id("book:isbn:9780000000002", address.format(said)) == "book:isbn:9780000000002", "what the caller says goes first"


@pytest.mark.parametrize(("given", "one"), [("paper:doi:10.9999/ABC.77", "paper:doi:10.9999/abc.77"), ("paper:doi:https://doi.org/10.9999/ABC", "paper:doi:10.9999/abc"), ("paper:openalex:w77", "paper:openalex:W77"), ("paper:openalex:https://openalex.org/W77", "paper:openalex:W77"),
                                            ("book:0123456789abcdef0123456789abcdef", "book:0123456789abcdef0123456789abcdef"), ("web:0011223344556677", "web:0011223344556677")])
def test_pap_r2_an_id_of_another_register(given, one):
    assert document.one_id(given, None) == one


def test_pap_r2_what_is_no_paper(web):
    for url in ("https://arxiv.org/abs/0904.1500", "https://arxiv.org/list/0904.1500", "https://files.example/pdf/0904.1500", "https://arxiv.org.files.example/pdf/0904.1500", "/tmp/arxiv.org/pdf/0904.1500", None):
        assert document.one_id(None, url) is None, url
    net = web({})
    assert pytest.raises(CliError, document.Document().fetch, "https://files.example/x", source_id="arxiv:momentum").value.code == "USAGE" and net.pages == [], "said before anything is loaded"


# --- PAP-R1 and PAP-R4: which value wins, and where the words stand ---------------------------------------------------------------------------

@lru_cache
def readings() -> dict[str, dict[str, Any]]:
    """Records of the real readers. A letter in front says who speaks: `r` a register, `f` a file."""
    import tempfile
    out: dict[str, dict[str, Any]] = {}
    for name, title, abstract, day in (("r1", "A Real Title", ABSTRACT, "2009/04/09"), ("r2", "A Corrected Title", f"The second version of it {LONG}", "2009/04/10")):
        out[name] = papers.build_record(papers.parse_page(arxiv_page("0904.1500", title, abstract, int(name[1]), day), "0904.1500"), "https://github.com/ada/example" if name == "r1" else None, f"data/raw/arxiv/{name}.html")
    out["r3"] = {**research.build_record({**work(), "publication_date": None, "language": None}, None), "id": "arxiv:0904.1500", "platform": "arxiv"}
    with tempfile.TemporaryDirectory() as there:
        for name, end, body, more in (("f1", ".pdf", PDF, {}), ("f2", ".pdf", RUBBISH, {}), ("f3", ".html", HTML, {}), ("f4", ".pdf", PDF, {"title": "Named by the caller", "author": "Named Author"}), ("f5", ".epub", EPUB, {})):
            path = Path(there) / f"{name}{end}"
            path.write_bytes(body)
            out[name] = document.build_record(path, "arxiv:0904.1500", url=f"https://arxiv.org/pdf/0904.1500{name}", ocr="off", **more)
    return out


SAID_BY = {"f1": (2, 2), "f2": (1, 0), "f3": (2, 0), "f4": (3, 3), "f5": (2, 2)}  # how much the title and the author of a file are worth: 3 the caller, 2 the data of the file, 1 its address


def best(reads: list[str], column: int, value) -> Any:
    """By the rule and not by the code: what a register says, the newest one that says it; else the best word of a file, and of two that are worth the same the newest."""
    said = [(9 if n[0] == "r" else SAID_BY[n][column], i, v) for i, n in enumerate(reads) if (v := value(readings()[n]))]
    return max(said)[2] if said else None


@every(st.tuples(st.lists(st.sampled_from(["r1", "r2", "r3", "f1", "f2", "f3", "f4", "f5"]), min_size=1, max_size=6)), (["r1", "f1"],), (["f1", "r1"],), (["r1", "f2", "f2"],), (["f2", "f1", "f2", "r3"],), (["f4", "f1"],), (["f4", "r3", "f1"],), (["r1", "f3", "r1", "f3"],),
       (["f5", "f5", "r2", "f5"],), (["r1", "f1", "r2"],), at_once=1, steps=8)
def test_pap_r1_pap_r4_any_order_of_a_register_and_the_file(reads):
    with closing(stores.copy_of(support_world._empty())) as conn:
        _any_order(conn, start_run(conn, "test", "pytest", "manual", "test-model"), reads)


def _any_order(conn, run: int, reads: list[str]) -> None:
    cid, had = "arxiv:0904.1500", {}
    for i, name in enumerate(reads):
        content.add_content(conn, {**readings()[name], "id": cid}, run)
        now = {r["seq"]: (r["kind"], r["text"]) for r in conn.execute("SELECT seq, kind, text FROM content_segments WHERE content_id = ?", (cid,))}
        assert all(now[s][0] == k for s, (k, _) in had.items()), "PAP-R4"
        if name in reads[:i] and not (name[0] == "r" and {"r1", "r2", "r3"} & set(reads[reads.index(name) + 1:i]) - {name}):
            assert now == had, "PAP-R4: what was read before adds nothing and changes nothing"
        had = now
    got, registers, files = row(conn, cid), [n for n in reads if n[0] == "r"], [n for n in reads if n[0] == "f"]
    assert got["title"] == best(reads, 0, lambda r: r["title"]), f"PAP-R1: the title after {reads}"
    assert got["author_handle"] == best(reads, 1, lambda r: r["author"]["handle"]), f"PAP-R1: the author after {reads}"
    assert (got["published_at"], got["language"]) == (best(registers, 0, lambda r: r.get("published_at")), best(registers, 0, lambda r: r.get("language"))), "PAP-R1: a file says no day"
    main = readings()[(registers or files)[-1]]
    assert (got["url"], got["fetch_method"], got["platform"], got["content_type"], got["source_id"]) == (main["url"], main["fetch_method"], "arxiv", "paper", main["source"]["id"]), f"PAP-R1: the address after {reads}"
    whole = got["extra"].pop("whole_text", None) if registers else got["extra"]
    if registers:
        assert got["extra"] == json.loads(json.dumps({k: v for k, v in main["extra"].items() if k != "people"})), "PAP-R1: the numbers of the register, all of the newest"
    assert bool(whole) == bool(files)
    if files:
        last = readings()[files[-1]]
        assert {k: whole[k] for k in last["extra"] if k != "said_by"} == {k: v for k, v in last["extra"].items() if k != "said_by"} and (whole.get("url") or got["url"]) == last["url"], "PAP-R1: the numbers of the file, all of the newest"
    assert set(got["links"]) >= {link for n in (registers[-1:] + files[-1:]) for link in readings()[n]["links"]}
    places = {(n[0], s["locator"].get("chapter"), "page" in s["locator"], s["locator"].get("page", s["locator"].get("para"))): s["text"] for n in reads for s in readings()[n]["segments"]}
    assert Counter(texts(conn, cid)) == Counter(content.clean_text(t) for t in places.values()), f"PAP-R4: the words after {reads}"


@pytest.mark.parametrize("kind", ["f1", "f3", "f5"])
@pytest.mark.parametrize("first", ["r1", "file"])
def test_pap_r4_a_cited_quote_keeps_its_words_and_its_place(seeded, run_id, kind, first):
    from tests.integration.test_cards import commit, make_decision
    order = ["r1", kind] if first == "r1" else [kind, "r1"]
    content.add_content(seeded, readings()[order[0]], run_id)
    before = [tuple(r) for r in seeded.execute("SELECT seq, text FROM content_segments WHERE content_id = 'arxiv:0904.1500' ORDER BY seq")]
    d = make_decision()
    d["new_card"]["citation"] |= {"content_id": "arxiv:0904.1500", "segment_seq": before[0][0], "quote": before[0][1][:60]}
    commit(seeded, run_id, d)
    for name in (order[1], order[0], "r2", order[1]):
        content.add_content(seeded, readings()[name], run_id)
    after = [tuple(r) for r in seeded.execute("SELECT seq, text FROM content_segments WHERE content_id = 'arxiv:0904.1500' ORDER BY seq")]
    assert after[0] == before[0] and len({s for s, _ in after}) == len(after) == len(readings()["r1"]["segments"]) + len(readings()[kind]["segments"])


def test_pap_r4_two_chapters_of_one_name_are_both_kept(conn, run_id, tmp_path):
    (tmp_path / "a.epub").write_bytes(documents.epub([(f"{n}.xhtml", f"<h1>Notes</h1><p>In chapter {n} this {LONG}</p>") for n in ("one", "two", "three")]))
    whole = document.build_record(tmp_path / "a.epub", "arxiv:0904.1500")
    for rec in (readings()["r1"], whole, readings()["r1"], whole):
        content.add_content(conn, rec, run_id)
    assert texts(conn, "arxiv:0904.1500") == [ABSTRACT, *(content.clean_text(s["text"]) for s in whole["segments"])] and len(whole["segments"]) >= 3


# --- a text of the version before -----------------------------------------------------------------------------------------------------------

def old_reading(name: str, title: str, **over: Any) -> dict[str, Any]:
    """As the version before stored it: no word about who has said a thing, and the ending of the address as the kind."""
    rec = readings()[name]
    return {**rec, "title": title, "extra": {k: v for k, v in rec["extra"].items() if k != "said_by"} | {"file": "4d7fda94a9a40b0c.pdf"}, **over}


def test_a_title_that_was_the_name_of_a_file_is_healed(conn, run_id):
    content.add_content(conn, old_reading("f2", "4d7fda94a9a40b0c", platform="file", content_type="file", source=None), run_id)
    content.add_content(conn, readings()["f2"], run_id)
    assert (row(conn, "arxiv:0904.1500")["title"], row(conn, "arxiv:0904.1500")["platform"]) == ("0904.1500f2", "arxiv")
    content.add_content(conn, readings()["r1"], run_id)
    got = row(conn, "arxiv:0904.1500")
    assert (got["title"], got["author_handle"], got["published_at"], got["content_type"], got["source_id"], got["extra"]["authors"]) == ("A Real Title", AUTHORS[0], "2009-04-09", "paper", "arxiv:site:arxiv.org", AUTHORS)


@pytest.mark.parametrize("kind", ["f3", "f5"])
def test_paragraphs_of_the_version_before_are_found_again(conn, run_id, kind):
    content.add_content(conn, readings()[kind], run_id)
    conn.execute("UPDATE content_segments SET locator_json = json_remove(locator_json, '$.of')")
    there = texts(conn, "arxiv:0904.1500")
    content.add_content(conn, readings()["r1"], run_id)
    content.add_content(conn, readings()[kind], run_id)
    assert texts(conn, "arxiv:0904.1500") == [*there, ABSTRACT]


def test_the_abstract_beside_a_pdf_of_the_version_before_does_not_come_twice(conn, run_id):
    """There the PDF had taken the place of the record, title and all."""
    content.add_content(conn, readings()["r1"], run_id)
    old = old_reading("f1", "Draft of a paper")
    content.add_content(conn, old, run_id)
    conn.execute("UPDATE contents SET title = ?, fetch_method = 'document:pdf', extra_json = ? WHERE id = 'arxiv:0904.1500'", (old["title"], json.dumps(old["extra"])))
    there = texts(conn, "arxiv:0904.1500")
    for name in ("r1", "f1"):
        content.add_content(conn, readings()[name], run_id)
    got = row(conn, "arxiv:0904.1500")
    assert texts(conn, "arxiv:0904.1500") == there and (got["title"], got["extra"]["authors"], got["extra"]["whole_text"]["pages"]) == ("A Real Title", AUTHORS, 2)


def test_a_record_entered_by_hand_keeps_its_title_and_can_be_cited_then(conn, run_id):
    by_hand = {"id": "book:isbn:9780000000002", "platform": "book", "content_type": "book", "title": "Entered by hand", "segments": []}
    content.add_content(conn, by_hand, run_id)
    content.add_content(conn, {**readings()["f5"], "id": by_hand["id"], "platform": "book", "content_type": "book", "source": None}, run_id)
    got = row(conn, by_hand["id"])
    assert (got["title"], got["author_handle"], got["fetch_method"], got["process_status"]) == ("Entered by hand", "Jane Writer", "document:epub", "new")


# --- the two commands, one after the other ------------------------------------------------------------------------------------------------------

def arxiv_site(number: str = "0904.1500", body: bytes = PDF) -> dict[str, Any]:
    return {f"https://arxiv.org/abs/{number}": arxiv_page(number), f"https://arxiv.org/pdf/{number}": (body, "application/pdf"), f"https://huggingface.co/api/papers/{number}": {"githubRepo": "https://github.com/ada/example"}}


@pytest.mark.parametrize("who", ["agent", "person"])
@pytest.mark.parametrize("number", ["0904.1500", "hep-th/9901001"])
@pytest.mark.parametrize("abstract_first", [True, False])
def test_the_abstract_and_the_whole_text_are_one_text(web, conn, run_id, as_, capsys, who, number, abstract_first):
    net = web(arxiv_site(number))
    as_(who)
    code, out = say(capsys, "arxiv", "fetch", number, "--pdf", "--run", str(run_id))
    assert code == 0 and ids(conn) == [], "nothing is stored without --ingest"
    command = out["data"]["read_whole_text"]
    assert command == f"fsh read document fetch https://arxiv.org/pdf/{number} --source-id arxiv:{number} --ingest --run {run_id}"
    calls = [["arxiv", "fetch", number, "--ingest", "--run", str(run_id)], shell(command)]
    for argv in calls if abstract_first else calls[::-1]:
        code, out = say(capsys, *argv)
        assert code == 0, out
    assert len(out["data"]["content"]["title"]) > 5 and out["data"]["content"]["title"] == "A Real Title", "the answer names the paper as it is stored"
    got = row(conn, f"arxiv:{number}")
    assert ids(conn) == [f"arxiv:{number}"]
    assert (got["title"], got["author_handle"], got["published_at"], got["platform"], got["content_type"], got["source_id"]) == ("A Real Title", AUTHORS[0], "2009-04-09", "arxiv", "paper", "arxiv:site:arxiv.org")
    assert got["extra"]["authors"] == AUTHORS and got["extra"]["whole_text"]["pages"] == 2 and "pdf_download_hint" not in got["extra"] and got["url"] == f"https://arxiv.org/abs/{number}"
    assert sorted(texts(conn, f"arxiv:{number}")) == sorted([ABSTRACT, f"Page one {LONG}", f"Page two {LONG}"])
    people = [loads(r[0], {})["name"] for r in conn.execute("SELECT said_json FROM mentions")]
    assert sorted(people) == AUTHORS, "the name in the data of the PDF makes no second person"
    asked, before = len(net.pages), [tuple(r) for r in conn.execute("SELECT * FROM content_segments ORDER BY id")]
    for argv in calls:
        assert say(capsys, *argv)[1]["data"]["ingest"]["segments_added"] == 0
    assert [tuple(r) for r in conn.execute("SELECT * FROM content_segments ORDER BY id")] == before and {k: v for k, v in row(conn, f"arxiv:{number}").items() if k not in ("fetched_at", "updated_at")} == {k: v for k, v in got.items() if k not in ("fetched_at", "updated_at")}
    assert len(net.pages) - asked == (3 if "/" not in number else 2), "the same requests as before"


def test_a_long_paper_that_begins_with_its_pdf_is_a_paper_of_its_register(web, conn, run_id, as_, capsys):
    as_("agent")
    web({"https://api.openalex.org/works/W77": work(), "https://files.example/open/77": (documents.pdf([f"Page {i} {LONG}" for i in range(document.BOOK_PAGES + 5)]), None)})
    command = say(capsys, "openalex", "fetch", "W77", "--pdf")[1]["data"]["read_whole_text"]
    assert command == "fsh read document fetch https://files.example/open/77 --source-id paper:doi:10.9999/abc.77 --ingest"
    assert say(capsys, *shell(command))[1]["error"]["code"] == "RUN_REQUIRED"
    code, out = say(capsys, *shell(command), "--run", str(run_id))
    got = row(conn, "paper:doi:10.9999/abc.77")
    assert code == 0 and (got["platform"], got["content_type"], got["source_id"], got["title"]) == ("paper", "paper", "paper:site:openalex.org", "77")
    assert say(capsys, "semanticscholar", "fetch", "W77", "--ingest", "--run", str(run_id))[0] == 0
    got = row(conn, "paper:doi:10.9999/abc.77")
    assert (got["title"], got["author_handle"], got["published_at"], got["extra"]["topics"], got["extra"]["whole_text"]["pages"]) == ("A Real Title", AUTHORS[0], "2009-04-09", ["Momentum"], 85)


@pytest.mark.parametrize("address", [None, "", "ftp://files.example/a.pdf", "--db=/tmp/x", "javascript:alert(1)"])
def test_a_register_without_a_pdf_says_so_as_before(web, conn, address, capsys):
    web({"https://api.openalex.org/works/W77": work(pdf=address)})
    code, out = say(capsys, "openalex", "fetch", "W77", "--pdf")
    assert (code, out["error"]["code"]) == (5, "NOT_FOUND") and "no open-access PDF" in out["error"]["message"]


# --- PAP-R3: the command that somebody copies into a shell ----------------------------------------------------------------------------------

STRANGE = st.text(st.sampled_from("ab/7.:?&=;$()`'\"\\ \n\r\t#%*!~<>|{}[]-é\u202e\x00"), max_size=30)


@every(st.tuples(STRANGE, STRANGE, st.sampled_from(["agent", "person"]), st.sampled_from([None, 7])), ("a;rm -rf ~", "$(id)", "person", 7), ("a'b", "\n--db x", "person", None), ("$(id)", "x", "agent", 7), ("a b", "'", "agent", None), at_once=25)
def test_pap_r3_a_shell_makes_of_it_the_one_command_and_nothing_else(tail, name, who, run):
    from fsh.core.platform import whole_text_command, whole_text_hint
    url, cid = f"https://files.example/{tail}", f"paper:doi:10.9/{name}"
    said = whole_text_command(whole_text_hint(url, cid), cid, run, who)
    if who == "agent" and not outside.address(url):
        assert said is None, "PAP-R3: an agent gets only an address that stands its check"
        return
    one = shown.neutral(cid) if who == "agent" else cid
    assert shlex.split(said) == ["fsh", "read", "document", "fetch", url, "--source-id", one, "--ingest", *(["--run", "7"] if run else [])], "PAP-R3"


def test_pap_r3_a_real_shell_and_an_agent(web, conn, run_id, as_, capsys, tmp_path):
    import subprocess
    evil = "https://files.example/a;touch$IFS'x' $(touch y)\n`touch z`"
    evil_id = "10.9/$(touch q);'\n"
    web({"https://api.openalex.org/works/W77": work(pdf=evil, doi=f"https://doi.org/{evil_id}")})
    as_("person")
    command = say(capsys, "openalex", "fetch", "W77", "--pdf", "--run", str(run_id))[1]["data"]["read_whole_text"]
    (tmp_path / "empty").mkdir()
    got = subprocess.run(["sh", "-c", f"fsh() {{ printf '%s\\0' \"$@\"; }}\n{command}"], cwd=(there := tmp_path / "empty"), capture_output=True, text=True, env={"PATH": "/usr/bin:/bin"}, check=True)
    assert got.stdout.split("\0")[:-1] == ["read", "document", "fetch", evil, "--source-id", shown.neutral(f"paper:doi:{evil_id}"), "--ingest", "--run", str(run_id)] and not list(there.iterdir()) and not got.stderr
    as_("agent")
    code, out = say(capsys, "openalex", "fetch", "W77", "--pdf", "--ingest", "--run", str(run_id))
    assert code == 0 and "read_whole_text" not in out["data"] and any("address" in w for w in out["warnings"]) and "touch" not in json.dumps(out)


# --- every command of the pages that stores a paper --------------------------------------------------------------------------------------------

def commands_of_the_pages() -> list[tuple[str, str]]:
    """As they stand there: `(page, command)`. In a table whose heading names the reader, a line begins with `fetch`."""
    found = []
    for page in sorted(PAGES.glob("*.md")):
        text = page.read_text(encoding="utf-8")
        reader = re.match(r"# .*`(fsh read \w+) …`", text)
        for code in re.findall(r"`([^`]+)`", text):
            said = f"{reader[1]} {code}" if reader and code.startswith("fetch ") else code
            if re.match(r"fsh read (arxiv|openalex|semanticscholar|document) fetch .*--ingest", said) and "<recording>" not in said and "<file>" not in said:
                found.append((page.stem, said.replace("\\|", "|")))
    return found


VALUES = {"<number>": "0904.1500", "<number or address>": "https://arxiv.org/abs/0904.1500v1", "<DOI, SSRN address or number>": "10.9999/ABC.77", "<path or address>": "https://arxiv.org/pdf/0904.1500", "<address of the PDF>": "https://files.example/open/77", "<id>": "paper:doi:10.9999/abc.77"}


def ways(command: str) -> list[str]:
    """With and without what stands in brackets."""
    command = re.sub(r" \[--(?:title|author|ocr)[^\]]*\]", "", command)
    return [re.sub(r" \[[^\]]*\]", "", command), re.sub(r" \[([^\]]*)\]", r" \1", command)] if "[" in command else [command]


def test_the_pages_name_the_commands():
    said = commands_of_the_pages()
    assert {p for p, _ in said} >= {"arxiv", "papers", "document"} and len(said) >= 4
    assert any("--source-id" in c for p, c in said if p == "arxiv") and any("--source-id" in c for p, c in said if p == "papers")


@pytest.mark.parametrize(("page", "command"), [(p, w) for p, c in commands_of_the_pages() for w in ways(c)])
def test_a_command_of_a_page_stores_the_paper(web, conn, run_id, as_, capsys, page, command):
    as_("agent")
    web({**arxiv_site(), "https://api.openalex.org/works/doi:10.9999/ABC.77": work(), "https://files.example/open/77": (PDF, None)})
    for said, value in VALUES.items():
        command = command.replace(said, value)
    command = re.sub(r"--run R\b", f"--run {run_id}", command)
    assert not re.search(r"[<>\[\]…]", command), f"{page}: this test does not know a word of `{command}`"
    code, out = say(capsys, *shell(command))
    assert code == 0 and out["data"]["ingest"]["status"] == "created", out
    [cid] = ids(conn)
    assert cid in ("arxiv:0904.1500", "paper:doi:10.9999/abc.77") and row(conn, cid)["title"] in ("A Real Title", "Draft of a paper") and row(conn, cid)["content_type"] == "paper"
    if "document fetch" in command:
        assert f"Page two {LONG}" in texts(conn, cid), "the whole text"


def test_the_two_commands_of_the_arxiv_page(web, conn, run_id, as_, capsys):
    """In the order of the page: choose by the abstract, then read the whole paper."""
    as_("agent")
    web(arxiv_site())
    for command in (ways(c)[0] for p, c in commands_of_the_pages() if p == "arxiv"):
        for said, value in VALUES.items():
            command = command.replace(said, value)
        assert say(capsys, *shell(command.replace("--run R", f"--run {run_id}")))[0] == 0
    got = row(conn, "arxiv:0904.1500")
    assert ids(conn) == ["arxiv:0904.1500"] and (got["title"], got["author_handle"], got["published_at"], got["extra"]["authors"]) == ("A Real Title", AUTHORS[0], "2009-04-09", AUTHORS) and len(texts(conn, "arxiv:0904.1500")) == 3
