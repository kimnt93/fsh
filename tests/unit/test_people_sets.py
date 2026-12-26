"""The three test sets of evals/people keep the form that evals/people/README.md describes. Nothing here looks at the code that matches people."""

from __future__ import annotations

import importlib.util
import json
import random
import re
import unicodedata
from collections import Counter
from pathlib import Path
from types import ModuleType
from typing import Any
from urllib.parse import urlsplit

import pytest

ROOT = Path(__file__).resolve().parents[2]
FOLDER = ROOT / "evals" / "people"
A = json.loads((FOLDER / "set_a.json").read_text(encoding="utf-8"))
PEOPLE = {p["id"]: p for p in A["people"]}
CASES = A["mentions"]
GROUPS = {"exact_name", "known_account", "two_people_one_name", "changed_or_short_name", "same_first_or_last_name", "same_full_name", "same_handle_other_platform", "company_or_channel"}
ROLES = {"account", "author", "host", "guest", "filer", "speaker"}
REGISTRY = {"orcid", "openalex", "cik"}
C = json.loads((FOLDER / "set_c.json").read_text(encoding="utf-8"))
KNOWN = {p["id"]: p for p in C["people"]}
of_both = pytest.mark.parametrize("given", [A, C], ids=["a", "c"])


def strings(o: Any) -> list[str]:
    if isinstance(o, dict):
        return [s for v in o.values() for s in strings(v)]
    return [s for v in o for s in strings(v)] if isinstance(o, list) else [o] if isinstance(o, str) else []


def all_of(key: str, o: Any) -> list[Any]:
    """Every value that stands under `key`, however deep."""
    if isinstance(o, list):
        return [v for i in o for v in all_of(key, i)]
    return [v for k, i in o.items() for v in ([i] if k == key else all_of(key, i))] if isinstance(o, dict) else []


# --- set A, and the form of set C ------------------------------------------------------------------------------------------------

def test_200_mentions_25_in_each_group():
    assert Counter(c["group"] for c in CASES) == dict.fromkeys(GROUPS, 25)
    assert len({c["id"] for c in CASES}) == 200 and len(PEOPLE) == len(A["people"])


def test_each_person_that_a_case_names_exists():
    for c in CASES:
        named = [*([c["person"]] if c["person"] else []), *c["proof"], *([c["misleads"]] if "misleads" in c else [])]
        assert set(named) <= set(PEOPLE), c["id"]
        assert c.get("misleads") != (c["person"] or ""), c["id"]
        assert set(c) <= {"id", "group", "person", "proof", "alone", "misleads", "why", "mention"}, c["id"]


@of_both
def test_mentions_have_the_form_of_contract_c5(given):
    words = {"name", "platform", "account_id", "handle", "affiliation"}
    for c in given["mentions"]:
        m = c["mention"]
        assert {"content_id", "seq", "role"} <= set(m) <= {"content_id", "seq", "role", "registry", "links"} | words, c["id"]
        assert type(m["seq"]) is int and m["seq"] >= 0 and m["role"] in ROLES and m["content_id"], c["id"]
        assert all(isinstance(m[k], str) and m[k].strip() for k in words & set(m)), c["id"]
        assert set(m.get("registry", {"cik": ""})) <= REGISTRY and m.get("registry") != {}, c["id"]
        assert m.get("links") != [] and all(isinstance(u, str) for u in m.get("links", [])), c["id"]
        assert ("platform" in m) == bool({"account_id", "handle"} & set(m)), c["id"]
        assert {"name", "account_id", "handle"} & set(m), c["id"]
    places = [(c["mention"]["content_id"], c["mention"]["seq"]) for c in given["mentions"]]
    assert len(set(places)) == 200


@of_both
def test_people_hold_only_what_the_readme_names(given):
    for p in given["people"]:
        assert {"id", "names", "topics"} <= set(p) <= {"id", "names", "topics", "accounts", "pages", "registry", "employer"}, p["id"]
        assert p["names"] and set(p.get("registry", {})) <= REGISTRY, p["id"]


def orcid_digit(first: str) -> str:
    total = 0
    for d in first.replace("-", ""):
        total = (total + int(d)) * 2
    return "0123456789X"[(12 - total % 11) % 11]


@of_both
def test_no_real_host_account_or_id(given):
    for text in strings(given):
        for url in re.findall(r"\w+://\S+", text):
            assert (urlsplit(url).hostname or "").endswith(".example"), url
        assert not re.search(r"\bwww\.|\b[\w-]+\.(com|org|net|io|edu|gov|social)\b|\S@\S", text), text
    assert all(h.endswith(".example") for h in all_of("handle", given))  # no platform but Bluesky has a dot in a handle, and there it is a host
    assert all(re.match(r"did:example:|ex-|https://feeds\.example/", i) for i in all_of("account_id", given))
    for orcid in all_of("orcid", given):  # a block that ORCID gives to nobody, with a right last digit
        assert re.fullmatch(r"0099-0000-\d{4}-\d{3}[\dX]", orcid) and orcid[-1] == orcid_digit(orcid[:-1]), orcid
    assert all(re.fullmatch(r"A0000\d{6}", i) for i in all_of("openalex", given))
    assert all(re.fullmatch(r"99990\d{5}", i) for i in all_of("cik", given))


