"""Records runs of the real `take_step`, `close_page`, `stop` and `resume` for the TLA+ model `Pages`, one event per line:
python -m logic.pages_record <dir>

Their tables are in memory, and the clock is invented. The site has no warning, so it is on."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest import mock

from fsh.core import sites
from logic.limits_adapter import tables

RUNS: dict[str, list[tuple]] = {
    "one_after_the_other": [("step", 1, "a"), ("step", 2, "a"), ("step", 1, "a"), ("close", 1, "a"), ("step", 2, "a"), ("close", 2, "a"), ("close", 2, "a")],
    "a_killed_run_keeps_its_page_for_ten_minutes": [("step", 1, "a"), ("kill", 1), ("step", 2, "a"), ("wait", 590_000), ("step", 2, "a"), ("wait", 5_000), ("step", 2, "a")],
    "three_pages_and_a_fourth": [("step", 1, "a"), ("step", 1, "b"), ("step", 2, "c"), ("step", 3, "d"), ("step", 2, "c"), ("close", 1, "b"), ("step", 3, "d"), ("step", 2, "b")],
    "a_late_close_takes_no_page_away": [("step", 1, "a"), ("wait", 600_000), ("step", 2, "a"), ("close", 1, "a"), ("step", 3, "a"), ("close", 2, "a"), ("step", 3, "a")],
    "stopped_and_resumed": [("step", 1, "a"), ("stop", "a"), ("step", 1, "a"), ("close", 1, "a"), ("resume", "a"), ("step", 2, "a"), ("step", 1, "a")],
}


def play(script: list[tuple]) -> list[dict]:
    db, now, events, last = tables(sites.TABLES), 1_800_000_000_000, [], {}

    def log(event: str, **more: object) -> None:
        events.append({"event": event, **more})

    def later(n: int) -> None:
        nonlocal now
        now += n
        for name in sorted(s for s, t in last.items() if now - t >= 600_000):  # by the watch, not by what fsh thinks
            del last[name]
            log("expire", site=name)

    with mock.patch.multiple(sites, with_user=lambda _: False, clock=lambda: now / 1000):
        for what, *about in script:
            site = sites.Site(str(about[-1]), ("site.example",), 60, own=False)
            if what == "wait":
                later(about[0])
            elif what == "kill":
                log("kill", run=about[0])
            elif what in ("stop", "resume"):
                sites.stop(db, site, "a test") if what == "stop" else sites.resume(db, site)
                last.pop(site.name, None)
                log(what, site=site.name)
            elif what == "close":
                ok = sites.close_page(db, site, about[0])
                if ok:
                    last.pop(site.name, None)
                log("close", run=about[0], site=site.name, ok=ok)
            else:
                later(5_000)
                ok = isinstance(sites.take_step(db, site, about[0], "open", now / 1000), sites.Step)
                if ok:
                    last[site.name] = now
                log("step", run=about[0], site=site.name, ok=ok)
    return events


def record() -> dict[str, list[dict]]:
    """The events of every run, the same each time."""
    return {name: play(script) for name, script in RUNS.items()}


def main(folder: Path) -> None:
    for name, events in record().items():
        (folder / f"{name}.ndjson").write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
