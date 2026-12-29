"""The pages that a session follows: FSH-14 only moved those of before into the skills. Which version of them a session follows is tested in `tests/integration/test_skill_versions.py`."""

from __future__ import annotations

from hashlib import sha256
from pathlib import Path

import pytest

SKILLS = Path(__file__).resolve().parents[2] / "skills"
# What each page was in the last version before FSH-14 (`fsh/agent/prompts/`, `skills/person-matcher/references/review.md`). A better page is a change of its
# own: it needs the evaluation and a new sum here.
BEFORE = {
    "fsh-cards/session/cards.md": "ababdd453b153a392d1757bf66a5320b18b478c1b201881a96b6685dfe91f204",
    "fsh-people/session/review.md": "dc7158ceeae2092fc5655041d045f0498b0fd7f24478d8619a37de99b38d3f57",
    "fsh-read/session/learn.md": "578f1d8bcaa0dc6b59bc96cd9a14181ab8b9d57288a59b7cdc4127c7d389d3a4",
    "fsh-read/session/read.md": "1a3b00ce55fcebe31970e2a49d5634784fe4a1d0328785823fdfd552cf404794",
}


@pytest.mark.parametrize("page", BEFORE)
def test_a_page_only_moved(page):
    assert sha256((SKILLS / page).read_text(encoding="utf-8").encode()).hexdigest() == BEFORE[page]


def test_every_page_of_a_session_is_known():
    assert {str(p.relative_to(SKILLS)) for p in SKILLS.glob("*/session/*")} == {*BEFORE, "fsh-people/session/people.md", "fsh-improve/session/judge.md"}
