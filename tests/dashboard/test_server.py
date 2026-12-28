"""The server against broken, slow and many callers, and the command in its terminal. A store that is invented, and a page of three small files."""

from __future__ import annotations

import json
import os
import random
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from fsh import daemon
from fsh.commands import dashboard
from fsh.core import output
from fsh.core.output import CliError
from fsh.run import Reply
from tests.conftest import clean_env
from tests.dashboard.serving import SMALL_PAGE, Client, Served, free_port, page, parse, without_time
from tests.dashboard.test_rules import ASKED, ctx, home, ran, served  # noqa: F401 - fixtures
from tests.integration.daemon_home import Home
from tests.integration.terminal import ROOT, Terminal, answer

POLICY = {k.lower(): v for k, v in dashboard.HEADERS.items()}


# --- requests that no browser sends -------------------------------------------------------------------------------------------

def bad(address: str, key: str) -> dict[str, tuple[bytes, int]]:
    host, k = f"Host: {address}\r\n".encode(), f"X-Fsh-Key: {key}\r\n".encode()
    return {
        "a whole address in the first line": (b"GET http://" + address.encode() + b"/api/stats HTTP/1.1\r\n" + host + k + b"\r\n", 400),
        "a foreign address in the first line": (b"GET http://evil.test/api/stats HTTP/1.1\r\n" + host + k + b"\r\n", 400),
        "HTTP/0.9": (b"GET /api/stats\r\n\r\n", 400), "HTTP/2": (b"PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n", 400), "HTTP/1.10": (b"GET / HTTP/1.10\r\n" + host + b"\r\n", 400),
        "two spaces": (b"GET  / HTTP/1.1\r\n" + host + b"\r\n", 400), "a tab": (b"GET\t/ HTTP/1.1\r\n" + host + b"\r\n", 400), "an odd byte": (b"GET /\xff HTTP/1.1\r\n" + host + b"\r\n", 400),
        "nothing": (b"\r\n", 400), "TLS": (b"\x16\x03\x01\x02\x00\x01\x00\n", 400), "an unknown method": (b"BREW / HTTP/1.1\r\n" + host + b"\r\n", 501),
        "a long first line": (b"GET /" + b"a" * 70_000 + b" HTTP/1.1\r\n" + host + b"\r\n", 414), "a first line without an end": (b"A" * 70_000, 414),
        "200 headers": (b"GET / HTTP/1.1\r\n" + host + b"".join(b"X-%d: a\r\n" % i for i in range(200)) + b"\r\n", 431),
        "long headers": (b"GET / HTTP/1.1\r\n" + host + b"".join(b"X-%d: " % i + b"a" * 7000 + b"\r\n" for i in range(20)) + b"\r\n", 431), "one long header": (b"GET / HTTP/1.1\r\n" + host + b"X: " + b"a" * 90_000 + b"\r\n\r\n", 431),
        "a folded header": (b"GET / HTTP/1.1\r\n" + host + b"X: a\r\n b\r\n\r\n", 400), "a space before the colon": (b"GET / HTTP/1.1\r\nHost : " + address.encode() + b"\r\n\r\n", 400), "no colon": (b"GET / HTTP/1.1\r\n" + host + b"x\r\n\r\n", 400), "no name": (b"GET / HTTP/1.1\r\n" + host + b": x\r\n\r\n", 400),
        "a body": (b"GET /api/stats HTTP/1.1\r\n" + host + k + b"Content-Length: 5\r\n\r\nhello", 400), "a body in pieces": (b"GET /api/stats HTTP/1.1\r\n" + host + k + b"Transfer-Encoding: chunked\r\n\r\n0\r\n\r\n", 400),
        "two lengths": (b"GET /api/stats HTTP/1.1\r\n" + host + k + b"Content-Length: 0\r\nContent-Length: 40\r\n\r\n", 400), "both": (b"GET /api/stats HTTP/1.1\r\n" + host + k + b"Content-Length: 0\r\nTransfer-Encoding: chunked\r\n\r\n", 400),
        "a length that is none": (b"GET / HTTP/1.1\r\n" + host + b"Content-Length: -1\r\n\r\n", 400),
    }


def test_a_broken_request_gets_an_answer_with_the_policy_and_no_word_of_the_store(served, ran, capfd):  # noqa: F811
    for name, (raw, status) in bad(served.server.address, served.key).items():
        said, = parse(served.send(raw))
        assert said.status == status, (name, said)
        assert POLICY.items() <= said.headers.items() and said.headers["connection"] == "close" and said.code in output.EXIT_CODES, name
        assert b"rates" not in said.body and b"AAAA" not in said.body and b"evil" not in said.body, name
    assert ran == [] and capfd.readouterr() == ("", "")
    assert served.ask("stats").status == 200


