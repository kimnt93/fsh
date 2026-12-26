"""How `fsh eval prepare|score people` counts, on invented records. The real records of set B are on no other computer than the one that fetched them:
no test reads or fetches them."""

from __future__ import annotations

import json
import stat
from pathlib import Path
from typing import Any

import pytest

from fsh.core import config, eval_cli, evidence, http
from fsh.core.eval_cli import Case, cases_b, measure, questions, read_review
from fsh.core.output import CliError

ORCIDS = ["0099-0000-0000-0011", "0099-0000-0000-0038", "0099-0000-0000-0089"]


def author(name: str, orcid: str | None, openalex: str | None, firm: str = "Fabrikam", **more: Any) -> dict[str, Any]:
    who = {"id": openalex and f"https://openalex.org/{openalex}", "display_name": f"{name} of OpenAlex", "orcid": orcid and f"https://orcid.org/{orcid}", "observed_orcids": [f"https://orcid.org/{orcid}"], **more}
    return {"author": who, "raw_author_name": name, "raw_orcid": orcid and f"https://orcid.org/{orcid}", "institutions": [{"display_name": firm}], "countries": ["XX"], "author_position": "first"}


WORKS: dict[str, Any] = {
    "W1": {"id": "https://openalex.org/W1", "authorships": [author("Ada Example", ORCIDS[0], "A1"), author("Ben Sample", ORCIDS[1], "A2")], "topics": [{"display_name": "Credit Risk"}]},
    "W2": {"id": "https://openalex.org/W2", "authorships": [author("A. Example", ORCIDS[0], "A1"), author("Cleo Invented", ORCIDS[2], "A3")], "topics": []},
    "W3": {"id": "https://openalex.org/W3", "authorships": [author("Ben Sample", ORCIDS[1], "A7"), author("Dan Nobody", None, "A4")], "topics": []},
    "W4": None}
ENTRIES = [("W1", 0), ("W1", 1), ("W2", 0), ("W3", 0), ("W3", 1), ("W4", 0), ("W2", 5)]


@pytest.fixture
def small(tmp_path, monkeypatch) -> Path:
    """A home folder and two sets of our own."""
    folder = tmp_path / "evals"
    (folder / "people").mkdir(parents=True)
    a = {"people": [{"id": "ada", "names": ["Ada Example"], "topics": [], "accounts": [{"platform": "x", "handle": "ada"}]}], "mentions": [
        {"id": "a1", "group": "known_account", "person": "ada", "proof": ["ada"], "alone": True, "why": "TRUTH", "mention": {"content_id": "c1", "seq": 0, "role": "account", "platform": "x", "handle": "ada"}},
        {"id": "a2", "group": "exact_name", "person": "ada", "proof": [], "alone": False, "why": "TRUTH", "mention": {"content_id": "c2", "seq": 0, "role": "guest", "name": "Ada Example"}},
        {"id": "a3", "group": "same_full_name", "person": None, "proof": [], "alone": False, "misleads": "ada", "why": "TRUTH", "mention": {"content_id": "c3", "seq": 0, "role": "guest", "name": "Ada Example", "affiliation": "Contoso"}},
        {"id": "a4", "group": "company_or_channel", "person": None, "proof": [], "alone": False, "why": "TRUTH", "mention": {"content_id": "c4", "seq": 0, "role": "author", "name": "Fabrikam Capital"}},
        {"id": "a5", "group": "same_first_or_last_name", "person": None, "proof": [], "alone": False, "why": "TRUTH", "mention": {"content_id": "c5", "seq": 0, "role": "guest", "name": "Cleo Invented"}}]}
    (folder / "people" / "set_a.json").write_text(json.dumps(a), encoding="utf-8")
    c = {"people": a["people"], "mentions": [{"id": f"c{i}", "group": group, "person": who, "settled": settled, "misleads": "ada", "why": "TRUTH", "mention": {"content_id": f"t{i}", "seq": i, "role": "guest", "name": name, **more}} for i, (group, who, settled, name, more) in enumerate([
        ("same_name_same_employer", "ada", True, "Ada Example", {"affiliation": "Secret Desk"}), ("same_name_same_employer", "ada", False, "Ada Example", {"affiliation": "Secret Bank"}), ("same_name_other_employer", None, True, "Ada Example", {"affiliation": "Secret Fund"}),
        ("relative_or_colleague", None, True, "Ada B. Example", {}), ("company_or_channel", None, True, "Secret Capital", {})])]}
    (folder / "people" / "set_c.json").write_text(json.dumps(c), encoding="utf-8")
    (folder / "people" / "set_b_ids.json").write_text(json.dumps({"entries": [{"work": w, "place": p} for w, p in ENTRIES]}), encoding="utf-8")
    monkeypatch.setattr(eval_cli, "evals_dir", lambda: folder)
    monkeypatch.setattr(config, "data_dir", lambda: tmp_path / "home")
    return tmp_path


