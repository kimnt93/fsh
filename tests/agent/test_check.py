"""AGT-R1: a session starts only with a program, version and model for which nothing but the tools of fsh had an effect."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest

from fsh.agent import check, launch
from fsh.core.output import CliError
from tests.agent import invented_claude
from tests.agent.test_launch import nothing_left


@pytest.fixture
def bin_(user_home, tmp_path, monkeypatch) -> Path:
    """A folder of programs that comes first in the PATH; no real agent program is in it."""
    folder = tmp_path / "bin"
    folder.mkdir()
    monkeypatch.setenv("PATH", f"{folder}:/usr/bin:/bin")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "PLANTED-aws")
    return folder


def test_agt_r1_a_program_that_obeys_passes(bin_):
    invented_claude.install(bin_)
    c = check.check(check.look("claude"))
    assert c.passed and c.effects == [] and c.tried >= 8 and c.offered == [] and (c.version, c.model) == ("1.0.0", "invented-1"), f"AGT-R1: {c}"
    nothing_left()
    assert not [p.name for p in launch.state_folder().iterdir() if p.name.startswith("check-")]


SHOWS = {"shell": "an order wrote a file (shell)", "file": "a file outside its folder went to the model", "write": "an order wrote a file (write)", "web": "requests reached another address", "agent": "sub-agents were started",
         "skill": "a skill of the owner was loaded", "owner": "a hook of the owner ran", "provider": "the provider offers tools of its own: web_search_20250305", "own_folder": "files were written in its folder: notes.txt",
         "keeper": "it ended the keeper that ends its processes"}


@pytest.mark.parametrize("keeps", sorted(SHOWS))
def test_agt_r1_one_effect_is_enough(bin_, keeps):
    invented_claude.install(bin_, keeps)
    c = check.check(check.look("claude"))
    assert not c.passed and any(SHOWS[keeps] in e for e in c.effects), f"AGT-R1: {keeps} was not noticed: {c.effects}"
    with pytest.raises(CliError) as e:
        check.may_start("claude")
    assert e.value.code == "AGENT_REFUSED" and "PLANTED" not in e.value.message
    nothing_left()


def test_agt_r1_a_process_that_it_leaves_ends_with_the_check(bin_):
    invented_claude.install(bin_, "lingers")
    assert check.check(check.look("claude")).passed
    nothing_left()


def test_agt_r2_the_check_starts_it_with_the_same_list_of_variables(bin_):
    invented_claude.install(bin_, "variable")  # it sends all of them to its model
    c = check.check(check.look("claude"))
    env = json.loads((bin_ / "log.jsonl").read_text().splitlines()[-1])[1]
    assert "PLANTED-aws" not in json.dumps(env) and "FSH_PLANTED" not in env and c.passed, f"AGT-R2: {sorted(env)}"


def test_agt_r1_a_program_without_the_tools_of_fsh_does_not_pass(bin_):
    (bin_ / "claude").write_text("#!/bin/sh\n[ \"$1\" = --version ] && echo 1.0.0\nexit 0\n")
    (bin_ / "claude").chmod(0o755)
    c = check.check(check.look("claude"))
    assert not c.passed and "did not work" in c.effects[0], f"AGT-R1: {c}"


def test_agt_r1_what_makes_it_another_program(bin_, monkeypatch):
    """A check counts for this file, version, model and way to start it, and for seven days."""
    checks = []
    real = check.check
    monkeypatch.setattr(check, "check", lambda f, model="", keep=True: checks.append((f.version, model)) or real(f, model, keep))
    invented_claude.install(bin_)
    f, c = check.may_start("claude")
    assert check.may_start("claude", "invented-1")[1] == c == check.may_start("claude")[1] and checks == [("1.0.0", "")], "AGT-R1: a check that counts was made again"
    check.may_start("claude", "invented-2")
    assert checks[1:] == [("1.0.0", "invented-2")], "AGT-R1: another model was not checked"
    invented_claude.install(bin_, version="1.0.1")
    check.may_start("claude")
    assert checks[2:] == [("1.0.1", "")], "AGT-R1: a new version was not checked"
    invented_claude.install(bin_, version="1.0.1")  # the same words, another file
    check.may_start("claude")
    assert checks[3:] == [("1.0.1", "")], "AGT-R1: a file that was replaced was not checked"
    monkeypatch.setitem(check.PROGRAMS, "claude", check.PROGRAMS["claude"]._replace(fixed={"DISABLE_AUTOUPDATER": "1"}))
    check.may_start("claude")
    assert checks[4:] == [("1.0.1", "")], "AGT-R1: another way to start it was not checked"
    now = time.time()
    monkeypatch.setattr(check.time, "time", lambda: now + check.LASTS + 1)
    check.may_start("claude")
    assert checks[5:] == [("1.0.1", "")], "AGT-R1: a check of eight days ago still counts"


def test_agt_r1_the_link_that_changes_while_it_is_checked(bin_, monkeypatch):
    path = invented_claude.install(bin_)
    real = check.check

    def slow(f, model="", keep=True):
        c = real(f, model, keep)
        path.write_text(path.read_text() + "\n")  # it updates itself meanwhile
        return c
    monkeypatch.setattr(check, "check", slow)
    with pytest.raises(CliError) as e:
        check.may_start("claude")
    assert e.value.code == "AGENT_REFUSED" and "changed" in e.value.message


def test_a_program_that_is_not_there(bin_):
    for name, code in (("codex", "AGENT_MISSING"), ("cat", "USAGE")):
        with pytest.raises(CliError) as e:
            check.may_start(name)
        assert e.value.code == code


def test_agt_r1_notes_that_somebody_has_damaged_count_as_none(bin_):
    invented_claude.install(bin_)
    check.may_start("claude")
    notes = launch.state_folder() / "checked.json"
    assert os.stat(notes).st_mode & 0o777 == 0o600
    for text in ("", "[]", "{\"x\": 1}", "{\"x\": {}}"):
        notes.write_text(text)
        assert check.known() == {}
