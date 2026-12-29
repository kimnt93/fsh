"""Migration 022 (FSH-16): samples of the cards, take-backs and pauses. New tables over a store of main, on both databases: no row changes."""

from __future__ import annotations

import pytest

from fsh.core import db, migrations, outside
from fsh.core.output import CliError
from tests import stores
from tests.integration.test_migration_020 import fill, folder
from tests.integration.test_migration_021 import NAME as BEFORE
from tests.integration.test_migration_021 import ROW, rows

NAME, AT = "022_samples", "2026-12-30T00:00:00Z"
NEW = {"samples", "sample_cards", "sample_answers", "sample_questions", "judged_from", "take_backs", "take_back_rows", "worked_texts", "source_pauses", "learn_tries"}


@pytest.fixture
def before(tmp_path, monkeypatch):
    """A store of main, with its sessions and mistakes."""
    monkeypatch.chdir(tmp_path)
    c = stores.memory()
    migrations.migrate(c, folder(tmp_path, "019"))
    with db.transaction(c):
        fill(c)
    (tmp_path / "main").mkdir()
    migrations.migrate(c, folder(tmp_path / "main", BEFORE[:3]))
    c.execute(ROW, ("fsh-people", 1, "v1", "t1"))
    yield c
    c.close()


def put(c, table: str, **row) -> None:
    c.execute(f"INSERT INTO {table} ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", tuple(row.values()))


def test_every_row_stays_and_the_tables_hold_their_rules(before):
    old, had = rows(before), before.execute("SELECT count(*) FROM agent_sessions").fetchone()[0]
    assert had and not NEW & set(db.tables(before))
    assert migrations.migrate(before)["applied"] == [NAME] and migrations.migrate(before)["applied"] == []
    assert NEW <= set(db.tables(before)) and {t: r for t, r in rows(before).items() if t in old} == old and db.broken_links(before) == []
    text = before.execute("SELECT id FROM contents ORDER BY id").fetchone()[0]
    author = dict(site="invented", author="ana", at=AT)
    put(before, "worked_texts", content_id=text, new_card=0, **author)
    put(before, "samples", skill="fsh-cards", version="v", why="cards", among=100, upto=1, drawn_at=AT)
    decision = before.execute("INSERT INTO dedup_decisions (fingerprint, new_card_json, candidate_ids_json, decision, result_card, rationale, produced_by, created_at) VALUES ('f', '{}', '[]', 'new', (SELECT MIN(id) FROM knowledge_cards), 'none', 'x', ?)", (AT,)).lastrowid
    put(before, "sample_cards", number=77, sample_id=1, decision_id=decision)
    put(before, "sample_answers", number=77, by="agent", answer="right", created_at=AT)
    put(before, "take_backs", skill="fsh-cards", version="v", at=AT)
    put(before, "take_back_rows", take_back_id=1, tab="card_citations", key=5, after=AT)
    put(before, "source_pauses", site="invented", author="ana", texts=20, paused_at=AT)
    put(before, "learn_tries", site="invented", begun_at=AT)
    put(before, "judged_from", skill="fsh-cards", version="v", after=4, at=AT)
    for table, bad in [("sample_cards", dict(number=78, sample_id=1, decision_id=decision)), ("sample_cards", dict(number=77, sample_id=1, decision_id=decision)),
                       ("sample_answers", dict(number=77, by="fsh", answer="right", created_at=AT)), ("sample_answers", dict(number=77, by="owner", answer="wrong", created_at=AT)),
                       ("sample_answers", dict(number=77, by="owner", answer="right", cause="quote", created_at=AT)), ("sample_answers", dict(number=77, by="owner", answer="right", seconds=301, created_at=AT)),
                       ("samples", dict(skill="fsh-read", version="v", why="cards", among=1, upto=1, drawn_at=AT)), ("take_backs", dict(skill="fsh-read", version="v", at=AT)), ("take_backs", dict(skill="fsh-cards", site="x", version="v", at=AT)),
                       ("take_back_rows", dict(take_back_id=1, tab="card_citations", key=5, after=AT)), ("source_pauses", dict(site="invented", author="ana", texts=20, paused_at=AT)),
                       ("source_pauses", dict(site="invented", texts=20, paused_at=AT)), ("source_pauses", dict(site="invented", author="bo", texts=20, paused_at=AT, resumed_at=AT)), ("worked_texts", dict(content_id=text, new_card=0, at=AT)),
                       ("judged_from", dict(skill="fsh-cards", version="v", after=5, at=AT))]:
        with pytest.raises(db.IntegrityError):
            put(before, table, **bad)
    before.execute("UPDATE source_pauses SET resumed_at = ?, resumed_by = 'agent', resumed_after = 1", (AT,))
    put(before, "source_pauses", site="invented", author="ana", texts=20, paused_at=AT)  # a second one after the first has ended
    before.execute("DELETE FROM sample_cards")
    assert before.execute("SELECT count(*) FROM sample_answers").fetchone()[0] == 0
    assert outside.COLUMNS["worked_texts"].columns == outside.COLUMNS["source_pauses"].columns == {"author": outside.NAMED}


def test_an_older_store_is_asked_to_migrate(before):
    from fsh.core import drift
    with pytest.raises(CliError) as e:
        drift.must_have(before)
    assert "fsh kb migrate" in str(e.value.hint)
