"""IMP-R2: only the owner, in a terminal that no agent program has opened. The way through real processes, and each case of the pure part."""

from __future__ import annotations

import os
import subprocess
import sys

import pytest

from fsh.core import caller
from fsh.core.caller import MARKS, PROGRAMS, Process, Seen, agent_program, judge
from tests.integration import terminal

ASK = "from fsh.core.caller import who; print(*who())"
SHELL = Process(1, "bash", ("-bash",), "/usr/bin/bash")
WINDOW = Process(1, "foot", ("foot",), "/usr/bin/foot")
PERSON = Seen((), (SHELL, WINDOW), True, True)


def test_a_person_in_a_terminal_of_their_own(user_home):
    assert terminal.run(user_home, code=ASK)[1].strip() == "person"


@pytest.mark.parametrize("mark", MARKS)
def test_imp_r2_a_mark_of_an_agent_program(user_home, mark):
    said = terminal.run(user_home, code=ASK, **{mark: "1"})[1]
    assert said.startswith("agent ") and mark in said


@pytest.mark.parametrize("path", ["bin/claude", "bin/codex", "bin/pi", "bin/omp", "bin/openclaw", "bin/hermes", "lib/node_modules/@anthropic-ai/claude-code/cli.js"])
def test_imp_r2_an_agent_program_above(user_home, tmp_path, path):
    assert terminal.run(user_home, code=ASK, below=tmp_path / path)[1].startswith("agent an agent program stands above")


def test_other_programs_above(user_home, tmp_path):
    for path in ("bin/work", "claude/notes.py", "bin/claude-notes"):
        assert terminal.run(user_home, code=ASK, below=tmp_path / path)[1].strip() == "person", path


def test_imp_r2_a_pipe_is_no_person(user_home):
    for how in (dict(stdin=False), dict(stdout=False), dict(stdin=False, stdout=False)):
        got = terminal.fsh(user_home, "site", "on", "invented", types="invented\n", **how)
        assert got["error"]["code"] == "USAGE" and "no terminal" in got["error"]["message"], how
    p = subprocess.run([sys.executable, "-c", ASK], capture_output=True, text=True, start_new_session=True, env={**os.environ, "PYTHONPATH": f"{os.environ['PYTHONPATH']}:{terminal.ROOT}"})
    assert p.stdout.startswith("agent ")


def test_a_terminal_that_an_agent_imitates(user_home):
    """A pseudo terminal opened by a program that has the session itself: no shell of a person stands above."""
    import pty
    ours, theirs = pty.openpty()
    env = {k: v for k, v in terminal.clean_env(HOME=str(user_home), PYTHONPATH=f"{os.environ['PYTHONPATH']}:{terminal.ROOT}").items() if k not in MARKS}
    code = "import subprocess, sys\nsubprocess.run([sys.executable, '-c', %r])" % ASK
    with open(os.devnull) as null:
        p = subprocess.run([sys.executable, "-c", code], stdin=theirs, stdout=subprocess.PIPE, stderr=null, start_new_session=True, env=env)  # it never takes the terminal as its own
    os.close(ours)
    os.close(theirs)
    assert p.stdout.startswith(b"agent ")


def test_imp_r2_every_command_of_the_owner_is_refused_below_an_agent(user_home, tmp_path):
    export = tmp_path / "cookies.txt"
    export.write_text("invented.localhost\tFALSE\t/\tTRUE\t0\tsid\tPLANTED-value\n")
    for argv in (("on", "invented"), ("import", "invented", str(export)), ("import", "invented"), ("logout", "invented"), ("logout", "--all"), ("resume", "x"), ("add", "added.example"),
                 ("allow", "invented", "POST", "https://invented.localhost/list", "operationName=HomeQuery")):
        code, text = terminal.run(user_home, "site", *argv, types="invented\n", below=tmp_path / "bin" / "claude")
        assert code == 2 and "PLANTED" not in text and "Type " not in text, argv
        assert terminal.answer(text)["error"]["code"] == "USAGE", argv
    assert export.exists() and not (user_home / ".local").exists()


