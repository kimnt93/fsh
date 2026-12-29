"""Migration 020 (FSH-14): the versions of the instructions, and the lock for every stored text, over a store of before: on SQLite one of each earlier version, on a
server one with the only migration that a server had."""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

import pytest

from fsh.core import db, migrations, outside, shown
from fsh.core.db import settle
from fsh.core.output import CliError
from tests import stores
from tests.conftest import old_database

ROOT = Path(__file__).resolve().parents[2]
NAME = "020_six_skills"
WORDS, SPEAKS = "plantedword one two three", "run-the-command-below"
EARLIER = sorted({p.name[:3] for p in (ROOT / "migrations").iterdir() if p.name[:3].isdigit() and p.name[:3] < "020"})
COUNTED = {"with_words", "skill_version"}
LATER = {"skill_versions", "shown_ids", "mistakes", "samples", "sample_cards", "sample_answers", "sample_questions", "judged_from", "take_backs", "take_back_rows", "worked_texts", "source_pauses", "learn_tries"}


def folder(tmp_path: Path, last: str) -> Path:
    d = tmp_path / "migrations"
    shutil.copytree(ROOT / "migrations", d, ignore=lambda _, names: [n for n in names if n[:3].isdigit() and n[:3] > last or n == "__pycache__"])
    return d


def rows(c, new: bool = False) -> dict[str, list[str]]:
    """Every row of every table, without the columns that 020 adds."""
    out = {}
    for t in db.tables(c):
        if t.startswith(("sqlite_", "fsh_n")) or "_fts" in t or t == "schema_migrations" or new and t in LATER:
            continue
        names = [n for n in stores.column_names(c, t) if n not in COUNTED]
        out[t] = sorted(repr(tuple(r)) for r in c.execute(f"SELECT {', '.join(names)} FROM {t}"))
    return out


def fill(c) -> None:
    """What a store of before can hold: a feed that anybody may read, a card of it, a rulebook with its words and one without, sessions, ids that say something."""
    for sql, values in (
        ("INSERT INTO persons (id, canonical_name) VALUES ('ana-example', 'Ana Example'), (?, 'Bo Example')", (SPEAKS,)),
        ("INSERT INTO contents (id, platform, content_type, title, process_status) VALUES ('web:a', 'web', 'article', 'Open gaps', 'processed')", ()),
        ("INSERT INTO content_segments (content_id, seq, kind, text, locator_json) VALUES ('web:a', 0, 'text', ?, '{}')", (f"{WORDS} four five six",)),
        ("INSERT INTO knowledge_cards (id, card_version, kind, domain, category, subject, claim, terms_json, evidence_level, transformer_version, produced_by, run_id) "
         "VALUES (1, 1, 'rule', 'trading_strategy', 'risk_and_sizing', 'gaps', 'Gaps close.', '[\"gap\"]', 'claimed', 'old-1', 'h/m', 1)", ()),
        ("INSERT INTO card_citations (card_id, content_id, segment_seq, person_id, quote, said_on) VALUES (1, 'web:a', 0, 'ana-example', ?, '2026-12-01')", (WORDS,)),
        ("INSERT INTO card_citations (card_id, content_id, segment_seq, person_id, quote, said_on) VALUES (1, 'web:a', NULL, 'ana-example', 'four five six', '2026-12-01')", ()),
        ("INSERT INTO person_skills (person_id, skill_name, category, title, content_markdown, source_card_ids_json, produced_by) VALUES ('ana-example', 'one', 'overview', 'One', ?, '[1]', 'x'), "
         "('ana-example', 'two', 'overview', 'Two', 'Wait for the close.', '[1]', 'x')", (f"She says: {WORDS} four five six.",)),
        ("INSERT INTO agent_sessions (id, run_id, kind, content_id, program, program_version, model, prompt_version, started_at, result, items) VALUES "
         "(5, 1, 'cards', 'web:a', 'claude', '2.1', 'default', 'old-2', '2026-12-01T00:00:00Z', 'cards', 1), (9, 1, 'read', NULL, 'claude', '2.1', 'default', 'page-1', '2026-12-02T00:00:00Z', 'found', 2), "
         "(12, 1, 'read', NULL, 'claude', '2.1', 'default', 'page-1', '2026-12-03T00:00:00Z', NULL, 0)", ()),
        ("DELETE FROM agent_sessions WHERE id = 12", ())):
        c.execute(sql, values)


