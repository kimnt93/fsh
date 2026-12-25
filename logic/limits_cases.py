"""Shared cases for the limits, one JSON object per line: python3 -m logic.limits_cases <steps|requests> <count> <seed>

A case is a whole history: time passes, somebody sets the clock back, a request is wanted. Random times almost never meet a limit exactly, so most
of them lead to the moment when an earlier request leaves a window, or a day begins, or one millisecond beside it. `burst` is many requests in a row."""

from __future__ import annotations

import json
import random
import sys

GAP, HOUR, DAY = 5_000, 3_600_000, 86_400_000
MIDNIGHT = 20_833 * DAY


def history(rng: random.Random, windows: list[int]) -> tuple[int, list[list]]:
    start = clock = MIDNIGHT + rng.choice((0, -1, 1, -HOUR, 12 * HOUR, rng.randrange(DAY)))
    real, asked, calls = 0, [], []
    for _ in range(rng.randint(2, 16)):
        kind = rng.random()
        if kind < 0.5:
            calls.append(["ask", 0])
            asked.append(real)
        elif kind < 0.9:
            to = rng.choice(asked or [0]) + rng.choice(windows) - real if rng.random() < 0.6 else rng.choice((0, windows[0], DAY - clock % DAY, rng.randrange(2 * DAY)))
            n = max(0, to + rng.choice((-1, 0, 0, 1)))
            calls.append(["pass", n])
            real, clock = real + n, clock + n
        else:
            n = max(0, rng.choice((1, windows[0], HOUR, clock % DAY, DAY, rng.randrange(3 * DAY))) + rng.choice((-1, 0, 1)))
            calls.append(["back", n])
            clock -= n
    return start, [*calls, ["ask", 0]]


def steps(rng: random.Random) -> dict:
    if rng.random() < 0.002:  # the limit of every site: 200, whatever its entry says
        each = rng.choice((GAP, GAP + 1, 400_000))
        return {"steps": rng.choice((199, 200, 201, 1000)), "clock": MIDNIGHT, "calls": [["burst", 201, each], ["pass", max(0, DAY - 200 * each + rng.choice((-1, 0, 1)))], ["ask", 0]]}
    clock, calls = history(rng, [GAP, DAY, DAY])
    return {"steps": rng.choice((1, 2, 2, 3, 4, 60)), "clock": clock, "calls": calls}


def requests(rng: random.Random) -> dict:
    gap = rng.choice((1, 500, 1000, 3000))
    clock, calls = history(rng, [gap, HOUR, DAY])
    return {"gap": gap, "per_day": rng.choice((1, 2, 3, 4, 1000)), "per_hour": rng.choice((0, 0, 1, 2, 3)), "clock": clock, "calls": calls}


def main(kind: str, count: int, seed: int) -> None:
    rng = random.Random(seed)
    make = {"steps": steps, "requests": requests}[kind]
    for _ in range(count):
        sys.stdout.write(json.dumps(make(rng)) + "\n")


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]), int(sys.argv[3]))
