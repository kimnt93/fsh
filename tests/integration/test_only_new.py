"""Only what is new since the last time: SRC-R7 (the two headers) and SRC-R8 (the position of a list) of `logic.json`, on the real client, the real readers
and a source that answers as the real one does."""

from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from email.utils import format_datetime
from pathlib import Path

import httpx
import pytest
from hypothesis import strategies as st

from fsh.adapters import hackernews, rss
from fsh.commands import read
from fsh.core import http, sources
from fsh.core.budgets import DAY
from fsh.core.output import CliError
from logic.every import every
from tests.conftest import clean_env
from tests.net import NOON

FEED = "https://blog.example/feed"
SENT = ("if-none-match", "if-modified-since")


def stamped(seconds: float) -> str:
    return format_datetime(datetime.fromtimestamp(seconds, timezone.utc), usegmt=True)


def answer(net, text: str = "a page", status: int = 200, **headers: str) -> httpx.Response:
    return httpx.Response(status, text=text, headers={"date": stamped(net.clock.now), **{k.replace("_", "-"): v for k, v in headers.items()}})


def sent(net) -> dict[str, str]:
    """The two headers of the last request."""
    return {k: v for k, v in net.asked[-1].headers.items() if k in SENT}


# --- SRC-R7: the two headers ------------------------------------------------------------------------------

def test_src_r7_the_value_goes_back_to_its_address_and_a_304_is_nothing_new(net):
    net.answer(lambda r: answer(net, etag='"a1"', last_modified=stamped(NOON - 9000)))
    first = http.get(None, FEED, mark="")
    mark = first.extensions["mark"]
    assert sent(net) == {} and len(mark) == 16 and '"a1"' not in mark
    net.answer(lambda r: answer(net, "", 304))
    counted = len(net.at)
    assert http.get(None, FEED, mark=mark).status_code == 304 and sent(net) == {"if-none-match": '"a1"'} and len(net.at) == counted + 1  # one of the two, and it counts
    with sqlite3.connect(sources.counts_file()) as db:
        assert db.execute("SELECT n FROM day WHERE source = 'page:blog.example'").fetchone() == (3,)
        assert "blog.example" not in str(db.execute("SELECT * FROM given").fetchall())


@pytest.mark.parametrize("why, url, mark", [("another address", FEED + "?x=1", None), ("another path", FEED + "/", None), ("no mark", FEED, ""), ("a foreign mark", FEED, "0" * 16), ("a text", FEED, '"a1"'),
                                            ("a header", FEED, "x\r\nCookie: a=b")])
def test_src_r7_nothing_is_sent_for(net, why, url, mark):
    net.answer(lambda r: answer(net, etag='"a1"'))
    mine = http.get(None, FEED, mark="").extensions["mark"]
    assert http.get(None, url, mark=mine if mark is None else mark).text == "a page" and sent(net) == {}, why


def test_src_r7_not_to_the_target_of_a_redirect(net):
    """Neither what the first address gave nor what the target gave when it was asked itself."""
    other = "https://files.example/feed"
    net.answer(lambda r: answer(net, etag='"mine"'))
    mark, theirs = (http.get(None, u, mark="").extensions["mark"] for u in (FEED, other))
    net.answer(lambda r: answer(net, "", 302, location=other) if r.url.host == "blog.example" else answer(net, etag='"mine"'))
    for m in (mark, theirs):
        r = http.get(None, FEED, mark=m)
        assert str(r.url) == other and "mark" not in r.extensions and [{k for k in q.headers if k in SENT} for q in net.asked[-2:]] == [{"if-none-match"}, set()]
    net.answer(lambda r: answer(net, "", 302, location=other) if r.url.host == "blog.example" else answer(net, "", 304))
    assert pytest.raises(CliError, http.get, None, FEED, mark=mark).value.code == "RATE_LIMITED"


def test_src_r7_a_304_that_nobody_asked_for_is_a_failure(net):
    net.answer(lambda r: answer(net, "", 304))
    for mark in (None, "", "0" * 16):
        assert "HTTP 304" in pytest.raises(CliError, http.get, None, FEED, mark=mark).value.message


