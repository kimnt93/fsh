"""HOM-R1 and HOM-R2: which home folder and which database win, for every combination of the settings."""

from __future__ import annotations

import itertools
import json
from pathlib import Path

import pytest

from fsh.core import config, home, kb_cli

ABS_DB = "/elsewhere/other.db"


def first(*choices):
    return next(path for given, path in choices if given)


@pytest.fixture(scope="module")
def places(tmp_path_factory):
    base = tmp_path_factory.mktemp("places")
    with_db, without_db = base / "with", base / "without"
    for p in (with_db, without_db):
        (p / "data").mkdir(parents=True)
    (with_db / "data" / "knowledge.db").touch()
    return {"with": with_db, "without": without_db, "installed": None, "user": base / "user", "root": base / "root"}


def test_hom_r1_r2_every_combination(places):
    user, root = places["user"], places["root"]
    n = 0
    for kind, fsh_home, old_root, old_home, fsh_db, kdb, flag in itertools.product(
            ("with", "without", "installed"), (None, "", "/new/home", "~/h", "rel/h"), (None, "", str(root)), (None, "/app"),
            (None, "", ABS_DB, "data/x.db"), (None, "", "/k/k.db", "data/knowledge.db"), (None, "/f/f.db", "data/f.db")):
        checkout = places[kind]
        env = {k: v for k, v in {"FSH_HOME": fsh_home, "FINSOCNET_ROOT": old_root, "FINSOCNET_HOME": old_home, "FSH_DB": fsh_db, "KNOWLEDGE_DB_PATH": kdb}.items() if v is not None}
        named = {"/new/home": Path("/new/home"), "~/h": Path("~/h").expanduser(), "rel/h": (checkout or user) / "rel/h"}.get(fsh_home)
        want_home = first((fsh_home, named), (old_root, root / "data"), (kind == "with", places["with"] / "data"), (True, user / ".local/share/fsh"))

        def file(value: str) -> Path:
            if value.startswith("/"):
                return Path(value)
            counts_from = root if old_root else checkout
            return counts_from / value if counts_from else want_home / value.removeprefix("data/")

        want_db = first((flag, file(flag or "/")), (fsh_db, file(fsh_db or "/")), (kdb, file(kdb or "/")), (fsh_home or old_root or kind == "with", want_home / "knowledge.db"),
                        (True, user / ".lazyquant/db/fsh.db"))  # DB-4; `test_database_rules.py` has the rest of it
        case = f"checkout {kind}, {env}, --db {flag}"
        assert config.find_home(env, checkout, user).path == want_home, f"HOM-R1: {case}"
        assert config.find_db(flag, env, checkout, user).path == want_db, f"HOM-R2: {case}"
        n += 1
    assert n == 3 * 5 * 3 * 2 * 4 * 4 * 3


def test_hom_r1_finsocnet_home_is_the_checkout_and_never_the_data_folder(places):
    """In Docker and in installed slash commands `FINSOCNET_HOME` is `/app`: it must not lead to an empty database there."""
    choice = config.find_home({"FINSOCNET_HOME": "/app"}, places["with"], places["user"])
    assert choice.path == places["with"] / "data"
    with pytest.raises(ValueError):
        config.setting("HOME")


@pytest.mark.parametrize("home_by", ["FSH_HOME", "FINSOCNET_ROOT", "checkout", "default"])
@pytest.mark.parametrize("db_by", ["--db", "FSH_DB", "KNOWLEDGE_DB_PATH", "home"])
def test_hom_r2_fsh_home_names_the_database_that_is_used(home_by, db_by, tmp_path, monkeypatch, capsys):
    checkout = tmp_path / "checkout"
    (checkout / "data").mkdir(parents=True)
    monkeypatch.setattr(config, "CHECKOUT", checkout)
    monkeypatch.delenv("FINSOCNET_ROOT")
    monkeypatch.setenv("HOME", str(tmp_path / "user"))
    monkeypatch.setenv("FINSOCNET_HOME", str(tmp_path / "app"))
    folder = {"FSH_HOME": tmp_path / "new", "FINSOCNET_ROOT": tmp_path / "root" / "data", "checkout": checkout / "data", "default": tmp_path / "user/.local/share/fsh"}[home_by]
    if home_by == "checkout":
        (folder / "knowledge.db").touch()
    elif home_by != "default":
        monkeypatch.setenv(home_by, str(folder if home_by == "FSH_HOME" else folder.parent))
    db, flag = tmp_path / "named" / "k.db", []
    if db_by == "--db":
        flag = ["--db", str(db)]
        monkeypatch.setenv("FSH_DB", str(tmp_path / "loses.db"))
    elif db_by != "home":
        monkeypatch.setenv(db_by, str(db))
        if db_by == "FSH_DB":
            monkeypatch.setenv("KNOWLEDGE_DB_PATH", str(tmp_path / "loses.db"))
    else:
        db = folder / "knowledge.db" if home_by != "default" else tmp_path / "user/.lazyquant/db/fsh.db"

    home.main(flag)
    said = json.loads(capsys.readouterr().out)["data"]
    kb_cli.main(["init", *flag])
    used = json.loads(capsys.readouterr().out)["data"]["db"]
    assert said["home"] == str(folder) and said["db"] == str(db) == used and db.stat().st_size > 0, "HOM-R2"
    assert (said["why"], said["db_why"]) != ("", "") and said["package"] == str(config.PACKAGE_ROOT)
    assert not (tmp_path / "loses.db").exists() and not (tmp_path / "app").exists()


@pytest.mark.parametrize("name", ["LOG_LEVEL", "RUN_ID", "UI", "UI_COLOR", "EMBED_PROVIDER", "EMBED_MODEL", "PROXY", "ALLOW_NPX", "REA_VERSION", "REA_TIMEOUT", "EXPORT_CHROME_FLAGS", "INSTALL_HOME"])
def test_old_settings_are_still_read_and_the_new_name_wins(name, monkeypatch):
    assert config.setting(name, "default") == "default"
    monkeypatch.setenv("FINSOCNET_" + name, "7")
    assert config.setting(name, "default") == "7"
    monkeypatch.setenv("FSH_" + name, "")
    assert config.setting(name, "default") == "7"
    monkeypatch.setenv("FSH_" + name, "8")
    assert config.setting(name, "default") == "8"


def test_no_module_reads_an_old_setting_past_config():
    code = {p: p.read_text(encoding="utf-8") for p in (config.PACKAGE_ROOT / "fsh").rglob("*.py")}
    assert [str(p) for p, t in code.items() if "FINSOCNET_" in t.replace("$FINSOCNET_HOME", "").replace("FINSOCNET_HOME = ", "") and p.name not in ("config.py", "home.py")] == []


def test_data_in_a_path_is_the_home_folder(tmp_path, monkeypatch):
    monkeypatch.delenv("FINSOCNET_ROOT")
    monkeypatch.setenv("FSH_HOME", str(tmp_path / "h"))
    assert config.resolve_path("data/media/a.png") == tmp_path / "h/media/a.png"
    assert config.stored_path(tmp_path / "h/media/a.png") == "data/media/a.png"  # what the database held before still leads to the file
    assert config.shown_path(tmp_path / "h/x.json") == str(tmp_path / "h/x.json") and config.shown_path(config.CHECKOUT / "data/x.json") == "data/x.json"
    assert config.resolve_path("evals") == config.CHECKOUT / "evals" and config.resolve_path("/a/b") == Path("/a/b")
    monkeypatch.setattr(config, "CHECKOUT", None)
    assert config.resolve_path("evals") == tmp_path / "h/evals"
