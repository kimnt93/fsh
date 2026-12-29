"""The rules of the helper process that need no second process (plan v2, DMN-R1 to DMN-R4, and DMN-R6 of this package).

DMN-R1: only commands in `READS` go to the daemon.
DMN-R2: the client waits at most 100 ms to connect and 10 s for the answer, then works alone.
DMN-R4: only the same user of the machine is served.
DMN-R6: at most one daemon per home folder, and what a killed one leaves does not keep the next one from starting."""

from __future__ import annotations

import ast
import itertools
import json
import os
import re
import shutil
import socket
import tempfile
import threading
import time
from pathlib import Path

import pytest
from hypothesis import strategies as st

from fsh import commands, daemon as client
from fsh.commands import _help, daemon as server
from fsh.core import config
from fsh.run import READS, Ctx, Reply
from logic.every import every

ROOT = Path(__file__).resolve().parents[2]
ME = os.geteuid()


@pytest.fixture
def home():
    """Short, so that the socket fits into 100 bytes."""
    folder = tempfile.mkdtemp(prefix="fsh-u-", dir="/tmp")
    yield folder
    shutil.rmtree(folder, ignore_errors=True)


def ctx(home: str = "/home/of/nobody", **over) -> Ctx:
    return Ctx(f"{home}/knowledge.db", home, "/", "hashing", "", None, False, 80, "2026-12-26T10:00:00Z", None)._replace(**over)


# --- DMN-R1 ------------------------------------------------------------------------------------------------------------------

def leaves(parser, words=()):
    subs = [a.choices for a in parser._actions if type(a).__name__ == "_SubParsersAction"]
    return [leaf for choices in subs for n, p in choices.items() for leaf in leaves(p, (*words, n))] if subs else [words]


COMMANDS = {("rulebook", *w[1:]) if w[0] == "skill" else w for w in leaves(commands.whole_parser(80))}


@pytest.fixture
def ear(home, monkeypatch):
    """A socket where the daemon's would be, which counts who connects and hangs up; no daemon can be started."""
    monkeypatch.setenv("FSH_NO_DAEMON", "")
    monkeypatch.setenv("FINSOCNET_ROOT", "")
    monkeypatch.setattr(client, "_start", lambda *_: pytest.fail("a daemon was started"))
    os.mkdir(f"{home}/run", 0o700)
    calls = []
    s = socket.socket(socket.AF_UNIX)
    s.bind(f"{home}/run/fsh.sock")
    s.listen(8)

    def serve():
        while True:
            try:
                c, _ = s.accept()
            except OSError:
                return
            calls.append(c.recv(1 << 20))
            c.close()

    t = threading.Thread(target=serve)
    t.start()
    yield home, calls
    s.shutdown(socket.SHUT_RDWR)
    s.close()
    t.join()


def test_dmn_r1_only_reading_commands_go_to_the_daemon(ear):
    home, calls = ear
    for words in [*sorted(COMMANDS), ("nosuch",), ("card", "nosuch"), ("card",), ()]:
        for argv in (list(words), ["kb", *words]):
            calls.clear()
            assert client.ask(argv, ctx(home)) is None
            assert len(calls) == (words in READS), f"DMN-R1: {argv}, expected {'one question' if words in READS else 'none'}, got {len(calls)}"
    assert {("card", "get")} <= READS and ("card", "commit") not in READS


# --- DMN-R2 ------------------------------------------------------------------------------------------------------------------

LINE = b'{"code":0,"out":"x","err":""}\n'


class Slow:
    """A socket and a clock: each part of the answer arrives after its time, or `settimeout` ends the wait."""

    def __init__(self, parts, sending=0.0) -> None:
        self.now, self.parts, self.sending, self.wait = 0.0, list(parts), sending, None

    def settimeout(self, sec):
        assert sec is not None and sec > 0
        self.wait = sec

    def _pass(self, sec):
        self.now += min(sec, self.wait)
        if sec > self.wait:
            raise TimeoutError

    def sendall(self, data, *_):
        self._pass(self.sending)

    def recv(self, n):
        if not self.parts:
            self._pass(float("inf"))
        after, data = self.parts.pop(0)
        self._pass(after)
        return data


def waited(parts, sending=0.0):
    s = Slow(parts, sending)
    try:
        got = client.exchange(s, b"?\n", lambda: s.now)
    except TimeoutError:
        got = None
    return got, s.now


