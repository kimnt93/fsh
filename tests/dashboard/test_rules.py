"""The rules DSH-R1 to DSH-R5, DSH-R7 and DSH-R11 on the real server, asked over a real connection. The store is invented, and every word that the browser has read is a
planted one."""

from __future__ import annotations

import json
import os
import re
import signal
import threading
import time
from pathlib import Path
from urllib.parse import quote, urlencode

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from fsh import commands, daemon
from fsh.commands import daemon as server
from fsh.commands import dashboard
from fsh.core.db import connect
from fsh.core.output import CliError
from fsh.run import READS, Ctx, run
from tests import stores
from tests.dashboard.serving import SMALL_PAGE, Client, Served, free_port, page, without_time
from tests.integration.daemon_home import Home
from tests.integration.terminal import Terminal
from tests.integration.test_answer_rules import LEFT_OPEN, PEOPLE, proposed, unanswered
from tests.integration.test_kb_answers import state
from tests.integration.test_text_lock import OPEN, READ, WHO, WORDS, Asked, World, plant

CASES = int(os.environ.get("LOGIC_CASES", "100"))
PLANTED = [w[:8].encode() for w in WORDS.values()]
# For every name of the list a question with an answer, and with each value that it knows.
ASKED: dict[str, list[dict[str, str]]] = {
    "stats": [{}], "runs": [{}], "gaps": [{}], "queue": [{}], "people": [{}],
    "search": [{"q": "rates"}, {"q": "plant00q"}, {"q": "rates bonds", "types": "contents"}, {"q": "rates", "types": "cards", "kind": "rule", "category": "trade_management", "evidence-min": "claimed", "min-persons": "1", "limit": "20"}],
    "card": [{"id": "1"}, {"id": "2"}], "timeline": [{"node": "card:2"}, {"node": f"person:{WHO}"}, {"node": f"content:{READ}"}],
    "graph": [{"node": "card:2", "depth": "2"}, {"node": f"person:{WHO}", "depth": "1", "limit": "500"}, {"node": "term:breakout", "from": "2020-01-01", "to": "2026-12-20"}, {"node": f"content:{READ}"}],
    "person": [{"id": WHO}], "cards-of": [{"id": WHO}], "rulebook": [{"id": WHO}],
    "questions": [{}, {"status": "owner", "person": WHO, "limit": "1"}, {"status": "settled"}, {"status": "owner", "blind": "yes"}, {"status": "owner", "blind": "yes", "person": WHO, "limit": "200"}, {"status": "settled", "by": "owner", "limit": "200"}], "contradictions": [{}, {"status": "any", "card": "2", "limit": "20"}],
    "samples": [{}, {"status": "open", "limit": "200"}, {"status": "settled", "limit": "200"}], "improvement": [{}], "helper": [{}], "sites": [{}], "sessions": [{}],
}
NAMES = [*dashboard.QUESTIONS, *dashboard.OWN]


def ctx(home: Path, caller: str = "person") -> Ctx:
    return Ctx(str(home / "knowledge.db"), str(home), str(home), "hashing", "", None, False, 0, "", None, caller)


@pytest.fixture
def home(tmp_path, monkeypatch):
    """The store of the lock: one text that the browser has read, one that it has not, a card of each. And `HOME`, for what a command finds without the store."""
    folder = tmp_path / "home"
    for name in ("HOME", "FSH_HOME", "XDG_STATE_HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME"):
        monkeypatch.setenv(name, str(folder))
    monkeypatch.setenv("FSH_EMBED_PROVIDER", "hashing")
    w = World(folder / "knowledge.db")
    plant(w.db, WORDS)
    yield folder
    w.db.close()


@pytest.fixture
def served(home, tmp_path):
    with Served(ctx(home), tmp_path / "page") as s:
        yield s


def holds_a_word(body: bytes) -> bool:
    return any(w in body for w in PLANTED) or b"rates" in body


@pytest.fixture
def ran(monkeypatch) -> list[list[str]]:
    """Every command that a request has started."""
    seen: list[list[str]] = []
    monkeypatch.setattr("fsh.run.run", lambda argv, c, _run=run: seen.append(argv) or _run(argv, c))
    monkeypatch.setattr(daemon, "ask", lambda argv, c, gone=None: seen.append(argv))
    monkeypatch.setattr(dashboard, "OWN", {k: (c, lambda who, k=k, f=f: seen.append([k]) or f(who)) for k, (c, f) in dashboard.OWN.items()})
    return seen


