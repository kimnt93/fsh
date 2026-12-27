"""The rules of the folder of a site and of the browser in it, on the real code without a browser: SES-R2, SES-R3 and SES-R4 (`logic.json`). What needs
the real Firefox is in `tests/browser/`."""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest
from hypothesis import strategies as st

from fsh.browser import firefox
from fsh.core import sites
from fsh.core.output import EXIT_CODES, CliError
from logic import saved
from logic.every import every
from logic.folder_record import BROUGHT, UP, record
from logic.folder_world import SITE, WHO, World

ME = 1000


# --- SES-R2: mode 0700, outside fsh's home folder and any git checkout ---------------------------------------

def folder(mode: int, kind: int = stat.S_IFDIR, owner: int = ME) -> os.stat_result:
    return os.stat_result((kind | mode, 1, 1, 2, owner, 100, 4096, 0, 0, 0))


def test_ses_r2_only_a_folder_of_mode_0700_of_the_same_user():
    fine = [mode for mode in range(0o1000) if sites.unsafe_folder(folder(mode), ME) is None]
    assert fine == [0o700], f"SES-R2: every mode tried, expected only 0700 to pass, got {[f'{m:04o}' for m in fine]}"
    assert sites.unsafe_folder(folder(0o2700), ME) is None  # a parent folder can pass its group on; the group still may do nothing
    for wrong in (folder(0o700, stat.S_IFLNK), folder(0o700, stat.S_IFREG), folder(0o700, stat.S_IFSOCK), folder(0o700, owner=0), folder(0o700, owner=ME + 1)):
        assert sites.unsafe_folder(wrong, ME), f"SES-R2: {wrong}, expected a refusal, got a pass"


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
                    got = sites.unsafe_place(profile, home)
                    assert bool(got) == inside, f"SES-R2: profile {profile}, home {home}, checkout {checkout}, expected {'a refusal' if inside else 'a pass'}, got {got}"
            if checkout == root / "a":
                assert sites.unsafe_place(link / "x", root / "d"), "SES-R2: a way through a link into a checkout, expected a refusal, got a pass"
            if git:
                dot.rmdir() if git == "folder" else dot.unlink()
    assert sites.unsafe_place(Path("state/browser"), root), "SES-R2: a relative path, expected a refusal, got a pass"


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
        assert sites.private_folder(profile, tmp_path / "home") == profile
    finally:
        os.umask(before)
    assert ("browser", 0o700) in made and ("fsh", 0o700) in made, f"SES-R2: umask 0, expected fsh and browser with 0700 at once, got {made}"


@pytest.mark.parametrize("make", [lambda p: (p.mkdir(), p.chmod(0o755)), lambda p: p.symlink_to(p.parent), lambda p: p.write_text("")])
def test_an_unsafe_folder_is_refused_and_not_corrected(make, tmp_path):
    profile = tmp_path / "browser"
    make(profile)
    before = os.lstat(profile)
    with pytest.raises(CliError) as e:
        sites.private_folder(profile, tmp_path / "home")
    assert "not safe for a login" in e.value.message and "deletes nothing" in (e.value.hint or "")
    assert os.lstat(profile).st_mode == before.st_mode and not (profile.is_dir() and list(profile.glob("fsh*")))


def test_the_folders_are_at_the_place_of_the_plan(monkeypatch):
    monkeypatch.setenv("HOME", "/home/somebody")
    monkeypatch.setenv("XDG_STATE_HOME", "/elsewhere")
    assert sites.browser_folder() == Path("/home/somebody/.local/state/fsh/browser")
    assert firefox.site_folder(SITE) == Path("/home/somebody/.local/state/fsh/browser/sites/site.example")
    assert firefox.build_folder() == Path("/home/somebody/.local/state/fsh/firefox")


def test_ses_r2_the_browser_folder_is_asked_for_each_folder_below_it(user_home):
    folder = sites.private_folder(sites.browser_folder() / "sites" / "x")
    assert [stat.S_IMODE(p.stat().st_mode) for p in (folder, folder.parent, folder.parent.parent)] == [0o700] * 3
    folder.parent.parent.chmod(0o755)
    with pytest.raises(CliError, match="not safe for a login"):
        sites.private_folder(folder)


# --- SES-R3: one process at a time has the folder of a site --------------------------------------------------

EVENTS = [*((what, who) for who in WHO for what in ("step", "step", "step", "outside", "kill")), ("refuse", "i1"), ("refuse", "i2")]
STEPS = 45


def story(number: int) -> list[tuple[str, str]]:
    """The order in which commands go on, are killed, and Firefox starts or ends: all from one number, which shrinks to a short story."""
    script = []
    while number:
        number, event = divmod(number, len(EVENTS))
        script.append(EVENTS[event])
    return script


