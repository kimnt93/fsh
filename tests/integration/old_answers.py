"""The answers of agents from before migration 017, when an agent's `same` and `not-same` took effect at once. Such rows stay as they are, so the tests make them."""

from __future__ import annotations

import sqlite3
from typing import Any

from fsh.core import persons


def by_an_agent(db: sqlite3.Connection, review_id: int, answer: str, person: str | None, reason: str = "it is them", run_id: int = 1) -> dict[str, Any]:
    """The answer with all that it did then. Only its rows say that it was an agent's."""
    done = persons.decide(db, review_id, answer, reason, person=person, by="owner", run_id=run_id)
    db.execute("UPDATE person_decisions SET by = 'agent' WHERE id = ?", (done["decision_id"],))
    db.execute("UPDATE mentions SET proof = REPLACE(proof, 'decided by the owner: ', 'decided by the agent: ') WHERE person_id = ?", (person,))
    db.execute("UPDATE person_appearances SET evidence = REPLACE(evidence, 'decided by the owner: ', 'decided by the agent: ') WHERE person_id = ?", (person,))
    db.execute("DELETE FROM person_review_keys WHERE review_id = ? AND (key IN ('marked', 'gives') OR key GLOB 'gave *' OR key GLOB 'had *' OR key GLOB 'linked *' OR key GLOB 'confirmed *')", (review_id,))  # no answer of then left a mark
    return {**done, "by": "agent"}
