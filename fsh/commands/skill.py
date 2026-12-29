"""`fsh skill …`: the skills that came with fsh, and which version of its pages a locked session follows (`fsh/core/versions.py`).

`activate` is for the user alone, in a terminal, as `fsh site on` is: an agent that could choose the instructions of a session could unlock it (VER-R1)."""

from __future__ import annotations

import sys
from difflib import unified_diff
from typing import Any

from fsh.commands._script import _Parser, _run
from fsh.core import config, versions
from fsh.core.db import Connection, connect, has, loads
from fsh.core.output import CliError, Result


def _conn() -> Connection | None:
    """None: there is no database yet, or one from before the versions."""
    if not config.db_path().exists():
        return None
    conn = connect()
    if has(conn, "skill_versions"):
        return conn
    conn.close()
    return None


def _must() -> Connection:
    if (conn := _conn()) is None:
        raise CliError("NOT_FOUND", "there is no database with versions yet", "`fsh kb init` makes one, `fsh kb migrate` brings an older one up to date")
    return conn


def described() -> list[dict[str, str]]:
    """Name and description of each skill, as its SKILL.md says them."""
    import yaml
    out = []
    for path in sorted((config.repo_root() / "skills").glob("*/SKILL.md")):
        head = yaml.safe_load(path.read_text(encoding="utf-8").split("---", 2)[1])
        out.append({"name": head["name"], "description": head["description"]})
    return out


def list_(args: Any) -> Result:
    rows, conn = described(), _conn()
    if conn is None:
        return Result({"skills": rows}, ["there is no database with versions yet: `fsh kb init` or `fsh kb migrate`"])
    try:
        known = {r.pop("skill"): r for r in versions.listed(conn)}
    finally:
        conn.close()
    return Result({"skills": [{**r, **known.get(r["name"], {})} for r in rows]}, [w for name, r in known.items() if r["waits"] for w in versions.Follows(name, r["active"] or "none", {}, r["waits"]).warnings])


def show(args: Any) -> Result:
    conn = _must()
    try:
        out = versions.shown(conn, args.skill)
        if args.version:
            row = conn.execute("SELECT pages_json FROM skill_versions WHERE skill = ? AND version = ?", (args.skill, args.version)).fetchone()
            if row is None:
                raise CliError("NOT_FOUND", f"{args.skill} has no such version", f"`fsh skill show {args.skill}` lists them")
            return Result({"skill": args.skill, "version": args.version, "pages": loads(row[0], {})})
        return Result(out)
    finally:
        conn.close()


def _changes(conn: Connection, skill: str, old: str | None, new: str) -> str:
    """What the user reads before they type the name: for each page how many lines come and go."""
    pages = {v: loads(r[0], {}) for v in (old, new) if (r := conn.execute("SELECT pages_json FROM skill_versions WHERE skill = ? AND version = ?", (skill, v)).fetchone())}
    before, after, out = pages.get(old, {}), pages.get(new, {}), []
    for name in sorted({*before, *after}):
        lines = [x for x in unified_diff(before.get(name, "").splitlines(), after.get(name, "").splitlines(), lineterm="") if x[:1] in "+-" and x[:3] not in ("+++", "---")]
        if lines:
            out.append(f"  {name}: {sum(x[0] == '+' for x in lines)} lines come, {sum(x[0] == '-' for x in lines)} go")
    return "\n".join(out) or "  its pages say the same"


def activate(args: Any) -> Result:
    from fsh.commands.site import person_only, typed
    person_only()
    conn = _must()
    try:
        now = versions.shown(conn, args.skill)
        wanted, seen = args.version or now["on_disk"], now["active"]
        found = next((v for v in now["versions"] if v["version"] == wanted), None)
        if found is None:
            raise CliError("NOT_FOUND", f"{args.skill} has no such version", f"`fsh skill show {args.skill}` lists them")
        if wanted == seen:
            return Result({**found, "changed": False})
        typed(args.skill, f"The sessions of {args.skill} follow version {seen or 'none'}. From the next one on they follow {wanted}, which is {found['state']} now:\n{_changes(conn, args.skill, seen, wanted)}\n"
                          f"`fsh skill show {args.skill} --version {wanted}` shows its pages.")
        return Result(versions.move(conn, args.skill, wanted, "active", "the user has activated it", "owner", seen=seen))
    finally:
        conn.close()


def main(argv: list[str] | None = None) -> None:
    p = _Parser(prog="fsh skill", description="The skills that came with fsh, and the version of its pages that a locked session follows. A person's rulebook is `fsh rulebook`.")
    sub = p.add_subparsers(dest="cmd", required=True, parser_class=_Parser)
    ls = sub.add_parser("list", help="the skills; for those whose pages a session follows also the active version, and the one that waits")
    s = sub.add_parser("show", help="the versions of one skill")
    s.add_argument("skill", help=f"one of {', '.join(versions.PAGES)}")
    s.add_argument("--version", help="the pages of this version")
    a = sub.add_parser("activate", help="only you, in a terminal: the version that the sessions follow from now on")
    a.add_argument("skill")
    a.add_argument("version", nargs="?", help="without it the one that came with this fsh")
    for q in (ls, s, a):
        q.add_argument("--format", choices=["json", "text"], default="json")
    _run("skill", p, list(sys.argv[1:] if argv is None else argv), lambda args: {"list": list_, "show": show, "activate": activate}[args.cmd](args))