@pytest.fixture
def openalex(monkeypatch) -> list[dict]:
    """A stand-in for the client: keeps what would be sent."""
    sent: list[dict] = []

    def get_json(source: str, url: str, params: dict | None = None, **kw: Any) -> dict:
        sent.append({"source": source, "url": url, **(params or {})})
        return {"results": [WORKS[w] for w in params["filter"].removeprefix("openalex:").split("|") if WORKS.get(w)]}
    monkeypatch.setattr(http, "get_json", get_json)
    return sent


def everything(value: Any) -> str:
    return json.dumps(value, default=lambda o: sorted(o) if isinstance(o, frozenset) else o.__dict__ if hasattr(o, "__dict__") else str(o), ensure_ascii=False)


def test_the_matcher_never_sees_the_hidden_fields_also_not_of_known_people_or_co_authors(small):
    cases, _ = cases_b(WORKS)
    seen = everything([{"m": c.mention, "p": c.people, "b": c.beside, "t": c.topics} for c in cases]) + everything(questions("b", cases, eval_cli.judged(cases)))
    assert "A1" in seen and "ada example" in seen.casefold()  # the search does look into what the matcher gets
    for hidden in [*ORCIDS, *(o.replace("-", "") for o in ORCIDS), "orcid"]:
        assert hidden not in seen
    assert not any(k in json.dumps(eval_cli.without_truth(WORKS["W1"])) for k in ("orcid", *ORCIDS)) and eval_cli.without_truth(WORKS["W1"])["authorships"][1]["raw_author_name"] == "Ben Sample"


def test_set_b_entry_by_entry_with_the_people_of_the_entries_before(small):
    cases, missing = cases_b(WORKS)
    assert missing == ["W3/1", "W4/0", "W2/5"]  # no iD of the publisher, no work, no such place: counted, never filled in
    assert [(c.id, len(c.people)) for c in cases] == [("W1/0", 0), ("W1/1", 1), ("W2/0", 2), ("W3/0", 2)]
    ada, ben = cases[2].people
    assert [c.truth for c in cases] == ["new", "new", ada.id, ben.id] and ada.names == ("Ada Example",) and cases[2].mention["name"] == "A. Example"
    assert [v.status for v in eval_cli.judged(cases)] == ["new", "new", "review", "review"] and cases[1].beside == {"with ada example"} and cases[0].topics == ("Credit Risk",)
    assert eval_cli.author_ids_right(WORKS) == {"right": 4, "of": 4, "share": 1.0, "without_an_id": 0, "one_id_for_two_people": 0, "another_orcid_at_the_author": 0, "authors_with_two_ids_or_more": 1}


def test_how_often_the_author_id_is_right(small):
    mixed = json.loads(json.dumps(WORKS))
    mixed["W1"]["authorships"][1]["author"]["id"] = "https://openalex.org/A1"  # one id for two people: wrong for all three entries of it
    mixed["W3"]["authorships"][0]["author"]["orcid"] = f"https://orcid.org/{ORCIDS[2]}"
    got = eval_cli.author_ids_right(mixed)
    assert (got["right"], got["of"], got["one_id_for_two_people"], got["another_orcid_at_the_author"]) == (0, 4, 1, 1)


