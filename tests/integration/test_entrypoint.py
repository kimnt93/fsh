"""`docker-entrypoint.sh` without a container: a stand-in for `uv` in an invented home, and once the real commands against a server that refuses the login."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from urllib.parse import quote

import pytest

from fsh.core import pg
from tests import stores
from tests.conftest import clean_env

SCRIPT = Path(__file__).resolve().parents[2] / "docker-entrypoint.sh"
UV = """#!/usr/bin/env bash
echo "$*" >> "$HOME/uv.log"
echo "answer of $4"; echo "error of $4" >&2
case "$4" in init) exit "$INIT_ENDS";; migrate) exit "$MIGRATE_ENDS";; esac
"""
INIT, MIGRATE = "run fsh kb init", "run fsh kb migrate"


@pytest.fixture
def home(tmp_path) -> Path:
    """`mkdir` makes the folder of the image, which is not there outside of a container: here it only writes it down."""
    (tmp_path / "bin").mkdir()
    for name, text in {"uv": UV, "mkdir": '#!/bin/sh\necho "$*" >> "$HOME/mkdir.log"\n'}.items():
        (tmp_path / "bin" / name).write_text(text)
        (tmp_path / "bin" / name).chmod(0o755)
    return tmp_path


def start(home: Path, *command: str, init: int = 0, migrate: int = 0, **settings: str) -> subprocess.CompletedProcess[str]:
    env = clean_env(HOME=str(home), PATH=f"{home / 'bin'}:/usr/bin:/bin", INIT_ENDS=str(init), MIGRATE_ENDS=str(migrate), **settings)
    return subprocess.run(["bash", str(SCRIPT), *command], cwd=home, env=env, capture_output=True, text=True, timeout=120)


def asked(home: Path) -> list[str]:
    return (home / "uv.log").read_text().splitlines()


SAYS = ("sh", "-c", 'printf "%s|" "$@"; echo its own error >&2; exit 5', "sh", "two words", "", "a'b $HOME")
SAID = "two words||a'b $HOME|"


def test_init_works_and_the_command_starts(home):
    p = start(home, *SAYS)
    assert (p.stdout, p.returncode) == (SAID, 5), "the output is that of the command alone, with its words as they were given and its exit code"
    assert p.stderr.splitlines() == ["answer of init", "error of init", "its own error"]
    assert asked(home) == [INIT] and (home / "mkdir.log").read_text() == "-p /app/data/backups\n"


def test_init_fails_and_migrate_works(home):
    p = start(home, *SAYS, init=6)
    assert (p.stdout, p.returncode) == (SAID, 5) and asked(home) == [INIT, MIGRATE]
    assert p.stderr.splitlines() == ["answer of init", "error of init", "answer of migrate", "error of migrate", "its own error"]


def test_both_fail_and_the_command_does_not_start(home):
    p = start(home, "touch", str(home / "started"), init=6, migrate=7)
    assert (p.stdout, p.returncode) == ("", 7) and asked(home) == [INIT, MIGRATE] and not (home / "started").exists()
    assert p.stderr.splitlines() == ["answer of init", "error of init", "answer of migrate", "error of migrate"], "both reasons can be read"


def test_a_server_that_refuses_the_login_is_named_without_its_password(home):
    parts, word = pg._given(stores.on_a_server(ready=False)), "pl@nted w/rd"
    (home / "bin/uv").write_text(f'#!/usr/bin/env bash\nshift 2\nexec "{Path(sys.executable).parent / "fsh"}" "$@"\n')
    dsn = f"postgresql://{parts['user']}:{quote(word, safe='')}@{parts['host']}:{parts['port']}/{parts['dbname']}"
    p = start(home, "touch", str(home / "started"), DATABASE_BACKEND="postgres", DATABASE_DSN=dsn)
    assert p.returncode != 0 and p.stdout == "" and not (home / "started").exists()
    assert p.stderr.count("password authentication failed") == 2 and '"command":"kb.init"' in p.stderr and '"command":"kb.migrate"' in p.stderr, p.stderr
    assert not [f for f in (word, quote(word, safe=""), "nted") if f in p.stderr], p.stderr


def test_the_words_of_a_new_store_reach_the_log(home):
    """The real `fsh kb init`: its answer names what it made."""
    (home / "bin/uv").write_text(f'#!/usr/bin/env bash\nshift 2\nexec "{Path(sys.executable).parent / "fsh"}" "$@"\n')
    p = start(home, "echo", "ready", FSH_HOME=str(home / "data"))
    assert (p.stdout, p.returncode) == ("ready\n", 0) and '"command":"kb.init"' in p.stderr and '"ok":true' in p.stderr, p.stderr
