"""Migration 017: what an agent proposes, on an old home folder and on databases of version 11 and 13. The numbers 014 to 016 belong to other work and are not here:
nothing depends on their order."""

from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path

import pytest

from fsh.core import audit, forget, migrations, person_merge, persons
from fsh.core.db import connect
from fsh.core.output import CliError
from tests.conftest import old_database
from tests.integration import forget_world

ROOT = Path(__file__).resolve().parents[2]
NAME = "017_what_an_agent_proposes"


def folder(tmp_path: Path, last: int) -> Path:
    """The migrations up to this one."""
    d = tmp_path / "migrations"
    shutil.copytree(ROOT / "migrations", d, ignore=lambda _, names: [n for n in names if n[:3].isdigit() and int(n[:3]) > last or n == "__pycache__"])
    return d


def columns(c: sqlite3.Connection) -> list[str]:
    return [r[1] for r in c.execute("PRAGMA table_info(person_decisions)")]


def everything(c: sqlite3.Connection, only: list[str]) -> dict[str, list[tuple]]:
    """Every row, of the decisions only the columns from before."""
    tables = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' AND name <> 'schema_migrations' AND sql NOT LIKE '%VIRTUAL%'")]
    return {t: sorted(map(repr, map(tuple, c.execute(f"SELECT {', '.join(only) if t == 'person_decisions' else '*'} FROM {t}")))) for t in tables}


@pytest.mark.parametrize("version", [11, 13])
def test_no_row_changes_and_a_backup_comes_first(tmp_path, version):
    d = folder(tmp_path, version)
    c = connect(tmp_path / "home" / "knowledge.db")
    migrations.migrate(c, d)
    assert max(migrations.applied_versions(c)) == version
    c.execute("INSERT INTO persons (id, canonical_name) VALUES ('ada', 'Ada')")
    c.execute("INSERT INTO person_reviews (id, kind, subject, said_json, status) VALUES (1, 'mention', 'called ada', '{\"name\": \"Ada\"}', 'settled'), (2, 'mention', 'called bo', '{\"name\": \"Bo\"}', 'owner')")
    c.execute("INSERT INTO person_decisions (review_id, answer, person_id, reason, quote, by) VALUES (1, 'same', 'ada', 'r', 'q', 'agent'), (1, 'not_same', 'ada', 'r', 'q', 'agent'), (2, 'owner', NULL, 'r', '', 'agent')")
    before, old = everything(c, columns(c)), columns(c)
    shutil.copy(ROOT / "migrations" / f"{NAME}.sql", d)
    done = migrations.migrate(c, d)
    assert done["applied"] == [NAME] and len(done["backups"]) == 1
    assert columns(c) == [*old, "proposed", "ground", "seconds"] and everything(c, old) == before
    assert {tuple(r) for r in c.execute("SELECT proposed, ground, seconds FROM person_decisions")} == {(None, None, None)}
    kept = sqlite3.connect(done["backups"][0])
    assert [r[1] for r in kept.execute("PRAGMA table_info(person_decisions)")] == old and kept.execute("SELECT COUNT(*) FROM person_decisions").fetchone()[0] == 3
    kept.close()
    again = migrations.migrate(c, d)
    assert again["applied"] == [] and everything(c, old) == before
    c.close()


def test_the_old_home_folder(tmp_path):
    c = connect(old_database(tmp_path / "home" / "knowledge.db"))
    done = migrations.migrate(c)
    assert NAME in done["applied"] and done["backups"] and migrations.migrate(c)["applied"] == []
    assert audit.run(c)["people_review"]["agents"] == {} and persons.for_owner(c)["reviews"] == []
    c.close()


