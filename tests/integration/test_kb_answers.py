"""Every command of the database answers as before the split of `kb_cli.py`: the recorded answers of `kb_cases.py`, replayed as processes and
again as calls of `run()` in this one, and the recorded tree of the old parser."""

from __future__ import annotations

import argparse
import copy
import json
import os
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import pytest

from fsh import cli, commands
from fsh.run import READS, Ctx, reads, run
from tests import as_person, stores
from tests.integration import kb_cases as kb

FSH = str(Path(sys.executable).parent / "fsh")
# The answers are those of a person: an agent outside a session is told less since FSH-14 (`tests/integration/test_text_lock.py`).
PERSON = [sys.executable, "-c", as_person.MAIN, "kb"]
OLD_PARSER = json.loads((kb.ANSWERS / "parsers.json").read_text(encoding="utf-8"))
# The one wanted difference: `query --db X` read the default database and now reads X, where nobody is stored.
# Since the three tools share a folder (DB-4), the help of `--db` says something else.
DB_HELP = ("database path (default: FSH_DB, else knowledge.db in the home folder; see `fsh home`)", "a database file, before every setting (`fsh home` shows which one is used, and why)")
WANTED = {("new", ("query", "--db", "{dir}/named.db", "--sql", "SELECT COUNT(*) AS n FROM persons")): ('"rows":[{"n":1}]', '"rows":[{"n":0}]')}


# --- what argparse itself says differs between versions of Python: the old parser, built again, says it here -----

class _Said(Exception):
    pass


class _Old(argparse.ArgumentParser):
    columns = 120

    def __init__(self, **kw: Any) -> None:
        super().__init__(formatter_class=lambda prog: argparse.HelpFormatter(prog, width=_Old.columns - 2), **kw)
        self.color = False

    def error(self, message: str):  # type: ignore[override]
        raise _Said("error", message)

    def print_help(self, file: Any = None) -> None:
        raise _Said("help", self.format_help())


def _build(said: dict[str, Any], parser: _Old) -> _Old:
    for a in said["actions"]:
        if a["does"] == "_HelpAction":
            continue
        kw = {k: a[k] for k in ("help", "metavar", "required", "choices", "nargs", "default") if k in a}
        if a["does"] == "_SubParsersAction":
            sub = parser.add_subparsers(dest=a["dest"], required=a.get("required", False), parser_class=_Old)
            for name, inner in a["parsers"].items():
                _build(inner, sub.add_parser(name, **({"help": a["helps"][name]} if name in a["helps"] else {})))
            continue
        if a["does"] == "_StoreTrueAction":
            kw = {k: v for k, v in kw.items() if k != "nargs"} | {"action": "store_true"}
        elif a["does"] == "_AppendAction":
            kw["action"] = "append"
        if a.get("option_strings"):
            kw["dest"] = a["dest"]
        else:
            kw.pop("required", None)
        if "type" in a:
            kw["type"] = {"int": int, "float": float}[a["type"]]
        parser.add_argument(*(a.get("option_strings") or [a["dest"]]), **kw)
    return parser


@pytest.fixture(scope="module")
def old_parser() -> argparse.ArgumentParser:
    built = _build(OLD_PARSER, _Old(prog=OLD_PARSER["prog"], description=OLD_PARSER["description"]))
    assert kb.tree(built) == OLD_PARSER
    return built


def wanted_parser() -> dict[str, Any]:
    text = json.dumps(OLD_PARSER)
    assert DB_HELP[0] in text
    return json.loads(text.replace(*DB_HELP))


NEW_PARSER = _build(wanted_parser(), _Old(prog=OLD_PARSER["prog"], description=OLD_PARSER["description"]))


def says(parser: argparse.ArgumentParser, argv: list[str]) -> tuple[str, str]:
    """What the parser itself answers: ("help" or "error", its text), or nothing."""
    try:
        parser.parse_args(argv)
    except _Said as e:
        return e.args  # type: ignore[return-value]
    return "", ""