def test_works_are_asked_for_once_with_nothing_but_their_ids(small, openalex):
    got = eval_cli.prepare_people()
    assert openalex == [{"source": "openalex", "url": "https://api.openalex.org/works", "select": "id,authorships,topics", "per-page": 100, "filter": "openalex:W1|W2|W3|W4"}]
    assert got["fetched"] == {"requests": 1, "works": 3, "gone": 1} and got["set_b"]["missing"] == 3
    assert eval_cli.prepare_people()["fetched"]["requests"] == 0 and len(openalex) == 1
    kept = [p for p in (small / "home" / "evals").rglob("*")]
    assert {stat.S_IMODE(p.stat().st_mode) for p in kept if p.is_file()} == {0o600} and {stat.S_IMODE(p.stat().st_mode) for p in [small / "home" / "evals", *kept] if p.is_dir()} == {0o700}
    beside = "".join(p.read_text(encoding="utf-8") for p in (small / "home" / "evals" / "people").iterdir())
    assert not any(o in beside for o in ORCIDS)  # the records with the truth lie in another folder


GROUND = {"same": "detail", "new": "not-true", "no-person": "company"}
SAME = {"as": "same", "person": "c1", "ground": "detail"}


def answers_for(q: dict[str, Any], **by_name: Any) -> dict[str, Any]:
    return {"of": q["of"], "answers": [{"number": x["number"], "reason": "because", "quote": x["mention"]["name"], **(by_name.get(x["mention"].get("affiliation") or x["mention"]["name"].split()[0], {"as": "owner"}))} for x in q["questions"]]}


def test_a_question_shows_nothing_that_tells_the_case_or_the_truth(small):
    cases = eval_cli.cases_a()
    q = questions("a", cases, eval_cli.judged(cases))
    assert [x["mention"]["name"] for x in q["questions"]] and len(q["questions"]) == 3 and all(1000 <= x["number"] < 10000 for x in q["questions"])
    assert set().union(*map(set, q["questions"])) == {"number", "mention", "candidates", "note"} and not {"content_id", "seq"} & set().union(*(x["mention"] for x in q["questions"]))
    assert not any(w in json.dumps(q) for w in ("TRUTH", "misleads", "alone", "group", '"a2"', "exact_name", '"who": "ada"'))
    assert questions("a", cases, eval_cli.judged(cases)) == q
    of_c = eval_cli.cases_c()
    c = questions("c", of_c, eval_cli.judged(of_c))
    assert len(c["questions"]) == 5 and set().union(*map(set, c["questions"])) <= {"number", "mention", "candidates", "note"}
    assert not any(w in json.dumps(c) for w in ("TRUTH", "misleads", "settled", "group", "same_name", '"c0"', '"t0"', '"who": "ada"')) and not {"content_id", "seq"} & set().union(*(x["mention"] for x in c["questions"]))
    numbers = {n: eval_cli._numbers(n, of_c) for n in "abc"}
    assert numbers["a"] != numbers["b"] != numbers["c"] and [x["number"] for x in c["questions"]] == sorted(numbers["c"]) != numbers["c"]


def test_no_question_of_a_set_has_a_field_that_the_others_lack(small):
    """A field that stands in one kind of case only tells the kind. The mention may lack what its source does not state; that is the case itself."""
    for name, cases in (("a", eval_cli.cases_a()), ("b", cases_b(WORKS)[0]), ("c", eval_cli.cases_c())):
        q = questions(name, cases, eval_cli.judged(cases))["questions"]
        assert {"text" in x for x in q} == {name == "b"} and not any("cards" in x for x in q)
    b = questions("b", cases_b(WORKS)[0], eval_cli.judged(cases_b(WORKS)[0]))["questions"]
    assert [set(x["text"]) for x in b] == [{"topics", "others"}] * 2 and sorted((x["mention"]["name"], x["text"]["others"]) for x in b) == [("A. Example", ["Cleo Invented"]), ("Ben Sample", ["Dan Nobody"])]


