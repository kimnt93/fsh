"""`fsh persons review` in a real terminal: what the owner sees before and after their answer, what each key does, and how the audit counts it. The home folder
is a temporary one, and every person and account is invented."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest

from fsh.core import audit, migrations, person_merge, persons, runs, user_cli
from fsh.core.db import connect
from fsh.core.output import CliError
from tests.integration import terminal

TEXTS = [f"podcast:one:{i}" for i in range(6)]
SECRET = {"reason": "zebra crossing reason", "quote": "Quagga House"}  # words of the agent that stand nowhere else on the screen
ASK, KEEP = "Your answer: ", "Enter keeps your answer: "


def world(conn: sqlite3.Connection, model: str | None = "model-one") -> int:
    """Two people of one name, six texts, and the run of an agent."""
    run = runs.start_run(conn, "person-matcher", "review", "claude-code", model or "x")
    if model is None:
        conn.execute("UPDATE agent_runs SET model = NULL WHERE id = ?", (run,))
    conn.execute("INSERT INTO sources (id, platform, kind, title) VALUES ('podcast:show:one', 'podcast', 'show', 'One')")
    conn.executemany("INSERT INTO contents (id, platform, content_type, title, source_id, process_status) VALUES (?, 'podcast', 'episode', ?, 'podcast:show:one', 'new')", [(c, f"Title {i} Quagga House") for i, c in enumerate(TEXTS)])
    persons.upsert(conn, {"id": "ada-example", "canonical_name": "Ada Example", "affiliation": "Fabrikam"}, run)
    persons.upsert(conn, {"id": "ada-other", "canonical_name": "Ada Example", "affiliation": "Contoso", "external_ids": {"openalex": "A2"}}, run)
    persons.upsert(conn, {"id": "ben-sample", "canonical_name": "Ben Sample"}, run)
    return run


def ask(conn: sqlite3.Connection, run: int, i: int, **said: Any) -> int:
    return int(persons.match(conn, run, given=[{"content_id": TEXTS[i], "role": "guest", **said}])[0]["review_id"])


def propose(conn: sqlite3.Connection, run: int, rid: int, answer: str, who: str | None = None, ground: str | None = None, quote: str = "Quagga House") -> dict[str, Any]:
    return persons.decide(conn, rid, answer, SECRET["reason"], quote, person=who, ground=ground or {"same": "detail", "new": "name", "not-same": "name", "no-person": "company", "owner": None}[answer], run_id=run)


@pytest.fixture
def home(tmp_path):
    conn = connect(tmp_path / "knowledge.db")
    migrations.migrate(conn)
    run = world(conn)
    yield tmp_path, conn, run
    conn.close()


def review(folder: Path, *steps: tuple[str, str], argv: tuple[str, ...] = (), **how: Any) -> tuple[str, dict]:
    text, got = terminal.talk(folder, "persons", "review", *argv, steps=[("to go on", "people\n"), *steps], **how)
    return text, got["data"] if got else {}


def decisions(conn: sqlite3.Connection, rid: int) -> list[tuple]:
    return [tuple(r) for r in conn.execute("SELECT by, answer, proposed, person_id, removed_at IS NULL FROM person_decisions WHERE review_id = ? ORDER BY id", (rid,))]


def snapshot(conn: sqlite3.Connection) -> list[list[tuple]]:
    return [[tuple(r) for r in conn.execute(f"SELECT * FROM {t} ORDER BY 1, 2")] for t in ("person_decisions", "person_reviews", "mentions", "person_appearances", "persons", "agent_runs")]


# --- hidden until the owner has answered ---------------------------------------------------------------------------------------

def test_the_screen_holds_no_word_of_the_proposal_before_the_owner_has_answered(home):
    """The same question twice, once with a proposal and once with none: up to the owner's key the terminal gets the same bytes."""
    folder, conn, run = home
    rid = ask(conn, run, 0, name="Ada Example")
    persons.decide(conn, rid, "owner", "zebra crossing reason", run_id=run)
    alone, _ = review(folder, (ASK, "q\n"))
    conn.execute("DELETE FROM person_decisions")
    conn.execute("UPDATE person_reviews SET status = 'open'")
    propose(conn, run, rid, "same", "ada-other")
    text, got = review(folder, (ASK, "n\n"), (KEEP, "\n"))
    before, after = text.split("Enter keeps your answer", 1)[0].split("The agent said: ")
    until = lambda t: t[:t.index(ASK) + len(ASK)]
    assert until(text) == until(alone), "a proposal changes nothing on the screen"
    for word in ("zebra", "detail", "agent said", "proposed", "same person"):
        assert word not in until(text), word
    assert "the same person, Ada Example (ada-other). detail: zebra crossing reason [Quagga House]" in after
    assert got["answered"] == 1 and got["left"] == 0
    assert decisions(conn, rid)[-1][:2] == ("owner", "new")


