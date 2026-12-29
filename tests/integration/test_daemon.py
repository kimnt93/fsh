"""The helper process as a user meets it: real commands, a real daemon in a temporary home folder with invented data (FSH-04).

DMN-R1: only commands in `READS` go to the daemon.
DMN-R2: the client waits at most 100 ms to connect and 10 s for the answer, then works alone.
DMN-R3: the same output and exit code with and without the daemon, apart from the elapsed time.
DMN-R4: only the same user of the machine is served."""

from __future__ import annotations

import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from hypothesis import strategies as st

from fsh import daemon as client
from fsh.commands import daemon as server
from fsh.core.db import connect
from fsh.core.embed import Vectors
from fsh.run import reads, run
from logic.every import CASES, every
from tests import stores
from tests.conftest import daemons_of
from tests.integration import kb_cases as kb
from tests.integration.daemon_home import CODE, FSH, Home
from tests.integration.test_run_calls import same

COUNT = "WITH RECURSIVE c(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM c WHERE n < {}) SELECT COUNT(*) AS n FROM c"
ENDLESS = ["query", "--sql", COUNT.format(10**12)]


def slow(n: int = 4_000_000) -> list[str]:
    return ["query", "--sql", COUNT.format(n)]


@pytest.fixture
def home():
    h = Home()
    yield h
    h.close()


@pytest.fixture(scope="module")
def shared():
    """For tests that leave the daemon as it was."""
    h = Home()
    h.up()
    yield h
    h.close()


@pytest.fixture
def asking(monkeypatch):
    """This process may ask the daemon, but starts none."""
    monkeypatch.delenv("FINSOCNET_ROOT")
    monkeypatch.setenv("FSH_NO_DAEMON", "")
    monkeypatch.setattr(client, "_start", lambda *_: pytest.fail("no daemon answers"))


def alive(pid: int) -> bool:
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        return False


# --- DMN-R1 --------------------------------------------------------------------------------------------------------------

def test_dmn_r1_a_write_never_reaches_the_daemon(shared):
    before = shared.status()
    got = shared.fsh("gap", "add", "--query", "never seen by the daemon", "--verdict", "no_answer", "--run", "1")
    shared.fsh("card", "nosuch")
    after = shared.status()
    assert got.returncode == 0 and before["pid"] == after["pid"]
    assert (after["answered"], after["sent_back"]) == (before["answered"], before["sent_back"]), "DMN-R1: `gap add` runs without the daemon, expected no question, got one"


def test_dmn_r1_the_daemon_refuses_a_write_too(shared):
    for argv in (["gap", "add", "--query", "sent past the client", "--verdict", "no_answer", "--run", "1"], ["init"], ["embed", "sync"], ["skill", "list"], []):
        said = shared.ask(argv)
        assert said is not None and "code" not in said, f"DMN-R1: {argv} sent to the daemon, expected a refusal, got {said}"
    assert "sent past the client" not in shared.fsh("gap", "list", alone=True).stdout


# --- DMN-R2 --------------------------------------------------------------------------------------------------------------

def test_dmn_r2_a_daemon_that_hangs_costs_10_s_and_the_answer_comes(home):
    home.up()
    want = home.fsh("card", "get", "1", alone=True)
    pid = home.pid()
    os.kill(pid, signal.SIGSTOP)
    try:
        began = time.monotonic()
        got = home.fsh("card", "get", "1")
        took = time.monotonic() - began
    finally:
        os.kill(pid, signal.SIGCONT)
    assert got.returncode == 0 and json.loads(got.stdout)["data"] == json.loads(want.stdout)["data"]
    assert 9.9 <= took < 14, f"DMN-R2: a daemon that hangs, expected the own answer after 10 s, got it after {took:.1f} s"
    home.until(lambda: home.ask(["card", "get", "1"]) is not None, "it works again")


# --- DMN-R3 --------------------------------------------------------------------------------------------------------------

def both(with_it, without_it, key=lambda answer: answer):
    """The two answers for the same state of the database: the daemon may embed a new card just between them, then both are asked again."""
    for wait in (0, 0.5, 1, 1.5):
        time.sleep(wait)
        a, b = key(with_it()), key(without_it())
        if a == b:
            break
    return a, b


