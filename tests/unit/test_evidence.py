"""Who is meant, without a database: PPL-R1 of `logic.json` on `evidence.judge`, and the forms in which names, ids and addresses are compared.
Every person, id and address here is invented. The rules on the real tables are tested in `tests/integration/test_people_rules.py`."""

from __future__ import annotations

import random

import pytest
from hypothesis import strategies as st

from fsh.core import evidence
from fsh.core.evidence import Account, compare_names, judge, mention, person
from logic.every import every


def check_digit(first: str) -> str:
    """The ORCID iD with these 15 digits (ISO 7064, 11-2), written from the standard."""
    rest = sum(int(d) * pow(2, 15 - i, 11) for i, d in enumerate(first)) % 11
    last = "0123456789X"[(1 - rest) % 11]
    return "-".join((first + last)[i:i + 4] for i in (0, 4, 8, 12))


ORCIDS = [check_digit(f"00990000000{n:04d}") for n in (1, 3, 8)]

# --- PPL-R1: proof for exactly one person, and nothing against it ------------------------------------------------------------------

NAMES = ["Ada Example", "Ben Sample", "Ada B. Example", "Cleo Invented"]
FIRMS = ["Fabrikam", "Contoso Research"]
PAGES = ["https://ada.example/", "https://ben.example/about"]
SOME = lambda values, most=1: st.lists(st.sampled_from(values), max_size=most, unique=True)
ACCOUNT = st.builds(lambda p, i, h: {k: v for k, v in (("platform", p), ("account_id", i), ("handle", h)) if v}, st.sampled_from(["x", "bluesky"]), st.sampled_from(["", "1", "2", "3"]), st.sampled_from(["", "ada", "ben"]))
IDS = st.fixed_dictionaries({}, optional={"orcid": st.sampled_from(ORCIDS), "openalex": st.sampled_from(["A1", "A2"]), "cik": st.sampled_from(["11", "22"])})
PERSON = st.fixed_dictionaries({"names": SOME(NAMES, 2), "employer": SOME(FIRMS), "accounts": st.lists(ACCOUNT, max_size=2), "registry": IDS,
                                "pages": st.lists(st.fixed_dictionaries({"url": st.sampled_from(PAGES), "accounts": st.lists(ACCOUNT, max_size=1)}), max_size=1)})
MENTION = st.builds(lambda name, firm, own, ids, links: mention(role="author", name=name, affiliation=firm, registry=ids, links=links, **own),
                    st.none() | st.sampled_from(NAMES), st.none() | st.sampled_from(FIRMS), st.just({}) | ACCOUNT, IDS, SOME(PAGES))
WORLD = st.tuples(MENTION, st.lists(PERSON, max_size=3), st.frozensets(st.integers(0, 2), max_size=1))


def same(a: dict, b: dict) -> bool:
    """The same account as the issue says it: by its id, or by its handle where there is no id."""
    if a.get("platform") != b.get("platform"):
        return False
    return a["account_id"] == b["account_id"] if a.get("account_id") and b.get("account_id") else bool(a.get("handle")) and a.get("handle") == b.get("handle")


def proof(m: dict, p: dict) -> bool:
    known = [a for a in p["accounts"] if a.get("account_id") or not any(b.get("account_id") and b["platform"] == a["platform"] and b.get("handle") == a.get("handle") for b in p["accounts"])]
    return bool(m.get("platform") and any(same(m, a) for a in known) or any(m.get("registry", {}).get(k) == v for k, v in p["registry"].items() if k != "openalex")
                or m.get("platform") and any(x["url"] in m.get("links", []) and any(same(m, a) for a in x["accounts"]) for x in p["pages"]))


def contradicts(m: dict, p: dict) -> bool:
    return any(k in p["registry"] and k in m.get("registry", {}) and p["registry"][k] != m["registry"][k] for k in ("orcid", "cik"))


def openalex_names_others(m: dict, p: dict, people: list[dict], refused: frozenset[int]) -> bool:
    theirs = [x["registry"].get("openalex") == m.get("registry", {}).get("openalex", "none") for x in people]
    return not p["registry"].get("openalex") == m.get("registry", {}).get("openalex", "none") and any(t for i, t in enumerate(theirs) if i not in refused)


