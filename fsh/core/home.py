"""`fsh home`: which home folder and database are used, and why. `fsh home move`: copy them to another folder.

The move keeps the user's data, so it follows six rules (`tests/unit/test_home_rules.py`, `tests/integration/test_home_move.py`):
every row arrives, also from an open WAL file; no old file is changed; nothing at the target is overwritten; the database comes last,
so a target that was not finished never looks complete, and the same call again finishes it; a second move changes nothing; a folder
that may hold a login is not copied. The only file of the old folder that can change is `*.db-shm`, SQLite's own memory between
processes, which holds no data."""

from __future__ import annotations

import filecmp
import hashlib
import os
import shutil
import sqlite3
import stat
import sys
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, NamedTuple

from fsh.core import config
from fsh.core.output import CliError, Result

DB = "knowledge.db"
LEFT = {"browser-profile": "it may hold a login; fsh does not use it any more", "sessions": "it may hold cookies; fsh does not use them any more"}
SIDES = ("-wal", "-shm", "-journal")
STAGING = ".move-"  # + the process id; inside the target, so that publishing a file is one step of the file system


def status(flag: str | None = None) -> dict[str, Any]:
    home = config.find_home(os.environ, config.CHECKOUT, Path.home())
    out = {"home": str(home.path), "why": home.why, "exists": home.path.is_dir()}
    if not flag and config.backend(os.environ) == config.POSTGRES:
        out |= {"db": str(config.db_path()), "db_why": "DATABASE_BACKEND is postgres"}  # this command does not ask a server
    else:
        db = config.find_db(flag, os.environ, config.CHECKOUT, Path.home())
        others = config.other_dbs(db.path, os.environ, config.CHECKOUT, Path.home())
        out |= {"db": str(db.path), "db_why": db.why, "db_exists": db.path.is_file(), **({"not_used": [str(p) for p in others]} if others else {})}
    return {**out, **({"note": aside} if (aside := config.left_aside(os.environ)) else {}), "package": str(config.PACKAGE_ROOT)}


# --- reading a database without changing it -------------------------------------------------------------

def _stamp(db: Path) -> tuple[int, int, int]:
    s = db.stat()
    return s.st_mtime_ns, s.st_size, s.st_ino


def _side(db: Path, end: str) -> Path:
    return db.with_name(db.name + end)


@contextmanager
def _reading(db: Path) -> Iterator[sqlite3.Connection]:
    """One read transaction. A database without a WAL has no other user, so it is opened as immutable: a plain read-only
    connection would leave new files beside it. If somebody writes to it meanwhile, that is noticed and refused."""
    db = db.resolve()
    quiet, before = not any(_side(db, s).exists() for s in SIDES), _stamp(db)
    conn = sqlite3.connect(f"{db.as_uri()}?mode=ro{'&immutable=1' if quiet else ''}", uri=True, isolation_level=None, timeout=10)
    try:
        conn.execute("BEGIN")
        conn.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()  # the snapshot starts with the first read
        yield conn
    finally:
        conn.close()
    if quiet and (_stamp(db) != before or _side(db, "-wal").exists()):
        raise CliError("CONFLICT", f"{db} was changed while it was copied", "run the same command again when no other fsh command writes")


class Contents(NamedTuple):
    rows: dict[str, int]
    digest: str


def _contents(conn: sqlite3.Connection) -> Contents:
    """Rows of each table and one checksum over the schema and every value of every row (rowid included)."""
    schema = conn.execute("SELECT type, name, tbl_name, sql FROM sqlite_master ORDER BY type, name").fetchall()
    h, rows, factory = hashlib.sha256(repr(schema).encode()), {}, conn.text_factory
    conn.text_factory = bytes  # stored text does not have to be valid UTF-8
    try:
        for kind, name, _, sql in schema:
            if kind != "table" or (sql or "").upper().startswith("CREATE VIRTUAL"):  # its rows lie in ordinary tables of their own
                continue
            quoted = '"' + name.replace('"', '""') + '"'
            try:
                cur = conn.execute(f"SELECT rowid, * FROM {quoted}")
            except sqlite3.OperationalError:  # WITHOUT ROWID
                cur = conn.execute(f"SELECT * FROM {quoted}")
            n = 0
            h.update(name.encode())
            for row in cur:
                h.update(repr(row).encode())
                n += 1
            rows[name] = n
    finally:
        conn.text_factory = factory
    return Contents(rows, h.hexdigest())


def _contents_of(db: Path) -> Contents:
    with _reading(db) as conn:
        return _contents(conn)