def test_what_stands_behind_a_request_with_a_body_is_never_a_request(served, ran):  # noqa: F811
    behind = served.raw("/api/stats")
    code = served.code()
    for raw in (served.raw("/api/stats", method="POST", stays=True, more=f"Content-Length: {len(behind)}\r\n") + behind, served.raw("/api/stats", stays=True, more=f"Content-Length: {len(behind)}\r\n") + behind,
                served.raw("/api/open", method="POST", stays=True, more=f"X-Fsh-Code: {code}\r\nContent-Length: {len(behind)}\r\n") + behind, served.raw("/nothing", stays=True, more="Transfer-Encoding: chunked\r\n") + b"0\r\n\r\n" + behind):
        assert len(parse(served.send(raw))) == 1
    assert ran == []


def test_one_connection_takes_one_question_after_the_other(served):  # noqa: F811
    both = parse(served.send(served.raw("/api/card?id=1", stays=True) + served.raw("/assets/page.js", stays=True, key=None) + served.raw("/api/card?id=99", stays=True) + served.raw("/api/card?id=2")))
    assert [s.status for s in both] == [200, 200, 404, 200] and [both[0].data["id"], both[3].data["id"]] == [1, 2] and both[1].body == b"document.title"
    assert ["connection" in s.headers for s in both] == [False, False, False, True]


def test_every_answer_has_the_policy(served):  # noqa: F811
    for said in (served.get("/"), served.get("/assets/page.css"), served.get("/nothing"), served.ask("stats"), served.ask("card", id="99"), served.ask("card", id="x"), served.get("/api/x"), served.get("/api/stats", key=None),
                 served.get("/", host="evil.test"), served.get("/", method="PUT"), served.open("x"), served.open(served.code())):
        assert POLICY.items() <= said.headers.items() and "server" not in said.headers and "access-control-allow-origin" not in said.headers and "set-cookie" not in said.headers, said
    policy = dict(p.strip().split(" ", 1) for p in dashboard.HEADERS["Content-Security-Policy"].split(";"))
    assert policy["default-src"] == "'none'" and policy["frame-ancestors"] == "'none'" and policy["connect-src"] == "'self'" and not any(w in " ".join(policy.values()) for w in ("unsafe", "data:", "http", "*"))


def test_bytes_at_random_never_reach_a_command_or_stop_the_server(served, ran, capfd):  # noqa: F811
    draw = random.Random(17)
    right = served.raw("/api/card?id=1", key="guessed")
    for _ in range(150):
        raw = bytearray(right)
        for _ in range(draw.randint(1, 6)):
            at = draw.randrange(len(raw))
            raw[at:at + draw.randint(0, 3)] = bytes(draw.choice(b"\r\n\0 :/%\xff?&=aZ9") for _ in range(draw.randint(0, 3)))
        with served.connect() as s:
            s.sendall(raw)
            s.shutdown(socket.SHUT_WR)
            got = b""
            while part := s.recv(65536):
                got += part
        assert not got or parse(got)[0].status in (400, 403, 404, 405, 421, 501) or b"<title>fsh" in got, bytes(raw)
    assert ran == [] and capfd.readouterr() == ("", "") and served.ask("stats").status == 200


# --- callers that are slow, many, or gone ---------------------------------------------------------------------------------------

def test_a_caller_that_sends_byte_after_byte_gets_no_more_time(served, monkeypatch):  # noqa: F811
    monkeypatch.setattr(dashboard, "SILENT_SEC", 1.0)
    with served.connect() as s:
        s.settimeout(0.05)
        raw, sent, ended = served.raw("/api/stats", more="X: " + "a" * 5000 + "\r\n"), 0, False
        while sent < len(raw) and not ended:  # each byte comes long before the time is over, all of them never
            try:
                sent += s.send(raw[sent:sent + 1])
                ended = s.recv(100) == b""
            except TimeoutError:
                pass
            except OSError:
                ended = True
    assert ended and sent < len(raw)
    with served.connect() as silent:
        assert silent.recv(100) == b"", "a silent one is let go, too"


