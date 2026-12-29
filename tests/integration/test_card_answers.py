"""DSH-R12: what the owner has said of cards on the page of the dashboard, `fsh review decide --type sample --answers`, and the cards as `review list --type sample` gives
them to the page. On the real tables and in a real terminal; every card is invented."""

from __future__ import annotations

import json
from typing import Any

import pytest
from hypothesis import strategies as st

from fsh.core import cards, drift, user_cli
from fsh.core.caller import MARKS
from fsh.core.output import CliError
from logic.every import every
from tests.integration import terminal
from tests.integration.sample_world import V, samples

TABLES = ("sample_answers", "sample_cards", "skill_versions", "agent_runs", "knowledge_cards", "card_citations")


@pytest.fixture
def world(tmp_path):
    with samples(tmp_path / "knowledge.db") as w:
        yield tmp_path, w


def listed(w: Any, **said: str) -> str:
    return " ".join(f"{n[1:]}.{drift.shown(w.conn, int(n[1:]))['mark']}={a}" for n, a in said.items())


def store(folder: Any, text: str, types: str = "cards\n", **how: Any) -> tuple[int, str]:
    return terminal.run(folder, "review", "decide", "--type", "sample", "--answers", text, types=types, **how)


def everything(w: Any) -> list[Any]:
    return [w.rows(t) for t in TABLES]


# --- who and which word -----------------------------------------------------------------------------------

def test_dsh_r12_three_answers_and_the_word(world):
    folder, w = world
    a, b, c, d = w.sampled(4)
    code, text = store(folder, listed(w, **{f"_{a}": "right/40", f"_{b}": "wrong:condition/9", f"_{c}": "unclear"}))
    assert code == 0 and terminal.answer(text)["data"] == {"answered": 3, "failed": [], "left": 1}, text
    for n, says in ((a, "is right"), (b, "is wrong: a condition is missing or was added"), (c, "cannot be judged by its quote")):
        card = drift.shown(w.conn, n)["card"]
        assert f"\n{n}  {card['subject']}: {card['claim'][:40]}" in text and f"  {says}\n" in text
    assert "3 answers about cards" in text and V not in text
    assert [tuple(r) for r in w.conn.execute("SELECT number, by, answer, cause, seconds, skill_version FROM sample_answers ORDER BY id")] == [(a, "owner", "right", None, 40, None), (b, "owner", "wrong", "condition", 9, None), (c, "owner", "unclear", None, None, None)]
    assert tuple(w.conn.execute("SELECT skill, goal, harness, outcome FROM agent_runs ORDER BY id DESC").fetchone()) == ("finsocnet-cli", "review decide --type sample", "manual", "success")
    assert drift.for_owner(w.conn) == [d]


NOT_THE_OWNER = {"a pipe before it": {"stdin": False}, "a pipe behind it": {"stdout": False}, **{f"the mark {m}": {m: "1"} for m in MARKS}, "below claude": {"below": "claude"}, "below codex": {"below": "codex"},
                 **{f"the word {w!r}": {"types": w} for w in ("people\n", "Cards\n", "cards 1\n", "card\n", "y\n", "\n", "\x04", "\x03")}}


@pytest.mark.parametrize("who", NOT_THE_OWNER)
def test_dsh_r12_nobody_else_and_no_other_word(world, who):
    folder, w = world
    a, b = w.sampled(2)
    how: dict[str, Any] = {**NOT_THE_OWNER[who]}
    if "below" in how:
        how["below"] = folder / "bin" / how["below"]
    text, before = listed(w, **{f"_{a}": "right/40", f"_{b}": "wrong:quote"}), everything(w)
    code, said = store(folder, text, **how)
    assert code == 2 and terminal.answer(said)["error"]["code"] == "USAGE" and everything(w) == before, "DSH-R12: 0 stored, and no run"
    if "types" not in how:
        assert "gaps" not in said and "changed since" not in said, "it says nothing about the store"


def test_dsh_r12_a_word_that_was_pasted_with_the_command_does_not_count(world):
    folder, w = world
    (a,) = w.sampled(1)
    text, before = listed(w, **{f"_{a}": "right"}), everything(w)
    with terminal.Terminal(folder, "review", "decide", "--type", "sample", "--answers", text) as t:
        t.type("cards\n")
        t.wait_for("to go on")
        t.type("no\n")
        code, said = t.end()
    assert code == 2 and "the name was not typed" in said and everything(w) == before


# --- the card as the page has shown it --------------------------------------------------------------------