ALLOWED = ({"role": "author", "name": "A. Example", "registry": {"orcid": ORCIDS[0]}}, [{"names": ["Ada Example"], "employer": [], "accounts": [], "registry": {"orcid": ORCIDS[0]}, "pages": []}], frozenset())
REFUSED = ({"role": "account", "name": "Ada Example", "affiliation": "Fabrikam", "platform": "x", "handle": "ada", "links": [PAGES[0]]},
           [{"names": ["Ada Example"], "employer": ["Fabrikam"], "accounts": [], "registry": {}, "pages": [{"url": PAGES[0], "accounts": []}]}], frozenset())


@every(WORLD, ALLOWED, REFUSED)
def test_ppl_r1_linked_by_itself_only_with_proof_for_one_person(m, people, refused):
    ids = [f"p{i}" for i in range(len(people))]
    v = judge(m, [person({"id": i, **p}) for i, p in zip(ids, people)], refused={f"p{i}" for i in refused})
    proven = [i for i, p in zip(ids, people) if proof(m, p)]
    clear = len(proven) == 1 and not contradicts(m, people[int(proven[0][1:])]) and not openalex_names_others(m, people[int(proven[0][1:])], people, refused) and int(proven[0][1:]) not in refused
    want = "linked" if clear else "review" if proven else None
    assert v.status == want if want else v.status in ("review", "new"), f"PPL-R1: {v.status} with proof for {proven}, refused {sorted(refused)}: {m}"
    assert v.person == (proven[0] if clear else None), f"PPL-R1: linked to {v.person}, proof stands for {proven}"
    assert v.status == "linked" or {c.id for c in v.candidates} >= set(proven), "PPL-R1: whoever has proof is shown to the reviewer"


AUTHORS = st.tuples(st.lists(PERSON, min_size=2, max_size=2))
NAMED_BY_BOTH = [{"names": ["Ada Example"], "employer": [], "accounts": [], "registry": {"orcid": ORCIDS[0]}, "pages": []}, {"names": ["Ben Sample"], "employer": [], "accounts": [], "registry": {"openalex": "A1"}, "pages": []}]


@every(AUTHORS, (NAMED_BY_BOTH,))
def test_ppl_r1_an_openalex_id_proves_nothing_and_contradicts_a_proof_for_somebody_else(people):
    """PPL-R1 asks for "no contradiction". An id that is right in 96 % is no proof; but where the proof names one person and the id only another one, one of the two is wrong."""
    first, second = ({**p, "registry": {k: v for k, v in p["registry"].items() if k == "cik"}} for p in people[:2])
    first["registry"]["orcid"], second["registry"]["openalex"] = ORCIDS[0], "A1"
    known = [person({"id": "first", **first}), person({"id": "second", **second})]
    by_both = judge(mention(role="author", registry={"orcid": ORCIDS[0], "openalex": "A1"}), known)
    assert by_both.status == "review" and {c.id for c in by_both.candidates} == {"first", "second"}, f"PPL-R1: the ids name two people: {by_both}"
    assert by_both.candidates[0].against == ("the OpenAlex author id is that of second",), f"PPL-R1: {by_both}"
    by_id = judge(mention(role="author", registry={"openalex": "A1"}), known)
    assert (by_id.status, by_id.candidates[0].points, by_id.candidates[0].proof) == ("review", 40, ()), f"PPL-R1: linked by an OpenAlex id: {by_id}"
    assert judge(mention(role="author", registry={"orcid": ORCIDS[0], "openalex": "A1"}), known, refused=["second"]).person == "first", "PPL-R1: somebody has decided that it is not the other one"
    first["registry"]["openalex"] = "A1"  # one id for both of them: the proof stands
    assert judge(mention(role="author", registry={"orcid": ORCIDS[0], "openalex": "A1"}), [person({"id": "first", **first}), known[1]]).person == "first", "PPL-R1: the proof is for one person"


def test_a_decision_about_a_paper_does_not_reach_the_next_one_by_an_openalex_id():
    one, other = (mention(role="author", name="Ada Example", registry={"openalex": i}) for i in ("A1", "A2"))
    assert evidence.same_subject(one, "paper:1", one, "paper:1") and not evidence.same_subject(one, "paper:1", one, "paper:2")
    assert not evidence.same_subject(one, "paper:1", other, "paper:1")  # two authors with one name
    assert evidence.same_subject(one, "paper:1", mention(role="author", name="Ada Example"), "paper:1")
    nameless = mention(role="author", registry={"openalex": "A1"})
    assert evidence.same_subject(nameless, "paper:1", nameless, "paper:1") and not evidence.same_subject(nameless, None, nameless, None)