def cut(total_ms, steps, sending_ms):
    """The answer in pieces that together arrive after `total_ms`."""
    n = min(steps, len(LINE))
    cuts = [len(LINE) * i // n for i in range(n + 1)]
    return [((total_ms - sending_ms) / 1000 / n, LINE[a:b]) for a, b in zip(cuts, cuts[1:])], sending_ms / 1000


@every(st.tuples(st.one_of(st.integers(9_000, 11_000), st.integers(0, 60_000), st.sampled_from([9_900, 9_999, 10_001, 10_100])), st.integers(1, 40), st.integers(0, 3_000)),
       (9_900, 1, 0), (10_100, 1, 0), (9_900, 40, 3_000), (10_100, 40, 3_000), (60_000, 40, 0))
def test_dmn_r2_an_answer_counts_for_10_s_however_it_arrives(total_ms, steps, sending_ms):
    if total_ms == 10_000:  # the border itself is a matter of the last bit
        return
    got, waited_sec = waited(*cut(max(total_ms, sending_ms), steps, sending_ms))
    late = max(total_ms, sending_ms) > 10_000
    assert got == (None if late else LINE), f"DMN-R2: an answer after {total_ms} ms in {steps} parts, expected {'none' if late else 'it'}, got {got!r}"
    assert waited_sec <= 10.0001, f"DMN-R2: an answer after {total_ms} ms in {steps} parts, expected at most 10 s of waiting, got {waited_sec}"


def test_dmn_r2_it_connects_within_100_ms_or_not_at_all(home, monkeypatch):
    assert client.CONNECT_SEC == 0.1 and client.ANSWER_SEC == 10.0
    os.mkdir(f"{home}/run", 0o700)
    s = socket.socket(socket.AF_UNIX)
    s.bind(f"{home}/run/fsh.sock")
    s.listen(0)
    waiting = []
    for _ in range(3):  # nobody accepts: the queue of the system is full
        c = socket.socket(socket.AF_UNIX)
        c.setblocking(False)
        waiting.append(c)
        try:
            c.connect(f"{home}/run/fsh.sock")
        except BlockingIOError:
            break
    began = time.monotonic()
    with pytest.raises(OSError):
        client._connect(home, ME)
    assert time.monotonic() - began < 0.5, "DMN-R2: it waited longer for the connection"
    for c in (*waiting, s):
        c.close()


@pytest.mark.parametrize("said", [b"", LINE[:12], b"no json\n", b"[1]\n", b"null\n", LINE.replace(b"0", b'"0"'), LINE.replace(b"0", b"true"), LINE.replace(b'"x"', b"1"), LINE[:-1], LINE + b"more", LINE + LINE,
                                  b'{"code":0,"out":"x"}\n', b'{"v":2,"code":0,"out":"x","err":""}\n', b'{"busy":"loading"}\n', b'{"busy":"stale"}\n', b"\xff\xfe\n", b"[" * 100_000 + b"\n"])
def test_a_broken_answer_is_none(said, home, monkeypatch):
    ours, theirs = socket.socketpair()
    theirs.sendall(said)
    theirs.close()
    monkeypatch.setattr(client, "_connect", lambda *_: ours)
    assert client._reply(client.request(home, ["card", "get", "1"], {}, "")) is None


def test_a_good_answer_is_used_and_a_very_large_one_is_not(home, monkeypatch):
    for size, limit, want in ((1 << 20, client.MAX_REPLY, True), (1 << 20, 1 << 19, False)):
        ours, theirs = socket.socketpair()
        t = threading.Thread(target=lambda: _send(theirs, json.dumps({"code": 3, "out": "a" * size, "err": "e"}).encode() + b"\n"))
        t.start()
        monkeypatch.setattr(client, "_connect", lambda *_: ours)
        monkeypatch.setattr(client, "MAX_REPLY", limit)
        got = client._reply(client.request(home, ["card", "get", "1"], {}, ""))
        t.join()
        assert got == (Reply(3, "a" * size, "e") if want else None)
    monkeypatch.setattr(client, "_connect", lambda *_: pytest.fail("a request that is too large was sent"))
    assert client.request(home, ["card", "validate", "--file", "-"], {"stdin": "x" * client.MAX_REQUEST}, "") is None


def _send(s, data):
    try:
        s.sendall(data, socket.MSG_NOSIGNAL)  # `fsh.cli` leaves SIGPIPE to the system
    except OSError:
        pass
    s.close()


# --- DMN-R4 ------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("mode", [0o600, 0o666, 0o777])
def test_dmn_r4_only_the_same_user_whatever_the_mode_of_the_socket(home, mode):
    os.mkdir(f"{home}/run", 0o700)
    s = socket.socket(socket.AF_UNIX)
    s.bind(f"{home}/run/fsh.sock")
    os.chmod(f"{home}/run/fsh.sock", mode)
    s.listen(4)
    c = client._connect(home, ME)
    theirs, _ = s.accept()
    for end in (c, theirs):  # both sides ask, and the system answers with the process at the other end
        assert client.peer_of(end) == (os.getpid(), ME)
        for user in (ME, ME + 1, ME - 1, 0, 65534, -1):
            assert client.same_user(end, user) is (user == ME), f"DMN-R4: user {user} asks, this one is {ME}"
        end.close()
    s.close()


def test_dmn_r4_the_client_hangs_up_when_another_user_listens(home, monkeypatch):
    os.mkdir(f"{home}/run", 0o700)
    s = socket.socket(socket.AF_UNIX)
    s.bind(f"{home}/run/fsh.sock")
    s.listen(4)
    monkeypatch.setattr(client, "peer_of", lambda _: (1, ME + 1))
    with pytest.raises(PermissionError):
        client._connect(home, ME)
    theirs, _ = s.accept()
    assert theirs.recv(10) == b""  # nothing was sent
    monkeypatch.setattr(client, "peer_of", lambda _: None)  # a system that does not say
    with pytest.raises(PermissionError):
        client._connect(home, ME)
    theirs.close()
    s.close()


def test_the_folder_must_be_a_real_one_of_this_user_alone(home):
    folder = f"{home}/run"
    assert not client.is_private(folder, ME)
    os.mkdir(folder, 0o700)
    for mode in range(0o700, 0o1000):
        os.chmod(folder, mode)
        assert client.is_private(folder, ME) is (mode == 0o700), oct(mode)
    os.chmod(folder, 0o700)
    assert not client.is_private(folder, ME + 1)
    os.symlink(folder, f"{home}/link")
    assert not client.is_private(f"{home}/link", ME)
    Path(home, "file").touch(0o600)
    assert not client.is_private(f"{home}/file", ME)


@pytest.mark.parametrize("wrong", ["open to others", "a link", "a long path", "a file"])
def test_a_wrong_folder_means_no_daemon_and_no_start(wrong, home, monkeypatch):
    import subprocess
    monkeypatch.setattr(subprocess, "Popen", lambda *_, **__: pytest.fail("a daemon was started"))
    monkeypatch.setenv("FSH_NO_DAEMON", "")
    monkeypatch.setenv("FINSOCNET_ROOT", "")
    where = home if wrong != "a long path" else f"{home}/{'x' * 90}"
    os.makedirs(where, exist_ok=True)
    Path(where, "knowledge.db").touch()
    if wrong == "open to others":
        os.mkdir(f"{where}/run")
        os.chmod(f"{where}/run", 0o750)
    elif wrong == "a link":
        os.mkdir(f"{home}/other", 0o700)
        os.symlink(f"{home}/other", f"{where}/run")
    elif wrong == "a file":
        Path(where, "run").touch()
    assert client.ask(["stats"], ctx(where)) is None
    assert server._why_not(where) != "the next reading command starts it"


# --- what runs without the daemon ----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("argv, env, over, without", [
    (["card", "get", "1"], {}, {}, False), (["kb", "card", "get", "1"], {}, {}, False), (["card", "commit", "--file", "x"], {}, {}, True), (["search", "gap", "--since", "2026-01-01"], {}, {}, False),
    (["card", "list", "--since", "7d"], {}, {}, True), (["card", "list", "--since=7d"], {}, {}, True), (["card", "list", "--si", " 12H "], {}, {}, True), (["run", "list", "--since", "2w"], {}, {}, True),
    (["card", "list", "--since", "2026-01-01"], {}, {}, False), (["query", "--sql", "SELECT id FROM persons"], {}, {}, False), (["query", "--sql", "SELECT datetime('now', 'localtime')"], {}, {}, True),
    (["kb", "query", "--sql=select CURRENT_DATE"], {}, {}, True), (["query", "--sql", "SELECT \"strftime\"('%s')"], {}, {}, True), (["query", "--sql", "SELECT updated_at FROM persons"], {}, {}, False),
    (["card", "get", "1", "--d", "~/x.db"], {}, {}, True), (["card", "get", "1", "--d=x.db"], {}, {}, True), (["card", "get", "1", "--db", "/x.db"], {}, {}, False),
    (["card", "get", "1"], {"FINSOCNET_ROOT": "/old"}, {}, True), (["card", "get", "1"], {}, {"db": "x.db"}, True), (["card", "get", "1"], {}, {"home": "x"}, True), (["card", "get", "1"], {}, {"cwd": "."}, True)])