# --- DSH-R1 ---------------------------------------------------------------------------------------------------------------

def leaves(parser, path=()) -> list[str]:
    subs = [a for a in parser._actions if type(a).__name__ == "_SubParsersAction"]
    return [n for a in subs for k, p in a.choices.items() for n in leaves(p, (*path, k))] if subs else [" ".join(path)]


def test_the_list_holds_reading_commands_alone():
    assert set(ASKED) == set(NAMES), "a new name needs a line in ASKED"
    for name, q in dashboard.QUESTIONS.items():
        words = [w for w in q.words if not w.startswith("--")]
        assert tuple(words) in READS or tuple(w.replace("rulebook", "skill") for w in words) in READS, name


def test_dsh_r1_a_name_that_is_not_in_the_list_runs_nothing(served, ran):
    every_command = {n for leaf in leaves(commands.whole_parser(118)) for n in (leaf, leaf.replace(" ", "-"), leaf.replace(" ", "/"), leaf.split(" ")[0])}
    others = ["forget", "query", "query?sql=DELETE%20FROM%20persons", "", "/", "card/", "card/1", "Card", "CARD", "card%20get", "%63ard", "card;stats", "card,stats", "../api/card", "./card", "..%2fcard", "card%00", "card#x", "open", "site", "export", "agent", "persons"]
    for name in sorted((every_command | set(others)) - set(NAMES)):
        assert served.get(f"/api/{quote(name, safe='/?=%;,.#')}").status == 404, name
    for name, values in ASKED.items():
        for method in ("POST", "PUT", "DELETE", "PATCH", "OPTIONS", "HEAD", "TRACE", "CONNECT", "get", "BREW"):
            said = served.send(served.raw(f"/api/{name}?{urlencode(values[0])}", method=method))
            assert said.split(b" ")[1] == (b"501" if method in ("get", "BREW") else b"405"), (name, method)
    assert ran == []
    for name, values in ASKED.items():
        assert served.ask(name, **values[0]).status == 200 and len(ran) >= 1, name
        ran.clear()


def test_dsh_r1_all_requests_together_change_nothing(home, served, tmp_path):
    before = state(home)
    for name, questions in ASKED.items():
        for values in questions:
            assert served.ask(name, **values).status == 200, (name, values)
            assert served.get(f"/api/{name}?{urlencode(values)}", key="guessed").status == 403
            assert served.get(f"/api/{name}?{urlencode({**values, 'x': '1'})}").status == 400
        assert served.get(f"/api/{name}", method="POST").status == 405
    for name in ("forget", "query", "card/1"):
        assert served.get(f"/api/{name}").status == 404
    assert served.open(served.code()).status == 200 and served.open("guessed").status == 403
    assert served.get("/").status == 200
    assert state(home) == before


def test_nor_do_they_when_the_helper_answers(monkeypatch, tmp_path):
    monkeypatch.setenv("FSH_NO_DAEMON", "0")
    monkeypatch.delenv("FINSOCNET_ROOT")  # an old setting: with it no command asks the helper
    monkeypatch.setattr("fsh.run.run", lambda argv, c: pytest.fail(f"the helper did not answer {argv}"))
    h = Home("review").up()
    try:
        before = {k: v for k, v in state(Path(h.home)).items() if "/run/" not in k}
        with stores.meant(h.db), Served(h.ctx(caller="person"), tmp_path / "page") as s:
            for name, values in {"stats": {}, "people": {}, "search": {"q": "breakout"}, "card": {"id": "1"}, "person": {"id": "example-swing-trader"}, "questions": {}, "contradictions": {}}.items():
                assert s.ask(name, **values).status == 200, name
        assert {k: v for k, v in state(Path(h.home)).items() if "/run/" not in k} == before
    finally:
        h.close()


# --- DSH-R2 ---------------------------------------------------------------------------------------------------------------

