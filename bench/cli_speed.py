"""How fast the commands of fsh start, against fixed targets: `python bench/cli_speed.py --check help,cold`.

Needs only Python. It starts the installed command of this checkout as a user does (`.venv/bin/fsh`, no `uv run`) in a temporary home
folder with invented data, and never touches yours. All lines are measured in turn, round after round, so a busy moment hits each of them.

  --check help   the help of fsh: median at most 60 ms
  --check cold   a card, a person, a word search, each in a new process: median at most 120 ms
  --check warm   the same card and person at most 40 ms and a search by meaning at most 50 ms, answered by the helper process (`fsh/daemon.py`),
                 which is started for it and stopped afterwards. A round that it did not answer is no measurement: exit code 2
  --check first  a search by meaning in a new process, without the helper process: median at most 800 ms
                 warm and first need the real model; it is copied from the folder that --models names, and never downloaded
  --check ci     for shared machines, part of `make verify`: a card takes at most 7 times as long as Python alone needs to start
  --beside hph   for busy machines, not for warm and first: hph is measured in the same rounds, and at most 1.35 times its median counts instead of the milliseconds

Exit code: 0 every target is met, 1 one is missed, 2 nothing could be measured. Do not run it while tests or builds of your own run."""

from __future__ import annotations

import argparse
import json
import os
import runpy
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[1]
BESIDE = 1.35  # times the median of hph
CONTENT, PERSON, CARDS = "youtube:benchmark01", "example-trader-1", 40


class Line(NamedTuple):
    argv: tuple[str, ...]
    limit_ms: float | None
    hph: str  # the command of hph it is compared with; "": with none
    times_python: float | None = None
    how: str = "alone"  # warm: the helper process answers; meaning: alone, with the real model


CARD = ("kb", "card", "get", "1")
MEANING = ("kb", "search", "taking a part of the gain after {n} days")  # another text in each round: the helper process keeps the last ones
CHECKS: dict[str, dict[str, Line]] = {
    "help": {"help": Line(("--help",), 60, "help")},
    "cold": {"card": Line(CARD, 120, "card"), "person": Line(("kb", "person", "get", PERSON), 120, "card"),
             "word search": Line(("kb", "search", "breakout"), 120, "card")},  # hph has neither: its card is the measure for them too
    "warm": {"warm card": Line(CARD, 40, "", how="warm"), "warm person": Line(("kb", "person", "get", PERSON), 40, "", how="warm"),
             "warm search by meaning": Line(MEANING, 50, "", how="warm")},
    "first": {"first search by meaning": Line(MEANING, 800, "", how="meaning")},
    "ci": {"card beside python": Line(CARD, None, "card", 7)},
}


class CannotMeasure(Exception):
    pass