STORIES = st.tuples(st.integers(0, len(EVENTS) ** STEPS - 1).map(story))


@every(STORIES,
       ([*UP, *BROUGHT],),  # the refused case of the rule: an import while the session runs
       ([*UP, ("kill", "s1"), *BROUGHT],),
       ([*UP[:-1], ("kill", "s1"), *BROUGHT, ("outside", "s1")],),
       ([*BROUGHT, *[("step", "i1")] * 4, ("kill", "i1"), *UP],),
       ([*BROUGHT, *[("step", "i1")] * 5, ("kill", "i1"), *UP],))
def test_ses_r3_one_process_at_a_time_has_the_folder(script):
    world = World().play(script)
    assert world.both is None, f"SES-R3: {script}, expected one at a time, got: {world.both}"
    assert world.lost is None, f"SES-R3: {script}, expected a whole login at any time, got: {world.lost}"
    assert "crash" not in {e["event"] for e in world.events}, f"SES-R3: {script}, expected nobody to move a folder away from a command that has it"


@every(STORIES, ([*UP, ("outside", "s1"), *[("step", "s1")] * 6],))  # the allowed case: session ended 12:05:00, import 12:05:01
def test_ses_r3_after_its_end_the_next_one_gets_it(script):
    world = World().play(script)
    seen = len(world.events)
    world.play(BROUGHT)
    later = [e["event"] for e in world.events[seen:]]
    assert "spawn" in later and "into" in later, f"SES-R3: {script}, then all has ended and an import comes, expected it to get the folder, got {later}"


def test_saved_folder_runs():
    expected, got = saved.runs("folder"), record()
    assert sorted(got) == sorted(expected), saved.ADVICE
    for name, events in got.items():
        wrong = saved.difference(expected[name], events)
        assert not wrong, f"the run {name}, {wrong}. {saved.ADVICE}"


def test_a_second_command_is_told_at_once(user_home, monkeypatch):
    monkeypatch.setattr(firefox.time, "sleep", lambda _: pytest.fail("it waited"))
    with firefox.held(SITE), pytest.raises(CliError) as e, firefox.held(SITE):
        pass
    assert e.value.code == "SITE_BUSY" and EXIT_CODES["SITE_BUSY"] == 4 and e.value.retry_after_sec


# --- SES-R4: how Firefox runs -------------------------------------------------------------------------------

def test_ses_r4_the_settings_are_those_of_the_plan():
    off = ("media.peerconnection.enabled", "network.webtransport.enabled", "dom.push.enabled", "dom.reporting.enabled", "security.csp.reporting.enabled")
    assert all(firefox.SETTINGS[name] is False for name in off) and firefox.SETTINGS["network.dns.disablePrefetch"] is True
    assert firefox.SETTINGS["network.http.speculative-parallel-limit"] == firefox.SETTINGS["network.http.redirection-limit"] == 0
    assert not [n for n in firefox.SETTINGS if "serviceWorkers" in n or "useragent" in n or "proxy" in n or "sandbox" in n or "webdriver" in n or "remote" in n]


def test_ses_r4_no_setting_of_the_caller_reaches_firefox_or_the_driver(monkeypatch):
    bad = {n: "planted" for n in ("MOZ_DISABLE_CONTENT_SANDBOX", "MOZ_LOG", "DEBUG", "PWDEBUG", "DEBUG_FILE", "DEBUGP", "NODE_OPTIONS", "SSLKEYLOGFILE", "LD_PRELOAD", "LD_LIBRARY_PATH", "PLAYWRIGHT_BROWSERS_PATH", "http_proxy",
                                  "https_proxy", "HTTPS_PROXY", "ALL_PROXY", "XDG_CONFIG_HOME", "DISPLAY", "DBUS_SESSION_BUS_ADDRESS", "AWS_SECRET_ACCESS_KEY", "FSH_HOME")}
    for name, value in bad.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("PATH", "/planted")
    env = firefox.environment(Path("/folder"))
    assert set(env) == {"PATH", "HOME", "TMPDIR", "LANG"} and "planted" not in str(env) and env["HOME"] == "/folder/home", f"SES-R4: got {sorted(env)}"
    before = dict(os.environ)
    with firefox._only({"PATH": "/usr/bin"}):
        assert dict(os.environ) == {"PATH": "/usr/bin"}
    assert {k: v for k, v in before.items() if k != "DEBUGP"} == {k: v for k, v in os.environ.items() if k != "DEBUGP"}


def test_only_one_host_gives_the_browser():
    assert firefox.HOST.startswith("https://cdn.playwright.dev/")
