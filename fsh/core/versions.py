"""The instructions of the locked sessions, and their versions (`skill_versions`). A page changes what a session stores, so the store keeps the pages it follows:
a page that changes on the disk is a draft and changes no session before its version is activated (VER-R1), by the user in a terminal or by the record of a passed gate.

    draft ─► active ─► retired ─► active …
                └────► frozen ─► active (only the user), or retired

At most one version of a skill is active (SKL-R8). Which version may still store something is asked in the transaction that stores it (SKL-R9)."""

from __future__ import annotations

from hashlib import sha256
from typing import Any, Mapping, NamedTuple

from fsh.core import config
from fsh.core.db import Connection, IntegrityError, dumps, has, loads, transaction
from fsh.core.ids import utc_now
from fsh.core.output import CliError

PAGES = {"fsh-cards": ("cards.md",), "fsh-people": ("people.md", "review.md"), "fsh-read": ("learn.md", "read.md"), "fsh-improve": ("judge.md",)}  # skill -> what a session of it cannot do without
BY_HAND = "by-hand"  # a person typed the command: no session, no version, no state
MOVES = {("draft", "active"), ("active", "retired"), ("active", "frozen"), ("frozen", "active"), ("frozen", "retired"), ("retired", "active")}
NEEDS_THE_OWNER = {("frozen", "active")}


class Follows(NamedTuple):
    """The version that a session follows, with its pages. `waits`: another one that lies on the disk."""

    skill: str
    version: str
    pages: Mapping[str, str]
    waits: str | None = None

    @property
    def warnings(self) -> list[str]:
        from fsh.core import gate
        other = ", or a gate has passed" if self.skill in gate.SKILLS else ""
        return [f"the pages of {self.skill} on this computer are version {self.waits}; the sessions follow {self.version} until the user types `fsh skill activate {self.skill}`{other}"] if self.waits else []


def _known(skill: str) -> str:
    if skill not in PAGES:
        raise CliError("NOT_FOUND", "no such skill has versions", f"one of {', '.join(PAGES)}")
    return skill


def version_of(pages: Mapping[str, str]) -> str:
    """The first 12 characters of a SHA-256 over the pages with their names."""
    return sha256("".join(f"{name}\0{pages[name]}\0" for name in sorted(pages)).encode()).hexdigest()[:12]


def on_disk(skill: str) -> dict[str, str]:
    """The pages as they came with fsh, whatever ends their lines. A page that is no text counts as one that is not there."""
    out = {}
    for path in sorted((config.repo_root() / "skills" / _known(skill) / "session").glob("*.md")):
        try:
            out[path.name] = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
    return out


def must_have(conn: Connection) -> None:
    if not has(conn, "skill_versions"):
        raise CliError("CONFLICT", "this database is older than the versions of the skills", "`fsh kb migrate` brings it up to date; it makes a backup first")


def _rows(conn: Connection, skill: str) -> dict[str, dict[str, Any]]:
    return {r["version"]: dict(r) for r in conn.execute("SELECT * FROM skill_versions WHERE skill = ? ORDER BY since, version", (skill,))}


def _active(rows: Mapping[str, Mapping[str, Any]]) -> str | None:
    return next((v for v, r in rows.items() if r["state"] == "active"), None)


def _lacks(skill: str, pages: Mapping[str, str]) -> list[str]:
    return [p for p in PAGES[skill] if not pages.get(p, "").strip()]


def pages_of(row: Mapping[str, Any]) -> dict[str, str]:
    return loads(row["pages_json"], {})


def whole(skill: str, pages: Mapping[str, str]) -> bool:
    return not _lacks(skill, pages)


def in_use(rows: Mapping[str, Mapping[str, Any]]) -> str | None:
    """The active version, else the frozen one that was active last: with it a changed version is compared."""
    frozen = [(r["last_run"] or 0, r["since"], v) for v, r in rows.items() if r["state"] == "frozen"]
    return _active(rows) or (max(frozen)[2] if frozen else None)


def look(conn: Connection, skill: str) -> tuple[dict[str, dict[str, Any]], str | None]:
    """What the store knows of a skill, and the version on the disk. A version that it does not know is entered: the first one that ever came with its pages as
    active, every later one as a draft."""
    must_have(conn)
    pages = on_disk(skill)
    here, rows = version_of(pages) if pages else None, _rows(conn, skill)
    if here is None or here in rows and rows[here]["pages_json"] != "{}":
        return rows, here
    with transaction(conn):
        first = not any(r["state"] != "retired" or r["pages_json"] != "{}" for r in _rows(conn, skill).values()) and not _lacks(skill, pages)
        conn.execute("INSERT OR IGNORE INTO skill_versions (skill, version, state, pages_json, since, why, by) VALUES (?, ?, ?, ?, ?, ?, 'fsh')",
                     (skill, here, "active" if first else "draft", dumps(pages), utc_now(), "the first one" if first else "it lies on the disk"))
    return _rows(conn, skill), here