def test_a_hidden_id_in_a_question_of_set_b_stops_everything(small, openalex, monkeypatch, capsys):
    """Whatever way it takes: here a co-author has an iD for a name."""
    assert eval_cli.given_away({"questions": [{"x": ORCIDS[0]}, {"y": "https://orcid.org/" + ORCIDS[1].replace("-", "")}, {"z": "0099-0000-0000-0100"}]}, WORKS) == 2
    works = json.loads(json.dumps(WORKS))
    works["W2"]["authorships"][1]["raw_author_name"] = f"Cleo {ORCIDS[2]}"
    monkeypatch.setitem(WORKS, "W2", works["W2"])
    code, got = evaluate(capsys, "prepare", "people")
    assert code == 1 and "hidden iD" in got["error"]["message"] and ORCIDS[2] not in json.dumps(got) and not list((small / "home/evals/people").glob("*"))


def test_nothing_ties_two_questions_of_set_b_together(small, openalex, capsys):
    """The people of set B are made up from its entries. A label that comes back in another question, or that has to do with a number, would say which entry made which person."""
    evaluate(capsys, "prepare", "people")
    text = (small / "home/evals/people/set_b_questions.json").read_text(encoding="utf-8")
    q = json.loads(text)
    cases, _ = cases_b(WORKS)
    verdicts = eval_cli.judged(cases)
    asked = {n: v for n, v in zip(eval_cli._numbers("b", cases), verdicts) if v.status == "review"}
    assert len(q["questions"]) == len(asked) == 2 and {x["number"] for x in q["questions"]} == set(asked)
    for x in q["questions"]:
        labels = [c["who"] for c in x["candidates"]]
        assert labels == [f"c{i}" for i in range(1, len(labels) + 1)], "a label says only the place in its own question"
        assert not any(str(n) in label for n in asked for label in labels)
        for c in asked[x["number"]].candidates:
            assert c.id not in text, "the name of a person inside the harness is not shown"
    people = {p.id for c in cases for p in c.people}
    assert people and not any(c.isdigit() for p in people for c in p), "inside, a person has nothing of a number"
    # The score finds the person behind a label again.
    path = small / "answers.json"
    path.write_text(json.dumps({"of": q["of"], "answers": [{"number": x["number"], **SAME, "reason": "r", "quote": x["mention"]["name"]} for x in q["questions"]]}), encoding="utf-8")
    answers, why = read_review(path, q, eval_cli.people_behind("b", cases, verdicts))
    assert why is None and {n: a["person"] for n, a in answers.items()} == {n: v.candidates[0].id for n, v in asked.items()}


def test_the_numbers_of_a_set(small):
    cases = eval_cli.cases_a()
    verdicts = eval_cli.judged(cases)
    q = questions("a", cases, verdicts)
    assert [c.truth for c in cases] == ["ada", "ada", "new", "no-person", "new"]
    path = small / "answers.json"

    def score(**by_name: Any) -> dict[str, Any]:
        path.write_text(json.dumps(answers_for(q, **by_name)), encoding="utf-8")
        answers, why = read_review(path, q, eval_cli.people_behind("a", cases, verdicts))
        assert why is None
        return measure("a", cases, verdicts, answers)

    all_right = score(Ada=SAME, Contoso={"as": "new", "ground": "not-true"}, Fabrikam={"as": "no-person", "ground": "company"})
    share = lambda got: {k: (got[k]["right"], got[k]["of"]) for k in eval_cli.PEOPLE_TARGETS}
    assert share(all_right) == {"links_by_itself": (1, 1), "after_review": (5, 5), "links_after_review": (2, 2), "found": (2, 2)} and all_right["wrong"] == []
    assert (all_right["settled_by_agents"]["right"], all_right["settled_by_agents"]["of"], all_right["links_by_agents"], all_right["left_to_the_owner"], all_right["of_them_without_a_proposal"]) == (1, 1, 0, 2, 0)
    assert {k: (v["right"], v["of"]) for k, v in all_right["proposals"].items()} == {"same": (1, 1), "new": (0, 0), "no-person": (1, 1)}
    wrong = score(Ada={"as": "owner"}, Contoso=SAME, Fabrikam={"as": "new", "ground": "name"})
    assert share(wrong) == {"links_by_itself": (1, 1), "after_review": (2, 4), "links_after_review": (1, 2), "found": (1, 2)} and wrong["left_to_the_owner"] == 2 and wrong["of_them_without_a_proposal"] == 1
    assert wrong["settled_by_agents"] == {"right": 0, "of": 1, "share": 0.0} and wrong["wrong_by_agents"] == {"a_known_person": 0, "no_person": 1, "nobody_can_tell": 0}
    assert wrong["wrong"] == [{"case": "a3", "by_itself": False}, {"case": "a4", "by_itself": False}]
    alone = measure("a", cases, verdicts, None)
    assert alone["found_by_itself"] == {"right": 1, "of": 2, "share": 0.5} and "after_review" not in alone


