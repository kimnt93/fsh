"""The browser tests that need a real Chrome or the real x11vnc run where these are installed. In CI `BROWSER_TESTS=must` turns every
skip into a failure, and the summary says how many ran."""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

import pytest

from fsh.browser import chrome, window
from tests.canary import tools

MUST = os.environ.get("BROWSER_TESTS") == "must"
NEEDS = {
    "real_chrome": lambda: None if chrome.find() and shutil.which("Xvfb") else "needs an installed Chrome and Xvfb",
    "real_view": lambda: None if chrome.find() and shutil.which("Xvfb") and shutil.which("x11vnc") else "needs an installed Chrome, Xvfb and x11vnc",
}


def pytest_configure(config: pytest.Config) -> None:
    for name in NEEDS:
        config.addinivalue_line("markers", f"{name}: runs with the real program, on local pages")


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo[None]):
    report = yield
    if MUST and report.skipped:
        report.outcome, report.longrepr = "failed", f"{item.nodeid} was skipped, but BROWSER_TESTS=must: {report.longrepr}"
    return report


@pytest.fixture(autouse=True)
def _real_programs(request: pytest.FixtureRequest) -> None:
    for name, missing in NEEDS.items():
        if request.node.get_closest_marker(name) and (why := missing()):
            pytest.skip(why)


@pytest.fixture
def here(tmp_path):
    with tools.computer(tmp_path / "c") as c:
        yield c


@pytest.fixture
def with_chrome(tmp_path):
    """A computer with the real Chrome and a screen."""
    # A short folder: Chrome ends at once when the address of its socket, below TMPDIR, is longer than 107 characters.
    with tempfile.TemporaryDirectory(prefix="fsh-", dir="/tmp") as short, tools.computer(Path(short, "c"), chrome.installed().path) as c, window.virtual_screen(tmp_path) as screen:
        c.more = {"DISPLAY": str(screen), "XAUTHORITY": screen.access}
        yield c
        c.clean()  # before the screen goes


def pytest_terminal_summary(terminalreporter) -> None:
    ran = {name: sum(name in r.keywords for r in terminalreporter.stats.get("passed", []) if r.when == "call") for name in NEEDS}
    terminalreporter.write_line("browser tests with the real programs that passed: " + ", ".join(f"{name} {n}" for name, n in ran.items()))
