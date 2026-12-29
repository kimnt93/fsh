"""Every place that names a person is known to the merge: the schema is read, not remembered. A new column fails here until somebody decides about it."""

from __future__ import annotations

import sqlite3

import pytest

from fsh.core import person_merge
from fsh.core.db import columns
from fsh.core.db import tables as all_tables
from tests import stores


@pytest.fixture(scope="module")
def db():
    c = stores.memory(ready=True)
    yield c
    c.close()


def tables(db: sqlite3.Connection) -> list[str]:
    inner = ("_data", "_idx", "_content", "_docsize", "_config")  # of a word index
    return [t for t in all_tables(db) if not t.startswith("sqlite_") and not ("_fts" in t and t.endswith(inner))]


def test_every_column_with_a_person_is_moved_or_followed(db):
    found = {(t, c.name) for t in tables(db) for c in columns(db, t) if "person_id" in c.name}
    found |= {(t, column) for t in tables(db) for column, other in stores.links_of(db, t) if other == "persons"}
    decided = {(t, "person_id") for t in person_merge.MOVES} | set(person_merge.FOLLOWED)
    assert found - decided == set(), "a merge must move these rows (MOVES), or say why it does not (FOLLOWED)"
    assert {t for t, _ in decided} <= set(tables(db))


def test_every_key_is_the_primary_key_without_the_person(db):
    for table, key in person_merge.MOVES.items():
        own = [c.name for c in sorted(columns(db, table), key=lambda c: c.pk) if c.pk]
        assert key == tuple(c for c in own if c != "person_id"), table


def test_what_a_person_can_have_only_once_is_known(db):
    """Else a merge fails on it, with half of the people who have the same link."""
    for table in person_merge.MOVES:
        unique = stores.unique_keys(db, table)
        only_once = {tuple(c for c in cols if c != "person_id") for cols in unique if "person_id" in cols}
        assert only_once == ({person_merge.SAME[table]} if table in person_merge.SAME else set()), table
