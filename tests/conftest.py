from __future__ import annotations

import importlib.util
import json
import os
import shutil
import signal
import sqlite3
import subprocess
import tempfile
import time
from pathlib import Path

# No test may see the real home folder: `~` and every setting are taken away before fsh is imported (it reads `.env` then).
if shutil.which("uv") and "UV_CACHE_DIR" not in os.environ:
    os.environ["UV_CACHE_DIR"] = subprocess.run(["uv", "cache", "dir", "--color", "never"], capture_output=True, text=True).stdout.strip()
os.environ["HOME"] = tempfile.mkdtemp(prefix="fsh-test-home-")
OWN_SETTINGS = ("FSH_", "FINSOCNET_", "KNOWLEDGE_DB_PATH", "DATABASE_", "POSTGRES_", "PG", "BROWSER_PROFILE_DIR", "AUDIO_DOWNLOAD_DIR")

import pytest

from tests import stores  # reads DATABASE_BACKEND, which goes below
from fsh.core import config, migrations
from fsh.core.db import connect
from fsh.core.runs import start_run
from tests.net import clock, net, user_home  # noqa: F401 - fixtures

for _name in [n for n in os.environ if n.startswith(OWN_SETTINGS)]:
    del os.environ[_name]
stores.lead_there()

# No test starts the helper process by accident: it is off here and in `clean_env`, and the tests of the daemon switch it on for themselves
# (`tests/integration/daemon_home.py`). A daemon keeps the PATH of the command that started it, so this entry names the test run it belongs to.
os.environ["FSH_NO_DAEMON"] = "1"
RUN_MARK = "/nonexistent/fsh-tests-"
if "PYTEST_XDIST_WORKER" not in os.environ:
    os.environ["PATH"] = f"{os.environ.get('PATH', '/usr/bin:/bin')}:{RUN_MARK}{os.getpid()}"

# No test leaves this machine: neither this process nor a Python that it starts (`tests/guard/sitecustomize.py`).
GUARD = Path(__file__).parent / "guard"
os.environ["FSH_TEST_GUARD"] = os.path.join(os.environ["HOME"], "left-this-machine.txt")
os.environ["PYTHONPATH"] = os.pathsep.join(p for p in (str(GUARD), os.environ.get("PYTHONPATH", "")) if p)
_spec = importlib.util.spec_from_file_location("fsh_test_guard", GUARD / "sitecustomize.py")
_guard = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_guard)

FIXTURES = Path(__file__).parent / "fixtures"


def daemons_of(mark: str) -> dict[int, str]:
    """The living helper processes with this entry in their PATH, and their home folders."""
    found = {}
    for p in Path("/proc").glob("[0-9]*/environ"):
        try:
            env = dict(e.split("=", 1) for e in p.read_bytes().decode("utf-8", "replace").split("\0") if "=" in e)
        except OSError:  # gone, or of another user
            continue
        if "FSH_DAEMON_CODE" in env and mark in env.get("PATH", "").split(":"):
            found[int(p.parent.name)] = env.get("FSH_HOME", "")
    return found


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        if why := stores.only_sqlite(item.nodeid):
            item.add_marker(pytest.mark.skip(reason=f"SQLite alone: {why}"))


def pytest_sessionfinish(session: pytest.Session) -> None:
    shutil.rmtree(os.environ["HOME"], ignore_errors=True)
    stores.end_of_run()
    if "PYTEST_XDIST_WORKER" in os.environ:
        return
    mark, until = f"{RUN_MARK}{os.getpid()}", time.monotonic() + 5
    while (left := daemons_of(mark)) and time.monotonic() < until:
        time.sleep(0.1)
    if left:  # a test has not stopped the daemon it started: the run fails, and the daemon ends
        print(f"\nhelper processes that a test left behind: {left}")
        session.exitstatus = pytest.ExitCode.TESTS_FAILED
        for pid in left:
            os.kill(pid, signal.SIGTERM)


def clean_env(**settings: str) -> dict[str, str]:
    """The environment for a command in a process of its own: no setting of this machine, not even from a `.env` (it never replaces an
    empty value, and an empty value counts as not set)."""
    empty = {n: "" for n in ("FSH_HOME", "FSH_DB", "FINSOCNET_ROOT", "FINSOCNET_HOME", "KNOWLEDGE_DB_PATH", "DATABASE_BACKEND", "DATABASE_DIR", "DATABASE_DSN", "BROWSER_PROFILE_DIR")}
    env = {**{k: v for k, v in os.environ.items() if not k.startswith((*OWN_SETTINGS, stores.GIVEN))}, **empty, "FSH_EMBED_PROVIDER": "hashing", "FSH_NO_DAEMON": "1", **settings}
    return {**env, **stores.on_the_server(env, settings)}


def old_database(path: Path, server: bool = True) -> Path:
    """The database that the code before the new name wrote (`tests/fixtures/old_home/`). A server never had that code: there it has every migration.
    `server=False`: the file itself, whatever this run is for."""
    path.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(path)
    c.executescript((FIXTURES / "old_home" / "knowledge.sql").read_text(encoding="utf-8"))
    c.execute("PRAGMA journal_mode = WAL")
    c.close()
    if server:
        stores.settle(path)
    return path


def left_this_machine() -> list[str]:
    """What the guard has stopped since the last call."""
    log = Path(os.environ["FSH_TEST_GUARD"])
    found = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
    log.unlink(missing_ok=True)
    return found