def test_a_wrong_link_by_itself_is_counted():
    p = evidence.person({"id": "ada", "names": ["Ada Example"], "registry": {"orcid": [ORCIDS[0]]}})
    m = evidence.mention(role="author", name="Ben Sample", registry={"orcid": ORCIDS[0]})
    got = measure("a", [Case("one", m, [p], "new")], eval_cli.judged([Case("one", m, [p], "new")]), {})
    assert got["links_by_itself"] == {"right": 0, "of": 1, "share": 0.0} and got["wrong"] == [{"case": "one", "by_itself": True}]


def test_a_review_that_does_not_count(small):
    cases = eval_cli.cases_a()
    verdicts = eval_cli.judged(cases)
    q, behind = questions("a", cases, verdicts), eval_cli.people_behind("a", cases, verdicts)
    path, good = small / "answers.json", answers_for(q, Ada=SAME)
    assert read_review(path, q, behind) == (None, "there is no review yet")

    def why(change: Any) -> str | None:
        given = json.loads(json.dumps(good))
        change(given)
        path.write_text(json.dumps(given), encoding="utf-8")
        return read_review(path, q, behind)[1]
    first = next(i for i, a in enumerate(good["answers"]) if a["as"] == "same")
    assert why(lambda g: None) is None
    assert "other questions" in why(lambda g: g.update(of="x"))
    assert "every question once" in why(lambda g: g["answers"].pop()) and "every question once" in why(lambda g: g["answers"].append(g["answers"][0]))
    for bad in ({"reason": " "}, {"quote": ""}, {"quote": "not in the question"}, {"person": "somebody"}, {"person": None}, {"as": "maybe"}, {"ground": None}, {"ground": "name"}, {"person": "ada"}, {"as": "not-same", "ground": "name"}, {"quote": "Example ada"}):
        assert why(lambda g: g["answers"][first].update(bad)).startswith("1 answers"), bad


def evaluate(capsys, *argv: str) -> tuple[int, dict[str, Any]]:
    code = 0
    try:
        eval_cli.main(list(argv))
    except SystemExit as e:
        code = int(e.code or 0)
    return code, json.loads(capsys.readouterr().out)


