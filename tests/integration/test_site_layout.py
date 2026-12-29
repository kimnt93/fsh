"""What `fsh site list` and `fsh site steps` say of the marks of a site, and what the loop does with a site whose marks no longer fit."""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path

import pytest

from fsh.agent import loop
from fsh.browser import reader as real
from fsh.browser import steps
from fsh.commands import site as command
from fsh.core import drift, sites, sources
from fsh.core.output import CliError
from tests import fakesite
from tests.agent.conftest import user_home  # noqa: F401 - a fixture: a short path for the socket of a session
from tests.agent.test_loop import Reader, agent, item  # noqa: F401 - a fixture and two helpers
from tests.conftest import clean_env
from tests.integration.daemon_home import FSH
from tests.integration.terminal import Terminal


def fsh(home: Path, *argv: str) -> dict:
    env = clean_env(HOME=str(home), FSH_HOME=str(home / "data"), XDG_STATE_HOME=str(home / ".local/state"), XDG_CONFIG_HOME=str(home / ".config"))
    return json.loads(subprocess.run([FSH, *argv], capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL, timeout=100).stdout)


def test_the_list_says_for_nine_sites_whether_their_marks_fit(user_home):  # noqa: F811
    """Six are off and drafts, three open ones were tested before they came, and looking writes nothing. The others are read by the general rule and have no marks."""
    data = fsh(user_home, "site", "list")["data"]
    here = {s["site"]: (s["state"], s["layout"]) for s in data["sites"] if "layout" in s}
    assert {n: s for n, (s, _) in here.items()} == dict.fromkeys(("youtube", "reddit", "substack", "x", "linkedin", "facebook"), "off")
    assert all(layout == {"state": "draft", "version": steps.shipped(n).version} for n, (_, layout) in here.items())
    assert {s["source"]: s["layout"]["state"] for s in data["open"] if "layout" in s} == dict.fromkeys(("arxiv", "hackernews", "bluesky"), "tested") and not steps.steps_file().exists()


def test_the_list_names_the_day_of_the_next_check_and_what_is_broken(user_home, clock):  # noqa: F811
    x = steps.of("x")
    steps.failed(x, "a", "2 of 9 posts are complete")
    steps.failed(x, "b", "2 of 9 posts are complete")
    clock.now += 31 * 86400
    data = command.show_list().data
    arxiv, mine = (next(s["layout"] for s in rows if s.get(key) == name) for rows, key, name in ((data["open"], "source", "arxiv"), (data["sites"], "site", "x")))
    assert arxiv["state"] == "tested" and arxiv["check_due"] and len(arxiv["check_on"]) == 10
    assert mine == {"state": "broken", "version": x.version, "why": "2 of 9 posts are complete"}
    said = command.show_steps("x").data["layout"]
    assert said["failures_in_a_row"] == 2 and said["marks"]["timeline"]["item"] == "article" and said["find"].startswith("https://x.com/search")
    assert "layout" not in command.show_steps("medium").data


def test_marks_that_were_learned_here_are_shown_to_a_person_only(user_home):  # noqa: F811
    """They come from a page of a stranger. An agent hears that there are some, and for which pages."""
    now = steps.of("x")
    steps.learned(now, [k._replace(item="div.PLANTED") for k in now.kinds])
    said = json.dumps(fsh(user_home, "site", "steps", "x"))
    assert "PLANTED" not in said and '"learned_here": true' in said and '"marks": ["thread", "timeline"]' in said and "PLANTED" not in json.dumps(fsh(user_home, "site", "list"))
    with Terminal(user_home, "site", "steps", "x", XDG_STATE_HOME=str(user_home / ".local/state")) as t:
        t.end()
    assert "div.PLANTED" in t.text


@pytest.mark.parametrize("name,code", [("x", "SITE_OFF"), ("medium", "UNSUPPORTED"), ("nobody", "NOT_FOUND")])
def test_learning_is_refused_like_every_reading(user_home, monkeypatch, conn, name, code):  # noqa: F811
    """A site that is off stays unread; one without marks has nothing to learn."""
    from fsh.commands import agent as sessions
    monkeypatch.setattr(sessions, "_conn", lambda: conn)
    monkeypatch.setattr(loop, "chosen", lambda: loop.Agent("invented", "1", "", lambda s: pytest.fail("started"), lambda tmp: {}))
    with pytest.raises(CliError) as e:
        command.learn(name, None)
    assert e.value.code == code


def test_a_site_with_broken_steps_is_left_out_and_its_items_wait(user_home, monkeypatch, tmp_path, agent, seeded, run_id):  # noqa: F811
    """Its marks were tried today already (`tests/agent/test_improves.py` has the day before). The loop goes on with the other sites. Of the broken one no page opens, no program starts, and its items are handed out again later."""
    pages = tmp_path / "pages"
    pages.mkdir()
    (pages / "invented.md").write_text(fakesite.STEPS, encoding="utf-8")
    monkeypatch.setattr(steps, "folder", lambda: pages)
    mine, other = (sites.of_entry(sources.entries()[n]) for n in ("invented", "telegram"))
    with sites.opened() as db:
        for s in (mine, other):
            sites.turn_on(db, s)
        sites.keep_login(db, mine, sites.clock() + 86400, "")
    now = steps.of("invented")
    steps.failed(now, "a", "few")
    steps.failed(now, "b", "few")
    product = real.Reader
    monkeypatch.setattr(real, "Reader", lambda site, run, store: (product if site.name == "invented" else Reader)(site, run, store))
    monkeypatch.setattr(Reader, "refuse", {})
    seeded.execute("UPDATE contents SET process_status = 'processed'")  # no text waits for cards
    drift.tries_to_learn(seeded, "invented", run_id)
    waits = [item(seeded, run_id), item(seeded, run_id, "https://invented.localhost/bob")]
    read = item(seeded, run_id, "https://t.me/s/ana", "telegram", 0.2)
    answer = loop.go(seeded, 600, lambda: agent("fsh.call('done', result='nothing_new')"), run_id)
    assert answer["left_out"] == {"invented": "LAYOUT_CHANGED"} and [s["site"] for s in answer["sessions"]] == ["telegram"] and answer["ended"] == "EMPTY"
    rows = {r["id"]: r for r in seeded.execute("SELECT * FROM explore_queue")}
    assert [rows[n]["status"] for n in (*waits, read)] == ["pending", "pending", "done"] and rows[waits[0]]["last_error"] == "LAYOUT_CHANGED" and rows[waits[0]]["not_before"]
    with sites.opened(make=False) as db:
        assert sites.used(db, mine) == 0 and os.path.isdir(sites.browser_folder())


def test_the_commands_for_the_lists_of_youtube_are_ones_that_fsh_takes(user_home):  # noqa: F811
    """The page of steps and the guide name the same three. None of the other sites gets such a command: nobody has seen a list there that only reads."""
    docs = (steps.config.PACKAGE_ROOT / "docs" / "sessions.md").read_text(encoding="utf-8")
    said = re.findall(r"^ *fsh site allow (\w+) POST (https://\S+)$", docs, re.M)
    assert [n for n, _ in said] == ["youtube"] * 3 and all(f"fsh site allow youtube POST {a}" in steps.shipped("youtube").words for _, a in said)
    assert not any("site allow" in steps.shipped(n).words for n in ("reddit", "substack", "x", "linkedin", "facebook"))
    with sites.opened() as db:
        for name, address in said:
            sites.allow(db, sites.find(name, {}), "POST", address)
        assert sorted(r.address for r in sites.allowed_reads(db, sites.find("youtube", {}))) == sorted(a for _, a in said)
