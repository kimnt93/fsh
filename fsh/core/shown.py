"""Ids that say something to a machine (LCK-R1). fsh makes most ids of numbers and hashes, but one of a person comes from their name, and one of a text or a source from
what the site calls it. A new one that would be an order gets a neutral form. For one that was stored before, the store keeps it and an agent outside a session
sees another one, which every command takes as well (`shown_ids`)."""

from __future__ import annotations

import re
from hashlib import sha1
from secrets import token_hex
from typing import Any, Mapping

from fsh.core.db import Connection, has, savepoint
from fsh.core.outside import is_locked, speaks

PLACES = (("persons", "id"), ("sources", "id"), ("contents", "id"), ("seen_items", "key"))  # who gives an id; every other column repeats one


def neutral(one: str) -> str:
    """The same id, or one that says nothing: always the same one, so a text that is read again is known."""
    if not speaks(one):
        return one
    before = one.split(":")[:-1] or ["id"]
    return ":".join([*(p for p in before[:2] if not speaks(p) and len(p) <= 40), f"h{sha1(one.encode()).hexdigest()[:16]}"])


def of_a_person(wanted: str) -> str:
    """By chance and not from the name: whoever has guessed a name could compare it."""
    return f"person-{token_hex(4)}" if speaks(wanted) else wanted


def stored(conn: Connection, one: str) -> str:
    """The id under which a text or a source stands, or will stand."""
    new = neutral(one)
    if new == one or not has(conn, "shown_ids"):
        return new
    row = conn.execute("SELECT id FROM shown_ids WHERE shown = ?", (new,)).fetchone()
    return row[0] if row else new


def fill(conn: Connection) -> int:
    """Looks at every id that is stored. For the migration, and after `kb doctor`."""
    done = 0
    with savepoint(conn, "ids"):
        for table, column in PLACES:
            for (one,) in conn.execute(f"SELECT {column} FROM {table} WHERE {column} NOT IN (SELECT id FROM shown_ids)").fetchall():
                if speaks(one):
                    conn.execute("INSERT OR IGNORE INTO shown_ids (id, shown) VALUES (?, ?)", (one, of_a_person(one) if table == "persons" else neutral(one)))
                    done += 1
    return done


def ids(conn: Connection | None) -> dict[str, str]:
    """id -> what an agent sees instead. Mostly none."""
    return dict(conn.execute("SELECT id, shown FROM shown_ids").fetchall()) if conn is not None and has(conn, "shown_ids") else {}


def turned(value: Any, names: Mapping[str, str]) -> Any:
    """A value with each of these names, wherever it stands as a whole, turned into the other one."""
    if not names:
        return value
    if isinstance(value, str):
        if not any(n in value for n in names):
            return value
        return _any(tuple(names)).sub(lambda m: names[m[0]], value)
    if isinstance(value, dict):
        return {turned(k, names): turned(v, names) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return type(value)(turned(v, names) for v in value) if type(value) in (list, tuple) else value
    return value


def _any(names: tuple[str, ...]) -> re.Pattern[str]:
    return re.compile(r"(?<![\w-])(?:" + "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True)) + r")(?![\w-])")


def hidden(conn: Connection | None) -> dict[str, str]:
    """`ids` for whoever does not see them, else none."""
    return ids(conn) if conn is not None and is_locked(conn) else {}