@pytest.mark.parametrize("who", ["person", "agent"])
@pytest.mark.parametrize("name", list(kb.SCENARIOS))
def test_dmn_r3_every_recorded_command_answers_the_same(name, who, monkeypatch):
    monkeypatch.delenv("FINSOCNET_ROOT")
    home = Home(name, current=False)
    try:
        home.up()
        asked = 0
        since = time.time()
        for case in kb.SCENARIOS[name]:
            for file, body in case.files.items():
                (home.folder / file).write_text(body if isinstance(body, str) else json.dumps(body), encoding="utf-8")
            argv, env = [a.replace("{dir}", str(home.folder)) for a in case.argv], dict(case.env)

            def ask(alone: bool):
                p = home.fsh(*argv, alone=alone, stdin=case.stdin, person=who == "person" or not reads(argv), **env)
                return p.returncode, kb.plain(p.stdout, home.folder, since), kb.errors(kb.plain(p.stderr, home.folder, since))

            if not reads(argv):
                ask(True)
                continue
            before = home.status()
            with_it, without = both(lambda: ask(False), lambda: ask(True))
            assert with_it == without, f"DMN-R3: {' '.join(argv)}, expected {without}, got {with_it}"
            another = stores.POSTGRES and (env.get("FSH_DB") or env.get("KNOWLEDGE_DB_PATH"))  # each database on a server has a helper of its own
            elsewhere = env.get("FSH_HOME") or another or client.alone([a for a in argv if a != "--ui"], home.ctx())
            if not elsewhere and without[0] != 1:
                after = home.status()
                assert after["answered"] > before["answered"], f"the daemon has not answered {argv}: {after}"
                asked += 1
        assert asked or not any(reads(c.argv) for c in kb.SCENARIOS[name])
    finally:
        home.close()


WORDS = st.sampled_from(["breakout", "sell a third", "trail the rest", "sizing", "swing trader", "nosuch", "", "!!! ???", "Ünï 漢字", "losses, sizing and a breakout"])
NUMBER = st.sampled_from(["0", "1", "2", "7", "-1", "x"])
WHO = st.sampled_from([kb.WHO, "nosuch", "person-1", "person-3"])
CARD_IDS = st.sampled_from(["1", "2", "3", "99", "x"])


def options(**some):
    """Any of these options, each with one of its values; True stands for an option without one."""
    one = [st.just([]) | (st.just([f"--{k.replace('_', '-')}"]) if v is True else v.map(lambda x, k=k: [f"--{k.replace('_', '-')}={x}"])) for k, v in some.items()]
    return st.tuples(*one).map(lambda parts: [w for p in parts for w in p])


def command(words: str, *given, **some):
    return st.tuples(st.tuples(*given), options(**some)).map(lambda t: [*words.split(), *t[0], *t[1]])


MODE = st.sampled_from(["lexical", "semantic", "hybrid", "nosuch"])
READING = st.one_of(
    command("search", WORDS, mode=MODE, types=st.sampled_from(["cards", "contents,cards", "persons", "skills"]), limit=NUMBER, person=WHO, kind=st.sampled_from(["rule", "nosuch"]), since=st.just("2020-01-01")),
    command("card get", CARD_IDS, citations=True, links=True, history=True, format=st.just("text")), command("card list", person=WHO, limit=NUMBER, newest=True, status=st.sampled_from(["any", "active", "nosuch"])),
    command("card search", text=WORDS, mode=MODE, limit=NUMBER), command("card search --query-card -"), command("card validate --file -"), command("card candidates --file -"),
    command("person list", search=WORDS, limit=NUMBER, sort=st.sampled_from(["name", "recent", "cards"]), needs_review=True), command("person get", WHO), command("person cards", WHO), command("person coverage", WHO),
    command("content search", WORDS, limit=NUMBER, person=WHO), command("content view", st.sampled_from([kb.VIDEO, "nosuch:1"]), from_seq=NUMBER), command("vocab lookup", WORDS, limit=NUMBER),
    command("embed query", text=WORDS, limit=NUMBER, kinds=st.sampled_from(["card", "card,person", "nosuch"])), command("gap list", limit=NUMBER), command("stats"), command("embed status"),
    command("query", sql=st.sampled_from(["SELECT id FROM persons ORDER BY id", "SELECT 1; SELECT 2", "DELETE FROM persons", "SELECT nosuch"])), command("rulebook get", WHO, render=st.just("markdown")),
    command("kb skill list", person=WHO), command("card list --nosuch"), command("person get --help"), command("card list --help"))
