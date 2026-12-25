"""The login window and the start for the agent as real processes, with a stand-in for Chrome (`tools.STAND_IN`): these run on every computer."""

from __future__ import annotations

import os
import signal
import subprocess
import time
from pathlib import Path

import pytest

from fsh.browser import chrome
from tests.canary import tools
from tests.canary.tools import PLANTED, until

LOGIN = "window.user_window(chrome.profile_folder(), ['http://127.0.0.1:9/login'], False)"
START = """
try:
    chrome.start(chrome.profile_folder(), ':99').close()
except Exception as e:
    print(type(e).__name__, getattr(e, 'code', ''), e)
"""


def opened(c: tools.Computer) -> dict:
    until(lambda: (c.profile / "SingletonLock").is_symlink(), why="the window did not open")
    time.sleep(0.3)  # no person closes a window faster; fsh looks ten times in a second whether it is open
    return c.chromes()[-1]


def alive(pid: int) -> bool:
    return bool(chrome.arguments(pid))


# --- SES-R1 ------------------------------------------------------------------------------------------------

def test_the_search_finds_every_form(tmp_path):
    """Else "0 places" would say nothing."""
    for i, (name, coded) in enumerate(tools.forms(PLANTED["cookie"]).items()):
        (tmp_path / f"f{i}").write_bytes(b"\0before" + coded + b"after\xff")
        assert any(p.startswith(f"{tmp_path}/f{i}:") for p in tools.places(tmp_path, PLANTED)), name
    where = tmp_path / "names"
    where.mkdir()
    (where / PLANTED["token"].replace("/", "%2F").replace("+", "%2B").replace("=", "%3D").replace("~", "~")).touch()
    os.symlink("/x/" + PLANTED["session"], where / "link")
    assert len({p.split(":")[1].split(",")[0].strip() for p in tools.places(where, PLANTED)}) == 2


def test_ses_r1_no_session_value_outside_the_profile(here):
    """The window prints three planted values and writes them into the profile; fsh is watched while it is open and after."""
    (here.plan / "session").write_text("\n".join(PLANTED.values()))
    subprocess.run([tools.sys.executable, "-m", "fsh.cli", "init"], env=here.env(), check=True, capture_output=True, timeout=60)  # a database, to be searched too
    subprocess.run([tools.sys.executable, "-m", "fsh.cli", "backup"], env=here.env(), check=True, capture_output=True, timeout=60)
    assert list(here.data.rglob("*.db*")), "there is no database to search"
    p = here.python(LOGIN)
    opened(here)
    until(lambda: (here.profile / "Default/Cookies").exists() and (here.profile / "Default/Cookies").stat().st_size)
    assert tools.in_processes(PLANTED) == []
    here.close_window()
    out, err = p.communicate(timeout=30)
    assert p.returncode == 0, err
    q = here.python(START)  # the agent afterwards; the stand-in cannot talk to it, so the start fails, with its error text
    out2, err2 = q.communicate(timeout=60)
    (here.folder / "printed").write_text(out + err + out2 + err2)
    os.remove(here.plan / "session")
    assert tools.places(here.folder, PLANTED, leave_out=here.profile) == []
    inside = tools.places(here.profile, PLANTED)
    assert all(any(f": {name}, plain" in p for p in inside) for name in PLANTED), "the search does not find what is there"


# --- SES-R3 ------------------------------------------------------------------------------------------------

def test_ses_r3_the_window_outlives_fsh_and_keeps_the_agent_out(here):
    p = here.python(LOGIN)
    window = opened(here)
    assert window["session"], "the window belongs to the terminal of fsh"
    p.send_signal(signal.SIGKILL)
    p.wait()
    assert alive(window["pid"])
    for command, who in ((START, "WITH_USER"), (LOGIN, "WITH_USER")):
        out, err = here.python(command).communicate(timeout=60)
        assert who in out + err
    assert len(here.chromes()) == 1, "a second Chrome was started"
    here.close_window()
    until(lambda: not alive(window["pid"]))
    out, _ = here.python(START).communicate(timeout=60)
    assert "WITH_USER" not in out and len(here.chromes()) == 2, out


@pytest.mark.parametrize("how", [signal.SIGINT, signal.SIGHUP, signal.SIGTERM])
def test_the_end_of_fsh_does_not_reach_the_window(here, how):
    """Ctrl-C, a closed terminal, a stopped command: each goes to the whole process group of fsh."""
    p = here.python(LOGIN)
    window = opened(here)
    os.killpg(p.pid, how)
    p.wait(20)
    time.sleep(0.3)
    assert alive(window["pid"])
    here.close_window()
    until(lambda: not alive(window["pid"]))