def test_ppl_r1_the_same_orcid_links():
    m, people, _ = ALLOWED
    v = judge(m, [person({"id": "ada", **people[0]})])
    assert (v.status, v.person, v.candidates[0].proof) == ("linked", "ada", ("same ORCID iD",)), f"PPL-R1: {v}"


def test_ppl_r1_name_employer_and_a_link_to_the_site_go_to_review():
    m, people, _ = REFUSED
    v = judge(m, [person({"id": "ada", **people[0]})])
    assert (v.status, v.person, v.candidates[0].points) == ("review", None, 55), f"PPL-R1: {v}"


def test_every_hint_together_is_still_no_proof():
    p = person({"id": "ada", "names": ["Ada Example"], "employer": "Fabrikam", "topics": ["credit"], "beside": ["with ben sample"],
                "pages": [{"url": "https://ada.example", "accounts": []}, {"url": "https://ada.example/links", "accounts": [{"platform": "x", "handle": "ada"}]}]})
    v = judge(mention(role="account", name="Ada Example", affiliation="Fabrikam", platform="x", handle="@Ada", links=["http://www.ada.example/"]), [p], beside=["with ben sample"], topics=["Credit"])
    assert v.status == "review" and dict(v.candidates[0].hints) == {"page links to the account": 40, "account links to the page": 20, "equal full name": 20, "same employer": 15, "same co-author or show": 10, "same topics": 5}
    assert v.candidates[0].points == 110


# --- what makes a question --------------------------------------------------------------------------------------------------------

ADA = {"id": "ada", "names": ["Ada Example"], "employer": "Fabrikam", "topics": ["credit"], "beside": ["with ben sample"]}


@pytest.mark.parametrize("given, around, status", [
    ({"name": "Ada Example"}, {}, "review"), ({"name": "A. Example"}, {}, "review"), ({"name": "Cleo Invented"}, {}, "new"),
    ({"name": "Cleo Invented"}, {"topics": ["credit"]}, "new"),  # 5 points: a topic alone points to nobody
    ({"name": "Cleo Invented", "affiliation": "Fabrikam"}, {}, "review"),  # 15: a colleague, or she under another name
    ({"name": "Cleo Invented"}, {"beside": ["with ben sample"]}, "review"),  # 10: the same co-author
    ({"name": "Ada Newname", "affiliation": "Contoso"}, {"topics": ["credit"]}, "new"),  # one first name in common is no hint
    ({"name": "Cleo Invented", "affiliation": "Fabrikam"}, {"beside": ["with ben sample", "with ada example"]}, "new"),  # she is named beside: another person
    ({"name": "Fabrikam Capital"}, {}, "review"), ({"platform": "x", "handle": "somebody"}, {}, "review"), ({"role": "account", "name": "quietly"}, {}, "review")])
def test_what_is_new_and_what_somebody_looks_at(given, around, status):
    assert judge(mention(**{"role": "author", **given}), [person(ADA)], **around).status == status


def test_one_who_was_refused_comes_back_only_to_show_a_new_proof():
    p, m = person({**ADA, "registry": {"orcid": ORCIDS[0]}}), mention(role="author", name="Ada Example")
    assert judge(m, [p], refused=["ada"]) == ("new", None, (), None)
    v = judge({**m, "registry": {"orcid": ORCIDS[0]}}, [p], refused=["ada"])
    assert v.status == "review" and v.candidates[0].against == ("decided before: not the same person",)


def test_two_ids_that_contradict_each_other():
    p = person({**ADA, "registry": {"orcid": ORCIDS[0], "openalex": "A1"}})
    v = judge(mention(role="author", name="Ada Example", registry={"orcid": ORCIDS[1], "openalex": "A1"}), [p])
    assert v.status == "review" and v.candidates[0].against == ("another ORCID iD",) and v.candidates[0].proof == () and dict(v.candidates[0].hints)["same OpenAlex author id"] == 40
    # OpenAlex gives one person several ids: another one says nothing.
    assert judge(mention(role="author", name="Ada Example", registry={"orcid": ORCIDS[0], "openalex": "A7"}), [p]).status == "linked"


def test_the_best_hints_stand_first_and_the_order_of_the_people_does_not_matter():
    people = [person({"id": f"p{i}", "names": ["Ada Example"], "employer": "Fabrikam" if i == 4 else ""}) for i in range(14)]
    m = mention(role="author", name="Ada Example", affiliation="Fabrikam Inc.")
    first = judge(m, people)
    random.Random(1).shuffle(people)
    assert judge(m, people) == first and len(first.candidates) == evidence.MOST_CANDIDATES and [c.id for c in first.candidates[:2]] == ["p4", "p0"]


