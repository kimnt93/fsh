"""Migration 019: the table of the locked sessions, on a new database and on one that has 017 with or without 016. 018 belongs to other work: nothing depends on their order, but 020 on all of them."""

from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path

import pytest

from fsh.core import migrations
from fsh.core.db import connect
from tests.conftest import old_database

ROOT = Path(__file__).resolve().parents[2]
NAME = "019_agent_sessions"


def folder(tmp_path: Path, *without: str) -> Path:
    """The migrations of the product without these numbers."""
    d = tmp_path / "migrations"
    shutil.copytree(ROOT / "migrations", d, ignore=lambda _, names: [n for n in names if n[:3] in without or n == "__pycache__"])
    return d


def everything(c: sqlite3.Connection) -> dict[str, list[str]]:
    tables = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' AND name NOT IN ('schema_migrations', 'agent_sessions') AND sql NOT LIKE '%VIRTUAL%'")]
    return {t: sorted(map(repr, map(tuple, c.execute(f"SELECT * FROM {t}")))) for t in tables}


@pytest.mark.parametrize("without", [("019", "020", "022"), ("016", "019", "020", "022")])
def test_it_comes_once_and_no_row_changes(tmp_path, without):
    d = folder(tmp_path, *without)
    c = connect(tmp_path / "home" / "knowledge.db")
    migrations.migrate(c, d)
    c.execute("INSERT INTO contents (id, platform, content_type, process_status) VALUES ('web:a', 'web', 'article', 'new')")
    before = everything(c)
    shutil.copy(ROOT / "migrations" / f"{NAME}.sql", d)
    done = migrations.migrate(c, d)
    assert done["applied"] == [NAME] and len(done["backups"]) == 1
    assert everything(c) == before and c.execute("SELECT COUNT(*) FROM agent_sessions").fetchone()[0] == 0
    assert migrations.migrate(c, d)["applied"] == []
    if "016" in without:  # a number that comes later is still taken
        shutil.copy(ROOT / "migrations" / "016_what_the_browser_reads.sql", d)
        assert migrations.migrate(c, d)["applied"] == ["016_what_the_browser_reads"]
    c.close()


def test_a_new_database_and_an_old_one_get_all_in_order(tmp_path):
    names = sorted({p.stem for p in (ROOT / "migrations").iterdir() if p.name[:3].isdigit()})
    c = connect(tmp_path / "new" / "knowledge.db")
    assert migrations.migrate(c)["applied"] == names and NAME in names
    c.close()
    c = connect(old_database(tmp_path / "old" / "knowledge.db"))
    done = migrations.migrate(c)["applied"]
    assert done == sorted(done) and NAME in done and migrations.migrate(c)["applied"] == []
    c.close()
