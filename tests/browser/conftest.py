"""The real Firefox of fsh and an invented site on 127.0.0.1. `TEST_FIREFOX` names the folder into which `fsh browser install` has loaded the browser;
without it these tests are left out, and with `BROWSER_TESTS=must` (as in CI) that is an error."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Callable, Iterator

import pytest

from fsh.browser import firefox, guard
from fsh.browser import reader as reader_module
from fsh.browser.reader import Reader
from fsh.core import sites, sources
from fsh.core.sites import Site as Entry
from tests import fakesite

BUILD = os.environ.get("TEST_FIREFOX", "")


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    here = [i for i in items if Path(str(i.fspath)).is_relative_to(Path(__file__).parent)]
    if here and not (BUILD and Path(BUILD).is_dir()):
        if os.environ.get("BROWSER_TESTS") == "must":
            raise pytest.UsageError("TEST_FIREFOX names no folder with the Firefox of fsh")
        for i in here:
            i.add_marker(pytest.mark.skip(reason="TEST_FIREFOX names no folder with the Firefox of fsh"))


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
