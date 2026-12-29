"""The sessions from end to end, with an invented program and an invented reader: what the caller gets (C12), the queue, and the loop."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest

from fsh.agent import launch, loop
from fsh.browser import reader as real
from fsh.core import content, persons, queue, runs, sites, sources
from fsh.core.output import CliError
from tests.agent.conftest import RELAY
from tests.agent.programs import program
from tests.agent.test_cards import decision, record

SECRET = "PLANTED words of a page"


class Reader:
    """An invented site: page 1 leads to page 2. `says` maps an address to what opening it answers."""

    TOOLS = real.Reader.TOOLS
    says: dict[str, str] = {}
    opened: list[str] = []
    refuse: dict[str, str] = {}  # site -> code

    def __init__(self, site, run, store) -> None:
        if code := self.refuse.get(site.name):
            raise CliError(code, f"{site.name}: {code}")
        self.site, self.store = site, store
        self._browser = SimpleNamespace(within=lambda s: nullcontext())
        self.items, self.result, self.next, self.stopped, self.closed = 0, None, [], None, False

    def call(self, name, args):
        if name == "open":
            type(self).opened.append(args["address"])
            said = self.says.get(args["address"], SECRET)
            if said.startswith("REFUSED SITE"):
                self.stopped = said.split()[1].rstrip(":")
            return said
        if name == "read":
            self.items += sum(bool(self.store(record(f"web:{i:016x}", (f"{SECRET} {i}. so what I do is, once it's up like 3, 4 days after the breakout I sell a third, a quarter maybe,",)))) for i in args["ids"])
            return "stored"
        if name == "done":
            self.result, self.next = args["result"], [f"https://invented.localhost/{SECRET.split()[0]}/{n}" for n in args.get("next", [])]
        return SECRET

    def report(self):
        return {"items": self.items, "result": self.result, "next": self.next, "stopped": self.stopped, "blocked": 2}

    def close(self):
        self.closed = True


READS = "page = fsh.call('look'); fsh.call('read', ids=[1, 2]); print(page); print(page, file=sys.stderr); fsh.call('done', result='found', next=[7, 8])"
CARDS = f"while 'no more' not in fsh.call('text'): pass\nfsh.call('hand_in', cards=[json.loads({json.dumps(json.dumps(decision()))})])\nfsh.call('done', language='en', result='cards')"
BOTH = f"if 'look' in fsh.tools:\n    {READS}\nelse:\n    " + CARDS.replace("\n", "\n    ")


@pytest.fixture
def site(user_home, monkeypatch):
    monkeypatch.setattr(real, "Reader", Reader)
    monkeypatch.setattr(Reader, "opened", [])
    monkeypatch.setattr(Reader, "says", {})
    monkeypatch.setattr(Reader, "refuse", {})
    entry = sites.of_entry(sources.entries()["invented"])
    with sites.opened() as db:
        sites.turn_on(db, entry)
    return entry


@pytest.fixture
def agent(tmp_path):
    def make(body: str = BOTH) -> loop.Agent:
        path = program(tmp_path, body)
        return loop.Agent("invented", "1.0", "m-1", lambda s: [str(path), "--mcp", json.dumps([*RELAY, s.socket]), s.prompt], lambda tmp: launch.environment(os.environ, tmp))
    return make


def item(conn, run_id, target="https://invented.localhost/ana", platform="invented", priority=0.9, **more) -> int:
    return queue.add(conn, {"target": target, "target_kind": "url", "platform": platform, "origin": "user", "priority": priority, **more}, run_id)["id"]


def test_agt_r3_the_caller_gets_numbers_ids_and_codes(site, agent, seeded, run_id, capfd):
    answer, new = loop.read(seeded, site, "new posts about rates", agent(), run_id)
    assert answer == {"session": 1, "site": "invented", "items": 2, "result": "found", "next": answer["next"], "stopped": None, "calls": 3, "blocked": 2} and len(new) == len(answer["next"]) == 2
    out = capfd.readouterr()
    assert "PLANTED" not in json.dumps(answer) + out.out + out.err, "AGT-R3: a word of the page reached the caller"
    rows = [dict(r) for r in seeded.execute("SELECT target, platform, origin_ref, reason, status FROM explore_queue WHERE id IN (?, ?)", answer["next"])]
    assert all(r["target"].startswith("https://invented.localhost/PLANTED/") and r["platform"] == "invented" and r["origin_ref"] == "session:1" and r["status"] == "pending" for r in rows)
    row = dict(seeded.execute("SELECT * FROM agent_sessions").fetchone())
    assert (row["kind"], row["site"], row["task"], row["program"], row["program_version"], row["model"], row["result"], row["items"], row["calls"], row["refused"], row["blocked"], row["run_id"]) == \
        ("read", "invented", "new posts about rates", "invented", "1.0", "m-1", "found", 2, 3, 0, 2, run_id) and row["finished_at"] >= row["started_at"]
    assert {r[0] for r in seeded.execute("SELECT session FROM browser_texts")} == {1}


def test_a_card_session_stores_cards_of_its_text(site, agent, seeded, run_id):
    from fsh.core import content
    content.add_read(seeded, record(), run_id)
    answer = loop.cards(seeded, "web:0123456789abcdef", agent(), run_id)
    assert answer == {"session": 1, "site": None, "content": "web:0123456789abcdef", "items": 1, "result": "cards", "next": [], "stopped": None, "calls": 4, "blocked": 0}
    assert tuple(seeded.execute("SELECT process_status, cards_count FROM contents WHERE id = 'web:0123456789abcdef'").fetchone()) == ("processed", 1)


@pytest.mark.parametrize(("body", "stopped", "status"), [
    ("sys.exit(0)", "AGENT_ENDED", "pending"), ("while True: fsh.call('look')", "CALLS_USED", "pending"), ("fsh.call('done', result='not_readable')", None, "failed"), ("fsh.call('done', result='nothing_new')", None, "done")])
def test_the_end_of_an_item(site, agent, seeded, run_id, body, stopped, status):
    n = item(seeded, run_id)
    answer, _ = loop.read_item(seeded, loop.take(seeded, n, run_id), agent(body), run_id)
    row = seeded.execute("SELECT * FROM explore_queue WHERE id = ?", (n,)).fetchone()
    assert (answer["stopped"], row["status"]) == (stopped, status) and (status != "pending" or row["not_before"]), "an item that was begun and not finished goes back, and not at once"
    assert Reader.opened == ["https://invented.localhost/ana"] and seeded.execute("SELECT task FROM agent_sessions").fetchone()[0] == f"queue item {n}"


def test_an_address_stands_in_no_list_of_processes(site, agent, seeded, run_id, tmp_path):
    n = item(seeded, run_id, "https://invented.localhost/secret-address")
    loop.read_item(seeded, loop.take(seeded, n, run_id), agent(f"open({str(tmp_path / 'argv')!r}, 'w').write(' '.join(sys.argv))\nfsh.call('done', result='found')"), run_id)
    said = (tmp_path / "argv").read_text()
    assert "secret-address" not in said and "begin with `look`" in said


def test_two_runs_do_not_get_the_same_item(site, seeded, run_id):
    n, other = item(seeded, run_id), runs.start_run(seeded, "test")
    loop.take(seeded, n, run_id)
    assert loop.take(seeded, n, run_id)["id"] == n
    with pytest.raises(CliError) as e:
        loop.take(seeded, n, other)
    assert e.value.code == "CONFLICT"
    queue.update(seeded, n, "done", run_id=run_id)
    assert loop.take(seeded, n, other)["id"] == n, "asked for once more, it is new work"


def test_the_loop_reads_and_makes_cards_until_nothing_waits(site, agent, seeded, run_id):
    item(seeded, run_id)
    ready = agent(BOTH.replace("next=[7, 8]", "next=[7, 8] if not any('x' == x for x in sys.argv) else []"))
    answer = loop.go(seeded, 600, lambda: ready, run_id)
    kinds = [(s["site"], s["items"], s["result"]) for s in answer["sessions"]]
    assert kinds[1] == ("invented", 2, "found") and answer["ended"] == "EMPTY" and len(kinds) == 6, kinds  # the page, its two texts, and the two pages that it named, which bring nothing new
    assert [k[0] for k in kinds] == [None, "invented", None, "invented", None, "invented"] and Reader.opened[0] == "https://invented.localhost/ana"
    assert "PLANTED" not in json.dumps(answer) and seeded.execute("SELECT count(*) FROM browser_texts").fetchone()[0] == 2
    assert {r[0] for r in seeded.execute("SELECT status FROM explore_queue")} == {"done"}


def asked(conn, run_id, *names: str) -> None:
    for i, name in enumerate(names):
        cid = f"web:{i + 100:016x}"
        conn.execute("INSERT INTO contents (id, platform, content_type, title, process_status) VALUES (?, 'web', 'post', 'One', 'processed')", (cid,))
        persons.upsert(conn, {"id": name.lower().replace(" ", "-"), "canonical_name": name}, run_id)
        assert persons.match(conn, run_id, given=[{"content_id": cid, "role": "guest", "name": name}])[0]["status"] == "review"


PEOPLE = """while 'no more: call' not in (q := fsh.call('question')):
    fsh.call('answer', id=int(q.split()[1]), **{'as': 'owner'}, reason='a name alone')
