"""The decisions of a locked session, on drawn cases: the variables (AGT-R2), the form of a call (AGT-R4), the end (AGT-R5)."""

from __future__ import annotations

import json
from typing import Any

import pytest
from hypothesis import strategies as st

from fsh.agent import launch
from fsh.browser.reader import Reader
from logic.every import every

NAMES = ("PATH", "HOME", "USER", "LANG", "TMPDIR", "AWS_SECRET_ACCESS_KEY", "HTTPS_PROXY", "NODE_OPTIONS", "LD_PRELOAD", "PYTHONPATH", "FSH_DB", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "CODEX_HOME", "CLAUDECODE", "SSH_AUTH_SOCK")


@every(st.tuples(st.dictionaries(st.one_of(st.sampled_from(NAMES), st.text("ABC_", min_size=1, max_size=6)), st.text("xy", max_size=3)), st.sampled_from(["", "CODEX_HOME"]), st.sampled_from(["", "OPENAI_API_KEY"])),
       ({"PATH": "/bin", "HOME": "/h", "AWS_SECRET_ACCESS_KEY": "s"}, "", ""))
def test_agt_r2_only_the_listed_variables(given, folder, key):
    got = launch.environment(given, "/t", folder, key, {"NO_UPDATES": "1"})
    may = {"PATH", "HOME", "USER", "LANG", folder, key} - {""}
    want = {n: v for n, v in given.items() if n in may and v} | {"TMPDIR": "/t", "NO_UPDATES": "1"}
    assert got == {"LANG": "C.UTF-8", **want}, f"AGT-R2: {sorted(got)} from {sorted(given)}"


def test_agt_r2_only_a_variable_for_a_key_can_be_named():
    good = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN")
    bad = ("AWS_SECRET_ACCESS_KEY", "LD_PRELOAD", "PATH", "GITHUB_TOKEN", "x_API_KEY", "A_API_KEY ", "A_API_KEY\n", "")
    assert all(launch.KEY.fullmatch(n) for n in good) and not any(launch.KEY.fullmatch(n) for n in bad), "AGT-R2: a name that is no key"


# --- AGT-R4 -----------------------------------------------------------------------------------------------

class Counts:
    """The forms of the reader, and what reached it."""

    def __init__(self, tools: dict[str, Any] | None = None) -> None:
        self.TOOLS, self.came, self.result = tools or Reader.TOOLS, [], None

    def call(self, name: str, args: dict[str, Any]) -> str:
        self.came.append((name, args))
        self.result = args.get("result") if name == "done" else None
        return "ok"

    def report(self) -> dict[str, Any]:
        return {"result": self.result}


RIGHT = {"open": {"address": "/ana"}, "find": {"words": "rates and bonds"}, "scroll": {}, "click": {"id": 3}, "back": {}, "look": {"all": True}, "read": {"ids": [1, 2]}, "done": {"result": "found", "next": [4]}}


