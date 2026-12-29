"""Settings and paths (specs/00-conventions.md §6). The only module that decides where things are.

Two places are kept apart: the *package* (migrations, config, skills: the checkout, or inside an installed wheel) and the *home
folder* (the database and everything fsh writes). `data/…` in a path, a setting or a stored row stands for the home folder."""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING, Mapping, MutableMapping, NamedTuple

if TYPE_CHECKING:
    from fsh.core.server import Server


def _checkout() -> Path | None:
    """The checkout this code lies in; None in an installed package. Never the current folder."""
    root = Path(__file__).resolve().parents[2]
    return root if (root / "pyproject.toml").is_file() and (root / "migrations").is_dir() else None


CHECKOUT = _checkout()
PACKAGE_ROOT = CHECKOUT or Path(__file__).resolve().parents[1] / "_bundle"  # filled by the wheel build, see pyproject.toml

if CHECKOUT and (CHECKOUT / ".env").exists():
    from dotenv import load_dotenv
    load_dotenv(CHECKOUT / ".env")


# --- settings -------------------------------------------------------------------------------------------

def setting(name: str, default: str | None = None) -> str | None:
    """`FSH_<name>`, else the old `FINSOCNET_<name>`, else the default. An empty value counts as not set."""
    if name in ("HOME", "ROOT", "DB"):  # FINSOCNET_HOME and FINSOCNET_ROOT name the checkout, not the home folder
        raise ValueError(f"{name} has rules of its own: find_home, find_db")
    return os.getenv(f"FSH_{name}") or os.getenv(f"FINSOCNET_{name}") or default


# --- which database -------------------------------------------------------------------------------------
# DB-1 to DB-4 of the contract that dth, hph and fsh share (docs/configuration.md). They read the same variables.

SQLITE, POSTGRES = "sqlite", "postgres"
BACKENDS = {"": SQLITE, "sqlite": SQLITE, "postgres": POSTGRES, "postgresql": POSTGRES, "pg": POSTGRES}
SHARED_DB, OWN_DB = "fsh.db", "knowledge.db"  # its name in the folder of the three tools, and in a home folder of fsh
SERVER = "postgresql://"
PATHS = ("FSH_HOME", "FINSOCNET_ROOT", "FSH_DB", "KNOWLEDGE_DB_PATH", "DATABASE_DIR")  # each names a file or a folder
PARTS = ("POSTGRES_HOST", "POSTGRES_USER", "POSTGRES_DB")  # each is one part of an address


def _wrong(message: str, hint: str | None = None) -> Exception:
    from fsh.core.output import CliError
    return CliError("USAGE", message, hint)


def _is_address(value: str | None) -> bool:
    """Does it begin as the address of a PostgreSQL server does: `postgresql://`, `postgres://`, `postgresql+<driver>://`?"""
    scheme, sign, _ = (value or "").strip().lower().partition("://")
    return bool(sign) and scheme.partition("+")[0] in ("postgresql", "postgres")


def refuse_address(env: Mapping[str, str], *names: str) -> None:
    """DB-7: with an address in one of these settings, its password would stand in the path of a file or in a message."""
    for name in names:
        if _is_address(env.get(name)):
            raise _wrong(f"{name} holds the address of a server, which belongs in DATABASE_DSN together with DATABASE_BACKEND=postgres")


def option_wins(env: MutableMapping[str, str]) -> None:
    """`--db` goes before every setting. So with it an address in one of those counts as not set, and is no error."""
    for name in (*PATHS, *PARTS):
        if _is_address(env.get(name)):
            del env[name]


def backend(env: Mapping[str, str]) -> str:
    """DB-1: `sqlite` or `postgres`; anything else is an error of one line."""
    given = (env.get("DATABASE_BACKEND") or "").strip()
    if given.lower() not in BACKENDS:
        said = "an address, which belongs in DATABASE_DSN" if "://" in given else repr(given)  # it may hold a password
        raise _wrong(f"DATABASE_BACKEND is {said}, and fsh knows only sqlite and postgres")
    return BACKENDS[given.lower()]


