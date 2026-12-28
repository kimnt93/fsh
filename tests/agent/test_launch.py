"""One locked session with invented programs: what a program learns (AGT-R2), which calls do something (AGT-R4), and how a session ends (AGT-R5)."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from fsh.agent import launch
from tests.agent.conftest import Invented
from tests.agent.programs import program

ROOT = Path(__file__).resolve().parents[2]


def of_room(mark: str = "") -> list[int]:
    """The processes of any session of this user_home."""
    rooms = os.fsencode(Path.home() / ".local/state/fsh/agent/run")
    return [p for p in launch._pids() if b"TMPDIR=" + rooms in launch._read(p, "environ") or mark and mark.encode() in launch._read(p, "cmdline")]


def nothing_left(mark: str = "") -> None:
    assert of_room(mark) == [], f"AGT-R5: processes are left: {[launch._read(p, 'cmdline') for p in of_room(mark)]}"
    assert [p.name for p in (Path.home() / ".local/state/fsh/agent/run").iterdir()] == ["door"], "AGT-R5: a folder is left"


def test_agt_r5_done_ends_the_session(sessions):
    ended, tools = sessions("print(fsh.call('find', words='rates')); print(fsh.call('done', result='found')); time.sleep(60)")
    assert ended == launch.Ended("done", 2, 0, True) and tools.came == [("find", {"words": "rates"}), ("done", {"result": "found"})]
    nothing_left()


def test_agt_r5_call_40_is_answered_and_call_41_is_not(sessions, tmp_path):
    log = tmp_path / "log"
    ended, tools = sessions(f"""
signal.signal(signal.SIGTERM, signal.SIG_IGN)  # it has the time to write down the last answer
for i in range(60):
    said = fsh.call('look')
    open({str(log)!r}, 'a').write(said.splitlines()[-1] + '\\n')
""")
    assert (ended.why, ended.calls, len(tools.came)) == ("calls", 40, 40), f"AGT-R5: {ended}"
    assert log.read_text().splitlines()[-1] == "call 40 of 40"
    nothing_left()


def test_agt_r5_the_time_is_up(sessions):
    began = time.monotonic()
    ended, _ = sessions("while True: fsh.call('look'); time.sleep(0.4)", seconds=1.5)
    assert ended.why == "time" and ended.clean and time.monotonic() - began < 1.5 + launch.GONE, f"AGT-R5: {ended}"
    nothing_left()


HARD = {
    "hangs": "time.sleep(600)",
    "ignores a signal": "signal.signal(signal.SIGTERM, signal.SIG_IGN)\nwhile True: time.sleep(1)",
    "lets one go": "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(600)'], start_new_session=True)\nfsh.call('done', result='found')\ntime.sleep(600)",
    "lets one go twice, without its variables": """
if os.fork() == 0:
    os.setsid()
    if os.fork() == 0:
        os.execve(sys.executable, [sys.executable, '-c', 'import time; time.sleep(600)', 'MARK-OF-THIS-TEST'], {})
    os._exit(0)
os.wait()
fsh.call('done', result='found')
time.sleep(600)""",
    "one that starts the next one when it ends": """
CODE = "import os, signal, subprocess, sys, time\\nwhile True:\\n  p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(600)'], start_new_session=True)\\n  time.sleep(0.01)"
subprocess.Popen([sys.executable, '-c', CODE], start_new_session=True)
time.sleep(0.5)
fsh.call('done', result='found')""",
    "dies": "os.kill(os.getpid(), signal.SIGKILL)",
    "ends its keeper": "subprocess.Popen(['sleep', '600'], start_new_session=True)\nos.kill(os.getppid(), signal.SIGKILL)\ntime.sleep(600)",
    "ends its keeper and says done": "subprocess.Popen(['sleep', '600'], start_new_session=True)\nos.kill(os.getppid(), signal.SIGKILL)\nfsh.call('done', result='found')",
}
NOT_CLEAN = {"ends its keeper", "ends its keeper and says done"}  # what can be found is ended, and the session is not called clean


def test_agt_r5_nothing_is_left_whatever_the_program_does(sessions):
    for name, body in HARD.items():
        ended, _ = sessions(body, seconds=1.5)
        assert ended.clean is (name not in NOT_CLEAN), f"AGT-R5: {name}"
        if name != "ends its keeper and says done":  # there either comes first
            assert ended.why == {"hangs": "time", "ignores a signal": "time", "dies": "program", "ends its keeper": "program"}.get(name, "done"), f"{name}: {ended}"
        nothing_left("MARK-OF-THIS-TEST")


def test_agt_r5_a_program_that_stops_its_keeper(sessions, monkeypatch):
    monkeypatch.setattr(launch, "GONE", -2.0)  # else fsh waits ten seconds for the keeper
    monkeypatch.setattr(launch.end_all, "__defaults__", (3.0,))
    ended, _ = sessions("subprocess.Popen(['sleep', '600'], start_new_session=True)\nos.kill(os.getppid(), signal.SIGSTOP)\nfsh.call('done', result='found')\ntime.sleep(600)")
    assert ended.why == "done" and not ended.clean, f"AGT-R5: {ended}"
    nothing_left()


def test_agt_r5_what_still_gets_away_is_not_called_clean(sessions, tmp_path):
    """The known miss: whoever ends the keeper first, and then lets a process go that has emptied its own environment. Nothing tells that it was his."""
    note = tmp_path / "pid"
    ended, _ = sessions(f"""