CHANGES = {
    "nothing": lambda w, card, n: None,
    "its claim": lambda w, card, n: w.conn.execute("UPDATE knowledge_cards SET claim = claim || ' now' WHERE id = ?", (card,)),
    "its conditions": lambda w, card, n: w.conn.execute("UPDATE knowledge_cards SET conditions_json = '[\"only on Mondays\"]' WHERE id = ?", (card,)),
    "it was retired": lambda w, card, n: cards.retire_card(w.conn, card, "it looks wrong", w.run) if w.status(card) == "active" else None,
    "the title of its text": lambda w, card, n: w.conn.execute("UPDATE contents SET title = 'Another title' WHERE id = (SELECT content_id FROM card_citations WHERE card_id = ? ORDER BY id LIMIT 1)", (card,)),
    "a second quote": lambda w, card, n: w.quote(card, V),  # it changes no word that was shown
    "a session has judged it": lambda w, card, n: w.agent(n, "wrong") if n in drift.for_judge(w.conn) else None,
    "another card": lambda w, card, n: w.card(),
}
SAID = ("right", "unclear", "wrong:quote", "wrong:condition", "wrong:person", "wrong:worthless")


@every(st.tuples(st.lists(st.tuples(st.sampled_from(sorted(CHANGES)), st.integers(0, 2)), max_size=3), st.lists(st.sampled_from(SAID), min_size=3, max_size=3)),
       *(([(change, 0)], ["right", "wrong:quote", "unclear"]) for change in CHANGES), at_once=1, steps=10)
def test_dsh_r12_an_answer_counts_for_the_card_as_it_was_shown(changes, said):
    with samples() as w:
        numbers = w.sampled(3)
        saw = {n: drift.shown(w.conn, n) for n in numbers}
        given = [drift.Answer(n, saw[n]["mark"], *(s.split(":") if ":" in s else (s, None)), 5) for n, s in zip(numbers, said)]
        now = lambda n: [tuple(w.conn.execute("SELECT subject, claim, conditions_json, numbers_json, invalidation, status FROM knowledge_cards WHERE id = ?", (saw[n]["card"]["id"],)).fetchone()), {**drift.shown(w.conn, n), "mark": ""}]  # noqa: E731
        before = {n: now(n) for n in numbers}
        for change, i in changes:
            CHANGES[change](w, saw[numbers[i]]["card"]["id"], numbers[i])
        same = {n for n in numbers if now(n) == before[n]}
        out = drift.answer_all(w.conn, given, w.run)
        stored = {r[0]: (r[1], r[2]) for r in w.conn.execute("SELECT number, answer, cause FROM sample_answers WHERE by = 'owner'")}
        assert set(stored) == same and out["answered"] == len(same) and {f["id"] for f in out["failed"]} == set(numbers) - same, f"DSH-R12: after {changes}"
        assert all(stored[a.number] == (a.answer, a.cause) for a in given if a.number in same)


def test_dsh_r12_a_card_that_changes_while_the_terminal_waits_for_the_word(world):
    folder, w = world
    a, b = w.sampled(2)
    with terminal.Terminal(folder, "review", "decide", "--type", "sample", "--answers", listed(w, **{f"_{a}": "right/3", f"_{b}": "right/4"})) as t:
        t.wait_for("to go on")
        CHANGES["its claim"](w, drift.shown(w.conn, a)["card"]["id"], a)
        t.type("cards\n")
        code, text = t.end()
    assert code == 0 and terminal.answer(text)["data"] == {"answered": 1, "failed": [{"id": a, "code": "CONFLICT", "message": "the card has changed since you saw it"}], "left": 1}
    assert [r[0] for r in w.conn.execute("SELECT number FROM sample_answers")] == [b]


def test_a_card_that_was_not_drawn_for_the_owner_is_not_theirs_to_judge(world):
    """Its mark would say that a session has a card which they do not."""
    _, w = world
    (a,) = w.sampled(1)
    w.conn.execute("UPDATE sample_cards SET for_owner = 0")
    out = drift.answer_all(w.conn, [drift.Answer(a, drift.shown(w.conn, a)["mark"], "right")], w.run)
    assert out == {"answered": 0, "failed": [{"id": a, "code": "CONFLICT", "message": "no such card waits for you"}]}


# --- the form of a list (C19) -----------------------------------------------------------------------------

def one(part: str) -> tuple | None:
    """C19 read a second time, without a pattern."""
    def number(text: str, most: int) -> bool:
        return bool(text) and set(text) <= set("0123456789") and (text == "0" or text[0] != "0") and int(text) <= most
    head, equals, said = part.partition("=")
    n, dot, mark = head.partition(".")
    said, slash, seconds = said.partition("/")
    good = equals and dot and number(n, 10 ** 18 - 1) and n != "0" and len(mark) == 12 and set(mark) <= set("0123456789abcdef") and (not slash or number(seconds, 300)) and said in SAID
    return (int(n), mark, said.partition(":")[0], said.partition(":")[2] or None, int(seconds) if slash else None) if good else None


def read(text: str) -> list[tuple] | None:
    parts = [one(p) for p in text.split(" ")]
    return parts if None not in parts and len(parts) <= 20 and len({p[0] for p in parts}) == len(parts) else None


