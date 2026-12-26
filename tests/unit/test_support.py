"""The support of a card as a pure function: CNF-R1 to CNF-R3 of `logic.json`, against tables and a second, slow way to work it out."""

from __future__ import annotations

import re
from fractions import Fraction
from pathlib import Path

import pytest
from hypothesis import strategies as st

from fsh.core import support
from fsh.core.output import CliError
from fsh.core.support import EXPLAINED, OPEN, WITHDRAWN, Contradiction, Said
from logic import saved, support_adapter
from logic.every import every

ROOT = Path(__file__).resolve().parents[2]
DAY = 5000
WEIGHT = {"anecdotal": 5, "claimed": 10, "backtested": 20, "audited": 30}
STEADY, SLOW, FAST = ("definition", "mechanism", "metric"), ("rule", "setup", "practice"), ("observation",)
AGES = st.sampled_from((0, 1, 89, 90, 91, 364, 365, 366, 1094, 1095, 1096, 4000)) | st.integers(0, 1500)


def said(quote: int, person: str | None = "ada", against: bool = False, level: str = "claimed", kind: str = "rule", age: int = 0, day: int = DAY, **more) -> Said:
    return Said(quote, more.pop("on", day - age), day - age, person, against, level, kind, **more)


def value(*quotes: Said, others=(), day: int = DAY) -> int | None:
    return support.support(quotes, others, day)["value"]


def percent(kind: str, age: int) -> int:
    if kind in STEADY:
        return 100
    if kind in SLOW:
        return 100 if age <= 1095 else 50
    return 100 if age <= 90 else 50 if age <= 365 else 20


@st.composite
def quotes(draw, most: int = 8) -> list[Said]:
    """Of a few people, of whom None is not settled, on few days, so that sides change."""
    n = draw(st.integers(0, most))
    numbers = draw(st.permutations(range(1, 9)))
    kind = draw(st.sampled_from((*STEADY, *SLOW, *FAST)))
    return [said(numbers[i], draw(st.sampled_from((None, "ada", "ben", "cleo"))), draw(st.booleans()), draw(st.sampled_from(sorted(WEIGHT))), kind, draw(AGES)) for i in range(n)]


def by_hand(own: list[Said], others: list[Contradiction]) -> dict[str, int]:
    """F and A again: every person by themselves, step by step, with fractions."""
    all_ = list(own)
    for c in others:
        for q in c.quotes:
            newest = sorted((r for r in c.quotes if r.person == q.person), key=lambda r: (r.said, r.quote))[-1]
            if not q.against and not newest.against:
                all_.append(q._replace(against=True))
    sums = {False: 0, True: 0}
    for person in {q.person for q in all_}:
        mine = sorted((q for q in all_ if q.person == person), key=lambda r: (r.said, r.quote))
        side = mine[-1].against
        sums[side] += max(int(Fraction(WEIGHT[q.level] * percent(q.kind, DAY - q.said), 100)) for q in mine if q.against is side)
    return {"for": sums[False], "against": sums[True]}


# --- CNF-R1 -----------------------------------------------------------------------------------------------------------

@every(st.tuples(quotes(), st.lists(quotes(4), max_size=2)))
def test_cnf_r1_the_value_is_the_formula_rounded_down(own, others):
    against = [Contradiction([(DAY - 1, OPEN)], [q._replace(quote=q.quote + 10 * i) for q in qs]) for i, qs in enumerate(others, 1)]
    want = by_hand(own, against)
    got = support.support(own, against, DAY)
    assert {k: got[k] for k in want} == want, "CNF-R1: the weights of the people on each side"
    if own:
        exact = Fraction(100 * (10 + want["for"]), 20 + want["for"] + want["against"])
        assert got["value"] == exact.numerator // exact.denominator and 0 <= got["value"] <= 100 and type(got["value"]) is int, "CNF-R1: 100 * (10 + F) / (20 + F + A), rounded down"
    else:
        assert got["value"] is None


@pytest.mark.parametrize(("for_", "against", "want"), [(10, 0, 66), (20, 0, 75), (100, 0, 91), (10, 10, 50), (0, 0, 50), (0, 10, 33), (0, 100, 8), (30, 0, 80), (5, 0, 60), (10, 5, 57)])
def test_cnf_r1_examples_of_the_plan(for_, against, want):
    assert support.value(for_, against) == want


