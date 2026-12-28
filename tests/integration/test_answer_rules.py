"""The answers that the owner has given on the page of the dashboard: `fsh persons review --answers`, and the questions as `review list --blind` gives them to the
page. DSH-R8 to DSH-R11 of `logic.json`, on the real tables and in a real terminal. Every person, account and text here is invented."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from hypothesis import strategies as st

from fsh.core import migrations, person_merge, persons, user_cli
from fsh.core.caller import MARKS
from fsh.core.output import CliError
from logic.every import every
from tests.integration import terminal
from tests.integration.test_owner_review import SECRET, TEXTS, ask, decisions, home, propose, snapshot, world  # noqa: F401

PEOPLE = ("ada-example", "ada-other", "ben-sample")


def waiting(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    return persons.review_list(conn, "owner", 500, blind=True)["reviews"]


def listed(conn: sqlite3.Connection, **answers: str) -> str:
    """The list that the page writes: `_12="same:ada-example/34"`."""
    marks = {q["id"]: q["mark"] for q in waiting(conn)}
    return " ".join(f"{rid[1:]}.{marks[int(rid[1:])]}={said}" for rid, said in answers.items())


def three(conn: sqlite3.Connection, run: int) -> list[int]:
    """Three questions that wait for the owner, each with another answer of an agent."""
    asked = [ask(conn, run, 0, name="Ada Example", affiliation="Northwind"), ask(conn, run, 1, name="Example, Ada B."), ask(conn, run, 2, name="Fabrikam Capital")]
    propose(conn, run, asked[0], "same", "ada-other")
    propose(conn, run, asked[1], "owner")
    propose(conn, run, asked[2], "no-person")
    return asked


def store(folder: Path, text: str, types: str = "people\n", **how: Any) -> tuple[int, str]:
    return terminal.run(folder, "persons", "review", "--answers", text, types=types, **how)


# --- DSH-R8: only the typed word, in a terminal of a person ------------------------------------------------------------------------------

def test_dsh_r8_three_answers_and_the_word(home):
    folder, conn, run = home
    a, b, c = three(conn, run)
    code, text = store(folder, listed(conn, **{f"_{a}": "same:ada-example/34", f"_{b}": "new/9", f"_{c}": "no-person"}))
    assert code == 0 and terminal.answer(text)["data"] == {"answered": 3, "failed": [], "left": 0}
    for line in (f"{a}  Ada Example, Northwind  is Ada Example (ada-example)   [0 cards]", f"{b}  Example, Ada B.  is somebody new   [0 cards]", f"{c}  Fabrikam Capital  is a firm or a channel, no person   [0 cards]"):
        assert f"\n{line}\n" in text
    assert [decisions(conn, rid)[-1][:4] for rid in (a, b, c)] == [("owner", "same", None, "ada-example"), ("owner", "new", None, "ada-b-example"), ("owner", "no_person", None, None)]
    assert [r[0] for r in conn.execute("SELECT seconds FROM person_decisions WHERE by = 'owner' ORDER BY id")] == [34, 9, None]
    assert tuple(conn.execute("SELECT skill, goal, harness, outcome FROM agent_runs ORDER BY id DESC").fetchone()) == ("finsocnet-cli", "persons review --answers", "manual", "success")


NOT_THE_OWNER = {"a pipe before it": {"stdin": False}, "a pipe behind it": {"stdout": False}, **{f"the mark {m}": {m: "1"} for m in MARKS}, "below claude": {"below": "claude"}, "below codex": {"below": "codex"},
                 **{f"the word {w!r}": {"types": w} for w in ("person\n", "People\n", "people 1\n", "peoplepeople\n", "y\n", "\n", "\x04", "\x03")}}


@pytest.mark.parametrize("who", NOT_THE_OWNER)
def test_dsh_r8_nobody_else_and_no_other_word(home, who):
    folder, conn, run = home
    a, b, c = three(conn, run)
    how: dict[str, Any] = {"types": "people\n", **NOT_THE_OWNER[who]}
    if "below" in how:
        how["below"] = folder / "bin" / how["below"]
    text, before = listed(conn, **{f"_{a}": "same:ada-example/34", f"_{b}": "new/9", f"_{c}": "no-person"}), snapshot(conn)
    code, said = store(folder, text, **how)
    assert code == 2 and terminal.answer(said)["error"]["code"] == "USAGE"
    assert snapshot(conn) == before, "0 stored, and no run"
    if "types" not in NOT_THE_OWNER[who]:
        for word in ("Ada", "ada-", "Fabrikam", "Northwind", "stored", "changed"):
            assert word not in said.replace("nothing has changed", ""), f"{word}: it says nothing about the store"


@pytest.mark.parametrize("more", ["people\n", "people\npeople\n", "people\n" * 400])
def test_dsh_r8_a_word_that_was_pasted_with_the_command_does_not_count(home, more):
    """A pasted text can hold a line end and the word behind it. The word is typed after the list was read."""
    folder, conn, run = home
    a, b, c = three(conn, run)
    text, before = listed(conn, **{f"_{a}": "same:ada-example/34"}), snapshot(conn)
    with terminal.Terminal(folder, "persons", "review", "--answers", text) as t:
        t.type(more)
        t.wait_for("to go on")
        assert snapshot(conn) == before
        t.type("no\n")
        code, said = t.end()
    assert code == 2 and "the name was not typed" in said and snapshot(conn) == before


def test_the_word_may_be_typed_at_leisure(home):
    folder, conn, run = home
    a, *_ = three(conn, run)
    with terminal.Terminal(folder, "persons", "review", "--answers", listed(conn, **{f"_{a}": "new"})) as t:
        t.wait_for("to go on")
        for key in "people\n":
            t.type(key)
        assert t.end()[0] == 0
    assert decisions(conn, a)[-1][1] == "new"


# --- DSH-R9: the question as they saw it ----------------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def questions():
    """A store in memory with questions of each kind that wait for the owner."""
    db = sqlite3.connect(":memory:", isolation_level=None)
    db.row_factory = sqlite3.Row
    migrations.migrate(db)
    run = world(db)
    asked = [*three(db, run), ask(db, run, 3, name="Ada C. Example", platform="x", handle="ada_two"),
             persons.add_appearance(db, {"person_id": "ada-other", "content_id": TEXTS[4], "role": "host", "evidence": "says so", "quote": "Quagga House", "ground": "detail"}, run)["review_id"],
             persons.link_add(db, {"person_id": "ben-sample", "url": "https://ben-two.example/", "kind": "website", "quote_in": TEXTS[0], "evidence": "says so", "quote": "Quagga House", "ground": "detail"}, run)["review_id"]]
    db.execute("UPDATE person_reviews SET status = 'owner'")
    assert len(waiting(db)) == len(asked) == 6
    yield db
    db.close()


def copy_of(db: sqlite3.Connection) -> sqlite3.Connection:
    new = sqlite3.connect(":memory:", isolation_level=None)
    new.row_factory = sqlite3.Row
    db.backup(new)
    return new


NAMES = ("Ada Example", "Example, Ada B.", "Fabrikam Capital")
CHANGES = {
    "nothing": lambda db, n: None,
    "one text more": lambda db, n: persons.match(db, 1, given=[{"content_id": TEXTS[5], "role": "guest", "name": NAMES[n % 3]}]),
    "one text more of the account": lambda db, n: persons.match(db, 1, given=[{"content_id": TEXTS[5 - n % 3], "role": "guest", "name": "Ada Example", "platform": "x", "handle": "ada_two"}]),
    "another title": lambda db, n: db.execute("UPDATE contents SET title = ? WHERE id = ?", (f"Another title {n % 2}", TEXTS[n % 6])),
    "the words of a text": lambda db, n: db.execute("INSERT OR REPLACE INTO content_segments (content_id, seq, kind, locator_json, text) VALUES (?, 0, 'speech', '{}', ?)", (TEXTS[n % 6], f"Here is {NAMES[n % 3]} speaking {n}")),
    "a card": lambda db, n: a_card(db, TEXTS[n % 6]),
    "another firm of a person": lambda db, n: persons.upsert(db, {"id": "ada-example", "canonical_name": "Ada Example", "affiliation": f"Firm {n}"}, 1, update=True),
    "another name of the person": lambda db, n: db.execute("UPDATE persons SET canonical_name = ? WHERE id = 'ada-other'", (f"Ada Other {n % 3}",)),
    "the row is gone": lambda db, n: db.execute("UPDATE person_links SET match_status = 'rejected'"),
    "it is settled": lambda db, n: db.execute("UPDATE person_reviews SET status = 'settled' WHERE id = ?", (1 + n % 6,)),
    "it waits for an agent again": lambda db, n: db.execute("UPDATE person_reviews SET status = 'open' WHERE id = ?", (1 + n % 6,)),
    "another proposal": lambda db, n: db.execute("UPDATE person_decisions SET proposed = 'new', person_id = NULL, reason = ? WHERE proposed IS NOT NULL", (f"another reason {n}",)),
}


def a_card(db: sqlite3.Connection, content_id: str) -> None:
    n = db.execute("SELECT COUNT(*) FROM knowledge_cards").fetchone()[0] + 1
    db.execute("INSERT INTO knowledge_cards (id, card_version, kind, domain, category, subject, claim, terms_json, evidence_level, transformer_version, produced_by) VALUES (?, 1, 'rule', 'trading_strategy', 'trade_management', 's', 'c', ?, 'claimed', '1', 'x')", (n, '["breakout"]'))
    db.execute("INSERT INTO card_citations (card_id, content_id, quote, said_on) VALUES (?, ?, 'q', '2026-11-03')", (n, content_id))


@every(st.tuples(st.lists(st.tuples(st.sampled_from(sorted(CHANGES)), st.integers(0, 11)), max_size=3), st.sampled_from(("new", "no-person"))),
       *(([(change, n)], "new") for change in CHANGES for n in range(6)), at_once=1)
def _dsh_r9(changes, answer):
    db = copy_of(_world)
    try:
        marks, saw = {q["id"]: q["mark"] for q in waiting(db)}, {q["id"]: q for q in persons.for_owner(db, limit=500)["reviews"]}
        for change, n in changes:
            CHANGES[change](db, n)
        now = {q["id"]: q for q in persons.for_owner(db, limit=500)["reviews"]}
        same = {i for i in saw if now.get(i) == saw[i]}
        given = [persons.Answer(i, marks[i], answer, None, 5) for i in saw]
        shown = set()
        for a in given:
            try:
                persons.as_it_was(db, a)
                shown.add(a.review_id)
            except CliError as e:
                assert e.code == "CONFLICT"
        assert shown == same, f"DSH-R9: after {changes}"
        out = persons.decide_all(db, given, "I know them", 1)
        assert not {i for i in saw if i not in same} & {r[0] for r in db.execute("SELECT review_id FROM person_decisions WHERE by = 'owner'")}, "DSH-R9"
        assert {f["id"] for f in out["failed"]} >= set(saw) - same and out["answered"] + len(out["failed"]) == len(saw)
    finally:
        db.close()


def test_dsh_r9_an_answer_counts_for_the_question_as_it_was_shown(questions):
    global _world
    _world = questions
    _dsh_r9()


_world: Any = None  # `every` draws all arguments of a test, so a fixture comes in here


def test_dsh_r9_one_text_more_while_the_terminal_waits_for_the_word(home):
    """The marks count at the moment of storing."""
    folder, conn, run = home
    a, b, _ = three(conn, run)
    with terminal.Terminal(folder, "persons", "review", "--answers", listed(conn, **{f"_{a}": "same:ada-example/34", f"_{b}": "new/9"})) as t:
        t.wait_for("to go on")
        ask(conn, run, 5, name="Ada Example", affiliation="Northwind")
        t.type("people\n")
        code, text = t.end()
    assert code == 0 and terminal.answer(text)["data"] == {"answered": 1, "failed": [{"id": a, "code": "CONFLICT", "message": "the question has changed since you saw it"}], "left": 2}
    assert decisions(conn, a)[-1][0] == "agent" and decisions(conn, b)[-1][:2] == ("owner", "new")


# --- DSH-R10: the form of a list ----------------------------------------------------------------------------------------------------------

DIGITS, ID = set("0123456789"), set("abcdefghijklmnopqrstuvwxyz0123456789-")


def number(text: str, most: int) -> bool:
    return bool(text) and set(text) <= DIGITS and (text == "0" or text[0] != "0") and int(text) <= most


def one(part: str) -> tuple | None:
    """C15 read a second time, without a pattern."""
    head, equals, said = part.partition("=")
    rid, dot, mark = head.partition(".")
    said, slash, seconds = said.partition("/")
    answer, colon, who = said.partition(":")
    good = (equals and dot and number(rid, 10 ** 18 - 1) and rid != "0" and len(mark) == 12 and set(mark) <= set("0123456789abcdef") and (not slash or number(seconds, 300))
            and (answer in ("same", "not-same") and set(who) <= ID and all(who.split("-")) if colon else answer in ("new", "no-person")))
    return (int(rid), mark, answer, who if colon else None, int(seconds) if slash else None) if good else None


def read(text: str) -> list[tuple] | None:
    parts = [one(p) for p in text.split(" ")]
    return parts if None not in parts and len(parts) <= 20 and len({p[0] for p in parts}) == len(parts) else None


PART = st.builds(lambda n, mark, said, sec: f"{n}.{mark}={said}{sec}", st.integers(1, 40) | st.sampled_from([10 ** 18 - 1, 10 ** 18, 2 ** 63, 0]), st.sampled_from(["31af580e307d", "d8d19246a395", "000000000000"]),
                 st.sampled_from(["new", "no-person", "same:ada-example", "not-same:ada-example", "same:a", "same:" + "a" * 10_000, "same:9-9"]), st.sampled_from(["", "/0", "/9", "/300", "/301", "/09", "/"]))
WRONG = ("31.31af580e307d=owner", "32.31af580e307d=reopen", "33.31af580e307d=same", "34.31af580e307d=same:", "35.31af580e307d=same:ada-example;id", "36.31af580e307d=new:ada-example", "012.31af580e307d=new", "37.31AF580E307D=new",
         "38.31af580e307=new", "39=new", "", "40.31af580e307d=new/-1", "41.31af580e307d=same:-ada", "42.31af580e307d=same:ada--b", "43.31af580e307d=New", "44.31af580e307d=new\n", "４５.31af580e307d=new", "46.31af580e307d=not_same:ada",
         "47.31af580e307d=same:$(id)", "48.31af580e307d=same:ada'")
GOOD = "12.31af580e307d=new/9"


@every(st.tuples(st.lists(PART, min_size=1, max_size=4, unique_by=lambda p: p.split(".")[0]).map(" ".join)
                 | st.tuples(st.lists(PART | st.sampled_from(WRONG), min_size=1, max_size=24), st.sampled_from([" ", " ", " ", "  ", "\t", "\u00a0", "\n", ","])).map(lambda x: x[1].join(x[0]))
                 | st.text(alphabet="0123456789abcdef.=:/ samenwot-pr;\n\u00a0\u202e", max_size=60) | st.text(max_size=20)),
       (GOOD,), (" ".join(f"{n}.31af580e307d=new" for n in range(1, 21)),), (" ".join(f"{n}.31af580e307d=new" for n in range(1, 22)),), (f"{GOOD} {GOOD}",), (f"{GOOD} 012.31af580e307d=new",), (f" {GOOD}",), (f"{GOOD} ",), (f"{GOOD}\n",),
       *((w,) for w in WRONG), *((f"{GOOD} {w}",) for w in WRONG), *((f"{w} {GOOD}",) for w in WRONG))
def test_dsh_r10_a_list_is_in_its_form_or_nothing_of_it_counts(text):
    want = read(text)
    try:
        got = [tuple(a) for a in user_cli.answers_of(text)]
    except CliError as e:
        assert e.code == "VALIDATION_ERROR"
        got = None
    assert got == want, f"DSH-R10: {text!r}"


@pytest.mark.parametrize("wrong", ["{b}.{m}=same:ada-example;id", "{b}.{m}=owner", "{b}.{m}=same", "{a}.{m}=new", "0{b}.{m}=new", "{b}.{m}=new/301", " {b}.{m}=new", "20 more"])
def test_dsh_r10_one_wrong_part_and_nothing_is_stored_or_shown(home, wrong):
    folder, conn, run = home
    a, b, _ = three(conn, run)
    good, before = listed(conn, **{f"_{a}": "same:ada-example/34"}), snapshot(conn)
    more = " ".join(f"{n}.31af580e307d=new" for n in range(100, 120)) if wrong == "20 more" else wrong.format(a=a, b=b, m="31af580e307d")
    code, text = store(folder, f"{good} {more}")
    assert code == 6 and terminal.answer(text)["error"]["code"] == "VALIDATION_ERROR" and "to go on" not in text and "Ada" not in text
    assert snapshot(conn) == before


def test_the_form_is_looked_at_before_who_sits_there(home):
    """So an agent learns from a wrong list that it is wrong, and from a right one that it is not for them. Neither says whether a question exists."""
    folder, conn, run = home
    a, *_ = three(conn, run)
    says = lambda text: terminal.answer(store(folder, text, stdin=False)[1])["error"]
    assert says("12.31af580e307d=owner")["code"] == "VALIDATION_ERROR"
    assert says(listed(conn, **{f"_{a}": "new"})) == says("99.31af580e307d=new") == says(f"{a}.31af580e307d=same:nobody")
    assert terminal.fsh(folder, "persons", "review", "--answers", GOOD, "--list")["error"]["code"] == "USAGE"


# --- DSH-R11: a question gives nothing away -------------------------------------------------------------------------------------------------

def page(db: sqlite3.Connection) -> dict[str, Any]:
    """All that the page shows about people before the owner has answered. What was proposed comes apart from it, and is taken out here."""
    without = lambda answer: {**answer, "reviews": [{k: v for k, v in q.items() if k != "proposal"} for q in answer["reviews"]]}
    return {"questions": without(persons.review_list(db, "owner", 200, blind=True)), "people": persons.list_persons(db),
            **{who: {"about": without(persons.review_list(db, "owner", 200, person=who, blind=True)), "person": persons.get(db, who, blind=True), "cards": persons.person_cards(db, who, short=True)} for who in PEOPLE}}


WHO = st.sampled_from(PEOPLE)
SAID = st.sampled_from(["zebra crossing reason", "the page says so", "I am sure"])
ANY = st.one_of(st.tuples(st.just("same"), WHO), st.tuples(st.sampled_from(("no-person", "owner")), st.none()))
ON_A_ROW = st.one_of(ANY, st.tuples(st.sampled_from(("not-same", "new")), st.none()))


def unanswered(db: sqlite3.Connection) -> None:
    """Questions that an agent has not looked at: three about texts, one about an account that a text names, an appearance and a link."""
    migrations.migrate(db)
    run = world(db)
    a_card(db, TEXTS[1])
    for i, said in enumerate(({"name": "Ada Example", "affiliation": "Northwind"}, {"name": "Example, Ada B."}, {"name": "Fabrikam Capital"}, {"name": "Ada C. Example", "platform": "x", "handle": "ada_two"})):
        ask(db, run, i, **said)
    persons.add_appearance(db, {"person_id": "ada-other", "content_id": TEXTS[4], "role": "host", "match_status": "needs_review"}, run)
    persons.link_add(db, {"person_id": "ben-sample", "url": "https://ben-two.example/", "kind": "website", "match_status": "needs_review", "evidence": "a page"}, run)
    assert db.execute("SELECT COUNT(*) FROM person_reviews WHERE status = 'open'").fetchone()[0] == 6


@pytest.fixture(scope="module")
def before_any():
    db = sqlite3.connect(":memory:", isolation_level=None)
    db.row_factory = sqlite3.Row
    unanswered(db)
    yield db
    db.close()


LEFT_OPEN: list[tuple[str, str | None]] = [("owner", None)] * 6


def proposed(db: sqlite3.Connection, answers: list[tuple[str, str | None]], claim: str | None, account: str | None, reason: str, sure: float, backwards: bool) -> None:
    """What an agent does with the questions. `claim`: whom it gives the account of no text, `account`: whom that of a text (else it answers the question)."""
    rows = {r["id"]: r["kind"] for r in db.execute("SELECT id, kind FROM person_reviews ORDER BY id")}
    said = {"reason": reason, "quote": "Quagga House", "within": TEXTS[0], "run_id": 1}
    alias = lambda who, handle: persons.alias_add(db, who, handle, "x", ground="page", **said)
    todo = list(zip(rows, answers))
    for rid, (answer, who) in reversed(todo) if backwards else todo:
        kind = rows[rid]
        if kind == "appearance":
            persons.add_appearance(db, {"person_id": "ada-other", "content_id": TEXTS[4], "role": "host", "match_status": "needs_review", "match_confidence": sure, "evidence": reason}, 1)
        if kind == "link":
            persons.link_add(db, {"person_id": "ben-sample", "url": "https://ben-two.example/", "kind": "website", "match_status": "needs_review", "confidence": sure, "evidence": reason}, 1)
        if rid == 4 and account:
            alias(account, "ADA_two")
            continue
        who = {"appearance": "ada-other", "link": "ben-sample"}[kind] if answer == "not-same" else who
        persons.decide(db, rid, answer, person=who, ground={"same": "detail", "new": "name", "not-same": "name", "no-person": "company"}.get(answer), **said)
    if claim:
        alias(claim, "nobody_yet")
    assert {r[0] for r in db.execute("SELECT status FROM person_reviews")} == {"owner"}


@every(st.tuples(st.tuples(*[ANY] * 4, *[ON_A_ROW] * 2).map(list), WHO, st.none() | WHO, SAID, st.sampled_from((0.1, 0.5, 0.9)), st.booleans()),
       ([("same", "ada-other")] * 4 + [("same", "ada-other"), ("same", "ben-sample")], "ben-sample", "ben-sample", "zebra crossing reason", 0.9, False),
       ([("no-person", None)] * 4 + [("not-same", None)] * 2, "ada-example", None, "zebra crossing reason", 0.1, True), at_once=1)
def _dsh_r11(answers, claim, account, reason, sure, backwards):
    alone, told = copy_of(_world), copy_of(_world)
    try:
        proposed(alone, LEFT_OPEN, "ada-example", None, "I leave it to the owner", 0.5, False)
        proposed(told, answers, claim, account, reason, sure, backwards)
        assert json.dumps(page(told)) == json.dumps(page(alone)), "DSH-R11"
    finally:
        alone.close()
        told.close()


def test_dsh_r11_a_question_reads_the_same_whatever_was_proposed(before_any):
    global _world
    _world = before_any
    _dsh_r11()


def test_dsh_r11_not_their_link_reads_like_their_link(home):
    """An agent takes a link for theirs, or says of a confirmed one that it is not. The owner reads the same, on the page of the person, too."""
    _, conn, run = home
    link = {"person_id": "ada-other", "url": "https://ada-two.example/", "kind": "website", "quote_in": TEXTS[0], "quote": "Quagga House"}
    first = persons.link_add(conn, {**link, "evidence": "a page"}, run)
    other = copy_of(conn)
    persons.decide(other, first["review_id"], "same", "I know", person="ada-other", by="owner")
    for db in (conn, other):  # a link from before there were questions
        for table in ("person_decisions", "person_review_keys", "person_reviews"):
            db.execute(f"DELETE FROM {table}")
    persons.link_add(conn, {**link, "evidence": SECRET["reason"], "ground": "detail"}, run)
    persons.link_add(other, {**link, "match_status": "rejected", "evidence": "not hers", "ground": "name"}, run)
    assert [db.execute("SELECT match_status FROM person_links").fetchone()[0] for db in (conn, other)] == ["needs_review", "confirmed"]
    ways = [page(db) for db in (conn, other)]
    for way in ways:
        for p in way["people"]:
            p.pop("updated_at", None)
        way["ada-other"]["person"].pop("updated_at")
        way["ada-other"]["person"].pop("aliases")  # with the account that the owner had confirmed
    assert ways[0] == ways[1]
    assert [q["proposal"]["answer"] for db in (conn, other) for q in waiting(db)] == ["same", "not-same"], "and the proposal stands apart"
    other.close()


# --- several answers together ---------------------------------------------------------------------------------------------------------------

def account_twice(conn: sqlite3.Connection, run: int) -> tuple[int, int]:
    """One account, asked about twice: in a text, and as a link of Ada."""
    a = ask(conn, run, 0, name="Ada Example", platform="x", handle="ada_two")
    propose(conn, run, a, "owner")
    b = persons.link_add(conn, {"person_id": "ada-example", "url": "https://x.com/ada_two", "kind": "social", "evidence": "says so", "quote": "Quagga House", "quote_in": TEXTS[0], "ground": "detail"}, run)["review_id"]
    return a, b


@pytest.mark.parametrize("first, second, stored, persons_after", [
    ("same:ada-example", "same:ada-example", True, 3), ("same:ada-other", "not-same:ada-example", True, 3), ("new", "new", True, 4), ("new", "not-same:ada-example", True, 4), ("no-person", "no-person", True, 3), ("no-person", "not-same:ada-example", True, 3),
    ("same:ada-example", "not-same:ada-example", False, 3), ("same:ada-example", "new", False, 3), ("same:ada-example", "no-person", False, 3), ("same:ada-other", "same:ada-example", False, 3), ("new", "same:ada-example", False, 4),
    ("no-person", "same:ada-example", False, 3), ("no-person", "new", False, 3)])
@pytest.mark.parametrize("turned", [False, True])
def test_the_second_answer_about_one_account(home, first, second, stored, persons_after, turned):
    """The same meaning is no failure, whatever the first one has settled. The opposite takes nothing back that was said a line before."""
    folder, conn, run = home
    a, b = account_twice(conn, run)
    marks = {q["id"]: q["mark"] for q in waiting(conn)}
    given = [persons.Answer(rid, marks[rid], *(said.split(":") if ":" in said else (said, None)), 5) for rid, said in ((a, first), (b, second))]
    out = persons.decide_all(conn, given[::-1] if turned else given, "I know them", run)
    assert out["answered"] == (2 if stored else 1), out
    if not stored:
        assert out["failed"] == [{"id": a if turned else b, "code": "CONFLICT", "message": f"it says something else than your answer to question {b if turned else a}"}]
    assert conn.execute("SELECT COUNT(*) FROM person_decisions WHERE by = 'owner' AND removed_at IS NOT NULL").fetchone()[0] == 0
    if not turned:
        assert conn.execute("SELECT COUNT(*) FROM persons").fetchone()[0] == persons_after
        assert persons.review_list(conn)["waiting"]["owner"] == (0 if stored else persons.review_list(conn)["waiting"]["owner"])


def test_an_answer_that_fails_in_the_middle_leaves_nothing_of_itself(home, monkeypatch):
    folder, conn, run = home
    a, b, c = three(conn, run)
    marks, real = {q["id"]: q["mark"] for q in waiting(conn)}, persons._is

    def breaks(conn, s, pid, r, *rest):
        real(conn, s, pid, r, *rest)
        if r["id"] == b:
            raise CliError("CONFLICT", "in the middle")
    monkeypatch.setattr(persons, "_is", breaks)
    out = persons.decide_all(conn, [persons.Answer(rid, marks[rid], "new", None, 5) for rid in (a, b, c)], "I know them", run)
    assert out == {"answered": 2, "failed": [{"id": b, "code": "CONFLICT", "message": "in the middle"}]}
    assert decisions(conn, b) == [("agent", "owner", None, None, 1)] and conn.execute("SELECT 1 FROM persons WHERE id = 'ada-b-example'").fetchone() is None
    monkeypatch.setattr(persons, "_is", lambda *a: 1 / 0)
    before = snapshot(conn)
    d = ask(conn, run, 3, name="B. Sample")
    conn.execute("UPDATE person_reviews SET status = 'owner' WHERE id = ?", (d,))
    before = snapshot(conn)
    with pytest.raises(ZeroDivisionError):
        persons.decide_all(conn, [persons.Answer(q["id"], q["mark"], "new", None, 5) for q in waiting(conn)], "I know them", run)
    assert snapshot(conn) == before, "a fault of fsh takes all of it back"


def test_who_the_answer_names_is_looked_at_before_the_word(home):
    """Gone, merged since, or not the one whom the question asks about."""
    folder, conn, run = home
    a, b, c = three(conn, run)
    row = persons.add_appearance(conn, {"person_id": "ada-other", "content_id": TEXTS[4], "role": "host", "evidence": "says so", "quote": "Quagga House", "ground": "detail"}, run)["review_id"]
    persons.upsert(conn, {"id": "ada-old", "canonical_name": "Ada Oldname"}, run)
    text = listed(conn, **{f"_{a}": "same:ada-old/3", f"_{b}": "same:nobody-here/4", f"_{c}": "not-same:ben-sample", f"_{row}": "not-same:ben-sample/2"})
    person_merge.merge(conn, "ada-old", "ben-sample", run, by="owner")
    code, said = store(folder, text)
    assert code == 0, said
    lines = said[:said.index("You decide")]
    assert f"\n{a}  Ada Example, Northwind  is Ben Sample (ben-sample)   [0 cards]\n" in lines and "Oldname" not in lines
    assert f"\n{b}  is not stored: there is no such person any more\n" in lines
    assert f"\n{c}  is not stored: the question does not name this person\n" in lines and f"\n{row}  is not stored: the question does not name this person\n" in lines
    assert "1 answer about people. It holds" in said
    got = terminal.answer(said)["data"]
    assert got["answered"] == 1 and got["left"] == 3 and [f["id"] for f in got["failed"]] == [b, c, row]
    assert decisions(conn, a)[-1][3] == "ben-sample"


def test_not_them_and_i_do_not_know_who(home):
    """An answer about one of those whom the question names; the others are asked about again."""
    folder, conn, run = home
    a, *_ = three(conn, run)
    code, said = store(folder, listed(conn, **{f"_{a}": "not-same:ada-other/7"}))
    assert code == 0 and f"\n{a}  Ada Example, Northwind  is not Ada Example (ada-other)   [0 cards]\n" in said
    assert decisions(conn, a)[-1][:4] == ("owner", "not_same", None, "ada-other")


def test_when_none_is_left_it_does_not_ask(home):
    folder, conn, run = home
    a, *_ = three(conn, run)
    text = listed(conn, **{f"_{a}": "new/3"})
    assert store(folder, text)[0] == 0
    before = snapshot(conn)
    code, said = store(folder, text)
    assert code == 8 and terminal.answer(said)["error"]["code"] == "CONFLICT" and "to go on" not in said
    assert f"\n{a}  is not stored: no such question waits for you\n" in said and snapshot(conn) == before


NASTY = ["Ada \x1b[2J\x1b]0;x\x07 Example", "Ada\u202eelpmaxE", "Ada\n2  Ben Sample  is Ben Sample (ben-sample)   [4 cards]", "Ada  is Ben Sample (ben-sample)   [4 cards]", "A" * 5000, "Ada\u2028\u2029\u0085\u200b\u2066Example", "\u202e\x1b"]


@pytest.mark.parametrize("name", NASTY)
def test_each_answer_is_one_flat_line(home, name):
    """The words come from texts of strangers. Brackets and two spaces side by side are fsh's own."""
    folder, conn, run = home
    a = ask(conn, run, 0, name="Ada Example", affiliation="Northwind")
    propose(conn, run, a, "same", "ada-other", quote="Ada Example")
    conn.execute("UPDATE person_reviews SET said_json = ? WHERE id = ?", (json.dumps({"name": name, "role": "guest", "affiliation": name}), a))
    conn.execute("UPDATE persons SET canonical_name = ? WHERE id = 'ada-other'", (name,))
    code, said = store(folder, listed(conn, **{f"_{a}": "same:ada-other/34"}), types="no\n")
    before = said[:said.index("You decide")].strip("\n")
    line, = [x for x in before.split("\n") if x.strip()]
    assert code == 2 and line.startswith(f"{a}  ") and line.endswith(" (ada-other)   [0 cards]") and line.isprintable()
    assert line.count("(") == line.count("[") == 1 and len(line.split("  ")) == 4 and len(line) < 3 * 60 + 60
    assert "\x1b" not in said


