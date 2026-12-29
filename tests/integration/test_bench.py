"""`bench/scale.py` in its smallest size: it builds, measures, checks and leaves nothing behind."""

from __future__ import annotations

import runpy
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from tests.conftest import clean_env

ROOT = Path(__file__).resolve().parents[2]
BENCH = [sys.executable, str(ROOT / "bench" / "scale.py"), "--size", "S", "--provider", "hashing"]


FILE = {"DATABASE_BACKEND": "sqlite"}  # the bench measures the store in a file, whatever this run is for


def run(tmp_path, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([*BENCH, *args], capture_output=True, text=True, timeout=300, env=clean_env(**FILE, TMPDIR=str(tmp_path), **env))


def test_size_s_meets_every_target(tmp_path):
    """Without the rows `command`: other tests run beside this one, and the start of a process then takes as long as they let it."""
    r = run(tmp_path, "--check", "words,common,person,people,graph")
    assert r.returncode == 0, r.stdout + r.stderr
    for part in ("4 of 4 texts", "load average before: ", "load average after: ", "median ms", "min ms", "rounds", "peak memory", "400 cards, 2,000 text segments, 60 contents, 25 people", "Left out", "every target met"):
        assert part in r.stdout
    graphs = [line for line in r.stdout.splitlines() if line.startswith("graph: two steps")]
    assert [line[:52].strip() for line in graphs] == [f"graph: two steps from the busiest {what}" for what in ("card", "person", "term")] and r.stdout.count("graph: usual: two steps") == 3
    assert all(line[79:87].split() == ["-"] and "nodes" in line for line in graphs), "at this size only the answer of the graph is checked"
    assert list(tmp_path.iterdir()) == []


def test_the_whole_command_is_measured(tmp_path):
    r = run(tmp_path, "--check", "command")
    lines = r.stdout.splitlines()
    rows = [i for i, line in enumerate(lines) if line.startswith("command: word search, new process")]
    assert r.returncode in (0, 1) and len(rows) == 3, r.stdout + r.stderr
    for i in rows:
        assert "hits, lexical" in lines[i] and " 120 " in lines[i] and " 25 " in lines[i] and " 0 hits" not in lines[i]
        assert lines[i + 1].startswith("  info: Python alone, in the same rounds") and lines[i + 1].split()[-2:] == ["25", "-"]


def test_the_targets_of_the_command_depend_on_the_size():
    scale = runpy.run_path(BENCH[1])
    targets, sizes = scale["COMMAND_TARGETS"], scale["SIZES"]
    assert targets == {sizes["S"]: (120, 120), sizes["L"]: (250, 700)}, "issue 4, Notes; size M has none"


def test_the_graph_has_its_target_at_full_size_and_a_wrong_answer_is_missed_at_every_size(tmp_path):
    scale = runpy.run_path(BENCH[1])
    assert scale["GRAPH_TARGETS"] == {scale["SIZES"]["L"]: 100}, "issue 24, Done when"
    code = f"import runpy, sys\nsys.argv = {[*BENCH[1:], '--check', 'graph']!r}\nfrom fsh.core import graph\nreal = graph.graph\n" \
           "graph.graph = lambda *a, **k: {**(r := real(*a, **k)), 'total': r['total'] + 1000}\nrunpy.run_path(sys.argv[0], run_name='__main__')"
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=300, env=clean_env(**FILE, TMPDIR=str(tmp_path)), cwd=Path(BENCH[1]).parents[1])
    assert r.returncode == 1 and r.stdout.count("MISSED") >= 4, r.stdout + r.stderr


def test_a_missed_target_is_exit_code_1(tmp_path):
    code = f"import runpy, sys\nsys.argv = {[*BENCH[1:], '--check', 'people']!r}\nfrom fsh.core import persons\nimport time\nreal = persons.list_persons\n" \
           "persons.list_persons = lambda *a, **k: (time.sleep(0.07), real(*a, **k))[1]\nrunpy.run_path(sys.argv[0], run_name='__main__')"
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=300, env=clean_env(**FILE, TMPDIR=str(tmp_path)), cwd=Path(BENCH[1]).parents[1])
    assert r.returncode == 1 and "MISSED" in r.stdout and "graph" not in r.stdout, r.stdout + r.stderr


@pytest.mark.skipif(sys.platform != "linux", reason="the helper process runs on Linux only")
def test_the_server_of_the_dashboard_is_compared_with_the_helper_alone():
    """Both answer the same; the time is only looked at when nothing else runs."""
    with tempfile.TemporaryDirectory(prefix="fsh-b-", dir="/tmp") as folder:  # the path of a socket has at most 107 characters
        r = subprocess.run([sys.executable, str(ROOT / "bench" / "dashboard.py"), "--size", "S"], capture_output=True, text=True, timeout=300, env=clean_env(**FILE, TMPDIR=folder))
        assert r.returncode == 0 and "the target " in r.stdout, r.stdout + r.stderr
        assert [line.split(":")[0] for line in r.stdout.splitlines() if line.startswith("card")] == ["card", "card"]
        assert list(Path(folder).iterdir()) == []
