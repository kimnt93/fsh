"""The rules of the open sources, on the real client and its real file of counts: SRC-R1 to SRC-R6 of `logic.json`."""

from __future__ import annotations

import json
import socket
import subprocess
import sys
import threading
import time
from collections import Counter
from pathlib import Path

import httpcore
import httpx
import pytest
from hypothesis import strategies as st

from fsh.core import budgets, http, robots, sources
from fsh.core.budgets import DAY, HOUR
from fsh.core.output import EXIT_CODES, CliError
from fsh.core.sources import Address, Fast, Place
from logic import limits_adapter, saved
from logic.every import every
from tests.conftest import clean_env
from tests.net import NOON, Clock

ANYWHERE = "https://site.example/page"


def refusal(url: str, source: str | None = None, **how) -> CliError:
    with pytest.raises(CliError) as e:
        http.get(source, url, **how)
    return e.value


def page(text: str = "a page") -> httpx.Response:
    return httpx.Response(200, text=text)


# --- histories of requests, on the real file --------------------------------------------------------------

# What happens to a source: time passes, the clock is set back, a request is wanted. The times lie around the borders.
TIMES = st.sampled_from([0, 1, 499, 500, 501, 999, 1000, 1001, 60_000, HOUR - 1, HOUR, 12 * HOUR, DAY - 1, DAY, DAY + 1]) | st.integers(0, 2 * DAY)
EVENTS = st.lists(st.tuples(st.just("pass"), TIMES) | st.tuples(st.just("back"), TIMES) | st.tuples(st.just("ask"), st.just(0)) | st.tuples(st.just("ask"), st.just(0)), max_size=14)
FASTS = st.builds(Fast, min_gap_ms=st.sampled_from([1, 500, 1000]), per_day=st.integers(1, 4), per_hour=st.none() | st.integers(1, 3))


@pytest.fixture(scope="module")
def memory_home(tmp_path_factory):
    """A home folder in memory where there is one: the same code, without waiting for a disk."""
    import tempfile
    shm = Path("/dev/shm")
    with tempfile.TemporaryDirectory(prefix="fsh-test-", dir=shm if shm.is_dir() else None) as d:
        yield Path(d)


class History:
    """Plays events on `sources.reserve` and notes what a watch that nobody can set would have shown."""

    count = 0

    def __init__(self, fast: Fast, home: Path) -> None:
        History.count += 1
        self.place, self.clock, self.real = Place(f"history{History.count}", fast), Clock(), 0
        self.sent: list[tuple[int, int]] = []  # (real time, what the clock said)

    def play(self, events) -> History:
        sources.clock = self.clock
        for what, n in events:
            if what == "pass":
                self.real += n
                self.clock.now += n / 1000
            elif what == "back":
                self.clock.now -= n / 1000
            elif sources.reserve(self.place) is None:
                self.sent.append((self.real, budgets.ms(self.clock())))
        return self


def _set_up(monkeypatch, home):
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(sources, "clock", sources.clock)


def test_src_r1_any_history_of_requests(memory_home):
    """Whatever the clock does: no two requests start less than the gap apart, by a watch that nobody can set."""
    @every(st.tuples(FASTS, EVENTS), at_once=1)
    def check(fast, events):
        sent = History(fast, memory_home).play(events).sent
        assert all(b[0] - a[0] >= fast.min_gap_ms for a, b in zip(sent, sent[1:])), (fast, events, sent)
        if fast.per_hour:
            assert all(b[0] - a[0] >= HOUR for a, b in zip(sent, sent[fast.per_hour:])), (fast, events, sent)
    with pytest.MonkeyPatch.context() as m:
        _set_up(m, memory_home)
        check()


def test_src_r1_the_border(net):
    where = Place("semanticscholar", sources.entries()["semanticscholar"].fast)
    assert where.fast.min_gap_ms == 3000 and sources.reserve(where) is None
    net.clock.now += 2.999
    assert sources.reserve(where) == sources.Wait(1)
    net.clock.now += 0.001
    assert sources.reserve(where) is None
    # and through the client: robots.txt, a page, a page, each at its turn, on two hosts of the same source
    net.clock.now += 10
    start = net.clock.now
    net.answer(lambda r: page())
    for url in ("https://semanticscholar.org/a", "https://semanticscholar.org/b", "https://api.semanticscholar.org/x"):
        http.get("semanticscholar", url)
    assert [round(t - start, 3) for t in net.at] == [0, 3, 6, 9, 12] and net.urls[3] == "https://api.semanticscholar.org/robots.txt"


def test_src_r1_arxiv_waits_as_long_as_its_robots_txt_asks(net):
    where = Place("arxiv", sources.entries()["arxiv"].fast)
    assert sources.reserve(where) is None
    net.clock.now += 14.999
    assert sources.reserve(where) == sources.Wait(1)
    net.clock.now += 0.001
    assert sources.reserve(where) is None


