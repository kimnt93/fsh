"""The readers of FSH-10 against recorded answers of 2026-12-27, cut down: a paper by its number, the record of a book, a person's record at Wikidata.
Where an answer had to be wrong, joined or hostile, it is invented."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from fsh.adapters import books, papers, research, web, wikidata
from fsh.core import content, evidence, persons, robots
from fsh.core.output import CliError
from tests.integration.test_adapters_api import valid

FX = Path(__file__).resolve().parents[1] / "fixtures"
PAGE = (FX / "paper/arxiv.html").read_text(encoding="utf-8")
EDITION, WORK, TIM = (json.loads((FX / f).read_text(encoding="utf-8")) for f in ("books/openlibrary_edition.json", "books/crossref_work.json", "wikidata/Q80.json"))
ORCID, OTHER_ORCID = "0099-0000-0000-0011", "0099-0000-0000-0038"


@pytest.fixture
def answers(repo, net):
    """`{address: answer}`; an address that is not there is a 404, so a request too many is seen in `net.pages`."""
    def install(pages, robots_txt=None):
        def handler(r: httpx.Request) -> httpx.Response:
            a = pages.get(str(r.url), 404)
            return a if isinstance(a, httpx.Response) else httpx.Response(a) if isinstance(a, int) else httpx.Response(200, text=a) if isinstance(a, str) else httpx.Response(200, json=a)
        if robots_txt:
            net.robots = lambda r: httpx.Response(200, content=(FX / "robots" / robots_txt).read_bytes())
        return net.answer(handler)
    return install


# --- arXiv ----------------------------------------------------------------------------------------------------------------------------------

ABS = "https://arxiv.org/abs/"


def test_a_paper_is_read_from_its_page(answers):
    net = answers({ABS + "1706.03762": PAGE, "https://huggingface.co/api/papers/1706.03762": {"githubRepo": "https://github.com/tensorflow/tensor2tensor"}})
    rec = valid(papers.Papers().fetch("https://arxiv.org/pdf/1706.03762v5.pdf", pdf=True))
    x = rec["extra"]
    assert (rec["id"], rec["title"], rec["published_at"], rec["url"]) == ("arxiv:1706.03762", "Attention Is All You Need", "2017-06-12", ABS + "1706.03762")
    assert (x["version"], x["category"], x["pdf_url"], len(x["authors"])) == ("v7", "cs.CL", "https://arxiv.org/pdf/1706.03762", 8)
    assert x["authors"][0] == "Ashish Vaswani" and x["authors"][5] == "Aidan N. Gomez" and x["people"][0] == {"role": "author", "name": "Ashish Vaswani"}
    assert rec["segments"][0]["text"].startswith("The dominant sequence") and rec["links"] == ["https://github.com/tensorflow/tensor2tensor"]
    assert x["pdf_download_hint"].endswith("fsh read document fetch https://arxiv.org/pdf/1706.03762 --source-id arxiv:1706.03762")
    assert net.pages == [ABS + "1706.03762", "https://huggingface.co/api/papers/1706.03762"], "nobody asks export.arxiv.org"


@pytest.mark.parametrize(("said", "number"), [
    ("math/0211159", ("math/0211159", None)), ("arXiv:math/0211159v1", ("math/0211159", "v1")), ("https://arxiv.org/abs/math.DG/0211159", ("math/0211159", None)), ("https://arxiv.org/pdf/hep-th/9711200v3.pdf", ("hep-th/9711200", "v3")),
    ("2401.01234V2", ("2401.01234", "v2")), ("arxiv:0704.0001", ("0704.0001", None)), ("https://doi.org/10.48550/arXiv.2401.01234", ("2401.01234", None)),
])
def test_every_way_to_write_a_number(said, number):
    assert papers.arxiv_id(said) == number


@pytest.mark.parametrize("said", ["", "momentum", "2413.01234", "2401.012345", "status/0211159", "aftermath/0211159", "math/021115", "math/02111590", "W2401"])
def test_what_is_no_number(said):
    with pytest.raises(CliError, match="arXiv id"):
        papers.arxiv_id(said)


def test_an_old_number_keeps_its_archive_in_the_id(answers):
    page = PAGE.replace("1706.03762", "math/0211159")
    net = answers({ABS + "math/0211159": page})
    assert valid(papers.Papers().fetch("math.DG/0211159v1"))["id"] == "arxiv:math/0211159"
    assert net.pages == [ABS + "math/0211159"], "Hugging Face has no page for it, so nobody asks there"
    assert research.paper_id({"id": "https://openalex.org/W1", "ids": {"arxiv": "https://arxiv.org/abs/math/0211159"}}) == "arxiv:math/0211159"


@pytest.mark.parametrize("page", ["", "<html><body>Reload in a moment</body></html>", PAGE.replace("citation_title", "x"), PAGE.replace("citation_abstract", "x"), PAGE.replace('id" content="1706.03762', 'id" content="1706.03763'), "\x00"])
def test_a_page_without_its_marks_is_an_error(answers, page):
    net = answers({ABS + "1706.03762": page})
    with pytest.raises(CliError, match="does not have the marks") as e:
        papers.Papers().fetch("1706.03762")
    assert e.value.code == "UNSUPPORTED" and len(net.pages) == 1


def test_only_what_the_page_states(answers):
    page = PAGE.replace("citation_date", "x").replace("primary-subject", "x").replace("submission-history", "x").replace("citation_author", "x")
    answers({ABS + "1706.03762": page, "https://huggingface.co/api/papers/1706.03762": httpx.Response(429)})
    rec = valid(papers.Papers().fetch("1706.03762"))
    assert (rec["published_at"] if "published_at" in rec else None, rec["extra"]["version"], rec["extra"]["category"], rec["extra"]["authors"]) == (None, None, None, [])
    assert "429" in rec["extra"]["github_repo_unknown"], "a missing link to the code is not the same as an answer that failed"


def test_semantic_scholar_says_how_long_to_wait_and_openalex_goes_on(answers):
    net = answers({})
    refused, works = (FX / "research/semanticscholar_429.json").read_bytes(), (FX / "research/openalex_search.json").read_bytes()
    net.answer(lambda r: httpx.Response(429, content=refused, headers={"Retry-After": "77"}) if "semanticscholar" in r.url.host else httpx.Response(200, content=works))
    with pytest.raises(CliError, match="Semantic Scholar takes no more requests now") as e:
        research.Research().search("momentum", provider="s2")
    assert (e.value.code, e.value.retry_after_sec) == ("RATE_LIMITED", 77) and "openalex search" in e.value.hint and len(net.pages) == 1, "it is not asked again"
    assert research.Research().search("momentum", limit=2), "the search at OpenAlex goes on"


# --- what a robots.txt leaves open -------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize(("file", "open_", "closed"), [
    ("wikidata.txt", ["/wiki/Special:EntityData/Q80.json", "/wiki/Q80"], ["/w/api.php?action=wbsearchentities&search=x", "/w/index.php?search=x", "/wiki/Special:Search?search=x", "/wiki/Special:EntityData/Q80", "/wiki/Special:EntityPage/Q80"]),
    ("openlibrary.txt", ["/isbn/9780140328721.json", "/books/OL7353617M.json", "/works/OL45804W.json", "/authors/OL34184A.json"], ["/search.json?q=x", "/search/authors.json?q=x", "/api/books?bibkeys=ISBN:9780140328721", "/advancedsearch"]),
])
def test_the_recorded_robots_txt(file, open_, closed):
    rules = robots.read((FX / "robots" / file).read_bytes())
    assert [robots.closed_for(rules, p) for p in open_] == [None] * len(open_)
    assert all(robots.closed_for(rules, p) == "*" for p in closed)


# --- books ----------------------------------------------------------------------------------------------------------------------------------------

OL = "https://openlibrary.org"
DAHL = {"key": "/authors/OL34184A", "name": "Roald Dahl", "remote_ids": {"wikidata": "Q25161"}, "type": {"key": "/type/author"}}
FOX = {f"{OL}/isbn/9780140328721.json": httpx.Response(302, headers={"Location": "/books/OL7353617M.json"}), f"{OL}/books/OL7353617M.json": EDITION, f"{OL}/authors/OL34184A.json": DAHL}


def test_a_book_by_its_isbn(answers):
    net = answers(FOX, "openlibrary.txt")
    rec = valid(books.Books().fetch("ISBN 0-14-032872-6"))
    assert (rec["id"], rec["title"], rec["published_at"], rec["author"]["handle"], rec["segments"]) == ("book:isbn:9780140328721", "Fantastic Mr. Fox", "1988-10-01", "Roald Dahl", [])
    assert rec["extra"]["wikidata"] == {"Roald Dahl": "Q25161"} and rec["extra"]["people"] == [{"role": "author", "name": "Roald Dahl"}] and rec["extra"]["pages"] == 96
    assert "three farms" not in json.dumps(rec), "no text of the book, also not its first sentence"
    assert net.pages == list(FOX), "nothing else is asked, and not the closed search"
    assert [b - a >= 2 for a, b in zip(net.at[1:], net.at[2:])] == [True, True], "each step waits for its turn, a redirect too"


@pytest.mark.parametrize(("to", "why"), [("/search.json?isbn=9780140328721", "robots.txt closes"), ("https://x.com/fox", "site with a warning"), ("http://openlibrary.org/books/OL7353617M.json", "without encryption")])
def test_a_redirect_of_an_isbn_is_asked_the_same_questions(answers, to, why):
    net = answers({f"{OL}/isbn/9780140328721.json": httpx.Response(302, headers={"Location": to})}, "openlibrary.txt")
    with pytest.raises(CliError, match=why) as e:
        books.Books().fetch("9780140328721")
    assert e.value.code == "URL_REFUSED" and net.pages == [f"{OL}/isbn/9780140328721.json"]


def test_authors_that_only_the_work_names_and_a_joined_author(answers):
    edition = {k: v for k, v in EDITION.items() if k != "authors"}
    answers({f"{OL}/books/OL7353617M.json": edition, f"{OL}/works/OL45804W.json": {"key": "/works/OL45804W", "type": {"key": "/type/work"}, "authors": [{"author": {"key": "/authors/OL1A"}, "type": {"key": "/type/author_role"}}, {"author": {"key": "/authors/OL2A"}}, {"author": {"key": "https://x.com/a"}}, None]},
             f"{OL}/authors/OL1A.json": {"key": "/authors/OL1A", "type": {"key": "/type/redirect"}, "location": "/authors/OL34184A"}, f"{OL}/authors/OL34184A.json": DAHL})
    assert valid(books.Books().fetch(f"{OL}/books/OL7353617M/Fantastic_Mr._Fox"))["extra"]["authors"] == ["Roald Dahl"], "one author is gone, one key is no key"


@pytest.mark.parametrize("answer", [{"key": "/books/OL7353617M", "type": {"key": "/type/delete"}}, {"error": "notfound"}, 404])
def test_a_book_that_is_not_there(answers, answer):
    answers({f"{OL}/books/OL7353617M.json": answer})
    with pytest.raises(CliError) as e:
        books.Books().fetch("OL7353617M")
    assert e.value.code == "NOT_FOUND"


def test_a_book_by_its_doi(answers):
    net = answers({"https://api.crossref.org/works/10.1515%2F9781400830213": WORK})
    rec = valid(books.Books().fetch("https://doi.org/10.1515/9781400830213"))
    assert (rec["id"], rec["title"], rec["extra"]["year"], rec["extra"]["isbn"]) == ("book:doi:10.1515/9781400830213", "The Econometrics of Financial Markets", 1997, ["9781400830213"])
    assert rec["extra"]["authors"] == ["John Y. Campbell", "Andrew W. Lo", "A. Craig MacKinlay"] and rec["segments"] == [] and len(net.pages) == 1


def test_what_else_crossref_says_of_a_book(answers):
    work = {**WORK["message"], "DOI": "10.1234/ONE", "subtitle": ["A  second title"], "issued": {"date-parts": [[2008, 2]]}, "editor": [{"name": "The Board"}],
            "author": [{"given": "Ada", "family": "Example", "ORCID": f"https://orcid.org/{ORCID}", "affiliation": [{"name": "Fabrikam"}]}, {}]}
    rec = books.crossref_record(work, None)
    assert rec["extra"]["people"] == [{"role": "author", "name": "Ada Example", "affiliation": "Fabrikam", "registry": {"orcid": f"https://orcid.org/{ORCID}"}}]
    assert (rec["id"], rec["description"], rec["extra"]["year"], rec["extra"]["editors"]) == ("book:doi:10.1234/one", "A second title", 2008, ["The Board"]) and "published_at" not in rec, "a month is no day"
    assert books.crossref_record({**work, "issued": {"date-parts": [[None]]}}, None)["extra"].get("year") is None
    answers({"https://api.crossref.org/works/10.1234%2Fone": {"message": {**work, "type": "journal-article"}}})
    with pytest.raises(CliError, match="is no book at Crossref") as e:
        books.Books().fetch("10.1234/ONE")
    assert "fsh read openalex fetch doi:10.1234/one" in e.value.hint


def test_a_book_by_its_title_is_searched_at_crossref_alone(answers):
    net = answers(FOX)
    known = net.handler
    net.answer(lambda r: httpx.Response(200, content=(FX / "books/crossref_search.json").read_bytes()) if r.url.path == "/works" else known(r))
    found = books.Books().search("The Econometrics of Financial Markets", limit=3, since="1990-01-01", author="Lo")
    assert [(i["id"], i["author_handle"], i["published_at"]) for i in found] == [
        ("book:doi:10.1515/9781400830213", "John Y. Campbell", "1997-12-31"), ("book:doi:10.2307/j.ctt7skm5", "John Y. Campbell", "2012-06-28"), ("book:doi:10.1007/978-94-011-3354-8", "Louis Phlips", "1991")], "an editor where no author is named"
    asked = net.asked[-1].url
    assert (asked.host, asked.params["query.bibliographic"], asked.params["query.author"], asked.params["rows"]) == ("api.crossref.org", "The Econometrics of Financial Markets", "Lo", "3")
    assert asked.params["filter"] == "type:book,type:monograph,type:edited-book,type:reference-book,from-pub-date:1990-01-01" and "mailto" not in asked.params
    assert [i["id"] for i in books.Books().search("isbn 9780140328721")] == ["book:isbn:9780140328721"] and net.asked[-1].url.host == "openlibrary.org", "an ISBN is read at Open Library"


def test_a_book_by_its_author(answers):
    """The answer of Crossref of 2026-12-27 to this very request. Its documentation: a field query stands beside the others, and all of them must hold."""
    net, recorded = answers({}), json.loads((FX / "books/crossref_search_author.json").read_text(encoding="utf-8"))
    net.answer(lambda r: httpx.Response(200, json=recorded))
    found = books.Books().search("The Econometrics of Financial Markets", limit=5, author="Lo")
    assert [(i["title"], i["published_at"][:4]) for i in found] == [("The Econometrics of Financial Markets", "2012"), ("The Econometrics of Financial Markets", "1997"), ("Adaptive Markets", "2017"), ("Adaptive Markets", "2019"), ("Adaptive Markets", "2019")]
    assert all("Lo" in [a["family"] for a in w["author"]] for w in recorded["message"]["items"])
    assert {k: v for k, v in net.asked[-1].url.params.items() if k.startswith("query")} == {"query.bibliographic": "The Econometrics of Financial Markets", "query.author": "Lo"}


@pytest.mark.parametrize("said", ["9780140328722", "0140328725", "isbn:978014032872", "Fantastic Mr. Fox", "https://openlibrary.org/works/OL45804W", "10.12/x"])
def test_what_is_no_book_number_asks_nobody(answers, said):
    net = answers({})
    with pytest.raises(CliError) as e:
        books.Books().fetch(said)
    assert e.value.code == "USAGE" and "ISBN" in e.value.hint and net.urls == []


def test_isbn_with_an_x_and_the_same_book_in_both_lengths():
    assert books.isbn("0-8044-2957-X") == "9780804429573" == books.isbn("978 0 8044 2957 3") and books.isbn("080442957x") and not books.isbn("0-8044-2957-0")


# --- Wikidata ---------------------------------------------------------------------------------------------------------------------------------------

DATA = "https://www.wikidata.org/wiki/Special:EntityData/"


def claim(value, rank="normal", **qualifiers):
    value = {"entity-type": "item", "id": value} if value.startswith("Q") else value
    return {"mainsnak": {"snaktype": "value", "datavalue": {"value": value}}, "type": "statement", "rank": rank, **({"qualifiers": qualifiers} if qualifiers else {})}


def record(name="Ada Example", **claims):
    claims = {"P31": [claim("Q5")], **{p: [claim(v) if isinstance(v, str) else v for v in vs] for p, vs in claims.items()}}
    return {"entities": {"Q1": {"id": "Q1", "type": "item", "labels": {"mul": {"language": "mul", "value": name}}, "claims": claims}}}


def test_a_person_by_their_number(answers):
    net = answers({DATA + "Q80.json": TIM}, "wikidata.txt")
    rec = valid(wikidata.Wikidata().fetch("https://www.wikidata.org/wiki/Q80#sitelinks-wikipedia"))
    theirs = ["https://x.com/timberners_lee", "https://bsky.app/profile/timbl.bsky.social", "https://github.com/timbl", "https://w3c.social/@timbl"]
    assert (rec["title"], rec["url"], rec["segments"]) == ("Tim Berners-Lee", "https://www.wikidata.org/wiki/Q80", [])
    assert rec["extra"]["people"] == [{"role": "mentioned", "name": "Tim Berners-Lee", "registry": {"orcid": "0000-0003-1279-3709"}, "links": theirs}]
    assert rec["links"] == ["https://en.wikipedia.org/wiki/Tim_Berners-Lee"], "the page links to no account: that would tie it to its owner"
    assert net.pages == [DATA + "Q80.json"]


@pytest.mark.parametrize("call", [lambda w: w.search("Ada Example"), lambda w: w.fetch("Ada Example"), lambda w: w.fetch("https://www.wikidata.org/w/index.php?search=Ada")])
def test_a_name_gets_one_sentence_and_no_request(answers, call):
    net = answers({})
    with pytest.raises(CliError, match="search of Wikidata is closed to programs") as e:
        call(wikidata.Wikidata())
    assert "Q42" in e.value.hint and net.urls == []


def test_values_that_are_wrong_ended_or_no_values():
    got = record(P2002=["ada", claim("old", "deprecated"), claim("former", P582=[{}]), "a/../../evil", "x y", {"mainsnak": {"snaktype": "novalue"}}], P4033=["ada@one.example", "ada@one.example/evil", "ada"], P2037=["ada-ex"],
                 P856=["https://ada.example/", "javascript:alert(1)", "https://github.com/ada-ex"], P10283=["A5", "W7", "A6"])["entities"]["Q1"]
    rec = wikidata.build_record(got, None)
    assert rec["extra"]["accounts"] == ["https://x.com/ada", "https://github.com/ada-ex", "https://one.example/@ada"]
    assert rec["links"] == ["https://ada.example/"] and rec["extra"]["websites"] == ["https://ada.example/", "https://github.com/ada-ex"], "an account that is named as the website is still an account"
    assert rec["extra"]["people"][0]["registry"] == {"openalex": ["A5", "A6"]}


@pytest.mark.parametrize(("answer", "code"), [({"entities": {"Q1": {"id": "Q1", "missing": ""}}}, "NOT_FOUND"), ({"entities": {}}, "NOT_FOUND"), (404, "NOT_FOUND"),
                                              ({"entities": {"Q1": {"id": "Q1", "labels": {"en": {"value": "Fabrikam"}}, "claims": {"P31": [claim("Q4830453")]}}}}, "UNSUPPORTED")])
def test_a_number_that_is_nobody(answers, answer, code):
    answers({DATA + "Q1.json": answer})
    with pytest.raises(CliError) as e:
        wikidata.Wikidata().fetch("Q1")
    assert e.value.code == code


def test_the_page_of_a_record_goes_to_its_reader(answers):
    net = answers({})
    for page in ("https://www.wikidata.org/wiki/Q1", "http://wikidata.org/entity/Q1"):
        with pytest.raises(CliError, match="reader of its own") as e:
            web.Web().fetch(page)
        assert e.value.hint == "fsh read wikidata fetch Q1" and net.urls == []


# Anybody can edit Wikidata. PPL-R1: such a record proves nothing about the accounts that it names.

def test_a_wrong_record_makes_no_account_proof_for_later_texts(conn, run_id):
    """Somebody writes the known ORCID iD of Ada into a record and an account, an OpenAlex id, a website and a page of a stranger beside it."""
    persons.upsert(conn, {"id": "ada-example", "canonical_name": "Ada Example", "external_ids": {"orcid": ORCID}}, run_id)
    wrong = record(P496=[ORCID], P2002=["stranger"], P12361=["stranger.example"], P2037=["stranger"], P4033=["stranger@one.example"], P10283=["A666"], P856=["https://stranger.example/", "https://github.com/stranger"])
    rec = wikidata.build_record(wrong["entities"]["Q1"], None)
    content.add_content(conn, json.loads(json.dumps(rec)), run_id)
    assert [tuple(r) for r in conn.execute("SELECT status, person_id, proof FROM mentions")] == [("linked", "ada-example", "same ORCID iD")]
    assert conn.execute("SELECT role FROM person_appearances").fetchall()[0][0] == "mentioned" and conn.execute("SELECT person_id FROM contents").fetchone()[0] is None, "she has not written it"
    # An agent that keeps the page as hers: this takes proof or the owner, and it is given here as if the owner had said yes.
    conn.execute("INSERT INTO person_links (person_id, url, kind, confidence, match_status, evidence) VALUES ('ada-example', ?, 'wiki', 1.0, 'confirmed', 'the owner said so')", (rec["url"],))
    page = {"links": [rec["url"], "https://stranger.example/"]}  # the stranger's profile links back to the record
    later = [("x", "stranger", page), ("bluesky", "stranger.example", page), ("github", "stranger", page), ("mastodon", "stranger@one.example", page)]
    for n, (platform, handle, said) in enumerate(later):
        cid = f"{platform if platform != 'mastodon' else 'web'}:later{n}"
        post = {"id": cid, "platform": cid.split(":")[0], "content_type": "post", "segments": [{"seq": 0, "kind": "post", "text": "Rates rise."}], "fetch_method": "test",
                "extra": {"people": [evidence.mention(role="account", platform=platform, handle=handle, name="Mallory Stranger", **said)]}}
        content.add_content(conn, post, run_id)
    paper = {"id": "paper:openalex:W1", "platform": "paper", "content_type": "paper", "segments": [{"seq": 0, "kind": "paragraph", "text": "Rates fall."}], "fetch_method": "test",
             "extra": {"people": [evidence.mention(role="author", name="Mallory Stranger", registry={"openalex": "A666"})]}}
    content.add_content(conn, paper, run_id)
    assert conn.execute("SELECT COUNT(*) FROM mentions WHERE person_id IS NOT NULL").fetchone()[0] == 1, "PPL-R1: a text of the stranger is linked to Ada"


@pytest.mark.parametrize("both", [[ORCID, OTHER_ORCID], [OTHER_ORCID, ORCID]])
def test_two_orcid_ids_in_one_record_prove_nothing(conn, run_id, both):
    """With one of them hers, the other one would become hers, too, and with it every paper of the stranger."""
    persons.upsert(conn, {"id": "ada-example", "canonical_name": "Ada Example", "external_ids": {"orcid": ORCID}}, run_id)
    content.add_content(conn, wikidata.build_record(record(P496=both)["entities"]["Q1"], None), run_id)
    assert conn.execute("SELECT COUNT(*) FROM mentions WHERE person_id IS NOT NULL").fetchone()[0] == 0
    paper = {"id": "paper:openalex:W1", "platform": "paper", "content_type": "paper", "segments": [{"seq": 0, "kind": "paragraph", "text": "Rates fall."}], "fetch_method": "test",
             "extra": {"people": [evidence.mention(role="author", name="Mallory Stranger", registry={"orcid": OTHER_ORCID})]}}
    content.add_content(conn, paper, run_id)
    assert conn.execute("SELECT COUNT(*) FROM mentions WHERE person_id IS NOT NULL").fetchone()[0] == 0, "PPL-R1"