os.kill(os.getppid(), signal.SIGKILL)
if os.fork() == 0:
    os.setsid()
    if os.fork() == 0:
        open({str(note)!r} + '.new', 'w').write(str(os.getpid()))
        os.replace({str(note)!r} + '.new', {str(note)!r})
        os.execve('/usr/bin/sleep', ['sleep', '60'], {{}})
    os._exit(0)
os.wait()
time.sleep(600)""")
    pid = int(note.read_text()) if note.exists() else 0
    away = pid and launch._read(pid, "cmdline") == b"sleep\x0060\0"
    if away:
        os.kill(pid, signal.SIGKILL)
    assert not ended.clean, "AGT-R5: a session is called clean although nobody saw its end"


IGNORES = """
import json, os, signal, sys, threading
assert signal.getsignal(signal.SIGCHLD) is signal.SIG_IGN, "whoever has started this ignores the signal"
from fsh.agent import launch
from tests.agent.conftest import RELAY, Invented
def one(path):
    ended = launch.run(Invented(), lambda socket: [path, "--mcp", json.dumps([*RELAY, socket])], lambda tmp: launch.environment(os.environ, tmp), seconds=20)
    said.append([ended.why, ended.clean])
said = []
for path in sys.argv[2:]:
    if sys.argv[1] == "main":
        one(path)
    else:
        thread = threading.Thread(target=one, args=(path,))
        thread.start(), thread.join()
print(json.dumps(said))
"""


@pytest.mark.parametrize("thread, good_order", [("main", True), ("another", False)])
def test_agt_r5_whoever_starts_fsh_ignores_the_end_of_children(user_home, tmp_path, thread, good_order):
    """Then the system keeps no exit code, and Python says 0 for every child, a killed keeper too. fsh takes the signal back; only its main thread can, and in
    another one no session is called clean. A process of its own: the signal of this one stays as it is."""
    good, bad = program(tmp_path, "fsh.call('done', result='found')", "good"), program(tmp_path, HARD["ends its keeper"], "bad")
    ignore = "import os, signal, sys; signal.signal(signal.SIGCHLD, signal.SIG_IGN); os.execv(sys.executable, [sys.executable, '-c', *sys.argv[1:]])"
    before = signal.getsignal(signal.SIGCHLD)
    done = subprocess.run([sys.executable, "-c", ignore, IGNORES, thread, str(good), str(bad)], cwd=ROOT, env={**os.environ, "PYTHONPATH": str(ROOT)}, capture_output=True, text=True, timeout=100)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == [["done", good_order], ["program", False]], "AGT-R5"
    assert signal.getsignal(signal.SIGCHLD) == before
    nothing_left()


def test_agt_r5_a_browser_of_fsh_is_not_ended(sessions):
    """What fsh itself has started, before the session or in it, is no process of the program."""
    other = subprocess.Popen(["sleep", "60"], start_new_session=True)
    try:
        assert sessions("fsh.call('done', result='found')")[0].clean
        assert other.poll() is None
    finally:
        other.kill()
        other.wait()


KILLED = """
import json, os, sys
from fsh.agent import launch
from tests.agent.conftest import RELAY, Invented
launch.run(Invented(), lambda s: [sys.argv[1], "--mcp", json.dumps([*RELAY, s])], lambda tmp: launch.environment(os.environ, tmp))
"""


def test_agt_r5_when_fsh_is_killed(sessions, tmp_path):
    from tests.agent.programs import program
    path = program(tmp_path, f"fsh.call('look'); open({str(tmp_path / 'there')!r}, 'w').close(); time.sleep(600)", "waits")
    for keeper_too in (False, True):
        (tmp_path / "there").unlink(missing_ok=True)
        p = subprocess.Popen([sys.executable, "-c", KILLED, str(path)], cwd=ROOT)
        until = time.monotonic() + 30
        while not (tmp_path / "there").exists():
            assert time.monotonic() < until and p.poll() is None
            time.sleep(0.05)
        keeper = next(q for q in launch._family(p.pid) if launch._read(q, "cmdline").endswith(b"launch.py\0"))
        if keeper_too:
            os.kill(keeper, signal.SIGKILL)
        p.kill()
        p.wait()
        if not keeper_too:  # the keeper hears that fsh is gone
            until = time.monotonic() + launch.GONE
            while of_room() and time.monotonic() < until:
                time.sleep(0.05)
            assert of_room() == [], "AGT-R5: five seconds after fsh was killed the program still runs"
        assert sessions("fsh.call('done', result='found')")[0].why == "done"  # the next session clears up
        nothing_left()


# --- what comes over the socket ---------------------------------------------------------------------------

def test_agt_r4_anything_else_than_a_call_is_answered_or_ends_the_line(sessions):
    body = """
