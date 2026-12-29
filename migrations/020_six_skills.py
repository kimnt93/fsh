"""Migration 020: the tables from `020_six_skills.sql`, and a look at what is stored: which rulebook repeats words of a text, and which id says something to a machine."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fsh.core.migrations import exec_sql


def up(conn: Any) -> dict[str, int]:
    from fsh.core import person_skills, shown
    exec_sql(conn, Path(__file__).with_suffix(".sql").read_text(encoding="utf-8"))
    return {"rulebooks_with_words": person_skills.look_at_all(conn), "neutral_ids": shown.fill(conn)}
