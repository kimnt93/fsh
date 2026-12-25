"""Settings and paths (specs/00-conventions.md §6). The only module that decides where things are.

Two places are kept apart: the *package* (migrations, config, skills: the checkout, or inside an installed wheel) and the *home
folder* (the database and everything fsh writes). `data/…` in a path, a setting or a stored row stands for the home folder."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Mapping, NamedTuple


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


# --- home folder and database ---------------------------------------------------------------------------

class Choice(NamedTuple):
    path: Path
    why: str


def find_home(env: Mapping[str, str], checkout: Path | None, user_home: Path) -> Choice:
    """The folder of the database, models, pictures and backups: the first of four places. `FINSOCNET_HOME` is none of them."""
    if env.get("FSH_HOME"):
        p = Path(env["FSH_HOME"]).expanduser()
        return Choice(p if p.is_absolute() else (checkout or user_home) / p, "FSH_HOME is set")
    if env.get("FINSOCNET_ROOT"):
        return Choice(Path(env["FINSOCNET_ROOT"]).resolve() / "data", "data/ under FINSOCNET_ROOT, the old setting")
    if checkout and (checkout / "data" / "knowledge.db").is_file():
        return Choice(checkout / "data", "data/ of the checkout holds a knowledge.db")
    return Choice(user_home / ".local" / "share" / "fsh", "the default")


def find_db(flag: str | None, env: Mapping[str, str], checkout: Path | None, user_home: Path) -> Choice:
    """The database file. A relative path counts from the checkout (or `FINSOCNET_ROOT`), without one from the home folder."""
    home = find_home(env, checkout, user_home).path
    for value, why in ((flag, "--db"), (env.get("FSH_DB"), "FSH_DB is set"), (env.get("KNOWLEDGE_DB_PATH"), "KNOWLEDGE_DB_PATH is set")):
        if value:
            root = Path(env["FINSOCNET_ROOT"]).resolve() if env.get("FINSOCNET_ROOT") else checkout
            p = Path(value).expanduser()
            return Choice(p if p.is_absolute() else root / p if root else _in_home(p, home), why)
    return Choice(home / "knowledge.db", "knowledge.db in the home folder")


def _in_home(p: Path, home: Path) -> Path:
    return home.joinpath(*p.parts[1:]) if p.parts[:1] == ("data",) else home / p


def data_dir() -> Path:
    """The home folder."""
    return find_home(os.environ, CHECKOUT, Path.home()).path


def db_path(flag: str | None = None) -> Path:
    return find_db(flag, os.environ, CHECKOUT, Path.home()).path


# --- other paths ----------------------------------------------------------------------------------------

def _root() -> Path | None:
    """Where relative paths count from: the old `FINSOCNET_ROOT`, else the checkout."""
    override = os.getenv("FINSOCNET_ROOT")
    return Path(override).resolve() if override else CHECKOUT


def repo_root() -> Path:
    """The folder with migrations/, config/, commands/ and .agents/skills/. A checkout can use those under `FINSOCNET_ROOT`."""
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