def test_an_answer_that_nobody_takes_ends_the_connection(home, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(dashboard, "SILENT_SEC", 0.5)
    with Served(ctx(home), tmp_path / "page") as served_:
        served_.server.files["/big"] = dashboard.File("text/plain", b"x" * 30_000_000)
        with served_.connect() as s:
            s.sendall(served_.raw("/big"))
            Home.until(lambda: served_.server._places._value == dashboard.CONNECTIONS, "the connection never ends")
            assert s.recv(10)


def test_the_33rd_connection_is_closed_and_the_places_come_back(served):  # noqa: F811
    held = [served.connect() for _ in range(dashboard.CONNECTIONS)]
    Home.until(lambda: served.server._places._value == 0, "they are never counted")
    with served.connect() as late:
        try:
            assert late.recv(100) == b""
        except ConnectionResetError:
            pass
    held[0].sendall(served.raw("/api/stats"))
    assert parse(b"".join(iter(lambda: held[0].recv(65536), b"")))[0].status == 200, "who has a place is answered"
    for s in held:
        s.close()
    Home.until(lambda: served.server._places._value == dashboard.CONNECTIONS, "a place is lost")
    assert served.ask("stats").status == 200


def test_a_connection_that_rests_gives_its_place_to_a_new_one(served):  # noqa: F811
    """Firefox keeps twelve connections of one window open, so three windows would take every place and use none."""
    held = []
    for n in range(dashboard.CONNECTIONS):
        held.append(served.connect())
        if n != 1:  # the second has never asked: it keeps its place
            held[n].sendall(served.raw("/api/stats", stays=True))
            seen = b""
            while b'"meta"' not in seen:
                seen += held[n].recv(65536)
    Home.until(lambda: len(served.server._resting) == dashboard.CONNECTIONS - 1, "they do not rest")
    for given in (0, 2):  # who rests the longest goes first
        with served.connect() as new:
            new.sendall(served.raw("/api/stats", stays=True))
            assert parse(new.recv(65536))[0].status == 200
            assert held[given].recv(100) == b""
            new.sendall(served.raw("/api/stats", stays=True))  # and the new one stays
            assert parse(new.recv(65536))[0].status == 200
            held[given].close()
            held[given] = served.connect()  # takes the place again that `new` leaves, or the next one's
    held[1].sendall(served.raw("/api/stats"))
    assert parse(held[1].recv(65536))[0].status == 200
    for s in held:
        s.close()
    Home.until(lambda: served.server._places._value == dashboard.CONNECTIONS, "a place is lost")
    assert not served.server._resting


def test_eight_questions_at_once_without_a_helper_get_each_its_own_answer(served):  # noqa: F811
    questions = [(n, v) for n, vs in ASKED.items() for v in vs if n != "helper"]
    alone = {i: without_time(served.ask(n, **v).body) for i, (n, v) in enumerate(questions)}
    order = [i for i in range(len(questions)) for _ in range(4)]
    random.Random(17).shuffle(order)
    often, wrong = sys.getswitchinterval(), []
    work, lock = iter(order), threading.Lock()

    def one() -> None:
        while True:
            with lock:
                i = next(work, None)
            if i is None:
                return
            n, v = questions[i]
            if without_time(served.ask(n, **v).body) != alone[i]:
                wrong.append((n, v))

    sys.setswitchinterval(1e-5)
    try:
        threads = [threading.Thread(target=one) for _ in range(8)]
        [t.start() for t in threads]
        [t.join() for t in threads]
    finally:
        sys.setswitchinterval(often)
    assert not wrong


class Slow:
    """In the place of the helper process: takes a question, and answers only when it is told to."""

    def __init__(self, folder: Path) -> None:
        (folder / "run").mkdir(mode=0o700, exist_ok=True)
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.bind(str(folder / "run" / "fsh.sock"))
        self.sock.listen(8)

    def take(self) -> tuple[socket.socket, dict]:
        self.sock.settimeout(20)
        s, _ = self.sock.accept()
        line = b""
        while not line.endswith(b"\n"):
            line += s.recv(65536)
        return s, json.loads(line)

    @staticmethod
    def say(s: socket.socket, words: str) -> None:
        reply = Reply(0, json.dumps({"ok": True, "command": "kb.search", "data": {"query": words}, "warnings": [], "meta": {}}), "")
        s.sendall(json.dumps(reply._asdict()).encode() + b"\n")
        s.close()


@pytest.fixture
def slow(monkeypatch):
    import shutil
    import tempfile
    folder = Path(tempfile.mkdtemp(prefix="fsh-d-", dir="/tmp"))  # short, for the socket
    monkeypatch.setenv("FSH_NO_DAEMON", "0")
    monkeypatch.delenv("FINSOCNET_ROOT")  # an old setting: with it no command asks the helper
    s = Slow(folder)
    yield folder, s
    s.sock.close()
    shutil.rmtree(folder)


def test_a_search_that_nobody_waits_for_is_ended_and_the_next_one_gets_its_own_answer(slow, tmp_path, monkeypatch):
    folder, helper = slow
    monkeypatch.setattr("fsh.run.run", lambda *a: pytest.fail("nobody waits, so nothing starts again in this process"))
    with Served(ctx(folder), tmp_path / "page") as s:
        old = s.connect()
        old.sendall(s.raw("/api/search?q=old"))
        asked, question = helper.take()
        assert question["argv"][-1] == "old"
        old.sendall(b"GET /")  # more bytes are no reason to stop
        asked.settimeout(0.3)
        with pytest.raises(TimeoutError):
            asked.recv(1)
        old.close()
        asked.settimeout(20)
        assert asked.recv(1) == b"", "the helper hears it"
        Home.until(lambda: s.server._places._value == dashboard.CONNECTIONS, "the connection never ends")
        got: list = []
        new = threading.Thread(target=lambda: got.append(s.ask("search", q="new")))
        new.start()
        Slow.say(helper.take()[0], "new")
        new.join(20)
        assert got[0].data == {"query": "new"}


def test_a_search_goes_on_when_the_caller_sends_the_next_request_already(slow, tmp_path):
    folder, helper = slow
    with Served(ctx(folder), tmp_path / "page") as s, s.connect() as c:
        c.sendall(s.raw("/api/search?q=one", stays=True) + s.raw("/assets/page.js"))
        Slow.say(helper.take()[0], "one")
        one, page_ = parse(b"".join(iter(lambda: c.recv(65536), b"")))
        assert one.data == {"query": "one"} and page_.body == b"document.title"


def test_a_new_version_of_fsh_is_said_and_nothing_is_answered_from_the_old_one(served, ran, monkeypatch):  # noqa: F811
    monkeypatch.setattr(daemon, "code_id", lambda: "another")
    said = served.ask("stats")
    assert said.status == 409 and said.code == "CONFLICT" and "start the dashboard again" in json.loads(said.body)["error"]["message"] and ran == []


def test_an_error_inside_says_nothing_of_the_question(served, monkeypatch, capfd):  # noqa: F811
    monkeypatch.setattr("fsh.run.run", lambda *a: 1 / 0)
    said = served.ask("search", q="a private word")
    assert said.status == 500 and said.code == "INTERNAL" and b"private" not in said.body and POLICY.items() <= said.headers.items()
    assert capfd.readouterr() == ("", "")


# --- the command ----------------------------------------------------------------------------------------------------------------

@pytest.fixture
def start(home, tmp_path):  # noqa: F811
    """The command in a terminal, with the small page."""
    page(tmp_path / "page")
    env = {n: str(home) for n in ("XDG_STATE_HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME")} | {"SSH_CONNECTION": ""}

    def begin(*argv: str, **how) -> Terminal:
        return Terminal(home, str(tmp_path / "page"), "dashboard", *argv, code=SMALL_PAGE, **{**env, **how})

    return begin


def ends(t: Terminal, code: int = 0) -> str:
    os.kill(t.pid, signal.SIGINT)
    got, text = t.end()
    assert got == code, text
    return text


def test_enter_shows_a_new_link_and_ends_the_old_one(start):
    with start("--port", str(free_port())) as t:
        t.wait_for("Ctrl-C ends the dashboard")
        assert "The dashboard runs on this computer" in t.text and "from afar" not in t.text and "A program has started" not in t.text
        first = Client(t.text)
        assert first.opened == 200 and Client(t.text).opened == 403, "the link opens it once"
        t.type("\n")
        t.wait_for("#code=")
        t.type("\n")
        t.wait_for("#code=")
        t.hear(0.3)
        links = [part.split()[0] for part in t.text.split("#code=")[1:]]
        assert len(set(links)) == 3
        second = Client(t.text)
        assert second.opened == 200 and second.key == first.key, "who is in stays in"
        assert first("card?id=1")[:2] == (200, "person")
        text = ends(t)
        assert "Traceback" not in text and "GET" not in text and "card?id" not in text


def test_a_browser_that_goes_away_while_the_server_writes_does_not_end_it(start, tmp_path):
    (tmp_path / "page").mkdir(exist_ok=True)
    (tmp_path / "page" / "big.txt").write_bytes(b"x" * 20_000_000)
    with start("--port", str(free_port())) as t:
        t.wait_for("Ctrl-C ends the dashboard")
        c = Client(t.text)
        for _ in range(5):
            with socket.create_connection(("127.0.0.1", int(c.port))) as s:
                s.sendall(f"GET /big.txt HTTP/1.1\r\nHost: 127.0.0.1:{c.port}\r\n\r\n".encode())
                assert s.recv(10)
                s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, b"\1\0\0\0\0\0\0\0")
        assert c("card?id=1")[0] == 200
        assert "Traceback" not in ends(t)