@pytest.mark.parametrize("way", ["appearance", "link", "account", "not their link"])
def test_nor_what_an_agent_claims_with_a_row_or_an_account(home, way):
    """There the claim also stands in the evidence, in the reason of the question, and in a candidate for whom nothing else speaks."""
    folder, conn, run = home
    said = {"evidence": SECRET["reason"], "quote": "Quagga House", "ground": "detail"}
    if way == "appearance":
        rid = persons.add_appearance(conn, {"person_id": "ada-other", "content_id": TEXTS[0], "role": "guest", **said}, run)["review_id"]
    elif way == "link":
        rid = persons.link_add(conn, {"person_id": "ada-other", "url": "https://x.com/ada_two", "kind": "social", "quote_in": TEXTS[0], **said}, run)["review_id"]
    elif way == "account":
        rid = persons.alias_add(conn, "ben-sample", "ada_two", "x", run_id=run, reason=SECRET["reason"], quote="Quagga House", within=TEXTS[0], ground="page")["review_id"]
    else:
        lid = persons.link_add(conn, {"person_id": "ada-other", "url": "https://x.com/ada_two", "kind": "social", "evidence": "a page"}, run)
        persons.decide(conn, lid["review_id"], "same", "I know", person="ada-other", by="owner")
        for table in ("person_decisions", "person_review_keys", "person_reviews"):
            conn.execute(f"DELETE FROM {table}")
        rid = persons.link_add(conn, {"person_id": "ada-other", "url": "https://x.com/ada_two", "kind": "social", "match_status": "rejected", "quote_in": TEXTS[0], **said, "ground": "name"}, run)["review_id"]
    assert conn.execute("SELECT status FROM person_reviews WHERE id = ?", (rid,)).fetchone()[0] == "owner"
    text, _ = review(folder, (ASK, "q\n"))
    for word in ("zebra", "detail", "proposed", "not theirs", "confirmed", "needs_review", "Ben Sample" if way == "account" else "zebra"):
        assert word not in text, word
    listed = json.dumps(persons.for_owner(conn, limit=9))
    assert "zebra" not in listed and "decisions" not in listed and '"status"' not in listed


def test_words_of_a_source_cannot_move_the_cursor(home):
    folder, conn, run = home
    ask(conn, run, 0, name="Ada Example", affiliation="Fabrikam \x1b[2J\u202e Inc\nEnter: x")
    conn.execute("UPDATE person_reviews SET status = 'owner'")
    text, _ = review(folder, (ASK, "q\n"))
    assert "\x1b" not in text and "\u202e" not in text and "Fabrikam" in text and "\nEnter: x" not in text


# --- the keys --------------------------------------------------------------------------------------------------------------------------

def test_ppl_r7_each_key_of_a_question_about_a_text(home):
    folder, conn, run = home
    asked = [ask(conn, run, i, name=name) for i, name in enumerate(["Ada Example", "A. Example", "Example, Ada B.", "Fabrikam Capital", "Ada C. Example", "Ada D. Example"])]
    for rid in asked:
        conn.execute("UPDATE person_reviews SET status = 'owner' WHERE id = ?", (rid,))
    text, got = review(folder, (ASK, "2\n"), (ASK, "n\n"), (ASK, "m\n"), ("Who?", "nobody here\n"), ("Who?", "ben\n"), ("Number", "1\n"), (ASK, "f\n"), (ASK, "\n"), (ASK, "x\n"), (ASK, "7\n"), (ASK, "s\n"), (ASK, "q\n"))
    assert [decisions(conn, r)[-1][1] if decisions(conn, r) else None for r in asked] == ["same", "new", "same", "no_person", "owner", None]
    assert [decisions(conn, r)[-1][3] for r in asked[:3]] == ["ada-other", "a-example", "ben-sample"]
    assert all(d[0] == "owner" for r in asked for d in decisions(conn, r))
    assert got["answered"] == 4 and got["left"] == 2 and got["median_seconds"] >= 0 and got["minutes_last_7_days"] >= 0
    assert text.count("That is none of the keys.") == 3, "an empty Enter, `x` where no row is asked about, and a number too high"
    assert {r[0] for r in conn.execute("SELECT seconds IS NOT NULL FROM person_decisions")} == {1}
    # What was left open comes last the next time, and it is asked again.
    text, _ = review(folder, (ASK, "q\n"))
    assert f"question {asked[5]}, 2 to go" in text