def test_dsh_r2_only_its_own_address_is_answered(served, ran):
    own, port = served.server.address, served.port
    wrong = [f"evil.test:{port}", f"127.0.0.1:{port + 1}", f"127.0.0.1.evil.test:{port}", f"127.0.0.1:{port}.evil.test", f"127.0.0.1:{port}0", "127.0.0.1", "127.0.0.1:", f"localhost:{port}", f"127.1:{port}", f"[::1]:{port}", f"0.0.0.0:{port}", f"127.0.0.1:{port}@evil.test",
             f"http://{own}", f"{own}, {own}", f"{own} x", f"127.0.0.1:0{port}", "é", " "]
    code = served.code()
    paths = [("GET", f"/api/{name}?{urlencode(v[0])}") for name, v in ASKED.items()] + [("GET", "/"), ("GET", "/assets/page.js"), ("POST", "/api/open"), ("DELETE", "/api/card")]
    for method, path in paths:
        for host in (wrong if path.startswith("/api/card?") or path in ("/", "/api/open") else [f"evil.test:{port}", None]):
            said = served.get(path, method=method, host=host, more=f"X-Fsh-Code: {code}\r\n")
            assert said.status == 421 and not holds_a_word(said.body) and b"<" not in said.body, (path, host)
        said = served.get(path, method=method, host=None, more=f"X-Fsh-Code: {code}\r\n")
        assert said.status == 421, "no host"
        for two in (f"Host: {own}\r\nHost: {own}\r\n", f"Host: {own}\r\nhost: evil.test\r\n", f"Host: evil.test\r\nHost: {own}\r\n"):
            assert served.get(path, method=method, host=None, more=two + f"X-Fsh-Code: {code}\r\n").status == 421, "two of them"
    assert ran == []
    assert served.open(code).status == 200, "a foreign name does not use the code up"


# --- DSH-R3 ---------------------------------------------------------------------------------------------------------------

def test_dsh_r3_every_question_asks_for_the_key(served, ran, home, tmp_path):
    with Served(ctx(home), tmp_path / "page") as before:
        old = before.key
    assert old != served.key and len(served.key) >= 40
    guessed = [None, "guessed", old, served.key[:-1], served.key + "x", served.key.swapcase(), "é" * 43, "\x7f", f'"{served.key}"', f"{served.key}, {served.key}"]
    for name, questions in ASKED.items():
        path = f"/api/{name}?{urlencode(questions[0])}"
        for key in guessed:
            said = served.get(path, key=key)
            assert said.status == 403 and said.code == "LOGIN_REQUIRED" and not holds_a_word(said.body), (name, key)
        for more in (f"X-Fsh-Key: {served.key}\r\nX-Fsh-Key: {served.key}\r\n", f"X-Fsh-Key: {served.key}\r\nx-fsh-key: guessed\r\n", "X-Fsh-Key:\r\n", f"Cookie: X-Fsh-Key={served.key}\r\n", f"Authorization: Bearer {served.key}\r\n"):
            assert served.get(path, key=None, more=more).status == 403, (name, more)
        assert served.get(f"{path}&key={served.key}", key=None).status == 403
    assert ran == [] and served.get("/api/forget", key=None).status == 403, "without the key it does not even say which names there are"


@settings(max_examples=min(CASES, 300), deadline=None)
@given(key=st.text(st.characters(min_codepoint=0x20, max_codepoint=0xFF, exclude_characters="\x7f"), max_size=60))
def test_no_other_key_is_ever_the_same(key):
    assert not dashboard._same([key], "0123456789012345678901234567890123456789abc") and not dashboard._same([], key) and not dashboard._same(None, key)
    assert dashboard._same(["abc"], "abc") and not dashboard._same(["abc", "abc"], "abc")


# --- DSH-R4 ---------------------------------------------------------------------------------------------------------------

