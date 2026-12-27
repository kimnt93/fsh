"""Migration 016 is younger than 017: a database that has 017 already gets it once, and a new one gets both in order."""

from __future__ import annotations

import shutil

from fsh.core import config, content, migrations
from fsh.core.db import connect
from fsh.core.runs import start_run
from tests.conftest import old_database

RECORD = {"id": "web:invented-1", "platform": "web", "content_type": "post", "url": "https://invented.localhost/ana/status/1", "title": "", "author": {"handle": "ana"}, "published_at": "2026-12-01T00:00:00Z", "fetch_method": "browser",
          "segments": [{"seq": 0, "kind": "post", "locator": {}, "text": "Rates stay high for longer than most people think."}], "extra": {"browser": {"site": "invented", "steps_version": 0}}}


def schema(conn) -> set[tuple]:
    return {tuple(r) for r in conn.execute("SELECT type, name, sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'")}


def works(conn) -> None:
    run = start_run(conn, "test", "g", "manual", "none")
    assert content.add_read(conn, RECORD, run, session=31) == "web:invented-1" and content.add_read(conn, RECORD, run) is None
    assert tuple(conn.execute("SELECT content_id, site, steps_version, session FROM browser_texts").fetchone()) == ("web:invented-1", "invented", 0, 31)


def test_a_database_that_has_017_already(tmp_path):
    before = tmp_path / "before"
    shutil.copytree(config.migrations_dir(), before, ignore=shutil.ignore_patterns("016*"))
    for start in ("new", "old"):
        path = tmp_path / start / "knowledge.db"
        path.parent.mkdir()
        conn = connect(old_database(path) if start == "old" else path)
        migrations.migrate(conn, migrations_dir=before)
        assert 17 in migrations.applied_versions(conn) and 16 not in migrations.applied_versions(conn)
        assert migrations.migrate(conn)["applied"] == ["016_what_the_browser_reads"] and migrations.migrate(conn)["applied"] == []
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        works(conn)
        if start == "new":
            fresh = connect(tmp_path / "fresh.db")
            migrations.migrate(fresh)
            assert schema(conn) == schema(fresh)
            fresh.close()
        conn.close()


def test_a_new_database_gets_it_in_order(tmp_path):
    conn = connect(tmp_path / "knowledge.db")
    applied = migrations.migrate(conn)["applied"]
    assert applied == sorted(applied) and [a[:3] for a in applied if a[:3] in ("016", "017")] == ["016", "017"]
    works(conn)
    conn.close()