def follow(conn: Connection, skill: str) -> Follows:
    """The version that a session begins with: the active one as the store keeps it. A draft on the disk whose gate has passed becomes that one here (VER-R1); a
    version that was in use before never does so by its record, because whoever took it out of use had a reason."""
    from fsh.core import gate
    rows, here = look(conn, skill)
    if here and rows[here]["state"] == "draft" and gate.has_passed(skill, in_use(rows), here):
        try:
            move(conn, skill, here, "active", "its gate has passed", "gate", seen=_active(rows))
        except CliError as e:
            if e.code != "CONFLICT":  # somebody else was quicker
                raise
        rows = _rows(conn, skill)
    if (now := _active(rows)) is None:
        frozen = next((v for v, r in rows.items() if r["state"] == "frozen"), None)
        raise CliError("CONFLICT", f"version {frozen} of {skill} is frozen" if frozen else f"no version of {skill} is active", f"the user types `fsh skill activate {skill}{f' {frozen}' if frozen else ''}`")
    return Follows(skill, now, loads(rows[now]["pages_json"], {}), here if here != now else None)


def may_store(conn: Connection, made_by: Follows | None, run_id: int) -> str:
    """What stands beside a card or an answer as its version. SKL-R9: an active version stores, a retired one in a run that began before, a frozen one not. The
    caller holds the transaction that stores."""
    if made_by is None:
        return BY_HAND
    r = conn.execute("SELECT state, last_run FROM skill_versions WHERE skill = ? AND version = ?", (made_by.skill, made_by.version)).fetchone()
    if r is None or r["state"] != "active" and not (r["state"] == "retired" and run_id <= (r["last_run"] or 0)):
        raise CliError("CONFLICT", f"version {made_by.version} of {made_by.skill} is {r['state'] if r else 'not known'}: it stores nothing more", "end this session; the next one follows the active version")
    return made_by.version


def move(conn: Connection, skill: str, version: str, to: str, why: str, by: str, *, seen: str | None = None) -> dict[str, Any]:
    """One step of a version. What becomes active retires the one before it in the same step. `seen`: the active version that whoever decides has before them; when it
    is another one by now, nothing changes."""
    must_have(conn)
    try:
        with transaction(conn):
            rows, now = _rows(conn, _known(skill)), utc_now()
            r, before = rows.get(version), _active(rows)
            if r is None:
                raise CliError("NOT_FOUND", f"{skill} has no such version", f"`fsh skill show {skill}` lists them")
            if to == "active" and before != seen:
                raise CliError("CONFLICT", f"version {before} of {skill} has become active meanwhile" if before else f"no version of {skill} is active any more", f"look again: `fsh skill show {skill}`")
            if r["state"] == to:
                return {**_shown(r), "changed": False}
            if (r["state"], to) not in MOVES or (r["state"], to) in NEEDS_THE_OWNER and by != "owner":
                raise CliError("CONFLICT", f"a {r['state']} version does not become {to}" + (" but by the user" if (r["state"], to) in MOVES else ""), f"`fsh skill show {skill}`")
            if to == "active":
                if lacks := _lacks(skill, loads(r["pages_json"], {})):
                    raise CliError("CONFLICT", f"version {version} of {skill} cannot be active: {', '.join(lacks)} is missing", "take one with all its pages")
                if before:
                    _to(conn, skill, before, "retired", f"{version} took its place", by, now)
            _to(conn, skill, version, to, why, by, now)
            if to == "active" and by == "owner" and r["state"] != "draft":
                from fsh.core import drift
                drift.goes_on(conn, skill, version, r["state"])
            return {**_shown(_rows(conn, skill)[version]), "changed": True, **({"retired": before} if to == "active" and before else {})}
    except IntegrityError:
        raise CliError("CONFLICT", f"another version of {skill} has become active at the same time", f"look again: `fsh skill show {skill}`") from None


def freeze(conn: Connection, skill: str, version: str, why: str, by: str) -> bool:
    """Stops a version in the transaction that shows its cards to be wrong, or that takes them back (`fsh/core/drift.py`): also a retired one, because a run that began
    before may still store by it. True when it was not frozen before."""
    r = conn.execute("SELECT state FROM skill_versions WHERE skill = ? AND version = ?", (skill, version)).fetchone()
    if r is None or r["state"] not in ("active", "retired"):
        return False
    _to(conn, skill, version, "frozen", why, by, utc_now())
    return True


def _to(conn: Connection, skill: str, version: str, state: str, why: str, by: str, now: str) -> None:
    conn.execute("""UPDATE skill_versions SET last_run = CASE WHEN state = 'active' THEN (SELECT MAX(id) FROM agent_runs) END, state = ?, since = ?, why = ?, by = ?
                    WHERE skill = ? AND version = ?""", (state, now, why, by, skill, version))  # one that was frozen ends no run


def _shown(r: Mapping[str, Any]) -> dict[str, Any]:
    return {k: r[k] for k in ("skill", "version", "state", "since", "why", "by")} | {"pages": sorted(loads(r["pages_json"], {}))}


def listed(conn: Connection) -> list[dict[str, Any]]:
    """For each skill with versions the active one, and the one on the disk when it is another."""
    out = []
    for skill in PAGES:
        rows, here = look(conn, skill)
        now = _active(rows)
        out.append({"skill": skill, "active": now, "since": rows[now]["since"] if now else None, "on_disk": here, "waits": here if here != now else None, "versions": len(rows)})
    return out


def shown(conn: Connection, skill: str) -> dict[str, Any]:
    rows, here = look(conn, _known(skill))
    return {"skill": skill, "active": _active(rows), "on_disk": here, "versions": [_shown(r) for r in reversed(list(rows.values()))]}
