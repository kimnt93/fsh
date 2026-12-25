"""What `logic_gate.py save` wrote: the answers of the proved model, and the
runs that the TLA+ model accepted. The tests compare the real code with them,
without Lean or Java."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

FOLDER = Path(__file__).parent / "saved"
ADVICE = (
    "A bug: fix the code. Changed on purpose: change the rule and the model,"
    " then run `logic_gate.py save`."
)


def answers(name: str) -> Iterator[tuple[dict, dict]]:
    """The cases of one file, each with the answer of the proved model."""
    for line in (FOLDER / f"{name}.jsonl").read_text("utf-8").splitlines():
        yield from json.loads(line)


def runs(name: str) -> dict[str, list[dict]]:
    """The events of every accepted run of one model, by the run's name."""
    files = (FOLDER / name).glob("*.json")
    return {file.stem: json.loads(file.read_text("utf-8")) for file in files}


def difference(saved: list[dict], now: list[dict]) -> str:
    """The first event that is not as saved."""
    for n in range(max(len(saved), len(now))):
        old, new = saved[n : n + 1], now[n : n + 1]
        if old != new:
            return f"event {n + 1}, expected {old}, got {new}"
    return ""