# --- names ------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("a, b, want", [
    ("Ada Example", "EXAMPLE, Ada", "equal"), ("Ada Example", "Prof. Dr. Ada Example, CFA", "equal"), ("José Exámple", "Jose Example", "equal"), ("Łukasz Invented", "Lukasz Invented", "equal"),
    ("Jean-Luc Sample", "Jean Luc Sample", "equal"), ("Sinead O'Sample", "Sinead O’Sample", "equal"), ("王小明", "王小明", "equal"), ("Ada Example Ph.D.", "ada example", "equal"),
    ("Ted Sample", "Theodore Sample", "similar"), ("Bob Sample", "Robert Sample", "similar"), ("A. Example", "Ada Example", "similar"), ("Ada B. Example", "Ada Example", "similar"),
    ("Jürgen Sämple", "Juergen Saemple", "similar"), ("Ada Example", "Ada Example Invented", "similar"),
    ("Ada Example", "Ben Example", None), ("Ada", "Ada Example", None), ("A. E.", "Ada Example", None), ("Alexander Sample", "Alexandra Sample", None), ("John Sample", "Jane Sample", None),
    ("Ada Example", "", None), ("", "", None), ("が あ", "か あ", None)])
def test_names_without_accents_titles_and_word_order(a, b, want):
    assert compare_names(a, b) == compare_names(b, a) == want


LETTERS = st.text(alphabet="abcdéüøłß .-'王か゛Dr", max_size=14)


@every(st.tuples(LETTERS, LETTERS))
def test_names_are_compared_the_same_way_round(a, b):
    assert compare_names(a, b) == compare_names(b, a)
    assert compare_names(a, a) == ("equal" if evidence.words(a) else None)
    if compare_names(a, b) == "equal":
        assert evidence.name_key(a) == evidence.name_key(b)


def test_the_list_of_short_forms():
    assert evidence.short_of("ted", "theodore") and evidence.short_of("theodore", "ted") and evidence.short_of("bill", "will") and not evidence.short_of("john", "james")
    assert "ted" in evidence.short_or_long("theodore") and "theodore" in evidence.short_or_long("ted")
    assert all(short not in long and long for short, long in evidence.SHORT_FORMS.items())


@pytest.mark.parametrize("a, b, want", [("Fabrikam", "Fabrikam, Inc.", True), ("University of Contoso", "Department of Economics, University of Contoso, Contoso", True), ("Contoso; Fabrikam Ltd", "Fabrikam", True),
                                        ("Fabrikam", "Fabrikam Capital", False), ("Inc.", "Ltd", False), ("", "", False)])
def test_the_same_employer(a, b, want):
    assert evidence.same_employer(a, b) is evidence.same_employer(b, a) is want


# --- ids --------------------------------------------------------------------------------------------------------------------------

@every(st.tuples(st.text(alphabet="0123456789", min_size=15, max_size=15), st.integers(0, 15), st.integers(1, 9)))
def test_an_orcid_with_one_wrong_digit_is_none(first, at, more):
    good = check_digit(first)
    assert evidence.orcid(good) == evidence.orcid(f"https://orcid.org/{good}/") == evidence.orcid(good.replace("-", "").lower()) == good
    digits = good.replace("-", "")
    old = "0123456789X".index(digits[at])
    wrong = digits[:at] + "0123456789X"[(old + more) % (11 if at == 15 else 10)] + digits[at + 1:]
    assert wrong == digits or evidence.orcid(wrong) is None


@pytest.mark.parametrize("read, value, want", [
    (evidence.openalex, "https://openalex.org/A5000000001", "A5000000001"), (evidence.openalex, "https://api.openalex.org/authors/a12", "A12"), (evidence.openalex, "W12", None), (evidence.openalex, "", None), (evidence.openalex, None, None),
    (evidence.cik, "0000000099", "99"), (evidence.cik, 99, "99"), (evidence.cik, "CIK 0000099", "99"), (evidence.cik, "0000", None), (evidence.cik, "12-3", None), (evidence.orcid, "10099-0000-0000-0011", None), (evidence.orcid, None, None)])
def test_registry_ids_in_one_form(read, value, want):
    assert read(value) == want


def test_a_wrong_orcid_proves_nothing():
    p, bad = person({"id": "ada", "registry": {"orcid": "0099-0000-0000-0012"}}), mention(role="author", name="Cleo Invented", registry={"orcid": "0099-0000-0000-0012"})
    assert judge(bad, [p]).status == "new"