fsh.call('done')"""
ALL = f"if 'question' in fsh.tools:\n    " + PEOPLE.replace("\n", "\n    ") + "\nelif 'look' in fsh.tools:\n    fsh.call('done', result='nothing_new')\nelse:\n    " + CARDS.replace("\n", "\n    ")


def test_the_loop_takes_each_kind_in_turn_and_passes_over_what_has_nothing(site, agent, seeded, run_id, monkeypatch):
    """A text, an item, questions, and so on; an item of an open source is fetched by its reader and starts no program."""
    from fsh.commands import read as readers
    order: list[str] = []
    real_start, texts = loop._start, []
    monkeypatch.setattr(loop, "_start", lambda ready, tools, prompt, seconds: (order.append(type(tools).__name__), real_start(ready, tools, prompt, seconds))[1])

    def of_item(conn, number, run, ingest, who):
        assert ingest and who == "session"
        order.append(f"item {number}")
        if number == broken:
            raise CliError("NOT_FOUND", "gone")
        texts.append(content.add_content(conn, {**record(f"web:{number:016x}"), "extra": {}}, run)["id"])
    monkeypatch.setattr(readers, "of_item", of_item)
    asked(seeded, run_id, *(f"Ada Example {n}" for n in "abcdefghijklmnopq"))  # 17: two sessions
    closed = item(seeded, run_id, priority=0.9)
    feed = item(seeded, run_id, "https://blog.example.org/feed", "rss", 0.8, action="crawl_source")
    broken = item(seeded, run_id, "https://blog.example.org/gone", "web", 0.7)
    find = item(seeded, run_id, "rates", "arxiv", 1.0, target_kind="query", action="search")
    nobody = item(seeded, run_id, "Ada Example", "web", 1.0, target_kind="person")
    answer = loop.go(seeded, 600, lambda: agent(ALL), run_id)
    assert order == ["Cards", "Reader", "People", f"item {feed}", "People", "Cards", f"item {broken}"], order
    assert answer["ended"] == "EMPTY" and [s["items"] for s in answer["sessions"]] == [0, 0, 15, 2, 0] and answer["left_out"] == {}
    assert answer["fetched"] == [{"item": feed, "source": "feed", "stopped": None}, {"item": broken, "source": "page", "stopped": "NOT_FOUND"}] and "blog.example" not in json.dumps(answer)
    assert [seeded.execute("SELECT status FROM explore_queue WHERE id = ?", (n,)).fetchone()[0] for n in (closed, feed, broken, find, nobody)] == ["done", "done", "skipped", "pending", "pending"]
    assert [r[0] for r in seeded.execute("SELECT kind FROM agent_sessions ORDER BY id")] == ["cards", "read", "people", "people", "cards"]


def test_the_loop_ends_at_once_when_nothing_waits(user_home, seeded, run_id):
    seeded.execute("UPDATE contents SET process_status = 'processed'")
    assert loop.go(seeded, 600, lambda: pytest.fail("nothing starts"), run_id) == {"sessions": [], "fetched": [], "ended": "EMPTY", "left_out": {}}


def test_questions_that_a_session_leaves_come_once(site, agent, seeded, run_id):
    seeded.execute("UPDATE contents SET process_status = 'processed'")
    asked(seeded, run_id, "Ada Example")
    answer = loop.go(seeded, 600, lambda: agent("fsh.call('question'); fsh.call('done')"), run_id)
    assert [s["result"] for s in answer["sessions"]] == ["no_answers"] and answer["ended"] == "EMPTY"


def test_a_busy_host_waits_and_the_others_go_on(site, agent, seeded, run_id, monkeypatch):
    from fsh.commands import read as readers
    seeded.execute("UPDATE contents SET process_status = 'processed'")

    def of_item(conn, number, run, ingest, who):
        if number in busy:
            raise CliError("RATE_LIMITED", "busy", retry_after_sec=60)
    monkeypatch.setattr(readers, "of_item", of_item)
    busy = [item(seeded, run_id, f"https://busy.example.org/{i}", "web") for i in range(3)]
    other = item(seeded, run_id, "https://calm.example.org/1", "web", 0.1)
    answer = loop.go(seeded, 600, lambda: agent("pass"), run_id)
    assert [(f["item"], f["stopped"]) for f in answer["fetched"]] == [(busy[0], "RATE_LIMITED"), (other, None)] and answer["left_out"] == {}


def test_a_stopped_site_is_left_out_and_the_others_go_on(site, agent, seeded, run_id):
    other = sites.of_entry(sources.entries()["telegram"])
    with sites.opened() as db:
        sites.turn_on(db, other)
    Reader.refuse = {"invented": "LOGIN_EXPIRED"}
    mine, theirs = item(seeded, run_id), item(seeded, run_id, "https://t.me/s/ana", "telegram", 0.2)
    off = item(seeded, run_id, "https://x.com/ana", "x", 1.0)
    answer = loop.go(seeded, 600, lambda: agent("fsh.call('done', result='nothing_new')"), run_id)
    assert answer["left_out"] == {"invented": "LOGIN_EXPIRED"} and [s["site"] for s in answer["sessions"]] == [None, "telegram"] and answer["ended"] == "EMPTY"
    assert [seeded.execute("SELECT status FROM explore_queue WHERE id = ?", (n,)).fetchone()[0] for n in (mine, theirs, off)] == ["pending", "done", "pending"]


def test_a_program_that_always_dies_ends_the_loop(site, agent, seeded, run_id):
    items = [item(seeded, run_id, f"https://invented.localhost/{i}") for i in range(4)]
    answer = loop.go(seeded, 600, lambda: agent("sys.exit(1)"), run_id)
    assert answer["ended"] == "AGENT_ENDED" and len(answer["sessions"]) == 2
    assert {r[0] for r in seeded.execute("SELECT status FROM explore_queue")} == {"pending"} and len(items) == 4


def test_the_loop_ends_with_its_time(site, agent, seeded, run_id):
    item(seeded, run_id)
    assert loop.go(seeded, 59, lambda: pytest.fail("nothing starts"), run_id) == {"sessions": [], "fetched": [], "ended": "TIME", "left_out": {}}


def test_a_page_that_does_not_open_starts_no_program(site, seeded, run_id):
    Reader.says = {"https://invented.localhost/ana": "REFUSED URL_REFUSED: no", "https://invented.localhost/b": "REFUSED SITE_STOPPED: the site"}
    never = loop.Agent("invented", "1", "", lambda s: pytest.fail("started"), lambda tmp: {})
    n, m = item(seeded, run_id), item(seeded, run_id, "https://invented.localhost/b")
    for number, code, status in ((n, "URL_REFUSED", "skipped"), (m, "SITE_STOPPED", "pending")):
        answer, _ = loop.read_item(seeded, loop.take(seeded, number, run_id), never, run_id)
        row = seeded.execute("SELECT status, last_error FROM explore_queue WHERE id = ?", (number,)).fetchone()
        assert (answer["stopped"], answer["calls"], *row) == (code, 0, status, code)


def test_ctrl_c_ends_the_session_in_good_order(site, agent, seeded, run_id, tmp_path):
    """The person at the terminal presses Ctrl-C while the program works."""
    n = item(seeded, run_id)
    mark = tmp_path / "works"
    body = f"open({str(mark)!r}, 'w').close(); time.sleep(60)"
    helper = subprocess.Popen([sys.executable, "-c", f"import os, time\nuntil = time.monotonic() + 60\nwhile not os.path.exists({str(mark)!r}):\n    if time.monotonic() > until or os.getppid() != {os.getpid()}: raise SystemExit(1)\n    time.sleep(0.05)\nos.kill({os.getpid()}, {int(signal.SIGINT)})"])
    began = time.monotonic()
    answer = loop.go(seeded, 600, lambda: agent(body), run_id)
    assert helper.wait() == 0 and answer["ended"] == "INTERRUPTED" and time.monotonic() - began < 40
    assert seeded.execute("SELECT status FROM explore_queue WHERE id = ?", (n,)).fetchone()[0] == "pending"
    assert seeded.execute("SELECT stopped FROM agent_sessions").fetchone()[0] == "INTERRUPTED"
    assert [p.name for p in (Path.home() / ".local/state/fsh/agent/run").iterdir()] == ["door"]


def test_the_choice_of_the_owner(user_home, monkeypatch):
    with pytest.raises(CliError) as e:
        loop.chosen()
    assert e.value.code == "AGENT_MISSING"
    for args, code in ((("nobody", "", ""), "USAGE"), (("claude", "", "sk-ant-secret"), "USAGE"), (("claude", "", "LD_PRELOAD"), "USAGE")):
        with pytest.raises(CliError) as e:
            loop.use(*args)
        assert e.value.code == code and "secret" not in e.value.message + (e.value.hint or "")
