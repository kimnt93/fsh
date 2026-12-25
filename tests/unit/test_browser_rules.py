"""The rules of the browser profile on the real code: SES-R2, SES-R3 and SES-R4 of plan v2 (`logic.json`)."""

from __future__ import annotations

import os
import re
import stat
from pathlib import Path

import playwright
import pytest
from hypothesis import strategies as st

from fsh.browser import chrome, window
from fsh.core.output import EXIT_CODES, CliError
from logic import saved
from logic.every import every
from logic.profile_record import record
from logic.profile_world import WHO, World

ME = 1000


# --- SES-R2: mode 0700, outside fsh's home folder and any git checkout ---------------------------------------

def folder(mode: int, kind: int = stat.S_IFDIR, owner: int = ME) -> os.stat_result:
    return os.stat_result((kind | mode, 1, 1, 2, owner, 100, 4096, 0, 0, 0))


def test_ses_r2_only_a_folder_of_mode_0700_of_the_same_user():
    fine = [mode for mode in range(0o1000) if chrome.unsafe_folder(folder(mode), ME) is None]
    assert fine == [0o700], f"SES-R2: every mode tried, expected only 0700 to pass, got {[f'{m:04o}' for m in fine]}"
    assert chrome.unsafe_folder(folder(0o2700), ME) is None  # a parent folder can pass its group on; the group still may do nothing
    for wrong in (folder(0o700, stat.S_IFLNK), folder(0o700, stat.S_IFREG), folder(0o700, stat.S_IFSOCK), folder(0o700, owner=0), folder(0o700, owner=ME + 1)):
        assert chrome.unsafe_folder(wrong, ME), f"SES-R2: {wrong}, expected a refusal, got a pass"


def test_ses_r2_apart_from_the_home_folder_and_any_git_checkout(tmp_path):
    """Every folder of a small tree as the profile, with fsh's home at every place of it, and a git checkout at every place of it or none."""
    root = tmp_path / "u"
    places = [root, *(root.joinpath(*p) for p in (("a",), ("a", "b"), ("a", "b", "c"), ("d",), ("d", "e")))]
    for p in places:
        p.mkdir(parents=True, exist_ok=True)
    link = tmp_path / "link"
    link.symlink_to(root / "a")
    for checkout in (None, *places):
        for git in ("folder", "file", "broken link") if checkout else ("",):  # a worktree has a file, not a folder
            dot = checkout / ".git" if checkout else root
            if git == "folder":
                dot.mkdir()
            elif git == "file":
                dot.write_text("gitdir: elsewhere\n")
            elif git:
                dot.symlink_to(tmp_path / "nowhere")
            for home in places:
                for profile in places:
                    inside = profile.is_relative_to(home) or home.is_relative_to(profile) or bool(checkout and profile.is_relative_to(checkout))
                    got = chrome.unsafe_place(profile, home)
                    assert bool(got) == inside, f"SES-R2: profile {profile}, home {home}, checkout {checkout}, expected {'a refusal' if inside else 'a pass'}, got {got}"
            if checkout == root / "a":
                assert chrome.unsafe_place(link / "x", root / "d"), "SES-R2: a way through a link into a checkout, expected a refusal, got a pass"
            if git:
                dot.rmdir() if git == "folder" else dot.unlink()
    assert chrome.unsafe_place(Path("state/browser"), root), "SES-R2: a relative path, expected a refusal, got a pass"


def test_ses_r2_the_folder_is_made_with_its_mode_at_once(tmp_path, monkeypatch):
    made = []
    real = os.mkdir

    def mkdir(path, mode=0o777, **kw):
        real(path, mode, **kw)
        made.append((Path(path).name, stat.S_IMODE(os.lstat(path).st_mode)))

    monkeypatch.setattr(os, "mkdir", mkdir)
    monkeypatch.setattr(os, "chmod", lambda *a, **k: pytest.fail("SES-R2: the mode was corrected afterwards"))
    before = os.umask(0)
    try:
        profile = tmp_path / ".local/state/fsh/browser"
        assert chrome.private_folder(profile, tmp_path / "home") == profile
    finally:
        os.umask(before)
    assert ("browser", 0o700) in made and ("fsh", 0o700) in made, f"SES-R2: umask 0, expected fsh and browser with 0700 at once, got {made}"


