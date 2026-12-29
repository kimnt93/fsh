"""`install.sh` in a temporary home folder: real git on local repositories, and a `uv` that only writes down what it was asked."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from tests.conftest import clean_env, old_database

ROOT = Path(__file__).resolve().parents[2]
GITHUB = "https://github.com/lazyquant-org/fsh"
OLD_WRAPPER = '#!/usr/bin/env bash\nexec uv run --project "{0}" finsocnet "$@"\n'
UV = """#!/usr/bin/env bash
echo "$*" >> "$HOME/uv.log"
[ -z "${UV_FAILS:-}" ] || exit 1
for name in fsh finsocnet; do printf '#!/bin/sh\\necho "$@" >> "$HOME/fsh.log"\\n' > "$UV_TOOL_BIN_DIR/$name"; chmod +x "$UV_TOOL_BIN_DIR/$name"; done
"""


def git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args], cwd=cwd, check=True, capture_output=True)


@pytest.fixture
def home(tmp_path) -> Path:
    """A home folder with a stub `uv`, in which the address of GitHub leads to a local repository: first the old name, then the new one."""
    home, origin = tmp_path / "home", tmp_path / "origin"
    (home / "stub").mkdir(parents=True)
    (home / "stub/uv").write_text(UV)
    (home / "stub/uv").chmod(0o755)
    (home / ".gitconfig").write_text(f'[url "{origin.as_uri()}"]\n\tinsteadOf = {GITHUB}.git\n[safe]\n\tdirectory = *\n')
    origin.mkdir()
    git(origin, "init", "-q", "-b", "main")
    for name in ("finsocnet", "fsh"):
        (origin / "pyproject.toml").write_text(f'[project]\nname = "{name}"\n')
        (origin / ".gitignore").write_text("data/\n")
        git(origin, "add", ".")
        git(origin, "commit", "-qm", name)
    return home


def install(home: Path, *args: str, script: Path | None = None, **settings: str) -> subprocess.CompletedProcess:
    env = clean_env(HOME=str(home), PATH=f"{home / 'stub'}:/usr/bin:/bin", **settings)
    env.pop("GIT_DIR", None)
    piped = {"input": (ROOT / "install.sh").read_text()} if script is None else {}
    return subprocess.run(["bash", *([str(script)] if script else ["-s", "--"]), *args], cwd=home, env=env, capture_output=True, text=True, timeout=60, **piped)


def log(home: Path, name: str) -> list[str]:
    return (home / name).read_text().splitlines() if (home / name).exists() else []


def files(folder: Path) -> dict[str, bytes]:
    return {str(p.relative_to(folder)): p.read_bytes() for p in folder.rglob("*") if p.is_file() and ".git" not in p.relative_to(folder).parts}


def old_clone(home: Path) -> Path:
    """What the installer before the new name left: a clone with data, and a small script `finsocnet`."""
    clone = home / ".local/share/finsocnet"
    git(home, "clone", "-q", (home.parent / "origin").as_uri(), str(clone))
    git(clone, "reset", "-q", "--hard", "HEAD~1")
    old_database(clone / "data/knowledge.db")
    (home / ".local/bin").mkdir(parents=True)
    (home / ".local/bin/finsocnet").write_text(OLD_WRAPPER.format(clone))
    return clone


def test_a_checkout_installs_itself(home, tmp_path):
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    for f in ("install.sh", "pyproject.toml"):
        shutil.copy(ROOT / f, checkout / f)
    r = install(home, script=checkout / "install.sh")
    assert r.returncode == 0, r.stderr
    assert log(home, "uv.log") == [f"tool install --quiet --python >=3.12 --reinstall-package fsh --editable {checkout}"]
    assert log(home, "fsh.log") == ["install all", "home --ui"]


def test_without_a_checkout_the_package_comes_from_github_and_no_code_goes_into_the_data_folder(home):
    r = install(home)
    assert r.returncode == 0, r.stderr
    assert log(home, "uv.log") == [f"tool install --quiet --python >=3.12 --reinstall-package fsh fsh @ git+{GITHUB}"]
    assert log(home, "fsh.log") == ["install all", "home --ui"]
    assert not (home / ".local/share").exists()


def test_the_old_word_for_a_computer_that_sends_sessions_installs_nothing(home):
    r = install(home, "--local")
    assert r.returncode != 0 and "fsh site import" in r.stderr
    assert not (home / ".local/bin/fsh").exists() and not log(home, "uv.log")


def test_an_old_clone_is_updated_and_its_data_stays_in_use(home):
    clone = old_clone(home)
    before = files(clone / "data")
    r = install(home)
    assert r.returncode == 0, r.stderr
    assert 'name = "fsh"' in (clone / "pyproject.toml").read_text() and files(clone / "data") == before
    assert log(home, "uv.log") == [f"tool install --quiet --python >=3.12 --reinstall-package fsh --editable {clone}"]
    assert sorted(p.name for p in (home / ".local/bin").iterdir()) == ["finsocnet", "fsh"]
    assert "exec uv run" not in (home / ".local/bin/finsocnet").read_text()


@pytest.mark.parametrize("fault", ["the clone has edits of the user", "uv fails"])
def test_a_failed_update_leaves_the_old_command_and_the_data(home, fault):
    clone = old_clone(home)
    if fault != "uv fails":
        (clone / "pyproject.toml").write_text("my edit\n")
    before = files(clone / "data")
    r = install(home, UV_FAILS="1" if fault == "uv fails" else "")
    assert r.returncode != 0 and files(clone / "data") == before
    assert [p.name for p in (home / ".local/bin").iterdir()] == ["finsocnet"]
    assert (home / ".local/bin/finsocnet").read_text() == OLD_WRAPPER.format(clone)
    assert fault == "uv fails" or (log(home, "uv.log") == [] and (clone / "pyproject.toml").read_text() == "my edit\n")


def test_the_environment_of_an_old_clone_keeps_the_old_command(home):
    clone = old_clone(home)
    (clone / ".venv/lib/python3.12/site-packages/finsocnet-2.0.0.dist-info").mkdir(parents=True)
    assert install(home).returncode == 0
    assert log(home, "uv.log")[1:] == [f"pip uninstall --quiet --python {clone}/.venv finsocnet", f"sync --quiet --project {clone} --inexact --reinstall-package fsh"]


def test_a_folder_that_holds_data_but_is_no_clone_is_left_alone(home):
    old = home / ".local/share/finsocnet"
    old_database(old / "data/knowledge.db")
    before = files(old)
    r = install(home)
    assert r.returncode == 1 and f"fsh home move --from {old}/data" in r.stderr
    assert files(old) == before and log(home, "uv.log") == []


def test_code_is_never_cloned_into_the_data_folder(home):
    r = install(home, FSH_DIR=str(home / ".local/share/fsh"))
    assert r.returncode == 1 and "is the data folder" in r.stderr and not (home / ".local/share/fsh").exists()
    r = install(home, FSH_DIR=str(home / "code"))
    assert r.returncode == 0 and 'name = "fsh"' in (home / "code/pyproject.toml").read_text()
    assert log(home, "uv.log") == [f"tool install --quiet --python >=3.12 --reinstall-package fsh --editable {home / 'code'}"]
