"""fsh starts with every Python that `pyproject.toml` allows: one lowest version, the same in each text, in the installer and in the checks of a pull request."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
LOWEST = re.fullmatch(r">=(3\.\d+)", tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["requires-python"])[1]
SAYS = re.compile(r"Python\s*(?:≥|>=)\s*(3\.\d+)|Python \((3\.\d+) or newer\)|--python [\"']?>=(3\.\d+)")


def named(path: str) -> list[str]:
    return [next(v for v in found if v) for found in SAYS.findall((ROOT / path).read_text(encoding="utf-8"))]


@pytest.mark.parametrize("path", ["README.md", "INSTALL.md", "docs/getting-started.md", "install.sh", "skills/knowledge-db/SKILL.md", "specs/00-conventions.md"])
def test_each_text_names_the_lowest_version(path):
    assert named(path) and set(named(path)) == {LOWEST}


def test_the_lock_file_is_made_for_it():
    assert tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))["requires-python"] == f">={LOWEST}"


def test_a_pull_request_is_checked_with_the_lowest_version_and_a_newer_one():
    """The lowest one starts `fsh --help` and runs the unit tests; the whole check runs with a newer one."""
    jobs = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8"))["jobs"]
    runs = {v: "\n".join(s.get("run", "") for s in job["steps"]) for job in jobs.values() for s in job["steps"] if (v := s.get("with", {}).get("python-version"))}
    assert "fsh --help" in runs[LOWEST] and "pytest -q tests/unit" in runs[LOWEST]
    assert any("make verify" in said and int(v.split(".")[1]) > int(LOWEST.split(".")[1]) for v, said in runs.items())