def test_x_says_that_a_page_is_not_theirs(home):
    folder, conn, run = home
    got = persons.link_add(conn, {"person_id": "ada-example", "url": "https://x.com/ada_two", "kind": "social", "evidence": "it looks so", "quote": "ada_two", "ground": "page"}, run)
    review(folder, (ASK, "x\n"), (KEEP, "\n"))
    assert decisions(conn, got["review_id"])[-1][:4] == ("owner", "not_same", None, "ada-example")
    assert conn.execute("SELECT match_status FROM person_links").fetchone()[0] == "rejected"


def test_after_the_agents_answer_the_owner_may_change_theirs(home):
    folder, conn, run = home
    rid = ask(conn, run, 0, name="Ada Example")
    propose(conn, run, rid, "same", "ada-other")
    review(folder, (ASK, "1\n"), (KEEP, "s\n"), (KEEP, "2\n"))
    assert conn.execute("SELECT person_id FROM mentions").fetchone()[0] == "ada-other"
    assert [(d[1], d[3], d[4]) for d in decisions(conn, rid)] == [("owner", "ada-other", 0), ("same", "ada-example", 0), ("same", "ada-other", 1)]
    assert [r[0] is None for r in conn.execute("SELECT seconds FROM person_decisions WHERE by = 'owner' ORDER BY id")] == [False, True], "the change is no second case"
    assert audit.answers_of_agents(conn)["model-one"]["same"]["wrong"] == 0


def test_an_answer_that_agrees_shows_nothing_more(home):
    folder, conn, run = home
    propose(conn, run, ask(conn, run, 0, name="Ada Example"), "same", "ada-other")
    text, got = review(folder, (ASK, "2\n"))
    assert "The agent said" not in text and got["answered"] == 1


def test_one_answer_settles_a_second_question_and_it_is_not_asked(home):
    folder, conn, run = home
    first = ask(conn, run, 0, name="Ada Example", platform="x", handle="ada_two")
    second = persons.link_add(conn, {"person_id": "ada-example", "url": "https://x.com/ada_two", "kind": "social", "evidence": "it looks so"}, run)["review_id"]
    conn.execute("UPDATE person_reviews SET status = 'owner'")
    _, got = review(folder, (ASK, "1\n"))
    assert got["answered"] == 1 and got["left"] == 0 and {conn.execute("SELECT status FROM person_reviews WHERE id = ?", (r,)).fetchone()[0] for r in (first, second)} == {"settled"}


def test_the_order_of_the_questions(home):
    """What was left open before comes last; then the most cards; then mention, appearance, link; then the number."""
    _, conn, run = home
    link = persons.link_add(conn, {"person_id": "ada-example", "url": "https://x.com/ada_two", "kind": "social", "evidence": "a page"}, run)["review_id"]
    row = persons.add_appearance(conn, {"person_id": "ada-example", "content_id": TEXTS[5], "role": "host"}, run)["review_id"]
    left, one, two, cited = (ask(conn, run, i, name=n) for i, n in enumerate(["Ada Example", "A. Example", "Ada B. Example", "Ada C. Example"]))
    conn.execute("UPDATE person_reviews SET status = 'owner'")
    persons.decide(conn, left, "owner", "later", by="owner")
    conn.execute("INSERT INTO knowledge_cards (id, card_version, kind, domain, category, subject, claim, conditions_json, instruments_json, regime_json, terms_json, aliases_json, entities_json, numbers_json, evidence_level, transformer_version, produced_by) "
                 "VALUES (1, 1, 'rule', 'trading_strategy', 'trade_management', 's', 'c', '[]', '[]', '[]', json_array('gap'), '[]', '[]', '{}', 'claimed', 't', 'p')")
    conn.execute("INSERT INTO content_segments (content_id, seq, kind, locator_json, text) VALUES (?, 0, 'text', '{}', 'words')", (TEXTS[3],))
    conn.execute("INSERT INTO card_citations (card_id, content_id, segment_seq, quote) VALUES (1, ?, 0, 'words')", (TEXTS[3],))
    got = persons.for_owner(conn, limit=9)
    assert [q["id"] for q in got["reviews"]] == [cited, one, two, row, link, left] and got["waiting"] == 6 and got["reviews"][0]["cards"] == 1