# --- accounts and addresses -------------------------------------------------------------------------------------------------------

def test_the_same_account():
    a = lambda **k: evidence.account(k)
    assert evidence.same_account(a(platform="twitter", handle="@Ada"), a(platform="x", handle="ada"))
    assert evidence.same_account(a(platform="x", account_id="1", handle="old"), a(platform="x", account_id=1, handle="new"))
    assert not evidence.same_account(a(platform="x", account_id="1", handle="ada"), a(platform="x", account_id="2", handle="ada"))  # the handle has changed hands
    assert not evidence.same_account(a(platform="x", handle="ada"), a(platform="bluesky", handle="ada"))
    assert evidence.account({"handle": "ada"}) is evidence.account({"platform": "x"}) is None and not evidence.same_account(None, None)


def test_an_old_handle_of_an_account_with_a_known_id_does_not_speak_against_the_id():
    p = person({"id": "ada", "accounts": [{"platform": "x", "handle": "ada"}, {"platform": "x", "account_id": "1", "handle": "ada"}]})
    assert judge(mention(role="account", platform="x", account_id="2", handle="ada", name="Cleo Invented"), [p]).status == "new"


@pytest.mark.parametrize("url, want", [
    ("https://x.com/Ada/", Account("x", handle="ada")), ("http://www.twitter.com/ada?s=20", Account("x", handle="ada")), ("https://x.com/ada/status/1", None), ("https://x.com/search", None),
    ("https://bsky.app/profile/ada.example", Account("bluesky", handle="ada.example")), ("https://bsky.app/profile/did:plc:abc", Account("bluesky", "did:plc:abc")), ("https://github.com/ada", Account("github", handle="ada")),
    ("https://github.com/ada/tools", None), ("https://www.youtube.com/@ada", Account("youtube", handle="ada")), ("https://www.youtube.com/watch?v=abc123def45", None), ("https://ada.substack.com/", Account("substack", handle="ada")),
    ("https://ada.substack.com/p/one", None), ("https://news.ycombinator.com/user?id=ada", Account("hackernews", handle="ada")), ("https://news.ycombinator.com/item?id=1", None), ("https://x.com.example/ada", None),
    ("https://ada.example/x.com/ada", None), ("https://www.linkedin.com/in/ada/", Account("linkedin", handle="ada")), ("", None)])
def test_the_account_in_an_address(url, want):
    assert evidence.account_in(url) == want


def test_two_addresses_of_one_page():
    same_page = ["https://ada.example/about", "http://www.ada.example/about/", "https://ADA.example:443/about#top", "ada.example/about?utm_source=x&ref=y"]
    assert len({evidence.page_key(u) for u in same_page}) == 1
    others = ["https://ada.example/About", "https://ada.example/", "https://blog.ada.example/about", "https://ada.example:8080/about", "https://ada.example/about?id=2", "https://ada.example.org/about"]
    assert len({evidence.page_key(u) for u in [same_page[0], *others]}) == 7


def test_a_page_proves_only_when_both_link_to_each_other():
    page = {"url": "https://ada.example", "accounts": [{"platform": "x", "handle": "ada"}]}
    m = {"role": "account", "platform": "x", "handle": "ada", "name": "ada e"}
    status = lambda links, accounts: judge(mention(**m, links=links), [person({"id": "ada", "names": ["Ada Example"], "pages": [{**page, "accounts": accounts}]})]).status
    assert status(["https://www.ada.example/"], page["accounts"]) == "linked"
    assert status(["https://www.ada.example/"], []) == status([], page["accounts"]) == status(["https://ada.example/other"], page["accounts"]) == "review"


# --- a mention, and who is the same subject -----------------------------------------------------------------------------------------

def test_a_mention_leaves_out_what_is_not_stated():
    assert mention(role="author", name="", seq=0, handle=None, registry={"orcid": None}, links=[]) == {"seq": 0, "role": "author"}
    with pytest.raises(TypeError):
        mention(role="author", age=7)
    assert evidence.authors([None, " ", " Ada Example "]) == {"people": [{"role": "author", "name": "Ada Example"}]} and evidence.authors([]) == {}


def test_the_accounts_of_a_thread_once_each():
    seg = lambda seq, handle, native=None: {"seq": seq, "author": {"handle": handle, "platform_user_id": native}}
    segments = [seg(0, "ada", "1"), seg(1, "ben"), seg(2, "ada_new", "1"), seg(3, "Ben"), {"seq": 4}, seg(5, None)]
    assert [(m["seq"], m.get("account_id"), m["handle"]) for m in evidence.posters("x", segments)["people"]] == [(0, "1", "ada"), (1, None, "ben")]
    assert evidence.posters("forum", segments, names_only=True)["people"] == [{"seq": 0, "role": "account", "name": "ada", "platform": "forum", "account_id": "1"}]


