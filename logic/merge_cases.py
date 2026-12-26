"""Shared cases for merges and their undo, one JSON object per line: python3 -m logic.merge_cases merges <count> <seed>

A case is a history about five people: rows come, people are merged, merges are undone, and somebody decides that a row is another one's. Most merges
join two who are not merged, so that chains arise, and most undos name one that was made."""

from __future__ import annotations

import json
import random
import sys


def merges(rng: random.Random) -> dict:
    calls: list[list] = []
    into: dict[int, int] = {}
    made: list[tuple[int, int]] = []  # the number of each merge and who was merged
    rows = 0
    for _ in range(rng.randint(3, 14)):
        kind = rng.random()
        if kind < 0.3 or not rows:
            calls.append(["add", rng.randrange(5)])
            rows += 1
        elif kind < 0.68:
            free = [p for p in range(5) if p not in into]
            a, b = rng.sample(free, 2) if len(free) > 1 and rng.random() < 0.85 else (rng.randrange(5), rng.randrange(5))
            calls.append(["merge", a, b])
            if a != b and a not in into and b not in into:
                into[a] = b
                made.append((len(made) + 1, a))
        elif kind < 0.92:
            k, a = rng.choice(made) if made and rng.random() < 0.9 else (rng.randint(1, 9), None)
            calls.append(["undo", k])
            if a is not None and calls.count(["undo", k]) == 1:
                into.pop(a, None)
        else:
            calls.append(["give", rng.randrange(rows + 1), rng.randrange(5)])
    return {"calls": calls}


def main(kind: str, count: int, seed: int) -> None:
    rng = random.Random(seed)
    make = {"merges": merges}[kind]
    for _ in range(count):
        sys.stdout.write(json.dumps(make(rng)) + "\n")


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]), int(sys.argv[3]))
