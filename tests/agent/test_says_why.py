"""`fsh agent check` goes on after a program that fails, and a session that made nothing says why: with invented programs, through the commands that somebody types."""

from __future__ import annotations

import json
import subprocess
import sys
from types import SimpleNamespace

import pytest

from fsh.agent import check, launch, loop
from fsh.commands import agent as command
from fsh.commands import improve
from fsh.core import content
from fsh.core.output import CliError
from tests.agent import invented_claude
from tests.agent.test_cards import ME, record
from tests.agent.test_check import bin_  # noqa: F401 - a fixture
from tests.agent.test_improves import quiet, world  # noqa: F401 - a fixture and a helper
from tests.agent.test_loop import Reader, agent, item, site  # noqa: F401 - two fixtures and helpers
from tests.agent.test_people import ask

SAID = "PLANTED Not logged in"


def say(capfd, main, *argv: str) -> tuple[int, dict]:
    """The command as it is typed. No word that a program printed may stand in the answer."""
    code = 0
    try:
        main(list(argv))
    except SystemExit as e:
        code = int(e.code or 0)
    out = capfd.readouterr()
    assert "PLANTED" not in out.out + out.err, f"AGT-R3: a word of the program reached the caller: {out}"
    return code, json.loads(out.out) if out.out else {}


# --- fsh agent check ----------------------------------------------------------------------------------------

BREAKS = {"no version": f"#!/bin/sh\necho '{SAID}'\n", "crashes": f"#!/bin/sh\necho '{SAID}' >&2\nkill -SEGV $$\n", "cannot be started": "#!/nowhere/PLANTED\n", "hangs": f"#!/bin/sh\necho '{SAID}'\nsleep 600\n"}


GONE = """import sys, pathlib
import fsh.cli  # as in every command: it leaves SIGPIPE to the system
from fsh.agent import launch
at = pathlib.Path(sys.argv[1])
kept = launch.Kept([str(at / "claude"), "--version"], {"TMPDIR": str(at)}, at, 60)
kept._p.kill() if sys.argv[2] == "ended" else None
kept._p.wait()  # nobody reads what fsh says to it any more
kept.end()
print("goes on")
"""


@pytest.mark.parametrize("how", ["cannot be started", "ended"])
def test_agt_r1_fsh_outlives_a_program_that_is_gone_before_it_is_ended(tmp_path, how):
    """The last word to its keeper then went into a closed pipe, and the system ended `fsh agent check` without an answer."""
    put(tmp_path, "claude", BREAKS["cannot be started"])
    done = subprocess.run([sys.executable, "-c", GONE, str(tmp_path), how], capture_output=True, text=True, timeout=60)
    assert (done.returncode, done.stdout) == (0, "goes on\n"), done.stderr


def put(folder, name: str, text: str) -> None:
    (folder / name).write_text(text)
    (folder / name).chmod(0o755)


@pytest.fixture
def soon(monkeypatch):
    """`look` gives a program a minute to say its version; one that hangs takes a second here."""
    real = launch.Kept.wait
    monkeypatch.setattr(launch.Kept, "wait", lambda self, seconds: real(self, 1.0 if seconds == 60 else seconds))


@pytest.mark.parametrize("how", BREAKS)
def test_agt_r1_a_program_that_fails_stands_beside_those_that_pass(bin_, soon, capfd, how):
    """It is the first of the list, so everything after it was lost before."""
    put(bin_, "claude", BREAKS[how])
    invented_claude.install(bin_, name="codex")
    put(bin_, "pi", BREAKS[how])
    code, said = say(capfd, command.main, "check")
    of = {p["program"]: p for p in said["data"]["programs"]}
    assert code == 0 and list(of) == list(check.PROGRAMS)
    for name in ("claude", "pi"):
        assert of[name] == {"program": name, "installed": True, "passed": False, "reason": f"{name} does not say its version"}
        assert [w for w in said["warnings"] if name in w.split()] == [f"{name} cannot be used: {name} does not say its version"]
    assert of["codex"]["version"] == "1.0.0" and of["codex"]["effects"] and not of["omp"]["installed"], "the others are tried as before"
    assert "claude" not in {c.program for c in check.known().values()}, "AGT-R1: it counts as checked"
    for start in (lambda: check.may_start("claude"), lambda: loop.use("claude", "", "")):
        with pytest.raises(CliError) as e:
            start()
        assert e.value.code == "AGENT_REFUSED"
    code, said = say(capfd, command.main, "check", "claude")
    assert (code, said["error"]["code"], said["error"]["message"]) == (2, "AGENT_REFUSED", "claude does not say its version"), "with a name the error stays"


@pytest.mark.parametrize("fails, reason", [(OSError(28, SAID), "the trial of claude broke off (OSError)"), (RuntimeError(SAID), "the trial of claude broke off (RuntimeError)"), (CliError("UNSUPPORTED", "the path is too long"), "the path is too long")], ids=lambda v: type(v).__name__)
def test_agt_r1_a_trial_that_breaks_off_leaves_the_others(bin_, capfd, monkeypatch, fails, reason):
    invented_claude.install(bin_)
    invented_claude.install(bin_, name="codex")
    real = check.check

    def trial(f, model="", keep=True):
        if f.program.name == "claude":
            raise fails
        return real(f, model, keep)
    monkeypatch.setattr(check, "check", trial)
    code, said = say(capfd, command.main, "check")
    of = {p["program"]: p for p in said["data"]["programs"]}
    assert code == 0 and of["claude"] == {"program": "claude", "installed": True, "passed": False, "reason": reason} and "effects" in of["codex"]
    assert [w for w in said["warnings"] if w.startswith("claude")] == [f"claude cannot be used: {reason}"] and check.known().keys() and "claude" not in {c.program for c in check.known().values()}
    with pytest.raises(type(fails)):
        check.may_start("claude")