def test_what_the_daemon_could_answer_otherwise_runs_without_it(argv, env, over, without, monkeypatch):
    monkeypatch.delenv("FINSOCNET_ROOT", raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    assert (client.alone(argv, ctx(**over)) is not None) is without


def test_the_daemon_gets_no_setting_of_the_command_that_starts_it(home, monkeypatch):
    import subprocess
    given = {"FSH_RUN_ID": "7", "FSH_UI": "1", "FINSOCNET_ROOT": "/old", "KNOWLEDGE_DB_PATH": "/x.db", "FSH_BROWSER_X": "y"}  # some may come from a `.env`, which the daemon reads too
    for k, v in {**given, "SECRET_TOKEN": "s", "FSH_DAEMON_IDLE_SEC": "9"}.items():
        monkeypatch.setenv(k, v)
    calls = []
    monkeypatch.setattr(subprocess, "Popen", lambda cmd, **kw: calls.append(kw))
    Path(home, "knowledge.db").touch()
    client._start(ctx(home), "code")
    client._start(ctx(home), "code")
    (kw,) = calls
    assert {k: kw["env"][k] for k in given} == dict.fromkeys(given, "") and "SECRET_TOKEN" not in kw["env"]
    assert (kw["env"]["FSH_HOME"], kw["env"]["FSH_DB"], kw["env"]["FSH_NO_DAEMON"], kw["env"]["FSH_DAEMON_IDLE_SEC"]) == (home, f"{home}/knowledge.db", "1", "9")
    assert kw["cwd"] == "/" and kw["start_new_session"] and kw["close_fds"] and kw["stdin"] == kw["stdout"] == kw["stderr"] == subprocess.DEVNULL


def test_every_field_of_the_caller_is_decided():
    assert set(client.FIELDS) == set(Ctx._fields)


# Everything by which a reading command could see its process instead of `Ctx`. Something new in one of these files fails the test: decide in
# `fsh/daemon.py` (`FIELDS`, `alone`) whether the daemon answers the same, then write it down here.
KNOWN = {
    ("core/config.py", "environ"): "home and database come with the request; FINSOCNET_ROOT, RUN_ID and the log level are for the client", ("core/config.py", "getenv"): "the same",
    ("core/config.py", "home"): "in `find_home`, which only the client asks; the daemon has FSH_HOME", ("core/config.py", "expanduser"): "`~` in `--db`, which the client has made a full path; no stored path begins with it",
    ("commands/_help.py", "getenv"): "COLUMNS: the client sends the width", ("core/output.py", "getenv"): "colours: `for_stdout`, only the client",
    ("core/output.py", "setting"): "the same", ("core/embed.py", "setting"): "provider and model: the daemon passes `Vectors`", ("core/embed.py", "environ"): "it switches telemetry off",
    ("core/budgets.py", "home"): "`queue next`, a write", ("core/ids.py", "now"): "`utc_now` for writes; `parse_since`: see `alone`", ("core/db.py", "now"): "the name of a backup",
    ("commands/db.py", "environ"): "`doctor`, which the daemon never answers", ("commands/db.py", "home"): "the same",
    ("commands/db.py", "gmtime"): "`prune`, a write", ("core/ui.py", "getenv"): "`console`, which nothing calls", ("core/ui.py", "setting"): "the same",
}


def test_nothing_new_is_read_from_the_process():
    names = {"environ", "getenv", "getcwd", "home", "expanduser", "setting", "now", "utcnow", "today", "time", "gmtime", "localtime", "fromtimestamp", "gethostname", "getuser", "getlocale", "uname"}
    code = """import json, sys
from fsh import commands
from importlib import import_module
for m, _ in commands.TABLE.values(): import_module('fsh.commands.' + m)
from fsh.core import audit, classes, embed, taxonomy, ui, runs, records
embed.KINDS
print(json.dumps([m.__file__ for n, m in sys.modules.items() if n.startswith('fsh.')]))"""
    import subprocess
    import sys

    from tests.conftest import clean_env
    files = json.loads(subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True, env=clean_env()).stdout)
    found = set()
    for file in files:
        rel = str(Path(file).relative_to(ROOT / "fsh"))
        for node in ast.walk(ast.parse(Path(file).read_text(encoding="utf-8"))):
            if isinstance(node, ast.Attribute) and node.attr in names and getattr(node.value, "attr", getattr(node.value, "id", "")) not in ("self", "a", "args", "ctx"):
                found.add((rel, node.attr))
    assert not found - set(KNOWN), "decide how the daemon answers the same"
    assert not set(KNOWN) - found, "no longer there"