def answer(cmd: list[str], env: dict[str, str], cwd: str) -> bytes:
    p = subprocess.run(cmd, env=env, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
    if p.returncode or not p.stdout:
        raise CannotMeasure(f"`{Path(cmd[0]).name} {cmd[1] if len(cmd) > 1 else ''} …` ended with exit code {p.returncode} and {len(p.stdout)} bytes")
    return p.stdout


def invented_home(fsh: str, folder: str) -> dict[str, str]:
    """A home folder with people, a video and cards that are made up, written by the commands of fsh. Returns the environment to use it.

    Only a session or a person writes a card, and who runs this may be neither: this set-up runs as a person, as the tests do it (`tests/as_person.py`). What is
    measured afterwards runs as whoever has started it."""
    python = Path(fsh).parent / "python"
    program = [str(python), "-c", runpy.run_path(str(ROOT / "tests/as_person.py"))["AS"], fsh] if python.exists() else [fsh]
    env = {"PATH": "/usr/bin:/bin", "HOME": folder, "LANG": "C.UTF-8", "FSH_HOME": f"{folder}/home", "FSH_EMBED_PROVIDER": "hashing", "FSH_NO_DAEMON": "1",
           **{n: "" for n in ("FSH_DB", "FSH_RUN_ID", "FSH_UI", "FINSOCNET_ROOT", "FINSOCNET_HOME", "KNOWLEDGE_DB_PATH")}}  # an empty value also beats a `.env`

    def write(*words: str, data: object = None) -> dict:
        file = Path(folder, "data.json")
        file.write_text(json.dumps(data), encoding="utf-8")
        return json.loads(answer([*program, "kb", *words, *(["--file", str(file), "--run", "1"] if data else [])], env, folder))["data"]

    write("init")
    write("run", "start", "--skill", "benchmark", "--goal", "invented data")
    write("person", "upsert", data=[{"id": f"example-trader-{i}", "canonical_name": f"Example Trader {i}"} for i in range(1, CARDS + 1)])
    write("content", "add", data={
        "id": CONTENT, "platform": "youtube", "content_type": "video", "title": "Invented talk", "url": "https://example.org/", "language": "en", "published_at": "2025-01-01T00:00:00Z",
        "fetched_at": "2025-01-02T00:00:00Z", "fetch_method": "invented", "segments": [{"seq": i, "kind": "transcript", "locator": {"t_start": i * 30, "t_end": i * 30 + 30},
                                                                                     "text": f"In example number {i} I sell a third of the breakout after {i} days."} for i in range(CARDS)]})
    write("card", "commit", data=[{"decision": "new", "candidate_ids": [], "rationale": "invented", "new_card": {
        "card_version": 1, "kind": "rule", "domain": "trading_strategy", "category": "trade_management", "subject": f"sell a third of a breakout after {i} days",
        "claim": f"IF breakout position AND {i} days since entry THEN EXIT_PARTIAL 1/3 of position", "conditions": [f"{i} days since entry"], "action": "EXIT_PARTIAL", "horizon": "swing_weeks",
        "instruments": ["equities"], "regime": [], "terms": ["breakout"], "aliases": [f"a third after {i} days"], "entities": [], "numbers": {}, "evidence_level": "claimed", "invalidation": None, "notes": None,
        "citation": {"content_id": CONTENT, "segment_seq": i, "quote": f"In example number {i} I sell a third", "speaker": {"person_id": PERSON, "handle": None, "role": "owner", "confidence": 0.9}}}}
        for i in range(CARDS)])
    return env


def with_the_model(fsh: str, folder: str, env: dict[str, str], models: str) -> dict[str, str]:
    """A copy of the home folder with the real model and the vectors of the cards. A model that is missing would be downloaded, so it has to be here."""
    if not any(Path(models).glob("*/*.onnx")):
        raise CannotMeasure("no model is stored where --models says; `fsh embed sync` in a home folder of yours fetches it")
    shutil.copytree(f"{folder}/home", f"{folder}/real")
    shutil.copytree(models, f"{folder}/real/models")
    env = {**env, "FSH_HOME": f"{folder}/real", "FSH_EMBED_PROVIDER": "", "FSH_EMBED_MODEL": "", "HTTPS_PROXY": "http://127.0.0.1:9"}  # nobody listens there
    answer([fsh, "kb", "embed", "sync"], env, folder)
    if b'"mode":"hybrid"' not in answer([fsh, *MEANING], env, folder):
        raise CannotMeasure("the search did not use the model")
    return env


class Helper:
    """The helper process of the temporary home folder, started by a command as for a user."""

    def __init__(self, fsh: str, folder: str, env: dict[str, str]) -> None:
        self.fsh, self.folder, self.env = fsh, folder, {**env, "FSH_NO_DAEMON": ""}

    def status(self) -> dict:
        return json.loads(answer([self.fsh, "daemon", "status"], self.env, self.folder))["data"]

    def start(self) -> None:
        until = time.monotonic() + 60
        answer([self.fsh, *CARD], self.env, self.folder)
        while said := self.status():
            if any(m["ready"] for m in said.get("models", [])):
                return
            if time.monotonic() > until:
                raise CannotMeasure(f"the helper process is not ready after 60 s: {said.get('why') or said.get('models')}")
            time.sleep(0.2)

    def stop(self) -> None:
        answer([self.fsh, "daemon", "stop"], self.env, self.folder)


def hph_commands(cwd: str) -> tuple[dict[str, list[str]], dict[str, str]]:
    """The commands of hph to compare with. It only reads, without the helper process of hph, and prints nothing of what it reads."""
    hph = shutil.which("hph")
    if not hph:
        raise CannotMeasure("hph is not installed here, so there is nothing to compare with; leave out `--beside hph`")
    env = {**os.environ, "HPH_NO_DAEMON": "1"}

    def first_id(node: object) -> object:
        if isinstance(node, dict):
            return node["id"] if "id" in node else next((i for v in node.values() if (i := first_id(v)) is not None), None)
        return next((i for v in node if (i := first_id(v)) is not None), None) if isinstance(node, list) else None

    try:
        found = first_id(json.loads(answer([hph, "list", "--json"], env, cwd)))
    except ValueError:
        found = None
    if found is None:
        raise CannotMeasure("hph has no entry to read, so there is nothing to compare with; leave out `--beside hph`")
    return {"help": [hph, "--help"], "card": [hph, "show", str(found), "--json"]}, env


def measure(commands: dict[str, tuple[list[str], dict[str, str]]], rounds: int, cwd: str) -> dict[str, list[float]]:
    """Milliseconds of every command. Each round starts with another one, and two rounds before the first fill the caches of the disk."""
    names, out = list(commands), {n: [] for n in commands}
    for r in range(-2, rounds):
        for name in names[r % len(names):] + names[:r % len(names)]:
            cmd, env = commands[name]
            cmd = [a.replace("{n}", str(r + 3)) for a in cmd]
            started = time.perf_counter()
            answer(cmd, env, cwd)
            if r >= 0:
                out[name].append((time.perf_counter() - started) * 1000)
    return out


def report(lines: dict[str, Line], took: dict[str, list[float]], beside: bool) -> bool:
    """Prints a row per command and says whether every target is met."""
    met = True
    print(f"{'ms':<24}{'min':>8}{'median':>9}   target")
    for name, values in took.items():
        mid, verdict = statistics.median(values), ""
        if line := lines.get(name):
            if line.times_python:
                base, times, what = took["python alone"], line.times_python, "Python alone"
            elif beside and line.hph:
                base, times, what = took[f"hph {line.hph}"], BESIDE, f"hph {line.hph}"
            else:
                base, times, what = None, 1, ""
            limit = times * statistics.median(base) if base else line.limit_ms or 0
            met &= mid <= limit
            verdict = f"{'ok    ' if mid <= limit else 'MISSED'} at most {limit:.1f}" + (f" ({times:g} x {what}, here {mid / statistics.median(base):.2f} x)" if base else "")
            if base and line.limit_ms:
                verdict += f"; the fixed target is {line.limit_ms:g}"
        print(f"{name:<24}{min(values):>8.1f}{mid:>9.1f}   {verdict}".rstrip())
    return met


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--check", default="help,cold", help=f"one or more of {', '.join(CHECKS)}, with commas (default: help,cold)")
    p.add_argument("--beside", choices=["hph"])
    p.add_argument("--rounds", type=int, default=25, help="how often each command is started (default: 25)")
    p.add_argument("--fsh", default=str(ROOT / ".venv/bin/fsh"), help="the command to measure (default: the one of this checkout)")
    p.add_argument("--models", default=os.path.expanduser("~/.local/share/fsh/models"), help="where the model is stored, for warm and first; only read (default: models/ in the usual home folder)")
    a = p.parse_args(argv)
    checks = a.check.split(",")
    if unknown := [c for c in checks if c not in CHECKS]:
        p.error(f"unknown check {', '.join(unknown)}; there are {', '.join(CHECKS)}")
    if a.rounds < 1:
        p.error("--rounds must be at least 1")
    lines = {name: line for c in checks for name, line in CHECKS[c].items()}
    try:
        if not Path(a.fsh).is_file():
            raise CannotMeasure("fsh is not installed in this checkout; run `uv sync` first")
        with tempfile.TemporaryDirectory(prefix="fsh-bench-") as folder:
            env = invented_home(a.fsh, folder)
            envs, helper = {"alone": env}, None
            if any(line.how != "alone" for line in lines.values()):
                envs["meaning"] = with_the_model(a.fsh, folder, env, a.models)
                helper = Helper(a.fsh, folder, envs["meaning"])
                envs["warm"] = helper.env
            commands = {name: ([a.fsh, *line.argv], envs[line.how]) for name, line in lines.items()}
            if any(line.times_python for line in lines.values()):
                python = Path(a.fsh).parent / "python"
                commands["python alone"] = ([str(python) if python.exists() else sys.executable, "-c", "print()"], env)
            if a.beside:
                hph, hph_env = hph_commands(folder)
                commands |= {f"hph {n}": (hph[n], hph_env) for n in dict.fromkeys(line.hph for line in lines.values() if line.hph and not line.times_python)}
            warm = sum(line.how == "warm" for line in lines.values())
            try:
                if helper and warm:
                    helper.start()
                    answered = helper.status()["answered"]
                before = os.getloadavg()[0]
                took = measure(commands, a.rounds, folder)
                if helper and warm and (got := helper.status().get("answered", 0) - answered) != warm * (a.rounds + 2):
                    raise CannotMeasure(f"the helper process answered {got} of {warm * (a.rounds + 2)} warm commands; the others ran without it")
            finally:
                if helper and warm:
                    helper.stop()
            print(f"{a.rounds} rounds, all commands in turn; load {before:.1f} before and {os.getloadavg()[0]:.1f} after, {os.cpu_count()} processors")
            met = report(lines, took, bool(a.beside))
    except (CannotMeasure, OSError, subprocess.TimeoutExpired) as e:
        print(f"cannot measure: {e}", file=sys.stderr)
        return 2
    print("every target is met" if met else "a target is missed")
    return 0 if met else 1


if __name__ == "__main__":
    sys.exit(main())