def test_check_fails_without_the_records_without_a_review_and_below_a_target(small, openalex, capsys):
    code, got = evaluate(capsys, "score", "people")
    assert code == 0 and set(got["data"]["sets"]) == {"a", "c"} and "take_effect" not in got["data"]
    code, got = evaluate(capsys, "score", "people", "--check")
    assert code == 6 and "its records are not here" in json.dumps(got) and "there is no review yet" in json.dumps(got)
    evaluate(capsys, "prepare", "people")
    code, got = evaluate(capsys, "score", "people", "--check")
    assert code == 6 and "its records are not here" not in json.dumps(got) and "set b: there is no review yet" in json.dumps(got)
    folder, base = small / "home/evals/people", small / "evals/baseline/2026-12-26"
    base.mkdir(parents=True)
    qa, qb, qc = (json.loads((folder / f"set_{n}_questions.json").read_text(encoding="utf-8")) for n in "abc")
    (base / "people_c.json").write_text(json.dumps(answers_for(qc)), encoding="utf-8")
    (base / "people_a.json").write_text(json.dumps(answers_for(qa, Ada=SAME, Contoso={"as": "new", "ground": "not-true"}, Fabrikam={"as": "no-person", "ground": "company"})), encoding="utf-8")
    of_b = {"of": qb["of"], "answers": [{"number": x["number"], **SAME, "reason": "r", "quote": x["mention"]["name"]} for x in qb["questions"]]}
    (folder / "set_b_answers.json").write_text(json.dumps(of_b), encoding="utf-8")
    code, got = evaluate(capsys, "score", "people", "--check")  # the iDs are hidden, so set B links nobody by itself: that number alone is missed
    none = "set b: links_by_itself 0 of 0, the target is 0.98"
    assert code == 6 and [d["problem"] for d in got["error"]["details"] if "problem" in d] == [none, "0 of 1 answers that take effect without the owner are wrong; that many may be: too few answers to say"], got
    of_b["answers"][0] = {"number": of_b["answers"][0]["number"], "as": "owner", "reason": "r"}
    (folder / "set_b_answers.json").write_text(json.dumps(of_b), encoding="utf-8")
    code, got = evaluate(capsys, "score", "people", "--check")
    assert code == 6 and [d["problem"] for d in got["error"]["details"] if "problem" in d][:2] == [none, "set b: found 1 of 2, the target is 0.85"], got


def test_what_is_said_about_set_b_holds_no_name_and_no_id(small, openalex, capsys):
    said = [evaluate(capsys, *argv)[1] for argv in (("prepare", "people"), ("score", "people"), ("score", "people", "--check"))]
    records = small / "home/evals/records/openalex_works.json"
    for damage in ('{"W1": {"authorships": "Ada Example"}}', '{"W1": Ada Example', '{"W1": {"authorships": [{"raw_orcid": "' + ORCIDS[0] + '", "author": "Ada Example"}]}}'):
        records.write_text(damage, encoding="utf-8")
        code, got = evaluate(capsys, "score", "people")
        said.append(got)
        assert code != 0, damage
    b = json.dumps([{**s, "data": {**s["data"], "sets": {"b": s["data"]["sets"].get("b")}}} if s.get("data") and "sets" in s["data"] else s for s in said])
    assert not any(w in b for w in ("Ada", "Ben", "Cleo", "Fabrikam", "A1", *ORCIDS))


def test_the_people_set_takes_no_folder(small, capsys):
    assert evaluate(capsys, "prepare", "people", "--out", "x")[0] == 2 and evaluate(capsys, "score", "search", "--check")[0] == 2


def test_no_network_error_text_tells_what_was_asked(small, monkeypatch, capsys):
    def broken(*a: Any, **k: Any) -> dict:
        raise CliError("NETWORK_ERROR", "openalex does not answer")
    monkeypatch.setattr(http, "get_json", broken)
    assert evaluate(capsys, "prepare", "people")[1]["error"]["message"] == "openalex does not answer" and not (small / "home/evals/records").exists()


# --- what the program does with the answers, and set C ---------------------------------------------------------------------

def of_set_c(small: Path, **by_name: Any) -> dict[str, Any]:
    cases = eval_cli.cases_c()
    verdicts = eval_cli.judged(cases)
    q = questions("c", cases, verdicts)
    path = small / "c.json"
    path.write_text(json.dumps(answers_for(q, **{"Ada": by_name.pop("brother", {"as": "owner"}), **{k.replace("_", " "): v for k, v in by_name.items()}})), encoding="utf-8")
    answers, why = read_review(path, q, eval_cli.people_behind("c", cases, verdicts))
    assert why is None
    return measure("c", cases, verdicts, answers)


NEW, FIRM = {"as": "new", "ground": "name"}, {"as": "no-person", "ground": "company"}


