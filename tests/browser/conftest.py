"""The real Firefox of fsh and an invented site on 127.0.0.1. The browser lies where `fsh browser install` has loaded it, or in the folder that
`TEST_FIREFOX` names. Without one these tests are left out, and with `BROWSER_TESTS=must` (as in CI) that is an error."""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Callable, Iterator

import pytest

from fsh.browser import firefox, guard
from fsh.browser import reader as reader_module
from fsh.browser.reader import Reader
from fsh.core import sites, sources
from fsh.core.output import CliError
from fsh.core.sites import Site as Entry
from tests import fakesite

def home_of_the_user() -> Path | None:
    """The home folder with which this run was started. `tests/conftest.py` has set an invented one by now, and a worker of `-n` was started
    with that one, so its parent is asked."""
    pid = os.getpid()
    while pid > 1:
        env = dict(e.split(b"=", 1) for e in firefox._read(pid, "environ").split(b"\0") if b"=" in e)
        home = Path(os.fsdecode(env.get(b"HOME", b"")))
        if not home.name.startswith("fsh-test-home-"):
            return home if home.is_absolute() else None
        pid = int(firefox._status(pid, "PPid") or 0)
    return None


def folder_of_the_browser() -> str:
    """What `TEST_FIREFOX` says, right or wrong; else the usual folder, when this version of the Firefox lies there whole. Empty: there is none."""
    if "TEST_FIREFOX" in os.environ:
        return os.environ["TEST_FIREFOX"]
    if (home := home_of_the_user()) is None:
        return ""
    with pytest.MonkeyPatch.context() as m:
        m.setenv("HOME", str(home))
        try:
            return str(firefox.installed().parents[2])
        except CliError:  # none, half of one, or that of another version
            return ""


BUILD = folder_of_the_browser()
MISSING = "TEST_FIREFOX names no folder" if "TEST_FIREFOX" in os.environ else "the Firefox of fsh is not in its usual folder: `fsh browser install` loads it, or TEST_FIREFOX names another folder"


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    here = [i for i in items if Path(str(i.fspath)).is_relative_to(Path(__file__).parent)]
    if here and not (BUILD and Path(BUILD).is_dir()):
        if os.environ.get("BROWSER_TESTS") == "must":
            raise pytest.UsageError(MISSING)
        for i in here:
            i.add_marker(pytest.mark.skip(reason=MISSING))


def link_browser(home: Path) -> None:
    """An invented home folder finds the browser where fsh looks for it."""
    state = home / ".local" / "state" / "fsh"
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    (state / "firefox").symlink_to(BUILD)


@pytest.fixture
def home(user_home, clock, monkeypatch, tmp_path) -> Path:
    """A user of their own; the clock moves only when fsh waits."""
    link_browser(user_home)
    monkeypatch.setenv("FSH_HOME", str(tmp_path / "data"))
    monkeypatch.setattr(guard, "clock", clock)
    return user_home


@pytest.fixture
def net_site(monkeypatch) -> Iterator[fakesite.Site]:
    s = fakesite.Site()
    s.pages["/login"] = fakesite.LOGIN
    monkeypatch.setattr(guard, "WEB", ("http", s.port))
    monkeypatch.setattr(guard, "QUIET", 0.2)  # this site answers at once
    monkeypatch.setattr(reader_module, "PATIENCE", 0.5)
    yield s
    s.close()


def invented(**change: object) -> Entry:
    """The entry of the list; `change` as a test needs it. Many steps, because one test walks through many pages."""
    return sites.of_entry(sources.entries()["invented"])._replace(**{"steps": sources.MOST_STEPS, **change})


def until_it_leads_on(site: fakesite.Site, monkeypatch: pytest.MonkeyPatch, longest: float = 30) -> None:
    """For a test whose `/page` leads on: `Guard.settle` ends when a page has been quiet for a moment, and on a busy computer Firefox may need longer until it goes where the
    page leads. From now on it waits until the guard has heard of that."""
    real = guard.Guard.settle

    def settle(self: guard.Guard, *how: float) -> None:
        until = time.monotonic() + longest
        real(self, *how)
        while self.wanted is None and not self.stopped and [h.path for h in site.hits[-1:]] == ["/page"] and time.monotonic() < until:
            real(self, *how)
    monkeypatch.setattr(guard.Guard, "settle", settle)


def arrived(r: Reader, site: fakesite.Site, many: int, longest: float = 30, after: float = 1) -> list[str]:
    """What arrived at the site, in its order: waits until so many requests have come, and then looks for a while whether one more does. Meanwhile the browser goes on, so
    that the guard judges what the page still asks for."""
    assert r._browser.guard.page
    until = time.monotonic() + longest
    while len(site.at()) < many and time.monotonic() < until:
        r._browser.guard.page.wait_for_timeout(20)
    r._browser.guard.page.wait_for_timeout(after * 1000)
    return site.at()


Open = Callable[..., Reader]


@pytest.fixture
def reader(home, net_site) -> Iterator[Open]:
    """Makes a reader of the invented site: turned on, with its login unless `sid` is empty."""
    made: list[Reader] = []

    def make(store=None, sid: str = fakesite.SID, run: int = 1, until: float = 86400 * 20, account: str = "", **change: object) -> Reader:
        site = invented(**change)
        with sites.opened() as db:
            sites.turn_on(db, site)
            if sid and sites.login(db, site) is None:
                sites.keep_login(db, site, sites.clock() + until, account)
        kept: dict[str, dict] = {}

        def keep(record: dict) -> str | None:
            return None if record["id"] in kept else kept.setdefault(record["id"], record)["id"]
        r = Reader(site, run, store or keep)
        r.kept = kept  # type: ignore[attr-defined]
        made.append(r)
        if sid:
            r._browser.context.add_cookies([{"name": "sid", "value": sid, "domain": fakesite.HOST, "path": "/", "httpOnly": True, "expires": sites.clock() + until}])
        return r
    yield make
    for r in made:
        r.close()
    assert not any(firefox.browsers(p) for p in [sites.browser_folder()])