# A usage error of argparse is compared by its kind and by all that fsh gives it: the argument, the value, each choice in its order. Python 3.14.4 writes
# the choices without quotes, 3.14.7 with them, and 3.12 a number that is the wrong value without them, too.
SAYS = {"wrong choice": r"argument (\S+): invalid choice: (.*?) \(choose from (.*)\)", "wrong type": r"argument (\S+): invalid (\w+) value: (.*)", "no value": r"argument (\S+): expected (one argument|at least one argument|\d+ arguments)",
        "missing": r"the following arguments are required: (.*)", "unknown": r"unrecognized arguments: (.*)"}


def kind_of(message: str) -> tuple[str, ...]:
    for kind, form in SAYS.items():
        if m := re.fullmatch(form, message, re.S):
            return (kind, m[1], *(c.strip("'") for c in (m[2], *m[3].split(", ")))) if kind == "wrong choice" else (kind, *m.groups())
    raise AssertionError(f"argparse says something else here: {message}")


def test_a_usage_error_is_the_same_only_with_the_same_argument_value_and_choices():
    said = "argument --rating: invalid choice: '5' (choose from '-1', '0', '1')"
    assert kind_of(said) == kind_of(said.replace("'-1', '0', '1'", "-1, 0, 1")) == kind_of(said.replace("'", "")) == ("wrong choice", "--rating", "5", "-1", "0", "1")
    for old, new in (("--rating", "--rate"), ("'5'", "'6'"), ("'0', ", ""), ("'0', '1'", "'1', '0'"), ("invalid choice: '5' (choose from '-1', '0', '1')", "expected one argument")):
        assert kind_of(said) != kind_of(said.replace(old, new)), new
    with pytest.raises(AssertionError):
        kind_of("give a query")


def expected(name: str, old_parser: argparse.ArgumentParser) -> list[dict[str, Any]]:
    """The recorded answers of a scenario, with the wanted difference and with help and usage errors in the words of this Python."""
    out = copy.deepcopy(kb.answers(name))
    for want, case in zip(out, kb.SCENARIOS[name]):
        _Old.columns = int(case.env.get("COLUMNS", 120))
        if change := WANTED.get((name, tuple(want["argv"]))):
            assert want["out"].count(change[0]) == 1
            want["out"] = want["out"].replace(*change)
        argv = [a for a in want["argv"] if a != "--ui"]
        kind, text = says(old_parser, argv)
        if kind:
            if kind == "help":
                then, want["out"] = want["out"], says(NEW_PARSER, argv)[1]
            elif want["out"].startswith("{"):
                then = json.loads(want["out"])["error"]["message"]
                want["out"] = want["out"].replace(*(json.dumps(t, ensure_ascii=False) for t in (then, text)))
            else:  # drawn for a person
                continue
            if kind == "error":  # the parser built again says the same as the old one did
                assert kind_of(then) == kind_of(text), want["argv"]
            elif sys.version_info[:2] == (3, 14):  # recorded with it
                assert then == text, want["argv"]
    return out


# With a server these answers name other things, and only here: all the rest of each answer is the recorded one. A server has the tables of today from its first
# migration on (019), no copies that fsh makes, a login for the questions of agents, and an address where SQLite has a file.
_SAYS_WHERE, _THE_SERVER = {"data.db", "data.made", "data.applied", "data.pending", "data.backups", "data.summaries.003_v2_schema", "data.summaries.020_six_skills", "warnings"}, {"data.migrations", "data.sqlite_version", "data.postgres_version", "data.server", "warnings"}
_NO_COPY = {"ok", "data", "error"}
SERVER_SAYS = {("init",): _SAYS_WHERE, ("init", "--db", "{dir}/new/k.db"): _SAYS_WHERE, ("migrate", "--dry-run"): _SAYS_WHERE, ("migrate",): _SAYS_WHERE, ("doctor",): _THE_SERVER, ("doctor", "--repair-fts"): _THE_SERVER, ("backup",): _NO_COPY, ("backup", "--to", "data/backups/one.db"): _NO_COPY,
               ("person", "list"): {"error.message"}, ("schema",): {"data.tables"}, ("schema", "--table", "nosuch"): {"error.hint"},
               ("query", "--sql", "SELECT COUNT(*) AS n FROM persons"): {"error.code", "error.message", "error.hint"},  # SQLite has no words of fsh for a file that is not there
               ("query", "--db", "{dir}/named.db", "--sql", "SELECT COUNT(*) AS n FROM persons"): {"ok", "data", "error"}}  # `--db` means the file, and `init` made its store on the server