def test_set_c_a_guess_is_wrong_where_nobody_can_tell(small):
    right = of_set_c(small, Secret_Desk=SAME, Secret_Fund=NEW, brother=NEW, Secret={"as": "owner"})  # the bank is left open, and so is, wrongly, the company
    assert (right["after_review"]["right"], right["after_review"]["of"]) == (4, 5) and (right["links_after_review"]["right"], right["links_after_review"]["of"]) == (1, 1)
    assert (right["settled_by_agents"]["right"], right["settled_by_agents"]["of"], right["left_to_the_owner"], right["of_them_without_a_proposal"]) == (2, 2, 3, 2)
    hit = of_set_c(small, Secret_Desk=SAME, Secret_Bank=SAME, Secret_Fund=NEW, brother=NEW)
    assert (hit["links_after_review"]["right"], hit["links_after_review"]["of"]) == (1, 2), "the guess hits the truth and counts as wrong"
    guess = of_set_c(small, Secret_Bank=NEW, Secret_Desk=NEW, Secret=NEW)
    assert guess["settled_by_agents"]["right"] == 0 and guess["wrong_by_agents"] == {"a_known_person": 1, "no_person": 1, "nobody_can_tell": 1}
    assert "found" not in right and sum(g["cases"] for g in right["groups"].values()) == 5 and right["groups"]["same_name_same_employer"]["left_open"] == 1


def test_a_new_about_somebody_tied_is_a_proposal():
    """As in the database: `evidence.tied` looks at everybody."""
    p = evidence.person({"id": "ada", "names": ["Ada Example"], "registry": {"openalex": ["A1"]}})
    cases = [Case(str(i), evidence.mention(role="author", name=name, registry={"openalex": oid}), [p], "new") for i, (name, oid) in enumerate([("Ada Example", "A1"), ("Ada Example", "A2")])]
    verdicts = eval_cli.judged(cases)
    got = measure("b", cases, verdicts, {n: {"as": "new"} for n in eval_cli._numbers("b", cases)})
    assert got["settled_by_agents"]["of"] == 1 and got["proposals"]["new"] == {"right": 1, "of": 1, "share": 1.0} and got["links_by_agents"] == 0


def test_a_link_by_an_agent_would_be_seen(small, monkeypatch):
    monkeypatch.setattr(evidence, "ALONE", ("new", "same"))
    assert of_set_c(small, Secret_Desk=SAME)["links_by_agents"] == 1


def test_the_score_of_set_c_names_no_case(small, openalex, capsys):
    evaluate(capsys, "prepare", "people")
    base = small / "evals/baseline/2026-12-27"
    base.mkdir(parents=True)
    q = json.loads((small / "home/evals/people/set_c_questions.json").read_text(encoding="utf-8"))
    (base / "people_c.json").write_text(json.dumps(answers_for(q, Ada=NEW)), encoding="utf-8")
    code, got = evaluate(capsys, "score", "people")
    c = json.dumps(got["data"]["sets"]["c"])
    assert code == 0 and not any(w in c for w in ("Secret", "ada", "Ada", "TRUTH", '"c1"', '"case"', *(str(x["number"]) for x in q["questions"])))
    assert got["data"]["missed_on_set_c"] and not any("set c: after" in m or "set c: links" in m for m in got["data"]["not_met"]), "a miss is printed and blocks nothing"


@pytest.mark.parametrize("n,wrong,met", [(58, 0, False), (59, 0, True), (59, 1, False), (181, 4, True), (181, 5, False)])
def test_how_many_wrong_ones_the_three_sets_together_may_have(small, openalex, capsys, monkeypatch, n, wrong, met):
    evaluate(capsys, "prepare", "people")
    monkeypatch.setattr(eval_cli, "read_review", lambda *a: ({}, None))
    parts = iter([(n - 2, wrong), (1, 0), (1, 0)])

    def of_a_set(*a: Any) -> dict[str, Any]:
        of, bad = next(parts)
        return {"settled_by_agents": {"right": of - bad, "of": of}, "links_by_agents": 0}
    monkeypatch.setattr(eval_cli, "measure", of_a_set)
    got = eval_cli.score_people()
    assert got["take_effect"] == {"answers": n, "wrong": wrong, "wrong_at_most": {58: None, 59: 0, 181: 4}[n], "met": met} and bool(got["not_met"]) != met
