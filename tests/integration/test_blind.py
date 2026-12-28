"""Before the owner has answered, nothing tells them what an agent has proposed (DSH-R11, docs/persons.md): not the question, not its place in the list, not the
numbers and lists of a person. Every person and account here is invented."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

import pytest

from fsh.core import persons
from tests.integration.test_owner_review import SECRET, TEXTS, ask, home, propose  # noqa: F401

PEOPLE = ("ada-example", "ada-other", "ben-sample")


def seen(conn: sqlite3.Connection) -> dict[str, Any]:
    """The numbers and the questions of each person, as the page asks for them."""
    lists = {p: persons.review_list(conn, "owner", person=p) for p in PEOPLE}
    return {"questions": {p["id"]: p["questions"] for p in persons.list_persons(conn)}, "waiting": {p: q["waiting"]["owner"] for p, q in lists.items()}, "asked": {p: [r["id"] for r in q["reviews"]] for p, q in lists.items()}}


def test_dsh_r11_whom_only_an_agent_names_is_not_told_by_the_people(home):
    """The account of nobody we know: the agent says that it is Ben's. The question waits, and it stands beside nobody."""
    _, conn, run = home
    rid = persons.alias_add(conn, "ben-sample", "ada_two", "x", run_id=run, reason=SECRET["reason"], quote="Quagga House", within=TEXTS[0], ground="page")["review_id"]
    assert persons.for_owner(conn)["reviews"][0]["candidates"] == [] and persons.for_owner(conn)["waiting"] == 1
    assert seen(conn) == {"questions": dict.fromkeys(PEOPLE, 0), "waiting": dict.fromkeys(PEOPLE, 0), "asked": {p: [] for p in PEOPLE}}
    persons.decide(conn, rid, "same", "I know them", person="ben-sample", by="owner")
    assert [r["id"] for r in persons.review_list(conn, "settled", person="ben-sample")["reviews"]] == [rid], "answered, it is theirs"


@pytest.mark.parametrize("answer, who", [("same", "ada-example"), ("same", "ada-other"), ("same", "ben-sample"), ("no-person", None), ("owner", None)])
def test_a_question_stands_with_those_for_whom_something_speaks_whatever_was_proposed(home, answer, who):
    _, conn, run = home
    rid = ask(conn, run, 0, name="Ada Example", platform="x", handle="ada_two")
    propose(conn, run, rid, answer, who, quote="Ada Example")
    assert seen(conn) == {"questions": {"ada-example": 1, "ada-other": 1, "ben-sample": 0}, "waiting": {"ada-example": 1, "ada-other": 1, "ben-sample": 0},
                          "asked": {"ada-example": [rid], "ada-other": [rid], "ben-sample": []}}


def test_dsh_r11_a_claim_about_an_account_changes_no_word_of_a_question_that_was_there(home):
    """A text has asked about the account first. The claim adds a name to what an agent reads, and the owner reads what they would have read without it."""
    _, conn, run = home
    rid = ask(conn, run, 0, name="Ada Example", platform="x", handle="ada_two")
    propose(conn, run, rid, "owner")
    before = json.dumps(persons.for_owner(conn), sort_keys=True), seen(conn)
    conn.execute("DELETE FROM person_decisions")
    conn.execute("UPDATE person_reviews SET status = 'open'")
    claim = persons.alias_add(conn, "ben-sample", "ADA_two", "x", run_id=run, reason=SECRET["reason"], quote="Quagga House", within=TEXTS[0], ground="page")
    assert claim["review_id"] == rid
    assert (json.dumps(persons.for_owner(conn), sort_keys=True), seen(conn)) == before
    assert [c["who"] for c in persons.review_list(conn, "owner")["reviews"][0]["candidates"]][-1] == "ben-sample", "an agent sees whom the claim names"
