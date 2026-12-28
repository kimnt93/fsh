"""The way of `docs/sessions.md`, from a site that is off to marks that are tested, broken and learned anew: each command as the owner or an agent gives it, in
an invented home folder, on the invented site. Then what the owner sees when a guess of `config/sources.yaml` was wrong."""

from __future__ import annotations

import json
import os
import time

import pytest

from fsh.agent import launch, loop
from fsh.browser import steps
from fsh.commands import agent as sessions
from fsh.commands import site as command
from fsh.core import config, migrations, sites
from fsh.core.db import connect
from fsh.core.output import CliError
from tests import fakesite
from tests.agent.conftest import RELAY
from tests.agent.programs import program
from tests.browser.conftest import invented
from tests.browser.test_import import CODE, bring, home, known, line, web  # noqa: F401 - two fixtures and the helpers of an import
from tests.browser.test_learn import cards
from tests.browser.test_learn_command import POINTS, user_home  # noqa: F401 - a fixture: a short path for the socket of a session
from tests.browser.test_steps import paged  # noqa: F401 - a fixture
from tests.fakesite import entries
from tests.integration.terminal import Terminal, answer

READS = r'''
import re
for by in ("ana", "bob"):
    fsh.call("open", address="/" + by)
    look = fsh.call("look", all=True)
    ids = [int(n) for n in re.findall(r"\[(\d+) post", look)] or [int(re.search("call read with (\\d+)", look)[1])]
    fsh.call("read", ids=ids)
fsh.call("done", result="found")
'''


@pytest.fixture
def runs(home, web, paged, monkeypatch, tmp_path):  # noqa: F811
    """`runs(body)` gives `fsh agent read` and `fsh site learn` an invented program with this body."""
    paged()
    ahead = [0.0]  # nobody sleeps the five seconds between two steps: this process puts its clock on instead
    monkeypatch.setattr(sites, "clock", lambda: time.time() + ahead[0])
    monkeypatch.setattr(sites, "pause", lambda seconds: ahead.__setitem__(0, ahead[0] + seconds))
    config.db_path().parent.mkdir(parents=True, exist_ok=True)
    conn = connect(config.db_path())
    migrations.migrate(conn)
    conn.close()

    def choose(body: str) -> None:
        path = program(tmp_path, body)
        monkeypatch.setattr(loop, "chosen", lambda: loop.Agent("invented", "1.0", "m", lambda s: [str(path), "--mcp", json.dumps([*RELAY, s.socket])], lambda tmp: launch.environment(os.environ, tmp)))
    return choose


def owner(home, web, *argv: str) -> dict:  # noqa: F811
    """One command in a terminal of the owner, who types the name of the site."""
    with Terminal(home, str(web.port), *argv, code=CODE, FSH_HOME=str(home / "data")) as t:
        t.wait_for("to go on")
        t.type("invented\n")
        return answer(t.end(90)[1])


def read(task: str = "new posts") -> dict:
    from types import SimpleNamespace
    return sessions.read(SimpleNamespace(site="invented", task=task, item=None, run=None)).data


def layout() -> dict:
    return next(s["layout"] for s in command.show_list().data["sites"] if s["site"] == "invented")


def test_from_off_to_tested_to_broken_and_back(home, web, runs):  # noqa: F811
    runs(READS)
    web.pages.update({"/ana": entries(6), "/bob": entries(6, by="bob", first=20)})
    assert known() == ("off", None) and layout() == {"state": "draft", "version": 1}
    with pytest.raises(CliError) as e:
        read()
    assert e.value.code == "SITE_OFF"
    assert owner(home, web, "on", "invented")["data"]["state"] == "on"
    with pytest.raises(CliError) as e:
        read()
    assert e.value.code == "LOGIN_REQUIRED" and "fsh site import invented" in e.value.hint
    got = bring(home, web, line())
    assert got["ok"] and got["data"]["signed_in"] and got["data"]["file_deleted"]
    said = read()
    assert (said["items"], said["result"], said["stopped"]) == (12, "found", None) and layout()["state"] == "tested" and not layout()["check_due"]
    web.pages.update({"/ana": cards(101), "/bob": cards(120, by="bob"), "/eve": cards(140, by="eve")})
    said = read()
    assert (said["items"], said["stopped"]) == (0, "LAYOUT_CHANGED") and layout()["state"] == "broken"
    shown = command.show_steps("invented").data["layout"]
    assert shown["failures_in_a_row"] == 2 and "0 of 0 posts" in shown["why"]
    with pytest.raises(CliError) as e:
        read()
    assert e.value.code == "LAYOUT_CHANGED" and "fsh site learn invented" in e.value.hint
    runs(POINTS % False)
    said = command.learn("invented", None).data
    assert said["outcome"] == "learned" and layout()["state"] == "draft" and layout()["learned_here"]
    runs(READS)
    assert read()["items"] == 12 and layout()["state"] == "tested"
    assert not web.changes


def test_a_wrong_name_of_the_login_cookie(home, web):  # noqa: F811
    """The export has no cookie of the name in the list: the answer says which name it looked for, nothing goes out, and the older login still works."""
    assert bring(home, web, line())["ok"]
    before = known()
    web.forget()
    got = bring(home, web, line(name="another_name"))
    assert got["error"]["code"] == "LOGIN_REQUIRED" and "`sid`" in got["error"]["message"] and "file is still there" in got["error"]["hint"] and known() == before and web.hits == []


def test_a_search_a_page_and_a_list_that_were_guessed_wrong(reader, net_site, paged):  # noqa: F811
    """`find` leads nowhere; `open` leaves out a page that is needed; a list comes by a request that nobody has allowed."""
    paged()
    r = reader(find="https://invented.localhost/seek?q={words}", open=("/{name}",))
    net_site.pages["/seek"] = (404, {}, "<h1>Not here</h1>")
    assert "the site answered with HTTP 404: there may be no such page" in r.call("find", {"words": "bond rates"})
    assert "it is none of the pages that are read here" in r.call("open", {"address": "/ana/status/7"})
    r.close()
    site = invented(reads=())
    net_site.pages["/ana"] = "<main></main><script>fetch('/list', {method: 'POST', headers: {'content-type': 'application/json'}, body: '{\"op\": \"HomeQuery\"}'}).catch(() => {})</script>"
    r = reader(run=2, reads=())
    assert "1 requests of the page were stopped, so a list may be missing" in r.call("open", {"address": "/ana"})
    with sites.opened(make=False) as db:
        stopped = sites.stopped_requests(db, site)
    assert len(stopped) == 1 and stopped[0]["method"] == "POST" and stopped[0]["address"].endswith("/list")
