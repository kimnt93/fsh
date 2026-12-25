"""`bench/scale.py` in its smallest size: it builds, measures, checks and leaves nothing behind."""

from __future__ import annotations

import runpy
import subprocess
import sys
from pathlib import Path

from tests.conftest import clean_env

BENCH = [sys.executable, str(Path(__file__).resolve().parents[2] / "bench" / "scale.py"), "--size", "S", "--provider", "hashing"]


def run(tmp_path, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([*BENCH, *args], capture_output=True, text=True, timeout=300, env=clean_env(TMPDIR=str(tmp_path), **env))


def test_size_s_meets_every_target(tmp_path):
    """Without the rows `command`: other tests run beside this one, and the start of a process then takes as long as they let it."""
    r = run(tmp_path, "--check", "words,common,person,people,graph")
    assert r.returncode == 0, r.stdout + r.stderr
    for part in ("4 of 4 texts", "median ms", "min ms", "rounds", "peak memory", "400 cards, 2,000 text segments, 60 contents, 25 people", "Left out", "every target met"):
        assert part in r.stdout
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


def test_a_missed_target_is_exit_code_1(tmp_path):
    code = f"import runpy, sys\nsys.argv = {[*BENCH[1:], '--check', 'people']!r}\nfrom fsh.core import persons\nimport time\nreal = persons.list_persons\n" \
           "persons.list_persons = lambda *a, **k: (time.sleep(0.07), real(*a, **k))[1]\nrunpy.run_path(sys.argv[0], run_name='__main__')"
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=300, env=clean_env(TMPDIR=str(tmp_path)), cwd=Path(BENCH[1]).parents[1])
    assert r.returncode == 1 and "MISSED" in r.stdout and "graph" not in r.stdout, r.stdout + r.stderr
