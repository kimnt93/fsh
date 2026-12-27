"""Records runs of the real `held` and `_bring` for the TLA+ model `Folder`, one event per line:
python -m logic.folder_record <dir>"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from logic.folder_world import World

S, T, I = ("step", "s1"), ("step", "s2"), ("step", "i1")
UP = [*[S] * 6, ("outside", "s1")]  # a session with its Firefox
BROUGHT = [*[I] * 6, ("outside", "i1"), *[I] * 2, ("outside", "i1")]  # an import whose Firefox shows the front page
RUNS: dict[str, list[tuple[str, str]]] = {
    "session_then_import": [*UP, I, I, ("outside", "s1"), *[S] * 6, *BROUGHT],
    "import_that_the_site_refuses": [*BROUGHT[:-1], ("refuse", "i1"), ("outside", "i1")],
    "session_killed_while_its_firefox_runs": [*UP, ("kill", "s1"), *[I] * 4, ("outside", "s1"), *BROUGHT],
    "session_killed_while_firefox_starts": [*UP[:-1], ("kill", "s1"), *[T] * 4, ("outside", "s1"), *[T] * 30],
    "import_killed_between_the_two_names": [*BROUGHT, *[I] * 4, ("kill", "i1"), *UP],
    "import_killed_before_the_older_login_is_deleted": [*BROUGHT, *[I] * 5, ("kill", "i1"), *UP],
    "all_at_once": [*[S, I, T] * 5, ("outside", "s1"), ("outside", "s1"), *[S, I, T] * 6, *BROUGHT],
}


def record() -> dict[str, list[dict]]:
    """The events of every run, the same each time."""
    return {name: World().play(script).events for name, script in RUNS.items()}


def main(folder: Path) -> None:
    for name, events in record().items():
        (folder / f"{name}.ndjson").write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