def one_account(a: dict[str, str], b: dict[str, str]) -> bool:
    if a["platform"] != b.get("platform"):
        return False
    if "account_id" in a and "account_id" in b:
        return a["account_id"] == b["account_id"]
    return "handle" in a and a["handle"].casefold() == b.get("handle", "").casefold()


def signs(p: dict[str, Any], m: dict[str, Any]) -> tuple[bool, bool]:
    """Proof that the mention is this person, and an ORCID iD or company number that speaks against it, as plan v2 defines them."""
    known, stated = p.get("registry", {}), m.get("registry", {})
    proof = any(known.get(k) == v for k, v in stated.items()) or any(one_account(a, m) for a in p.get("accounts", [])) or any(
        page["url"] in m.get("links", []) and any(one_account(a, m) for a in page.get("accounts", [])) for page in p.get("pages", []))
    return proof, any(k in known and k in stated and known[k] != stated[k] for k in ("orcid", "cik"))


@pytest.mark.parametrize("c", CASES, ids=lambda c: c["id"])
def test_the_labels_say_what_stands_in_the_data(c):
    found = {i: signs(p, c["mention"]) for i, p in PEOPLE.items()}
    proof = [i for i, (yes, _) in found.items() if yes]
    assert c["proof"] == proof
    assert c["alone"] == (len(proof) == 1 and not found[proof[0]][1])
    assert not c["alone"] or proof == [c["person"]]


def test_some_cases_must_go_to_a_review():
    against = [c for c in CASES if c["proof"] and not c["alone"]]
    misled = [c for c in CASES if not c["proof"] and "misleads" in c]
    assert len(against) >= 10 and len(misled) >= 25
    assert all(c["why"] for c in against + misled)


# --- set C ------------------------------------------------------------------------------------------------

SAME, ELSEWHERE = "same_name_same_employer", "same_name_other_employer"


def name_words(name: str) -> set[str]:
    """The words of a name without accents, case and order."""
    plain = "".join(c for c in unicodedata.normalize("NFKD", name) if not unicodedata.combining(c))
    return set(re.findall(r"\w+", plain.casefold()))


def namesakes(name: str) -> list[dict[str, Any]]:
    return [p for p in C["people"] if any(name_words(n) <= name_words(name) for n in p["names"])]


def test_set_c_200_mentions_and_the_numbers_of_each_group():
    assert len({c["id"] for c in C["mentions"]}) == len(C["mentions"]) == 200 and len(KNOWN) == len(C["people"])
    found = {g: [c for c in C["mentions"] if c["group"] == g] for g in {c["group"] for c in C["mentions"]}}
    assert {g: (len(cs), sum(c["person"] is not None for c in cs), sum(c["settled"] for c in cs)) for g, cs in found.items()} == {
        SAME: (80, 40, 50), ELSEWHERE: (40, 20, 28), "short_or_changed_name": (30, 24, 20), "relative_or_colleague": (25, 6, 22), "company_or_channel": (25, 10, 21)}
    assert Counter(c["person"] is not None for c in found[SAME] if not c["settled"]) == {True: 15, False: 15}


def test_set_c_each_true_person_exists():
    for c in C["mentions"]:
        needed = {"id", "group", "person", "settled", "why", "mention"}
        assert needed <= set(c) <= needed | {"misleads"} and type(c["settled"]) is bool and c["why"].strip(), c["id"]
        assert c["person"] is None or (c["person"] in KNOWN and "misleads" not in c), c["id"]
        assert "misleads" not in c or c["misleads"] in KNOWN, c["id"]


@pytest.mark.parametrize("c", C["mentions"], ids=lambda c: c["id"])
def test_set_c_has_no_proof_and_no_label_against_its_data(c):
    m = c["mention"]
    for i, p in KNOWN.items():
        proof, against = signs(p, m)
        assert not proof, i
        assert not against or c["person"] != i, i
        if any(one_account(a, m) for page in p.get("pages", []) for a in page.get("accounts", [])):
            assert c["settled"] and c["person"] == i  # the person's own page names the account
    if not c["settled"]:
        assert not {"orcid", "cik"} & set(m.get("registry", {}))


def test_set_c_names_and_employers_are_those_of_the_group():
    for c in C["mentions"]:
        same, employer = namesakes(c["mention"].get("name", "")), c["mention"].get("affiliation", "")
        if c["group"] in (SAME, ELSEWHERE):
            at = [p["id"] for p in same if p["employer"] in employer]
            assert same and employer and (c["person"] or c["misleads"]) in {p["id"] for p in same}, c["id"]
            assert (c["person"] or c["misleads"]) in at if c["group"] == SAME else not any(employer.startswith(p["employer"]) for p in same), c["id"]


def test_set_c_takes_nobody_from_set_a():
    names = [{frozenset(name_words(n)) for n in [n for p in given["people"] for n in p["names"]] + [c["mention"].get("name", "") for c in given["mentions"]]} for given in (A, C)]
    assert names[0] & names[1] == {frozenset()}  # the mentions without a name
    for key in ("id", "employer", "handle", "account_id", "url", "content_id", *REGISTRY):
        assert not set(all_of(key, A)) & set(all_of(key, C)), key


