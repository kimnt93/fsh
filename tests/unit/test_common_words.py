"""Which words of a query are looked up in all segments. SRH-R6: a word in more than 5 % of all segments is left out while three rarer
ones remain. Source: accepted plan v2 (issue 1), "Done means", FSH-03."""

from __future__ import annotations

import os

import pytest
from hypothesis import example, given, settings, strategies as st

from fsh.core import fts

CASES = int(os.environ.get("LOGIC_CASES", "300"))


@pytest.mark.parametrize("counts, total, kept", [
    ({"a": 10, "b": 20, "c": 30, "d": 50}, 1000, ["a", "b", "c", "d"]),  # exactly 5 % stays
    ({"a": 10, "b": 20, "c": 30, "d": 51}, 1000, ["a", "b", "c"]),  # one more goes
    ({"d": 900, "a": 10, "b": 20}, 1000, ["d", "a", "b"]),  # only two rarer ones: it stays
    ({"a": 900, "b": 800, "c": 700, "d": 600, "e": 500}, 1000, ["c", "d", "e"]),  # all common: the three rarest, in the order of the query
    ({"a": 900, "b": 900, "c": 900, "d": 900}, 1000, ["a", "b", "c"]),  # as frequent as each other: the first ones
    ({"x": 0, "y": 0, "z": 0, "a": 900}, 1000, ["x", "y", "z", "a"]),  # a word that is nowhere finds nothing and takes no place
    ({"a": 900}, 1000, ["a"]),
    ({}, 0, []),
    ({"a": 0}, 0, ["a"]),
])
def test_srh_r6_cases(counts, total, kept):
    assert fts.leave_out_common(counts, total) == kept


@settings(max_examples=CASES, deadline=None)
@example(total=1000, shares=[50, 50, 50, 50])
@example(total=1000, shares=[51, 51, 51, 51])
@given(total=st.integers(1, 2000), shares=st.lists(st.one_of(st.integers(0, 2000), st.sampled_from([-1, -2, -3])), max_size=12))
def test_srh_r6_common_words_leave_only_while_three_rarer_ones_remain(total, shares):
    border = total // 20
    counts = {f"w{i}": min({-1: border, -2: border + 1, -3: 0}.get(n, n), total) for i, n in enumerate(shares)}
    kept = fts.leave_out_common(counts, total)
    assert kept == [w for w in counts if w in kept], "SRH-R6: the order of the query changed"
    for w, n in counts.items():
        rarer = [k for k in kept if 0 < counts[k] <= n and k != w]
        if w in kept:
            continue
        assert 100 * n > 5 * total, f"SRH-R6: {n} of {total} is at most 5 %, but the word was left out"
        assert len(rarer) >= 3, f"SRH-R6: left out although only {len(rarer)} rarer words remain"
    common = [k for k in kept if 100 * counts[k] > 5 * total]
    for w in common:
        assert sum(1 for k in kept if counts[k] and k != w and counts[k] < counts[w]) < 3, "SRH-R6: a common word stayed beside three rarer ones"
    assert len(kept) >= min(3, len(counts)), "SRH-R6: fewer than three words stayed"


def test_two_of_the_words():
    assert fts.match_two(["a", "b", "c"], "subject") == 'subject : (("a" AND ("b" OR "c")) OR ("b" AND ("c")))'