def _dsn(env: Mapping[str, str]) -> tuple[str, str]:
    """`DATABASE_DSN` and the backend that it is for. An address of another kind is never repeated: it may hold a password."""
    dsn = (env.get("DATABASE_DSN") or "").strip()
    kind = {"": "", "sqlite": SQLITE, "postgresql": POSTGRES, "postgres": POSTGRES}.get(dsn.partition(":")[0].lower())
    if kind is None:
        raise _wrong("DATABASE_DSN has to begin with sqlite:/// or postgresql://")
    return dsn, kind


def _from_here(value: str, user_home: Path) -> Path:
    """The path in a setting that the three tools share: `~` is the user's home, a relative one counts from the current folder, as in the others."""
    return Path(os.path.abspath(user_home / value[2:] if value.startswith("~/") else user_home if value == "~" else value))


def _file_of(dsn: str, user_home: Path) -> Path:
    from urllib.parse import unquote
    name = unquote(dsn[len("sqlite:///"):])
    if not dsn.lower().startswith("sqlite:///") or "?" in dsn or name in ("", ":memory:") or "\0" in name:
        raise _wrong("DATABASE_DSN has to name a file: sqlite:///relative.db or sqlite:////full/path.db")
    return _from_here(name, user_home)


# --- home folder and database ---------------------------------------------------------------------------

class Choice(NamedTuple):
    path: Path
    why: str


def find_home(env: Mapping[str, str], checkout: Path | None, user_home: Path) -> Choice:
    """The folder of models, pictures and backups, and of a database from before the shared folder: the first of four places. `FINSOCNET_HOME` is none of them."""
    refuse_address(env, "FSH_HOME", "FINSOCNET_ROOT")
    if env.get("FSH_HOME"):
        p = Path(env["FSH_HOME"]).expanduser()
        return Choice(p if p.is_absolute() else (checkout or user_home) / p, "FSH_HOME is set")
    if env.get("FINSOCNET_ROOT"):
        return Choice(Path(env["FINSOCNET_ROOT"]).resolve() / "data", "data/ under FINSOCNET_ROOT, the old setting")
    if checkout and os.path.isfile(checkout / "data" / OWN_DB):
        return Choice(checkout / "data", "data/ of the checkout holds a knowledge.db")
    return Choice(user_home / ".local" / "share" / "fsh", "the default")


def find_db(flag: str | None, env: Mapping[str, str], checkout: Path | None, user_home: Path) -> Choice:
    """DB-4, the database file of SQLite: the first of these. It only looks; nothing is made, moved or copied.

    `--db`; a `sqlite:///` address; an older setting of fsh, by itself or through the home folder that it names; `DATABASE_DIR`; the file in the folder
    that dth, hph and fsh share, when it is there; the one in the older home folder, when it is there; a new one in the shared folder."""
    if flag:
        env = dict(env)
        option_wins(env)
    home = find_home(env, checkout, user_home).path

    def named(value: str) -> Path:
        """A relative path counts from the checkout (or `FINSOCNET_ROOT`), without one from the home folder."""
        root = Path(env["FINSOCNET_ROOT"]).resolve() if env.get("FINSOCNET_ROOT") else checkout
        p = Path(value).expanduser()
        return p if p.is_absolute() else root / p if root else _in_home(p, home)
    if flag:
        if "://" in flag:
            raise _wrong("--db names a file; for PostgreSQL set DATABASE_BACKEND=postgres and DATABASE_DSN", "an address on the command line would show its password to every program of this computer")
        return Choice(named(flag), "--db")
    refuse_address(env, *PATHS)
    dsn, kind = _dsn(env)
    if kind == SQLITE:
        return Choice(_file_of(dsn, user_home), "DATABASE_DSN names it")
    for name in ("FSH_DB", "KNOWLEDGE_DB_PATH"):
        if env.get(name):
            return Choice(named(env[name]), f"{name} is set")
    if env.get("FSH_HOME") or env.get("FINSOCNET_ROOT"):
        return Choice(home / OWN_DB, "knowledge.db in the home folder")
    if (folder := (env.get("DATABASE_DIR") or "").strip()):
        return Choice(_from_here(folder, user_home) / SHARED_DB, "DATABASE_DIR is set")
    shared = user_home / ".lazyquant" / "db" / SHARED_DB
    if not os.path.isfile(shared) and os.path.isfile(home / OWN_DB):
        return Choice(home / OWN_DB, "knowledge.db in the home folder")
    return Choice(shared, "fsh.db in the folder that dth, hph and fsh share")