PART = st.builds(lambda n, mark, said, sec: f"{n}.{mark}={said}{sec}", st.integers(1, 40) | st.sampled_from([10 ** 18 - 1, 10 ** 18, 0]), st.sampled_from(["31af580e307d", "d8d19246a395"]), st.sampled_from(SAID), st.sampled_from(["", "/0", "/9", "/300", "/301", "/86400", "/09", "/"]))
M = "31af580e307d"
WRONG = (f"31.{M}=wrong", f"32.{M}=wrong:", f"33.{M}=wrong:other", f"34.{M}=right:quote", f"35.{M}=unclear:quote", f"36.{M}=Right", f"012.{M}=right", f"37.{M.upper()}=right", f"38.{M[:-1]}=right", "39=right", "", f"40.{M}=right/-1",
         f"41.{M}=right/1.5", f"42.{M}=right/nine", f"43.{M}=right\n", f"４５.{M}=right", f"46.{M}=new", f"47.{M}=wrong:$(id)", f"48.{M}=right/９")
GOOD = f"12.{M}=wrong:quote/9"


@every(st.tuples(st.lists(PART, min_size=1, max_size=4, unique_by=lambda p: p.split(".")[0]).map(" ".join)
                 | st.tuples(st.lists(PART | st.sampled_from(WRONG), min_size=1, max_size=24), st.sampled_from([" ", " ", " ", "  ", "\t", "\u00a0", "\n", ","])).map(lambda x: x[1].join(x[0])) | st.text(max_size=20)),
       (GOOD,), (" ".join(f"{n}.{M}=right" for n in range(1, 21)),), (" ".join(f"{n}.{M}=right" for n in range(1, 22)),), (f"{GOOD} {GOOD}",), (f" {GOOD}",), (f"{GOOD} ",), *((w,) for w in WRONG), *((f"{GOOD} {w}",) for w in WRONG))
def test_dsh_r12_a_list_is_in_its_form_or_nothing_of_it_counts(text):
    want = read(text)
    try:
        got = [tuple(a) for a in user_cli.cards_of(text)]
    except CliError as e:
        assert e.code == "VALIDATION_ERROR"
        got = None
    assert got == want, f"DSH-R12: {text!r}"


def test_dsh_r12_21_answers_and_nothing_is_stored_or_shown(world):
    folder, w = world
    numbers = w.sampled(21)
    before = everything(w)
    code, text = store(folder, listed(w, **{f"_{n}": "right" for n in numbers}))
    assert code == 6 and terminal.answer(text)["error"]["code"] == "VALIDATION_ERROR" and "to go on" not in text and "gaps" not in text and everything(w) == before
    code, text = store(folder, listed(w, **{f"_{n}": "right" for n in numbers[:20]}))
    assert code == 0 and terminal.answer(text)["data"]["answered"] == 20


@pytest.mark.parametrize("argv", [["--type", "sample"], ["--type", "sample", "4711", "--as", "new"], ["--type", "sample", "--answers", GOOD, "--by", "agent"], ["--type", "sample", "--answers", GOOD, "--run", "1"], ["--type", "person", "--answers", GOOD]])
def test_the_other_words_of_decide_do_not_go_with_it(world, kb, argv):
    folder, w = world
    before = everything(w)
    assert kb("review", "decide", *argv, home=folder)["error"]["code"] == "USAGE" and everything(w) == before


# --- the list for the page --------------------------------------------------------------------------------

@pytest.fixture
def kb():
    from fsh.run import Ctx, run

    def ask(*argv: str, home: Any, caller: str = "person") -> dict:
        reply = run(["kb", *argv], Ctx(str(home / "knowledge.db"), str(home), str(home), "hashing", "", None, False, 80, "2026-12-27T00:00:00Z", "", caller=caller))
        return json.loads(reply.out)
    return ask


def test_the_page_gets_the_cards_and_an_agent_their_number(world, kb):
    folder, w = world
    a, b = sorted(w.sampled(2))
    w.agent(b, "wrong", "person")
    got = kb("review", "list", "--type=sample", "--blind", home=folder)["data"]
    assert [q["id"] for q in got["reviews"]] == [a, b] and got["waiting"] == 2 and got["next"].keys() == {"cards_missing", "day"}
    assert set(got["reviews"][0]) == set(got["reviews"][1]) == {"id", "card", "quote", "person", "title", "link", "day_said", "mark"} and V not in json.dumps(got)
    assert kb("review", "list", "--type=sample", home=folder)["data"] == got, "it is always blind"
    said = kb("review", "list", "--type=sample", "--blind", home=folder, caller="agent")
    assert said["data"] == {**got, "reviews": []} and "gaps" not in json.dumps(said)
    w.owner(a, "wrong", "quote")
    assert [q["id"] for q in kb("review", "list", "--type=sample", "--blind", home=folder)["data"]["reviews"]] == [b]
    (done,) = kb("review", "list", "--type=sample", "--status=settled", home=folder)["data"]["reviews"]
    assert (done["id"], done["answer"], done["cause"]) == (a, "wrong", "quote")