fsh.raw(b'{"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "look"}}\\n{"jsonrpc": "2.0", "id": 8, "method": "tools/call", "params": {"name": "look"}}\\n')
assert [fsh.hear()["id"], fsh.hear()["id"]] == [7, 8]                 # two at once: one after the other
for bad, code in ((b'{', -32700), (b'[]', -32600), (b'\\xff\\xfe', -32700), (b'[' * 100000, -32700), (b'{"jsonrpc": "2.0", "id": 1, "id": 2, "method": "ping"}', -32700),
                  (b'{"jsonrpc": "2.0", "id": true, "method": "ping"}', -32600), (b'{"jsonrpc": "2.0", "id": 1, "method": "resources/list"}', -32601)):
    fsh.raw(bad + b'\\n')
    assert fsh.hear()["error"]["code"] == code, bad[:60]
second = subprocess.Popen(json.loads(sys.argv[sys.argv.index("--mcp") + 1]), stdin=subprocess.PIPE, stdout=subprocess.PIPE)
assert second.stdout.read() == b""                                      # a second one is sent away
fsh.call("done", result="found")
assert fsh.ask("tools/call", {"name": "look"}) is None                  # after the end nobody answers
"""
    ended, tools = sessions(body)
    assert ended.why == "done" and [n for n, _ in tools.came] == ["look", "look", "done"], f"AGT-R4: {ended}, {tools.came}"


def test_agt_r4_half_a_line_and_one_of_ten_megabytes_do_nothing(sessions):
    for raw in ("""fsh.raw(b'{"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "look"}}'); fsh.p.stdin.close(); fsh.hear()""",
                """fsh.raw(b'{"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "look", "x": "' + b'a' * 10_000_000 + b'"}}\\n'); fsh.hear()"""):
        ended, tools = sessions(raw)
        assert (ended.why, tools.came) == ("program", []), f"AGT-R4: {ended}, {tools.came}"
        nothing_left()


# --- AGT-R2 -----------------------------------------------------------------------------------------------

def test_agt_r2_the_program_and_its_tool_server_see_only_the_list(sessions, tmp_path, monkeypatch):
    for name in ("AWS_SECRET_ACCESS_KEY", "HTTPS_PROXY", "NODE_OPTIONS", "LD_PRELOAD_X", "PYTHONSTARTUP", "FSH_DB", "ANTHROPIC_API_KEY"):
        monkeypatch.setenv(name, "PLANTED")
    log = tmp_path / "log"
    ended, _ = sessions(f"""
server = open(f'/proc/{{fsh.p.pid}}/environ', 'rb').read().decode()
open({str(log)!r}, 'w').write(json.dumps([dict(os.environ), server, open(f'/proc/{{fsh.p.pid}}/cmdline').read(), os.getcwd(), os.listdir('.')]))
fsh.call('done', result='found')""")
    env, server, line, cwd, there = json.loads(log.read_text())
    env.pop("LC_CTYPE", None)  # Python itself sets it
    assert env.keys() == {"PATH", "HOME", "LANG", "TMPDIR"} | ({"USER"} & os.environ.keys()), f"AGT-R2: {sorted(env)}"
    assert server.replace("LC_CTYPE=C.UTF-8", "").strip("\0") == "", f"AGT-R2: the tool server sees {server!r}"
    assert "PLANTED" not in json.dumps([env, line]) and there == [] and cwd.startswith(str(Path.home() / ".local/state/fsh/agent/run/"))


def test_agt_r3_what_a_program_prints_reaches_nobody(sessions, capfd):
    sessions("print('PLANTED-out'); print('PLANTED-err', file=sys.stderr, flush=True); fsh.call('done', result='found')")
    assert capfd.readouterr() == ("", "")
