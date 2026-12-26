"""Do so many right answers show more than 95 %? PPL-R8 and PPL-R9 of `logic.json`."""

from __future__ import annotations

from fractions import Fraction
from math import comb

from hypothesis import strategies as st

from fsh.core import audit
from logic.every import every


def chance(n: int, wrong: int) -> Fraction:
    """That somebody with a true 95 % makes just so many mistakes."""
    return Fraction(comb(n, wrong) * 19 ** (n - wrong), 20 ** n) if 0 <= wrong <= n else Fraction(0)


def test_ppl_r8_the_numbers_of_the_plan():
    assert audit.shows(59, 0) and audit.shows(181, 4) and not audit.shows(58, 0) and not audit.shows(181, 5) and not audit.shows(59, 1)
    assert {n: audit.most_wrong(n) for n in (0, 1, 58, 59, 92, 93, 152, 153, 180, 181, 234)} == {0: None, 1: None, 58: None, 59: 0, 92: 0, 93: 1, 152: 2, 153: 3, 180: 3, 181: 4, 234: 6}


def test_ppl_r8_every_number_up_to_2000_against_fractions():
    """`tail` is the chance of at most k mistakes in n answers. With one answer more it loses a twentieth of the chance of just k."""
    k, tail = -1, Fraction(0)
    for n in range(1, 2001):
        tail -= chance(n - 1, k) / 20
        if (more := tail + chance(n, k + 1)) <= Fraction(1, 20):
            k, tail = k + 1, more
        if n <= 60 or n % 500 == 0:
            assert tail == sum(chance(n, i) for i in range(k + 1)), "the second calculation itself"
        assert audit.most_wrong(n) == (k if k >= 0 else None), f"PPL-R8: {n} answers"
        if n <= 400 or n % 20 == 0:
            assert (k < 0 or audit.shows(n, k)) and not audit.shows(n, k + 1), f"PPL-R8: {n} answers, {k} wrong"


ORDER = st.integers(0, 260).flatmap(lambda n: st.tuples(st.just(n), st.lists(st.integers(0, max(0, n - 1)), max_size=9)))


def test_ppl_r9_read_at_two_moments_only():
    """Whatever comes after the moment changes the count of the wrong ones, and not what is shown."""
    def reads(case: tuple[int, list[int]]) -> None:
        n, wrong = case
        order = [i not in wrong for i in range(n)]
        at = 181 if n >= 181 else 59 if n >= 59 else None
        got = audit.read(order)
        assert got == {"judged": n, "wrong": len({w for w in wrong if w < n}), "read_at": at,
                       "shows_more_than_95_percent": at is not None and len({w for w in wrong if w < at}) <= {59: 0, 181: 4}[at]}, f"PPL-R9: {case}"
        if n not in (58, 180):
            assert audit.read([*order, False])["shows_more_than_95_percent"] == got["shows_more_than_95_percent"], f"PPL-R9: {case}"

    fixed = [(80, [70]), (93, [3]), (59, []), (58, []), (181, [0, 1, 2, 3]), (181, [0, 1, 2, 3, 4]), (200, [190] * 9), (180, [3]), (240, [0, 100, 150, 180, 181])]
    every(st.tuples(ORDER), *((f,) for f in fixed), at_once=1)(reads)()
