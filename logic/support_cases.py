"""Shared cases for the support of a card, one JSON object per line: python3 -m logic.support_cases support <count> <seed>

A case is a day, the quotes of a card, and those of the cards that contradict it openly. A quote is [number, day, person, against, level, kind]; person 0
is whoever is not settled. Few people speak, often on the same day and near the borders of the age share, so that sides change and shares differ."""

from __future__ import annotations

import json
import random
import sys

LEVELS = ("anecdotal", "claimed", "backtested", "audited")
KINDS = ("rule", "observation", "definition", "setup", "practice", "mechanism", "metric")
AGES = (0, 1, 30, 89, 90, 91, 364, 365, 366, 1094, 1095, 1096, 2000)
DAY = 5000


def support(rng: random.Random) -> dict:
    numbers = iter(rng.sample(range(1, 90), 40))

    def quotes(most: int, against: float) -> list[list]:
        kind = rng.choice(KINDS)
        return [[next(numbers), DAY - (rng.choice(AGES) if rng.random() < 0.8 else rng.randrange(1500)), rng.choice((0, 0, 1, 1, 2, 2, 3, 4, 5)), int(rng.random() < against), rng.choice(LEVELS), kind]
                for _ in range(rng.randint(0, most))]
    return {"day": DAY, "own": quotes(10, rng.choice((0.1, 0.5, 0.8))), "others": [quotes(5, 0.3) for _ in range(rng.choice((0, 0, 1, 2)))]}


def main(kind: str, count: int, seed: int) -> None:
    rng = random.Random(seed)
    make = {"support": support}[kind]
    for _ in range(count):
        sys.stdout.write(json.dumps(make(rng)) + "\n")


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]), int(sys.argv[3]))
