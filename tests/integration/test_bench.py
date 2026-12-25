"""`bench/scale.py` in its smallest size: it builds, measures, checks and leaves nothing behind."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from tests.conftest import clean_env

BENCH = [sys.executable, str(Path(__file__).resolve().parents[2] / "bench" / "scale.py"), "--size", "S", "--provider", "hashing"]


def run(tmp_path, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([*BENCH, *args], capture_output=True, text=True, timeout=300, env=clean_env(TMPDIR=str(tmp_path), **env))


def test_size_s_meets_every_target(tmp_path):
    r = run(tmp_path, "--check")
    assert r.returncode == 0, r.stdout + r.stderr
    for part in ("4 of 4 texts", "median ms", "min ms", "rounds", "peak memory", "400 cards, 2,000 text segments, 60 contents, 25 people", "Left out", "every target met"):
        assert part in r.stdout
    assert list(tmp_path.iterdir()) == []


def test_a_missed_target_is_exit_code_1(tmp_path):
    code = f"import runpy, sys\nsys.argv = {[*BENCH[1:], '--check', 'people']!r}\nfrom fsh.core import persons\nimport time\nreal = persons.list_persons\n" \
           "persons.list_persons = lambda *a, **k: (time.sleep(0.07), real(*a, **k))[1]\nrunpy.run_path(sys.argv[0], run_name='__main__')"
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=300, env=clean_env(TMPDIR=str(tmp_path)), cwd=Path(BENCH[1]).parents[1])
    assert r.returncode == 1 and "MISSED" in r.stdout and "graph" not in r.stdout, r.stdout + r.stderr
