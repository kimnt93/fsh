"""`scripts/setup_browser.sh`: only its syntax and its dry run. Stand-ins stand first in the PATH for every program that could change the
computer; one that is called fails the test."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/setup_browser.sh"
CHANGES = ("apt-get", "useradd", "userdel", "usermod", "curl", "gpg", "rm", "touch", "chmod", "mkdir", "tee", "install", "runuser", "su", "systemctl")
WRITTEN = [Path(p) for p in ("/usr/share/keyrings/fsh-google-chrome.gpg", "/etc/apt/sources.list.d/fsh-google-chrome.list", "/var/lib/fsh-browser-setup")]


@pytest.fixture
def dry_run(tmp_path):
    """`dry_run(groups, sudo, *words)`: what it prints; `sudo` says whether it works without a password."""
    def run(groups: str = "me", sudo: bool = False, *words: str, there: tuple[str, ...] = ()) -> str:
        stubs, called = tmp_path / "bin", tmp_path / "called"
        stubs.mkdir(exist_ok=True)

        def stub(name: str, body: str) -> None:
            (stubs / name).write_text(f"#!/bin/bash\n{body}\n")
            (stubs / name).chmod(0o755)
        for name in CHANGES:
            stub(name, f'echo "{name} $*" >>"{called}"; exit 99')
        # Only the question "would it work without a password?" is allowed.
        stub("sudo", f'case "$*" in "-k -n true" | "-k -n -u fsh-browser true") exit {0 if sudo else 1} ;; esac\necho "sudo $*" >>"{called}"; exit 99')
        stub("id", f'case "$*" in -un) echo me ;; -u) echo 1000 ;; "-nG me") echo "{groups}" ;; fsh-browser) exit {0 if "user" in there else 1} ;; *) exit 98 ;; esac')
        stub("dpkg", "echo amd64")
        stub("dpkg-query", f'case " {" ".join(there)} " in *" ${{!#}} "*) echo installed ;; *) exit 1 ;; esac')
        before = [p.exists() for p in WRITTEN]
        done = subprocess.run(["/bin/bash", str(SCRIPT), *words], env={"PATH": f"{stubs}:/usr/bin:/bin", "HOME": str(tmp_path)}, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
        assert done.returncode == 0, done.stderr
        assert not called.exists(), f"it would have changed something: {called.read_text()}"
        assert [p.exists() for p in WRITTEN] == before
        return done.stdout
    return run


def test_the_script_is_valid():
    assert subprocess.run(["/bin/bash", "-n", str(SCRIPT)], capture_output=True).stderr == b""


def test_the_dry_run_shows_every_step_and_changes_nothing(dry_run):
    out = dry_run()
    for shown in ("https://dl.google.com/linux/linux_signing_key.pub", "apt-get install --yes google-chrome-stable", "apt-get install --yes xvfb", "useradd --create-home", "Nothing was changed"):
        assert shown in out, shown
    assert '[ "$found" = "$KEY" ]' in out and "http://" not in out
    assert "cannot become root" in out


def test_the_dry_run_shows_only_what_is_missing(dry_run):
    out = dry_run(there=("google-chrome-stable", "xvfb", "x11vnc", "user"))
    assert "apt-get" not in out and "useradd" not in out and out.count("nothing to do") == 4


def test_the_way_back_shows_only_what_the_script_made(dry_run):
    out = dry_run("me", False, "--take-back")
    assert "Nothing is left here that this script made" in out and "userdel" not in out


@pytest.mark.parametrize("groups, sudo, warned", [
    ("me", False, None), ("me", True, "may use sudo without a password"), ("me docker", False, "in the group docker"), ("me lxd users", False, "in the group lxd"),
    ("me docker-users mylxd", False, None)])
def test_it_warns_when_the_user_name_is_no_lock(dry_run, groups, sudo, warned):
    out = dry_run(groups, sudo)
    assert out.count("WARNING") == (1 if warned else 0) and (warned or "None of the three was found") in out
    assert "changes no rule of sudo and no group" in out


def test_an_unknown_word_does_nothing(tmp_path):
    done = subprocess.run(["/bin/bash", str(SCRIPT), "--doit"], env={"PATH": "/usr/bin:/bin"}, capture_output=True, text=True, timeout=30)
    assert done.returncode == 2 and "shows every step and changes nothing" in done.stderr
