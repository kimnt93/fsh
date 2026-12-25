"""Every command imports cards, search and embed, so the heavy libraries wait until they are used."""

from __future__ import annotations

import json
import subprocess
import sys

from tests.conftest import clean_env

HEAVY = {"numpy", "yaml", "fastembed", "onnxruntime", "jsonschema", "httpx", "huggingface_hub"}


def loaded_after(code: str) -> set[str]:
    out = subprocess.run([sys.executable, "-c", f"import json, sys\n{code}\nprint(json.dumps(sorted(sys.modules)))"], capture_output=True, text=True, check=True, env=clean_env())
    return set(json.loads(out.stdout.splitlines()[-1]))


def test_importing_search_loads_no_heavy_library():
    assert loaded_after("import fsh.core.search, fsh.core.cards, fsh.core.embed") & HEAVY == set()


def test_a_new_vectors_loads_nothing_yet():
    assert loaded_after("from fsh.core.embed import Vectors\nVectors('fastembed', 'BAAI/bge-small-en-v1.5', 'data/models')") & HEAVY == set()