# --- nothing is stored ------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("last", ["\x03", "\x04", "q\n", "zz\n", "\n", "hang up"])
def test_a_question_that_was_not_answered_changes_nothing(home, last):
    folder, conn, run = home
    propose(conn, run, ask(conn, run, 0, name="Ada Example"), "same", "ada-other")
    before = snapshot(conn)
    if last == "hang up":
        terminal.talk(folder, "persons", "review", steps=[("to go on", "people\n"), (ASK, "1")], hang_up=True)
    else:
        review(folder, (ASK, last), *([(ASK, "q\n")] if last in ("zz\n", "\n") else []))
    assert snapshot(conn) == before


def test_ppl_r4_without_a_terminal_nothing_is_decided(home):
    """No pipe, option or variable takes the place of the terminal, also not for `--confirm`."""
    folder, conn, run = home
    aid = persons.add_appearance(conn, {"person_id": "ada-example", "content_id": TEXTS[0], "role": "guest"}, run)["appearance_id"]
    propose(conn, run, ask(conn, run, 1, name="Ada Example"), "same", "ada-other")
    before = snapshot(conn)
    ways = (("--confirm", str(aid)), ("--reject", str(aid)), ("--reassign", str(aid), "--to", "ada-other"))
    for how, some in ((dict(stdin=False), ways), (dict(stdout=False), ways[:1]), (dict(stdin=False, stdout=False), ways[:1])):
        for by_hand in some:
            got = terminal.fsh(folder, "persons", "review", *by_hand, types="people\n", FSH_YES="1", FSH_BY="owner", **how)
            assert got["ok"] is False and got["error"]["code"] == "USAGE", f"{how} {by_hand}"
        got = terminal.fsh(folder, "persons", "review", types="people\n1\n", FSH_YES="1", **how)
        assert got["ok"] and len(got["data"]["reviews"]) == 1 and "zebra" not in json.dumps(got)
    for typed in ("yes\n", "\n", "\x04"):
        got = terminal.fsh(folder, "persons", "review", "--confirm", str(aid), types=typed)
        assert got["ok"] is False and got["error"]["code"] == "USAGE", typed
    assert snapshot(conn) == before
    got = terminal.fsh(folder, "persons", "review", "--confirm", str(aid), types="people\n")
    assert got["ok"] and conn.execute("SELECT match_status FROM person_appearances WHERE id = ?", (aid,)).fetchone()[0] == "confirmed"
    assert conn.execute("SELECT by FROM person_decisions ORDER BY id DESC").fetchone()[0] == "owner"


def test_a_question_that_has_changed_since_it_was_shown_is_not_answered(home):
    _, conn, run = home
    rid = ask(conn, run, 0, name="Ada Example")
    propose(conn, run, rid, "same", "ada-other")
    shown = persons.for_owner(conn)["reviews"][0]
    before = snapshot(conn)
    persons.upsert(conn, {"id": "ada-third", "canonical_name": "Ada Example"}, run)
    persons.match(conn, run, content_id=TEXTS[0])
    ask(conn, run, 1, name="Ada Example")
    with pytest.raises(CliError, match="has changed"):
        persons.decide(conn, rid, "same", "r", person="ada-example", by="owner", seconds=1, shown=shown)
    assert snapshot(conn)[0] == before[0]
    person_merge.merge(conn, "ada-other", "ada-example", None, "owner")
    now = persons.for_owner(conn)["reviews"][0]
    persons.decide(conn, rid, "same", "r", person="ada-example", by="owner", seconds=1, shown=now)
    with pytest.raises(CliError, match="has changed"):
        persons.decide(conn, rid, "new", "r", by="owner", seconds=1, shown=now)