def ask(params: Any, **more: Any) -> tuple[list[Any], str]:
    tools = Counts()
    s = launch.Session(tools)
    said = json.loads(s.answer(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": params, **more}).encode()))  # type: ignore[arg-type]
    return tools.came, said["result"]["content"][0]["text"]


def test_agt_r4_the_right_form_and_its_edges():
    for name, args in RIGHT.items():
        assert ask({"name": name, "arguments": args})[0] == [(name, args)], f"AGT-R4: {name} was refused"
    assert ask({"name": "find", "arguments": {"words": "a" * 100}})[0], "AGT-R4: 100 characters were refused"
    assert ask({"name": "look"})[0] == [("look", {})]
    for params in ({"name": "find", "arguments": {"words": "a" * 101}}, {"name": "read", "arguments": {"ids": [1], "text": "mine"}}, {"name": "read", "arguments": {"ids": [1], "ids ": [1]}},
                   {"name": "read", "arguments": {"ids": ["1"]}}, {"name": "read", "arguments": {"ids": [True]}}, {"name": "find", "arguments": {"words": "a\ud800"}}, {"name": "find", "arguments": None},
                   {"name": "find", "arguments": {"words": "a"}, "text": "x"}, {"name": "bash", "arguments": {}}, {"name": ["look"]}, {"arguments": {}}, [], "look", None):
        came, said = ask(params)
        assert came == [] and said.startswith("REFUSED USAGE") and "mine" not in said, f"AGT-R4: {params!r} did something, or was answered {said!r}"


VALUES = st.one_of(st.none(), st.booleans(), st.integers(-3, 60), st.floats(allow_nan=False, allow_infinity=False), st.text(max_size=3), st.just("a" * 101), st.lists(st.integers(-1, 5), max_size=3), st.lists(st.text(max_size=2), max_size=2),
                   st.dictionaries(st.text(max_size=2), st.integers(), max_size=2))


@every(st.tuples(st.sampled_from(sorted(RIGHT)), st.sampled_from(["add", "change", "drop"]), st.sampled_from(["address", "words", "id", "ids", "all", "result", "next", "text", "url", ""]), VALUES))
def test_agt_r4_one_change_of_a_right_call(name, how, field, value):
    """Judged by a second, plain reading of the form."""
    args = json.loads(json.dumps(RIGHT[name]))
    if how == "drop":
        args.pop(field, None)
    else:
        args[field] = value
    whole = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and v == int(v) and v >= 0  # noqa: E731
    numbers = lambda v, least, most: isinstance(v, list) and least <= len(v) <= most and all(whole(n) for n in v) and len(set(v)) == len(v)  # noqa: E731
    good = {"address": lambda v: isinstance(v, str) and 0 < len(v) <= 500, "words": lambda v: isinstance(v, str) and 0 < len(v) <= 100, "id": whole, "ids": lambda v: numbers(v, 1, 50),
            "all": lambda v: isinstance(v, bool), "result": lambda v: v in ("found", "nothing_new", "not_readable"), "next": lambda v: numbers(v, 0, 20)}
    fields = {"open": "address", "find": "words", "scroll": "", "click": "id", "back": "", "look": "?all", "read": "ids", "done": "result ?next"}[name].split()
    right = args.keys() <= {f.strip("?") for f in fields} and all(f in args for f in fields if f[0] != "?") and all(good[f](v) for f, v in args.items() if f in good)
    came, said = ask({"name": name, "arguments": args})
    assert bool(came) == right and said.startswith("REFUSED") != right, f"AGT-R4: {name}({args!r}) {'was refused' if right else 'did something'}"


# --- AGT-R5 -----------------------------------------------------------------------------------------------

def test_agt_r5_the_edges_of_the_time_and_of_the_calls():
    now = [0.0]
    s = launch.Session(Counts(), clock=lambda: now[0])
    now[0] = 14 * 60 + 59
    assert s.call({"name": "look"}).startswith("ok") and s.over is None, "AGT-R5: ended after 14 min 59 s"
    now[0] = 15 * 60 + 1
    assert s.over == "time" and s.call({"name": "look"}).startswith("REFUSED"), "AGT-R5: goes on after 15 min 1 s"
    s = launch.Session(Counts(), clock=lambda: 0.0)
    said = [s.call({"name": "look"}) for _ in range(41)]
    assert said[39].startswith("ok") and said[40].startswith("REFUSED") and s.over == "calls" and len(s.tools.came) == 40, "AGT-R5: 40 calls"  # type: ignore[attr-defined]


@every(st.tuples(st.lists(st.tuples(st.sampled_from(["look", "bad", "done", "noise"]), st.floats(0, 200)), max_size=60)), at_once=1)
def test_agt_r5_any_history(steps):
    now, tools = [0.0], Counts()
    s = launch.Session(tools, clock=lambda: now[0])
    calls = 0
    for what, wait in steps:
        now[0] += wait
        open_ = s.over is None
        assert open_ == (calls < 40 and now[0] < 900 and tools.result is None), f"AGT-R5: {'open' if open_ else 'over'} after {calls} calls and {now[0]:.0f} s"
        before = len(tools.came)
        if what == "noise":
            s.answer(b"{")
            continue
        s.call({"name": "done", "arguments": {"result": "found"}} if what == "done" else {"name": what})
        calls += open_
        assert len(tools.came) - before == (open_ and what != "bad"), "AGT-R4 and AGT-R5: a call did something, or did not"


def test_agt_r5_messages_that_are_no_calls_end_the_session_too():
    s = launch.Session(Counts())
    for _ in range(launch.LINES + 1):
        s.answer(b'{"jsonrpc": "2.0", "id": 1, "method": "tools/list"}')
    assert s.over


@pytest.mark.parametrize("line", [b"null", b"1", b'"x"', b'{"jsonrpc": "2.0", "id": 1.5, "method": "ping"}', b'{"id": 1, "method": "ping"}', b'{"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "find", "arguments": {"words": NaN}}}'])
def test_agt_r4_what_is_no_message(line):
    s = launch.Session(Counts())
    assert "error" in json.loads(s.answer(line)) and s.calls == 0  # type: ignore[arg-type]
