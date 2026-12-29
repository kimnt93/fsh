"""FPG-1: the same commands in the same order, once on SQLite and once on a server, answer the same: rows, their order, the links between them and the codes of
errors, and leave the same rows behind. The commands are those of `kb_cases.py`, drawn in any order. `LOGIC_CASES` sets the number of drawn commands, five to a history."""

from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from hypothesis import strategies as st

from fsh.commands.db import load_seed
from fsh.core import db, eval_cli, lite, pg
from fsh.run import Ctx, run
from logic.every import every
from tests import stores
from tests.integration import kb_cases as kb

pytestmark = pytest.mark.xdist_group("server")
# Commands about the database itself, which say what it is, and those that name another file.
OTHER = {"doctor", "backup", "migrate", "init", "schema", "embed"}
STARTS = [n for n in kb.SCENARIOS if n not in ("new", "old schema")]
POOL = [(name, i) for name in STARTS for i, case in enumerate(kb.SCENARIOS[name]) if case.argv and case.argv[0] not in OTHER and not case.env and "--db" not in case.argv and tuple(case.argv[:2]) != ("person", "avatar")]


@pytest.fixture(autouse=True, scope="module")
def _the_file_and_the_server():
    with stores.files_are_files():
        yield


@pytest.fixture(scope="module")
def ready(tmp_path_factory) -> Iterator[tuple[Path, str]]:
    folder = tmp_path_factory.mktemp("both")
    kb.prepare(folder, "database") if not stores.POSTGRES else _old_file(folder)
    yield stores.twice(folder / "home/knowledge.db")


def _old_file(folder: Path) -> None:
    (folder / "home").mkdir()
    conn = sqlite3.connect(folder / "home/knowledge.db")
    conn.executescript((kb.ROOT / "tests/fixtures/old_home/knowledge.sql").read_text(encoding="utf-8"))
    conn.close()


@contextmanager
def settings(env: dict[str, str]) -> Iterator[None]:
    before = dict(os.environ)
    os.environ.update(env)
    try:
        yield
    finally:
        os.environ.clear()
        os.environ.update(before)


def play(folder: Path, env: dict[str, str], case: kb.Case, now: str, who: str) -> tuple[int, Any]:
    """What one command answers, without the times of now."""
    from fsh.core import config
    since = time.time() - 60
    for file, body in case.files.items():
        (folder / file).write_text(body if isinstance(body, str) else json.dumps(body), encoding="utf-8")
    argv = [a.replace("{dir}", str(folder)) for a in case.argv]
    with settings({**env, "FSH_HOME": str(folder), "FSH_EMBED_PROVIDER": "hashing"}):
        where = str(config.db_path())
        reply = run(["kb", *[a for a in argv if a != "--ui"]], Ctx(db=where, home=str(folder), cwd=str(folder), provider="hashing", model="", run_id=None, ui="--ui" in argv, width=120, now=now, stdin=case.stdin, caller=who))
    out = re.sub(r" *(\x1b\[2m)?\d+ ms\b", r"\1<ms>", kb.plain(reply.out, folder, since)).replace(where, "<store>").replace(where.replace("/", "\\/"), "<store>")
    try:
        return reply.code, json.loads(out)
    except ValueError:
        return reply.code, out