def test_the_time_is_that_of_a_clock_that_only_goes_on_and_300_seconds_at_most(home, monkeypatch, capsys):
    _, conn, run = home
    first, second = ask(conn, run, 0, name="Ada Example"), ask(conn, run, 1, name="A. Example")
    conn.execute("UPDATE person_reviews SET status = 'owner'")
    ticks, keys = iter([1000.0, 1012.9, 5000.0, 9000.0]), iter(["1", "n"])
    monkeypatch.setattr(user_cli.time, "monotonic", lambda: next(ticks))
    monkeypatch.setattr("builtins.input", lambda _="": next(keys))
    got = user_cli._ask_owner(conn)
    assert [tuple(r) for r in conn.execute("SELECT review_id, seconds FROM person_decisions ORDER BY id")] == [(first, 12), (second, 300)]
    assert got == {"answered": 2, "left": 0, "wait_for_an_agent": 0, "median_seconds": 156, "minutes_last_7_days": 5.2}
    conn.execute("UPDATE person_decisions SET created_at = '2020-01-01T00:00:00Z' WHERE review_id = ?", (second,))
    assert persons.owner_seconds(conn, "2021-01-01T00:00:00Z") == 12


# --- how good the answers of agents are ------------------------------------------------------------------------------------------------------

def judge(conn: sqlite3.Connection, rid: int, answer: str, who: str | None = None, seconds: int | None = 5) -> None:
    persons.decide(conn, rid, answer, "I know them", person=who, by="owner", seconds=seconds)


def test_ppl_r9_what_is_a_case_and_what_is_right(home):
    _, conn, run = home
    asked = [ask(conn, run, i, name=n) for i, n in enumerate(["Ada Example", "A. Example", "Ada B. Example", "Ada C. Example", "Fabrikam Capital", "Ada D. Example"])]
    propose(conn, run, asked[0], "same", "ada-other")
    propose(conn, run, asked[1], "new")
    propose(conn, run, asked[2], "same", "ada-example")
    propose(conn, run, asked[3], "owner")  # left to the owner: no answer to count
    propose(conn, run, asked[4], "no-person")
    propose(conn, run, asked[5], "same", "ada-example")
    assert audit.answers_of_agents(conn) == {}
    judge(conn, asked[0], "same", "ada-example")
    judge(conn, asked[1], "new")
    judge(conn, asked[2], "owner")  # not answered yet
    judge(conn, asked[3], "new")
    judge(conn, asked[4], "no-person")
    judge(conn, asked[5], "same", "ada-example", seconds=None)  # not answered in `fsh persons review`, where the proposal is hidden
    got = audit.answers_of_agents(conn)
    never = {"shows_more_than_95_percent": False, "read_at": None}
    assert got == {"model-one": {"same": {"judged": 1, "wrong": 1, **never, "by_ground": {"detail": {"judged": 1, "wrong": 1}}}, "new": {"judged": 1, "wrong": 0, **never, "by_ground": {"name": {"judged": 1, "wrong": 0}}},
                                 "no-person": {"judged": 1, "wrong": 0, **never, "by_ground": {"company": {"judged": 1, "wrong": 0}}}}}
    # Whom two records mean is asked as it is now: after a merge both have named one person, and after its undo they have not.
    done = person_merge.merge(conn, "ada-other", "ada-example", None, "owner")
    assert audit.answers_of_agents(conn)["model-one"]["same"]["wrong"] == 0
    person_merge.undo(conn, done["merge_id"], None, "owner")
    assert audit.answers_of_agents(conn)["model-one"]["same"]["wrong"] == 1
    # A second answer of the owner is compared, and is no second case.
    judge(conn, asked[0], "same", "ada-other")
    assert audit.answers_of_agents(conn)["model-one"]["same"] == {"judged": 1, "wrong": 0, **never, "by_ground": {"detail": {"judged": 1, "wrong": 0}}}
    assert audit.run(conn)["people_review"]["agents"]["model-one"]["new"]["judged"] == 1


def test_a_run_without_a_model_and_an_answer_from_before(tmp_path):
    from tests.integration.old_answers import by_an_agent
    conn = connect(tmp_path / "knowledge.db")
    migrations.migrate(conn)
    run = world(conn, model=None)
    old, new = ask(conn, run, 0, name="Ada Example"), ask(conn, run, 1, name="A. Example")
    by_an_agent(conn, old, "same", "ada-other", run_id=run)
    propose(conn, run, new, "new")
    judge(conn, old, "same", "ada-other")
    judge(conn, new, "new")
    assert {m: list(k) for m, k in audit.answers_of_agents(conn).items()} == {"not stated": ["new"]}, "nobody knows whose the old answers were"
    conn.close()
