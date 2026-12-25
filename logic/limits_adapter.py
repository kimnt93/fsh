"""Answers shared cases with the real `sources.reserve` and `sites.take_step`, one JSON object per line in and out:
python -m logic.limits_adapter <steps|requests>

Their tables are the real ones, in memory instead of in a file. A site without a warning stands for one that is on. Every answer to a request is one
number: 0 for yes, else the milliseconds to wait, with a minus when an hour or a day is used up."""

from __future__ import annotations

import json
import sqlite3
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from unittest import mock

from fsh.core import budgets, sites, sources

Answer = Callable[[dict], dict]


def play(case: dict, ask: Callable[[int], int]) -> dict:
    clock, answers = case["clock"], []
    for what, n, *each in case["calls"]:
        if what == "burst":
            for _ in range(n):
                clock += each[0]
                answers.append(ask(clock))
        elif what == "ask":
            answers.append(ask(clock))
        else:
            clock += n if what == "pass" else -n
    last = answers[-1]
    return {"outcome": "sent" if last == 0 else "full" if last < 0 else "gap", "answers": answers}


def tables(text: str) -> sqlite3.Connection:
    db = sqlite3.connect(":memory:", isolation_level=None)
    db.row_factory = sqlite3.Row
    for table in text.split(";"):
        db.execute(table)
    return db


@contextmanager
def requests() -> Iterator[Answer]:
    db = tables(sources.TABLES)
    now = 0

    @contextmanager
    def counts() -> Iterator[sqlite3.Connection]:
        with budgets.write(db):
            yield db

    def answer(case: dict) -> dict:
        db.execute("DELETE FROM request")
        db.execute("DELETE FROM day")
        place = sources.Place("a source", sources.Fast(case["gap"], case["per_day"], case["per_hour"] or None))

        def ask(clock: int) -> int:
            nonlocal now
            now = clock
            wait = sources.reserve(place)
            return 0 if wait is None else -wait.ms if wait.full else wait.ms

        return play(case, ask)

    with mock.patch.multiple(sources, _counts=counts, clock=lambda: now / 1000):
        yield answer


@contextmanager
def steps() -> Iterator[Answer]:
    db = tables(sites.TABLES)

    def answer(case: dict) -> dict:
        db.execute("DELETE FROM step")
        db.execute("DELETE FROM page")
        site = sites.Site("a site", ("site.example",), case["steps"], own=False)

        def ask(clock: int) -> int:
            got = sites.take_step(db, site, 1, "open", clock / 1000)
            if isinstance(got, sites.Step):
                return 0
            assert got.code in (sites.WAIT, "LIMIT_REACHED") and got.wait_ms, got
            return got.wait_ms if got.code == sites.WAIT else -got.wait_ms

        return play(case, ask)

    with mock.patch.object(sites, "with_user", lambda _: False):
        yield answer


KINDS = {"steps": steps, "requests": requests}

if __name__ == "__main__":
    with KINDS[sys.argv[1]]() as real:
        for line in sys.stdin:
            sys.stdout.write(json.dumps(real(json.loads(line))) + "\n")
