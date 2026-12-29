"""The rules of the sites with a warning, on the real file of switches: SIT-R1 to SIT-R5 of `logic.json`. The only site that is ever turned on is the
invented one; nothing is opened."""

from __future__ import annotations

import dataclasses
import os
import signal
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import pytest
from hypothesis import strategies as st

from fsh.commands import site as command
from fsh.core import budgets, sites, sources
from fsh.core.budgets import DAY
from fsh.core.output import EXIT_CODES, CliError
from fsh.core.sites import GAP, IDLE, Refusal, Site, Step
from fsh.run import READS
from logic import limits_adapter, pages_record, saved
from logic.every import every
from tests import stores
from tests.conftest import clean_env
from tests.integration import terminal as owner
from tests.integration.test_source_rules import memory_home, two  # noqa: F401 - a fixture
from tests.net import NOON

INVENTED = sites.of_entry(sources.entries()["invented"])


@pytest.fixture
def db(clock, user_home):
    with sites.opened() as d:
        yield d


@pytest.fixture
def on(db):
    sites.turn_on(db, INVENTED)
    return db


def code(answer: Step | Refusal) -> str:
    return "ok" if isinstance(answer, Step) else answer.code


# --- SIT-R1: the switch -----------------------------------------------------------------------------------

def test_sit_r1_on_only_under_the_present_warning(db, clock):
    take = lambda s: code(sites.take_step(db, s, 7, "open", clock()))
    entry = sources.entries()["invented"]
    assert take(INVENTED) == "SITE_OFF"
    sites.turn_on(db, INVENTED)
    assert take(INVENTED) == "ok"
    changes = {"steps": 59, "quote": entry.quote + ".", "terms": "https://invented.localhost/terms", "read_on": "2026-12-27", "says": "x", "account": "", "login": "none", "hosts": ("invented.localhost", "b.localhost"), "name": "invented2"}
    shown = {f.name for f in dataclasses.fields(sources.Entry)} - {"own", "also", "per_host", "fast", "find", "open", "controls", "reads", "session", "never"}
    assert set(changes) == shown
    for field, value in changes.items():
        other = sites.of_entry(dataclasses.replace(entry, **{field: value}))
        assert other.warning != INVENTED.warning and take(other) == "SITE_OFF", field
        if field != "name":
            assert sites.state(sites._row(db, "invented"), other) == ("off", "its warning has changed since you turned it on")
    sites.turn_off(db, INVENTED)
    assert take(INVENTED) == "SITE_OFF" and take(sites.of_user("added.example")) == "SITE_OFF"


def terminal(*argv: str, home: Path, **how) -> tuple[int, str]:
    """`fsh site …` as the user calls it, see `terminal.run`."""
    return owner.run(home, "site", *argv, **{"FSH_HOME": "", **how})


data_of = owner.answer


def state_of(name: str, home: Path) -> str:
    _, text = terminal("list", home=home, stdin=False, stdout=False)
    return next(s["state"] for s in data_of(text)["data"]["sites"] if s["site"] == name)


def test_sit_r1_a_name_typed_in_a_terminal_and_nothing_else(user_home):
    refused = [
        dict(types="invented\n", stdin=False), dict(types="invented\n", stdout=False), dict(types="invented\n", stdin=False, stdout=False), dict(types="yes\n"), dict(types="y\n"), dict(types="\n"), dict(types="Invented\n"),
        dict(types="invented x\n"), dict(types="\x04"), dict(types="\x03"),
    ]
    for how in refused:
        got, text = terminal("on", "invented", home=user_home, FSH_YES="1", FSH_SITE="invented", **how)
        assert (got, data_of(text)["error"]["code"]) == (2, "USAGE"), how
    for option in ("--yes", "-y", "--force", "--name=invented"):
        assert terminal("on", "invented", option, home=user_home, types="invented\n")[0] == 2
    assert state_of("invented", user_home) == "off" and not (user_home / ".local").exists()  # nothing was even written
    got, text = terminal("on", "invented", home=user_home, types="invented\nno\n")  # no browser is loaded
    assert got == 0 and data_of(text)["data"] == {"site": "invented", "state": "on"} and INVENTED.warning in text
    assert state_of("invented", user_home) == "on" and state_of("x", user_home) == "off"
    for cmd, *more in (("import", "invented"), ("logout", "invented"), ("logout", "--all"), ("resume", "invented"), ("allow", "invented", "POST", "https://invented.localhost/list", "op=ListQuery"), ("add", "added.example")):
        got, text = terminal(cmd, *more, home=user_home, types="invented\nall\nadded.example\n", stdin=False)
        assert got == 2 and data_of(text)["error"]["code"] == "USAGE", cmd
    got, text = terminal("off", "invented", home=user_home, stdin=False, stdout=False)  # anybody may
    assert got == 0 and state_of("invented", user_home) == "off"


