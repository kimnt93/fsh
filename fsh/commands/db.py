"""The database as a whole: `init`, `migrate`, `backup`, `doctor`, `prune`."""

from __future__ import annotations

import json
import time
from datetime import datetime
from itertools import count
from pathlib import Path
from typing import Any

from fsh.commands._call import Call, Leaves
from fsh.core import config, db, migrations
from fsh.core.db import Connection, DatabaseError, IntegrityError, backup_new, default_backup_path, has, transaction
from fsh.core.output import CliError, Result

SEED_PATH = "skills/knowledge-transformer/references/vocabulary_seed.json"


def load_seed(conn: Connection) -> int:
    """Load the vocabulary seed into an empty vocabulary table; returns the number of terms added."""
    seed = config.repo_root() / SEED_PATH
    if conn.execute("SELECT COUNT(*) FROM vocabulary").fetchone()[0] or not seed.exists():
        return 0
    from fsh.core import runs, vocab
    run_id = runs.start_run(conn, "init", "load vocabulary seed", "manual")
    try:
        added = len(vocab.add(conn, json.loads(seed.read_text(encoding="utf-8")), run_id)["added"])
    except (CliError, IntegrityError):
        if not conn.execute("SELECT COUNT(*) FROM vocabulary").fetchone()[0]:
            raise
        added = 0  # another first start was faster, and it loads all terms or none
    runs.end_run(conn, run_id, "success", {"terms": added})
    return added


def _init(call: Call) -> Result:
    conn = call.conn(create=True, require_v2=False)
    _say_before(conn)
    res = migrations.migrate(conn)
    made, not_made = db.settle(conn)
    seeded = load_seed(conn)
    return Result({"db": str(call.db), "applied": res["applied"], "backups": res["backups"], "summaries": res["summaries"],
                   "vocabulary_seeded": seeded, **({"made": made} if made else {})}, res["warnings"] + not_made)


def _say_before(conn: Connection) -> None:
    """What else is made on a server, before it is made. On standard error: the answer is one line of JSON."""
    import sys
    for line in db.will_make(conn):
        print(line, file=sys.stderr, flush=True)


def _migrate(call: Call) -> Result:
    conn = call.conn(require_v2=False)
    if call.args.dry_run:
        res, made, not_made = migrations.migrate(conn, dry_run=True), [], db.will_make(conn)
    else:
        _say_before(conn)
        res = migrations.migrate(conn)
        made, not_made = db.settle(conn)
    return Result({"pending": res["pending"], "applied": res["applied"], "backups": res["backups"], "summaries": res["summaries"], **({"made": made} if made else {})}, res["warnings"] + not_made)


def _backup(call: Call) -> Result:
    conn = call.conn(require_v2=False)
    if why := db.no_copies(conn):
        raise CliError("UNSUPPORTED", why)
    if call.args.to:
        try:
            return Result({"path": str(backup_new(conn, call.path(call.args.to)))})
        except FileExistsError:
            raise CliError("CONFLICT", f"{call.args.to} exists already, and a backup replaces no file", "name a file that is not there yet, or leave `--to` out")
    for n in count():  # two within one second have two names
        try:
            return Result({"path": str(backup_new(conn, default_backup_path(call.db, f"-{n}" if n else "")))})
        except FileExistsError:
            continue


FTS_EXTERNAL = ("segments_fts", "person_skills_fts")
FTS_STANDALONE = ("persons_fts", "vocabulary_fts", "knowledge_cards_fts")


def repair_fts(conn: Connection) -> list[str]:
    """Rebuild every FTS index from its source tables."""
    rebuilt = []
    with transaction(conn):
        for t in FTS_EXTERNAL:
            db.rebuild(conn, t)
            rebuilt.append(t)
        # Standalone indices are derived by triggers: clear them, then fire the UPDATE triggers once per row.
        conn.execute("DELETE FROM knowledge_cards_fts")
        conn.execute("UPDATE knowledge_cards SET id = id")
        conn.execute("DELETE FROM persons_fts")
        conn.execute("UPDATE persons SET id = id")
        conn.execute("DELETE FROM vocabulary_fts")
        conn.execute("UPDATE vocabulary SET term = term")
        rebuilt += list(FTS_STANDALONE)
    return rebuilt


def _which(call: Call) -> list[str]:
    """Which database is used, when another one is there, too, or a setting is left aside (DB-4)."""
    if call.args.db:  # named by the user, before every setting
        return []
    import os
    others = config.other_dbs(Path(str(call.db)), os.environ, config.CHECKOUT, Path.home())
    aside = config.left_aside(os.environ)
    return [f"{p} is there, too, and is not used: this is about {call.db}" for p in others] + ([aside] if aside else [])