STDIN = st.sampled_from([None, "", "{no json", "{}", "[]", *map(json.dumps, (kb.QUERY_CARD, kb.SECOND, [kb.SECOND, kb.AVOID], kb.card(kind="nosuch")))])
WRITE = st.none() | st.integers(1, 5)
CALLER = st.tuples(st.booleans(), st.sampled_from([0, 40, 80, 200]), st.sampled_from([None, 1]), STDIN)


def test_dmn_r3_any_reading_command_answers_the_same(asking):
    home = Home()
    try:
        home.up()
        own, seen = Vectors("hashing", "", ""), {"answers": 0}

        @every(st.tuples(READING, CALLER, WRITE), (["card", "list"], (False, 0, None, None), None), (["search", "breakout"], (True, 80, 1, None), 3))
        def check(argv, who, write):
            ui, width, run_id, stdin = who
            ctx = home.ctx(ui=ui, width=width, run_id=run_id, stdin=stdin)
            if write is not None and seen["answers"] % 5 == 0:  # the database changes between two questions, as in real use
                assert run(["person", "upsert", "--run", "1", "--file", "-"], ctx._replace(stdin=json.dumps({"id": f"person-{write}", "canonical_name": f"Swing Trader {seen['answers']}"}))).code == 0
            got, want = both(lambda: client.ask(argv, ctx), lambda: run(argv, ctx, own), lambda reply: reply and same(reply))
            assert got == want, f"DMN-R3: {argv}, {ui}, {width}, {run_id}, expected {want}, got {got}"
            seen["answers"] += 1

        with stores.meant(home.db):
            check()
        assert home.status()["answered"] >= seen["answers"] > CASES / 2
    finally:
        home.close()


# --- DMN-R4 --------------------------------------------------------------------------------------------------------------

OTHER_USER = """
import fsh.daemon as c
asked = c.same_user
c.same_user = lambda sock, user: asked(sock, user + {})
from fsh.commands.daemon import serve
serve()
"""