def other_dbs(used: Path, env: Mapping[str, str], checkout: Path | None, user_home: Path) -> list[Path]:
    """The databases at the other places of DB-4 that are there, too, and are not used."""
    places = [user_home / ".lazyquant" / "db" / SHARED_DB, find_home(env, checkout, user_home).path / OWN_DB, find_home({}, checkout, user_home).path / OWN_DB,
              user_home / ".local" / "share" / "fsh" / OWN_DB]
    if (folder := (env.get("DATABASE_DIR") or "").strip()):
        places.insert(0, _from_here(folder, user_home) / SHARED_DB)
    return [p for p in dict.fromkeys(places) if os.path.isfile(p) and not (p == used or os.path.exists(used) and p.samefile(used))]


def left_aside(env: Mapping[str, str]) -> str | None:
    """`DATABASE_BACKEND` decides; an address for the other backend is not used, and `doctor` says so."""
    _, kind = _dsn(env)
    used = backend(env)
    return f"DATABASE_DSN names a {'SQLite file' if kind == SQLITE else 'PostgreSQL server'} and is not used: DATABASE_BACKEND is {used}" if kind and kind != used else None


def _in_home(p: Path, home: Path) -> Path:
    return home.joinpath(*p.parts[1:]) if p.parts[:1] == ("data",) else home / p


def data_dir() -> Path:
    """The home folder."""
    return find_home(os.environ, CHECKOUT, Path.home()).path


def db_path(flag: str | None = None) -> Path | Server:
    """Where the database is: a file, or a server (`fsh/core/server.py`). `--db` always names a file, and with it this process forgets an address in another setting."""
    if flag:
        option_wins(os.environ)
    if not flag and backend(os.environ) == POSTGRES:
        from fsh.core import server
        refuse_address(os.environ, *PATHS)
        return server.settings(os.environ)
    return find_db(flag, os.environ, CHECKOUT, Path.home()).path


def db_at(name: str) -> Path | Server:
    """Back from the text of `db_path`, as `Ctx` carries it. The text of a server holds no password; this process has to have the settings for the same one."""
    if not name.startswith(SERVER):
        return Path(name)
    from fsh.core import server
    if str(here := server.settings(os.environ)) != name:
        raise _wrong(f"the settings of this process name another server than {name}")
    return here


# --- other paths ----------------------------------------------------------------------------------------

def _root() -> Path | None:
    """Where relative paths count from: the old `FINSOCNET_ROOT`, else the checkout."""
    refuse_address(os.environ, "FINSOCNET_ROOT")
    override = os.getenv("FINSOCNET_ROOT")
    return Path(override).resolve() if override else CHECKOUT


def repo_root() -> Path:
    """The folder with migrations/, config/, commands/ and skills/. A checkout can use those under `FINSOCNET_ROOT`."""
    root = _root()
    return root if CHECKOUT and root and (root / "migrations").is_dir() else PACKAGE_ROOT


def resolve_path(value: str | os.PathLike[str]) -> Path:
    """An absolute path as it is, `data/…` in the home folder, any other from the checkout; never from the current folder."""
    p = Path(value).expanduser()
    if p.is_absolute():
        return p
    root = _root()
    return _in_home(p, data_dir()) if p.parts[:1] == ("data",) or root is None else root / p


def shown_path(p: Path) -> str:
    """For an answer: relative inside the checkout, as the commands in the skills write it, else the full path."""
    root = _root()
    return str(p.relative_to(root)) if root and p.is_relative_to(root) else str(p)


def stored_path(p: Path) -> str:
    """For a row of the database: `data/…`, which stays right when the home folder moves. `resolve_path` reads it back."""
    return (Path("data") / p.relative_to(data_dir())).as_posix()


def work_dir(run_id: int) -> Path:
    return data_dir() / "work" / str(run_id)


def migrations_dir() -> Path:
    return repo_root() / "migrations"


def schemas_dir() -> Path:
    return Path(__file__).resolve().parent / "schemas"


def log_level() -> str:
    return (setting("LOG_LEVEL") or "INFO").upper()


def env_run_id() -> int | None:
    raw = setting("RUN_ID")
    return int(raw) if raw and raw.isdigit() else None