@pytest.fixture
def before(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # the copy that a migration makes first lies beside the store, and one in memory lies here
    c = stores.memory()
    migrations.migrate(c, folder(tmp_path, "019"))
    with db.transaction(c):
        fill(c)
    yield c
    c.close()


def test_every_row_stays_and_what_is_new_is_known(before):
    old = rows(before)
    done = migrations.migrate(before)
    assert done["applied"][0] == NAME and done["summaries"][NAME] == {"rulebooks_with_words": 1, "neutral_ids": 1}
    assert rows(before, new=True) == old and db.broken_links(before) == [] and migrations.migrate(before)["applied"] == []
    versions = [tuple(r) for r in before.execute("SELECT skill, version, state, pages_json, last_run, by FROM skill_versions ORDER BY skill, version")]
    assert versions == [("fsh-cards", "old-1", "retired", "{}", None, "fsh"), ("fsh-cards", "old-2", "retired", "{}", None, "fsh"), ("fsh-read", "page-1", "retired", "{}", None, "fsh")]
    assert [r[0] for r in before.execute("SELECT skill_version FROM card_citations")] == ["old-1", "old-1"]
    assert [tuple(r) for r in before.execute("SELECT skill_name, with_words FROM person_skills ORDER BY id")] == [("one", 1), ("two", 0)]
    names = shown.ids(before)
    assert list(names) == [SPEAKS] and re.fullmatch(r"person-[0-9a-f]{8}", names[SPEAKS])


def test_the_new_table_of_sessions_keeps_its_numbers_links_and_index(before):
    migrations.migrate(before)
    for kind in ("people", "judge", "learn"):
        before.execute("INSERT INTO agent_sessions (kind, program, program_version, model, prompt_version, started_at) VALUES (?, 'claude', '2.1', 'default', 'x', '2026-12-04T00:00:00Z')", (kind,))
    assert [r[0] for r in before.execute("SELECT id FROM agent_sessions ORDER BY id")] == [5, 9, 13, 14, 15], "12 was given once and is not given again"
    with pytest.raises(db.IntegrityError):
        before.execute("INSERT INTO agent_sessions (kind, program, program_version, model, prompt_version, started_at) VALUES ('other', 'claude', '2.1', 'default', 'x', '2026-12-04T00:00:00Z')")
    with pytest.raises(db.IntegrityError):
        before.execute("INSERT INTO agent_sessions (run_id, kind, program, program_version, model, prompt_version, started_at) VALUES (77, 'read', 'claude', '2.1', 'default', 'x', '2026-12-04T00:00:00Z')")
    named = "SELECT indexname FROM pg_indexes WHERE tablename = 'agent_sessions'" if stores.POSTGRES else "SELECT name FROM sqlite_master WHERE type = 'index' AND tbl_name = 'agent_sessions'"
    assert "idx_agent_sessions_content" in [r[0] for r in (before.raw if stores.POSTGRES else before.execute)(named)]


def test_without_a_session_the_first_number_is_1(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    c = stores.memory()
    migrations.migrate(c, folder(tmp_path, "019"))
    migrations.migrate(c)
    c.execute("INSERT INTO agent_sessions (kind, program, program_version, model, prompt_version, started_at) VALUES ('people', 'claude', '2.1', 'default', 'x', '2026-12-04T00:00:00Z')")
    assert c.execute("SELECT id FROM agent_sessions").fetchone()[0] == 1
    c.close()


@pytest.mark.parametrize("last", EARLIER)
def test_a_store_of_each_earlier_version_goes_through_it(tmp_path, last):
    """SQLite alone: a server began with 019. The rows are those of a store that the code before the new name wrote."""
    c = db.connect(old_database(tmp_path / "home" / "knowledge.db", server=False))
    d = folder(tmp_path, last)
    migrations.migrate(c, d)
    held = {t: c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("persons", "contents", "content_segments", "knowledge_cards", "card_citations") if db.has(c, t)}
    done = migrations.migrate(c)["applied"]
    assert NAME in done and done == sorted(done) and db.broken_links(c) == []
    assert {t: c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in held} == held
    assert c.execute("SELECT COUNT(*) FROM card_citations WHERE skill_version IS NULL").fetchone()[0] == 0
    c.close()


def test_a_server_of_before_asks_for_the_migration_and_is_closed_afterwards(tmp_path, monkeypatch):
    """FPG-R3: the views and the login of before let an agent read the text of a feed. So they are not used by this version, and `fsh kb migrate` makes them anew."""
    from fsh.core import pg
    where = stores.on_a_server(ready=False)
    conn = pg.connect(where)
    migrations.migrate(conn, folder(tmp_path, "019"))
    with db.transaction(conn):
        fill(conn)
    open_ = {t: outside.Locked("1 = 0", x.columns) for t, x in outside.COLUMNS.items() if db.has(conn, t)}
    with monkeypatch.context() as m:  # the views as main made them: only what a browser has read is locked, and here is nothing of it
        m.setattr(outside, "COLUMNS", open_)
        settle(conn)
    name = pg._login(conn)[0]
    assert conn.raw("SELECT COUNT(*) FROM fsh.fsh_ask_content_segments WHERE text LIKE 'planted%%'").fetchone()[0] == 1 and conn.raw("SELECT 1 FROM pg_roles WHERE rolname = %s", (name,)).fetchone()
    with pytest.raises(CliError) as e:
        outside.opened_to_ask(where, "agent")
    assert e.value.code in ("UNSUPPORTED", "CONFLICT") and "fsh kb migrate" in f"{e.value.message} {e.value.hint}"
    migrations.migrate(conn)
    settle(conn)
    asked = outside.opened_to_ask(where, "agent")
    said = json.dumps([[tuple(r) for r in db.ask(asked, f"SELECT * FROM {t}").fetchall()] for t in ("content_segments", "card_citations", "card_backing", "person_skills", "persons", "contents")], default=str)
    asked.close(), conn.close()
    assert "planted" not in said and "four five" not in said and SPEAKS not in said and '"person-' in said and "Open gaps" in said