@pytest.mark.parametrize("version", [10, 11, 13])
def test_before_the_migration_a_command_says_what_to_run(tmp_path, version):
    c = connect(tmp_path / "home" / "knowledge.db")
    migrations.migrate(c, folder(tmp_path, version))
    if version == 13:  # the audit itself needs 013
        assert audit.run(c)["people_review"] == {"wait_for_an_agent": 0, "wait_for_the_owner": 0, "owner_minutes_last_7_days": 0.0, "agents": {}}
    if version >= 11:
        c.execute("INSERT INTO persons (id, canonical_name) VALUES ('ada', 'Ada Example')")
        c.execute("INSERT INTO contents (id, platform, content_type, process_status) VALUES ('web:a', 'web', 'article', 'new')")
        rid = persons.match(c, None, given=[{"content_id": "web:a", "role": "guest", "name": "Ada Example"}])[0]["review_id"]  # type: ignore[arg-type]
        assert persons.review_list(c)["reviews"][0]["id"] == rid, "reading goes on"
    else:
        rid = 1
    for call in (lambda: persons.decide(c, rid, "same", "r", "Ada Example", person="ada", ground="detail"), lambda: persons.decide(c, rid, "new", "r", by="owner"), lambda: persons.for_owner(c)):
        with pytest.raises(CliError) as e:
            call()
        assert e.value.code == "CONFLICT" and "fsh kb migrate" in (e.value.hint or "")
    c.close()


def test_what_the_columns_take(tmp_path):
    c = connect(tmp_path / "knowledge.db")
    migrations.migrate(c)
    c.execute("INSERT INTO person_reviews (id, kind, subject, said_json) VALUES (1, 'mention', 'a', '{}')")

    def row(**given: object) -> None:
        given = {"review_id": 1, "answer": "owner", "reason": "r", "quote": "", "by": "agent", **given}
        c.execute(f"INSERT INTO person_decisions ({', '.join(given)}) VALUES ({', '.join('?' * len(given))})", list(given.values()))
    for good in ({"proposed": "same", "ground": "page"}, {"proposed": "not_same", "ground": "not-true"}, {"answer": "new", "ground": "other-id"}, {"by": "owner", "seconds": 0}, {"by": "owner", "seconds": 300}, {}):
        row(**good)
    for bad in ({"proposed": "owner"}, {"proposed": "same", "by": "owner"}, {"proposed": "same", "answer": "same"}, {"ground": "because"}, {"seconds": -1}, {"seconds": 301}):
        with pytest.raises(sqlite3.IntegrityError):
            row(**bad)
    assert {w for words in persons.evidence.GROUNDS.values() for w in words} == {"page", "link", "detail", "id", "name", "other-id", "not-true", "company", "parody"}
    c.close()


def test_forgetting_a_text_with_these_words_leaves_the_proposal_whole(tmp_path):
    """The words of the columns are the program's own: a text that holds them takes none of them along."""
    c = forget_world.build(tmp_path / "knowledge.db")
    words = "page link detail id name other-id not-true company parody same new not_same no_person"
    c.execute("UPDATE content_segments SET text = text || ? WHERE content_id = ?", (f" {words}", forget_world.TEXT))
    c.execute("INSERT INTO person_reviews (id, kind, subject, said_json, status) VALUES (90, 'mention', 'called ben', '{\"name\": \"Ben\"}', 'owner')")
    grounds = [("same", w) for w in ("page", "link", "detail", "id")] + [("not_same", w) for w in ("name", "other-id", "not-true")] + [("no_person", w) for w in ("company", "parody")]
    c.executemany("INSERT INTO person_decisions (review_id, answer, person_id, reason, quote, by, proposed, ground) VALUES (90, 'owner', ?, 'r', 'q', 'agent', ?, ?)", [(forget_world.SOMEBODY, *g) for g in grounds])
    forget.forget(c, forget_world.ITEMS["content"])
    assert [tuple(r) for r in c.execute("SELECT proposed, ground FROM person_decisions WHERE review_id = 90 ORDER BY id")] == grounds
    # A person whom a proposal names goes with it; the question still waits, for the owner alone.
    c.execute("INSERT INTO person_decisions (review_id, answer, person_id, reason, quote, by, proposed, ground) VALUES (90, 'owner', ?, 'r', 'q', 'agent', 'same', 'page')", (forget_world.PERSON,))
    c.execute("DELETE FROM person_decisions WHERE review_id = 90 AND person_id = ?", (forget_world.SOMEBODY,))
    forget.forget(c, forget_world.ITEMS["person"])
    assert persons.proposal(c, 90) is None and c.execute("SELECT status FROM person_reviews WHERE id = 90").fetchone()[0] == "owner"
    c.close()