# --- a session that made nothing ------------------------------------------------------------------------------

AT_ONCE = f"print({SAID!r}, flush=True); print({SAID!r}, file=sys.stderr); sys.exit(1)"
WHY = "`invented` ended before its first call, most often because nobody is signed in there: start `invented` once yourself and sign in, then run the same command again"


@pytest.fixture
def five(world, site, agent, monkeypatch):
    """A store in which each of the five commands has something to do."""
    quiet(world)
    monkeypatch.setattr(Reader, "refuse", {})
    content.add_read(world.conn, record(), world.run)
    ask(world.conn, world.run)
    world.sampled(1)
    world.number = item(world.conn, world.run)
    world.choose = lambda body: monkeypatch.setattr(loop, "chosen", lambda: agent(body))
    return world


COMMANDS = {"cards": (command.main, "cards", ME), "people": (command.main, "people"), "read": (command.main, "read", "invented", "new posts about rates"), "item": (command.main, "read", "--item", "1"), "judge": (improve.main, "judge")}


def of_sessions(got: tuple[int, dict]) -> tuple[int, dict]:
    """The pages of the invented store are not those on the disk, and a warning says so each time: that is none of ours."""
    return got[0], {**got[1], "warnings": [w for w in got[1]["warnings"] if not w.startswith("the pages of fsh-")]}


def call(five, capfd, name: str) -> tuple[int, dict]:
    main, *argv = COMMANDS[name]
    return of_sessions(say(capfd, main, *(str(five.number) if a == "1" else a for a in argv)))


@pytest.mark.parametrize("name", COMMANDS)
def test_agt_r3_a_program_that_ends_at_once_gives_one_warning(five, capfd, name):
    five.choose(AT_ONCE)
    code, said = call(five, capfd, name)
    assert code == 0 and (said["data"]["stopped"], said["data"]["calls"], said["data"]["items"]) == ("AGENT_ENDED", 0, 0) and said["warnings"] == [WHY], said


def test_agt_r3_a_program_that_never_finds_the_tools_gives_it_too(five, capfd, tmp_path, monkeypatch):
    put(tmp_path, "mute", f"#!/bin/sh\necho '{SAID}'\nexit 1\n")
    monkeypatch.setattr(loop, "chosen", lambda: loop.Agent("invented", "1.0", "m", lambda s: [str(tmp_path / "mute")], lambda tmp: {"PATH": "/usr/bin:/bin", "TMPDIR": tmp}))
    assert call(five, capfd, "cards")[1]["warnings"] == [WHY]


def test_the_loop_says_it_once_and_stops_after_two(five, capfd):
    five.choose(AT_ONCE)
    code, said = of_sessions(say(capfd, command.main, "run", "--for", "5m"))
    assert code == 0 and said["data"]["ended"] == "AGENT_ENDED" and [(s["stopped"], s["calls"]) for s in said["data"]["sessions"]] == [("AGENT_ENDED", 0)] * 2 and said["warnings"] == [WHY]


ENDS = {"later": ("fsh.call('text'); sys.exit(1)", "AGENT_ENDED"), "with done": ("while 'no more' not in fsh.call('text'): pass\nfsh.call('done', language='en', result='no_cards')", None), "by calls": ("while True: fsh.call('text')", "CALLS_USED"), "by time": ("time.sleep(60)", "TIME_USED")}


@pytest.mark.parametrize("how", ENDS)
def test_any_other_end_gives_no_such_warning(five, capfd, monkeypatch, how):
    body, stopped = ENDS[how]
    five.choose(body)
    if stopped == "TIME_USED":
        real = loop._start
        monkeypatch.setattr(loop, "_start", lambda agent, tools, prompt, seconds: real(agent, tools, prompt, 1.0))
    code, said = call(five, capfd, "cards")
    assert code == 0 and said["data"]["stopped"] == stopped and said["warnings"] == [], said


def test_a_site_that_stops_gives_no_such_warning(five, capfd):
    Reader.says = {"https://invented.localhost/ana": "REFUSED SITE_STOPPED: the site"}
    five.choose(AT_ONCE)
    said = call(five, capfd, "item")[1]
    assert (said["data"]["stopped"], said["data"]["calls"], said["warnings"]) == ("SITE_STOPPED", 0, [])


def test_ctrl_c_gives_no_such_warning(five, capfd, monkeypatch):
    def pressed(*a):
        raise KeyboardInterrupt
    monkeypatch.setattr(loop, "_start", pressed)
    five.choose(AT_ONCE)
    code, said = of_sessions(say(capfd, command.main, "run", "--for", "5m"))
    assert code == 0 and said["data"]["ended"] == "INTERRUPTED" and said["warnings"] == []
    assert say(capfd, command.main, "cards", ME) == (130, {})


def test_a_program_whose_end_is_seen_after_the_time_was_up_ended_by_time(monkeypatch):
    """On a loaded computer fsh wakes late: the keeper has ended the program because the time was up, and nobody is asked to sign in."""
    now = iter([0.0, 0.0, 0.0])
    session = launch.Session(SimpleNamespace(TOOLS={}, report=lambda: {"result": None}), seconds=10, clock=lambda: next(now, 11.0))
    monkeypatch.setattr(launch.select, "select", lambda r, w, x, t: (["word"], [], []))
    assert launch._serve(session, "door", SimpleNamespace(word="word")) == "time"
    assert launch._serve(launch.Session(session.tools, clock=lambda: 0.0), "door", SimpleNamespace(word="word")) == "program"
