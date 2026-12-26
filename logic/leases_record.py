"""Records runs of the real queue and of the real contents for the TLA+ model `Leases`, one event per line:
python -m logic.leases_record <dir>

The database is in memory, the clock is invented, and nothing asks how much of a source's budget is used. A worker is a run; one that has
crashed starts again as a new one. What an event says is what the call answered and what it changed, not what the script wanted."""

from __future__ import annotations

import json
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from unittest import mock

from fsh.core import budgets, content, migrations, queue, runs
from fsh.core.output import CliError

NOON = datetime(2026, 12, 26, 12, tzinfo=timezone.utc)
TABLES = ("explore_queue", "contents", "content_segments", "leases")


def memory() -> sqlite3.Connection:
    """A new database with all migrations."""
    db = sqlite3.connect(":memory:", isolation_level=None)
    db.row_factory = sqlite3.Row
    migrations.migrate(db)
    return db


def record_of(name: str, segments: int, first: int = 0) -> dict[str, Any]:
    return {"id": f"web:{name}", "platform": "web", "content_type": "article", "fetch_method": "test",
            "segments": [{"seq": i, "kind": "paragraph", "locator": {"para": first + i}, "text": f"{name}, paragraph {first + i}"} for i in range(segments)]}


class World:
    """Items of one kind, `queue` or `content`, and the calls that every worker makes for them."""

    def __init__(self, db: sqlite3.Connection, kind: str, items: int = 2) -> None:
        self.db, self.kind, self.now, self.stranger = db, kind, NOON, runs.start_run(db, "stranger")
        self.runs: dict[int, int] = {}
        self.mined: dict[tuple[int, int], int] = {}  # run, item -> the last segment it has said it has mined
        for t in ("leases", "card_citations", "content_segments", "contents", "explore_queue"):
            db.execute(f"DELETE FROM {t}")
        content.add_content(db, record_of("other", 1), self.stranger)
        for i in range(1, items + 1):
            if kind == "queue":
                db.execute("INSERT INTO explore_queue (id, target, target_kind, platform, origin) VALUES (?, ?, 'query', ?, 'user')", (i, f"what {i}", f"p{i}"))
            else:
                content.add_content(db, record_of(str(i), 3), self.stranger)

    @property
    def at(self) -> str:
        return self.now.strftime("%Y-%m-%dT%H:%M:%SZ")

    def run(self, worker: int) -> int:
        if worker not in self.runs:
            self.runs[worker] = runs.start_run(self.db, f"worker {worker}")
        return self.runs[worker]

    def crash(self, worker: int) -> None:
        self.runs.pop(worker, None)

    def rows(self) -> dict[str, list[tuple]]:
        return {t: [tuple(r) for r in self.db.execute(f"SELECT * FROM {t}")] for t in TABLES}

    def status(self, item: int) -> str:
        sql = "SELECT status FROM explore_queue WHERE id = ?" if self.kind == "queue" else "SELECT process_status FROM contents WHERE id = 'web:' || ?"
        return self.db.execute(sql, (item,)).fetchone()[0]

    def lease(self, item: int) -> sqlite3.Row | None:
        return self.db.execute("SELECT * FROM leases WHERE kind = ? AND ref = ?", (self.kind, str(item) if self.kind == "queue" else f"web:{item}")).fetchone()

    # --- the calls ---

    def ask(self, worker: int, item: int, reprocess: bool = False) -> dict[str, Any] | None:
        """The answer with `lease` and `lease_until`, or None."""
        if self.kind == "queue":
            return next(iter(queue.next_items(self.db, 5, f"p{item}", self.run(worker), self.at)), None)
        try:
            had = self.lease(item)
            got = content.claim_content(self.db, f"web:{item}", self.run(worker), reprocess, self.at)
            if had is None or got["lease"] != had["number"]:
                self.mined.pop((self.run(worker), item), None)
            return got
        except CliError as e:
            assert e.code == "CONFLICT", e.message
            return None

    def end(self, worker: int, item: int, result: str, lease: int | None = None, retry: int | None = None) -> dict[str, Any] | None:
        """The answer, or None for `CONFLICT`. Contents have no `deferred` and no `pending`; their `skipped` is a duplicate."""
        run = self.run(worker)
        try:
            if self.kind == "queue":
                return queue.update(self.db, item, result, "why" if result == "failed" else None, retry, run, lease, self.at)
            if result == "done":
                last = self.db.execute("SELECT MAX(seq) FROM content_segments WHERE content_id = ?", (f"web:{item}",)).fetchone()[0]
                return content.set_done(self.db, f"web:{item}", self.mined.setdefault((run, item), last), 1, None, run, lease, self.at)
            if result == "failed":
                return content.set_failed(self.db, f"web:{item}", "why", run, lease, self.at)
            return content.link_duplicate(self.db, f"web:{item}", "web:other", run, self.at)
        except CliError as e:
            assert e.code == "CONFLICT", e.message
            return None

    def write(self, worker: int) -> None:
        """Any write of a run, here a content that has nothing to do with the items."""
        with mock.patch.object(runs, "utc_now", lambda: self.at):
            content.add_content(self.db, record_of("other", 1), self.run(worker))

    def by_hand(self, item: int, to: str) -> bool:
        """`waiting` or `skipped`, by somebody who never had the item. A content waits again when it gets new segments."""
        try:
            if self.kind == "queue":
                queue.update(self.db, item, "pending" if to == "waiting" else to, None, None, self.stranger, None, self.at)
            elif to == "skipped":
                content.link_duplicate(self.db, f"web:{item}", "web:other", self.stranger, self.at)
            else:
                n = self.db.execute("SELECT COUNT(*) FROM content_segments WHERE content_id = ?", (f"web:{item}",)).fetchone()[0]
                content.add_content(self.db, record_of(str(item), 1, n), self.stranger)
        except CliError as e:
            assert e.code == "CONFLICT", e.message
            return False
        return True


