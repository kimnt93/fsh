"""Records runs of the real `start` and `user_window` for the TLA+ model, one event per line:
python -m logic.profile_record <dir>"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from logic.profile_world import World

A, U, B = ("step", "a1"), ("step", "u1"), ("step", "a2")
RUNS: dict[str, list[tuple[str, str]]] = {
    "window_then_agent": [*[U] * 5, ("outside", "u1"), *[U] * 2, ("outside", "u1"), *[U] * 4, *[A] * 6, ("outside", "a1")],
    "fsh_killed_while_the_window_is_open": [*[U] * 5, ("outside", "u1"), ("kill", "u1"), *[A] * 4, ("outside", "u1"), *[A] * 6, ("outside", "a1")],
    "fsh_killed_before_its_child_is_chrome": [*[U] * 5, ("kill", "u1"), *[A] * 4, ("outside", "u1"), *[A] * 4, ("outside", "u1")],
    "agent_killed_while_chrome_starts": [*[A] * 6, ("kill", "a1"), *[U] * 5, ("outside", "a1"), *[U] * 5, ("outside", "a1"), *[U] * 5, ("outside", "u1")],
    "both_at_once": [A, U, A, U, A, U, A, U, A, U, *[A] * 4, ("outside", "a1"), *[B] * 4],
}


def record() -> dict[str, list[dict]]:
    """The events of every run, the same each time."""
    return {name: World().play(script).events for name, script in RUNS.items()}


def main(folder: Path) -> None:
    for name, events in record().items():
        (folder / f"{name}.ndjson").write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