def test_a_decision_is_about_an_account_or_an_id_else_about_a_name_in_its_source():
    ada, there = {"name": "Ada Example"}, "podcast:show:one"
    same_ = evidence.same_subject
    assert same_(ada, there, {"name": "Example, Ada"}, there) and not same_(ada, there, ada, "podcast:show:two") and not same_(ada, None, ada, None)
    x1, x2 = {**ada, "platform": "x", "account_id": "1"}, {**ada, "platform": "x", "account_id": "2"}
    assert same_(x1, there, x1, "elsewhere") and not same_(x1, there, x2, there) and same_(x1, there, ada, there)
    assert same_({"registry": {"orcid": ORCIDS[0]}}, None, {"registry": {"orcid": f"https://orcid.org/{ORCIDS[0]}"}, "name": "A"}, there)
    assert set(evidence.keys(x1, there)) == {"id x 1", "name ada example in podcast:show:one"}


# --- who is tied to a mention, for the answer of an agent ------------------------------------------------------------------

HANDLES, SITES = ("ada", "ada_two"), ("https://ada.example", "https://two.example")
KNOWN = st.fixed_dictionaries({}, optional={"name": st.sampled_from(["Ada Example", "Ben Sample"]), "handle": st.sampled_from(HANDLES), "openalex": st.sampled_from(["A1", "A2"]), "orcid": st.sampled_from(["0099-0000-0000-0011", "0099-0000-0000-0038"]),
                                            "page": st.tuples(st.sampled_from(SITES), st.sampled_from([None, *HANDLES])), "employer": st.just("Fabrikam"), "topics": st.just(["credit"])})
STATED = st.fixed_dictionaries({}, optional={"name": st.sampled_from(["Ada Example", "A. Example"]), "handle": st.sampled_from(HANDLES), "openalex": st.sampled_from(["A1", "A2"]), "orcid": st.sampled_from(["0099-0000-0000-0011", "0099-0000-0000-0038"]),
                                             "link": st.sampled_from(SITES), "employer": st.just("Fabrikam")})


def test_ppl_r6_a_name_an_employer_or_a_field_ties_nobody_and_an_account_an_id_or_a_page_does():
    def ties(said: dict, known: list[dict], refused: set[int]) -> None:
        m = mention(name=said.get("name"), platform="x" if "handle" in said else None, handle=said.get("handle"), registry={k: said.get(k) for k in ("openalex", "orcid")}, links=[said["link"]] if "link" in said else [], affiliation=said.get("employer"))
        people = [person({"id": f"p{i}", "names": [k["name"]] if "name" in k else [], "accounts": [{"platform": "x", "handle": k["handle"]}] if "handle" in k else [], "registry": {r: k.get(r) for r in ("openalex", "orcid")}, "employer": k.get("employer") or [],
                          "topics": k.get("topics", []), "pages": [{"url": k["page"][0], "accounts": [{"platform": "x", "handle": k["page"][1]}] if k["page"][1] else []}] if "page" in k else []}) for i, k in enumerate(known)]
        want = [f"p{i}" for i, k in enumerate(known) if i not in refused and (any(f in said and said[f] == k.get(f) for f in ("handle", "openalex", "orcid")) or "page" in k and (said.get("link") == k["page"][0] or "handle" in said and said["handle"] == k["page"][1]))]
        assert evidence.tied(m, people, {f"p{i}" for i in refused}) == want, f"PPL-R6: {said} and {known}, refused {refused}"

    fixed = [({"name": "Ada Example", "employer": "Fabrikam"}, [{"name": "Ada Example", "employer": "Fabrikam", "topics": ["credit"]}], set()), ({"handle": "ada", "link": SITES[0]}, [{"page": (SITES[0], None)}], set()),
             ({"openalex": "A1"}, [{"openalex": "A1"}], {0})]
    every(st.tuples(STATED, st.lists(KNOWN, max_size=4), st.sets(st.integers(0, 3))), *fixed)(ties)()


def test_ppl_r6_only_new_takes_effect_without_the_owner():
    assert evidence.ALONE == ("new",) and set(evidence.GROUNDS) == {"same", "new", "not-same", "no-person"}
