"""Who has the folder of a site (SES-R3), how Firefox runs (SES-R4), and that nothing stays behind, on real processes."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from fsh.browser import firefox, guard
from fsh.core import sites
from fsh.core.output import CliError
from tests.browser.conftest import BUILD, invented
from tests.conftest import clean_env

ROOT = Path(__file__).resolve().parents[2]
# Another command that has the folder and its browser; it says `ready` and waits. Whatever comes on its input ends it in good order.
HOLDER = """
import sys
from fsh.browser import firefox
from fsh.core import sources, sites
site = sites.of_entry(sources.entries()['invented'])
with firefox.held(site) as place:
    b = firefox.start(place.new if 'new' in sys.argv else place.path, site)
    if 'hang' in sys.argv:
        b.guard.page.evaluate("() => { setTimeout(() => { for (;;) {} }, 0) }")
    print('ready', flush=True)
    sys.stdin.read(1)
    b.close()
"""


def holder(home: Path, *how: str) -> subprocess.Popen:
    p = subprocess.Popen([sys.executable, "-c", HOLDER, *how], env=clean_env(HOME=str(home), FSH_HOME=str(home / "data"), PYTHONPATH=f"{clean_env()['PYTHONPATH']}:{ROOT}"), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         cwd=ROOT, start_new_session=True, preexec_fn=lambda: signal.signal(signal.SIGINT, signal.default_int_handler))
    assert p.stdout.readline() == b"ready\n"
    return p


def wait_until_gone(folder: Path, seconds: float = 30) -> None:
    until = time.monotonic() + seconds
    while left := firefox.users(folder) + firefox.users(folder.with_name(folder.name + "~new")):
        assert time.monotonic() < until, [firefox.arguments(p)[:2] for p in left]
        time.sleep(0.05)


@pytest.mark.parametrize("how", ["path", "new"])
def test_ses_r3_one_process_at_a_time(home, how):
    p = holder(home, how)
    try:
        for _ in range(2):
            with pytest.raises(CliError) as e, firefox.held(invented()):
                pass
            assert e.value.code == "SITE_BUSY"
        with firefox.held(invented(name="other")):  # another site has a folder of its own
            pass
    finally:
        p.communicate(b"x", 40)
    assert p.returncode == 0
    with firefox.held(invented()) as place:
        assert not place.left() and not place.new.exists()


@pytest.mark.parametrize("sign", [signal.SIGKILL, signal.SIGINT, signal.SIGTERM, signal.SIGHUP])
@pytest.mark.parametrize("how", ["well", "hang"])
def test_nothing_stays_behind_and_the_folder_opens_again(home, how, sign):
    """A killed fsh, Ctrl-C (which the whole group gets), a closed terminal, also while a page hangs."""
    p = holder(home, how)
    folder = firefox.site_folder(invented())
    assert firefox.browsers(folder)
    (os.killpg if sign == signal.SIGINT else os.kill)(p.pid, sign)
    p.wait(40)
    p.stdin.close()
    p.stdout.close()
    with firefox.held(invented()) as place:
        firefox.start(place.path, invented()).close()
    wait_until_gone(folder)


def test_a_hanging_page_ends_its_browser_and_the_call(reader, net_site, monkeypatch):
    from fsh.browser import reader as module
    monkeypatch.setattr(module, "HANGS", 4)
    net_site.pages["/ana"] = "<p>text</p><script>setTimeout(() => { for (;;) {} }, 100)</script>"
    r = reader()
    said = r.call("open", {"address": "/ana"})
    if not said.startswith("REFUSED"):
        said = r.call("look", {})
    assert said.startswith("REFUSED BROWSER_UNAVAILABLE")
    r.close()
    wait_until_gone(firefox.site_folder(invented()))
    reader(run=2).call("open", {"address": "/"})


# --- a Firefox that does not start: the true reason, and nothing stays behind ------------------------------------

def refusal(home: Path) -> CliError:
    with firefox.held(invented()) as place:
        with pytest.raises(CliError) as e:
            firefox.start(place.path, invented())
        assert firefox.users(place.path) == []
    assert e.value.code == "BROWSER_UNAVAILABLE"
    return e.value


def test_brw_r7_a_firefox_that_needs_too_long_to_start_is_named_so(home, monkeypatch):
    monkeypatch.setattr(firefox, "START", 0.3)
    e = refusal(home)
    assert "too slow" in e.message and "0.3 seconds" in e.message and "fsh browser doctor" in e.hint


@pytest.mark.parametrize("says, reason", [("exit 1", "ended while it started"), ("echo 'error while loading shared libraries: libgtk-3.so.0' >&2; exit 127", "libraries of the system are missing"),
                                          ("exec sleep 60", "too slow")])
def test_brw_r7_a_firefox_that_ends_is_not_called_slow(home, tmp_path, monkeypatch, says, reason):
    """Also one that lives and says nothing: it has the whole time, and then it is ended."""
    program = tmp_path / "firefox"
    program.write_text(f"#!/bin/sh\n{says}\n")
    program.chmod(0o755)
    monkeypatch.setattr(firefox, "installed", lambda: program)
    monkeypatch.setattr(firefox, "START", 2 if "sleep" in says else 60)
    e = refusal(home)
    assert reason in e.message and ("too slow" in e.message) == (reason == "too slow")


def test_brw_r7_a_firefox_that_hangs_in_the_proof_is_ended(home, net_site, monkeypatch):
    """Nothing comes back from it any more. fsh ends it, and says that it was too slow."""
    monkeypatch.setattr(guard, "START", guard.START + "for (;;) {}")
    monkeypatch.setattr(guard, "PROOF", -43)  # 2 seconds until fsh ends it
    e = refusal(home)
    assert "too slow" in e.message and "did not answer" in e.message and net_site.hits == []


# --- an import that is cut off ----------------------------------------------------------------------------

@pytest.mark.parametrize("cut", range(5))
def test_an_import_that_is_cut_off_leaves_one_whole_login(home, cut, monkeypatch):
    """`swap` stops before each of its steps, then the next command has the folder: one login is there, whole, and no other one lies beside it."""
    place = firefox.Folder(sites.private_folder(firefox.site_folder(invented()).parent) / "invented")
    for folder, word in ((place.path, "old"), (place.new, "new")):
        folder.mkdir()
        (folder / "login").write_text(word)
        (folder / "more").write_text(word)
    left = [cut]

    class Cut(Exception):
        pass

    def step(real):
        def do(*a, **k):
            if left[0] == 0:
                raise Cut
            left[0] -= 1
            return real(*a, **k)
        return do
    with monkeypatch.context() as m:
        m.setattr(Path, "rename", step(Path.rename))
        m.setattr(firefox.shutil, "rmtree", step(firefox.shutil.rmtree))
        try:
            place.swap()
        except Cut:
            pass
    with firefox.held(invented()):
        words = {p.name: p.read_text() for p in place.path.iterdir()}
        assert words in ({"login": "old", "more": "old"}, {"login": "new", "more": "new"}) and words["login"] == ("old" if cut < 2 else "new")
        assert not place.new.exists() and not place.old.exists()


# --- SES-R4 ---------------------------------------------------------------------------------------------------

def test_ses_r4_the_filter_holds_whatever_the_caller_has_set(home, net_site, monkeypatch, capfd):
    """Seccomp: 2 in each page process, no port, nothing of the environment of the caller, a driver that says who it is."""
    planted = {"MOZ_DISABLE_CONTENT_SANDBOX": "1", "MOZ_SANDBOX_LOGGING": "1", "HTTPS_PROXY": "http://127.0.0.1:9", "SSLKEYLOGFILE": str(home / "keys"), "DEBUG": "pw:*", "DEBUGP": "1", "PLAYWRIGHT_BROWSERS_PATH": "/nowhere",
               "NODE_OPTIONS": "--no-warnings", "LD_LIBRARY_PATH": "/nowhere", "AWS_SECRET_ACCESS_KEY": "PLANTED-secret", "MOZ_REMOTE_DEBUGGING_PORT": "9222"}
    for k, v in planted.items():
        monkeypatch.setenv(k, v)
    with firefox.held(invented()) as place:
        b = firefox.start(place.path, invented())
        try:
            b.guard.open(net_site.url("/login2"))
            b.check()
            pages = [p for p in firefox.family(b.pid) if " ".join(firefox.arguments(p)).endswith(" tab")]
            assert pages and {firefox._status(p, "Seccomp") for p in pages} == {"2"} and {firefox._status(p, "NoNewPrivs") for p in pages} == {"1"}
            everybody = [int(firefox._status(b.pid, "PPid")), *firefox.family(b.pid)]
            assert firefox.open_ports(everybody) == []
            for p in everybody:
                env = {e.split(b"=")[0].decode(): e.partition(b"=")[2].decode() for e in firefox._read(p, "environ").split(b"\0") if b"=" in e}
                assert not {k for k, v in planted.items() if env.get(k) == v}, firefox.arguments(p)[:2]  # Firefox gives its pages an LD_LIBRARY_PATH of its own
                if env:
                    assert env.get("HOME") in (None, str(place.path / "home")) and env.get("PATH") in (None, "/usr/bin:/bin")
            args = firefox.arguments(b.pid)
            assert args[0] == str(firefox.program()) and not [a for a in args if "proxy" in a or "user-agent" in a or a.startswith("--remote")] and "-headless" in args and "-juggler-pipe" in args
            said = b.guard.page.evaluate("() => [navigator.userAgent, navigator.webdriver]")
            assert said == [f"Mozilla/5.0 (X11; Linux x86_64; rv:{firefox.build().version.split('.')[0]}.0) Gecko/20100101 Firefox/{firefox.build().version.split('.')[0]}.0", True]
        finally:
            b.close()
    assert os.environ["MOZ_DISABLE_CONTENT_SANDBOX"] == "1" and not (home / "keys").exists()
    out = capfd.readouterr()
    assert "pw:" not in out.err + out.out


def test_ses_r4_a_page_without_the_filter_ends_the_browser(home, monkeypatch):
    real = firefox.environment
    monkeypatch.setattr(firefox, "environment", lambda folder: {**real(folder), "MOZ_DISABLE_CONTENT_SANDBOX": "1"})
    monkeypatch.setattr(firefox.Browser.check, "__defaults__", (2,))
    with firefox.held(invented()) as place, pytest.raises(CliError) as e:
        firefox.start(place.path, invented())
    assert e.value.code == "BROWSER_UNAVAILABLE" and "without its filter" in e.value.message
    wait_until_gone(place.path)


def test_only_the_loaded_firefox_counts(user_home, monkeypatch):
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", BUILD)
    with pytest.raises(CliError) as e:
        firefox.start(user_home / "x", invented())
    assert e.value.code == "BROWSER_MISSING" and "fsh browser install" in e.value.hint and not (user_home / "x").exists()


WHERE = "import sys, subprocess, tests.conftest; from tests.browser import conftest; print(conftest.BUILD, flush=True); sys.argv[1:] and subprocess.run([sys.executable, '-c', sys.argv[1]])"


@pytest.mark.parametrize("there", ["whole", "half of it", "of another version", "nothing"])
def test_the_tests_find_the_browser_in_its_usual_folder(there, user_home, tmp_path):
    """In the home folder with which the run was started, also from a worker, which was started with the invented one."""
    usual = firefox.build_folder()
    if there != "nothing":
        program = firefox.program() if there != "of another version" else usual / "firefox-1" / "firefox" / "firefox"
        program.parent.mkdir(parents=True)
        program.touch(0o755)
    if there not in ("nothing", "half of it"):
        (program.parents[1] / "INSTALLATION_COMPLETE").touch()

    def found(**settings: str) -> list[str]:
        env = {k: v for k, v in clean_env(HOME=str(user_home), PYTHONPATH=str(ROOT)).items() if k != "TEST_FIREFOX"}
        return subprocess.run([sys.executable, "-c", WHERE, WHERE], env=env | settings, cwd=ROOT, capture_output=True, text=True, check=True).stdout.splitlines()
    assert found() == [str(usual) if there == "whole" else ""] * 2
    for other in (str(tmp_path / "no such folder"), ""):
        assert found(TEST_FIREFOX=other) == [other] * 2, "the variable wins when it is set"


def test_deleting_logins(home, clock):
    a, b = (invented(name=n) for n in ("invented", "other"))
    folder = sites.browser_folder()
    with sites.opened() as db:
        sites.turn_on(db, a)
    for s in (a, b):
        with firefox.held(s) as place:
            place.path.mkdir()
    (folder / "Default").mkdir()  # the Chrome profile of the earlier version
    assert firefox.forget(a) is True and firefox.forget(a) is False and firefox.site_folder(b).exists()
    p = holder(home)
    with pytest.raises(CliError) as e:
        firefox.forget_all()
    assert e.value.code == "SITE_BUSY" and firefox.site_folder(b).exists() and (folder / "Default").exists()
    p.communicate(b"x", 40)
    firefox.forget_all()
    assert [x.name for x in folder.iterdir()] == ["sites.db"]
    with sites.opened(make=False) as db:
        assert sites.state(sites._row(db, "invented"), a)[0] == "on"


def test_dmn_r5_while_a_page_hangs_a_search_answers_as_always(home):
    env = clean_env(HOME=str(home), FSH_HOME=str(home / "data"), PYTHONPATH=f"{clean_env()['PYTHONPATH']}:{ROOT}")
    fsh = lambda *argv: subprocess.run([sys.executable, "-m", "fsh.cli", *argv], env=env, cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert fsh("init").returncode == 0
    p = holder(home, "hang")
    try:
        for argv in (("search", "gaps stay open"), ("stats",), ("card", "list")):
            assert '"ok":true' in fsh(*argv).stdout.replace(" ", "")[:20], argv
        assert p.poll() is None
    finally:
        p.communicate(b"x", 60)


@pytest.mark.parametrize("number", [signal.SIGINT, signal.SIGTERM, signal.SIGHUP])
def test_a_second_ctrl_c_does_not_cut_off_the_clean_up(home, monkeypatch, number):
    """The first one ends the import. The second one comes while its folder is taken away: the login that nobody has accepted is gone all the same."""
    end, before = firefox.Folder.end, signal.getsignal(number)

    def end_and_again(place):
        os.kill(os.getpid(), number)
        end(place)
    monkeypatch.setattr(firefox.Folder, "end", end_and_again)
    with pytest.raises(KeyboardInterrupt, match="the first"), firefox.held(invented()) as place:
        place.new.mkdir()
        raise KeyboardInterrupt("the first")
    assert not place.new.exists() and signal.getsignal(number) is before
    with firefox.held(invented()):  # the lock is free
        pass


def test_a_browser_that_dies_between_two_steps_is_an_error_and_no_end(home):
    """`fsh.cli` leaves SIGPIPE to the system: writing to a driver that is gone would then end fsh without a word, and nothing would be put back."""
    code = HOLDER.replace("import sys\n", "import os, signal, sys\nimport fsh.cli\n", 1).replace("    print('ready', flush=True)\n    sys.stdin.read(1)\n    b.close()\n", """
    (place.path / 'mine').touch()
    for pid in firefox.users(place.path):
        os.kill(pid, signal.SIGKILL)
    while firefox.users(place.path):
        pass
    try:
        for _ in range(3):
            b.guard.page.evaluate('1')
    except Exception as e:
        print('error', flush=True)
    b.close()
print('put back', signal.getsignal(signal.SIGPIPE) == signal.SIG_DFL)
""")
    p = subprocess.run([sys.executable, "-c", code], env=clean_env(HOME=str(home), FSH_HOME=str(home / "data"), PYTHONPATH=f"{clean_env()['PYTHONPATH']}:{ROOT}"), cwd=ROOT, capture_output=True, text=True, timeout=90)
    assert (p.returncode, p.stdout.split("\n")) == (0, ["error", "put back True", ""]), p.stderr[-2000:]