def without(said: Any, places: set[str], at: str = "") -> Any:
    return {k: without(v, places, f"{at}{k}.") for k, v in said.items() if at + k not in places} if isinstance(said, dict) else said


def on_a_server(name: str, got: list[dict[str, Any]], want: list[dict[str, Any]]) -> None:
    """Of the two scenarios that begin with an old file or with none, what stands in `SERVER_SAYS` is left out on both sides."""
    for g, w in zip(got, want):
        words = tuple(w["argv"])
        if "is older than this version of fsh" in w["out"]:
            assert g["code"] == 0 and json.loads(g["out"])["ok"], words
            g["code"], g["out"] = w["code"], w["out"]
        elif words in SERVER_SAYS and g != w:
            assert g["code"] == w["code"] or words[0] in ("backup", "query"), words
            assert words[0] != "backup" or (g["code"], json.loads(g["out"])["error"]["code"]) == (2, "UNSUPPORTED")
            a, b = (without(json.loads(x["out"]), SERVER_SAYS[words]) for x in (g, w))
            assert a == b, words
            assert "Traceback" not in g["err"] and "password" not in g["err"].lower()
            g.update(w)


def assert_same(name: str, got: list[dict[str, Any]], want: list[dict[str, Any]]) -> None:
    assert [g["argv"] for g in got] == [w["argv"] for w in want] == [case.argv for case in kb.SCENARIOS[name]]
    if stores.POSTGRES and name in ("database", "new"):
        on_a_server(name, got, want)
    for g, w in zip(got, want):
        assert g == w, f"{name}: {w['argv']}"


# --- the answers ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("name", kb.SCENARIOS)
def test_every_command_answers_as_before_the_split(name, old_parser):
    assert_same(name, kb.replay(name, PERSON), expected(name, old_parser))


def state(folder: Path) -> dict[str, Any]:
    """Every file below a folder, and the content of every database: a write into the WAL counts, a checkpoint does not."""
    import hashlib
    import sqlite3
    out: dict[str, Any] = {}
    for f in sorted(p for p in folder.rglob("*") if p.is_file() and not p.name.endswith(("-wal", "-shm"))):
        data = f.read_bytes()
        if data[:15] == b"SQLite format 3":
            conn = sqlite3.connect(f)
            names = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name")]
            out[str(f)] = {"schema": conn.execute("PRAGMA schema_version").fetchone(), **{n: conn.execute(f'SELECT * FROM "{n}"').fetchall() for n in names}}
            conn.close()
        else:
            out[str(f)] = hashlib.sha256(data).hexdigest()
    return {**out, **stores.all_rows(folder)}


# `person avatar add|fetch` keep their pictures in the home folder that the environment names: `media.py` takes no other yet.
NEEDS_THE_HOME_OF_THE_PROCESS = ("person", "avatar")


