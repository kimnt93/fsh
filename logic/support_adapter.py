"""Answers shared cases with the real `support.support`, one JSON object per line in and out: python -m logic.support_adapter support

The quotes come to the function as the store knows them: mixed with rows that no longer hold, with quotes that were taken back, with contradictions that are
not open, and with what was only stored later. None of these may change the answer (CNF-R4, CNF-R5)."""

from __future__ import annotations

import json
import sys

from fsh.core.support import EXPLAINED, OPEN, WITHDRAWN, Contradiction, Said, support


def said(q: list, day: int) -> list[Said]:
    number, on, person, against, level, kind = q
    row = Said(number, on, on, f"p{person}" if person else None, bool(against), level, kind)
    return [row._replace(against=not row.against, level="audited", person="p9"), row, row._replace(on=day + 1, live=False)]


def answer(case: dict) -> dict:
    day = case["day"]
    own = [r for q in case["own"] for r in said(q, day)]
    gone = Said(1000, day - 3, day - 3, "p1", True, "audited", "definition")
    own += [gone, gone._replace(on=day - 2, live=False), gone._replace(quote=1001, on=day + 1)]  # also to a card that has no other: then there is no value
    others = [Contradiction([(day - 5, OPEN), (day + 1, WITHDRAWN)], [r for q in quotes for r in said(q, day)]) for quotes in case["others"]]
    others += [Contradiction([(day - 5, OPEN), (day - 1, EXPLAINED)], [gone._replace(against=False)]), Contradiction([(day + 1, OPEN)], [gone._replace(against=False)])]
    got = support(own, others, day)
    value = got["value"]
    return {"outcome": "none" if value is None else "for" if value > 50 else "against" if value < 50 else "even", "value": value, "for": got["for"], "against": got["against"]}


def main() -> None:
    for line in sys.stdin:
        sys.stdout.write(json.dumps(answer(json.loads(line))) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