def test_the_width_of_the_terminal_is_the_one_of_the_help():
    import inspect
    assert inspect.getsource(client.terminal_width) == inspect.getsource(_help.terminal_width)


# --- which code ------------------------------------------------------------------------------------------------------------------

def test_the_code_id_changes_with_all_that_changes_an_answer(tmp_path, monkeypatch):
    package = tmp_path / "root"
    shutil.copytree(ROOT / "fsh", package / "fsh", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(ROOT / "config", package / "config")
    shutil.copytree(ROOT / "migrations", package / "migrations")
    libraries = tmp_path / "site-packages"
    (libraries / "one-1.0.dist-info").mkdir(parents=True)
    monkeypatch.setattr(client, "__file__", str(package / "fsh/daemon.py"))
    monkeypatch.setattr(config, "PACKAGE_ROOT", package)
    monkeypatch.setattr("sys.path", [str(libraries)])
    seen = [client.code_id()]
    (package / "fsh/__pycache__").mkdir()
    (package / "fsh/__pycache__/cli.pyc").touch()
    (libraries / "__pycache__").mkdir()
    assert client.code_id() == seen[0]  # what Python writes beside the code changes nothing
    for file in ("fsh/core/cards.py", "fsh/daemon.py", "config/embedding.yaml", "config/forums.yaml", "fsh/core/schemas/" + sorted(p.name for p in (ROOT / "fsh/core/schemas").iterdir())[0], "migrations/008_search_index.sql"):
        text = (package / file).read_bytes()
        (package / file).write_bytes(text + b" ")
        seen.append(client.code_id())
    (package / "fsh/core/new.py").touch()
    seen.append(client.code_id())
    (package / "fsh/core/new.py").unlink()
    (libraries / "one-1.0.dist-info").rename(libraries / "one-1.1.dist-info")
    seen.append(client.code_id())
    monkeypatch.setattr("sys.version", "4.0")
    seen.append(client.code_id())
    assert len(set(seen)) == len(seen)


# --- the start, the lock and the socket --------------------------------------------------------------------------------------------

def test_at_most_one_start_in_30_s(home):
    now = 1_800_000_000.0
    assert client._may_start(home, now)
    assert [client._may_start(home, now + s) for s in (0, 0.1, 29.9)] == [False] * 3
    assert client._may_start(home, now + 30) and not client._may_start(home, now + 31)
    assert client._may_start(home, now - 1000)  # the clock was set back: the time of the last start lies ahead
    os.symlink("/etc/hostname", f"{home}/link")
    with pytest.raises(OSError):
        os.unlink(f"{home}/fsh.start")
        os.symlink(f"{home}/elsewhere", f"{home}/fsh.start")
        client._may_start(home, now)
    assert not os.path.exists(f"{home}/elsewhere")


def test_many_commands_at_once_start_one(home):
    gate, got = threading.Barrier(12), []

    def one():
        gate.wait()
        try:
            got.append(client._may_start(home, 1_800_000_000.0))
        except OSError:
            got.append(False)

    threads = [threading.Thread(target=one) for _ in range(12)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sum(got) == 1


class Life:
    """One daemon as the steps that others can see, on real files: a step of another one or its end by SIGKILL may come between any two."""
    STEPS = ("lock", "listen", "leave", "unlock")

    def __init__(self, home: str) -> None:
        self.place, self.at, self.socket, self.dead = server.Place(home), 0, None, False

    def step(self) -> None:
        if self.dead or self.at == len(self.STEPS):
            return
        what = self.STEPS[self.at]
        self.at += 1
        if what == "lock":
            self.dead = not self.place.lock()
        elif what == "listen":
            self.socket = self.place.listen()
        elif what == "leave":
            self.place.leave()
        else:
            self.socket.close()
            self.socket = None
            self.place.unlock()

    def kill(self) -> None:
        """What the system does with a killed process: its files are closed, nothing is tidied up."""
        if self.socket is not None:
            self.socket.close()
        self.place.unlock()
        self.dead, self.socket = True, None

    @property
    def holds(self) -> bool:
        return not self.dead and 0 < self.at < 4

    @property
    def listens(self) -> bool:
        return not self.dead and self.at == 2


def test_dmn_r6_one_daemon_lives_in_every_order_of_two_starts_two_ends_and_a_kill(home):
    """All orders of the steps of two daemons, with the first of them killed after any of its steps, or not at all; then a third one starts."""
    os.mkdir(f"{home}/run", 0o700)
    orders = 0
    for places in itertools.combinations(range(8), 4):
        for killed_after in range(5):  # 4: never
            for f in ("fsh.sock", "fsh.lock"):
                Path(home, "run", f).unlink(missing_ok=True)
            a, b = Life(home), Life(home)
            for i in range(8):
                x = a if i in places else b
                x.step()
                if x is a and a.at == killed_after + 1:
                    a.kill()
                assert a.holds + b.holds <= 1, f"DMN-R6: order {places}, a killed after step {killed_after + 1}: expected one daemon, got two after step {i + 1}"
                for d in (a, b):
                    if d.listens:
                        c = client._connect(home, ME)  # the socket in the folder is that of the living one
                        d.socket.accept()[0].close()
                        c.close()
                        assert d.place.is_ours(), f"DMN-R6: order {places}, a killed after step {killed_after + 1}: expected the socket of the living daemon"
            for d in (a, b):
                d.kill()
            third = Life(home)
            third.step()
            third.step()
            assert third.listens and third.place.is_ours(), f"DMN-R6: order {places}, a killed after step {killed_after + 1}: expected that the next daemon starts"
            assert server.holder(home) == os.getpid()
            third.step()
            third.step()
            assert server.holder(home) is None and not os.path.lexists(f"{home}/run/fsh.sock") and os.path.exists(f"{home}/run/fsh.lock")
            orders += 1
    assert orders == 70 * 5


def test_a_deleted_folder_ends_the_daemon_and_leaves_the_next_one_alone(home):
    os.mkdir(f"{home}/run", 0o700)
    old = Life(home)
    old.step()
    old.step()
    assert old.place.is_ours()
    shutil.rmtree(f"{home}/run")
    assert not old.place.is_ours()
    os.mkdir(f"{home}/run", 0o700)
    new = Life(home)
    new.step()
    new.step()
    assert new.place.is_ours() and not old.place.is_ours()
    old.step()  # it must not take the socket of the new one along
    old.step()
    client._connect(home, ME).close()
    new.kill()


# --- a store on a server (issue 46) ---------------------------------------------------------------------------------------------

def test_dmn_r4_two_databases_never_share_a_helper_and_no_name_says_a_password():
    """One helper for one store: another server, port, user or database is another file; other settings for the same store are told by a hash with a key."""
    places = ["", *(f"postgresql://{user}@{host}:{port}/{name}" for user in ("a", "b") for host in ("h", "127.0.0.1") for port in (5432, 5433) for name in ("lazyquant", "other"))]
    names = {place: client.name_of("fsh.sock", place) for place in places}
    assert len(set(names.values())) == len(places) and names[""] == "fsh.sock" and all(re.fullmatch(r"fsh(-[0-9a-f]{8})?\.sock", n) for n in names.values())


@pytest.mark.parametrize("change", [{"DATABASE_DSN": "postgresql://a:other@h/d"}, {"DATABASE_DSN": "postgresql://a:secret@h/d?sslmode=require"}, {"PGPASSFILE": "/x"}, {"PGOPTIONS": "-c role=b"}])
def test_dmn_r4_other_settings_are_other_settings(change, monkeypatch):
    for k in [k for k in os.environ if k.startswith(("PG", "DATABASE", "POSTGRES"))]:
        monkeypatch.delenv(k)
    monkeypatch.setenv("DATABASE_BACKEND", "postgres")
    monkeypatch.setenv("DATABASE_DSN", "postgresql://a:secret@h/d")
    one = client.settings_of("postgresql://a@h:5432/d", "code")
    assert one == client.settings_of("postgresql://a@h:5432/d", "code") != client.settings_of("postgresql://a@h:5432/d", "other code") and "secret" not in one
    for k, v in change.items():
        monkeypatch.setenv(k, v)
    assert client.settings_of("postgresql://a@h:5432/d", "code") != one