ETAGS = st.sampled_from(['"a"', 'W/"a b"', "bare", "", " ", '"' + "x" * 198 + '"', '"' + "x" * 199 + '"', '"a\x7f"', '"é"', '"a\tb"', '"\x1b[31m"']) | st.text(st.characters(max_codepoint=300, exclude_characters="\r\n\0"), max_size=210)


@pytest.fixture(scope="module")
def quick_home(tmp_path_factory):
    """A home folder in memory where there is one: the same code, without waiting for a disk."""
    import tempfile
    shm = Path("/dev/shm")
    with tempfile.TemporaryDirectory(prefix="fsh-test-", dir=shm if shm.is_dir() else None) as d:
        yield Path(d)


def test_src_r7_any_value(quick_home, monkeypatch):
    """What comes back is what this address gave less than 7 days ago, letter by letter, or nothing: a control character, more than 200 characters and a
    date that is not over before its answer never leave."""
    monkeypatch.setenv("HOME", str(quick_home))
    at = sources.address(FEED)

    @every(st.tuples(ETAGS, st.none() | st.integers(-90, 90) | st.sampled_from([59, 60, 61]), st.sampled_from([0, 1, 7 * DAY - 1, 7 * DAY, 7 * DAY + 1, -1]) | st.integers(-DAY, 9 * DAY)))
    def check(etag, age, later):
        head = [(b"etag", etag.encode("latin-1", "replace")), (b"date", stamped(NOON).encode())]
        if age is not None:
            head.append((b"last-modified", stamped(NOON - age).encode()))
        monkeypatch.setattr(sources, "clock", lambda: NOON)
        values = http._values(httpx.Response(200, headers=head))
        sources.keep_given(at, *values)
        monkeypatch.setattr(sources, "clock", lambda: NOON + later / 1000)
        back = sources.given(at)
        said = httpx.Response(200, headers=head).headers.get("etag", "")
        fine = 0 < len(said) <= 200 and said == said.strip(" ") and all(" " <= c <= "~" for c in said)
        assert values == (said if fine else "", stamped(NOON - age) if age is not None and age >= 60 else "")
        assert back == (values if any(values) and 0 <= later < 7 * DAY else None)
    check()


def test_src_r7_the_real_request(clock, user_home, monkeypatch):
    """Over a real connection: one more line, and it is the one of this address."""
    from tests.integration.test_source_rules import Door
    sources.keep_robots("http://site.example", 404, {})
    for given, line in ((('"a1"', stamped(NOON - 90)), b'If-None-Match: "a1"\r\n'), (("", stamped(NOON - 90)), f"If-Modified-Since: {stamped(NOON - 90)}\r\n".encode())):
        d = Door(b"HTTP/1.1 304 Not Modified\r\nETag: \"a1\"\r\n\r\n")
        try:
            d.open(monkeypatch)
            sources.keep_given(sources.address("http://site.example/a"), *given)
            assert http.get(None, "http://site.example/a", mark=http._mark(given)).status_code == 304
            assert d.heard == [f"GET /a HTTP/1.1\r\nHost: site.example\r\nUser-Agent: {http.USER_AGENT}\r\nAccept: {http.ACCEPT}\r\nAccept-Encoding: gzip\r\nConnection: close\r\n".encode() + line + b"\r\n"]
        finally:
            d.socket.close()