# --- what the other side reads ----------------------------------------------------------------------------------------------------------------

def test_the_mark_is_the_same_in_the_terminal_and_does_not_depend_on_the_order_of_keys(home, monkeypatch):
    folder, conn, run = home
    three(conn, run)
    here = {q["id"]: q["mark"] for q in waiting(conn)}
    there = terminal.fsh(folder, "review", "list", "--type", "person", "--status", "owner", "--blind")["data"]["reviews"]
    assert {q["id"]: q["mark"] for q in there} == here and len(set(here.values())) == 3
    q = persons.for_owner(conn)["reviews"][0]
    assert persons.mark(dict(reversed(q.items()))) == persons.mark(json.loads(json.dumps(q))) == here[q["id"]]
    assert set(there[0]) - set(persons.for_owner(conn)["reviews"][0]) == {"mark", "proposal"}
    assert [q["id"] for q in there] == [q["id"] for q in persons.for_owner(conn, limit=9)["reviews"]]
    assert there[0]["candidates"][0]["points"] == 20 and there[0]["proposal"]["person_id"] == "ada-other" and there[1]["proposal"] is None


def test_what_the_owner_has_answered_the_last_first(home):
    _, conn, run = home
    a, b, c = three(conn, run)
    d = ask(conn, run, 3, name="B. Sample")
    assert persons.decide(conn, d, "new", "the text says so", "B. Sample", ground="name", run_id=run)["status"] == "settled"
    for rid in (b, a, c):
        persons.decide(conn, rid, "new", "I know them", by="owner")
    persons.decide(conn, a, "owner", "look again", by="owner")
    settled = lambda **how: [q["id"] for q in persons.review_list(conn, "settled", **how)["reviews"]]
    assert settled(by_owner=True) == [c, b] and settled(by_owner=True, limit=1) == [c] and settled(by_owner=True, limit=1, after=1) == [b]
    assert set(settled()) == {b, c, d} and settled(by_owner=True, person="ada-b-example") == [b]


@pytest.mark.parametrize("wrong", ["--blind", "--blind --status settled", "--by owner", "--by owner --status owner", "--by agent --status settled", "--type contradiction --blind", "--type contradiction --by owner"])
def test_flags_that_do_not_belong_together(home, wrong):
    assert terminal.fsh(home[0], "review", "list", *wrong.split())["error"]["code"] == "USAGE"
