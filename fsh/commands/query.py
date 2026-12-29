"""`fsh query` and `fsh schema`: read what no other command shows (rules: `fsh/core/dbtools.py`)."""

from __future__ import annotations

import re
from contextlib import closing
from typing import Any

from fsh.commands._call import Call, Leaves
from fsh.core import outside
from fsh.core.db import Error, ask, columns, tables
from fsh.core.dbtools import _HIDDEN, MAX_ROWS
from fsh.core.output import CliError, Result


def _query(call: Call) -> Result:
    """One SELECT (or WITH ... SELECT). Anything else is refused by the database itself, not by pattern matching. An agent reads a column with words
    from outside as empty (`fsh/core/outside.py`)."""
    sql = call.args.sql.strip().rstrip(";")
    if not sql or ";" in sql:
        raise CliError("VALIDATION_ERROR", "send exactly one SELECT statement", "no semicolons, no multiple statements")
    if not re.match(r"(?is)^(select|with)\b", sql):
        raise CliError("VALIDATION_ERROR", "only SELECT queries are allowed", "writes go through the typed kb commands (docs/agent-guide.md)")
    limit = max(1, min(call.args.limit, MAX_ROWS))
    with closing(outside.opened_to_ask(call.db, call.ctx.caller)) as conn:
        try:
            cur = ask(conn, sql)
            rows = cur.fetchmany(limit + 1)
        except Error as e:
            raise CliError("VALIDATION_ERROR", f"{type(e).__name__}: {e}", "see `kb schema` for tables and columns") from e
        cols = [d[0] for d in cur.description or []]
        out = [{c: f"<{len(v)} bytes>" if isinstance(v, bytes) else v for c, v in zip(cols, r)} for r in rows[:limit]]
        return Result({"columns": cols, "rows": out, "count": len(out), "truncated": len(rows) > limit})


def _schema(call: Call) -> Result:
    """Reads the caller's own database: it has always left `--db` aside, and its recorded answer keeps that (only `query` was to change)."""
    table = call.args.table
    with closing(outside.opened_to_read(call.ctx.db, call.ctx.caller, "ro")) as conn:
        names = [t for t in tables(conn, views=True) if not _HIDDEN.search(t)]
        if table and table not in names:
            raise CliError("NOT_FOUND", f"table {table} not found", f"tables: {', '.join(names)}")
        out: dict[str, Any] = {}
        for n in [table] if table else names:
            cols = [{"name": c.name, "type": c.type, "pk": bool(c.pk), "notnull": c.notnull} for c in columns(conn, n)]
            out[n] = {"columns": cols if table else [c["name"] for c in cols], "rows": conn.execute(f"SELECT COUNT(*) FROM {n}").fetchone()[0]}
        return Result({"tables": out})


def query(g: Leaves) -> None:
    p = g.single(_query)
    p.add_argument("--sql", required=True, help="one SELECT / WITH statement")
    p.add_argument("--limit", type=int, default=200)


def schema(g: Leaves) -> None:
    p = g.single(_schema)
    p.add_argument("--table")