@pytest.mark.parametrize("other", [0, 1])
def test_dmn_r4_a_daemon_of_another_user_serves_nobody_here(home, other):
    """The real daemon, which is told that it belongs to the user with the next number; and once with its own, to see that this is what counts."""
    os.mkdir(f"{home.home}/run", 0o700)
    env = home.helper_env()
    p = subprocess.Popen([sys.executable, "-c", OTHER_USER.format(other)], env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        home.until(lambda: os.path.exists(home.file("sock")), "it does not listen")
        os.chmod(home.file("sock"), 0o777)  # the mode decides nothing
        with home.connect() as s:
            try:
                s.sendall(home.line(["card", "get", "1"]), socket.MSG_NOSIGNAL)
                said = s.recv(1 << 20)
            except OSError:
                said = b""
        assert (b'"code"' in said) is (other == 0), f"DMN-R4: asked by {'the same user' if other == 0 else 'another user'}, got {said[:80]!r}"
        assert home.fsh("card", "get", "1").returncode == 0  # the command answers either way
    finally:
        p.terminate()
        p.wait(20)


# --- the start ---------------------------------------------------------------------------------------------------------------

def test_the_daemon_keeps_nothing_of_the_command_that_starts_it(home):
    read, write = os.pipe()
    try:
        p = subprocess.run([FSH, "person", "classes"], capture_output=True, cwd=home.folder, env=home.env(SOME_TOKEN="value"), pass_fds=[write], timeout=20)  # it would hang here while the daemon held the output
        assert p.returncode == 0
        home.until(lambda: home.status(), "it does not run")
        pid = home.pid()
        assert {os.readlink(f"/proc/{pid}/fd/{n}") for n in (0, 1, 2)} == {"/dev/null"}
        pipes = {os.readlink(f"/proc/{pid}/fd/{n}") for n in os.listdir(f"/proc/{pid}/fd") if os.path.lexists(f"/proc/{pid}/fd/{n}")}
        assert os.readlink(f"/proc/self/fd/{write}") not in pipes
        assert os.readlink(f"/proc/{pid}/cwd") == "/" and os.getsid(pid) == pid
        assert b"SOME_TOKEN" not in Path(f"/proc/{pid}/environ").read_bytes()
        run_folder = Path(home.home, "run")
        assert run_folder.stat().st_mode & 0o777 == 0o700 and {f.name: f.stat().st_mode & 0o777 for f in run_folder.iterdir()} == dict.fromkeys((os.path.basename(home.file(k)) for k in ("sock", "lock", "start")), 0o600)
    finally:
        os.close(read)
        os.close(write)


def test_many_first_commands_at_once_start_one_daemon(home):
    commands = [subprocess.Popen([FSH, "card", "get", "1"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=home.folder, env=home.env()) for _ in range(8)]
    outs = [c.communicate(timeout=60) for c in commands]
    assert [c.returncode for c in commands] == [0] * 8 and not any(err for _, err in outs)
    home.until(lambda: home.status(), "it does not run")
    mark = next(p for p in os.environ["PATH"].split(":") if p.startswith("/nonexistent/"))
    assert [pid for pid, of in daemons_of(mark).items() if of == home.home] == [home.pid()]


def test_after_sigkill_the_next_one_starts(home):
    home.up()
    first = home.pid()
    os.kill(first, signal.SIGKILL)
    home.until(lambda: home.pid() is None, "it lives")
    assert os.path.exists(home.file("sock"))  # nobody has tidied up
    assert home.fsh("card", "get", "1").returncode == 0  # within the 30 s: no start, and the answer comes all the same
    assert home.pid() is None
    home.up()
    assert home.pid() not in (None, first)


def test_a_second_daemon_for_the_same_home_ends_at_once(home):
    home.up()
    p = subprocess.run([sys.executable, "-c", "from fsh.commands.daemon import serve; serve()"], env=home.helper_env(), timeout=20)
    assert p.returncode == 0 and home.status()


@pytest.mark.parametrize("env", [{"FSH_NO_DAEMON": "1"}, {"FINSOCNET_ROOT": "{dir}/elsewhere"}])
def test_switched_off_nothing_is_started_or_written(home, env):
    assert home.fsh("card", "get", "1", **env).returncode == 0
    time.sleep(1)
    assert not os.path.exists(f"{home.home}/run")


def test_a_path_that_is_too_long_means_no_daemon(tmp_path):
    folder = tmp_path / ("x" * 100)
    folder.mkdir()
    kb.prepare(folder, "card")
    env = kb.environment(folder, {"FSH_NO_DAEMON": ""})
    p = subprocess.run([FSH, "card", "get", "1"], capture_output=True, stdin=subprocess.DEVNULL, env=env, cwd=folder, timeout=60)
    assert p.returncode == 0 and not (folder / "home/run").exists()
    said = json.loads(subprocess.run([FSH, "daemon", "status"], capture_output=True, stdin=subprocess.DEVNULL, env=env, timeout=60).stdout)["data"]
    assert said["running"] is False and "100 bytes" in said["why"]


def test_without_a_database_none_is_started_and_none_is_made(home):
    stores.gone(home.db)
    assert home.fsh("card", "get", "1").returncode == 5
    home.until(lambda: home.pid() is None, "a helper process has nothing to answer from and stays")
    assert not os.path.exists(home.file("sock")) and not stores.is_there(home.db) and (stores.POSTGRES or not os.path.exists(f"{home.home}/run"))


# --- the end -----------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("how", ["stop", "SIGTERM"])
def test_it_ends_after_the_answers_it_is_giving(home, how):
    home.up()
    pid, got = home.pid(), []
    t = threading.Thread(target=lambda: got.append(home.ask(slow())))
    t.start()
    home.until(lambda: float(Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[11]) and time.sleep(0.2) is None, "it does nothing")
    if how == "stop":
        said = json.loads(home.fsh("daemon", "stop").stdout)["data"]
        assert said == {"stopped": True, "running": False, "pid": pid}
    else:
        os.kill(pid, signal.SIGTERM)
    t.join(20)
    assert got and got[0] and json.loads(got[0]["out"])["data"]["rows"] == [{"n": 4_000_000}]
    home.until(lambda: not alive(pid), "it lives on")
    assert not os.path.lexists(home.file("sock"))
    assert json.loads(home.fsh("daemon", "stop").stdout)["data"] == {"stopped": False, "running": False}


def test_it_ends_when_nobody_asks(home):
    home.fsh("card", "get", "1", FSH_DAEMON_IDLE_SEC="2")
    home.until(lambda: home.pid() is not None, "it does not start")
    pid = home.pid()
    home.until(lambda: not alive(pid), "it lives on", 15)


def test_it_ends_when_its_folder_is_deleted(home):
    home.up()
    pid = home.pid()
    shutil.rmtree(home.home)
    home.until(lambda: not alive(pid), "it lives on", 10)
    assert not os.path.exists(home.home)


def test_it_ends_when_the_code_on_the_disk_has_changed(home):
    package = home.folder / "package"
    shutil.copytree(kb.ROOT / "fsh", package / "fsh", ignore=shutil.ignore_patterns("__pycache__"))
    for name in ("config", "migrations"):
        shutil.copytree(kb.ROOT / name, package / name)
    shutil.copy(kb.ROOT / "pyproject.toml", package)

    def fsh(*argv):
        return subprocess.run([sys.executable, "-c", "from fsh.cli import main; main()", *argv], capture_output=True, text=True, stdin=subprocess.DEVNULL, cwd=home.folder, env=home.env(PYTHONPATH=str(package)), timeout=60)

    assert fsh("card", "get", "1").returncode == 0
    home.until(lambda: json.loads(fsh("daemon", "status").stdout)["data"].get("running"), "it does not run")
    pid = home.pid()
    assert home.ask(["card", "get", "1"]) == {"busy": "stale"} and alive(pid)  # another installation with the same home folder: no reason to end
    with open(package / "fsh/core/cards.py", "a", encoding="utf-8") as f:
        f.write("# changed\n")
    got = fsh("card", "get", "1")
    assert got.returncode == 0 and json.loads(got.stdout)["ok"] is True
    home.until(lambda: not alive(pid), "the old code lives on", 10)


# --- nobody holds it up ------------------------------------------------------------------------------------------------------

def test_an_endless_command_ends_when_its_caller_has_gone(home):
    home.up()
    for _ in range(2):
        callers = [home.connect() for _ in range(server.PLACES)]
        for s in callers:
            s.sendall(home.line(ENDLESS))
        time.sleep(0.3)
        for s in callers:
            s.close()
        home.until(lambda: "code" in (home.ask(["card", "get", "1"]) or {}), "the places stay taken", 5)
    pid = home.pid()

    def worked() -> int:
        if stores.POSTGRES:
            return 1000 * stores.answering(home.db, str(10**12))  # there the server does the work
        return sum(int(x) for x in Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[11:13])

    before = worked()
    time.sleep(1)
    assert worked() - (0 if stores.POSTGRES else before) < 0.5 * os.sysconf("SC_CLK_TCK"), "a command still runs"


def test_four_answers_at_a_time_and_the_fifth_caller_works_alone(home, asking):
    home.up()
    callers = [home.connect() for _ in range(server.PLACES)]
    try:
        for s in callers:
            s.sendall(home.line(ENDLESS))
        time.sleep(0.3)
        assert home.status()["pid"]  # it still says how it is
        began = time.monotonic()
        with stores.meant(home.db):
            assert client.ask(["card", "get", "1"], home.ctx()) is None
        assert time.monotonic() - began < server.WAIT_SEC + 1.5
    finally:
        for s in callers:
            s.close()


def test_who_says_nothing_or_too_much_is_sent_away(shared):
    before = shared.status()["memory_mb"]
    with shared.connect() as silent, shared.connect() as half, shared.connect() as broken, shared.connect() as large:
        half.sendall(b'{"v":1,')
        broken.sendall(b"no json\n")
        assert broken.recv(10) == b""
        with pytest.raises(OSError):
            for _ in range(100):
                large.sendall(b"x" * (1 << 20), socket.MSG_NOSIGNAL)
        began = time.monotonic()
        assert silent.recv(10) == b"" and half.recv(10) == b""
        assert time.monotonic() - began < server.READ_SEC + 1.5
    many = []
    for _ in range(server.CONNECTIONS + 8):
        try:
            many.append(shared.connect())
        except BlockingIOError:  # the queue of the socket is full: such a client works alone
            pass
    assert len(many) >= server.CONNECTIONS
    time.sleep(0.2)
    for s in many:
        s.close()
    shared.until(lambda: "code" in (shared.ask(["card", "get", "1"]) or {}), "it answers nobody any more", 5)
    assert shared.status()["memory_mb"] < before + 60


def test_a_form_that_is_not_agreed_gets_no_answer(shared):
    for over in ({"v": 2}, {"code_id": "x"}, {"argv": "card"}, {"argv": [1]}, {"ctx": {}}, {"ctx": None}, {"ctx": {**shared.ctx()._asdict(), "width": "80"}}, {"ctx": {**shared.ctx()._asdict(), "home": "/elsewhere"}}):
        with shared.connect() as s:
            s.sendall(shared.line(["card", "get", "1"], over))
            assert b'"code"' not in s.recv(1 << 20), over
    assert "code" in shared.ask(["card", "get", "1"])


# --- the database ------------------------------------------------------------------------------------------------------------

def test_a_new_card_is_embedded_and_no_write_ever_fails(home):
    home.up()
    for i in range(12):
        p = home.fsh("person", "upsert", "--run", "1", "--file", "-", stdin=json.dumps({"id": f"new-{i}", "canonical_name": f"New Person {i}", "bio": "Writes about inflation."}))
        assert p.returncode == 0, p.stdout

    def missing() -> int:
        db = connect(home.db)
        try:
            return db.execute("SELECT COUNT(*) FROM persons WHERE id NOT IN (SELECT ref FROM embeddings WHERE kind = 'person')").fetchone()[0]
        finally:
            db.close()

    home.until(lambda: missing() == 0 and home.status()["embedded"] >= 12, "they are not embedded")
    assert "new-3" in json.dumps(home.ask(["search", "New Person 3", "--types", "persons", "--mode", "semantic"]))


def test_a_database_that_is_not_up_to_date_is_read_and_not_written():
    home = Home("database", current=False)
    try:
        home.up()
        before = Path(home.db).read_bytes()
        assert home.ask(["person", "list"])["code"] == 0
        told = home.ask(["card", "get", "1"])
        assert told["code"] == 8 and "fsh kb migrate" in told["out"]
        time.sleep(4)
        assert Path(home.db).read_bytes() == before and home.status()["embedded"] == 0
    finally:
        home.close()


def test_a_database_that_is_deleted_or_replaced(home, asking):
    home.up()
    other, own = Home(), Vectors("hashing", "", "")
    try:
        with stores.meant(other.db):
            assert run(["person", "upsert", "--run", "1", "--file", "-"], other.ctx(stdin='{"id": "from-the-copy", "canonical_name": "From The Copy"}')).code == 0
        instead = stores.gone(home.db)
        ctx = home.ctx()
        with stores.meant(home.db):
            got = client.ask(["card", "get", "1"], ctx)
            assert got.code == 5 and same(got) == same(run(["card", "get", "1"], ctx))
            time.sleep(2.5)
            assert not stores.is_there(home.db)
            instead(other.db)
            for argv in (["person", "get", "from-the-copy"], ["search", "copy", "--types", "persons"], ["card", "search", "--mode", "semantic", "--text", "breakout"]):
                got, want = both(lambda a=argv: client.ask(a, ctx), lambda a=argv: run(a, ctx, own), lambda reply: reply and same(reply))
                assert got == want and got[0] == 0, argv
    finally:
        other.close()


def test_another_model_never_shares_vectors_and_none_is_fetched(home):
    real = {"provider": "fastembed", "model": "BAAI/bge-small-en-v1.5"}
    if not stores.POSTGRES:  # a helper process of a server answers for no other store (`test_dbr_r7…`)
        real["db"] = f"{home.folder}/other.db"
        stores.copy_file(home.db, real["db"])
        db = connect(real["db"])
        assert db.execute("UPDATE embeddings SET model = ?", (real["model"],)).rowcount
        db.close()
    else:
        with connect(home.db) as db:
            assert db.execute("INSERT INTO embeddings (kind, ref, model, dim, text_hash, vector) SELECT kind, ref, ?, dim, text_hash, vector FROM embeddings", (real["model"],)).rowcount
    home.up()
    ask = ["search", "breakout", "--mode", "semantic"]
    want = home.ask(ask)
    for _ in range(2):
        assert home.ask(ask, **real) == {"busy": "loading"}  # the model is not stored: the command sees to it itself
        time.sleep(1)
    assert home.ask(["card", "get", "1"], **real)["code"] == 0  # this one needs no model
    got = home.ask(ask)
    assert (got["code"], json.loads(got["out"])["data"]) == (0, json.loads(want["out"])["data"])
    assert [m["ready"] for m in home.status()["models"] if m["provider"] == "fastembed"] == [False] and not os.path.exists(f"{home.home}/models")


def test_status_says_why_none_runs(home):
    assert json.loads(home.fsh("daemon", "status").stdout)["data"] == {"running": False, "home": home.home, "why": "the next reading command starts it"}
    assert "FSH_NO_DAEMON" in json.loads(home.fsh("daemon", "status", alone=True).stdout)["data"]["why"]
    os.mkdir(f"{home.home}/run")
    os.chmod(f"{home.home}/run", 0o755)
    assert "0755" in json.loads(home.fsh("daemon", "status").stdout)["data"]["why"]
    assert home.fsh("daemon").returncode == 2 and home.fsh("daemon", "nosuch").returncode == 2


# --- a store on a server (issue 46) ---------------------------------------------------------------------------------------------

on_a_server = pytest.mark.skipif(not stores.POSTGRES, reason="only a server goes away and comes back; it runs with DATABASE_BACKEND=postgres")


@on_a_server
def test_dmn_r3_a_server_that_goes_away_and_comes_back(home):
    """The helper process keeps its connections open. When the server ends them, the next answer is still that of a command without it."""
    home.up()
    name = home.name.rsplit("/", 1)[1]
    ended = f"SELECT count(pg_terminate_backend(pid)) FROM pg_stat_activity WHERE datname = '{name}'"
    say = lambda alone: (lambda p: (p.returncode, re.sub(r'"elapsed_ms":\d+', "", p.stdout)))(home.fsh("card", "list", alone=alone))  # noqa: E731
    want = say(True)
    assert want[0] == 0 and say(False) == want
    for _ in range(2):
        stores._admin(ended)
        assert say(False) == want == say(False)
    stores._admin(f"ALTER DATABASE {name} ALLOW_CONNECTIONS false", ended)
    away, alone = say(False), say(True)
    assert away == alone and away[0] == 5 and "NOT_FOUND" in away[1] and "Traceback" not in away[1]
    stores._admin(f"ALTER DATABASE {name} ALLOW_CONNECTIONS true")
    assert say(False) == want
    home.up()
    before = home.status()["answered"]
    assert say(False) == want and home.status()["answered"] > before


@on_a_server
def test_dmn_r4_the_helper_answers_only_who_comes_with_its_settings(home):
    """The same server with other settings can mean another user or another schema: that command works alone, and the helper with the old ones ends."""
    home.up()
    first, dsn = home.pid(), stores.settings(home.db)["DATABASE_DSN"]
    p = home.fsh("card", "list", DATABASE_BACKEND="postgres", DATABASE_DSN=f"{dsn}{'&' if '?' in dsn else '?'}connect_timeout=9")
    assert p.returncode == 0 and json.loads(p.stdout)["ok"]
    until = time.monotonic() + 30
    while home.pid() == first and time.monotonic() < until:
        time.sleep(0.1)
    assert home.pid() != first


@on_a_server
def test_db_r7_the_helper_shows_the_password_nowhere(home):
    from fsh.core import pg
    home.up()
    home.fsh("card", "list")
    word = pg._given(stores.database(home.db))["password"].encode()
    assert len(word) > 8 and word not in Path(f"/proc/{home.pid()}/cmdline").read_bytes()
    files = [p for p in Path(home.home).rglob("*") if p.is_file()]
    assert files and not [p for p in files if word in p.read_bytes() or word.decode() in p.name]
