"""What the page of a card session says about another number for a stored rule, as `skills/fsh-cards/references/deciding.md` says it."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PAGE = (ROOT / "skills/fsh-cards/session/cards.md").read_text(encoding="utf-8")
SENTENCE = "A different number for the same rule is `refines` with `notes_append`; the stored number is never overwritten."


def says_it(page: str) -> bool:
    """One sentence of step 6 names the case, the decision, the field and what stays; the decision there is no other one."""
    step = re.search(r"^6\. .*$", page, re.M)
    return any(re.search(r"different number for the same rule", s, re.I) and re.findall(r"`(\w+)`", s) == ["refines", "notes_append"] and "the stored number is never overwritten" in s
               for s in re.split(r"(?<=\.) ", step[0] if step else ""))


def test_another_number_refines_the_stored_rule():
    assert says_it(PAGE)


@pytest.mark.parametrize("old, new", [
    (SENTENCE, ""), ("rule is `refines` with", "rule is `new` with"), ("rule is `refines` with", "rule is `contradicts` with"), ("for the same rule", "for another rule"), ("A different number", "A different word"),
    ("is never overwritten", "is overwritten"), ("; the stored number is never overwritten", ""), ("with `notes_append`", "with `numbers_set`"), ("\n6. ", "\n5. ")])
def test_a_page_with_another_meaning_is_noticed(old, new):
    assert old in PAGE and not says_it(PAGE.replace(old, new))