def test_dsh_r4_one_of_many_at_once_gets_the_key(served):
    for _ in range(max(10, CASES // 20)):
        code, together, got = served.code(), threading.Barrier(8), []

        def use() -> None:
            together.wait()
            got.append(served.open(code))

        threads = [threading.Thread(target=use) for _ in range(8)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        assert sorted(s.status for s in got) == [200] + [403] * 7
        assert [json.loads(s.body) for s in got if s.status == 200] == [{"key": served.key}]
        assert all(served.key.encode() not in s.body for s in got if s.status != 200)


def test_dsh_r4_the_code_is_gone_before_the_answer(served):
    code = served.code()
    assert served.server.open([code]) == served.key
    assert served.server._code is None and served.server.open([code]) is None  # nothing has been sent to anybody yet
    code = served.code()
    with served.connect() as s:  # one that takes the code and leaves without the answer
        s.sendall(served.raw("/api/open", method="POST", key=None, more=f"X-Fsh-Code: {code}\r\n"))
        assert s.recv(1)
    assert served.open(code).status == 403
    older, newer = served.code(), served.code()
    assert served.open(older).status == 403 and served.open(newer).status == 200, "a new link ends the one before"
    for wrong in ("", "é", "x" * 43):
        code = served.code()
        assert served.open(wrong).status == 403 and served.open(code).status == 200, "a wrong one does not use the right one up"
    code = served.code()
    assert served.get(f"/api/open?code={code}", method="POST", key=None).status == 403, "it counts in the header alone: an address may stand in a log"
    assert served.get("/api/open", method="GET", key=None, more=f"X-Fsh-Code: {code}\r\n").status == 403 and served.open(code).status == 200


# --- DSH-R5 ---------------------------------------------------------------------------------------------------------------

REFUSED = [
    ("card", "id=1%20--history"), ("card", "id=--history"), ("card", "id=0"), ("card", "id=-1"), ("card", "id=1%0A"), ("card", "id=%D9%A1"), ("card", "id=" + "9" * 30), ("card", "id=1&id=2"), ("card", "id=1&id=1"), ("card", "id="), ("card", "id"), ("card", ""), ("card", "history=1&id=1"),
    ("card", "id=1&--history=1"), ("card", "id=1&"), ("card", "&id=1"), ("card", "=1"), ("card", "id=1&%69d=2"), ("card", "id=1%"), ("card", "id=%zz"), ("card", "id=1%00"), ("card", "ID=1"), ("card", "db=/etc/passwd&id=1"),
    ("person", "id=Ana"), ("person", "id=../x"), ("person", "id=a--b"), ("person", "id=-a"), ("person", "id=ana-example%0A"), ("person", "id=--db=x"), ("cards-of", "id=x%20y"), ("rulebook", "id=x&render=markdown"),
    ("search", "q=%ED%A0%80"), ("search", "q=%FF"), ("search", "q=a%00b"), ("search", "q="), ("search", "q=" + "a" * 501), ("search", "q=a&types=people"), ("search", "q=a&types=cards%2Ccontents"), ("search", "q=a&types=--db"), ("search", "q=a&limit=10000"), ("search", "q=a&limit=1.0"), ("search", "q=a&mode=semantic"), ("search", "limit=5"),
    ("graph", "node=card:x"), ("graph", "node=file:/etc/passwd"), ("graph", "node=card:1&depth=3"), ("graph", "node=card:1&from=2020-1-1"), ("graph", "node=card:1&from=2020-01-01%0A"), ("graph", "node=term:a%0Ab"), ("graph", "node=--db"), ("graph", "node=person:x&to=--db=x"),
    ("questions", "status=any"), ("questions", "status=open&person=X"), ("questions", "type=sample"), ("contradictions", "status=owner"), ("contradictions", "card=x"), ("stats", "support=1"), ("stats", "db=x"), ("people", "limit=1"), ("queue", "x"), ("samples", "status=owner"), ("samples", "by=agent"), ("improvement", "x=1"), ("helper", "x=1"), ("sites", "x=1"), ("sessions", "limit=5"),
]


@pytest.mark.parametrize(("name", "query"), REFUSED)
def test_dsh_r5_a_value_stays_a_value(served, ran, name, query):
    said = served.get(f"/api/{name}?{query}")
    assert said.status == 400 and said.code == "USAGE" and ran == [], said


def parsed(argv: list[str]) -> dict:
    return vars(commands.whole_parser(118).parse_args(argv))


@settings(max_examples=CASES, deadline=None)
@given(q=st.one_of(st.text(min_size=1, max_size=500), st.sampled_from(["--db=/etc/passwd", "--", "-h", "--help", "-", "--ui", "-- --db x", "@file", "a\n--db=x", "--limit=5"]), st.builds(lambda a, b: a + b, st.sampled_from(["-", "--", "--db=", "=", "&", "%"]), st.text(max_size=20))),
       node=st.text(min_size=1, max_size=60), more=st.sampled_from([{}, {"types": "cards"}, {"limit": "5", "min-persons": "2"}]))
def test_dsh_r5_the_command_gets_the_words_as_they_are(q, node, more):
    """Whatever the owner types: the command reads it as the words of the search, and every other setting is as when nothing special was typed."""
    try:
        argv = dashboard.command_of("search", urlencode({"q": q, **more}, errors="surrogatepass"))
    except CliError:
        assert not re.fullmatch("[^\0\ud800-\udfff]{1,500}", q)
        return
    plain = dashboard.command_of("search", urlencode({"q": "x", **more}))
    assert parsed(argv) == {**parsed(plain), "query": parsed(argv)["query"]}
    assert parsed(argv)["query"] in (q, [q])
    try:
        argv = dashboard.command_of("graph", urlencode({"node": f"term:{node}"}, errors="surrogatepass"))
    except CliError:
        return
    assert parsed(argv) == {**parsed(dashboard.command_of("graph", "node=term:x")), "node": f"term:{node}"}


def test_dsh_r5_what_looks_like_an_option_is_searched_for(served, home):
    for q in ("--db=/etc/passwd", "--history", "-h", "--", "--ui", "@/etc/passwd", "../../etc/passwd"):
        said = served.ask("search", q=q)
        assert said.status == 200 and said.data["query"] == q, q
    assert served.ask("search", q="rates\n--db=/etc/passwd").data["query"].startswith("rates")


def test_an_address_of_the_page_never_leads_to_a_file(served, home, tmp_path):
    (tmp_path / "secret.txt").write_text("a planted secret")
    index = served.get("/").body
    for path in ("/../secret.txt", "/..%2fsecret.txt", "//etc/passwd", "/assets/../../secret.txt", "/%2e%2e/secret.txt", f"/{tmp_path}/secret.txt", "/assets/", "/nothing"):
        said = served.get(path)
        assert said.status == 200 and said.body == index, path
    assert served.get("/assets/page.js").headers["content-type"].startswith("text/javascript")


# --- DSH-R7 ---------------------------------------------------------------------------------------------------------------

def test_dsh_r7_every_question_shows_what_its_owner_may_see(home, tmp_path):
    """The page gets the answer of the command, byte for byte, for a person and for an agent; and an agent gets no word that the browser has read."""
    hidden = {c: 0 for c in ("agent", "person")}
    for caller in hidden:
        with Served(ctx(home, caller), tmp_path / "page") as s:
            for name, questions in ASKED.items():
                for values in questions:
                    said = s.ask(name, **values)
                    assert said.status == 200 and said.headers["x-fsh-asks-as"] == caller, (name, values)
                    if caller == "agent" and values.get("types") == "contents":  # a hit in a text would say that a word stands there
                        answer = json.loads(said.body)
                        assert answer["data"]["results"] == [] and "the texts are locked" in answer["warnings"][0]
                    if caller == "agent" and name == "questions":  # the words of a text and whom they mean: it hears only how many wait
                        answer = json.loads(said.body)
                        assert answer["data"]["reviews"] == [] and "locked: a locked session answers these questions: `fsh agent people`" in answer["warnings"][0] and (answer["data"]["waiting"] is None) == ("person" in values)
                    body = said.body.replace(b"plant00q", b"") if values.get("q") == "plant00q" else said.body  # a search repeats what was typed
                    found = [w for w in PLANTED if w in body]
                    hidden[caller] += len(found)
                    assert caller == "person" or not found, (name, values, found)
                    if name in dashboard.QUESTIONS:
                        argv = dashboard.command_of(name, urlencode(values))
                        argv[1:1] = ["--mode=lexical"] if name == "search" else []  # as without a helper
                        same = run(argv, ctx(home, caller)._replace(now=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())))
                        assert without_time(said.body) == without_time(same.out.encode()), name
    assert hidden["person"] >= 5, "the owner reads the quotes"


def test_dsh_r7_two_stores_that_differ_in_the_hidden_words_alone_say_the_same(tmp_path, monkeypatch):
    """Order, counts and errors included: what an agent gets tells nothing of what it may not read."""
    monkeypatch.setenv("FSH_EMBED_PROVIDER", "hashing")
    pair = Asked(tmp_path)
    extra = {"search": [{"q": w} for w in ("plant00q", "crown00q", "middle", WORDS[("contents", "title")][:8] if ("contents", "title") in WORDS else "note")], "timeline": [{"node": "content:web:none"}], "card": [{"id": "99"}], "graph": [{"node": f"content:{OPEN}"}]}
    said = []
    for w in pair.worlds:
        with Served(ctx(w.home, "agent"), tmp_path / "page") as s:
            said.append({(name, urlencode(v)): (a.status, without_time(a.body).replace(str(w.home).encode(), b"")) for name, qs in ASKED.items() for v in [*qs, *extra.get(name, [])] if name != "helper" for a in [s.ask(name, **v)]})
    assert said[0] == said[1]


def without_proposals(body: bytes) -> object:
    said = json.loads(re.sub(rb"20\d\d-\d\d-\d\d[T ]\d\d:\d\d:\d\d", b"now", without_time(body)))  # the two stores are made one after the other
    for q in (said.get("data") or {}).get("reviews", []) if isinstance(said.get("data"), dict) else []:
        q.pop("proposal", None)
    return said


@pytest.mark.parametrize("caller", ["person", "agent"])
@pytest.mark.parametrize("answers, claim, account, sure", [
    ([("same", "ada-other")] * 5 + [("same", "ben-sample")], "ben-sample", "ben-sample", 0.9),
    ([("no-person", None)] * 4 + [("not-same", None)] * 2, "ada-example", None, 0.1),
    ([("same", "ada-example"), ("same", "ben-sample"), ("no-person", None), ("same", "ada-other"), ("new", None), ("no-person", None)], "ada-other", "ada-example", 0.5)])
def test_dsh_r11_no_question_of_the_page_tells_what_was_proposed(tmp_path, monkeypatch, caller, answers, claim, account, sure):
    """Two stores that differ in what an agent has proposed, and nothing else: every answer that the page gets is the same, but for `proposal`. The page asks for waiting
    questions with `blind` alone (`web/live/client.test.ts`)."""
    monkeypatch.setenv("FSH_EMBED_PROVIDER", "hashing")
    page(tmp_path / "page")
    said = []
    for i, told in enumerate(((LEFT_OPEN, "ada-example", None, "I leave it to the owner", 0.5), (answers, claim, account, "zebra crossing reason", sure))):
        folder = tmp_path / str(i)
        folder.mkdir()
        db = connect(folder / "knowledge.db")
        unanswered(db)
        proposed(db, *told, backwards=False)
        db.close()
        blind = [{"status": "owner", "blind": "yes", "limit": "200"}, {"status": "settled", "by": "owner", "limit": "200"}]
        questions = {**{name: [{}] for name in ("stats", "gaps", "queue", "people", "contradictions")}, "questions": [*blind, *({**blind[0], "person": who} for who in PEOPLE)], "card": [{"id": "1"}], "timeline": [{"node": "card:1"}, *({"node": f"person:{who}"} for who in PEOPLE)],
                     "graph": [{"node": f"person:{who}", "depth": "2"} for who in PEOPLE], "search": [{"q": "Ada Example"}, {"q": "ada_two"}, {"q": "zebra"}, {"q": "breakout"}], **{name: [{"id": who} for who in PEOPLE] for name in ("person", "cards-of", "rulebook")}, "runs": [{}], "samples": [{}, {"status": "settled"}]}
        assert set(questions) == set(dashboard.QUESTIONS)
        with Served(ctx(folder, caller), tmp_path / "page") as s:
            said.append({(name, urlencode(v)): (a.status, without_proposals(a.body)) for name, qs in questions.items() for v in qs for a in [s.ask(name, **v)]})
    assert said[0] == said[1]
    waits = said[0]["questions", "status=owner&blind=yes&limit=200"]
    assert waits[0] == 200 and len(waits[1]["data"]["reviews"]) == (0 if caller == "agent" else 7) and waits[1]["data"]["waiting"]["owner"] == 7


@pytest.mark.parametrize("helper", [False, True])
def test_dsh_r7_started_by_a_person_and_below_an_agent(tmp_path, helper):
    """The real command in a real terminal, and the same below a program with the name of an agent; through the helper process and without it."""
    h = Home("review")
    page(tmp_path / "page")
    try:
        store = World(Path(h.folder) / "two" / "knowledge.db")
        plant(store.db, WORDS)
        store.db.close()
        folder = store.home
        for below, caller in ((None, "person"), (h.folder / "bin" / "claude", "agent")):
            with Terminal(folder, str(tmp_path / "page"), "dashboard", "--port", str(free_port()), below=below, code=SMALL_PAGE, **({"FSH_NO_DAEMON": ""} if helper else {}), FSH_EMBED_PROVIDER="hashing", **{n: str(folder) for n in ("XDG_STATE_HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME")}) as t:
                t.wait_for("Ctrl-C ends the dashboard")
                ask = Client(t.text)
                for _ in range(2):  # the first question may start the helper, a later one goes through it
                    said = ask("card?id=2")
                    assert said[0] == 200 and said[1] == caller, said
                    assert (WORDS[("card_citations", "quote")][:8] in said[2]) is (caller == "person")
                assert ("A program has started this dashboard" in t.text) is (caller == "agent")
                t.type("\x03")
                assert t.end(press=b"\x03")[0] == 0
    finally:
        if pid := server.holder(str(Path(h.folder) / "two")):
            os.kill(pid, signal.SIGTERM)
            Home.until(lambda: server.holder(str(Path(h.folder) / "two")) is None, "the helper does not end")
        h.close()