@pytest.mark.parametrize("make", [lambda p: (p.mkdir(), p.chmod(0o755)), lambda p: p.symlink_to(p.parent), lambda p: p.write_text("")])
def test_an_unsafe_folder_is_refused_and_not_corrected(make, tmp_path):
    profile = tmp_path / "browser"
    make(profile)
    before = os.lstat(profile)
    with pytest.raises(CliError) as e:
        chrome.private_folder(profile, tmp_path / "home")
    assert "not safe for a login" in e.value.message and "deletes nothing" in (e.value.hint or "")
    assert os.lstat(profile).st_mode == before.st_mode and not (profile.is_dir() and list(profile.glob("fsh*")))


def test_the_profile_is_at_the_place_of_the_plan(monkeypatch):
    monkeypatch.setenv("HOME", "/home/somebody")
    monkeypatch.setenv("XDG_STATE_HOME", "/elsewhere")
    assert chrome.profile_folder() == Path("/home/somebody/.local/state/fsh/browser")


# --- SES-R3: agent and user never have the profile at the same time ------------------------------------------

EVENTS = [(what, who) for who in WHO for what in ("step", "step", "step", "outside", "kill")]
STEPS = 40


def story(number: int) -> list[tuple[str, str]]:
    """The order in which commands go on, are killed, and Chrome starts or is closed: all from one number, which shrinks to a short story."""
    script = []
    while number:
        number, event = divmod(number, len(EVENTS))
        script.append(EVENTS[event])
    return script


STORIES = st.tuples(st.integers(0, len(EVENTS) ** STEPS - 1).map(story))
WINDOW_OPEN = [*[("step", "u1")] * 5, ("outside", "u1")]
AGENT_STARTS = [*[("step", "a1")] * 6]


@every(STORIES,
       ([*WINDOW_OPEN, *AGENT_STARTS, ("outside", "a1")],),  # the refused case of the rule: a step while the window is open
       ([*WINDOW_OPEN, ("kill", "u1"), *AGENT_STARTS, ("outside", "a1")],),
       ([*WINDOW_OPEN[:-1], ("kill", "u1"), *AGENT_STARTS, ("outside", "a1"), ("outside", "u1")],),
       ([*AGENT_STARTS, ("outside", "a1"), ("kill", "a1"), *WINDOW_OPEN],))
def test_ses_r3_agent_and_user_never_have_it_at_the_same_time(script):
    world = World().play(script)
    assert world.both is None, f"SES-R3: {script}, expected one at a time, got: {world.both}"


@every(STORIES, ([*WINDOW_OPEN, ("outside", "u1"), *[("step", "u1")] * 4],))  # the allowed case: closed 12:05:00, step 12:05:01
def test_ses_r3_after_the_window_is_closed_the_agent_gets_it(script):
    world = World().play(script)
    seen = len(world.events)
    world.play([*[("step", "a1")] * 6, ("outside", "a1")])
    later = [e["event"] for e in world.events[seen:]]
    assert "spawn" in later, f"SES-R3: {script}, then all is closed and the agent starts, expected Chrome for the agent, got {later}"


def test_saved_profile_runs():
    expected, got = saved.runs("profile"), record()
    assert sorted(got) == sorted(expected), saved.ADVICE
    for name, events in got.items():
        wrong = saved.difference(expected[name], events)
        assert not wrong, f"the run {name}, {wrong}. {saved.ADVICE}"


def test_who_has_it_is_said_with_the_code_of_the_contract():
    class Taken:
        def __init__(self, *found): self.found = list(found)
        def lock(self): return None
        def unlock(self, lock): raise AssertionError
        def browsers(self): return self.found
        def wait(self): return False
    for found, code in (([chrome.Browser(7, False)], "WITH_USER"), ([chrome.Browser(7, True)], "CONFLICT"), ([], "CONFLICT")):
        with pytest.raises(CliError) as e:
            chrome.take(Taken(*found))
        assert e.value.code == code
    assert EXIT_CODES["WITH_USER"] == 3 and EXIT_CODES["BROWSER_MISSING"] == 7


# --- SES-R4: how Chrome runs -----------------------------------------------------------------------------------

PROFILE = Path("/home/u/.local/state/fsh/browser")
ALLOWED = [*chrome.PLAYWRIGHT_FLAGS, "--disable-features=HttpsUpgrades,MediaRouter", "--enable-features=CDPScreenshotNewSurface", "--window-size=1366,900",
           f"--user-data-dir={PROFILE}", "--remote-debugging-pipe", "about:blank"]