def rows(env: dict[str, str]) -> dict[str, list[str]]:
    """Every row of every table, without times and drawn numbers."""
    with settings(env):
        conn = lite.connect(Path(env["FSH_DB"])) if env["FSH_DB"] else pg.connect(stores._server(env["DATABASE_DSN"].rpartition("/")[2].partition("?")[0]))
    try:
        names = [t for t in db.tables(conn) if "_fts" not in t and not t.startswith("sqlite_") and t not in ("schema_migrations", "forget_salt", "vector_log", "common_words")]
        return {t: sorted(re.sub(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", "<time>", repr(tuple(r))) for r in db.tuples(conn, f"SELECT * FROM {t}")) for t in names}
    finally:
        conn.close()


def where_not(a: Any, b: Any, at: str = "") -> str:
    """The first place in which two answers differ."""
    if type(a) is type(b) and isinstance(a, (list, tuple)) and len(a) == len(b):
        return next((d for n, (x, y) in enumerate(zip(a, b)) if (d := where_not(x, y, f"{at}[{n}]"))), "")
    if isinstance(a, dict) and isinstance(b, dict) and list(a) == list(b):
        return next((d for k in a if (d := where_not(a[k], b[k], f"{at}.{k}"))), "")
    if a == b and type(a) is type(b):
        return ""
    same = max(len(os.path.commonprefix([str(a), str(b)])) - 40, 0)
    return f"{at}: {str(a)[same:same + 300]!r} on SQLite, {str(b)[same:same + 300]!r} on PostgreSQL"


def compare(ready: tuple[Path, str], steps: list[tuple[str, int]], who: str) -> None:
    folder, now = Path(tempfile.mkdtemp(prefix="fsh-two-")), time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    try:
        both = stores.pair(folder, ready)
        for name, i in steps:
            case = kb.SCENARIOS[name][i]
            a, b = (play(folder, env, case, now, who) for env in both)
            assert not (d := where_not([a[1], a[0]], [b[1], b[0]])), f"FPG-R1: {who}: {' '.join(case.argv)}: {d}, after {[' '.join(kb.SCENARIOS[n][k].argv) for n, k in steps]}"
        a, b = (rows(env) for env in both)
        assert not (d := where_not(a, b)), f"FPG-R1: other rows are left: {d}, after {[' '.join(kb.SCENARIOS[n][k].argv) for n, k in steps]}"
    finally:
        shutil.rmtree(folder)


@pytest.mark.parametrize("who", ["person", "agent"])
@pytest.mark.parametrize("name", STARTS)
def test_fpg_r1_a_scenario_answers_the_same_on_both(name, who, ready):
    compare(ready, [step for step in POOL if step[0] == name], who)


def test_fpg_r1_any_commands_in_any_order(ready):
    writes = [(n, i) for n, i in POOL if "--run" in kb.SCENARIOS[n][i].argv]
    step = st.one_of(st.sampled_from(writes), st.sampled_from(POOL))

    @every(st.tuples(st.lists(step, min_size=4, max_size=10), st.sampled_from(["person", "agent"])), at_once=1, steps=5)
    def check(steps, who):
        compare(ready, steps, who)
    check()


@pytest.mark.parametrize("mode", ["lexical", "semantic", "hybrid"])
def test_fpg_r1_the_evaluation_set_gets_the_same_marks_on_both(mode, tmp_path, monkeypatch):
    """`fsh eval score search`: every question of the set, asked with its own words, finds the same cards in the same order."""
    monkeypatch.setenv("FSH_EMBED_PROVIDER", "hashing")
    for name, path in eval_cli.case_files("search"):
        question = eval_cli.read(path)["question"]
        (tmp_path / f"{name}.query_card.json").write_text(json.dumps({"intent": "find_rules", "subject": question, "terms": ["risk_per_trade", "breakout"], "aliases": question.split()[:12]}), encoding="utf-8")
    said = []
    real = eval_cli.cards_mod.search_cards
    for on in ("sqlite", "postgres"):
        ranked: list[Any] = []

        def noted(*args: Any, **kw: Any) -> Any:
            found = real(*args, **kw)
            ranked.append([(r["card"]["id"], r.get("score")) for r in found["results"]])
            return found

        def scratch(root: Path) -> Any:
            conn = stores.memory(ready=True, on=on)
            load_seed(conn)
            return conn
        monkeypatch.setattr(eval_cli.cards_mod, "search_cards", noted)
        monkeypatch.setattr(eval_cli, "scratch_db", scratch)
        said.append((eval_cli.score_search(tmp_path, mode), ranked))
    assert not (d := where_not(*said)), f"FPG-R1: {d}"
    assert not [f for f in said[0][0]["failures"] if "query card" in f["reason"]], said[0][0]
    assert len(said[0][1]) >= 15 and said[0][0]["metrics"]["recall@10"] > 0.3