@pytest.fixture(autouse=True)
def _nothing_leaves_this_machine():
    yield
    if found := left_this_machine():
        pytest.fail(f"this test wanted to leave the machine: {found}")


@pytest.fixture(autouse=True, scope="module")
def _no_database_of_a_file_stays():
    yield from stores.only_here()


@pytest.fixture(autouse=True)
def _no_database_stays(_no_database_of_a_file_stays):
    yield from stores.only_here()


@pytest.fixture(autouse=True)
def _never_the_data_of_this_checkout(tmp_path_factory, monkeypatch):
    monkeypatch.setenv("FINSOCNET_ROOT", str(tmp_path_factory.getbasetemp() / "no-repo"))


@pytest.fixture
def repo(tmp_path, monkeypatch) -> Path:
    """A throw-away repo root with data/ and the real migrations, so tests never touch data/knowledge.db."""
    root = tmp_path / "repo"
    (root / "data" / "transcripts").mkdir(parents=True)
    shutil.copytree(Path(__file__).resolve().parents[1] / "migrations", root / "migrations")
    for pages in (Path(__file__).resolve().parents[1] / "skills").glob("*/session"):  # what the sessions follow
        shutil.copytree(pages, root / "skills" / pages.parent.name / "session")
    shutil.copytree(Path(__file__).resolve().parents[1] / "config", root / "config")
    for f in (FIXTURES / "transcripts").glob("*.json"):
        shutil.copy(f, root / "data" / "transcripts" / f.name)
    monkeypatch.setenv("FINSOCNET_ROOT", str(root))
    monkeypatch.setenv("KNOWLEDGE_DB_PATH", "data/knowledge.db")
    monkeypatch.delenv("FSH_RUN_ID", raising=False)
    return root


@pytest.fixture
def conn(repo):
    c = connect(config.db_path())
    migrations.migrate(c)
    yield c
    c.close()


@pytest.fixture
def person(monkeypatch) -> None:
    """The commands that this test calls are asked by a person: an agent outside a session gets no word of a text. A command in a process of its own: `as_person.py`."""
    monkeypatch.setattr("fsh.core.caller.judge", lambda *_: ("person", ""))


@pytest.fixture
def run_id(conn) -> int:
    return start_run(conn, "test", "pytest", "manual", "test-model")


def reddit_record(**over):
    rec = json.loads((FIXTURES / "content" / "reddit_thread.json").read_text())
    rec.update(over)
    return rec


@pytest.fixture
def reddit():
    return reddit_record


@pytest.fixture
def seeded(conn, run_id):
    """DB with the vocabulary seed, a person, and a transcript content to cite."""
    from fsh.core import content, vocab
    seed = json.loads((Path(__file__).resolve().parents[1] / "skills/fsh-cards/references/vocabulary_seed.json").read_text())
    vocab.add(conn, seed, run_id)
    conn.execute("INSERT INTO persons (id, canonical_name) VALUES ('example-swing-trader', 'Example Swing Trader')")
    segs = [
        {"seq": 0, "kind": "transcript", "locator": {"start_sec": 0, "end_sec": 20},
         "text": "so what I do is, once it's up like 3, 4 days after the breakout I sell a third, a quarter maybe,"},
        {"seq": 1, "kind": "transcript", "locator": {"start_sec": 20, "end_sec": 40},
         "text": "and then the rest I just trail with the 10-day, and if it closes below the 10 I'm out. On slower names I use the 20."},
        {"seq": 2, "kind": "transcript", "locator": {"start_sec": 40, "end_sec": 60},
         "text": "I never hold a loser overnight hoping it comes back, that is how accounts blow up."},
    ]
    content.add_content(conn, {"id": "youtube:abc123def45", "platform": "youtube", "content_type": "video", "fetch_method": "yt-dlp", "title": "Selling into strength",
                               "segments": segs}, run_id)
    return conn


def make_card(**over):
    card = {
        "card_version": 1, "kind": "rule", "domain": "trading_strategy", "category": "trade_management",
        "subject": "partial profit then moving-average trailing exit after breakout",
        "claim": "IF breakout position AND 3-5 days since entry THEN EXIT_PARTIAL 1/4-1/3 of position THEN EXIT remainder UNTIL first tf_daily close below ma_10",
        "conditions": ["position entered on breakout", "3-5 trading days since entry"],
        "action": "EXIT_PARTIAL", "horizon": "swing_weeks", "instruments": ["equities"], "regime": [],
        "terms": ["breakout", "partial_profit", "trailing_stop", "ma_10", "tf_daily"],
        "aliases": ["10-day", "sell a third"], "entities": [],
        "numbers": {"partial_fraction": "1/4-1/3", "partial_after_days": "3-5"},
        "evidence_level": "claimed", "invalidation": None, "notes": None,
        "citation": {"content_id": "youtube:abc123def45", "segment_seq": 0,
                     "quote": "once it's up like 3, 4 days after the breakout I sell a third, a quarter maybe",
                     "speaker": {"person_id": "example-swing-trader", "handle": None, "role": "owner", "confidence": 0.95}},
    }
    card.update(over)
    return card


def make_decision(card=None, decision="new", candidate_ids=(), target=None, **over):
    d = {"new_card": card or make_card(), "candidate_ids": list(candidate_ids), "decision": decision,
         "rationale": "test decision" if candidate_ids else "no candidates"}
    if target is not None:
        d["target_card_id"] = target
    d.update(over)
    return d
