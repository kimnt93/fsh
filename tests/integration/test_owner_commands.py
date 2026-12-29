"""`fsh forget` and `fsh person merge` in a real terminal (FSH-09): only the user gives them, nothing takes the place of the typed id, and the helper
process knows nothing of what was forgotten. Everybody here is invented."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from fsh.core import content, migrations, person_merge, persons, platform, runs
from fsh.core.db import connect
from fsh.core.output import CliError
from tests import stores
from tests.conftest import old_database
from tests.integration import terminal
from tests.integration.daemon_home import Home

TEXT = "web:essay"
WORD = "zyzzogeton"
ESSAY = platform.content_record(TEXT, "web", "article", url="https://pages.example/essay", title="An essay", fetch_method="test",
                               segments=[{"kind": "paragraph", "text": f"A {WORD} jumps over the gap, and nobody has seen it before.", "locator": {"para": 0}}])
AS_IF = {"FSH_YES": "1", "FSH_BY": "owner", "FSH_FORGET": f"content:{TEXT}"}


@pytest.fixture
def home(tmp_path):
    """Two people, a text with a word that no other has, and a run."""
    conn = connect(tmp_path / "knowledge.db")
    migrations.migrate(conn)
    run = runs.start_run(conn, "test", "g", "manual", "none")
    for pid, name in (("ada-example", "Ada Example"), ("ada-other", "Ada Example")):
        persons.upsert(conn, {"id": pid, "canonical_name": name}, run)
    content.add_content(conn, ESSAY, run)
    conn.close()
    return tmp_path, str(run)


def not_the_user(typed: str) -> list[dict]:
    """What a program can do, and what a user does who does not want it."""
    return [dict(types=f"{typed}\n", stdin=False), dict(types=f"{typed}\n", stdout=False), dict(types=f"{typed}\n", stdin=False, stdout=False), dict(types="yes\n"), dict(types="\n"), dict(types=f"{typed}x\n"), dict(types="\x04")]


def places(folder: Path, word: str) -> int:
    return sum(data.lower().count(word.encode()) for data in stores.all_bytes(folder / "knowledge.db"))


@pytest.mark.parametrize("how", range(7))
def test_fgt_r1_only_the_typed_id_forgets(home, how):
    folder, _ = home
    given = not_the_user(f"content:{TEXT}")[how]
    got = terminal.fsh(folder, "forget", f"content:{TEXT}", **AS_IF, **given)
    assert got["ok"] is False and got["error"]["code"] == "USAGE", f"FGT-R1: {given}: {got}"
    assert places(folder, WORD) > 0, "nothing has changed"


def test_fgt_r1_the_user_types_the_id_and_the_word_is_nowhere(home):
    folder, run = home
    for option in ("--yes", "--force", "--id", "--run"):
        got = terminal.fsh(folder, "forget", f"content:{TEXT}", option, types="\n")
        assert got["ok"] is False and got["error"]["code"] == "USAGE", f"FGT-R1: no option takes the place of the typed id: {got}"
    got = terminal.fsh(folder, "forget", f"content:{TEXT}", types=f"content:{TEXT}\n", code=stores.FORGETS)
    assert got["ok"] and got["data"]["forgotten"] == f"content:{TEXT}", got
    assert places(folder, WORD) == 0, "FGT-R1"
    assert terminal.fsh(folder, "forget", f"content:{TEXT}", types="\n")["error"]["code"] == "GONE"
    assert terminal.fsh(folder, "forget", "content:web:never", types="\n")["error"]["code"] == "NOT_FOUND"
    assert terminal.fsh(folder, "forget", "card:1", types="\n")["error"]["code"] == "USAGE"


def test_fgt_r1_the_helper_process_knows_nothing_of_it_any_more():
    """It held the vectors and the pages of the database in memory, and answered with them."""
    h = Home()
    try:
        conn = connect(Path(h.db))
        run = runs.start_run(conn, "test", "g", "manual", "none")
        content.add_content(conn, ESSAY, run)
        conn.close()
        assert h.fsh("embed", "sync", "--run", str(run), alone=True).returncode == 0
        h.up()
        before = h.pid()
        ask = ("search", WORD, "--types", "contents", "--mode", "hybrid")
        assert before and TEXT in h.fsh(*ask, person=True).stdout
        got = terminal.fsh(Path(h.home), "forget", f"content:{TEXT}", types=f"content:{TEXT}\n", code=stores.FORGETS, **{k: v for k, v in h.env().items() if k.startswith(("FSH_", "XDG_", "EMBED")) and k != "FSH_HOME"})
        assert got["ok"], got
        assert h.pid() != before, "FGT-R1: the helper process ends first"
        h.up()
        answers = [h.fsh(*ask, person=True).stdout, h.fsh(*ask, person=True, alone=True).stdout]
        assert all(json.loads(a)["ok"] and TEXT not in a and "jumps over" not in a for a in answers), f"FGT-R1: {answers}"
    finally:
        h.close()


# --- merge -----------------------------------------------------------------------------------------------------------------------------

def test_mrg_r5_only_a_human_in_a_terminal_merges_without_proof(home):
    folder, run = home
    line = ("person", "merge", "--from", "ada-other", "--into", "ada-example", "--run", run)
    for how in not_the_user("ada-other"):
        got = terminal.fsh(folder, *line, **AS_IF, **how)
        assert got["ok"] is False and got["error"]["code"] in ("USAGE", "CONFLICT"), f"MRG-R5: {how}: {got}"
    assert terminal.fsh(folder, *line, "--by", "agent", types="ada-other\n")["error"]["code"] == "CONFLICT", "MRG-R5: an agent in a terminal is no human"
    conn = connect(folder / "knowledge.db")
    assert persons.resolve_id(conn, "ada-other") == "ada-other"
    got = terminal.fsh(folder, *line[:-2], types="ada-other\n")  # the owner needs no run
    assert got["ok"] and (got["data"]["status"], got["data"]["by"]) == ("merged", "owner"), got
    number = str(got["data"]["merge_id"])
    undo = ("person", "merge", "--undo", number, "--run", run)
    for how in not_the_user(number):
        assert terminal.fsh(folder, *undo, **AS_IF, **how)["ok"] is False, f"MRG-R5: {how}: only the user takes back what the user has done"
    assert persons.resolve_id(conn, "ada-other") == "ada-example"
    assert terminal.fsh(folder, *undo, types=f"{number}\n")["data"]["status"] == "undone"
    assert persons.resolve_id(conn, "ada-other") == "ada-other"
    conn.close()


def test_mrg_r5_the_user_says_who_it_is_not_and_who_it_is_and_the_two_are_not_merged(tmp_path):
    folder = tmp_path
    conn = connect(folder / "knowledge.db")
    migrations.migrate(conn)
    run = runs.start_run(conn, "test", "g", "manual", "none")
    for pid in ("ada-one", "ada-two"):
        persons.upsert(conn, {"id": pid, "canonical_name": "Ada Example"}, run)
    content.add_content(conn, ESSAY, run)
    asked = persons.match(conn, run, given=[{"content_id": TEXT, "role": "account", "name": "Ada Example", "platform": "x", "account_id": "88"}])[0]
    conn.close()
    rid = str(asked["review_id"])

    def decide(*how: str) -> dict:
        return terminal.fsh(folder, "review", "decide", rid, "--as", *how, "--reason", "I know them", types=f"{rid}\n")
    assert decide("not-same", "--person", "ada-one")["data"]["by"] == "owner" and decide("same", "--person", "ada-two")["data"]["status"] == "settled"
    for a, b in (("ada-two", "ada-one"), ("ada-one", "ada-two")):
        got = terminal.fsh(folder, "person", "merge", "--from", a, "--into", b, types=f"{a}\n")
        assert got["ok"] is False and got["error"]["code"] == "CONFLICT" and "not the same person" in got["error"]["message"], f"MRG-R5: {got}"
    assert decide("reopen")["ok"]
    got = terminal.fsh(folder, "person", "merge", "--from", "ada-two", "--into", "ada-one", types="ada-two\n")
    assert got["ok"] and got["data"]["status"] == "merged", f"MRG-R5: {got}"


# --- migration 012 ---------------------------------------------------------------------------------------------------------------------

NEW = {"person_merges", "person_merge_rows", "forgotten", "forget_salt", "forget_work", "card_suspensions"}


def test_migration_012_adds_its_tables_and_changes_nothing_else(tmp_path):
    conn = connect(old_database(tmp_path / "knowledge.db"))
    folder = tmp_path / "migrations"
    shutil.copytree(terminal.ROOT / "migrations", folder, ignore=shutil.ignore_patterns("012*", "013*", "020*", "022*", "__pycache__"))
    migrations.migrate(conn, folder)
    run = runs.start_run(conn, "test", "g", "manual", "none")
    persons.upsert(conn, {"id": "ada-example", "canonical_name": "Ada Example"}, run)
    conn.execute("INSERT INTO contents (id, platform, content_type, title, process_status) VALUES ('web:a', 'web', 'article', 'One', 'new')")
    asked = persons.match(conn, run, given=[{"content_id": "web:a", "role": "guest", "name": "Ada Example"}])[0]
    persons.decide(conn, asked["review_id"], "not-same", "another employer", person="ada-example", by="owner", run_id=run)
    # Before the migration, reading works as before, and what needs it says what to run.
    assert persons.get(conn, "ada-example")["canonical_name"] == "Ada Example" and persons.review_list(conn)["reviews"] is not None
    for call in (lambda: person_merge.merges(conn), lambda: person_merge.merge(conn, "ada-example", "example-swing-trader", run)):
        with pytest.raises(CliError) as e:
            call()
        assert "fsh kb migrate" in (e.value.hint or "")

    things = lambda: {r[0]: r[1] for r in conn.execute("SELECT name, sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'")}
    rows = lambda: {t: [tuple(r) for r in conn.execute(f'SELECT * FROM "{t}" ORDER BY rowid')] for t, sql in before.items() if sql and sql.startswith("CREATE TABLE") and t != "schema_migrations" and "WITHOUT ROWID" not in sql}
    before = things()
    kept = rows()
    shutil.copy(next((terminal.ROOT / "migrations").glob("012*")), folder)
    done = migrations.migrate(conn, folder)
    assert done["applied"] == ["012_merge_and_forget"] and [Path(p).is_file() for p in done["backups"]] == [True]
    after = things()
    assert {k: after[k] for k in before} == before and rows() == kept
    new = set(after) - set(before)
    assert NEW <= new and all(k in NEW or k.startswith("idx_") for k in new), new
    assert migrations.migrate(conn, folder)["applied"] == [] and things() == after and rows() == kept
    assert person_merge.merges(conn) == []
    conn.close()
