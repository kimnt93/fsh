"""Answers shared cases with the real `person_merge.merge` and `person_merge.undo`, one JSON object per line in and out: python -m logic.merge_adapter merges

The database is the real one, made by the migrations, in memory. The rows are accounts: nobody else can have the same one, so each finds its way alone.
What happens when both people have the same thing is not in the model; `tests/integration/test_merge_rules.py` tests that."""

from __future__ import annotations

import json
import sqlite3
import sys

from fsh.core import migrations, person_merge, persons
from fsh.core.output import CliError

TABLES = ("person_merge_rows", "person_merges", "person_aliases", "persons")


def database() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:", isolation_level=None)
    conn.row_factory = sqlite3.Row
    migrations.migrate(conn)
    return conn


def answer(conn: sqlite3.Connection, case: dict) -> dict:
    conn.execute("BEGIN")
    for table in TABLES:
        conn.execute(f"DELETE FROM {table}")
    conn.execute("DELETE FROM sqlite_sequence WHERE name = 'person_merges'")
    conn.executemany("INSERT INTO persons (id, canonical_name) VALUES (?, ?)", [(f"p{i}", f"Person {i}") for i in range(5)])
    conn.execute("COMMIT")
    rows, last = 0, "row"
    for what, *args in case["calls"]:
        if what == "add":
            conn.execute("INSERT INTO person_aliases (alias_key, alias, platform, person_id) VALUES (?, ?, 'x', ?)", (f"r{rows}", f"r{rows}", persons.resolve_id(conn, f"p{args[0]}")))
            rows, last = rows + 1, "row"
        elif what == "give":
            conn.execute("UPDATE person_aliases SET person_id = ? WHERE alias_key = ?", (persons.resolve_id(conn, f"p{args[1]}"), f"r{args[0]}"))
            last = "row"
        elif what == "merge":
            try:
                done = person_merge.merge(conn, f"p{args[0]}", f"p{args[1]}", None, by="owner")
                last = "merged" if done["status"] == "merged" else "refused"
            except CliError:
                last = "refused"
        else:
            try:
                before = owners(conn)
                done = person_merge.undo(conn, args[0], None, by="owner")
                last = "nothing" if done["status"] == "unchanged" else "undone" if owners(conn) == before else "moved back"
            except CliError:
                last = "nothing"
    return {"outcome": last, "owners": owners(conn), "leads": [int(persons.resolve_id(conn, f"p{i}")[1:]) for i in range(5)]}


def owners(conn: sqlite3.Connection) -> list[int]:
    return [int(r[0][1:]) for r in conn.execute("SELECT person_id FROM person_aliases ORDER BY CAST(SUBSTR(alias_key, 2) AS INTEGER)")]


def main() -> None:
    conn = database()
    for line in sys.stdin:
        sys.stdout.write(json.dumps(answer(conn, json.loads(line))) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