CRASHES = [step for w in (1, 2, 1, 2, 1) for step in (("ask", w, 1), ("wait", 1800))]
BOTH: dict[str, list[tuple]] = {
    "one_after_the_other": [("ask", 1, 1), ("ask", 2, 1), ("ask", 2, 2), ("end", 1, 1, "done"), ("ask", 2, 1), ("write", 2), ("end", 2, 2, "failed"), ("end", 2, 2, "failed"), ("end", 2, 2, "done")],
    "a_crashed_worker": [("ask", 1, 1), ("crash", 1), ("ask", 2, 1), ("wait", 1799), ("ask", 2, 1), ("wait", 1), ("ask", 2, 1), ("ask", 1, 1), ("end", 2, 1, "done")],
    "back_too_late": [("ask", 1, 1), ("wait", 1800), ("ask", 2, 1), ("end", 1, 1, "done", 1), ("write", 1), ("end", 2, 1, "done"), ("end", 1, 1, "failed", 1), ("end", 2, 1, "done", 2)],
    "late_but_nobody_asked": [("ask", 1, 1), ("wait", 5000), ("write", 1), ("wait", 1799), ("ask", 2, 1), ("wait", 1), ("end", 1, 1, "done"), ("end", 1, 1, "done")],
    "each_write_renews": [("ask", 1, 1), ("ask", 1, 2), ("wait", 1000), ("write", 1), ("wait", 1000), ("ask", 2, 1), ("write", 1), ("wait", 1799), ("ask", 2, 2), ("wait", 1), ("ask", 2, 2), ("end", 1, 1, "done")],
    "five_times_and_no_more": [*CRASHES, ("ask", 2, 1), ("end", 1, 1, "done"), ("ask", 1, 1)],
    "the_fifth_comes_back": [*CRASHES, ("end", 1, 1, "done"), ("ask", 2, 1), ("end", 1, 1, "done")],
}
ONLY = {
    "queue": {
        "put_off": [("ask", 1, 1), ("end", 1, 1, "deferred", None, 60), ("wait", 59), ("ask", 2, 1), ("wait", 1), ("ask", 2, 1), ("end", 1, 1, "deferred"), ("end", 2, 1, "deferred"), ("ask", 2, 1), ("end", 2, 1, "pending"), ("ask", 1, 1), ("end", 1, 1, "skipped")],
        "set_by_hand": [("hand", 1, "skipped"), ("hand", 1, "waiting"), *CRASHES, ("ask", 2, 1), ("hand", 1, "waiting"), ("ask", 2, 1), ("hand", 1, "skipped"), ("wait", 1800), ("hand", 1, "skipped"), ("end", 2, 1, "done")],
    },
    "content": {
        "claimed_again": [("ask", 1, 1), ("wait", 1000), ("ask", 1, 1), ("wait", 1000), ("ask", 2, 1), ("wait", 800), ("ask", 1, 1), ("end", 1, 1, "done")],
        "new_segments": [*CRASHES[:-1], ("end", 1, 1, "done"), ("hand", 1, "waiting"), ("ask", 2, 1), ("end", 1, 1, "done", 5), ("end", 2, 1, "skipped"), ("end", 2, 1, "skipped")],
    },
}
RUNS = {f"{kind}_{name}": script for kind in ONLY for name, script in {**BOTH, **ONLY[kind]}.items()}