@pytest.mark.parametrize("name", kb.SCENARIOS)
def test_calls_in_one_process_answer_the_same_and_reads_change_nothing(name, old_parser, monkeypatch):
    """`run()` with everything the caller has in `Ctx`, while the environment of this process says something else."""
    folder, since = Path(tempfile.mkdtemp(prefix="fsh-kb-")), time.time()  # before `prepare`, which stores times of now
    try:
        kb.prepare(folder, name)
        for k, v in {"FSH_HOME": "/nonexistent", "FSH_DB": "/nonexistent/k.db", "FSH_RUN_ID": "77", "FSH_UI": "1", "COLUMNS": "33", "FSH_EMBED_PROVIDER": "hashing"}.items():
            monkeypatch.setenv(k, v)
        got = []
        for case in kb.SCENARIOS[name]:
            for file, body in case.files.items():
                (folder / file).write_text(body if isinstance(body, str) else json.dumps(body), encoding="utf-8")
            env = kb.environment(folder, case.env)
            home = env["FSH_HOME"]
            argv = [a.replace("{dir}", str(folder)) for a in case.argv]
            ctx = Ctx(db=env["FSH_DB"] or env["KNOWLEDGE_DB_PATH"] or f"{home}/knowledge.db", home=home, cwd=str(folder), provider="hashing", model="", run_id=int(env["FSH_RUN_ID"] or 0) or None,
                      ui="--ui" in argv or env["FSH_UI"] == "1", width=int(env["COLUMNS"]), now=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), stdin=case.stdin, caller="person")
            words = [a for a in argv if a != "--ui"]
            before = state(folder) if reads(words) else None
            with monkeypatch.context() as m:
                if tuple(words[:2]) == NEEDS_THE_HOME_OF_THE_PROCESS:
                    m.setenv("FSH_HOME", home)
                reply = run(["kb", *words], ctx)
            if before is not None:
                assert state(folder) == before, f"{case.argv} is in READS and changed something"
            got.append({"argv": case.argv, "code": reply.code, "out": kb.plain(without_colours(reply.out), folder, since), "err": kb.errors(kb.plain(reply.err, folder, since))})
        want = expected(name, old_parser)
        for g, w in zip(got, want):  # what migrations tell the log is not part of a reply
            w["err"] = g["err"] if w["err"] and "Traceback" not in w["err"] and "<traceback>" not in w["err"] else w["err"]
        assert_same(name, got, want)
    finally:
        shutil.rmtree(folder)


def without_colours(out: str) -> str:
    """As the client writes it into a pipe: without colours."""
    return re.sub(r"\x1b\[[0-9;]*m", "", out)


# --- the names ------------------------------------------------------------------------------------------

def leaves(said: dict[str, Any], words: tuple[str, ...] = ()) -> set[tuple[str, ...]]:
    subs = [a["parsers"] for a in said["actions"] if "parsers" in a]
    return {leaf for parsers in subs for n, p in parsers.items() for leaf in leaves(p, (*words, n))} if subs else {words}


COMMANDS = leaves(OLD_PARSER)


def test_every_command_and_option_is_still_there():
    assert kb.tree(commands.whole_parser(118)) == wanted_parser()


def test_every_command_has_recorded_answers():
    seen = {tuple(case.argv[:n]) for cases in kb.SCENARIOS.values() for case in cases for n in (1, 2, 3)}
    assert COMMANDS <= seen


# Written down here a second time on purpose: a new command must be put into one of the two lists.
WRITES = {tuple(line.split()) for line in """
init, migrate, backup, doctor, prune, run start, run end, lesson add, lesson update, feedback add, feedback handle, source upsert, source cursor, content add, content claim,
content done, content fail, content link-duplicate, vocab add, vocab update, vocab merge, vocab export, card commit, card merge, card retire, card update, card undo,
card link, card unlink, card quote, citation attribute, decision review, person upsert, person alias add, person alias remove, person link add, person link remove,
person match, review decide, person appearance add, person appearance remove, person avatar add, person avatar fetch, person merge, person remove, rulebook upsert, queue add, queue next, queue update, queue remove, seen mark,
embed sync, translate put, translate set-language, gap add, gap update, history mark
""".replace("\n", " ").split(",")}


def test_every_command_is_known_as_a_read_or_as_a_write():
    now = {("rulebook", *w[1:]) if w[0] == "skill" else w for w in COMMANDS}
    assert not READS & WRITES
    assert {"unknown to the test": now - READS - WRITES, "gone": (READS | WRITES) - now} == {"unknown to the test": set(), "gone": set()}