def _copy_db(src: Path, dest: Path) -> Contents:
    """Copy with SQLite's backup, then compare the copy with the source: rows of each table, then every value."""
    with _reading(src) as conn:
        want = _contents(conn)
        out = sqlite3.connect(dest)
        try:
            conn.backup(out)
        finally:
            out.close()
    got = _contents_of(dest)
    if got.rows != want.rows:
        wrong = {t: (n, got.rows.get(t)) for t, n in want.rows.items() if got.rows.get(t) != n}
        raise CliError("CONFLICT", f"the copy of {src.name} has other row counts: {wrong}", "nothing was put in place; run the same command again")
    if got != want:
        raise CliError("CONFLICT", f"the copy of {src.name} differs from the source", "nothing was put in place; run the same command again")
    shutil.copymode(src, dest)
    _to_disk(dest)
    return want


# --- files ----------------------------------------------------------------------------------------------

def _to_disk(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _copy_file(src: Path, dest: Path) -> None:
    shutil.copy2(src, dest)
    if not filecmp.cmp(src, dest, shallow=False):
        raise CliError("CONFLICT", f"{src} was changed while it was copied", "run the same command again when no other fsh command writes")
    _to_disk(dest)


def _make_dir(old: Path, new: Path) -> None:
    """A new folder with the mode of the old one, never more open in between; one that is there already stays as it is."""
    if not new.is_dir():
        new.mkdir(mode=0o700)
        new.chmod(stat.S_IMODE(old.stat().st_mode) | 0o700 if old.is_dir() else 0o700)


def _publish(tmp: Path, dest: Path) -> None:
    """Give the finished file its name in one step. Never overwrites: a file that is already there is an error."""
    try:
        os.link(tmp, dest)
    except FileExistsError as e:
        raise CliError("CONFLICT", f"{dest} appeared during the move; it was not overwritten") from e
    except OSError:  # a file system without hard links
        if os.path.lexists(dest):
            raise CliError("CONFLICT", f"{dest} appeared during the move; it was not overwritten") from None
        os.rename(tmp, dest)
    else:
        os.unlink(tmp)


def _is_db(p: Path) -> bool:
    if p.is_symlink() or not p.is_file():
        return False
    with open(p, "rb") as f:
        return f.read(16) == b"SQLite format 3\0"


def _is_staging(name: str) -> bool:
    return name.startswith(STAGING) and name[len(STAGING):].isdigit()


def old_browser_profile() -> Path:
    """Where the browser of the earlier version kept its profile. BROWSER_PROFILE_DIR can give it another name."""
    return config.resolve_path(os.getenv("BROWSER_PROFILE_DIR") or "data/browser-profile")


def _left_behind(source: Path) -> dict[Path, str]:
    left = {source / name: why for name, why in LEFT.items()}
    profile = Path(os.path.abspath(old_browser_profile()))
    if profile != source and profile.is_relative_to(source):
        left[profile] = LEFT["browser-profile"]
    return {p: why for p, why in left.items() if os.path.lexists(p)}


class Entry(NamedTuple):
    rel: Path
    kind: str  # dir, link, db, file


def _entries(source: Path, left: dict[Path, str]) -> list[Entry]:
    """Everything to copy except the database itself, folders before what they hold. Adds what it finds of `LEFT` to `left`."""
    out: list[Entry] = []
    for folder, dirs, files in os.walk(source, onerror=_raise):
        here = Path(folder)
        for name in {*dirs, *files} & {"browser-profile"}:  # also in a folder further down
            left.setdefault(here / name, LEFT["browser-profile"])
        dirs[:] = sorted(d for d in dirs if here / d not in left and not (here == source and _is_staging(d)))
        for d in dirs:
            link = (here / d).is_symlink()
            out.append(Entry((here / d).relative_to(source), "link" if link else "dir"))
        for f in sorted(files):
            p = here / f
            if p in left or (here == source and f in (DB, *(DB + s for s in SIDES))):
                continue
            if any(f.endswith(s) and _is_db(here / f[: -len(s)]) for s in SIDES):
                continue  # goes along with its database
            if p.is_symlink():
                out.append(Entry(p.relative_to(source), "link"))
            elif stat.S_ISREG(p.stat().st_mode):  # no sockets and pipes
                out.append(Entry(p.relative_to(source), "db" if _is_db(p) and any(_side(p, s).exists() for s in SIDES) else "file"))
    return out


def _raise(e: OSError) -> None:
    raise e


def _link_text(p: Path, source: Path) -> str:
    """A link inside the folder stays relative; one that leads out of it gets its full path, so that it still leads there."""
    text = os.readlink(p)
    full = os.path.abspath(p.parent / text)
    return text if not os.path.isabs(text) and Path(full).is_relative_to(source) else full


def _is_there(e: Entry, source: Path, target: Path) -> bool:
    """False: not at the target yet. True: there and the same. Otherwise a CONFLICT."""
    src, dest = source / e.rel, target / e.rel
    if not os.path.lexists(dest):
        return False
    same = {"dir": lambda: dest.is_dir(),
            "link": lambda: dest.is_symlink() and os.readlink(dest) == _link_text(src, source),
            "db": lambda: dest.is_file() and _contents_of(dest) == _contents_of(src),
            "file": lambda: dest.is_file() and not dest.is_symlink() and filecmp.cmp(src, dest, shallow=False)}[e.kind]
    if same():
        return True
    raise CliError("CONFLICT", f"{dest} already exists and is different", "nothing was overwritten; choose an empty folder with --to")


# --- move -----------------------------------------------------------------------------------------------

def _places(source: str | None, target: str | None) -> tuple[Path, Path, dict[str, str]]:
    """From where to where, and the settings with which the old folder was used. Without --to: into the folder that FSH_HOME names, else the default one."""
    env, user = dict(os.environ), Path.home()
    if target is None and env.get("FSH_HOME"):
        to = config.find_home(env, config.CHECKOUT, user).path
        env.pop("FSH_HOME")
    else:
        to = Path(os.path.abspath(Path(target).expanduser())) if target else config.find_home({}, None, user).path
    from_ = Path(source).expanduser() if source else config.find_home(env, config.CHECKOUT, user).path
    return from_.resolve(), to.resolve(), env


NAMES_DB = ("DATABASE_DSN", "FSH_DB", "KNOWLEDGE_DB_PATH")


def _database_of(src: Path, env: dict[str, str]) -> Path | None:
    """The database that goes along: the one in the folder, else the one that this home folder uses in the folder of dth, hph and fsh. None: it is on a server."""
    if (src / DB).is_file():
        return src / DB
    if src == config.find_home(env, config.CHECKOUT, Path.home()).path.resolve():
        if config.backend(env) == config.POSTGRES:
            return None
        if (found := config.find_db(None, env, config.CHECKOUT, Path.home()).path).name == config.SHARED_DB and found.is_file():
            return found
    raise CliError("NOT_FOUND", f"{src} holds no {DB}", "name the old folder with --from; `fsh home` shows what is used now")


def _next_steps(target: Path, on_server: bool = False) -> list[str]:
    """What the user has to set so that fsh uses the new folder, and the database in it."""
    env, steps, user = dict(os.environ), [], Path.home()
    free = {k: v for k, v in env.items() if k not in NAMES_DB}
    if config.find_home(env, config.CHECKOUT, user).path.resolve() != target or not on_server and config.find_db(None, free, config.CHECKOUT, user).path.resolve() != target / DB:
        steps.append(f"set FSH_HOME={target} (in your shell profile); until then fsh uses the old folder")
        env["FSH_HOME"] = str(target)
    for name in () if on_server else NAMES_DB:
        if not env.get(name) or name == "DATABASE_DSN" and config._dsn(env)[1] != config.SQLITE:
            continue
        if config.find_db(None, {k: v for k, v in env.items() if k == name or k == "FINSOCNET_ROOT"}, config.CHECKOUT, user).path.resolve() != target / DB:
            steps.append(f"remove {name} from the environment and the .env file; it still names {env[name]}")
    return steps or ["nothing: fsh uses the new folder from now on"]


def _drop_old_staging(target: Path) -> None:
    """What a move that was killed left at the target; the folder of a move that still runs stays."""
    for d in (d for d in target.glob(STAGING + "*") if _is_staging(d.name)):
        pid = int(d.name[len(STAGING):])
        try:
            if pid != os.getpid():
                os.kill(pid, 0)
                continue
        except ProcessLookupError:
            pass
        except OSError:
            continue
        shutil.rmtree(d)


def move(source: str | None = None, target: str | None = None) -> dict[str, Any]:
    src, dst, env = _places(source, target)
    if src == dst:
        return {"from": str(src), "to": str(dst), "moved": False, "why": "this is already the home folder", "next": _next_steps(dst)}
    if src.is_relative_to(dst) or dst.is_relative_to(src):
        raise CliError("USAGE", f"{src} and {dst} lie inside each other", "choose another folder with --to")
    db = _database_of(src, env)
    try:
        return _move(src, dst, db)
    except (OSError, sqlite3.Error) as e:
        raise CliError("INTERNAL", f"the move stopped: {type(e).__name__}: {e}",
                       f"the old folder is unchanged and still complete; {dst} is not finished. Remove the cause, then run the same command again") from e


def _move(src: Path, dst: Path, old_db: Path | None) -> dict[str, Any]:
    left = _left_behind(src)
    entries = _entries(src, left) if src.is_dir() else []
    db = dst / DB
    if old_db is None:
        return _move_files(src, dst, entries, left)
    if os.path.lexists(db) and (not db.is_file() or _contents_of(db) != _contents_of(old_db)):
        raise CliError("CONFLICT", f"{db} already exists and holds other data", "nothing was changed; choose another folder with --to, or go on with that one")
    todo = [e for e in entries if not _is_there(e, src, dst)]
    _drop_old_staging(dst)
    done = {"from": str(src), "to": str(dst), "left_behind": [{"path": str(p), "why": why} for p, why in left.items()], "old_files": "unchanged; delete them yourself when you no longer need them"}
    done["database"] = {"from": str(old_db), "to": str(db), "used": f"{db}, as soon as what `next` says is done; {old_db} stays as it is and gets no new rows then"}
    if db.is_file() and not todo:
        return {**done, "moved": False, "why": "the target already holds the same data", "next": _next_steps(dst)}

    dst.parent.mkdir(parents=True, exist_ok=True)
    _make_dir(src, dst)
    staging = dst / f"{STAGING}{os.getpid()}"
    staging.mkdir(mode=0o700)
    try:
        contents, backup = None, None
        if not db.is_file():
            contents = _copy_db(old_db, staging / "backup.db")
            _copy_db(staging / "backup.db", staging / DB)
        _copy(todo, src, dst, staging)
        if contents:
            backup = _keep_backup(staging / "backup.db", dst, contents)  # after the files: one of them can be this backup already
            # last: only now the target looks complete
            _publish(staging / DB, db)
            _to_disk(dst)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    return {**done, "moved": True, "files": sum(e.kind != "dir" for e in todo) + bool(contents), "tables": len(contents.rows) if contents else None,
            "rows": sum(contents.rows.values()) if contents else None, "backup": str(backup) if backup else None, "next": _next_steps(dst)}


def _copy(todo: list[Entry], src: Path, dst: Path, staging: Path) -> None:
    for i, e in enumerate(todo):
        old, new, tmp = src / e.rel, dst / e.rel, staging / str(i)
        if e.kind == "dir":
            _make_dir(old, new)
        elif e.kind == "link":
            os.symlink(_link_text(old, src), new)
        else:
            _copy_db(old, tmp) if e.kind == "db" else _copy_file(old, tmp)
            _publish(tmp, new)


def _move_files(src: Path, dst: Path, entries: list[Entry], left: dict[Path, str]) -> dict[str, Any]:
    """The home folder of somebody whose database is on a server: the database stays where it is."""
    todo = [e for e in entries if not _is_there(e, src, dst)]
    _drop_old_staging(dst)
    done = {"from": str(src), "to": str(dst), "left_behind": [{"path": str(p), "why": why} for p, why in left.items()], "old_files": "unchanged; delete them yourself when you no longer need them",
            "database": {"used": f"{config.db_path()}, as before: it is on a server, and only files were copied"}}
    if not todo and dst.is_dir():
        return {**done, "moved": False, "why": "the target already holds the same files", "next": _next_steps(dst, True)}
    dst.parent.mkdir(parents=True, exist_ok=True)
    _make_dir(src, dst)
    staging = dst / f"{STAGING}{os.getpid()}"
    staging.mkdir(mode=0o700)
    try:
        _copy(todo, src, dst, staging)
        _to_disk(dst)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    return {**done, "moved": True, "files": sum(e.kind != "dir" for e in todo), "tables": None, "rows": None, "backup": None, "next": _next_steps(dst, True)}


def _keep_backup(copy: Path, dst: Path, contents: Contents) -> Path:
    """The state before the move, in the backups of the new folder. A second try keeps the backup of the first."""
    folder, mark = dst / "backups", f"-pre-move-{contents.digest[:8]}.db"
    folder.mkdir(mode=0o700, exist_ok=True)
    for old in folder.glob(f"knowledge-*{mark}"):
        if _contents_of(old) == contents:
            return old
    dest = folder / f"knowledge-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}{mark}"
    _publish(copy, dest)
    return dest


# --- command --------------------------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> None:
    from fsh.commands._script import _Parser, _run
    p = _Parser(prog="fsh home", description="Which home folder and database are used, and why.")
    p.add_argument("--db", help="show which database this value would name")
    p.add_argument("--format", choices=["json", "text"], default="json")
    p.set_defaults(cmd="show")
    sub = p.add_subparsers(parser_class=_Parser)
    m = sub.add_parser("move", help="copy the home folder; the old one stays as it is")
    m.add_argument("--from", dest="source", help="the old folder (default: the one in use)")
    m.add_argument("--to", dest="target", help="the new folder (default: FSH_HOME, else ~/.local/share/fsh)")
    m.add_argument("--format", choices=["json", "text"], default="json")
    m.set_defaults(cmd="move")
    _run("home", p, list(sys.argv[1:] if argv is None else argv), lambda a: Result(move(a.source, a.target) if a.cmd == "move" else status(a.db)))
