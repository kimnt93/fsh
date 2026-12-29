"""Read-only access for agents that need a question the other `kb` commands do not answer: `kb query`, `kb schema`.

Agents must never open `knowledge.db` themselves (no python/sqlite3 scripts); this is the sanctioned way to read. Writes always go
through the typed `kb` commands, which validate and keep provenance."""

from __future__ import annotations

import re
from typing import Any

from fsh.core import config, outside
from fsh.core.db import Connection, Error, ask, columns, tables
from fsh.core.output import CliError

MAX_ROWS = 1000
_HIDDEN = re.compile(r"(_fts($|_)|^sqlite_|embeddings?$)")


def _readonly() -> Connection:
    return outside.opened_to_read(config.db_path(), "agent", "ro")


def query(sql: str, limit: int = 200) -> dict[str, Any]:
    """Run one SELECT (or WITH ... SELECT). Anything else is refused by the database itself, not by pattern matching."""
    sql = sql.strip().rstrip(";")
    if not sql or ";" in sql:
        raise CliError("VALIDATION_ERROR", "send exactly one SELECT statement", "no semicolons, no multiple statements")
    if not re.match(r"(?is)^(select|with)\b", sql):
        raise CliError("VALIDATION_ERROR", "only SELECT queries are allowed", "writes go through the typed kb commands (docs/agent-guide.md)")
    limit = max(1, min(int(limit), MAX_ROWS))
    conn = outside.opened_to_ask(config.db_path(), "agent")
    try:
        try:
            cur = ask(conn, sql)
            rows = cur.fetchmany(limit + 1)
        except Error as e:
            raise CliError("VALIDATION_ERROR", f"{type(e).__name__}: {e}", "see `kb schema` for tables and columns") from e
        cols = [d[0] for d in cur.description or []]
        out = [dict(zip(cols, [v if not isinstance(v, bytes) else f"<{len(v)} bytes>" for v in r])) for r in rows[:limit]]
        return {"columns": cols, "rows": out, "count": len(out), "truncated": len(rows) > limit}
    finally:
        conn.close()


def schema(table: str | None = None) -> dict[str, Any]:
    conn = _readonly()
    try:
        names = [t for t in tables(conn, views=True) if not _HIDDEN.search(t)]
        if table:
            if table not in names:
                raise CliError("NOT_FOUND", f"table {table} not found", f"tables: {', '.join(names)}")
            names = [table]
        out = {}
        for n in names:
            cols = [{"name": c.name, "type": c.type, "pk": bool(c.pk), "notnull": c.notnull} for c in columns(conn, n)]
            out[n] = {"columns": cols, "rows": conn.execute(f"SELECT COUNT(*) FROM {n}").fetchone()[0]} if table else {"columns": [c["name"] for c in cols], "rows": conn.execute(f"SELECT COUNT(*) FROM {n}").fetchone()[0]}
        return {"tables": out}
    finally:
        conn.close()