def _doctor(call: Call) -> Result:
    conn = call.conn(require_v2=False)
    warnings = _which(call)
    if call.args.repair_fts:
        if not has(conn, "agent_runs"):
            raise CliError("CONFLICT", "database is not on the v2 schema", "Run `fsh kb migrate` first.")
        warnings.append("rebuilt FTS indices: " + ", ".join(repair_fts(conn)))
    version, integrity, notes = db.health(conn)
    warnings += notes
    v2 = has(conn, "agent_runs")
    fts_ok: dict[str, Any] = {}
    orphans: dict[str, int] = {}
    if v2:
        for t in (*FTS_EXTERNAL, *FTS_STANDALONE):
            try:
                db.check_index(conn, t)
                fts_ok[t] = "ok"
            except DatabaseError as e:
                fts_ok[t] = f"FAILED: {e}"
        cards = conn.execute("SELECT COUNT(*) FROM knowledge_cards").fetchone()[0]
        indexed = conn.execute("SELECT COUNT(*) FROM knowledge_cards_fts").fetchone()[0]
        if cards != indexed:
            fts_ok["knowledge_cards_fts"] = f"FAILED: {indexed} indexed rows for {cards} cards"
        fk = db.broken_links(conn)
        orphans["foreign_key_violations"] = len([v for v in fk if not str(v[0]).startswith("legacy_")])
        legacy_fk = len(fk) - orphans["foreign_key_violations"]
        if legacy_fk:
            warnings.append(f"{legacy_fk} pre-existing foreign-key orphan(s) in legacy_* tables (dropped with them in Phase 2)")
        orphans["active_cards_without_citations"] = conn.execute(
            "SELECT COUNT(*) FROM knowledge_cards k WHERE status = 'active' AND NOT EXISTS (SELECT 1 FROM card_citations c WHERE c.card_id = k.id)").fetchone()[0]
        orphans["processing_contents"] = conn.execute("SELECT COUNT(*) FROM contents WHERE process_status = 'processing'").fetchone()[0]
        for k, v in orphans.items():
            if v:
                warnings.append(f"{k}: {v}")
    else:
        warnings.append("database is on the v1 schema; run `fsh kb migrate`")
    ok = integrity == "ok" and all(v == "ok" for v in fts_ok.values()) and not orphans.get("foreign_key_violations")
    data = {"ok": ok, **version, "schema": "v2" if v2 else "v1", "integrity": integrity,
            "fts_integrity": fts_ok, "orphans": orphans, "migrations": migrations.status(conn)}
    return Result(data, warnings)


def _prune(call: Call) -> Result:
    """Prune per 01 §4: processed audio > 30 days, budget_usage > 7 days, work dirs > 90 days."""
    conn = call.conn()
    now = datetime.fromisoformat(call.ctx.now).timestamp()
    home = Path(call.ctx.home)
    audio: list[Path] = []
    adir = home / "audio"
    if adir.exists():
        for f in adir.iterdir():
            if f.is_file() and now - f.stat().st_mtime > 30 * 86400:
                row = conn.execute("SELECT process_status FROM contents WHERE id IN (?, ?)", (f"youtube:{f.stem}", f"audio:{f.stem}")).fetchone()
                if row and row["process_status"] == "processed":
                    audio.append(f)
    work: list[Path] = []
    wdir = home / "work"
    if wdir.exists():
        work = [d for d in wdir.iterdir() if d.is_dir() and now - d.stat().st_mtime > 90 * 86400]
    cutoff = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - 7 * 86400))
    budget_rows = conn.execute("SELECT COUNT(*) FROM budget_usage WHERE window_start < ?", (cutoff,)).fetchone()[0]
    if not call.args.dry_run:
        import shutil
        for f in audio:
            f.unlink(missing_ok=True)
        for d in work:
            shutil.rmtree(d, ignore_errors=True)
        with transaction(conn):
            conn.execute("DELETE FROM budget_usage WHERE window_start < ?", (cutoff,))
    return Result({"dry_run": call.args.dry_run, "audio_files": [str(p) for p in audio], "work_dirs": [str(p) for p in work],
                   "budget_usage_rows": budget_rows})


def init(g: Leaves) -> None:
    g.single(_init)


def migrate(g: Leaves) -> None:
    g.single(_migrate).add_argument("--dry-run", action="store_true")


def backup(g: Leaves) -> None:
    g.single(_backup).add_argument("--to")


def doctor(g: Leaves) -> None:
    g.single(_doctor).add_argument("--repair-fts", action="store_true", help="rebuild all FTS indices before checking")


def prune(g: Leaves) -> None:
    g.single(_prune).add_argument("--dry-run", action="store_true")
