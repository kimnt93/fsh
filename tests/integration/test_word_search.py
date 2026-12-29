"""SRH-R9 (issue 4, Notes): a word search (`--mode lexical`) never loads vectors. The mode is checked before vectors are asked for, for every
type, for `fsh search`, `fsh kb search` and `fsh kb card search`, and for the mode that the answer reports."""

from __future__ import annotations

import json
import subprocess
import sys

import pytest

from fsh.core import config, embed, search
from tests.conftest import clean_env, make_card, make_decision
from tests.integration.test_vectors import hashing, new_card

# The command itself in a new process, which tells afterwards what was loaded and which columns of `embeddings` were read.
WATCHED = """
import json, os, sqlite3, sys
read, real = [], sqlite3.connect
def connect(*a, **k):
    c = real(*a, **k)
    c.set_authorizer(lambda what, table, column, *_: read.append(column) or 0 if what == sqlite3.SQLITE_READ and table == "embeddings" else 0)
    return c
sqlite3.connect = connect
if os.environ.get("DATABASE_BACKEND"):  # a server: every statement that names a vector
    from fsh.core import pg
    raw = pg.Connection.raw
    pg.Connection.raw = lambda self, text, *a, **k: (read.append("vector") if "embeddings" in text else None, raw(self, text, *a, **k))[1]
from fsh.core import caller
caller.judge = lambda *_: ("person", "")  # an agent gets no text
from fsh.cli import main
sys.argv = ["fsh", *sys.argv[1:]]
try:
    main()
except SystemExit as e:
    assert not e.code, e.code
print(json.dumps({"loaded": sorted(sys.modules), "embed": type(sys.modules["fsh.core.embed"]).__name__, "read": read}), file=sys.stderr)
"""
HEAVY = {"numpy", "yaml", "fastembed", "onnxruntime"}
TYPES = ("cards", "contents", "persons", "skills")


@pytest.fixture
def everything(seeded, run_id):
    """A hit by words of every type, and a vector of every kind."""
    from fsh.core import cards
    c = seeded
    cards.commit_decisions(c, [make_decision(make_card())], run_id)
    c.execute("UPDATE contents SET language = 'en'")
    c.execute("UPDATE persons SET bio = 'trades the breakout', trading_style = 'breakout'")
    c.execute("INSERT INTO person_skills (person_id, category, skill_name, title, content_markdown, source_card_ids_json, produced_by) VALUES ('example-swing-trader', 'overview', 's', 'breakout rules', 'x', '[1]', 'x')")
    hashing().sync(c, embed.KINDS)
    assert {r[0] for r in c.execute("SELECT DISTINCT kind FROM embeddings WHERE length(vector) > 0")} == set(embed.KINDS)
    return c


def watched(*argv: str) -> tuple[dict, dict]:
    p = subprocess.run([sys.executable, "-c", WATCHED, *argv], capture_output=True, text=True, env=clean_env(FSH_DB=str(config.db_path())), timeout=120)
    assert p.returncode == 0, p.stdout + p.stderr
    return json.loads(p.stdout), json.loads(p.stderr.splitlines()[-1])


@pytest.mark.parametrize("argv, types", [
    (("search", "breakout"), TYPES), (("kb", "search", "breakout"), TYPES),
    *[(("search", "breakout", "--types", t), (t,)) for t in TYPES],
    (("search", "breakout", "--person", "example-swing-trader"), ("cards", "skills")),
    (("kb", "card", "search", "--text", "breakout"), None), (("card", "search", "--text", "breakout"), None)])
def test_srh_r9_a_word_search_loads_no_vector(everything, argv, types):
    said, seen = watched(*argv, "--mode", "lexical")
    assert not HEAVY & set(seen["loaded"]), f"SRH-R9: loaded {HEAVY & set(seen['loaded'])}"
    assert seen["embed"] == "_Waiting" and seen["read"] == [], "SRH-R9: vectors were asked for"
    assert said["data"]["mode"] == "lexical" and said["warnings"] == [] and said["data"]["results"]
    if types:
        assert {h["type"] for h in said["data"]["results"]} >= set(types) and all("vec" not in h["ranks"] for h in said["data"]["results"])


def test_the_watch_sees_a_search_by_meaning(everything):
    """The same words without the mode do load all of it, so the test above can fail."""
    said, seen = watched("search", "breakout")
    assert said["data"]["mode"] == "hybrid" and "numpy" in seen["loaded"] and seen["embed"] == "module" and "vector" in seen["read"]


# --- under `fsh/commands/_late.py`, which answers `has_vectors` until there is a vector of the kind ---------------------

def test_only_empty_vectors_are_none(everything):
    everything.execute("UPDATE embeddings SET vector = x''")
    for mode in ("auto", "hybrid"):
        said, _ = watched("search", "breakout", "--mode", mode)
        assert said["data"]["results"] and all("vec" not in h["ranks"] for h in said["data"]["results"])
        assert bool(said["warnings"]) is (mode == "hybrid") and said["data"]["mode"] == ("lexical" if mode == "auto" else mode)


FIRST_USE = """
import sys, threading
sys.setswitchinterval(1e-5)
import fsh.run
from fsh.core import embed
gate, got = threading.Barrier(8), []
def use():
    gate.wait(30)
    got.append(embed.shared())
threads = [threading.Thread(target=use) for _ in range(8)]
[t.start() for t in threads]; [t.join() for t in threads]
assert len(got) == 8 and len({id(v) for v in got}) == 1, "each thread would load the model and the vectors for itself"
assert type(got[0]) is embed.Vectors
"""


def test_threads_that_come_together_get_one_vectors():
    subprocess.run([sys.executable, "-c", FIRST_USE], check=True, env=clean_env(), timeout=60)


def test_a_search_uses_the_vectors_it_is_given(conn, run_id):
    """What a long-running process passes on: every type is searched with its vectors, not with those of the module."""
    new_card(conn, "gap breakout")
    v = hashing()
    v.sync(conn, ["card"])
    v.model = "mine"
    conn.execute("UPDATE embeddings SET model = 'mine'")
    assert search.search(conn, "gap", mode="hybrid", types=["cards"], vectors=v)["warnings"] == []
    assert "model mine, not" in search.search(conn, "gap", mode="hybrid", types=["cards"])["warnings"][0]
    v.model = "next"
    assert "model mine, not next" in search.search(conn, "gap", mode="hybrid", types=["cards"], vectors=v)["warnings"][0]
