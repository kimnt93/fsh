"""Migration 021 (FSH-15): the mistakes that the gate of a skill lets both versions repeat. One new table over a store of main, on both databases: no row changes."""

from __future__ import annotations

import pytest

from fsh.core import db, migrations, outside
from fsh.core.output import CliError
from tests import stores
from tests.integration.test_migration_020 import fill, folder

NAME = "021_the_gate"
ROW = ("INSERT INTO mistakes (skill, number, version, old_version, cause, token, given_json, key_json, program, model, run_id, added_at) "
       "VALUES (?, ?, ?, 'old', 'a cause', ?, '{\"question\": \"plantedword\"}', '{\"answer\": \"new\", \"person\": null}', 'claude', 'default', 1, '2026-12-30T00:00:00Z')")


def rows(c) -> dict[str, list[str]]:
    return {t: sorted(repr(tuple(r)) for r in c.execute(f"SELECT * FROM {t}")) for t in db.tables(c) if not t.startswith(("sqlite_", "fsh_n")) and "_fts" not in t and t not in ("schema_migrations", "mistakes")}


@pytest.fixture
def before(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    c = stores.memory()
    migrations.migrate(c, folder(tmp_path, "019"))
    with db.transaction(c):
        fill(c)
    (tmp_path / "main").mkdir()
    migrations.migrate(c, folder(tmp_path / "main", "020"))
    yield c
    c.close()


def test_every_row_stays_and_the_table_holds_its_rules(before):
    old = rows(before)
    assert not db.has(before, "mistakes")
    assert migrations.migrate(before)["applied"][0] == NAME and migrations.migrate(before)["applied"] == []
    assert {t: r for t, r in rows(before).items() if t in old} == old and db.broken_links(before) == []
    before.execute(ROW, ("fsh-people", 1, "v1", "t1"))
    before.execute(ROW, ("fsh-people", 1, "v2", "t2"))
    before.execute(ROW, ("fsh-cards", 1, "v1", "t3"))
    assert [tuple(r) for r in before.execute("SELECT id, old_runs, old_solved, new_runs, new_solved FROM mistakes ORDER BY id")] == [(i, 0, 0, 0, 0) for i in (1, 2, 3)]
    for bad in (("fsh-people", 1, "v1", "t4"), ("fsh-people", 2, "v1", "t1"), ("fsh-read", 1, "v1", "t5")):
        with pytest.raises(db.IntegrityError):
            before.execute(ROW, bad)
    before.execute("DELETE FROM agent_sessions")
    assert outside.COLUMNS["mistakes"].columns.keys() == {"given_json", "key_json"}


def test_an_older_store_is_asked_to_migrate(before):
    from fsh.core import mistakes
    with pytest.raises(CliError) as e:
        mistakes.must_have(before)
    assert "fsh kb migrate" in str(e.value.hint)