def play(world: World, script: list[tuple]) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    left: dict[int, int] = {}  # item -> seconds until its lease ends, by a watch and not by what fsh has written down
    due: dict[int, int] = {}

    def log(event: str, **more: object) -> None:
        events.append({"event": event, **more})

    def later(sec: int) -> None:
        world.now += timedelta(seconds=sec)
        for clock, event in ((left, "expire"), (due, "due")):
            for item in sorted(clock):
                clock[item] -= sec
                if clock[item] <= 0:
                    del clock[item]
                    log(event, item=item)

    for what, *about in script:
        before, leases = world.rows(), {i: world.lease(i) for i in (1, 2)}
        if what == "wait":
            later(about[0])
        elif what == "crash":
            world.crash(about[0])
            log("crash", worker=about[0])
        elif what == "write":
            world.write(about[0])
            for i, old in leases.items():
                if (new := world.lease(i)) and tuple(new) != tuple(old):
                    left[i] = 1800
                    log("renew", worker=about[0], item=i)
        elif what == "ask":
            worker, item = about
            got, failed = world.ask(worker, item), world.status(item) == "failed"
            if got and leases[item] and got["lease"] == leases[item]["number"]:
                log("renew", worker=worker, item=item)
            elif got:
                log("hand out", worker=worker, item=item, lease=got["lease"])
            elif failed and world.rows() != before:
                log("give up", item=item)
            else:
                log("held", item=item)
            if got:
                left[item] = 1800
            elif failed:
                left.pop(item, None)
        elif what == "end":
            worker, item, result, lease, retry = (*about, None, None)[:5]
            got = world.end(worker, item, result, lease, retry)
            log("refused" if got is None else "again" if world.rows() == before else "end", worker=worker, item=item, **{"as": result})
            if events[-1]["event"] == "end":
                left.pop(item, None)
                if result == "deferred":
                    due[item] = retry or 0
                    later(0)
            else:
                assert world.rows() == before
        elif world.by_hand(*about):
            left.pop(about[0], None)
            due.pop(about[0], None)
            log("by hand", item=about[0], to=about[1])
        else:
            assert world.rows() == before
            log("held", item=about[0])
    return events


def record() -> dict[str, list[dict[str, Any]]]:
    """The events of every run, the same each time."""
    db = memory()
    with mock.patch.object(budgets, "exhausted", lambda conn, platform: False):
        return {name: play(World(db, name.partition("_")[0]), script) for name, script in RUNS.items()}


def main(folder: Path) -> None:
    for name, events in record().items():
        (folder / f"{name}.ndjson").write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