def test_a_window_that_never_opened_is_no_closed_window(here):
    (here.plan / "ends-at-once").write_text("0")
    out, err = here.python(LOGIN).communicate(timeout=30)
    assert "Chrome ended before its window was open" in err


def test_a_second_command_waits_for_nobody(here):
    first = here.python(LOGIN)
    opened(here)
    began = time.monotonic()
    _, err = here.python(LOGIN).communicate(timeout=30)
    assert "WITH_USER" in err or "the user has the browser" in err
    assert time.monotonic() - began < 15 and first.poll() is None


# --- SES-R4 and what the processes know ---------------------------------------------------------------------

def test_ses_r4_what_the_login_window_gets(here):
    p = here.python(LOGIN, DISPLAY=":99", HTTPS_PROXY="http://127.0.0.1:1", SSLKEYLOGFILE=str(here.tmp / "keys"), LD_PRELOAD="", DEBUG="pw:*", CHROME_LOG_FILE=str(here.tmp / "log"))
    window = opened(here)
    here.close_window()
    p.wait(20)
    assert window["args"] == [f"--user-data-dir={here.profile}", *chrome.WINDOW_FLAGS, "http://127.0.0.1:9/login"]
    assert not {"HTTPS_PROXY", "SSLKEYLOGFILE", "LD_PRELOAD", "DEBUG", "CHROME_LOG_FILE", "PYTHONPATH", "FSH_HOME"} & set(window["env"])
    assert window["umask"] == 0o077
    assert (here.profile.stat().st_mode & 0o777) == 0o700


def test_ses_r4_what_the_agents_browser_gets(here):
    """Playwright's real driver starts the stand-in: these are its real arguments and settings."""
    (here.plan / "ends-at-once").write_text("1")
    out, err = here.python(START, DISPLAY=":99", HTTPS_PROXY="http://127.0.0.1:1", DEBUG="pw:*", DEBUGP="1", PWDEBUG="1", PW_TEST_X="1", NODE_OPTIONS="--trace-warnings",
                           SSLKEYLOGFILE=str(here.tmp / "keys")).communicate(timeout=60)
    assert "BROWSER_UNAVAILABLE" in out and err == ""
    started = here.chromes()[-1]
    assert chrome.foreign_flags(started["args"], here.profile) == []
    assert "--remote-debugging-pipe" in started["args"] and "--no-sandbox" not in started["args"]
    assert "--password-store=basic" in started["args"]
    settings = {"HTTPS_PROXY", "DEBUG", "DEBUGP", "PWDEBUG", "PW_TEST_X", "NODE_OPTIONS", "SSLKEYLOGFILE"}
    assert not settings & set(started["env"]) and not settings & set(started["parent_env"])
    assert started["parent_env"][chrome.MARK] == str(here.profile)
    assert Path(started["parent_env"]["TMPDIR"]).parent == here.profile
    assert not (here.profile / chrome.DRIVER_TMP).exists(), "the folder of the driver stays"


def test_the_error_does_not_repeat_what_chrome_printed(here):
    (here.plan / "session").write_text(PLANTED["cookie"])
    (here.profile).mkdir(parents=True, mode=0o700)
    (here.plan / "close").touch()  # prints, then ends
    out, err = here.python(START).communicate(timeout=60)
    assert "BROWSER_UNAVAILABLE" in out and PLANTED["cookie"] not in out + err


# --- the command ------------------------------------------------------------------------------------------

def fsh(c: tools.Computer, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
    code = f"import sys\nfrom fsh.browser import chrome\nchrome.PROGRAMS = ()\nfrom fsh.cli import main\nsys.argv = ['fsh', *{list(args)!r}]\nmain()"
    return subprocess.run([tools.sys.executable, "-c", code], env=c.env(**env), stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)


def test_doctor_names_what_is_missing_and_changes_nothing(here):
    import json
    old = here.data / "browser-profile"
    old.mkdir(parents=True)
    (old / "Cookies").write_text(PLANTED["cookie"])
    key = here.home / ".config/finsocnet/age_identity.txt"
    key.parent.mkdir(parents=True)
    key.write_text(PLANTED["token"])
    before = sorted(here.home.rglob("*"))
    done = fsh(here, "browser", "doctor", PATH="/nowhere", DISPLAY="")
    data = json.loads(done.stdout)["data"]
    assert data["ready"] is False and [m["part"] for m in data["missing"]] == ["browser", "screen"]
    assert {o["path"] for o in data["old"]} == {str(old), str(key)}
    assert not any(v in done.stdout + done.stderr for v in PLANTED.values())
    assert sorted(here.home.rglob("*")) == before


def test_only_a_person_in_a_terminal_opens_the_window(here):
    done = fsh(here, "browser", "login", "https://example.com/")
    assert done.returncode == 2 and "only the user opens the login window" in done.stdout
    assert not here.profile.exists()