# --- the pure part ----------------------------------------------------------------------------------------

def test_judge_each_reason():
    assert judge(PERSON) == ("person", "")
    for seen, words in {PERSON._replace(marks=("CODEX_THREAD_ID",)): "CODEX_THREAD_ID", PERSON._replace(above=None): "cannot be read", PERSON._replace(terminal=False): "no terminal",
                        PERSON._replace(leader_above=False): "does not stand above", PERSON._replace(above=(SHELL, Process(1, "claude", ("claude",), "/x/claude"))): "stands above"}.items():
        kind, why = judge(seen)
        assert kind == "agent" and words in why
        assert judge(seen, session=True)[0] == "session"


NODE = "/usr/bin/node"
AGENTS = [
    *(Process(1, name, (name,), f"/opt/x/{name}") for name in sorted(PROGRAMS)),
    Process(1, "node", ("node", "/usr/lib/node_modules/@anthropic-ai/claude-code/cli.js"), NODE), Process(1, "node", ("node", "--max-old-space-size=4096", "/home/a/.local/bin/claude", "-p", "x"), NODE),
    Process(1, "node-MainThread", ("node", "--require", "x.js", "/usr/bin/codex"), NODE), Process(1, "python3.12", ("/usr/bin/python3.12", "-m", "hermes"), "/usr/bin/python3.12"), Process(1, "bun", ("bun", "run", "/x/omp.ts"), "/usr/bin/bun"),
    Process(1, "sh", ("sh", "/usr/local/bin/pi"), "/usr/bin/dash"), Process(1, "env", ("env", "A=1", "claude"), "/usr/bin/env"), Process(1, "2.1.0", ("claude", "--resume"), "/home/a/.local/share/claude/versions/2.1.0"),
    Process(1, "codex", ("something",), ""), Process(1, "npx", ("npx", "@openai/codex"), NODE), Process(1, "x", ("/usr/bin/CLAUDE.exe",), ""),
]
OTHERS = [
    Process(1, "vim", ("vim", "claude-notes.txt"), "/usr/bin/vim"), Process(1, "vim", ("vim", "claude"), "/usr/bin/vim"), Process(1, "less", ("less", "/home/a/claude"), "/usr/bin/less"), Process(1, "bash", ("bash", "-c", "echo claude"), "/usr/bin/bash"),
    Process(1, "node", ("node", "server.js", "claude"), NODE), Process(1, "python3", ("python3", "-c", "claude"), "/usr/bin/python3"), Process(1, "bash", ("-bash",), "/home/claude/bin/bash"), Process(1, "tmux: server", ("tmux", "new", "-s", "claude"), "/usr/bin/tmux"),
    Process(1, "ssh", ("ssh", "claude"), "/usr/bin/ssh"), Process(1, "python3", ("python3", "/home/pi/notes.py"), "/usr/bin/python3"), Process(1, "kthreadd", (), ""), SHELL, WINDOW,
]


def test_imp_r2_the_program_counts_and_not_a_word_of_its_command_line():
    assert [p for p in AGENTS if not agent_program(p)] == [] and [p for p in OTHERS if agent_program(p)] == []


def test_imp_r2_what_cannot_be_read_is_an_agent(monkeypatch):
    way = {10: Process(9, "sh", ("sh",), ""), 9: Process(1, "sh", ("sh",), ""), 1: Process(0, "init", ("init",), "")}
    monkeypatch.setattr(caller, "_process", way.get)
    assert caller._above(10)[0] == [9, 1]
    for change in ({9: None}, {9: Process(10, "sh", (), ""), 10: Process(9, "sh", (), "")}, {9: Process(0, "sh", (), "")}, {10: None}, {1: None}):
        monkeypatch.setattr(caller, "_process", {**way, **change}.get)
        assert caller._above(10) is None or change.keys() == {10} and change[10], change
