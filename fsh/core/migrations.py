"""Migration runner for `.sql` and `.py` migrations (specs/01-database.md §5.1).

A `.py` migration defines `up(conn)`. Each migration runs in one transaction with foreign keys off, followed by
a look for rows that name a missing one. A backup is taken before any pending migration is applied.
"""

from __future__ import annotations

import importlib.util
import logging
import re
from pathlib import Path
from typing import Any

from fsh.core import config, db
from fsh.core.db import Connection

log = logging.getLogger("fsh.migrations")

_NAME_RE = re.compile(r"^(\d+)_(.+)\.(sql|py)$")


class MigrationError(RuntimeError):
    pass


def exec_sql(conn: Connection, script: str) -> None:
    """Run a script inside the caller's transaction (no implicit commit)."""
    db.run_script(conn, script)


def ensure_migrations_table(conn: Connection) -> None:
    db.make_list(conn)


def discover(conn: Connection, migrations_dir: Path | None = None) -> list[tuple[int, str, Path]]:
    """Those for this database, sorted by version. When `.py` and `.sql` share a number, the `.py` runs (it executes the `.sql`)."""
    d = (migrations_dir or config.migrations_dir()) / db.migrations_folder(conn)
    found: dict[int, tuple[int, str, Path]] = {}
    for p in sorted(d.iterdir()) if d.exists() else []:
        m = _NAME_RE.match(p.name)
        if not m:
            continue
        version = int(m.group(1))
        if version in found and p.suffix == ".sql":
            continue
        found[version] = (version, m.group(2), p)
    return [found[v] for v in sorted(found)]


def applied_versions(conn: Connection) -> set[int]:
    """To look makes nothing."""
    return {r[0] for r in conn.execute("SELECT version FROM schema_migrations")} if db.has(conn, "schema_migrations") else set()


def status(conn: Connection, migrations_dir: Path | None = None) -> list[dict[str, Any]]:
    applied = {r[0]: r[2] for r in conn.execute("SELECT version, name, applied_at FROM schema_migrations")} if db.has(conn, "schema_migrations") else {}
    return [
        {
            "version": v,
            "name": name,
            "filename": path.name,
            "status": "applied" if v in applied else "pending",
            "applied_at": applied.get(v),
        }
        for v, name, path in discover(conn, migrations_dir)
    ]


def pending(conn: Connection, migrations_dir: Path | None = None) -> list[tuple[int, str, Path]]:
    done = applied_versions(conn)
    return [m for m in discover(conn, migrations_dir) if m[0] not in done]


def _has_user_tables(conn: Connection) -> bool:
    return any(not t.startswith("sqlite_") and t != "schema_migrations" for t in db.tables(conn))


def _load_py(path: Path):
    spec = importlib.util.spec_from_file_location(f"fsh_migration_{path.stem}", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    if not hasattr(mod, "up"):
        raise MigrationError(f"{path.name} does not define up(conn)")
    return mod


def migrate(
    conn: Connection,
    migrations_dir: Path | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Apply pending migrations. Returns `{pending, applied, backups, summaries, warnings}`."""
    todo = pending(conn, migrations_dir)
    result: dict[str, Any] = {
        "pending": [f"{v:03d}_{n}" for v, n, _ in todo],
        "applied": [],
        "backups": [],
        "summaries": {},
        "warnings": [],
    }
    if dry_run or not todo:
        return result

    had_data = _has_user_tables(conn)  # a brand-new database has nothing worth backing up
    if had_data and (why := db.no_copies(conn)):
        result["warnings"].append(why)
        had_data = False
    for version, name, path in todo:
        if had_data:
            try:
                result["backups"].append(str(db.backup(conn, db.default_backup_path(db.place(conn), f"-pre-{version:03d}"))))
            except Exception as e:  # abort if the backup fails
                raise MigrationError(f"backup before migration {version:03d} failed: {e}") from e

        log.info("applying migration %s", path.name)
        summary: Any = None
        with db.structure(conn):
            ensure_migrations_table(conn)
            if version in applied_versions(conn):  # another process was faster
                continue
            if path.suffix == ".sql":
                exec_sql(conn, path.read_text(encoding="utf-8"))
            else:
                summary = _load_py(path).up(conn)
            all_violations = db.broken_links(conn)
            # legacy_* tables are kept as-is for Phase 2 and may carry orphans from v1 (FKs were never enforced there).
            legacy = [v for v in all_violations if str(v[0]).startswith("legacy_")]
            violations = [v for v in all_violations if not str(v[0]).startswith("legacy_")]
            if legacy:
                result["warnings"].append(f"{path.name}: {len(legacy)} pre-existing foreign-key orphan(s) in legacy_* tables were left untouched")
            if violations:
                raise MigrationError(f"foreign_key_check failed after {path.name}: {len(violations)} violation(s), e.g. {violations[:5]}")
            conn.execute("INSERT INTO schema_migrations (version, name) VALUES (?, ?)", (version, name))
        result["applied"].append(f"{version:03d}_{name}")
        if summary is not None:
            result["summaries"][f"{version:03d}_{name}"] = summary
    return result
