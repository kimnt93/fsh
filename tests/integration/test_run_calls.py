"""`fsh.run.run()` for several callers at a time in one process, and what a command may load and read before it answers (FSH-02)."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable

import pytest

from fsh.cli import caller
from fsh.run import Ctx, Reply, run, wants_stdin
from tests import as_person, stores
from tests.integration import kb_cases as kb

FSH = str(Path(sys.executable).parent / "fsh")
CALLERS = 4


@pytest.fixture
def callers(tmp_path, monkeypatch) -> list[Ctx]:
    """Four callers that differ in all: database, home, folder, drawing, width, run and standard input."""
    monkeypatch.setenv("FSH_EMBED_PROVIDER", "hashing")  # `embed.py` does not take the one of `Ctx` yet
    out = []
    for i in range(CALLERS):
        folder = tmp_path / f"caller{i}"
        folder.mkdir()
        kb.prepare(folder, "card")
        db = str(folder / "home/knowledge.db")
        ctx = Ctx(db, str(folder / "home"), str(folder), "hashing", "", 1, i % 2 == 1, (0, 70, 0, 160)[i], "2026-12-25T10:00:00Z", json.dumps(kb.card(subject=f"asked by caller {i}")))
        assert run(["person", "upsert", "--file", "-"], ctx._replace(stdin=json.dumps({"id": f"caller-{i}", "canonical_name": f"Caller {i}"}))).code == 0
        (folder / "same.json").write_text(json.dumps(kb.card(kind="nosuch", claim=f"claim of caller {i}")), encoding="utf-8")
        out.append(ctx)
    return out


def at_once(jobs: list[Callable[[], Reply]]) -> list[Reply]:
    """All jobs side by side, started together, with the threads taking turns as often as Python allows."""
    gate, often = threading.Barrier(len(jobs)), sys.getswitchinterval()

    def start(job: Callable[[], Reply]) -> Reply:
        gate.wait(30)
        return job()

    sys.setswitchinterval(1e-5)
    try:
        with ThreadPoolExecutor(len(jobs)) as pool:
            return list(pool.map(start, jobs))
    finally:
        sys.setswitchinterval(often)


def same(reply: Reply) -> tuple[int, str, str]:
    """A reply without the time it took; the colours stay."""
    return reply.code, re.sub(r' *(\x1b\[\d*m)*\d+ ms|"elapsed_ms": ?\d+', "<ms>", reply.out), reply.err


READING = (["person", "list"], ["person", "get", "example-swing-trader"], ["card", "get", "1", "--citations"], ["search", "breakout"], ["card", "validate", "--file", "-"],
           ["card", "validate", "--file", "same.json"], ["stats"], ["card", "get", "99"], ["card", "--help"], ["card", "nosuch"], ["query", "--sql", "SELECT id FROM persons ORDER BY id"], ["card", "list", "--format", "text"])


def test_calls_side_by_side_answer_as_they_do_alone(callers, capfd):
    before = os.getcwd(), dict(os.environ)
    alone = {(i, n): same(run(argv, ctx)) for i, ctx in enumerate(callers) for n, argv in enumerate(READING)}
    assert len({alone[i, 0] for i in range(CALLERS)}) == CALLERS  # four callers, four answers
    assert all(len({alone[i, n] for i in range(CALLERS)}) >= 2 for n in range(len(READING)) if n != 9)  # drawn or JSON at least
    for shift in range(len(READING)):  # every command beside others, and every caller with each
        jobs = [(i, (n * 5 + shift) % len(READING)) for i in range(CALLERS) for n in (0, 1)]
        got = at_once([lambda i=i, n=n: run(READING[n], callers[i]) for i, n in jobs])
        for (i, n), reply in zip(jobs, got):
            assert same(reply) == alone[i, n], (READING[n], f"caller {i}")
    assert capfd.readouterr() == ("", "") and (os.getcwd(), dict(os.environ)) == before


def test_writes_side_by_side_stay_in_their_own_database(callers):
    got = at_once([lambda i=i, n=n: run(["gap", "add", "--query", f"question {n} of caller {i}", "--verdict", "no_answer"], callers[i]) for i in range(CALLERS) for n in range(2)])
    assert [r.code for r in got] == [0] * len(got)
    for i, ctx in enumerate(callers):
        gaps = json.loads(run(["gap", "list"], ctx._replace(ui=False)).out)["data"]["gaps"]
        assert {n for n in range(2) for g in gaps if g["query"] == f"question {n} of caller {i}"} == {0, 1} and not any(f"caller {o}" in g["query"] for g in gaps for o in range(CALLERS) if o != i)


def test_writes_side_by_side_in_one_database_are_all_kept(callers):
    ctx = callers[0]
    got = at_once([lambda n=n: run(["run", "start", "--skill", "demo", "--goal", f"goal {n}"], ctx) for n in range(6)])
    assert [r.code for r in got] == [0] * 6 and len({r.out for r in got}) == 6
    goals = {r["goal"] for r in json.loads(run(["run", "list", "--skill", "demo"], ctx).out)["data"]["runs"]}
    assert goals >= {f"goal {n}" for n in range(6)}


FIRST_CALLS = """
import json, sys, threading
from concurrent.futures import ThreadPoolExecutor
sys.setswitchinterval(1e-5)
from fsh.run import Ctx, run
gate = threading.Barrier(4)
def one(folder):
    gate.wait(30)
    r = run(["search", "breakout"], Ctx(sys.argv[2] or folder + "/home/knowledge.db", folder + "/home", folder, "hashing", "", None, False, 0, sys.argv[1], None))
    return r.code, json.loads(r.out).get("data"), r.err
with ThreadPoolExecutor(4) as pool:
    print(json.dumps(list(pool.map(one, sys.argv[3:]))))