def test_set_c_a_content_id_does_not_tell_the_place_in_the_file():
    """A review sees the content id, and the file stands in the order of the groups."""
    numbers = [int(c["mention"]["content_id"].rpartition("c")[2]) for c in C["mentions"]]
    assert 80 < sum(a < b for a, b in zip(numbers, numbers[1:])) < 120


# --- set B ------------------------------------------------------------------------------------------------

def test_set_b_holds_500_ids_and_places_and_nothing_else():
    text = (FOLDER / "set_b_ids.json").read_text(encoding="utf-8")
    entries = json.loads(text)["entries"]
    assert len({(e["work"], e["place"]) for e in entries}) == len(entries) == 500
    entry = r'\{"work": "W[1-9]\d*", "place": \d{1,2}\}'
    assert re.fullmatch(rf'\{{"entries": \[\n{entry}(,\n{entry})*\n\]\}}\n', text)


@pytest.fixture
def script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("choose_set_b", FOLDER / "choose_set_b.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def work(number: int, *authors: tuple[str, int | None]) -> dict[str, Any]:
    return {"id": f"https://openalex.org/W{number}", "authorships": [
        {"raw_author_name": name, "raw_orcid": n and f"https://orcid.org/0099-0000-0000-{n:04}", "author": {"id": f"https://openalex.org/A{n}"}} for name, n in authors]}


def test_an_entry_needs_an_id_of_the_publisher_that_is_no_mistake(script):
    works = [work(1, ("Ada Example", None), ("Bo Example", 2)), work(2, ("Cy Example", 3), ("Di Example", 3)), work(3, ("Example", 4)), work(1, ("Ada Example", None), ("Bo Example", 2))]
    assert [(e.work, e.place) for e in script.entries(works)] == [("W1", 1)]


def test_names_are_the_same_without_accents_case_and_order(script):
    assert script.plain("Example, Zoë") == script.plain("ZOE EXAMPLE") != script.plain("Zoe B. Example")


def network(requests: list[dict[str, Any]]):
    """OpenAlex with 4 authors a work: everybody writes several works, and every third name belongs to two people."""
    def get_json(source: str, url: str, *, params: dict[str, Any], retries: int) -> dict[str, Any]:
        assert (source, url, retries) == ("openalex", "https://api.openalex.org/works", 0)
        requests.append(params)
        k = len(requests) * 100
        people = [(k + i * 7 + j * 13) % 3000 for i in range(100) for j in range(4)]
        return {"results": [work(k + i, *((f"Example N{p % 2000}", p + 1) for p in people[i * 4:i * 4 + 4])) for i in range(100)]}
    return get_json


def test_the_script_asks_little_and_writes_and_prints_no_person(script, monkeypatch, tmp_path):
    requests: list[dict[str, Any]] = []
    monkeypatch.setattr(script.http, "get_json", network(requests))
    monkeypatch.setattr(script, "FILE", tmp_path / "b.json")
    answer = script.cmd_choose().data
    n = answer["chosen"]
    assert n["entries"] == 500 and n["authors_in_two_or_more"] >= 100 and n["entries_that_share_their_name"] >= 50
    assert answer["requests"] == len(requests) + 1 <= 300
    assert {k for r in requests for k in r} == {"select", "per-page", "filter", "sort", "sample", "seed", "page"}
    assert all(re.fullmatch(r"primary_topic\.field\.id:20,publication_year:\d{4}", r["filter"]) for r in requests)
    for text in (json.dumps(answer), script.FILE.read_text()):
        assert not re.search(r"Example N|0099|orcid\.org", text)


def test_the_script_stops_at_300_requests(script, monkeypatch):
    requests: list[dict[str, Any]] = []
    monkeypatch.setattr(script.http, "get_json", network(requests))
    client = script.Client()
    with pytest.raises(script.CliError):
        for _ in range(400):
            client.works(filter="")
    assert len(requests) + 1 == 300


def test_too_few_namesakes_write_nothing(script, monkeypatch, tmp_path):
    monkeypatch.setattr(script.http, "get_json", lambda *a, **k: {"results": [work(1, ("Ada Example", 1))]})
    monkeypatch.setattr(script, "FILE", tmp_path / "b.json")
    with pytest.raises(script.CliError):
        script.cmd_choose()
    assert not script.FILE.exists()


def test_the_choice_depends_only_on_the_pool_and_the_seed(script):
    pool = script.entries([work(i, *((f"Example N{(i + j) % 900}", (i * 3 + j) % 1300 + 1) for j in range(4))) for i in range(1, 700)])
    assert script.choose(pool, random.Random(1)) == script.choose(pool[::-1], random.Random(1))


def test_nothing_runs_the_script_by_itself():
    for path in [ROOT / "Makefile", *(ROOT / ".github").rglob("*.yml"), *(ROOT / "fsh").rglob("*.py")]:
        assert "choose_set_b" not in path.read_text(encoding="utf-8"), path