def test_a_port_that_is_taken_and_one_that_has_just_been_let_go(start):
    port = str(free_port())
    with start("--port", port) as t:
        t.wait_for("Ctrl-C ends the dashboard")
        held = socket.create_connection(("127.0.0.1", int(port)))  # the server ends this one, so the port waits in the system for a while
        assert Client(t.text).opened == 200
        with start("--port", port) as second:
            code, text = second.end()
            assert code == 8 and answer(text)["error"]["code"] == "CONFLICT" and "--port" in answer(text)["error"]["hint"]
        ends(t)
    with start("--port", port) as t:
        t.wait_for("Ctrl-C ends the dashboard")
        assert Client(t.text).opened == 200
        ends(t)
    held.close()


@pytest.mark.parametrize("port", ["0", "80", "1023", "65536", "-1", "x"])
def test_a_port_out_of_range(start, port):
    with start(f"--port={port}") as t:
        code, text = t.end()
        assert code == 2 and answer(text)["error"]["code"] == "USAGE"


def test_from_afar_the_way_through_is_shown_and_nothing_listens_to_the_network(start):
    port = free_port()
    with start("--port", str(port), SSH_CONNECTION="192.0.2.1 5000 192.0.2.2 22") as t:
        t.wait_for("Ctrl-C ends the dashboard")
        assert f"ssh -L {port}:127.0.0.1:{port} <server>" in t.text and "192.0.2" not in t.text
        listens = [l.split()[1] for f in ("/proc/net/tcp", "/proc/net/tcp6") for l in Path(f).read_text().splitlines()[1:] if l.split()[1].endswith(f":{port:04X}") and l.split()[3] == "0A"]
        assert listens == [f"0100007F:{port:04X}"]
        ends(t)