"""


def test_the_first_calls_of_a_process_may_come_together(callers, tmp_path):
    """The search index is loaded on its first use: threads that come meanwhile must wait for all of it."""
    folders = [c.cwd for c in callers]
    server = stores.settings(callers[0].db)  # one process knows one server: there all four ask the same store
    p = subprocess.run([sys.executable, "-c", FIRST_CALLS, callers[0].now, str(stores.database(callers[0].db)) if server else "", *folders], capture_output=True, text=True,
                       env={**kb.environment(tmp_path, {}), **server}, timeout=60)
    assert p.returncode == 0, p.stderr
    alone = json.loads(run(["search", "breakout"], callers[0]).out)["data"]
    assert alone["results"] and json.loads(p.stdout) == [[0, alone, ""]] * 4


# --- standard input ---------------------------------------------------------------------------------------

def test_only_a_dash_asks_for_standard_input():
    assert wants_stdin(["card", "validate", "--file", "-"]) and wants_stdin(["kb", "card", "validate", "--file=-"]) and wants_stdin(["card", "search", "--query-card", "-"])
    for argv in (["stats"], ["card", "validate", "--file", "a.json"], ["search", "-"], ["search", "--", "-"], ["card", "validate", "--file", "-", "--nosuch"], ["card", "validate", "--file", "-", "-h"], ["nosuch", "-"], []):
        assert not wants_stdin(argv), argv


@pytest.mark.parametrize("argv", [["stats"], ["--help"], ["card", "get", "1"], ["search", "breakout"], ["card", "validate", "--file", "k.json"], ["card", "nosuch"], []])
def test_an_open_pipe_does_not_stop_a_command_that_reads_nothing(argv, tmp_path):
    kb.prepare(tmp_path, "words only")
    (tmp_path / "k.json").write_text(json.dumps(kb.card()), encoding="utf-8")
    p = subprocess.Popen([FSH, *argv], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, cwd=tmp_path, env=kb.environment(tmp_path, {}))
    try:
        assert p.stdout and p.stdout.read()  # nothing is written into the pipe, and it stays open
        assert p.wait(30) in (0, 2)
    finally:
        p.kill()
        p.communicate()


def test_a_closed_standard_input_is_an_empty_one(tmp_path):
    kb.prepare(tmp_path, "card")
    p = subprocess.run(["/bin/sh", "-c", 'exec "$0" -c "$1" card validate --file - <&-', sys.executable, as_person.MAIN], capture_output=True, text=True, cwd=tmp_path, env=kb.environment(tmp_path, {}), timeout=60)
    assert p.returncode == 6 and "not valid JSON" in p.stdout, p.stderr


# --- what the client says of itself, and what is loaded -----------------------------------------------------

def test_the_client_describes_itself_once(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for k, v in {"FSH_HOME": str(tmp_path / "h"), "FSH_RUN_ID": "12", "FSH_EMBED_PROVIDER": "hashing", "FSH_EMBED_MODEL": "m", "COLUMNS": "91"}.items():
        monkeypatch.setenv(k, v)
    ctx = caller(["stats"], True)
    assert ctx._replace(now="", width=0) == Ctx(str(tmp_path / "h/knowledge.db"), str(tmp_path / "h"), str(tmp_path), "hashing", "m", 12, True, 0, "", None)
    assert abs(kb.calendar.timegm(time.strptime(ctx.now, "%Y-%m-%dT%H:%M:%SZ")) - time.time()) < 5


HEAVY = ("numpy", "yaml", "jsonschema")
LOADED = """
import sys
from fsh.cli import main
sys.argv = ["fsh", *sys.argv[1:]]
code = 0
try:
    main()
except SystemExit as e:
    code = e.code or 0
print("LOADED", code, *sorted(m for m in sys.modules if "." not in m), file=sys.stderr)
"""


@pytest.mark.parametrize("argv", [["--help"], ["kb", "--help"], ["card", "get", "1"], ["person", "get", "example-swing-trader"], ["search", "breakout"], ["search", "--mode", "lexical", "breakout"]])
def test_nothing_heavy_is_loaded_for_a_small_answer(argv, tmp_path):
    """A word search is one in a database without vectors; with vectors `cards.search` asks `embed` for them even in the mode `lexical`."""
    kb.prepare(tmp_path, "words only")
    p = subprocess.run([sys.executable, "-c", LOADED, *argv], capture_output=True, text=True, cwd=tmp_path, env=kb.environment(tmp_path, {}), timeout=60)
    said = p.stderr.splitlines()[-1].split()
    assert said[:2] == ["LOADED", "0"] and p.stdout, p.stderr
    assert not set(HEAVY) & set(said), argv
    if argv == ["--help"]:  # half of its time is the start of Python itself
        assert not {"json", "pathlib", "shutil", "sqlite3", "typing"} & set(said)


def test_the_late_module_is_the_real_one_after_its_first_use(tmp_path):
    code = ("import sys; from fsh import run; from fsh.core import cards, embed as early; assert 'numpy' not in sys.modules; "
            "import importlib; importlib.import_module('fsh.core.embed'); assert 'numpy' not in sys.modules; early.has_vectors; assert 'numpy' not in sys.modules; "
            "early.KINDS if hasattr(early, 'KINDS') else early.sync; assert 'numpy' in sys.modules; from fsh.core import embed; assert embed is early is cards.embed; "
            "assert type(embed).__name__ == 'module' and embed.has_vectors.__module__ == 'fsh.core.embed' and hasattr(embed.has_vectors, '__code__') and not hasattr(embed, '_has_vectors')")
    p = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=kb.environment(tmp_path, {}), timeout=60)
    assert p.returncode == 0, p.stderr
