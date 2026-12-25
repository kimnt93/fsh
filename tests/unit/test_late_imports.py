"""The heavy libraries wait until they are used: every command imports `cards.py`, and through it `embed.py`."""

from __future__ import annotations

import json
import subprocess
import sys

from tests.conftest import clean_env

HEAVY = {"numpy", "yaml", "fastembed", "onnxruntime", "jsonschema", "httpx", "huggingface_hub"}


def loaded_after(code: str) -> set[str]:
    out = subprocess.run([sys.executable, "-c", f"import json, sys\n{code}\nprint(json.dumps(sorted(sys.modules)))"], capture_output=True, text=True, check=True, env=clean_env())
    return set(json.loads(out.stdout.splitlines()[-1]))


def test_the_search_of_a_command_loads_no_heavy_library():
    """In any order: `_late` stands in the place of `embed` as soon as `fsh.run` is imported."""
    for order in ("fsh.core.cards, fsh.core.search, fsh.core.eval_cli", "fsh.core.eval_cli, fsh.core.search, fsh.core.cards", "fsh.core.search, fsh.core.embed, fsh.core.cards"):
        assert loaded_after(f"import fsh.run, {order}") & HEAVY == set(), order


def test_a_new_vectors_loads_only_numpy():
    assert loaded_after("from fsh.core.embed import Vectors\nVectors('fastembed', 'BAAI/bge-small-en-v1.5', 'data/models')") & HEAVY == {"numpy"}


def test_a_group_imported_by_itself_loads_them_late_too():
    """The trap: whoever imports a module of `fsh/commands` without `fsh.run` must not get `embed` at once through `cards`."""
    for group in ("search", "card", "embed", "person", "_call"):
        assert loaded_after(f"import fsh.commands.{group}, fsh.core.cards") & HEAVY == set(), group
    assert loaded_after("import fsh.commands.search, fsh.core.search as s\ns.search.__name__\nfrom fsh.core import embed\nembed.KINDS") >= {"fsh.core.embed"}


def test_the_question_to_the_helper_process_loads_next_to_nothing():
    """What every warm answer waits for: no parser, no database and no subprocess before the daemon has said something."""
    code = """
from fsh import cli, daemon, run
argv = ['card', 'get', '1']
ctx = cli.caller(argv, False)
daemon.code_id()
daemon.is_off()
try:
    daemon.request('/nonexistent', argv, ctx._asdict(), '')
except FileNotFoundError:
    pass
daemon._reply({'code': 0, 'out': '', 'err': ''})"""
    loaded = loaded_after(code)
    assert loaded & {*HEAVY, "argparse", "sqlite3", "subprocess", "socket", "selectors", "hashlib", "shutil", "logging", "loguru", "fsh.commands._call", "fsh.core.cards"} == set()