def test_without_a_terminal_it_says_its_link_once_and_waits(home, tmp_path):  # noqa: F811
    """As an agent program or a service starts it: standard input is empty, and the output a pipe."""
    page(tmp_path / "page")
    p = subprocess.Popen([sys.executable, "-c", SMALL_PAGE, str(tmp_path / "page"), "dashboard", "--port", str(free_port())], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                         env=clean_env(HOME=str(home), FSH_HOME=str(home), PYTHONPATH=f"{clean_env()['PYTHONPATH']}:{ROOT}", SSH_CONNECTION=""))
    try:
        said = json.loads(p.stdout.readline())
        assert said["ok"] and said["command"] == "dashboard" and said["data"]["asks_as"] == "agent" and "from_afar" not in said["data"]
        c = Client(said["data"]["link"])
        assert c.opened == 200 and c("card?id=2")[:2] == (200, "agent") and p.poll() is None
        before = Path(f"/proc/{p.pid}/stat").read_text().split()[13:15]
        time.sleep(0.5)
        after = Path(f"/proc/{p.pid}/stat").read_text().split()[13:15]
        assert sum(map(int, after)) - sum(map(int, before)) < 20, "it waits, it does not turn in a circle"
        p.send_signal(signal.SIGINT)
        out, err = p.communicate(timeout=30)
        assert p.returncode == 0 and out.strip() == "" and err == ""
    finally:
        p.kill()
        p.communicate()


def test_a_terminal_whose_input_ends_shows_no_code_again(start):
    with start("--port", str(free_port())) as t:
        t.wait_for("Ctrl-C ends the dashboard")
        c = Client(t.text)
        t.type("\x04")  # Ctrl-D: the end of the input
        t.hear(0.3)
        assert t.text.count("#code=") == 1 and c("card?id=1")[0] == 200
        ends(t)


def test_a_page_that_is_missing_is_said_before_anything_listens(home, tmp_path):  # noqa: F811
    with pytest.raises(CliError) as e:
        dashboard.page_files(tmp_path / "none")
    assert e.value.code == "NOT_FOUND" and "make web-build" in e.value.hint
