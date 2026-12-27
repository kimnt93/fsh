"""The network of the tests. The client of fsh has no setting that opens it for a local server; a test replaces its functions, and only here."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

import httpx
import pytest

from fsh.core import http, sites, sources
from fsh.core.output import CliError

NOON = 1_800_000_000.0 - 1_800_000_000 % 86400 + 43200  # noon UTC of an invented day


class Clock:
    """The clock of fsh in a test: it moves only when somebody waits or a test turns it."""

    def __init__(self, now: float = NOON) -> None:
        self.now, self.waits = now, []

    def __call__(self) -> float:
        return self.now

    def pause(self, seconds: float) -> None:
        self.waits.append(seconds)
        self.now += seconds


class Net:
    """Answers instead of the network. `asked` are the requests in the order in which they would have gone out, `at` their times. A robots.txt
    is missing (404) unless `robots` says something."""

    def __init__(self, clock: Clock) -> None:
        self.clock, self.asked, self.at = clock, [], []
        self.robots: Callable[[httpx.Request], httpx.Response] = lambda r: httpx.Response(404)
        self.handler: Callable[[httpx.Request], httpx.Response] = lambda r: httpx.Response(404)

    def answer(self, handler: Callable[[httpx.Request], httpx.Response]) -> Net:
        self.handler = handler
        return self

    @property
    def urls(self) -> list[str]:
        return [str(r.url) for r in self.asked]

    @property
    def pages(self) -> list[str]:
        return [u for u in self.urls if not u.endswith("/robots.txt")]

    def send(self, at, accept, limit, seconds, into=None, look=None, cut=False, given=None) -> httpx.Response:
        back = {} if not given else {"If-None-Match": given[0]} if given[0] else {"If-Modified-Since": given[1]}
        request = httpx.Request("GET", str(at), headers={"User-Agent": http.USER_AGENT, "Accept": accept, **back})
        self.asked.append(request)
        self.at.append(self.clock.now)
        r = (self.robots if at.path == "/robots.txt" else self.handler)(request)
        r.request = request
        body = r.read()
        if look and r.is_success:
            look(r)
        if len(body) > limit and not cut:
            raise CliError("UNSUPPORTED", f"{at} is larger than fsh loads")
        if into is not None and r.is_success:
            into.write(body)
        return r


@pytest.fixture
def clock(monkeypatch) -> Clock:
    c = Clock()
    for module in (sources, sites):
        monkeypatch.setattr(module, "clock", c)
    for module in (http, sites):
        monkeypatch.setattr(module, "pause", c.pause)
    return c


@pytest.fixture
def user_home(tmp_path_factory, monkeypatch) -> Path:
    """A home folder of its own: no count of another test, no switch."""
    home = tmp_path_factory.mktemp("user")
    monkeypatch.setenv("HOME", str(home))
    return home


@pytest.fixture
def net(clock, user_home, monkeypatch) -> Net:
    n = Net(clock)
    monkeypatch.setattr(http, "_send", n.send)
    return n