def two(what: str, *numbers: int, rounds: int = 5, home: Path) -> list[list[list[float]]]:
    """Two processes of their own, started together `rounds` times. For each round what each of them got."""
    shift = NOON - time.time()
    env = clean_env(HOME=str(home), PYTHONPATH=f"{clean_env()['PYTHONPATH']}:{Path(__file__).resolve().parents[2]}")
    both = [subprocess.Popen([sys.executable, str(Path(__file__).with_name("two_at_once.py")), what, str(shift), *map(str, numbers)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=env) for _ in range(2)]
    try:
        assert [p.stdout.readline() for p in both] == ["ready\n"] * 2
        out = []
        for _ in range(rounds):
            for p in both:
                p.stdin.write("go\n")
                p.stdin.flush()
            out.append([json.loads(p.stdout.readline()) for p in both])
        return out
    finally:
        for p in both:
            p.stdin.close()
            p.wait(20)


def test_src_r1_two_processes_at_once(user_home):
    rounds = two("gap", 60, rounds=4, home=user_home)
    db = budgets.open_file(sources.counts_file(), "", make=False)
    for r, (a, b) in enumerate(rounds):
        said = [row[0] for row in db.execute("SELECT said FROM request WHERE source = ? ORDER BY said", (f"round{r}",))]
        assert len(a) == len(b) == 5 and len(said) == 10 and all(y - x >= 60 for x, y in zip(said, said[1:])), said
        # No process goes on before its turn (1 ms: the file holds rounded times). How long after it, a busy computer decides.
        assert all(went * 1000 >= turn - 1 for went, turn in zip(sorted(a + b), said)), (sorted(a + b), said)
    db.close()


def test_src_r2_any_history_of_requests(memory_home):
    """No UTC day of the clock gets more than its requests, and a clock set back gives none again within 24 real hours."""
    @every(st.tuples(FASTS, EVENTS), at_once=1)
    def check(fast, events):
        sent = History(fast, memory_home).play(events).sent
        days = Counter(said // DAY for _, said in sent)
        assert max(days.values(), default=0) <= fast.per_day, (fast, events, sent)
        for i, (real, said) in enumerate(sent):
            later = sum(1 for r, s in sent[:i] if s // DAY > said // DAY and real - r < DAY)
            assert later + sum(1 for _, s in sent[:i] if s // DAY == said // DAY) < fast.per_day, (fast, events, sent)
    with pytest.MonkeyPatch.context() as m:
        _set_up(m, memory_home)
        check()


def test_src_r2_what_it_says_to_wait_is_enough(memory_home):
    """Nobody is locked out: who waits as long as fsh says gets a turn, also after the clock was set far ahead and corrected. After a clock was set
    back, the days that it shows a second time are used up already (SRC-R2), so these are waited for too."""
    over_two_days = (Fast(1, 1), [("ask", 0), ("pass", DAY // 2), ("ask", 0), ("back", 25 * HOUR + 1)], 0)

    @every(st.tuples(FASTS, EVENTS, st.sampled_from([0, HOUR, 400 * DAY])), over_two_days, at_once=1)
    def check(fast, events, ahead):
        h = History(fast, memory_home).play(events)
        behind = max([0, *(said - budgets.ms(h.clock()) for _, said in h.sent)])
        h.clock.now += ahead / 1000
        sources.reserve(h.place)
        h.clock.now -= ahead / 1000
        waited = 0
        for _ in range(20):
            if (wait := sources.reserve(h.place)) is None:
                break
            waited += wait.ms
            h.clock.now += wait.ms / 1000
        else:
            pytest.fail(f"still waiting: {fast} {events} {ahead}")
        assert waited <= behind + 2 * DAY + HOUR, (fast, events, ahead)
    with pytest.MonkeyPatch.context() as m:
        _set_up(m, memory_home)
        check()


def test_src_r2_the_borders(net):
    fast = sources.entries()["arxiv"].fast
    assert fast.per_day == 1000
    where = Place("arxiv", Fast(1, 1000))  # the day of arXiv, without its gap
    net.clock.now = NOON - 43200 + 86399  # 23:59:59
    for i in range(1000):
        net.clock.now += 0.0005
        while sources.reserve(where):
            net.clock.now += 0.001
        if i == 0:
            net.clock.now -= 80000
    assert (wait := sources.reserve(where)) and wait.full == "1000 requests a day"
    net.clock.now += wait.ms / 1000 - 0.001
    assert sources.reserve(where)
    net.clock.now += 0.001
    assert sources.reserve(where) is None  # the next UTC day
    # 60 an hour for GitHub: the 61st waits until the first is an hour old
    github = Place("github", sources.entries()["github"].fast)
    first = net.clock.now
    for _ in range(60):
        http.turn(github)
    e = pytest.raises(CliError, http.turn, github).value
    assert (e.code, e.retry_after_sec, EXIT_CODES[e.code]) == ("BUDGET_EXHAUSTED", 3600 - 59 - 0, 4) and net.clock.now - first == pytest.approx(59)


def test_src_r2_repeats_count(net):
    answers = iter([httpx.Response(503), httpx.Response(502), page()])
    net.answer(lambda r: next(answers))
    assert http.get(None, ANYWHERE).text == "a page"
    assert net.pages == [ANYWHERE] * 3 and _used("page:site.example") == 4  # with robots.txt
    assert min(b - a for a, b in zip(net.at, net.at[1:])) >= 5  # they keep the gap too

    def broken(r):
        raise httpcore.ConnectError("no")
    net.answer(broken)
    e = refusal(ANYWHERE, retries=1)
    assert e.code == "RATE_LIMITED" and _used("page:site.example") == 6


def _used(key: str) -> int:
    db = budgets.open_file(sources.counts_file(), "", make=False)
    try:
        return db.execute("SELECT coalesce(sum(n), 0) FROM day WHERE source = ?", (key,)).fetchone()[0]
    finally:
        db.close()


def test_src_r2_two_processes_at_once(user_home):
    for a, b in two("day", 9, rounds=6, home=user_home):
        assert len(a) + len(b) == 9


def test_src_r2_a_killed_one_that_waits_stops_nobody(user_home):
    code = "from fsh.core import http, sources; p = sources.Place('one', sources.Fast(60000, 9)); http.turn(p); print('sent', flush=True); http.turn(p)"
    env = clean_env(HOME=str(user_home), PYTHONPATH=f"{clean_env()['PYTHONPATH']}:{Path(__file__).resolve().parents[2]}")
    waiting = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True, env=env)
    assert waiting.stdout.readline() == "sent\n"
    time.sleep(0.3)
    waiting.kill()
    waiting.wait()
    waiting.stdout.close()
    t = time.monotonic()
    assert sources.reserve(Place("two", Fast(1, 9))) is None and time.monotonic() - t < 5
    wait = sources.reserve(Place("one", Fast(60000, 9)))
    assert wait and 50_000 < wait.ms <= 60_000  # only the request that was sent counts


# --- SRC-R3: robots.txt -----------------------------------------------------------------------------------

CLOSED = "User-agent: *\nDisallow: /\n"


@pytest.mark.parametrize(("answer", "readable"), [
    (httpx.Response(200, text="User-agent: *\nDisallow: /other\n"), True), (httpx.Response(200, text=CLOSED), False), (httpx.Response(200, text=""), True),
    (httpx.Response(200, content=b"\x89PNG\r\n\x1a\n\x00\xff" * 50), True),  # a broken file holds no lines
    *[(httpx.Response(code, text=CLOSED), True) for code in (400, 401, 403, 404, 410, 429, 451, 499)],
    *[(httpx.Response(code, text=""), False) for code in (300, 304, 399, 500, 503, 599)], (None, False)])
def test_src_r3_every_answer_of_robots_txt(net, answer, readable):
    def of(r):
        if answer is None:
            raise httpcore.ReadTimeout("no answer")
        return httpx.Response(answer.status_code, content=answer.content)
    net.robots = of
    net.answer(lambda r: page())
    if readable:
        assert http.get(None, ANYWHERE).text == "a page"
    else:
        assert refusal(ANYWHERE).code in ("URL_REFUSED", "RATE_LIMITED") and net.pages == []


@pytest.mark.parametrize("name", ["*", "fsh", "Claude-User", "ChatGPT-User", "claude-user", "FSH/2.0", "Claude-User/1.0 (+https://example.com)"])
def test_src_r3_every_name_that_counts(net, name):
    others = "".join(f"User-agent: {n}\nAllow: /\n\n" for n in ("fsh", "*", "Claude-User", "ChatGPT-User") if n.lower() != name.lower().split("/")[0])
    net.robots = lambda r: httpx.Response(200, text=f"{others}User-agent: {name}\nDisallow: /private\n")
    net.answer(lambda r: page())
    assert refusal("https://site.example/private/1").code == "URL_REFUSED" and net.pages == []
    assert http.get(None, "https://site.example/public").text == "a page"


def test_src_r3_other_names_do_not_count(net):
    net.robots = lambda r: httpx.Response(200, text="User-agent: GPTBot\nUser-agent: ClaudeBot\nDisallow: /\n\nUser-agent: *\nDisallow:\n")
    net.answer(lambda r: page())
    assert http.get(None, ANYWHERE).text == "a page"


def test_src_r3_asked_first_and_kept_24_h(net):
    net.answer(lambda r: page())
    http.get(None, ANYWHERE)
    asked = net.clock.now - 5  # the page came one gap later
    assert net.urls == ["https://site.example/robots.txt", ANYWHERE]
    net.clock.now = asked + 86400 - 0.001
    http.get(None, ANYWHERE)
    assert net.urls[2:] == [ANYWHERE]
    net.clock.now = asked + 86400
    http.get(None, ANYWHERE)
    assert net.urls[3:] == ["https://site.example/robots.txt", ANYWHERE]
    http.get(None, "http://site.example/")  # another origin has a robots.txt of its own
    assert net.urls[5:] == ["http://site.example/robots.txt", "http://site.example/"]


def test_src_r3_no_answer_is_asked_again_after_an_hour(net):
    net.robots = lambda r: httpx.Response(503)
    e = refusal(ANYWHERE)
    assert "HTTP 503" in e.message and 3500 < e.retry_after_sec <= 3600 and len(net.urls) == 3
    refusal(ANYWHERE)
    assert len(net.urls) == 3
    net.robots = lambda r: httpx.Response(404)
    net.answer(lambda r: page())
    net.clock.now += 3600
    assert http.get(None, ANYWHERE).text == "a page"


def test_src_r3_redirects_of_robots_txt(net):
    def of(r):
        n = int(r.url.params.get("n", 0))
        return httpx.Response(200, text=CLOSED) if n == steps else httpx.Response(302, headers={"location": f"/robots.txt?n={n + 1}"})
    net.answer(of)
    net.robots = of
    steps = 5
    assert "closes this path" in refusal("https://five.example/").message
    steps = 6
    assert "gave no answer" in refusal("https://six.example/").message
    for there in ("https://x.com/robots.txt", "http://10.0.0.5/robots.txt", "http://site.example/robots.txt"):  # a warning, a private address, no encryption
        host = f"{abs(hash(there))}.example"
        net.robots = lambda r: httpx.Response(301, headers={"location": there})
        assert "gave no answer" in refusal(f"https://{host}/").message
    assert not any("x.com" in u or "10.0.0.5" in u for u in net.urls)


def test_src_r3_groups_and_the_longest_match():
    def closed(text: str, *paths: str) -> list[bool]:
        rules = robots.read(text.encode())
        return [robots.closed_for(rules, p) is not None for p in paths]
    assert closed("user-AGENT : *\r\ndisallow : /a # why\r\nAllow: /a/b\r\n", "/", "/a", "/ab", "/a/b", "/a/bc") == [False, True, True, False, False]
    assert closed("User-agent: *\nDisallow: /p\nAllow: /p\n", "/p") == [False]  # equal length: the one that allows
    assert closed("User-agent: *\nDisallow: /*.pdf$\nDisallow: /q?*x=1\n", "/a.pdf", "/a.pdf?x", "/q?y=2&x=1", "/q") == [True, False, True, False]
    assert closed("User-agent: *\nDisallow: /*a*a*a*a*a*a*b\n", "/" + "a" * 5000) == [False]  # no pattern takes long
    assert closed("User-agent: *\nDisallow: /a\n\nUser-agent: other\nDisallow: /b\n\nUser-agent: *\nDisallow: /c\n", "/a", "/b", "/c") == [True, False, True]
    assert closed("User-agent: x\nUser-agent: fsh\nDisallow: /a\n", "/a") == [True] and closed("Disallow: /a\n", "/a") == [False]
    assert closed("User-agent: *\nDisallow: /%7Ejoe/é\n", "/~joe/%C3%A9", "/%7ejoe/%c3%a9x") == [True, True]
    assert closed("\ufeffUser-agent: *\nCrawl-delay: 9\nSitemap: https://a.example/s\nDisallow: /\n", "/x", "/robots.txt") == [True, False]
    assert closed("User-agent: fsh\nAllow: /\n\nUser-agent: *\nDisallow: /\n", "/x") == [True]  # what closes it for everybody counts too
    long = "User-agent: *\n" + "Allow: /ok\n" * 60000
    assert len(long) > robots.SIZE and closed(long + "Disallow: /late\n", "/late") == [False] and closed("User-agent: *\nDisallow: /early\n" + long, "/early") == [True]


# --- SRC-R4: a source that refuses ------------------------------------------------------------------------

@pytest.mark.parametrize("status", [401, 403, 451])
def test_src_r4_closed_for_24_h_after_a_refusal(net, status):
    net.answer(lambda r: httpx.Response(status))
    e = refusal(ANYWHERE)
    when = net.clock.now
    assert (e.code, e.retry_after_sec, EXIT_CODES[e.code]) == ("LOGIN_REQUIRED", 86400, 3) and net.pages == [ANYWHERE]  # not asked again
    net.answer(lambda r: page())
    for seconds in (0, 86400 - 60, 86400 - 0.001):
        net.clock.now = when + seconds
        assert refusal("https://site.example/other").code == "LOGIN_REQUIRED"
    net.clock.now = when - 3600  # a clock set back opens nothing, and closes it for no more than 24 hours from then
    assert refusal(ANYWHERE).retry_after_sec == 86400
    assert net.pages == [ANYWHERE]
    net.clock.now = when + 86400
    assert http.get(None, ANYWHERE).text == "a page"


def test_src_r4_only_that_source(net):
    net.answer(lambda r: httpx.Response(403) if r.url.host == "api.github.com" else page())
    assert refusal("https://api.github.com/x", "github").code == "LOGIN_REQUIRED"
    asked = len(net.urls)
    assert refusal("https://raw.githubusercontent.com/x", "github").code == "LOGIN_REQUIRED" and len(net.urls) == asked  # every host of it
    assert http.get(None, ANYWHERE).text == http.get(None, "https://other.example/").text == "a page"
    net.robots = lambda r: httpx.Response(403)  # to robots.txt this is an answer like 404
    assert http.get(None, "https://third.example/").text == "a page"


# --- SRC-R5: sites with a warning -------------------------------------------------------------------------

OWN = [(e.name, h) for e in sources.entries().values() if e.own for h in e.all_hosts]


def test_src_r5_every_host_of_every_site_with_a_warning(net):
    assert len({name for name, _ in OWN}) == 18
    for name, host in OWN:
        for h in (host, f"www.{host}", f"a.b.{host}", host.upper(), f"{host}."):
            for at in (f"https://{h}/x", f"http://{h}/robots.txt"):
                e = refusal(at)
                assert e.code == "URL_REFUSED" and (name in e.message or "localhost" in host), at
    for host in ("notx.com", "x.com.example", "x.community"):  # these belong to somebody else
        assert sources.place(sources.address(f"https://{host}/")).key == f"page:{host}"
    assert net.urls == []
    for name, host in OWN:  # also where the name alone is asked for, whatever the scheme
        with pytest.raises(CliError, match=name):
            sources.place(Address("https", host, "/"))


def test_src_r5_also_not_by_a_redirect(net):
    net.answer(lambda r: httpx.Response(302, headers={"location": to}) if r.url.path == "/feed" else page("the file"))
    to = "https://files.example/feed.xml"
    assert http.get(None, "https://blog.example/feed").text == "the file"
    for to in ("https://x.com/a", "//X.com./a", "https://t.co/a", "https://pbs.twimg.com/a.png", "https://www.redd.it/"):
        assert refusal("https://blog.example/feed").code == "URL_REFUSED"
    assert {httpx.URL(u).host for u in net.urls} == {"blog.example", "files.example"}


def test_src_r5_a_listed_host_is_never_a_page(net):
    net.answer(lambda r: page())
    assert "belongs to the entry `arxiv`" in refusal("https://arxiv.org/abs/1", "page").message and net.urls == []
    assert http.get(None, "https://arxiv.org/abs/1").text == "a page" and _used("arxiv") == 2  # it counts for arXiv


def test_src_r5_pictures_audio_and_skills(net, tmp_path, monkeypatch):
    from fsh.core import media, skill_install, transcribe
    monkeypatch.setenv("FSH_HOME", str(tmp_path / "home"))
    for ask in (lambda u: media.download_image(u, "sources"), transcribe.download_audio, lambda u: skill_install.fetch(f"{u}#.zip" if "?" in u else f"{u}/SKILL.md")):
        for url in ("https://pbs.twimg.com/a.png", "https://www.youtube.com/watch?v=1", "http://10.0.0.5/a", "http://127.0.0.1:9878/a"):
            with pytest.raises(CliError) as e:
                ask(url)
            assert e.value.code == "URL_REFUSED"
    assert net.urls == []


# --- SRC-R6: only public addresses ------------------------------------------------------------------------

NOT_PUBLIC = ["127.0.0.1", "127.9.9.9", "10.0.0.5", "172.16.0.1", "172.31.255.255", "192.168.1.1", "169.254.169.254", "100.64.0.1", "100.127.255.255", "0.0.0.0", "192.0.0.1", "192.0.2.1",
              "198.18.0.1", "203.0.113.7", "224.0.0.1", "240.0.0.1", "255.255.255.255", "192.88.99.1", "::", "::1", "fe80::1", "fc00::1", "fd12::1", "ff02::1", "fec0::1", "2001:db8::1", "2001::1", "2002:a00:5::",
              "::ffff:10.0.0.5", "::ffff:127.0.0.1", "64:ff9b::a00:5", "64:ff9b:1::1", "::10.0.0.5", "fe80::1%eth0", "site.example", ""]
WRITTEN = ["http://2130706433/", "http://0x7f000001/", "http://0x7f.1/", "http://0177.0.0.1/", "http://127.1/", "http://127.0.0.1./", "http://user@site.example/", "http://user:pw@site.example/", "http://site.example:8080/",
           "https://site.example:80/", "http://localhost/", "http://a.localhost/", "http://printer.local/", "http://intranet/", "file:///etc/passwd", "ftp://site.example/", "gopher://site.example/", "javascript:alert(1)",
           "http://site.example\\@10.0.0.5/", "http://site.example\n.x/", "http:///x", "https://", "", "site.example", "http://[::1]/", "http://[::ffff:10.0.0.5]/", "http://①②⑦.0.0.1/", "http://%31%32%37.0.0.1/", "http://a..example/"]


def test_src_r6_every_kind_of_address(net):
    for ip in NOT_PUBLIC:
        assert not sources.public(ip), ip
    for ip in ("93.184.216.34", "8.8.8.8", "172.32.0.1", "100.128.0.1", "2606:4700::1111", "::ffff:8.8.8.8", "64:ff9b::808:808"):
        assert sources.public(ip), ip
    for url in [*WRITTEN, "http://127.0.0.1:9878/", "http://10.0.0.5/"]:
        assert refusal(url).code == "URL_REFUSED", url
    assert net.urls == []
    net.answer(lambda r: page())
    for url, at in {"https://www.bis.org/": "https://www.bis.org/", "HTTPS://Site.Example.:443/A b?ü#x": "https://site.example/A%20b?%C3%BC", "http://bücher.example": "http://xn--bcher-kva.example/", "http://8.8.8.8/": "http://8.8.8.8/"}.items():
        http.get(None, url)
        assert net.urls[-1] == at


class Door:
    """A server on this computer. `door.open(monkeypatch)` lets the client reach it by any name: a replaced function, no setting."""

    def __init__(self, answer: bytes) -> None:
        self.answer, self.heard = answer, []
        self.socket = socket.create_server(("127.0.0.1", 0))
        self.port = self.socket.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self) -> None:
        while True:
            try:
                s, _ = self.socket.accept()
            except OSError:
                return
            with s:
                s.settimeout(5)
                try:
                    self.heard.append(s.recv(65536))
                    s.sendall(self.answer)
                except OSError:
                    pass

    def open(self, monkeypatch) -> None:
        monkeypatch.setattr(http, "public_addresses", lambda host, port: [("127.0.0.1", self.port)])


@pytest.fixture
def door():
    made = []

    def make(answer: bytes = b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok") -> Door:
        made.append(Door(answer))
        return made[-1]
    yield make
    for d in made:
        d.socket.close()


def test_src_r6_the_address_that_is_connected_to(clock, user_home, monkeypatch, door):
    """A name that leads into the own network is refused by the number it leads to, however often it changes its answer."""
    local = door()
    asked, tried = [], []
    answers = iter([["10.0.0.5"], ["127.0.0.1", "::1"], ["93.184.216.34", "127.0.0.1"], ["127.0.0.1"]])

    def look_up(host, port, **_):
        asked.append(host)
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, local.port)) for ip in next(answers)]

    def connect(self, ip, port, *_a, **_k):
        tried.append(ip)
        raise httpcore.ConnectError("not in a test")
    monkeypatch.setattr(socket, "getaddrinfo", look_up)
    monkeypatch.setattr(httpcore.SyncBackend, "connect_tcp", connect)
    for host in ("a.example", "b.example"):
        assert refusal(f"http://{host}/").code == "URL_REFUSED" and tried == []
    sources.keep_robots("http://c.example", 404, {})
    assert refusal("http://c.example/", retries=0).code == "RATE_LIMITED" and tried == ["93.184.216.34"]  # only the public one of its two
    assert refusal("http://c.example/", retries=0).code == "URL_REFUSED" and tried == ["93.184.216.34"]  # a later answer is judged anew
    assert asked == ["a.example", "b.example", "c.example", "c.example"] and local.heard == []


def test_src_r6_also_after_a_redirect(net):
    for to in ("http://127.0.0.1:9878/", "http://10.0.0.5/", "https://[::1]/", "http://2130706433/", "https://user@site.example/", "ftp://site.example/", "https://site.example:8443/"):
        net.answer(lambda r: httpx.Response(302, headers={"location": to}))
        assert refusal(ANYWHERE).code == "URL_REFUSED"
    assert set(net.pages) == {ANYWHERE}


# --- the client itself ------------------------------------------------------------------------------------

def test_a_request_carries_the_name_of_fsh_and_nothing_of_the_user(clock, user_home, monkeypatch, door):
    """No proxy, no login from ~/.netrc, no key, no cookie; the certificate is asked for by name."""
    d = door(b"HTTP/1.1 200 OK\r\nSet-Cookie: a=b\r\nContent-Length: 2\r\n\r\nok")
    d.open(monkeypatch)
    (user_home / ".netrc").write_text("machine site.example login planted-name password planted-word\n")
    planted = {n: "planted-key" for n in ("GITHUB_TOKEN", "STACKEXCHANGE_KEY", "OPENALEX_MAILTO")}
    for n, v in {**planted, **{n: "http://planted-proxy.invalid:1" for n in ("http_proxy", "HTTPS_PROXY", "ALL_PROXY", "FSH_PROXY")}, "SSLKEYLOGFILE": str(user_home / "keys")}.items():
        monkeypatch.setenv(n, v)
    for _ in range(2):
        r = http.get(None, "http://site.example/a?b=c", params={"d": "e"})
    assert r.text == "ok" and "set-cookie" not in r.headers
    robots_txt, first, second = d.heard
    assert first == second == (f"GET /a?b=c&d=e HTTP/1.1\r\nHost: site.example\r\nUser-Agent: {http.USER_AGENT}\r\nAccept: {http.ACCEPT}\r\nAccept-Encoding: gzip\r\nConnection: close\r\n\r\n").encode()
    assert robots_txt.startswith(b"GET /robots.txt HTTP/1.1\r\nHost: site.example\r\n") and b"planted" not in b"".join(d.heard)
    hello = door(b"this is not TLS")
    hello.open(monkeypatch)
    sources.keep_robots("https://name.example", 404, {})
    assert refusal("https://name.example/", retries=0).code == "RATE_LIMITED" and b"name.example" in hello.heard[0] and not (user_home / "keys").exists()
    import ssl
    assert http._tls().check_hostname and http._tls().verify_mode == ssl.CERT_REQUIRED


def test_the_keys_of_earlier_versions_are_ignored_by_every_reader(net, repo, monkeypatch):
    from fsh.adapters import github, research, stackexchange
    from fsh.core import skill_install
    for n in ("GITHUB_TOKEN", "STACKEXCHANGE_KEY", "OPENALEX_MAILTO"):
        monkeypatch.setenv(n, "planted-key")
    net.answer(lambda r: httpx.Response(200, json={"items": [], "results": []}))
    github.GitHub().search("x")
    stackexchange.StackExchange().search("x")
    research.Research().search("x")
    skill_install.gh_get("/repos/o/r")
    assert len(net.pages) == 4 and all("planted" not in f"{r.url} {dict(r.headers)} {r.content!r}" for r in net.asked)
    net.answer(lambda r: httpx.Response(200, json={"items": [], "quota_remaining": 1}))
    e = pytest.raises(CliError, stackexchange.StackExchange().search, "x").value
    assert "KEY" not in f"{e.message}{e.hint}"


def test_redirects_have_an_end_and_never_lose_the_encryption(net):
    net.answer(lambda r: httpx.Response(302, headers={"location": f"https://site.example/{int(r.url.path[1:]) + 1}"}))
    assert "more than 10 times" in refusal("https://site.example/0").message and len(net.pages) == 11
    net.answer(lambda r: httpx.Response(301, headers={"location": "http://site.example/x"}))
    assert "without encryption" in refusal(ANYWHERE).message
    net.answer(lambda r: httpx.Response(301, headers={"location": ANYWHERE}) if r.url.scheme == "http" else page())
    assert http.get(None, "http://site.example/x").text == "a page"


def test_each_hop_asks_the_same_questions(net):
    """robots.txt, the gap and the day of the source the redirect leads to."""
    net.robots = lambda r: httpx.Response(200, text=CLOSED if r.url.host == "closed.example" else "")
    net.answer(lambda r: httpx.Response(302, headers={"location": to}) if r.url.host == "site.example" else page())
    to = "https://closed.example/x"
    assert "robots.txt" in refusal(ANYWHERE).message and net.pages == [ANYWHERE]
    to = "https://arxiv.org/abs/1"
    http.get(None, ANYWHERE)
    assert _used("arxiv") == 2


@pytest.mark.parametrize("damage", ["garbage", "folder", "link", "open to others", "no folder"])
def test_without_its_counts_no_request_goes_out(net, damage):
    path = sources.counts_file()
    net.answer(lambda r: page())
    http.get(None, ANYWHERE)
    before = len(net.urls)
    if damage == "garbage":
        path.write_bytes(b"not a database" * 500)
    elif damage == "open to others":
        path.chmod(0o644)
    else:
        path.unlink()
        if damage == "folder":
            path.mkdir()
        elif damage == "link":
            (path.parent / "elsewhere").write_bytes(b"")
            path.symlink_to(path.parent / "elsewhere")
        else:
            path.parent.rmdir()
            path.parent.write_text("a file")
    e = refusal(ANYWHERE)
    assert e.code == "CONFLICT" and str(path.parent) in e.message and len(net.urls) == before


def test_the_counts_do_not_depend_on_a_home_folder_or_a_database(net, tmp_path, monkeypatch):
    net.answer(lambda r: page())
    for home in ("one", "two"):
        monkeypatch.setenv("FSH_HOME", str(tmp_path / home))
        http.get(None, ANYWHERE)
    assert _used("page:site.example") == 3 and sources.counts_file().stat().st_mode & 0o777 == 0o600 and sources.counts_file().parent.stat().st_mode & 0o777 == 0o700
    assert not (tmp_path / "one").exists()


def test_what_comes_back(clock, user_home, monkeypatch, door):
    import gzip
    import io
    sources.keep_robots("http://site.example", 404, {})

    def of(head: bytes, body: bytes, **how):
        door(b"HTTP/1.1 " + head + b"\r\nConnection: close\r\n\r\n" + body).open(monkeypatch)
        return http.get(None, "http://site.example/", retries=0, **how)
    assert of(b"200 OK\r\nContent-Encoding: gzip\r\nContent-Type: text/plain; charset=utf-8", gzip.compress("grün".encode() * 1000)).text == "grün" * 1000
    with pytest.raises(CliError, match="larger than"):  # a small file that unpacks to a large one
        of(b"200 OK\r\nContent-Encoding: gzip", gzip.compress(bytes(3 * http.MB)), limit=http.MB)
    with pytest.raises(CliError, match="did not answer"):
        of(b"200 OK\r\nContent-Encoding: gzip", gzip.compress(b"x" * 1000)[:-9])
    with pytest.raises(CliError, match="did not answer"):
        of(b"200 OK\r\nContent-Encoding: br", b"x")
    file = io.BytesIO()
    assert of(b"200 OK", b"x" * 100_000, into=file).content == b"" and file.getvalue() == b"x" * 100_000
    for status, code in ((404, "NOT_FOUND"), (410, "GONE"), (429, "RATE_LIMITED"), (418, "RATE_LIMITED")):
        with pytest.raises(CliError) as e:
            of(f"{status} No".encode(), b"")
        assert e.value.code == code


def test_no_error_text_proposes_a_way_around(net):
    import inspect
    import re
    for module in (http, sources, budgets):
        assert not re.search(r"proxy=|vpn|user.agent.*instead|set [A-Z_]+_(KEY|TOKEN)", inspect.getsource(module), re.I)


def test_used_up_sources_are_named_to_the_queue(net, conn):
    assert not budgets.exhausted(conn, "github") and not sources.counts_file().exists()  # looking writes nothing
    where = Place("github", sources.entries()["github"].fast)
    for _ in range(60):
        http.turn(where)
    assert budgets.exhausted(conn, "github") and not budgets.exhausted(conn, "arxiv") and not budgets.exhausted(conn, "web") and not budgets.exhausted(conn, "youtube")
    net.clock.now += 3600
    assert not budgets.exhausted(conn, "github")


def test_saved_requests_answers():
    with limits_adapter.requests() as real:
        for case, expected in saved.answers("requests"):
            assert (got := real(case)) == expected, f"{case}, expected {expected}, got {got}. {saved.ADVICE}"


# --- the guard of the tests -------------------------------------------------------------------------------

def test_the_guard_bites(tmp_path):
    from tests.conftest import left_this_machine
    with pytest.raises(PermissionError):
        socket.create_connection(("93.184.216.34", 80), timeout=1)
    with pytest.raises(PermissionError):
        socket.getaddrinfo("site.example", 443)
    with pytest.raises(PermissionError), socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.sendto(b"x", ("8.8.8.8", 53))
    child = subprocess.run([sys.executable, "-c", "import socket; socket.create_connection(('site.example', 80))"], capture_output=True, text=True)
    assert "may not leave this machine" in child.stderr
    assert len(left_this_machine()) == 4
    socket.create_server(("127.0.0.1", 0)).close()


def test_the_client_without_the_replaced_functions_meets_the_guard(clock, user_home):
    from tests.conftest import left_this_machine
    assert pytest.raises(CliError, http.get, None, "http://site.example/").value.code == "RATE_LIMITED"
    assert "socket.getaddrinfo 'site.example'" in left_this_machine()[0]