def test_a_write_that_is_listed_as_a_read_fails_instead_of_writing(tmp_path, monkeypatch):
    from fsh import run as module
    kb.prepare(tmp_path, "run")
    db = str(tmp_path / "home/knowledge.db")
    ctx = Ctx(db, str(tmp_path / "home"), str(tmp_path), "hashing", "", 1, False, 0, "2026-12-25T10:00:00Z", None)
    argv = ["gap", "add", "--query", "what", "--verdict", "no_answer"]
    monkeypatch.setattr(module, "READS", READS | {("gap", "add")})
    before = state(tmp_path)
    reply = run(argv, ctx)
    assert reply.code == 1 and "readonly" in reply.out and state(tmp_path) == before
    monkeypatch.undo()
    assert run(argv, ctx).code == 0 and state(tmp_path) != before


def test_every_group_answers_without_kb():
    assert set(cli.GROUPS) == set(commands.TABLE) - {"skill"} | {"rulebook"} and len(cli.GROUPS) == len(set(cli.GROUPS))
    assert not set(cli.GROUPS) & (set(cli.PASSTHROUGH) - {"feedback"})
    assert cli._is_kb(["kb", "skill", "list"]) and not cli._is_kb(["skill", "list"]) and not cli._is_kb(["feedback", "card", "1", "+1"]) and not cli._is_kb([])
    for words in COMMANDS:
        if words[0] != "skill":
            assert cli._is_kb(list(words)), words
            assert reads(list(words)) == reads(["kb", *words]) == (words in READS), words


def _both(tmp_path: Path, *lines: str) -> list[tuple[int, str, str]]:
    import subprocess
    since = time.time()
    kb.prepare(tmp_path, "card")
    out = []
    for line in lines:
        p = subprocess.run([FSH, *line.split()], capture_output=True, text=True, cwd=tmp_path, env=kb.environment(tmp_path, {}), timeout=60)
        out.append((p.returncode, kb.plain(p.stdout, tmp_path, since), p.stderr))
    return out


@pytest.mark.parametrize("new, old", [("card get 1 --citations", "kb card get 1 --citations"), ("person list", "kb person list"), ("rulebook list", "kb skill list"), ("rulebook get nosuch", "kb skill get nosuch"),
                                      ("kb rulebook list", "kb skill list"), ("feedback list", "kb feedback list"), ("stats", "kb stats"), ("stats --ui", "kb stats --ui"), ("card list --help", "kb card list --help"),
                                      ("search breakout", "kb search breakout"), ("card get 99", "kb card get 99"), ("--ui card get 1", "kb card get 1 --ui")])
def test_the_short_name_gives_the_same_answer(new, old, tmp_path):
    a, b = _both(tmp_path, new, old)
    assert a == b and a[0] in (0, 5) and a[1]


def test_stats_is_json_and_text_only_for_people(tmp_path):
    (code, out, _), (_, drawn, _), (_, bare, _), (_, short, _), (no_skill, _, said) = _both(tmp_path, "stats", "stats --ui", "", "feedback card 1 +1 good", "nosuch list")
    assert code == 0 and json.loads(out)["command"] == "kb.stats"
    assert not drawn.startswith("{") and "kb.stats" in drawn
    assert "FSH KNOWLEDGE BASE" in bare  # `fsh` alone keeps its summary
    assert json.loads(short)["ok"] is True
    assert no_skill == 2 and "invalid choice" in said  # not a name of ours


def test_the_old_door_still_answers(tmp_path):
    """A script outside fsh may call `fsh.core.kb_cli.main`, as the one of the old skill did."""
    import subprocess
    since = time.time()
    kb.prepare(tmp_path, "card")
    say = lambda *cmd: subprocess.run([*cmd], capture_output=True, text=True, cwd=tmp_path, env={**os.environ, **kb.environment(tmp_path, {})}, timeout=60)
    a, b = say(sys.executable, "-c", "from fsh.core.kb_cli import main; main()", "card", "get", "1"), say(FSH, "kb", "card", "get", "1")
    assert a.returncode == b.returncode == 0 and kb.plain(a.stdout, tmp_path, since) == kb.plain(b.stdout, tmp_path, since)
