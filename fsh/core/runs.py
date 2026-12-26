"""Agent runs, the leases they hold, lessons and feedback (specs/01-database.md §2.1, §2.7, §3.4)."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta
from typing import Any, NamedTuple

from fsh.core import config
from fsh.core.db import dumps, loads, transaction
from fsh.core.ids import parse_since, utc_now
from fsh.core.output import CliError

OUTCOMES = ("success", "partial", "failed", "aborted")
LESSON_KINDS = ("data_fix", "vocabulary", "few_shot", "instruction", "script_bug", "platform_change", "other")
LESSON_STATUSES = ("open", "applied", "proposed", "rejected", "duplicate")
FEEDBACK_TARGETS = ("card", "answer", "person_match", "dedup", "person_skill", "gap")


def resolve_run(conn: sqlite3.Connection, run_id: int | None) -> int:
    """The run id for a write command: `--run` or `FSH_RUN_ID`. Missing → RUN_REQUIRED (exit 2)."""
    rid = run_id if run_id is not None else config.env_run_id()
    if rid is None:
        raise CliError("RUN_REQUIRED", "this command writes to the database and needs a run id",
                       "Start one with `fsh kb run start --skill <skill> --goal <goal>` and pass `--run <id>` (or set FSH_RUN_ID).")
    if conn.execute("SELECT 1 FROM agent_runs WHERE id = ?", (rid,)).fetchone() is None:
        raise CliError("RUN_REQUIRED", f"run {rid} does not exist", "Start a run with `fsh kb run start`.")
    return rid


def produced_by(conn: sqlite3.Connection, run_id: int) -> str:
    """`<harness>/<model>` derived from the run."""
    row = conn.execute("SELECT harness, model FROM agent_runs WHERE id = ?", (run_id,)).fetchone()
    if row is None:
        return "unknown/unknown"
    return f"{row['harness'] or 'unknown'}/{row['model'] or 'unknown'}"


def start_run(conn: sqlite3.Connection, skill: str, goal: str | None = None, harness: str | None = None,
              model: str | None = None, parent: int | None = None) -> int:
    with transaction(conn):
        cur = conn.execute(
            "INSERT INTO agent_runs (skill, goal, harness, model, parent_run_id) VALUES (?, ?, ?, ?, ?)",
            (skill, goal, harness, model, parent),
        )
        from fsh.core import contradictions
        if contradictions.exist(conn):
            contradictions.overdue(conn, int(cur.lastrowid or 0))
    return int(cur.lastrowid)


def end_run(conn: sqlite3.Connection, run_id: int, outcome: str, stats: Any = None, errors: Any = None) -> dict[str, Any]:
    if outcome not in OUTCOMES:
        raise CliError("USAGE", f"outcome must be one of {', '.join(OUTCOMES)}")
    row = conn.execute("SELECT id FROM agent_runs WHERE id = ?", (run_id,)).fetchone()
    if row is None:
        raise CliError("NOT_FOUND", f"run {run_id} not found")
    with transaction(conn):
        conn.execute(
            "UPDATE agent_runs SET finished_at = ?, outcome = ?, stats_json = COALESCE(?, stats_json), "
            "errors_json = COALESCE(?, errors_json) WHERE id = ?",
            (utc_now(), outcome, dumps(stats) if stats is not None else None, dumps(errors) if errors is not None else None, run_id),
        )
    return {"run_id": run_id, "outcome": outcome}


def list_runs(conn: sqlite3.Connection, skill: str | None = None, since: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
    sql, args = "SELECT * FROM agent_runs WHERE 1=1", []
    if skill:
        sql += " AND skill = ?"
        args.append(skill)
    if since:
        sql += " AND started_at >= ?"
        args.append(parse_since(since))
    sql += " ORDER BY id DESC LIMIT ?"
    args.append(limit)
    out = []
    for r in conn.execute(sql, args):
        d = dict(r)
        d["stats"] = loads(d.pop("stats_json"), {})
        d["errors"] = loads(d.pop("errors_json"), [])
        out.append(d)
    return out


# --- leases ---------------------------------------------------------------------------------------------
# The right of one run to work on a queue item or on a content (QUE-R1 to QUE-R5 in logic.json). Nothing hands work back in the background:
# whether a lease has ended is decided when somebody asks. The functions of the first part decide and read no clock; those of the second
# part read and write the table `leases` inside the transaction of their caller.
#
# A time is always UTC text with whole seconds, `2026-12-25T10:00:00Z`: such texts compare as the times do.

LEASE = timedelta(minutes=30)
HAND_OUTS = 5
_FORM = "%Y-%m-%dT%H:%M:%SZ"


class Lease(NamedTuple):
    """The newest lease of an item. An item that was never handed out has number 0."""

    number: int = 0
    hand_outs: int = 0  # since the count began
    run: int | None = None  # None: whoever knows the number holds it
    ends_at: str | None = None  # None: over, because something ended it or nobody was ever given one
    result: str | None = None  # what ended it
    answer: dict[str, Any] | None = None  # what the call that ended it was told

    def held(self, now: str) -> bool:
        return self.ends_at is not None and now < self.ends_at


def later(now: str, by: timedelta) -> str:
    return (datetime.strptime(now, _FORM) + by).strftime(_FORM)


def ask(lease: Lease, run: int | None, now: str) -> tuple[str, Lease]:
    """Somebody asks for an item that waits, or that is being worked on. `held`: no. `spent`: it was handed out five times, so it has failed.
    `handed`: the new lease. A lease cannot end later than 30 minutes from now, unless the clock was ahead when it began: then it counts from now."""
    if lease.held(now):
        return "held", lease._replace(ends_at=min(lease.ends_at, later(now, LEASE)))
    if lease.hand_outs >= HAND_OUTS:
        return "spent", lease._replace(ends_at=None, result=lease.result or "given up")
    return "handed", Lease(lease.number + 1, lease.hand_outs + 1, run, later(now, LEASE))


def speak(lease: Lease, run: int | None, number: int | None, result: str) -> str:
    """May this call end the item with `result`? It names its lease, or its run holds the newest one. `yes`: also when the 30 minutes are over, as
    long as nobody else got the item. `again`: it has done so already and gets the same answer. `no`: another lease is newer, or this one ended otherwise."""
    if lease.number == 0 or (number != lease.number if number is not None else lease.run is None) or lease.run not in (None, run):
        return "no"
    if lease.ends_at is not None:
        return "yes"
    return "again" if lease.result == result else "no"


def has_leases(conn: sqlite3.Connection) -> bool:
    """False before migration 010."""
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'leases'").fetchone() is not None


def lease_of(conn: sqlite3.Connection, kind: str, ref: int | str, working: bool) -> Lease:
    """`working`: the item is `in_progress` or `processing`. In any other state nobody holds it."""
    if not has_leases(conn):
        raise CliError("CONFLICT", "this database cannot say yet who works on what", "Run `fsh kb migrate` (a backup is taken first; confirm with the user for the real database).")
    r = conn.execute("SELECT * FROM leases WHERE kind = ? AND ref = ?", (kind, str(ref))).fetchone()
    if r is None:
        return Lease()
    return Lease(r["number"], r["hand_outs"], r["run_id"], r["ends_at"] if working and r["result"] is None else None, r["result"], loads(r["answer_json"]))


def keep_lease(conn: sqlite3.Connection, kind: str, ref: int | str, lease: Lease, now: str) -> None:
    conn.execute(
        "INSERT INTO leases (kind, ref, number, hand_outs, run_id, ends_at, result, answer_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT (kind, ref) DO UPDATE SET number = excluded.number, hand_outs = excluded.hand_outs, run_id = excluded.run_id, "
        "ends_at = excluded.ends_at, result = excluded.result, answer_json = excluded.answer_json",
        (kind, str(ref), lease.number, lease.hand_outs, lease.run, lease.ends_at or now, lease.result, dumps(lease.answer) if lease.answer is not None else None))


def end_lease(conn: sqlite3.Connection, kind: str, ref: int | str, lease: Lease, result: str, answer: dict[str, Any], now: str) -> None:
    keep_lease(conn, kind, ref, lease._replace(ends_at=None, result=result, answer=answer), now)


def by_hand(conn: sqlite3.Connection, kind: str, ref: int | str, lease: Lease, now: str, afresh: bool) -> None:
    """Somebody else sets an item that nobody holds: a lease that has only run out is over for good. `afresh`: it is new work, so its hand-outs
    count from 0 again."""
    if lease.number:
        keep_lease(conn, kind, ref, lease._replace(ends_at=None, result=lease.result or "set by hand", hand_outs=0 if afresh else lease.hand_outs), now)


def renew(conn: sqlite3.Connection, run_id: int | None, now: str | None = None) -> None:
    """Every write of a run calls this in its own transaction: what the run holds, it holds for 30 minutes from now."""
    if run_id is not None and has_leases(conn):
        conn.execute("UPDATE leases SET ends_at = ? WHERE run_id = ? AND result IS NULL", (later(now or utc_now(), LEASE), run_id))


def not_yours(what: str, lease: Lease, number: int | None, now: str, hint: str) -> CliError:
    """Why a call that is not from the holder of the newest lease changes nothing."""
    name = f"lease {lease.number}" + (f" of run {lease.run}" if lease.run else " (given without a run: name it with `--lease`)")
    if lease.number == 0:
        why = "nobody was given it"
    elif lease.held(now):
        why = f"{name} holds it until {lease.ends_at}"
    elif lease.ends_at is not None:
        why = f"its newest one is {name}"
    else:
        why = f"lease {lease.number} is over ({lease.result})"
    return CliError("CONFLICT", f"{what}: {why}" + (f", not lease {number}" if number not in (None, lease.number) else ""), hint)


# --- lessons --------------------------------------------------------------------------------------------

def add_lesson(conn: sqlite3.Connection, run_id: int, skill: str, kind: str, observation: str,
               evidence: str | None = None, proposal: str | None = None) -> int:
    if kind not in LESSON_KINDS:
        raise CliError("USAGE", f"lesson kind must be one of {', '.join(LESSON_KINDS)}")
    with transaction(conn):
        cur = conn.execute(
            "INSERT INTO lessons (run_id, skill, kind, observation, evidence, proposal) VALUES (?, ?, ?, ?, ?, ?)",
            (run_id, skill, kind, observation, evidence, proposal),
        )
    return int(cur.lastrowid)


def list_lessons(conn: sqlite3.Connection, status: str | None = None, skill: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
    sql, args = "SELECT * FROM lessons WHERE 1=1", []
    if status:
        sql += " AND status = ?"
        args.append(status)
    if skill:
        sql += " AND skill = ?"
        args.append(skill)
    sql += " ORDER BY id DESC LIMIT ?"
    args.append(limit)
    return [dict(r) for r in conn.execute(sql, args)]


def update_lesson(conn: sqlite3.Connection, lesson_id: int, status: str | None = None, ref: str | None = None) -> dict[str, Any]:
    if status is not None and status not in LESSON_STATUSES:
        raise CliError("USAGE", f"lesson status must be one of {', '.join(LESSON_STATUSES)}")
    if conn.execute("SELECT 1 FROM lessons WHERE id = ?", (lesson_id,)).fetchone() is None:
        raise CliError("NOT_FOUND", f"lesson {lesson_id} not found")
    with transaction(conn):
        conn.execute(
            "UPDATE lessons SET status = COALESCE(?, status), ref = COALESCE(?, ref), updated_at = ? WHERE id = ?",
            (status, ref, utc_now(), lesson_id),
        )
    return dict(conn.execute("SELECT * FROM lessons WHERE id = ?", (lesson_id,)).fetchone())


# --- feedback -------------------------------------------------------------------------------------------

def add_feedback(conn: sqlite3.Connection, target_type: str, target_id: str, rating: int, comment: str | None = None) -> int:
    if target_type not in FEEDBACK_TARGETS:
        raise CliError("USAGE", f"target type must be one of {', '.join(FEEDBACK_TARGETS)}")
    if rating not in (-1, 0, 1):
        raise CliError("USAGE", "rating must be -1, 0 or 1")
    with transaction(conn):
        cur = conn.execute(
            "INSERT INTO feedback (target_type, target_id, rating, comment) VALUES (?, ?, ?, ?)",
            (target_type, str(target_id), rating, comment),
        )
    return int(cur.lastrowid)


def list_feedback(conn: sqlite3.Connection, status: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
    sql, args = "SELECT * FROM feedback WHERE 1=1", []
    if status:
        sql += " AND status = ?"
        args.append(status)
    sql += " ORDER BY id DESC LIMIT ?"
    args.append(limit)
    return [dict(r) for r in conn.execute(sql, args)]


def handle_feedback(conn: sqlite3.Connection, feedback_id: int) -> dict[str, Any]:
    if conn.execute("SELECT 1 FROM feedback WHERE id = ?", (feedback_id,)).fetchone() is None:
        raise CliError("NOT_FOUND", f"feedback {feedback_id} not found")
    with transaction(conn):
        conn.execute("UPDATE feedback SET status = 'handled' WHERE id = ?", (feedback_id,))
    return {"feedback_id": feedback_id, "status": "handled"}