def test_the_helper_process_never_answers_for_a_site_or_a_reader():
    assert not any(words[0] in ("site", "read") for words in READS)


# --- histories of steps, on the real file -----------------------------------------------------------------

TIMES = st.sampled_from([0, 1, GAP - 1, GAP, GAP + 1, IDLE - 1, IDLE, IDLE + 1, DAY // 2, DAY - 1, DAY, DAY + 1]) | st.integers(0, 2 * DAY)
STEP = st.tuples(st.just("step"), st.integers(0, 4), st.integers(1, 3))
EVENTS = st.lists(st.one_of(STEP, STEP, STEP, st.tuples(st.just("pass"), TIMES, st.just(0)), st.tuples(st.just("pass"), st.just(GAP), st.just(0)), st.tuples(st.just("back"), TIMES, st.just(0)),
                            st.tuples(st.just("close"), st.integers(0, 4), st.integers(1, 3))), max_size=16)
count = 0


def play(db, events, limit: int) -> list[tuple]:
    """(real time, what, site, run) of every step that was allowed and every page that was given back; real time is a watch nobody can set."""
    global count
    count += 1
    group, real, clock, out = [Site(f"s{count}-{i}", ("invented.localhost",), limit, own=False) for i in range(5)], 0, NOON, []
    db.execute("DELETE FROM page")
    for what, a, b in events:
        if what == "pass":
            real, clock = real + a, clock + a / 1000
        elif what == "back":
            clock -= a / 1000
        elif what == "close":
            if sites.close_page(db, group[a], b):
                out.append((real, "close", a, b))
        elif isinstance(sites.take_step(db, group[a], b, "scroll", clock), Step):
            out.append((real, "step", a, b))
    return out


@pytest.fixture
def fast_db(memory_home, monkeypatch):  # noqa: F811
    monkeypatch.setenv("HOME", str(memory_home))
    with sites.opened() as d:
        yield d


CASES = st.tuples(EVENTS, st.integers(1, 4))


def test_sit_r2_any_history_of_steps(fast_db):
    @every(CASES, at_once=1)
    def check(events, limit):
        out = play(fast_db, events, limit)
        for s in range(5):
            steps = [t for t, what, site, _ in out if what == "step" and site == s]
            assert all(b - a >= DAY for a, b in zip(steps, steps[limit:])), (events, limit, steps)
    check()


def test_sit_r3_any_history_of_steps(fast_db):
    @every(CASES, at_once=1)
    def check(events, limit):
        out = play(fast_db, events, limit)
        for s in range(5):
            steps = [t for t, what, site, _ in out if what == "step" and site == s]
            assert all(b - a >= GAP for a, b in zip(steps, steps[1:])), (events, limit, steps)
    check()


def test_sit_r4_any_history_of_runs(fast_db):
    @every(CASES, at_once=1)
    def check(events, limit):
        pages: dict[int, tuple[int, int]] = {}  # site -> run, time of its last step
        for t, what, site, run in play(fast_db, events, limit):
            open_ = {s: r for s, (r, last) in pages.items() if t - last < IDLE}
            if what == "close":
                pages.pop(site, None)
                continue
            assert open_.get(site, run) == run, (events, limit)
            pages[site] = (run, t)
            assert len({*open_, site}) <= sites.PAGES, (events, limit)
    check()


# --- SIT-R2 and SIT-R3: the borders -----------------------------------------------------------------------

@pytest.mark.parametrize(("name", "limit"), [("invented", 60), ("linkedin", 20)])
def test_sit_r2_the_borders(db, clock, name, limit):
    site = sites.of_entry(sources.entries()[name])._replace(own=False)  # as if it were on; nothing is opened
    take = lambda: sites.take_step(db, site, 7, "scroll", clock())
    first = clock.now
    for n in range(1, limit + 1):
        assert take() == Step(n, limit)
        clock.now += 5
    refused = take()
    assert (refused.code, EXIT_CODES[refused.code]) == ("LIMIT_REACHED", 4) and refused.error().retry_after_sec == 86400 - 5 * limit
    clock.now = first + 86400 - 60  # 23 h 59 min after the first
    assert take().code == "LIMIT_REACHED"
    clock.now = first + 86400 - 0.001
    assert take().code == "LIMIT_REACHED"
    clock.now = first + 86400
    assert take() == Step(limit, limit)
    assert take().code == "LIMIT_REACHED"


def test_sit_r2_a_clock_that_is_wrong(db, clock):
    site = Site("s", ("invented.localhost",), 2, own=False)
    take = lambda: code(sites.take_step(db, site, 7, "scroll", clock()))
    assert take() == "ok"
    clock.now += 5
    assert take() == "ok"
    clock.now -= 40 * 86400  # set back: nothing is free, and it is not longer than 24 hours from now
    assert take() == "LIMIT_REACHED"
    clock.now += 86399
    assert take() == "LIMIT_REACHED"
    clock.now += 1
    assert take() == "ok"
    clock.now += 400 * 86400  # set far ahead, used, and corrected: free again after 24 hours, and it says so
    assert take() == "ok"
    clock.now += 5
    assert take() == "ok"
    clock.now -= 400 * 86400
    refused = sites.take_step(db, site, 7, "scroll", clock())
    assert (refused.code, refused.wait_ms) == ("LIMIT_REACHED", DAY)
    clock.now += 86400
    assert take() == "ok"


def test_sit_r2_never_above_200(db, clock):
    site = Site("s", ("invented.localhost",), 100_000, own=False)
    for n in range(200):
        assert isinstance(sites.take_step(db, site, 7, "scroll", clock()), Step)
        clock.now += 5
    assert sites.take_step(db, site, 7, "scroll", clock()).code == "LIMIT_REACHED"


def test_sit_r2_two_processes_at_once(user_home):
    for a, b in two("steps", 1, 7, rounds=6, home=user_home):
        assert len(a) + len(b) == 7


def test_sit_r2_a_killed_step_is_counted(user_home):
    code_ = ("import os, signal, time\nfrom fsh.core import sites\ns = sites.Site('s', ('invented.localhost',), 60, own=False)\nwith sites.opened() as db:\n    for n in range(48):\n"
             "        assert sites.take_step(db, s, 7, 'open', 1e9 + 5 * n).number == n + 1\n    os.kill(os.getpid(), signal.SIGKILL)  # before its request is sent\n")
    p = subprocess.run([sys.executable, "-c", code_], env=clean_env(HOME=str(user_home), PYTHONPATH=f"{clean_env()['PYTHONPATH']}:{Path(__file__).resolve().parents[2]}"), capture_output=True, text=True)
    assert p.returncode == -signal.SIGKILL, p.stderr
    with sites.opened() as db:
        assert sites.take_step(db, Site("s", ("invented.localhost",), 60, own=False), 7, "open", 1e9 + 5 * 48).number == 49


def test_sit_r3_the_border(on, clock):
    assert isinstance(sites.take_step(on, INVENTED, 7, "open", clock()), Step)
    clock.now += 4.999
    assert sites.take_step(on, INVENTED, 7, "scroll", clock()) == Refusal(sites.WAIT, "invented: 5 seconds from step to step", "", 1)
    clock.now += 0.001
    assert isinstance(sites.take_step(on, INVENTED, 7, "scroll", clock()), Step)
    clock.now -= 3600  # a clock set back shortens no wait and makes none longer
    assert sites.take_step(on, INVENTED, 7, "scroll", clock()).wait_ms == GAP
    assert sites.step(on, INVENTED, 7, "scroll").number == 3 and clock.waits == [5.0]  # the command waits


def test_sit_r3_two_processes_at_once(user_home):
    rounds = two("steps", 60, 200, rounds=3, home=user_home)
    with sites.opened() as db:
        for r, (a, b) in enumerate(rounds):
            said = [row[0] for row in db.execute("SELECT said FROM step WHERE site = ? ORDER BY said", (f"round{r}",))]
            assert len(a) == len(b) == 5 and len(said) == 10 and all(y - x >= 60 for x, y in zip(said, said[1:])), said


def test_saved_steps_answers():
    with limits_adapter.steps() as real:
        for case, expected in saved.answers("steps"):
            assert (got := real(case)) == expected, f"{case}, expected {expected}, got {got}. {saved.ADVICE}"


# --- SIT-R4: pages ----------------------------------------------------------------------------------------

def test_sit_r4_the_borders(db, clock):
    group = [Site(f"s{i}", ("invented.localhost",), 60, own=False) for i in range(5)]
    take = lambda site, run: sites.take_step(db, group[site], run, "open", clock())
    assert isinstance(take(0, 7), Step)
    clock.now += 599  # 9 min 59 s
    refused = take(0, 8)
    assert (refused.code, refused.wait_ms, EXIT_CODES[refused.code]) == ("SITE_BUSY", 1000, 4) and "run 7" in refused.why
    clock.now += 1
    assert isinstance(take(0, 8), Step)
    assert take(0, 7).code == "SITE_BUSY"  # it belongs to run 8 now
    assert not sites.close_page(db, group[0], 7) and sites.close_page(db, group[0], 8)
    clock.now += 5
    assert isinstance(take(0, 7), Step)
    assert isinstance(take(1, 7), Step) and isinstance(take(2, 9), Step)  # the third page
    fourth = take(3, 7)
    assert fourth.code == "SITE_BUSY" and "3 pages" in fourth.why
    clock.now -= 3600  # a clock set back gives a page to nobody else
    assert take(0, 8).code == "SITE_BUSY" and take(3, 7).code == "SITE_BUSY"
    clock.now += 3600
    sites.stop(db, group[1], "a check")
    assert isinstance(take(3, 7), Step)  # a stopped site holds no page
    assert take(4, 7).code == "SITE_BUSY"


def test_saved_pages_runs():
    expected, got = saved.runs("pages"), pages_record.record()
    assert sorted(got) == sorted(expected), saved.ADVICE
    for name, events in got.items():
        wrong = saved.difference(expected[name], events)
        assert not wrong, f"the run {name}, {wrong}. {saved.ADVICE}"


# --- SIT-R5: stops ----------------------------------------------------------------------------------------

STATES = ("off", "on", "stopped", "login over", "off and stopped")
AFTER = {  # state, event -> what a step then gets; the site is the invented one, and every event comes from somebody who may do it
    ("off", "nothing"): "SITE_OFF", ("off", "on"): "ok", ("off", "off"): "SITE_OFF", ("off", "stop"): "SITE_OFF", ("off", "resume"): "USAGE", ("off", "a day"): "SITE_OFF",
    ("on", "nothing"): "ok", ("on", "on"): "ok", ("on", "off"): "SITE_OFF", ("on", "stop"): "SITE_STOPPED", ("on", "resume"): "USAGE", ("on", "a day"): "ok",
    ("stopped", "nothing"): "SITE_STOPPED", ("stopped", "on"): "SITE_STOPPED", ("stopped", "off"): "SITE_OFF", ("stopped", "stop"): "SITE_STOPPED", ("stopped", "resume"): "ok", ("stopped", "a day"): "SITE_STOPPED",
    ("login over", "nothing"): "LOGIN_EXPIRED", ("login over", "on"): "LOGIN_EXPIRED", ("login over", "off"): "SITE_OFF", ("login over", "stop"): "SITE_STOPPED", ("login over", "resume"): "USAGE", ("login over", "a day"): "LOGIN_EXPIRED",
    ("off and stopped", "nothing"): "SITE_OFF", ("off and stopped", "on"): "SITE_STOPPED", ("off and stopped", "off"): "SITE_OFF", ("off and stopped", "stop"): "SITE_OFF", ("off and stopped", "resume"): "SITE_OFF",
    ("off and stopped", "a day"): "SITE_OFF",
}


def test_sit_r5_every_state_and_every_event(db, clock):
    events = {"nothing": lambda: None, "on": lambda: sites.turn_on(db, INVENTED), "off": lambda: sites.turn_off(db, INVENTED), "stop": lambda: sites.stop(db, INVENTED, "verify you are human"),
              "resume": lambda: sites.resume(db, INVENTED), "a day": lambda: setattr(clock, "now", clock.now + 86400)}
    assert {s for s, _ in AFTER} == set(STATES) and len(AFTER) == len(STATES) * len(events)
    for (state, event), expected in AFTER.items():
        for table in ("site", "step", "page", "login"):
            db.execute(f"DELETE FROM {table}")
        if "off" not in state:
            sites.turn_on(db, INVENTED)
        if "stopped" in state:
            sites.stop(db, INVENTED, "a check")
        if state == "login over":
            sites.keep_login(db, INVENTED, clock(), "")
        got = None
        try:
            events[event]()
        except CliError as e:
            got = e.code
        if got is None:
            got = code(sites.take_step(db, INVENTED, 7, "open", clock()))
        assert got == expected, (state, event)
        if event == "resume" and got == "USAGE":  # refused: nothing has changed
            assert sites.state(sites._row(db, "invented"), INVENTED)[0] == ("off" if state == "off" else "on")


def test_sit_r5_only_the_user_resumes(user_home, on):
    sites.stop(on, INVENTED, "a captcha")
    sites.stop(on, INVENTED, "a second reason")  # also twice
    assert sites.state(sites._row(on, "invented"), INVENTED) == ("stopped", "a captcha")
    for how in (dict(stdin=False), dict(stdout=False), dict(types="yes\n")):
        assert terminal("resume", "invented", home=user_home, **{"types": "invented\n", **how})[0] == 2
        assert state_of("invented", user_home) == "stopped"
    got, text = terminal("on", "invented", home=user_home, types="invented\nno\n")  # no browser is loaded  # turning it on again ends no stop
    assert data_of(text)["data"]["state"] == "stopped"
    got, text = terminal("resume", "invented", home=user_home, types="invented\n")
    assert got == 0 and "a captcha" in text and data_of(text)["data"]["state"] == "on"
    got, text = terminal("resume", "invented", home=user_home, types="invented\n")
    assert got == 2 and "not stopped" in text


def test_sit_r5_a_stop_while_a_step_is_taken(on, clock):
    """A stop from another process: from then on no step, whoever had the page."""
    assert isinstance(sites.take_step(on, INVENTED, 7, "open", clock()), Step)
    with sites.opened() as other:
        sites.stop(other, INVENTED, "429")
    clock.now += 5
    refused = sites.take_step(on, INVENTED, 7, "scroll", clock())
    assert (refused.code, EXIT_CODES[refused.code]) == ("SITE_STOPPED", 3) and "429" in refused.why


def test_the_order_of_the_refusals(on, clock):
    """Off, stopped, the login, the limit, busy, and only then the five seconds."""
    small = INVENTED._replace(steps=1)  # the same warning
    take = lambda run=8: code(sites.take_step(on, small, run, "open", clock()))
    assert take(7) == "ok"
    sites.keep_login(on, small, clock() - 1, "")
    sites.stop(on, small, "x")
    sites.turn_off(on, small)
    on.execute("INSERT INTO page VALUES ('invented', 7, ?, ?)", (budgets.ms(clock()),) * 2)
    assert take() == "SITE_OFF"
    sites.turn_on(on, small)
    assert take() == "SITE_STOPPED"
    sites.resume(on, small)
    assert take() == "LOGIN_EXPIRED"
    sites.keep_login(on, small, clock() + 1, "")
    assert take() == "LIMIT_REACHED"
    small = INVENTED
    assert take() == "SITE_BUSY" and take(7) == sites.WAIT
    assert on.execute("SELECT count(*) FROM step").fetchone()[0] == 1  # a refusal costs no step


# --- SES-R5: an ended login -------------------------------------------------------------------------------

def test_ses_r5_the_borders(on, clock):
    """It ends 12:00:00: a step at 11:59:59, none at 12:00:01, and none when the site has ended it before."""
    take = lambda: sites.take_step(on, INVENTED, 7, "open", clock())
    sites.keep_login(on, INVENTED, clock.now + 60, "")
    clock.now += 59
    assert isinstance(take(), Step)
    clock.now += 1
    for _ in range(2):
        refused = take()
        assert (refused.code, EXIT_CODES[refused.code]) == ("LOGIN_EXPIRED", 3) and "fsh site import invented cookies.txt" in refused.hint
        clock.now += 5
    sites.keep_login(on, INVENTED, clock.now + 86400, "")
    assert isinstance(take(), Step)
    clock.now += 5
    sites.end_login(on, INVENTED)
    assert take().code == "LOGIN_EXPIRED"
    sites.move_login(on, INVENTED, clock.now + 10 * 86400)  # another end of its cookies does not bring it back
    assert take().code == "LOGIN_EXPIRED"
    with pytest.raises(CliError, match="is not stopped"):
        sites.resume(on, INVENTED)
    sites.stop(on, INVENTED, "a captcha")
    clock.now += 5
    sites.keep_login(on, INVENTED, clock.now + 86400, "")  # a new login lifts this stop and no other one
    assert take().code == "SITE_STOPPED"
    sites.resume(on, INVENTED)
    assert isinstance(take(), Step)


LIVES = st.tuples(st.lists(st.one_of(st.tuples(st.just("pass"), st.sampled_from([5.0, 5.001, 59.999, 60.0, 3600.0, 86400.0])), st.tuples(st.just("import"), st.sampled_from([0.0, 0.001, 5.0, 60.0, 86400.0, 2e6])), st.tuples(st.just("end"), st.just(0.0)),
                                     st.tuples(st.just("move"), st.sampled_from([0.0, 5.0, 86400.0])), st.tuples(st.just("off and on"), st.just(0.0))), max_size=14))


def test_ses_r5_any_history_of_a_login(fast_db):
    count = [0]

    @every(LIVES, at_once=1)
    def check(events):
        count[0] += 1
        site, now, until, ended = Site(f"l{count[0]}", ("invented.localhost",), 200, own=False), NOON, None, False
        fast_db.execute("DELETE FROM page")
        for what, number in events:
            if what == "pass":
                now += number
            elif what == "import":
                until, ended = now + number, False
                sites.keep_login(fast_db, site, until, "")
            elif what == "end":
                until, ended = until or 0, True
                sites.end_login(fast_db, site)
            elif what == "move" and until is not None:
                until = until if ended else now + number
                sites.move_login(fast_db, site, now + number)
            else:
                sites.turn_off(fast_db, site)
                sites.turn_on(fast_db, site)
            got = code(sites.take_step(fast_db, site, 7, "open", now))
            dead = until is not None and (ended or budgets.ms(now) >= budgets.ms(until))
            assert (got == "LOGIN_EXPIRED") == dead, f"SES-R5: {events}, at {what} {number}: expected {'a refusal' if dead else 'none'}, got {got}"
            now += 5
    check()


# --- the file ---------------------------------------------------------------------------------------------

def test_the_file_is_private_and_made_so_at_once(user_home, clock):
    old = os.umask(0)
    try:
        with sites.opened() as db:
            sites.turn_on(db, INVENTED)
    finally:
        os.umask(old)
    path = sites.sites_file()
    assert path == user_home / ".local/state/fsh/browser/sites.db"
    assert path.stat().st_mode & 0o777 == 0o600 and path.parent.stat().st_mode & 0o777 == 0o700


def test_a_listing_writes_nothing_and_shows_every_site_as_off(user_home):
    got, text = terminal("list", home=user_home, stdin=False, stdout=False)
    listed = data_of(text)["data"]["sites"]
    assert {s["site"]: s["steps_limit"] for s in listed} == {"x": 60, "reddit": 60, "youtube": 60, "linkedin": 20, "facebook": 20, "instagram": 20, "threads": 20, "discord": 20, "telegram": 60, "substack": 60, "tradingview": 60,
                                                             "seekingalpha": 20, "tiktok": 60, "medium": 60, "stocktwits": 60, "ssrn": 60, "sec": 60, "invented": 60}
    assert {s["state"] for s in listed} == {"off"} and [p for p in user_home.iterdir() if not (stores.POSTGRES and p.name == ".lazyquant")] == []  # there `stores.py` marks the place of the store


@pytest.mark.parametrize("damage", ["garbage", "link", "open to others", "folder", "folder open to others"])
def test_a_damaged_file_means_off(user_home, clock, damage):
    with sites.opened() as db:
        sites.turn_on(db, INVENTED)
    path = sites.sites_file()
    if damage == "garbage":
        path.write_bytes(b"no database" * 999)
    elif damage == "open to others":
        path.chmod(0o666)
    elif damage == "folder open to others":
        path.parent.chmod(0o755)
    else:
        path.rename(path.parent / "elsewhere")
        path.symlink_to(path.parent / "elsewhere") if damage == "link" else path.mkdir()
    with pytest.raises(CliError) as e, sites.opened() as db:
        sites.take_step(db, INVENTED, 7, "open", clock())
    assert e.value.code in ("CONFLICT", "UNSUPPORTED")
    if damage != "folder open to others":
        shown = command.show_list()
        assert {s["state"] for s in shown.data["sites"]} == {"off"} and "counts as off" in shown.warnings[0]


def test_the_folder_stays_outside_the_home_folder_and_git(user_home, monkeypatch):
    monkeypatch.setenv("FSH_HOME", str(user_home / ".local/state/fsh"))
    with pytest.raises(CliError, match="not apart from"), sites.opened():
        pass
    monkeypatch.delenv("FSH_HOME")
    (user_home / ".git").mkdir()
    with pytest.raises(CliError, match="git checkout"), sites.opened():
        pass


# --- what the user adds and allows ------------------------------------------------------------------------

def test_an_added_site(db, clock):
    site = sites.add(db, "https://www.Bücher.example/some/page?x=1")
    assert site.name == "xn--bcher-kva.example" and site.steps == 20 and "Nobody has read its terms" in site.warning
    assert code(sites.take_step(db, site, 7, "open", clock())) == "SITE_OFF"
    with pytest.raises(CliError, match="a site with a warning"):
        sources.place(sources.address("https://shop.xn--bcher-kva.example/"))
    sites.turn_on(db, sites.find(site.name, sites.added_hosts()))
    assert code(sites.take_step(db, site, 7, "open", clock())) == "ok"
    for address, why in {"x.com": "belongs to `x`", "https://mobile.twitter.com/a": "belongs to `x`", "arxiv.org": "belongs to `arxiv`", "co.uk": "strangers", "github.io": "strangers", "com": "no full host name", "foo.ck": "strangers",
                         "10.0.0.5": "public", "127.0.0.1": "public", "8.8.8.8": "by its name", "localhost": "no full host name", "xn--bcher-kva.example": "added", "a.xn--bcher-kva.example": "added", "https://u:p@site.example": "user name",
                         "https://ggpht.com": "belongs to `youtube`", "googleusercontent.com": "strangers|listed already"}.items():
        with pytest.raises(CliError, match=why):
            sites.add(db, address)
    assert sites.add(db, "www.ck").name == "www.ck"  # the one name under `ck` that is a site


def test_an_allowed_list(db):
    """`fsh site allow`: a POST with its operation, never one with a word of `NEVER_LISTS`."""
    site = Site("site.example", ("site.example",), 20)
    allow = lambda address, operation="op=HomeQuery", method="POST": sites.allow(db, site, method, address, operation)
    assert allow("https://api.site.example/v1/list?a=b#c") == ("POST", "https://api.site.example/v1/list", "op", "HomeQuery")
    assert allow("https://site.example/graphql", "") == ("POST", "https://site.example/graphql", "", "")
    assert len(sites.allowed_reads(db, site)) == 2 and sites.allowed_reads(db, INVENTED) == []
    for path in ("post", "Create", "x/unlike", "follow", "VOTE", "send?x", "delete", "%64elete", "%2564elete", "ｄelete", "messages/%73end", "post/7"):
        with pytest.raises(CliError, match="never allowed"):
            allow(f"https://site.example/{path}")
    with pytest.raises(CliError, match="never allowed"):
        allow("https://post.site.example/x")
    for address in ("https://other.example/list", "http://site.example/list", "https://notsite.example/list"):
        with pytest.raises(CliError, match="only an https address"):
            allow(address)
    for operation in ("op=FollowMutation", "op=CreatePost", "op=unlikeItem", "op=VoteUp"):
        with pytest.raises(CliError, match="never allowed"):
            allow("https://site.example/graphql", operation)
    for operation in ("HomeQuery", "op=", "=x", "op=a b", "op=[A-Z]*", "o p=x", "op=" + "x" * 121):
        with pytest.raises(CliError, match="is written as"):
            allow("https://site.example/graphql", operation)
    for method in ("GET", "PUT", "post"):
        with pytest.raises(CliError, match="only POST"):
            allow("https://site.example/graphql", method=method)


def test_stopped_requests_are_shown_to_the_user_and_go_when_they_are_allowed(db, user_home):
    site = sites.add(db, "https://added.example")
    for n in [*range(60), 59]:
        sites.note_stopped(db, site, "POST", f"https://added.example/l{n}?secret=PLANTED", "op=HomeQuery", "not on the list")
    kept = sites.stopped_requests(db, site)
    assert len(kept) == sites.SHOWN and kept[0]["times"] == 2 and "PLANTED" not in str(kept)
    assert command.show_steps(site.name).data["stopped"] == sites.SHOWN  # an agent gets their number: the page has chosen the addresses
    shown = data_of(terminal("steps", site.name, home=user_home)[1])["data"]["stopped"]
    assert shown[0] == {"method": "POST", "address": "https://added.example/l59", "operation": "op=HomeQuery", "why": "not on the list", "times": 2}
    got, text = terminal("allow", site.name, shown[0]["method"], shown[0]["address"], shown[0]["operation"], home=user_home, types="added.example\n")
    assert got == 0, text
    after = data_of(terminal("steps", site.name, home=user_home)[1])["data"]
    assert len(after["stopped"]) == sites.SHOWN - 1 and after["allowed"] == [{"method": "POST", "address": "https://added.example/l59", "operation": "op=HomeQuery"}]


# --- logout -----------------------------------------------------------------------------------------------

def test_logout_deletes_the_folder_of_one_site(on, user_home):
    folder = sites.private_folder(sites.browser_folder() / "sites")
    for name in ("invented", "x"):
        (folder / name).mkdir(mode=0o700)
        (folder / name / "cookies.sqlite").write_text("x")
    sites.keep_login(on, INVENTED, 9e9, "me")
    got, text = terminal("logout", "invented", home=user_home, types="no\n")
    assert got == 2 and (folder / "invented").exists()
    got, text = terminal("logout", "invented", home=user_home, types="invented\n")
    assert got == 0 and data_of(text)["data"] == {"site": "invented", "deleted": True} and "was not told" in data_of(text)["warnings"][0]
    assert not (folder / "invented").exists() and (folder / "x" / "cookies.sqlite").exists()
    assert sites.login(on, INVENTED) is None and sites.state(sites._row(on, "invented"), INVENTED) == ("on", "")
    assert data_of(terminal("logout", home=user_home)[1])["error"]["code"] == "USAGE"


def test_logout_all_keeps_the_switches_and_the_counts(on, user_home):
    profile = sites.browser_folder()
    for old in ("Default", "sites/x", "sites/invented"):
        (profile / old).mkdir(parents=True)
        (profile / old / "Cookies").write_text("x")
    (profile / "SingletonLock").symlink_to("nowhere")  # the Chrome of the earlier version
    (user_home / "mine").write_text("stays")
    (profile / "link").symlink_to(user_home)
    sites.keep_login(on, INVENTED, 9e9, "me")
    got, text = terminal("logout", "--all", home=user_home, types="all\n")
    assert got == 0, text
    assert sorted(p.name for p in profile.iterdir() if not p.name.startswith("sites.db-")) == ["sites.db"] and (user_home / "mine").exists()
    assert sites.state(sites._row(on, "invented"), INVENTED) == ("on", "") and sites.login(on, INVENTED) is None


def test_steps_and_warnings_for_everybody(on):
    assert command.show_steps("invented").data["state"] == "on" and command.show_steps("x").data["steps_limit"] == 60
    for name, quote in {"x": "crawling or scraping the Services", "medium": "terms could not be read", "tiktok": "shuts out AI agents", "invented": "exists only in the tests"}.items():
        text = command.show_warning(name).data["warning"]
        assert quote in text and "2026-12-2" in text and "own account" in text and "provider of its model" in text and "a program drives it" in text
    assert "needs no switch" in command.show_warning("arxiv").data["warning"]
    with pytest.raises(CliError, match="no site is called"):
        command.show_steps("nothing")


def test_sqlite_is_not_asked_through_a_link(user_home):
    folder = user_home / "f"
    folder.mkdir()
    sqlite3.connect(folder / "real.db").close()
    (folder / "real.db").chmod(0o600)
    (folder / "link.db").symlink_to(folder / "real.db")
    with pytest.raises(CliError, match="symbolic link"):
        budgets.open_file(folder / "link.db", "", make=True)