def test_the_other_rules_hold_for_a_request_with_the_two_headers(net):
    """SRC-R1 to SRC-R6 ask before every request; what an address gave changes no answer."""
    net.answer(lambda r: answer(net, etag='"a1"'))
    mark = http.get(None, FEED, mark="").extensions["mark"]
    start = net.at[-1]
    http.get(None, FEED, mark=mark)
    assert sent(net) and net.at[-1] - start == 5  # the gap of a page
    for to in ("https://x.com/a", "http://10.0.0.5/", "http://blog.example/feed"):
        net.answer(lambda r: answer(net, "", 302, location=to))
        assert pytest.raises(CliError, http.get, None, FEED, mark=mark).value.code == "URL_REFUSED"
    with sources._counts() as db:
        db.execute("UPDATE day SET n = 200")
    before = len(net.urls)
    assert pytest.raises(CliError, http.get, None, FEED, mark=mark).value.code == "BUDGET_EXHAUSTED"
    net.clock.now += 86400
    net.robots = lambda r: httpx.Response(200, text="User-agent: *\nDisallow: /feed")
    assert "robots.txt" in pytest.raises(CliError, http.get, None, FEED, mark=mark).value.message and net.pages[before:] == [] and len(net.urls) == before + 1
    net.clock.now += 86400
    net.robots = lambda r: httpx.Response(404)
    net.answer(lambda r: answer(net, "", 403))
    assert [pytest.raises(CliError, http.get, None, FEED, mark=mark).value.code for _ in range(2)] == ["LOGIN_REQUIRED"] * 2 and net.urls[-1] == FEED and net.urls[-2].endswith("robots.txt")


# The tables of `sources.db` as every version before this one made them.
BEFORE = """CREATE TABLE request (source TEXT NOT NULL, said INTEGER NOT NULL, at INTEGER NOT NULL);
CREATE INDEX request_source ON request (source);
CREATE TABLE day (source TEXT NOT NULL, day INTEGER NOT NULL, n INTEGER NOT NULL, PRIMARY KEY (source, day));
CREATE TABLE closed (source TEXT PRIMARY KEY, said INTEGER NOT NULL, at INTEGER NOT NULL, status INTEGER NOT NULL);
CREATE TABLE robots (origin TEXT PRIMARY KEY, asked INTEGER NOT NULL, status INTEGER, rules TEXT NOT NULL)"""