def test_cnf_r1_people_of_the_plan():
    """One person claims it, once or in five shows: 66. A second agrees: 75. Ten people: 91. One for, one against: 50."""
    assert value(said(1)) == value(*(said(i) for i in range(1, 6))) == 66
    assert value(said(1), said(2, "ben")) == 75 and value(*(said(i, f"p{i}") for i in range(10))) == 91
    assert value(said(1), said(2, "ben", against=True)) == 50


@pytest.mark.parametrize(("kind", "shares"), [*((k, ((0, 100), (90, 100), (91, 100), (365, 100), (366, 100), (1095, 100), (1096, 100), (9999, 100))) for k in STEADY),
                                              *((k, ((0, 100), (366, 100), (1094, 100), (1095, 100), (1096, 50), (9999, 50))) for k in SLOW),
                                              ("observation", ((0, 100), (89, 100), (90, 100), (91, 50), (364, 50), (365, 50), (366, 20), (1096, 20), (9999, 20)))])
def test_cnf_r1_the_weight_falls_on_the_day_after_the_last_full_one(kind, shares):
    assert [(age, support.age_share(kind, age)) for age, _ in shares] == list(shares)
    for level, full in WEIGHT.items():
        assert [support.weight(said(1, level=level, kind=kind, age=age), DAY) for age, _ in shares] == [full * share // 100 for _, share in shares]


def test_cnf_r1_five_percent_rounded_down_twice():
    """An old anecdote of a rule: 5 * 50 % = 2.5, so 2; and 100 * 12 / 22 = 54.5, so 54."""
    old = support.support([said(1, level="anecdotal", age=1096)], [], DAY)
    assert (old["for"], old["value"]) == (2, 54)


def test_every_kind_and_level_of_the_schema_has_its_number():
    from fsh.core.cards import EVIDENCE_ORDER
    from fsh.core.records import load_schema
    card = load_schema("card")["properties"]
    assert set(support.WEIGHTS) == set(EVIDENCE_ORDER) == set(card["evidence_level"]["enum"]) and set(support.AGES) == set(support.REST) == set(card["kind"]["enum"])


# --- CNF-R2 -----------------------------------------------------------------------------------------------------------

@every(st.tuples(quotes(6).filter(bool), st.lists(quotes(4), max_size=2), st.sampled_from((None, "ada", "ben", "dora")), st.booleans(), st.sampled_from(sorted(WEIGHT)), AGES, st.sampled_from((0, 99))))
def test_cnf_r2_one_more_for_never_lowers_one_more_against_never_raises(own, others, person, against, level, age, number):
    c = [Contradiction([(DAY - 1, OPEN)], [q._replace(quote=q.quote + 10 * i) for q in qs]) for i, qs in enumerate(others, 1)]
    before = support.support(own, c, DAY)["value"]
    after = support.support([*own, said(number, person, against, level, own[0].kind, age)], c, DAY)["value"]
    assert after <= before if against else after >= before, f"CNF-R2: {'against' if against else 'for'} it moved from {before} to {after}"


def test_cnf_r2_examples():
    one = [said(1)]
    assert value(*one, said(2, "ben")) == 75 and value(*one, said(2, "ben", against=True)) == 50
    assert value(*one, said(2, level="anecdotal", age=3)) == 66 and value(said(1, level="backtested"), said(2, level="anecdotal")) == 75  # saying it again in a chat takes nothing away


# --- CNF-R3 -----------------------------------------------------------------------------------------------------------

@every(st.tuples(quotes().filter(bool)))
def test_cnf_r3_each_person_once_on_the_side_of_the_newest_statement(own):
    got = support.support(own, [], DAY)
    newest = {q.person: q for q in sorted(own, key=lambda q: (q.said, q.quote))}
    assert got["people_for"] + got["people_against"] == len(newest) and got["people_against"] == sum(q.against for q in newest.values()), "CNF-R3: everybody once, on the newest side"
    assert got == support.support(own[::-1], [], DAY), "CNF-R3: the order in which they are read decides nothing"
    alone = [support.support([q for q in own if q.person == p], [], DAY) for p in newest]
    assert all(0 in (x["for"], x["against"]) and x["for"] + x["against"] <= 30 for x in alone), "CNF-R3: nobody is on both sides, and nobody weighs more than one statement"
    assert sum(x["for"] for x in alone) == got["for"] and sum(x["against"] for x in alone) == got["against"]


def test_cnf_r3_examples():
    then, now = said(1, age=700), said(2, against=True)
    assert support.support([then, now], [], DAY) == {"value": 33, "for": 0, "against": 10, "people_for": 0, "people_against": 1}
    assert value(said(2, age=700), said(1, against=True)) == 33  # stored first, but said later
    assert value(said(1), said(2, against=True)) == 33 and value(said(1, against=True), said(2)) == 66  # of one day: the one stored later


def test_cnf_r3_nobody_knows_that_two_unnamed_are_two():
    five = [said(i, None) for i in range(1, 6)]
    assert value(*five) == 66 and support.support(five, [], DAY)["people_for"] == 1
    assert value(*five, said(6, "ada")) == 75


def test_cnf_r3_who_supports_both_cards_counts_where_they_spoke_last():
    other = lambda q: [Contradiction([(DAY - 9, OPEN)], [q])]
    assert value(said(1, age=5), others=other(said(2, age=1))) == 33 and value(said(1, age=1), others=other(said(2, age=5))) == 66
    assert value(said(1), others=other(said(2, "ben"))) == 50 and value(said(1), others=other(said(2, "ben", against=True))) == 66  # who rejects the other card says nothing about this one


# --- only what holds on that day ------------------------------------------------------------------------------------------

@pytest.mark.parametrize(("states", "want"), [([], 66), ([(DAY, OPEN)], 50), ([(DAY + 1, OPEN)], 66), ([(DAY - 2, OPEN), (DAY - 1, EXPLAINED)], 66), ([(DAY - 2, OPEN), (DAY - 1, WITHDRAWN)], 66),
                                              ([(DAY - 2, OPEN), (DAY + 1, WITHDRAWN)], 50), ([(DAY - 2, OPEN), (DAY - 1, EXPLAINED), (DAY, OPEN)], 50), ([(DAY, OPEN), (DAY, WITHDRAWN)], 66)])
def test_only_a_contradiction_that_is_open_on_that_day_counts(states, want):
    assert value(said(1), others=[Contradiction(states, [said(2, "ben")])]) == want


def test_a_quote_counts_from_the_day_it_was_stored_as_it_was_known():
    rows = [said(1, age=100, on=DAY - 10), said(1, age=100, on=DAY - 5, level="backtested"), said(1, age=100, on=DAY - 3, against=True, level="backtested"), said(1, age=100, on=DAY - 1, live=False)]
    assert [value(*rows, day=DAY - d) for d in (11, 10, 6, 5, 4, 3, 2, 1, 0)] == [None, 66, 66, 75, 75, 25, 25, None, None]


@pytest.mark.parametrize("text", ["", "2026", "2026-13-01", "2026-3-1", "20260301", "today", "2026-03-01T00:00:00Z", "2026-02-30"])
def test_as_of_wants_a_day(text):
    with pytest.raises(CliError) as e:
        support.asked_day(text, "2026-12-26T10:00:00Z")
    assert e.value.code == "USAGE"


def test_as_of_until_today():
    now = "2026-12-26T23:59:59Z"
    assert support.asked_day(None, now) == support.asked_day("2026-12-26", now) == support.asked_day("2026-12-25", now) + 1
    with pytest.raises(CliError, match="still to come"):
        support.asked_day("2026-12-27", now)


def test_saved_support_answers():
    for case, expected in saved.answers("support"):
        assert (got := support_adapter.answer(case)) == expected, f"{case}, expected {expected}, got {got}. {saved.ADVICE}"


def test_no_text_calls_the_support_a_measure_of_truth():
    word = re.compile(r"\b(chances?|probabilit\w+|probable|likelihood|likely)\b", re.I)
    texts = [*(ROOT / "docs").rglob("*.md"), *(ROOT / "specs").glob("*.md"), *(ROOT / ".agents/skills").rglob("*.md"),
             *(ROOT / "commands").glob("*.md"), *(ROOT / "fsh").rglob("*.py"), *(ROOT / "migrations").glob("*.sql"), ROOT / "AGENTS.md", ROOT / "README.md"]
    assert len(texts) > 100
    said = [f"{path.relative_to(ROOT)}:{n}" for path in texts for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
            if re.search(r"\bsupport\b", line, re.I) and word.search(line)]
    assert said == []
    for path in (ROOT / "docs/support.md", ROOT / "fsh/core/support.py", ROOT / "fsh/core/contradictions.py"):
        assert not word.search(path.read_text(encoding="utf-8")), path.name
