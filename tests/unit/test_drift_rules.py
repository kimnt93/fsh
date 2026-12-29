"""The rules about samples that need no store (FSH-16): when a version stops, when the answers of an agent count, and when a source is paused. Exact numbers stand
against the whole ones of fsh."""

from __future__ import annotations

from fractions import Fraction
from math import isqrt

from hypothesis import strategies as st

from fsh.core import drift
from logic.every import every

Z = Fraction(196, 100)


def below(right: int, of: int) -> bool:
    """The upper end of the 95 % Wilson interval is below 0.90, without a rounded number: the root stands alone on one side."""
    share, square = Fraction(right, of), Z * Z
    rest = Fraction(9, 10) * (1 + square / of) - share - square / (2 * of)  # what the root times 1.96 has to stay below
    return rest > 0 and square * (share * (1 - share) / of + square / (4 * of * of)) < rest * rest


def test_drf_r1_every_count_from_20_to_100_against_the_interval():
    for of in range(1, 101):
        for right in range(of + 1):
            assert drift.too_low(right, of) == (of >= 20 and below(right, of)), f"DRF-R1: {right} of {of}"
            low, high = drift.interval(right, of)
            assert 0 <= low <= right / of + 1e-12 and right / of - 1e-12 <= high <= 1 and (abs(high - 0.9) < 1e-9 or (high < 0.9) == below(right, of))
    assert not drift.stops([True] * 16 + [False] * 4) and drift.stops([True] * 15 + [False] * 5), "DRF-R1"
    assert round(drift.interval(16, 20)[1], 3) == 0.919 and round(drift.interval(15, 20)[1], 3) == 0.888


@every(st.tuples(st.lists(st.booleans(), max_size=230)), ([False] * 60 + [True] * 100,), ([True] * 100 + [False] * 19,), ([False] * 5 + [True] * 15,), ([True] * 25 + [False] * 5,))
def test_drf_r1_only_the_last_100_judged_cards_count(judged):
    last = judged[-100:]
    assert drift.stops(judged) == (len(last) >= 20 and below(sum(last), len(last))), "DRF-R1"


ANSWERS = st.lists(st.tuples(st.integers(1, 70), st.sampled_from(["agent", "owner"]), st.booleans()), max_size=170)


def said(answers) -> list[drift.Said]:
    return [drift.Said(at, card, by, right) for at, (card, by, right) in enumerate(answers, 1)]


def pairs(same: int, other: int, first: int = 1) -> list:
    return [x for i in range(first, first + same + other) for x in ((i, "agent", True), (i, "owner", i < first + same))]


@every(st.tuples(ANSWERS), (pairs(45, 5),), (pairs(44, 6),), (pairs(9, 0),), (pairs(10, 0),), (pairs(0, 20) + pairs(50, 0, 21),), (pairs(20, 0) + pairs(0, 6, 21) + pairs(44, 0, 27),))
def test_smp_r3_any_answers_of_both(answers):
    """The oracle walks through the answers one by one and keeps for each card the last word of each judge."""
    words: dict[int, dict[str, tuple[bool, int]]] = {}
    for at, (card, by, right) in enumerate(answers, 1):
        words.setdefault(card, {})[by] = (right, at)
    both = sorted((w for w in words.values() if len(w) == 2), key=lambda w: max(w["agent"][1], w["owner"][1]))[-50:]
    same = sum(w["agent"][0] == w["owner"][0] for w in both)
    counts = len(both) >= 10 and Fraction(same, len(both)) >= Fraction(9, 10)
    all_ = said(answers)
    assert drift.agree(drift.together(all_)) == counts, "SMP-R3: when the answers of the agent count"
    wanted = sorted((w["owner"] if "owner" in w else w["agent"]) for w in words.values() if "owner" in w or counts)
    wanted.sort(key=lambda x: x[1])
    assert [(a.right, a.at) for a in drift.counting(all_, counts)] == wanted, "SMP-R3: the owner's answer always counts, and before that of the agent"


@every(st.tuples(st.lists(st.booleans(), max_size=60)), ([False] * 19,), ([False] * 20,), ([True] + [False] * 20,), ([False] * 10 + [True] + [False] * 19,))
def test_drf_r3_twenty_in_a_row(made):
    run = 0
    for new in made:
        run = 0 if new else run + 1
    assert drift.barren(made) == (run >= 20), "DRF-R3"


def test_a_week_begins_on_monday_at_midnight_utc():
    assert drift.monday("2026-12-30T10:11:12Z") == drift.monday("2026-12-28T00:00:00Z") == "2026-12-28T00:00:00Z" and drift.monday("2026-12-27T23:59:59Z") == "2026-12-21T00:00:00Z"
    assert isqrt(345_744) == 588, "300 times 1.96"