REFUSED = ["--no-sandbox", "--disable-setuid-sandbox", "--no-zygote-sandbox", "--disable-gpu-sandbox", "--disable-seccomp-filter-sandbox", "--remote-debugging-port=0", "--remote-debugging-port=9222",
           "--remote-debugging-address=0.0.0.0", "--remote-debugging-pipe=x", "--remote-allow-origins=*", "--proxy-server=socks5://127.0.0.1:1080", "--proxy-pac-url=http://127.0.0.1/p", "--proxy-auto-detect",
           "--proxy-bypass-list=*", "--host-resolver-rules=MAP * 127.0.0.1", "--user-agent=Mozilla/5.0", "--disable-blink-features=AutomationControlled", "--disable-features=AutomationControlled",
           "--disable-features=MediaRouter,AutomationControlled", "--headless", "--headless=new", "--load-extension=/x", "--disable-web-security", "--ignore-certificate-errors", "--enable-logging", "--log-file=/tmp/x",
           "--log-net-log=/tmp/x", "--ssl-key-log-file=/tmp/x", "--password-store=gnome", "--password-store", "--user-data-dir=/tmp/other", "--profile-directory=Default", "--window-size=1366", "--window-size=1,2,3",
           "--window-size=1366,900x", "--no-sandbox=false", "--NO-SANDBOX", "-no-sandbox", "https://example.com/", "chrome://settings"]


def test_ses_r4_only_playwrights_own_flags_and_a_window_size():
    assert chrome.foreign_flags(ALLOWED, PROFILE) == [], "SES-R4: Playwright's flags and a window size, expected a pass"
    for flag in REFUSED:
        got = chrome.foreign_flags([*ALLOWED, flag], PROFILE)
        assert got == [flag], f"SES-R4: {flag}, expected a refusal, got {got}"
    assert chrome.foreign_flags(REFUSED, PROFILE) == REFUSED
    assert chrome.foreign_flags([f"--user-data-dir={PROFILE}", *chrome.WINDOW_FLAGS], PROFILE) == []  # the login window


def test_ses_r4_the_list_is_that_of_the_installed_library():
    code = (Path(playwright.__file__).parent / "driver/package/lib/coreBundle.js").read_text(encoding="utf-8")
    block = code.split("chromiumSwitches = (options) => [", 1)[1].split("].filter(Boolean)", 1)[0]
    flags = set(re.findall(r'"(--[^"]+)"', block))
    own = {f for f in flags if not f.endswith("-features=")}
    assert own == chrome.PLAYWRIGHT_FLAGS and {f"{n}=" for n in chrome.FEATURE_LISTS} == flags - own


def test_ses_r4_no_setting_of_the_caller_reaches_chrome_or_the_driver(monkeypatch, tmp_path):
    bad = {n: "planted" for n in ("DEBUG", "PWDEBUG", "DEBUG_FILE", "DEBUGP", "NODE_OPTIONS", "SSLKEYLOGFILE", "CHROME_LOG_FILE", "LD_PRELOAD", "LD_LIBRARY_PATH", "SELENIUM_REMOTE_URL",
                                  "PLAYWRIGHT_BROWSERS_PATH", "http_proxy", "https_proxy", "all_proxy", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "no_proxy", "FSH_PROXY", "CHROME_USER_DATA_DIR", "GOOGLE_API_KEY")}
    for name, value in bad.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("LC_ALL", "C.UTF-8")
    for own in (False, True):
        env = chrome.environment_for(":7", own)
        assert "planted" not in env.values() and env["DISPLAY"] == ":7" and env["LC_ALL"] == "C.UTF-8", f"SES-R4: expected none of {sorted(bad)}, got {sorted(env)}"
    before = dict(os.environ)
    with chrome._only({"PATH": "/usr/bin"}):
        assert dict(os.environ) == {"PATH": "/usr/bin"}
    assert dict(os.environ) == {k: v for k, v in before.items() if k != "DEBUGP"}  # Playwright looks for this one at every message


# --- the address of the login window ----------------------------------------------------------------------------

@pytest.mark.parametrize("url", ["--no-sandbox", "-x", "", "example.com", "file:///etc/passwd", "javascript:alert(1)", "chrome://settings", "https://", "https://me:secret@example.com/", "https://me@example.com/",
                                 "https://example.com/ --no-sandbox", "https://example.com/\n--x", "http://[::1", "data:text/html,x"])
def test_the_window_opens_only_plain_addresses(url):
    with pytest.raises(CliError) as e:
        window.address(url)
    assert e.value.code == "USAGE" and "secret" not in e.value.message
    assert window.address("https://example.com/login?next=%2F") and window.address("http://127.0.0.1:8000/")
