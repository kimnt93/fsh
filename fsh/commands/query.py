"""`fsh query` and `fsh schema`: read what no other command shows (rules: `fsh/core/dbtools.py`)."""

from __future__ import annotations

import re
import sqlite3
from contextlib import closing
from typing import Any
from urllib.parse import quote

from fsh.commands._call import Call, Leaves
from fsh.core.dbtools import _ALLOWED_ACTIONS, _HIDDEN, MAX_ROWS
from fsh.core.output import CliError, Result


def _readonly(db: str) -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{quote(db)}?mode=ro", uri=True, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only = ON")
    return conn


def _query(call: Call) -> Result:
    """One SELECT (or WITH ... SELECT). Anything else is refused by the SQLite authorizer, not by pattern matching."""
    sql = call.args.sql.strip().rstrip(";")
    if not sql or ";" in sql:
        raise CliError("VALIDATION_ERROR", "send exactly one SELECT statement", "no semicolons, no multiple statements")
    if not re.match(r"(?is)^(select|with)\b", sql):
        raise CliError("VALIDATION_ERROR", "only SELECT queries are allowed", "writes go through the typed kb commands (docs/agent-guide.md)")
    limit = max(1, min(call.args.limit, MAX_ROWS))
    with closing(_readonly(str(call.db))) as conn:
        conn.set_authorizer(lambda action, *_: sqlite3.SQLITE_OK if action in _ALLOWED_ACTIONS else sqlite3.SQLITE_DENY)
        try:
            cur = conn.execute(sql)
            rows = cur.fetchmany(limit + 1)
        except sqlite3.Error as e:
            raise CliError("VALIDATION_ERROR", f"{type(e).__name__}: {e}", "see `kb schema` for tables and columns") from e
        cols = [d[0] for d in cur.description or []]
        out = [{c: f"<{len(v)} bytes>" if isinstance(v, bytes) else v for c, v in zip(cols, r)} for r in rows[:limit]]
        return Result({"columns": cols, "rows": out, "count": len(out), "truncated": len(rows) > limit})


def _schema(call: Call) -> Result:
    """Reads the caller's own database: it has always left `--db` aside, and its recorded answer keeps that (only `query` was to change)."""
    table = call.args.table
    with closing(_readonly(call.ctx.db)) as conn:
        names = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type IN ('table','view') ORDER BY name") if not _HIDDEN.search(r[0])]
        if table and table not in names:
            raise CliError("NOT_FOUND", f"table {table} not found", f"tables: {', '.join(names)}")
        out: dict[str, Any] = {}
        for n in [table] if table else names:
            cols = [{"name": c["name"], "type": c["type"], "pk": bool(c["pk"]), "notnull": bool(c["notnull"])} for c in conn.execute(f"PRAGMA table_info({n})")]
            out[n] = {"columns": cols if table else [c["name"] for c in cols], "rows": conn.execute(f"SELECT COUNT(*) FROM {n}").fetchone()[0]}
        return Result({"tables": out})


def query(g: Leaves) -> None:
    p = g.single(_query)
    p.add_argument("--sql", required=True, help="one SELECT / WITH statement")
    p.add_argument("--limit", type=int, default=200)


def schema(g: Leaves) -> None:
    p = g.single(_schema)
    p.add_argument("--table")
