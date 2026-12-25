"""A real Chrome with its sandbox, on pages at 127.0.0.1, with invented values. Skipped where no Chrome is installed; never in CI."""

from __future__ import annotations

import json
import signal
import subprocess
import sys

import pytest

from fsh.browser import chrome
from tests.canary import tools
from tests.canary.tools import PLANTED, Computer, Site, until

pytestmark = pytest.mark.real_chrome

AGENT = """
import json
context = chrome.start(chrome.profile_folder(), os.environ["DISPLAY"])
pid = next(b.pid for b in chrome.Profile(chrome.profile_folder()).browsers() if chrome.arguments(b.pid)[0] == chrome.PROGRAMS[0].path)
page = context.pages[0]
"""


def login(c: Computer, *addresses: str) -> subprocess.Popen[str]:
    return c.python(f"window.user_window(chrome.profile_folder(), {list(addresses)!r}, False)")


def ended(p: subprocess.Popen[str], seconds: float = 60) -> str:
    out, err = p.communicate(timeout=seconds)
    assert p.returncode == 0, out + err
    return out


def main_process(c: Computer) -> int:
    found = [b.pid for b in chrome.Profile(c.profile).browsers() if not any(a.startswith("--type=") for a in chrome.arguments(b.pid))]
    assert len(found) == 1, found
    return found[0]


def test_this_chrome_runs_here(with_chrome):
    """Without fsh around it. When this fails, the message has what Chrome said; no session value is in play here."""
    c = with_chrome
    p = subprocess.Popen([c.chrome, f"--user-data-dir={c.folder / 'plain'}", *chrome.WINDOW_FLAGS, "about:blank"], env={k: v for k, v in c.env().items() if k in ("HOME", "TMPDIR", "PATH", "LANG", "DISPLAY", "XAUTHORITY")},
                         stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    c.started.append(p)
    try:
        said, _ = p.communicate(timeout=8)
    except subprocess.TimeoutExpired:
        return  # it runs
    raise AssertionError(f"Chrome ended with {p.returncode}: {said[-3000:]}")


def test_a_login_is_found_by_the_agent_and_nowhere_else(with_chrome):
    """SES-R1 with the real programs: the user logs in and closes the window, the agent is logged in; no value stands outside the profile."""
    c = with_chrome
    with Site() as site:
        window = login(c, site.url + "/")
        assert site.ready.wait(60), "the page did not run"
        assert tools.in_processes(PLANTED) == []
        site.close.set()
        said = ended(window)
        agent = c.python(AGENT + f"""
page.goto({site.url + '/home'!r})
print(json.dumps({{"cookies": [x["name"] for x in context.cookies()], "token": page.evaluate("localStorage.getItem('token')") == {PLANTED['token']!r}}}), flush=True)
time.sleep(1)
context.close()
""", DEBUG="pw:*", DEBUGP="1")
        out, err = agent.communicate(timeout=90)
        assert agent.returncode == 0, "the agent's browser failed"  # not its text: a value could be in it
        assert json.loads(out) == {"cookies": ["sid"], "token": True}
        assert any(path == "/home" and PLANTED["cookie"] in cookie for path, cookie in site.requests)
    (c.folder / "printed").write_text(said + out + err)
    found = tools.places(c.folder, PLANTED, leave_out=c.profile)
    assert found == []
    inside = tools.places(c.profile, PLANTED)
    assert {name for name in PLANTED if any(f": {name}, " in p for p in inside)} == set(PLANTED), "the search does not find what is there"


def test_how_the_agents_chrome_runs(with_chrome):
    """SES-R4, looked at from the running processes."""
    said = json.loads(ended(with_chrome.python(AGENT + """
page.goto("data:text/html,<p>x")
everything = [int(chrome._status(pid, "PPid")), *chrome.family(pid)]
print(json.dumps({"args": chrome.arguments(pid), "foreign": chrome.foreign_flags(chrome.arguments(pid)[1:], chrome.profile_folder()), "unprotected": chrome.unprotected_pages(pid),
                  "ports": chrome.open_ports(everything), "webdriver": page.evaluate("navigator.webdriver"), "agent": page.evaluate("navigator.userAgent"),
                  "sandboxes": [a for p in chrome.family(pid) for a in chrome.arguments(p) if "no-sandbox" in a]}), flush=True)
context.close()
print(chrome.Profile(chrome.profile_folder()).browsers(), file=sys.stderr)
"""), 90))
    assert said["foreign"] == [] and said["unprotected"] == [] and said["ports"] == [] and said["sandboxes"] == []
    assert "--remote-debugging-pipe" in said["args"] and "--password-store=basic" in said["args"]
    assert said["webdriver"] is True, "the control is hidden"
    assert "Headless" not in said["agent"]
    assert chrome.Profile(with_chrome.profile).browsers() == []


def test_how_the_login_window_runs(with_chrome):
    with Site() as site:
        window = login(with_chrome, site.url + "/")
        assert site.ready.wait(60)
        pid = main_process(with_chrome)
        assert chrome.arguments(pid)[1:] == [f"--user-data-dir={with_chrome.profile}", *chrome.WINDOW_FLAGS, site.url + "/"]
        assert chrome.unprotected_pages(pid) == [] and chrome.open_ports(chrome.family(pid)) == []
        site.close.set()
        ended(window)


def test_the_real_window_outlives_fsh_and_keeps_the_agent_out(with_chrome):
    c = with_chrome
    with Site() as site:
        window = login(c, site.url + "/")
        assert site.ready.wait(60)
        pid = main_process(c)
        window.send_signal(signal.SIGKILL)
        window.wait()
        for p in (c.python(AGENT), login(c)):
            _, err = p.communicate(timeout=60)
            assert "the user has the browser" in err
        assert main_process(c) == pid
        site.close.set()
        until(lambda: not chrome.arguments(pid))
        ended(c.python(AGENT + "context.close()"), 90)


def test_a_second_chrome_hands_its_address_over_and_the_window_stays_open(with_chrome):
    c = with_chrome
    with Site() as site:
        window = login(c, site.url + "/")
        assert site.ready.wait(60)
        second = subprocess.run([c.chrome, f"--user-data-dir={c.profile}", *chrome.WINDOW_FLAGS, site.url + "/home"], env=c.env(), capture_output=True, timeout=60)
        assert second.returncode == 0
        until(lambda: any(path == "/home" for path, _ in site.requests), why="the first Chrome did not open the address")
        assert window.poll() is None and main_process(c)


def test_the_user_waits_for_the_agent(with_chrome):
    c = with_chrome
    agent = c.python(AGENT + "print('open', flush=True)\ntime.sleep(120)")
    assert agent.stdout.readline() == "open\n"
    _, err = login(c).communicate(timeout=60)
    assert "the agent has the browser" in err
    agent.send_signal(signal.SIGKILL)  # the driver sees that its pipe has ended, and ends Chrome
    agent.wait()
    until(lambda: chrome.Profile(c.profile).browsers() == [], why="Chrome stays without its reader")
    with Site() as site:
        window = login(c, site.url + "/")
        assert site.ready.wait(60)
        site.close.set()
        ended(window)


def test_doctor_with_a_chrome(with_chrome):
    done = subprocess.run([sys.executable, "-m", "fsh.cli", "browser", "doctor"], env=with_chrome.env(), stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=90)
    data = json.loads(done.stdout)["data"]
    assert data["ready"] is True and data["sandbox"] == "on" and data["missing"] == [], data
    assert not with_chrome.profile.exists() and list(with_chrome.tmp.iterdir()) == []
