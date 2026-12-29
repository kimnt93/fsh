"""`scripts/move_package.py` on a small scratch repository: the move, a second run, a branch with edits at the old paths."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "move_package.py"

# git finds a moved file by its likeness, so the files need some lines that do not change
BODY = "".join(f"def step_{i}(x):\n    return x + {i}\n\n\n" for i in range(20))
FILES = {
    "finsocnet/__init__.py": "",
    "finsocnet/cli.py": 'from finsocnet.core import config\nfrom finsocnet import skills\nP = {"kb": ("finsocnet.core.kb_cli", "main")}\n# run `finsocnet kb init`\n' + BODY,
    "finsocnet/core/config.py": 'import os\nLEVEL = os.getenv("FINSOCNET_LOG_LEVEL", "INFO")\nROOT = os.getenv("FINSOCNET_ROOT")\nIDENTITY = "~/.config/finsocnet/age.txt"\nNAME = "finsocnet-cli"\n',
    "finsocnet/core/embed.py": BODY + 'MODEL = "one"\n\n\ndef load():\n    return MODEL\n',
    "finsocnet/core/logo.bin": b"\x00finsocnet\xff",
    "tests/test_a.py": 'def test_a(monkeypatch):\n    from finsocnet.core import embed\n    monkeypatch.setenv("FINSOCNET_EMBED_PROVIDER", "hashing")\n    assert embed.load() == "one"\n',
    "pyproject.toml": '[project]\nname = "finsocnet"\n\n[project.scripts]\nfinsocnet = "finsocnet.cli:main"\n\n[tool.hatch.build.targets.wheel]\npackages = ["finsocnet"]\n',
    "README.md": "# FinSocNet\n\nA FinSocNet host. `uv run finsocnet kb init`, `finsocnet explore add`, then /finsocnet:search or `/finsocnet explore`.\n"
                 "The old name `finsocnet` stays. $FINSOCNET_HOME, FINSOCNET_RUN_ID, `finsocnet/core/`, `finsocnet/search.py` (gone since v2).\n"
                 "curl https://raw.githubusercontent.com/recursive-alpha/finsocnet/main/install.sh\n",
    "specs/README.md": "FinSocNet\n## 3. Architecture Decision Records (ADRs)\n`finsocnet session export`\n## 4. More\n`finsocnet kb`\n",
    "legacy/notes.md": "uv run finsocnet kb init\n",
    "evals/README.md": "`finsocnet eval run`\n",
    "evals/baseline/r.json": '{"cmd": "finsocnet eval run"}\n',
}


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false", *args], cwd=repo, check=True, capture_output=True, text=True).stdout


def move(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SCRIPT), "--root", str(repo), *args], capture_output=True, text=True)


def commit(repo: Path, message: str) -> None:
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", message)


def tree(repo: Path) -> dict[str, bytes]:
    return {str(p.relative_to(repo)): p.read_bytes() for p in sorted(repo.rglob("*")) if p.is_file() and ".git" not in p.parts}


@pytest.fixture
def scratch(tmp_path) -> Path:
    repo = tmp_path / "scratch"
    for rel, text in FILES.items():
        p = repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(text if isinstance(text, bytes) else text.encode())
    (repo / "finsocnet" / "cli.py").chmod(0o755)
    git(repo, "init", "-qb", "main")
    commit(repo, "start")
    return repo


def test_moves_the_package_and_renames_only_what_is_a_name(scratch):
    assert move(scratch, "--check").returncode == 1 and (scratch / "finsocnet").exists()
    assert move(scratch).returncode == 0
    t = {k: v.decode("utf-8", "replace") for k, v in tree(scratch).items()}
    assert not (scratch / "finsocnet").exists() and (scratch / "fsh/cli.py").stat().st_mode & 0o111
    assert t["fsh/cli.py"] == 'from fsh.core import config\nfrom fsh import skills\nP = {"kb": ("fsh.core.kb_cli", "main")}\n# run `fsh kb init`\n' + BODY
    assert t["fsh/core/config.py"] == 'import os\nLEVEL = config.setting("LOG_LEVEL", "INFO")\nROOT = os.getenv("FINSOCNET_ROOT")\nIDENTITY = "~/.config/finsocnet/age.txt"\nNAME = "finsocnet-cli"\n'
    assert (scratch / "fsh/core/logo.bin").read_bytes() == FILES["finsocnet/core/logo.bin"]
    assert "from fsh.core import embed" in t["tests/test_a.py"] and '"FSH_EMBED_PROVIDER"' in t["tests/test_a.py"]
    assert t["pyproject.toml"].count('"fsh"') == 2 and '\nfsh = "fsh.cli:main"\nfinsocnet = "fsh.cli:main"\n' in t["pyproject.toml"]
    assert t["README.md"] == ("# fsh\n\nAn fsh host. `uv run fsh kb init`, `fsh explore add`, then /finsocnet:search or `/finsocnet explore`.\n"
                              "The old name `finsocnet` stays. $FINSOCNET_HOME, FSH_RUN_ID, `fsh/core/`, `finsocnet/search.py` (gone since v2).\n"
                              "curl https://raw.githubusercontent.com/kimnt93/fsh/main/install.sh\n")  # the address on the day of that move
    assert t["specs/README.md"] == "fsh\n## 3. Architecture Decision Records (ADRs)\n`finsocnet session export`\n## 4. More\n`fsh kb`\n"
    assert t["legacy/notes.md"] == FILES["legacy/notes.md"] and t["evals/baseline/r.json"] == FILES["evals/baseline/r.json"] and t["evals/README.md"] == "`fsh eval run`\n"


def test_a_second_run_changes_nothing(scratch):
    assert move(scratch).returncode == 0
    first = tree(scratch)
    again = move(scratch)
    assert again.returncode == 0 and "Nothing to do" in again.stdout and tree(scratch) == first
    assert move(scratch, "--check").returncode == 0


def test_a_run_that_was_stopped_half_way_is_finished_by_the_next(scratch, tmp_path):
    assert move(scratch).returncode == 0
    done = tree(scratch)
    git(scratch, "checkout", "-q", "--", ".")  # the old files are back beside the new ones, as after a stop between copy and removal
    assert (scratch / "finsocnet/cli.py").exists() and (scratch / "fsh/cli.py").exists()
    assert move(scratch).returncode == 0
    assert tree(scratch) == done


def test_a_branch_with_edits_at_the_old_paths_moves_twice_and_rebases(scratch):
    git(scratch, "checkout", "-qb", "work")
    embed = scratch / "finsocnet/core/embed.py"
    embed.write_text(embed.read_text().replace("return MODEL", "return MODEL.upper()"))
    (scratch / "finsocnet/core/vectors.py").write_text("from finsocnet.core import embed\n" + BODY)
    commit(scratch, "edit at the old paths")
    (scratch / "finsocnet/core/untracked.py").write_text("from finsocnet.core import vectors\n")
    assert move(scratch).returncode == 0
    first = tree(scratch)
    assert move(scratch).returncode == 0 and tree(scratch) == first
    assert first["fsh/core/embed.py"].endswith(b"return MODEL.upper()\n") and first["fsh/core/vectors.py"] == b"from fsh.core import embed\n" + BODY.encode()
    assert first["fsh/core/untracked.py"] == b"from fsh.core import vectors\n" and not (scratch / "finsocnet").exists()
    commit(scratch, "move")

    # `main` moved, too, and was edited by hand since: the branch comes on top of it with both changes
    git(scratch, "checkout", "-q", "main")
    assert move(scratch).returncode == 0
    commit(scratch, "move on main")
    (scratch / "fsh/cli.py").write_text((scratch / "fsh/cli.py").read_text() + "HAND_EDIT = 1\n")
    commit(scratch, "a hand edit on main")
    git(scratch, "checkout", "-q", "work")
    r = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "merge.directoryRenames=true", "rebase", "main"], cwd=scratch, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    assert move(scratch, "--check").returncode == 0
    after = tree(scratch)
    assert after["fsh/core/embed.py"] == first["fsh/core/embed.py"] and after["fsh/core/vectors.py"] == first["fsh/core/vectors.py"] and b"HAND_EDIT" in after["fsh/cli.py"]


def test_a_branch_rebases_first_when_main_changed_a_renamed_line_again(scratch):
    git(scratch, "checkout", "-qb", "work")
    (scratch / "finsocnet/core/vectors.py").write_text("from finsocnet.core import embed\n" + BODY)
    commit(scratch, "a new file at the old path")
    git(scratch, "checkout", "-q", "main")
    assert move(scratch).returncode == 0
    commit(scratch, "move on main")
    (scratch / "README.md").write_text("# fsh, edited by hand\n")
    commit(scratch, "a hand edit of a renamed line")
    git(scratch, "checkout", "-q", "work")
    git(scratch, "-c", "merge.directoryRenames=true", "rebase", "-q", "main")
    assert move(scratch).returncode == 0
    after = tree(scratch)
    assert after["fsh/core/vectors.py"] == b"from fsh.core import embed\n" + BODY.encode() and after["README.md"] == b"# fsh, edited by hand\n"
    assert not (scratch / "finsocnet").exists()


def test_a_migration_changes_only_its_imports(scratch):
    (scratch / "migrations").mkdir()
    (scratch / "migrations/003_v2.py").write_text('"""FinSocNet v2, see `finsocnet kb init`."""\nfrom finsocnet.core import config\n')
    (scratch / "migrations/001_first.sql").write_text("-- FinSocNet\n")
    commit(scratch, "migrations")
    assert move(scratch).returncode == 0
    assert (scratch / "migrations/003_v2.py").read_text() == '"""FinSocNet v2, see `finsocnet kb init`."""\nfrom fsh.core import config\n'
    assert (scratch / "migrations/001_first.sql").read_text() == "-- FinSocNet\n"


def test_two_different_versions_of_a_file_stop_it_before_any_change(scratch):
    (scratch / "fsh/core").mkdir(parents=True)
    (scratch / "fsh/core/embed.py").write_text("MODEL = 'two'\n")
    before = tree(scratch)
    r = move(scratch)
    assert r.returncode == 2 and "finsocnet/core/embed.py and fsh/core/embed.py" in r.stderr and tree(scratch) == before


def test_this_repository_has_no_old_name_left():
    r = move(ROOT, "--check")
    assert r.returncode == 0, r.stdout
