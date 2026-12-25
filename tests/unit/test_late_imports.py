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