def test_a_sources_db_from_before_opens_by_itself_also_for_many_at_once(net):
    path = sources.counts_file()
    path.parent.mkdir(mode=0o700, parents=True)
    path.touch(0o600)
    now = int(NOON * 1000)
    with sqlite3.connect(path) as db:
        db.executescript(BEFORE)
        db.execute("INSERT INTO closed VALUES ('page:shut.example', ?, ?, 403)", (now, now))
        db.execute("INSERT INTO day VALUES ('page:blog.example', ?, 7)", (now // DAY,))
    code = f"from fsh.core import sources\nsources.clock = lambda: {NOON}\nsources.keep_given(sources.address('https://a.example/' + __import__('sys').argv[1]), 'x', '')"
    several = [subprocess.Popen([sys.executable, "-c", code, str(i)], env=clean_env(HOME=str(Path.home())), stderr=subprocess.PIPE, text=True) for i in range(4)]
    assert [(p.communicate()[1], p.returncode) for p in several] == [("", 0)] * 4
    assert all(sources.given(sources.address(f"https://a.example/{i}")) == ("x", "") for i in range(4))
    net.answer(lambda r: answer(net))
    http.get(None, FEED)
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT n FROM day WHERE source = 'page:blog.example'").fetchone() == (9,)
    assert pytest.raises(CliError, http.get, None, "https://shut.example/").value.code == "LOGIN_REQUIRED"


# --- SRC-R8: the position ---------------------------------------------------------------------------------

class Entry(dict):
    """An entry as the feed parser gives it."""


# What happens at a source between two readings: some entries come, at the top, at the bottom or anywhere; then somebody reads.
COME = st.lists(st.tuples(st.integers(0, 9), st.integers(-9000, 9000)), max_size=6)  # (where, how much its time is wrong)
READ = st.tuples(st.sampled_from(["stored", "stored", "broken off"]), st.integers(1, 5), st.booleans())


def test_src_r8_any_history_of_a_feed(quick_home, monkeypatch):
    """However the entries lie, however often a reading breaks off: every entry is stored once, and an unchanged feed is believed only when nothing of
    it is missing."""
    monkeypatch.setenv("HOME", str(quick_home))

    @every(st.tuples(st.lists(st.tuples(COME, READ), min_size=1, max_size=8)), at_once=1)
    def check(history):
        feed, stored, position, version, number = [], [], "", 0, 0

        def reading(limit, since):
            """As `listed` does it: the server compares its version, and a 304 brings nothing."""
            mark = rss._read_position(position)[0]
            if mark == f"{version:016x}":
                return [], position
            return rss.only_new(feed, position, f"{version:016x}", limit, since)
        for come, (how, limit, only_late) in history:
            for where, _ in come:
                number, version = number + 1, version + 1
                feed.insert(min(where, len(feed)), Entry(id=f"g{number}", link="https://show.example/", title="Same title"))
            take, after = reading(limit, "2030-01-01" if only_late else None)
            assert len(take) <= limit
            if how == "stored":
                stored += [e["id"] for e in take]
                position = after
        for _ in range(len(feed) + 1):
            take, position = reading(3, None)
            stored += [e["id"] for e in take]
        assert sorted(stored) == sorted(e["id"] for e in feed) and reading(3, None)[0] == [], history
    check()


class Source:
    """A source that counts its entries by time and shows them in pages, the newest first."""

    def __init__(self, size: int, by_page: bool) -> None:
        self.size, self.by_page, self.entries, self.now = size, by_page, [], 1_800_000_000

    def ask(self, after: int | None, until: int | None, page: int):
        there = sorted((e for e in self.entries if (after is None or e[0] >= after) and (until is None or e[0] <= until)), key=lambda e: (-e[0], e[1]))
        return there[page * self.size:][:self.size], len(there) > (page + 1) * self.size

    def newest(self, after, mark):
        return hackernews.by_time(self.ask, after), mark

    def older(self, low, then, wanted):
        if not self.by_page:
            return hackernews.back_in_time(self.ask, low, then)
        found, more = self.ask(None, None, int(then or 0))
        return found, str(int(then or 0) + 1) if more else None


def test_src_r8_any_history_of_a_source_that_counts_by_time(quick_home, monkeypatch):
    """Late ones, two at the same time, one from a clock that is far ahead: every entry is stored once."""
    monkeypatch.setenv("HOME", str(quick_home))
    ARRIVE = st.lists(st.sampled_from([0, 0, 1, 60, 3599]) | st.integers(0, 3599) | st.just(-10 ** 8), max_size=6)

    @every(st.tuples(st.booleans(), st.lists(st.tuples(st.integers(0, 9000), ARRIVE, READ), min_size=1, max_size=8)), at_once=1)
    def check(by_page, history):
        s, stored, position = Source(3, by_page), [], ""  # a page smaller than what may come in one second
        monkeypatch.setattr(sources, "clock", lambda: s.now)
        for passed, late, (how, limit, _) in history:
            s.now += passed
            s.entries += [(s.now - age, f"{len(s.entries)}-{i}", {"id": f"{len(s.entries)}-{i}"}) for i, age in enumerate(late)]
            items, after = hackernews.take_new(position, limit, None, s.newest, s.older)
            assert len(items) <= limit
            if how == "stored":
                stored += [i["id"] for i in items]
                position = after
        for _ in range(len(s.entries) + 2):
            items, position = hackernews.take_new(position, 3, None, s.newest, s.older)
            stored += [i["id"] for i in items]
        assert sorted(stored) == sorted(e[1] for e in s.entries), (by_page, history)
    check()


@pytest.mark.parametrize("text", ["", "g17", "3", "2026-10-27T16:42:05.127Z", "api1:", "api1:{}", "api1:[1,2]", 'api1:[1,2,"",[],""]', "feed1:zz:", "feed1:ab:?", "feed1::A", "feed1::AAAAA"])
def test_src_r8_what_is_no_position_begins_from_the_start(text):
    """Also the cursors that earlier versions stored: the id of an entry, the number of a page."""
    assert rss._read_position(text)[1] in (set(), {b"\0\0\0"}) and hackernews.read_position(text) is None


# --- each reader, as the command is run -------------------------------------------------------------------

@pytest.fixture
def run_id(repo, conn, person):
    from fsh.core import runs
    return str(runs.start_run(conn, "fsh-read", "read what is new"))


def say(capsys, *argv: str) -> dict:
    try:
        read.main(list(argv))
    except SystemExit:
        pass
    return json.loads(capsys.readouterr().out)


def refresh(capsys, run_id: str, source: str, what: str, *more: str) -> list[str]:
    """`list --enqueue --save-cursor`, the way in which the skills refresh a source."""
    out = say(capsys, source, "list", what, "--enqueue", "--save-cursor", "--run", run_id, *more)
    assert out["ok"] and "position" not in out["data"] and out["warnings"] == [], out
    return [i["title"] or i["snippet"] for i in out["data"]["items"]]


def queued(conn) -> int:
    return conn.execute("SELECT count(*) FROM explore_queue").fetchone()[0]


class Site:
    """One source with numbered entries, the newest first, as each reader gets it. `hold` is the number of the newest entry."""

    def __init__(self, net, name: str) -> None:
        self.net, self.name, self.hold, self.apart = net, name, 0, 60
        net.answer(self)

    def at(self, i: int) -> datetime:
        return datetime.fromtimestamp(NOON - 86400 + self.apart * i, timezone.utc)

    def __call__(self, r: httpx.Request) -> httpx.Response:
        return getattr(self, self.name)(r, r.url.params)

    def feed(self, r, q) -> httpx.Response:
        tag = f'"{self.hold}"'
        if r.headers.get("if-none-match") == tag:
            return answer(self.net, "", 304)
        items = "".join(f"<item><title>entry {i}</title><link>https://blog.example/{i}</link><guid>g{i}</guid><pubDate>{format_datetime(self.at(i))}</pubDate><description>words</description></item>" for i in range(self.hold, 0, -1))
        return answer(self.net, f'<rss version="2.0"><channel><title>Blog</title>{items}</channel></rss>', etag=tag)

    podcast = feed

    def hackernews(self, r, q) -> httpx.Response:
        low, high = 0, 1 << 40
        for f in filter(None, q.get("numericFilters", "").split(",")):
            name, _, number = f.partition("=")
            low, high = (int(number), high) if name == "created_at_i>" else (low, int(number))
        there = [i for i in range(self.hold, 0, -1) if low <= self.at(i).timestamp() <= high]
        size = int(q["hitsPerPage"])
        hits = [{"objectID": str(i), "title": f"entry {i}", "author": "someone", "created_at": self.at(i).isoformat(), "created_at_i": int(self.at(i).timestamp())} for i in there]
        page = int(q.get("page", 0))
        shown = hits[:1000]  # the search shows no more than that, and `nbPages` counts only what it shows
        return httpx.Response(200, json={"hits": shown[page * size:][:size], "page": page, "hitsPerPage": size, "nbHits": len(hits), "nbPages": -(-len(shown) // size)})

    def bluesky(self, r, q) -> httpx.Response:
        start, size = int(q.get("cursor", self.hold)), int(q["limit"])
        shown = list(range(start, max(start - size, 0), -1))
        post = lambda i: {"uri": f"at://did:plc:invented/app.bsky.feed.post/{i}", "author": {"handle": "someone.example", "did": "did:plc:invented"}, "indexedAt": self.at(i).isoformat(), "record": {"createdAt": self.at(i).isoformat(), "text": f"entry {i}"}}
        end = start - len(shown)
        return httpx.Response(200, json={"feed": [{"post": post(i)} for i in shown], **({"cursor": str(end)} if end else {})})

    def stackexchange(self, r, q) -> httpx.Response:
        there = [i for i in range(self.hold, 0, -1) if int(q.get("fromdate", 0)) <= self.at(i).timestamp() <= int(q.get("todate", 1 << 40))]
        if q["sort"] == "votes":
            there.sort()
        size = int(q["pagesize"])
        there = there[(int(q.get("page", 1)) - 1) * size:]
        items = [{"question_id": i, "title": f"entry {i}", "creation_date": int(self.at(i).timestamp()), "score": 1, "link": f"https://quant.stackexchange.com/questions/{i}/x"} for i in there[:size]]
        return httpx.Response(200, json={"items": items, "has_more": len(there) > size, "quota_remaining": 200})

    def github(self, r, q) -> httpx.Response:
        tag, size, page = f'"{self.hold}"', int(q["per_page"]), int(q["page"])
        if r.headers.get("if-none-match") == tag:
            return answer(self.net, "", 304)
        repos = [{"full_name": f"someone/entry {i}", "html_url": f"https://github.com/someone/entry-{i}", "owner": {"login": "someone"}, "pushed_at": self.at(i).isoformat()} for i in range(self.hold, 0, -1)]
        r = answer(self.net, json.dumps(repos[(page - 1) * size:][:size]), etag=tag)
        return r


WHAT = {"feed": FEED, "podcast": "https://show.example/feed", "hackernews": "someone", "bluesky": "@someone.example", "stackexchange": "momentum", "github": "someone"}


def numbers(titles: list[str]) -> list[int]:
    return [int(t.rsplit(" ", 1)[1]) for t in titles]


@pytest.mark.parametrize("source", WHAT)
def test_src_r8_a_second_list_brings_only_what_is_new(net, conn, capsys, run_id, source):
    site = Site(net, source)
    site.hold = 3
    assert numbers(refresh(capsys, run_id, source, WHAT[source])) == [3, 2, 1] and queued(conn) == 3
    assert refresh(capsys, run_id, source, WHAT[source]) == [] and queued(conn) == 3
    site.hold = 5
    assert numbers(refresh(capsys, run_id, source, WHAT[source])) == [5, 4] and queued(conn) == 5
    assert refresh(capsys, run_id, source, WHAT[source]) == []
    if source in ("feed", "podcast", "github"):  # these can say it with a 304
        assert sent(net) and {k: v for k, v in net.asked[-2].headers.items() if k in SENT} == {"if-none-match": '"3"'}


@pytest.mark.parametrize("source", WHAT)
def test_src_r8_what_the_limit_cuts_off_comes_later(net, conn, capsys, run_id, source):
    """80 entries, 50 at a time: 50, then 30, then none. Then 80 more: every one comes, and nothing twice."""
    site = Site(net, source)
    site.hold = 80
    first, second, third = (numbers(refresh(capsys, run_id, source, WHAT[source])) for _ in range(3))
    assert (first, second, third) == (list(range(80, 30, -1)), list(range(30, 0, -1)), [])
    site.hold = 160
    later = [numbers(refresh(capsys, run_id, source, WHAT[source])) for _ in range(3)]
    assert [len(x) for x in later] == [50, 30, 0] and sorted(sum(later, [])) == list(range(81, 161)) and queued(conn) == 160


@pytest.mark.parametrize("source", ["hackernews", "stackexchange"])
def test_src_r8_what_the_limit_cuts_off_comes_later_when_one_second_holds_more_than_a_page(net, conn, capsys, run_id, source):
    site = Site(net, source)
    site.hold, site.apart = 130, 0
    some = numbers(refresh(capsys, run_id, source, WHAT[source], "--limit", "120"))
    assert len(some) == 120 and sorted(some + numbers(refresh(capsys, run_id, source, WHAT[source]))) == list(range(1, 131))
    site.hold = 280
    assert sorted(numbers(refresh(capsys, run_id, source, WHAT[source], "--limit", "200"))) == list(range(131, 281)) and refresh(capsys, run_id, source, WHAT[source]) == []


def test_src_r8_what_the_limit_cuts_off_comes_later_also_beyond_the_1000_that_a_search_shows(net, conn, capsys, run_id):
    site = Site(net, "hackernews")
    site.hold, site.apart = 1, 10
    assert numbers(refresh(capsys, run_id, "hackernews", "someone")) == [1]
    site.hold = 1301
    assert sorted(numbers(refresh(capsys, run_id, "hackernews", "someone", "--limit", "2000"))) == list(range(2, 1302))


@pytest.mark.parametrize("source", WHAT)
def test_src_r8_a_list_that_breaks_off_loses_nothing(net, conn, capsys, run_id, source, monkeypatch):
    """It ends after some of its entries are queued, or it stores none at all: the next one brings what is missing, and no 304 hides it."""
    from fsh.core import content, queue
    site = Site(net, source)
    site.hold = 4
    real, done = queue.add, []

    def breaks_off(*a, **k):
        if len(done) == 2:
            raise KeyboardInterrupt
        done.append(1)
        return real(*a, **k)
    monkeypatch.setattr(queue, "add", breaks_off)
    with pytest.raises(KeyboardInterrupt):
        read.main([source, "list", WHAT[source], "--enqueue", "--save-cursor", "--run", run_id])
    monkeypatch.setattr(queue, "add", real)
    capsys.readouterr()
    assert queued(conn) == 2 and not conn.execute("SELECT 1 FROM sources WHERE crawl_cursor IS NOT NULL").fetchone()
    with monkeypatch.context() as m:  # all are queued, and then the position cannot be written
        m.setattr(content, "set_source_cursor", lambda *a: (_ for _ in ()).throw(CliError("CONFLICT", "locked")))
        assert not say(capsys, source, "list", WHAT[source], "--enqueue", "--save-cursor", "--run", run_id)["ok"]
    assert numbers(refresh(capsys, run_id, source, WHAT[source])) == [4, 3, 2, 1] and queued(conn) == 4  # listed again, queued once


@pytest.mark.parametrize("source", WHAT)
def test_src_r8_the_position_moves_only_over_what_is_stored(net, conn, capsys, run_id, source):
    site = Site(net, source)
    site.hold = 3
    place = lambda: [r[0] for r in conn.execute("SELECT crawl_cursor FROM sources")]
    out = say(capsys, source, "list", WHAT[source], "--save-cursor", "--run", run_id)  # only shown
    assert len(out["data"]["items"]) == 3 and out["warnings"][0].startswith("position_kept") and place() == []
    assert len(refresh(capsys, run_id, source, WHAT[source])) == 3
    kept = place()
    site.hold = 5
    say(capsys, source, "list", WHAT[source], "--limit", "1")  # a look around
    assert say(capsys, source, "list", WHAT[source], "--cursor", "1", "--enqueue", "--save-cursor", "--run", run_id)["warnings"][0].startswith("position_kept")  # paging by hand
    assert place() == kept
    late = refresh(capsys, run_id, source, WHAT[source], "--since", "2100-01-01")
    assert late == [] and numbers(refresh(capsys, run_id, source, WHAT[source])) == [5, 4]  # what `--since` leaves out is not over


def test_src_r8_a_catalog_moves_the_position_and_a_failure_in_it_does_not(net, conn, capsys, run_id, monkeypatch):
    from fsh.core import platform
    site = Site(net, "hackernews")
    site.hold = 3
    words = ("hackernews", "list", "someone", "--catalog", "--save-cursor", "--run", run_id)
    with monkeypatch.context() as m:
        m.setattr(platform, "_catalog_items", lambda *a: {"created": 2, "existing": 0, "failed": 1, "errors": ["x"]})
        assert say(capsys, *words)["warnings"][0].startswith("position_kept")
    out = say(capsys, *words)
    assert out["data"]["cataloged"]["created"] == 3 and out["warnings"] == [] and say(capsys, *words)["data"]["items"] == []


def test_every_other_reader_keeps_its_cursor_as_before(net, conn, capsys, run_id, monkeypatch):
    """The forum reader pages: its cursor is stored as it was, and never handed back by itself."""
    from fsh.adapters import forum
    got = []
    monkeypatch.setattr(forum.Forum, "list", lambda self, source, **how: got.append(how) or {"items": [], "next_cursor": "2", "source": {"id": "forum:board:f.example:1"}})
    for _ in range(2):
        assert say(capsys, "forum", "list", "https://f.example/1", "--save-cursor", "--run", run_id)["warnings"] == []
    assert conn.execute("SELECT crawl_cursor FROM sources").fetchone()[0] == "2" and [("position" in g, g["cursor"]) for g in got] == [(False, None)] * 2
