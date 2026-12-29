"""`fsh home move` on the real code: HOM-R3 every row arrives, HOM-R4 no old file changes, HOM-R5 a broken move never looks complete and the
next call finishes it, HOM-R6 nothing is overwritten, HOM-R7 a login is not copied. `LOGIC_CASES` sets the number of drawn cases."""

from __future__ import annotations

import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
from hypothesis import HealthCheck, Phase, example, given, settings, strategies as st

from fsh.core import config, home, lite
from fsh.core.output import CliError
from tests.conftest import clean_env, old_database

CASES = int(os.getenv("LOGIC_CASES", "60"))
BIN = Path(sys.executable).parent


def snapshot(folder: Path) -> dict[str, object]:
    """Every file, link and folder with its bytes and mode. Without `-shm`: SQLite's memory between processes, no data."""
    out: dict[str, object] = {}
    for p in sorted(folder.rglob("*")):
        rel = str(p.relative_to(folder))
        if p.is_symlink():
            out[rel] = ("link", os.readlink(p))
        elif p.is_file() and not rel.endswith("-shm"):
            out[rel] = (p.read_bytes(), p.stat().st_mode, p.stat().st_mtime_ns)
        elif p.is_dir():
            out[rel] = ("dir", p.stat().st_mode)
    return out


def tables(db: Path) -> dict[str, list]:
    """All rows of all tables, read with plain SQL, not with the code under test."""
    with tempfile.TemporaryDirectory() as tmp:
        for end in ("", "-wal"):
            if db.with_name(db.name + end).exists():
                shutil.copy(db.with_name(db.name + end), Path(tmp) / ("k.db" + end))
        c = sqlite3.connect(Path(tmp) / "k.db")
        c.text_factory = bytes
        names = [r[0].decode() for r in c.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND sql NOT LIKE 'CREATE VIRTUAL%'")]
        rows = {n: sorted(map(repr, c.execute(f'SELECT * FROM "{n}"'))) for n in names}
        c.close()
        return rows


def rows_of(db: Path) -> int:
    return sum(map(len, tables(db).values()))


def old_home(base: Path) -> Path:
    """A home folder as the old code left it: database with an open WAL, pictures, a second database, links, a login."""
    old = base / "old"
    db = old_database(old / "knowledge.db")
    script = f"import sqlite3,os; c=sqlite3.connect({str(db)!r}, isolation_level=None); c.execute(\"INSERT INTO persons (id, canonical_name) VALUES ('in-the-wal', 'Only in the WAL')\"); os._exit(0)"
    subprocess.run([sys.executable, "-c", script], check=True)  # ended without closing: the row is in the WAL only
    assert (old / "knowledge.db-wal").stat().st_size > 0
    for rel, data in {"media/persons/p/a.png": b"\x89PNG" + bytes(300), "backups/knowledge-1.db": (old / "knowledge.db").read_bytes(), "raw/x.json": b"{}", "sessions/cookies.txt": b"a login",
                      "browser-profile/Default/Cookies": b"a login", "old/browser-profile/Cookies": b"a login", "notes-wal": b"no database beside it"}.items():
        (old / rel).parent.mkdir(parents=True, exist_ok=True)
        (old / rel).write_bytes(data)
    (old / "empty").mkdir()
    (old / "raw").chmod(0o750)
    (old / "raw/x.json").chmod(0o600)
    (old / "media/link.png").symlink_to("persons/p/a.png")
    (old / "outside").symlink_to("../elsewhere")
    return old


@pytest.fixture
def old(tmp_path) -> Path:
    return old_home(tmp_path)


def check_complete(old: Path, new: Path, stopped: bool = False) -> None:
    assert tables(new / "knowledge.db") == tables(old / "knowledge.db"), "HOM-R3: rows differ"
    want = {k: v for k, v in snapshot(old).items() if not k.startswith(("knowledge.db", "sessions", "browser-profile", "old/browser-profile", "outside"))}
    got = snapshot(new)
    if stopped:  # a folder made just before the stop can stay private
        want = {k: got.get(k) if got.get(k) == ("dir", 0o40700) else v for k, v in want.items()}
    assert {k: got.get(k) for k in want} == want
    assert not [k for k in got if "browser-profile" in k or k.startswith(("sessions", home.STAGING))], "HOM-R7: a login was copied, or work files are left"


def test_hom_r3_r4_r7_everything_arrives_and_the_old_folder_stays(old, tmp_path):
    before, new = snapshot(old), tmp_path / "deep" / "new"
    r = home.move(str(old), str(new))
    assert r["moved"] and r["rows"] == rows_of(old / "knowledge.db") and r["tables"] == len(tables(old / "knowledge.db"))
    check_complete(old, new)
    assert snapshot(old) == before, "HOM-R4"
    assert b"in-the-wal" in b"".join(repr(r).encode() for r in tables(new / "knowledge.db")["persons"]), "HOM-R3: the row in the WAL"
    assert {Path(x["path"]).relative_to(old).as_posix() for x in r["left_behind"]} == {"browser-profile", "sessions", "old/browser-profile"} and all(x["why"] for x in r["left_behind"])
    assert tables(Path(r["backup"])) == tables(old / "knowledge.db") and Path(r["backup"]).parent == new / "backups"
    assert os.readlink(new / "outside") == str(tmp_path / "elsewhere") and (new / "media/link.png").read_bytes()[:4] == b"\x89PNG"


value = st.one_of(st.none(), st.integers(-(2**63), 2**63 - 1), st.floats(allow_nan=False), st.text(max_size=20), st.binary(max_size=40))
row = st.tuples(value, value)


@settings(max_examples=CASES, deadline=None, phases=(Phase.explicit, Phase.reuse, Phase.generate, Phase.shrink), suppress_health_check=list(HealthCheck))
@given(tables_=st.lists(st.tuples(st.booleans(), st.lists(row, max_size=8), st.lists(row, max_size=8)), min_size=1, max_size=4), wal=st.booleans(), open_=st.booleans(), profile=st.sampled_from(["browser-profile", "a/browser-profile", "mine"]))
@example(tables_=[(False, [], [(1, "only in the WAL")])], wal=True, open_=True, profile="browser-profile")
@example(tables_=[(True, [(None, b"\x00")], [])], wal=False, open_=False, profile="mine")
def test_hom_r3_r4_r6_r7_drawn_databases(tables_, wal, open_, profile):
    with tempfile.TemporaryDirectory() as tmp:
        old, new = Path(tmp) / "old", Path(tmp) / "new"
        (old / profile / "Default").mkdir(parents=True)
        (old / profile / "Default" / "Cookies").write_bytes(b"a login")
        w = sqlite3.connect(old / "knowledge.db", isolation_level=None)
        w.execute(f"PRAGMA journal_mode = {'WAL' if wal else 'DELETE'}")
        w.execute("PRAGMA wal_autocheckpoint = 0")
        n = 0
        for i, (without_rowid, early, late) in enumerate(tables_):
            w.execute(f'CREATE TABLE "t {i}" (k INTEGER PRIMARY KEY, a, b)' + (" WITHOUT ROWID" if without_rowid else ""))
            w.executemany(f'INSERT INTO "t {i}" (k, a, b) VALUES (?, ?, ?)', [(k, *r) for k, r in enumerate(early)])
            w.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            w.executemany(f'INSERT INTO "t {i}" (k, a, b) VALUES (?, ?, ?)', [(k + 100, *r) for k, r in enumerate(late)])
            n += len(early) + len(late)
        if not open_:
            w.close()
        os.environ["BROWSER_PROFILE_DIR"] = str(old / profile)
        try:
            before = snapshot(old)
            r = home.move(str(old), str(new))
            assert r["rows"] == n, f"HOM-R3: {n} rows, {r['rows']} counted"
            assert tables(new / "knowledge.db") == tables(old / "knowledge.db"), "HOM-R3"
            assert snapshot(old) == before, "HOM-R4"
            assert not list(new.rglob("Cookies")) and str(old / profile) in [x["path"] for x in r["left_behind"]], "HOM-R7"
            first = snapshot(new)
            assert home.move(str(old), str(new))["moved"] is False and snapshot(new) == first, "HOM-R6: the second move"
        finally:
            del os.environ["BROWSER_PROFILE_DIR"]
            w.close()


@pytest.mark.parametrize("mode", ["kill", "fail"])
def test_hom_r4_r5_a_move_broken_at_every_moment(mode, old, tmp_path):
    before = snapshot(old)
    p = subprocess.run([sys.executable, str(Path(__file__).with_name("home_crash.py")), mode, str(old), str(tmp_path)], capture_output=True, text=True, env=clean_env())
    assert p.returncode == 0, p.stderr[-3000:]
    runs = [json.loads(line) for line in p.stdout.splitlines()]
    assert len(runs) > 60 and {"os.link", "shutil.copyfile", "sqlite3.connect", "os.mkdir", "os.symlink"} <= {r["event"] for r in runs}
    for r in runs:
        case = f"HOM-R5: {mode} at moment {r['n']} ({r['event']})"
        assert "knowledge.db" not in r["after"] or r["complete"], f"{case}: the target looks complete and is not"
        assert r["complete"] is not r["again"], f"{case}: the next call did not finish it"
        check_complete(old, Path(r["to"]), stopped=True)
        assert len(list(Path(r["to"]).glob("backups/*-pre-move-*"))) == 1, case
    assert snapshot(old) == before, "HOM-R4"


@pytest.mark.parametrize("change", ["database", "file", "folder", "link", "used"])
def test_hom_r6_a_different_target_is_not_overwritten(change, old, tmp_path):
    new = tmp_path / "new"
    if change == "used":  # moved before, and fsh wrote to it since
        home.move(str(old), str(new))
        c = sqlite3.connect(new / "knowledge.db")
        c.execute("UPDATE persons SET canonical_name = 'Changed since' WHERE id = 'in-the-wal'")  # the same number of rows
        c.commit()
        c.close()
    else:
        {"database": lambda: old_database(new / "knowledge.db"), "file": lambda: ((new / "raw").mkdir(parents=True), (new / "raw/x.json").write_text("mine")),
         "folder": lambda: (new / "media/persons/p/a.png").mkdir(parents=True), "link": lambda: ((new / "media").mkdir(parents=True), (new / "media/link.png").symlink_to("/dev/null"))}[change]()
    before, before_old = snapshot(new), snapshot(old)
    with pytest.raises(CliError) as e:
        home.move(str(old), str(new))
    assert e.value.code == "CONFLICT" and snapshot(new) == before and snapshot(old) == before_old, "HOM-R6"


def test_hom_r6_a_file_that_appears_during_the_move_is_not_overwritten(old, tmp_path, monkeypatch):
    new, real = tmp_path / "new", home._publish

    def publish(tmp: Path, dest: Path) -> None:
        if dest.name == "x.json":
            dest.write_text("mine")
        real(tmp, dest)

    monkeypatch.setattr(home, "_publish", publish)
    with pytest.raises(CliError):
        home.move(str(old), str(new))
    assert (new / "raw/x.json").read_text() == "mine" and not (new / "knowledge.db").exists()


def test_moving_on_in_the_same_second_keeps_the_backup_that_came_along(old, tmp_path, monkeypatch):
    class Clock(home.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 1, 2, 3, 4, 5, tzinfo=tz)

    monkeypatch.setattr(home, "datetime", Clock)
    first = home.move(str(old), str(tmp_path / "second"))
    again = home.move(str(tmp_path / "second"), str(tmp_path / "third"))
    assert again["moved"] and Path(again["backup"]).name == Path(first["backup"]).name
    assert tables(tmp_path / "third/knowledge.db") == tables(Path(again["backup"])) == tables(old / "knowledge.db")


def test_publish_without_hard_links_does_not_overwrite_either(tmp_path, monkeypatch):
    def no_links(*_a, **_k):
        raise PermissionError("not supported here")

    monkeypatch.setattr(os, "link", no_links)
    (tmp_path / "a").write_text("new")
    home._publish(tmp_path / "a", tmp_path / "b")
    (tmp_path / "a").write_text("newer")
    with pytest.raises(CliError):
        home._publish(tmp_path / "a", tmp_path / "b")
    assert (tmp_path / "b").read_text() == "new"


def test_a_write_during_the_copy_is_noticed(tmp_path, monkeypatch):
    db, real = old_database(tmp_path / "old/knowledge.db"), lite.contents

    def write_then_read(conn):
        c = sqlite3.connect(db)
        c.execute("INSERT INTO persons (id, canonical_name) VALUES ('late', 'Late')")
        c.commit()
        c.close()
        return real(conn)

    monkeypatch.setattr(lite, "contents", write_then_read)
    with pytest.raises(CliError) as e:
        home.move(str(tmp_path / "old"), str(tmp_path / "new"))
    assert e.value.code == "CONFLICT" and not (tmp_path / "new/knowledge.db").exists()


def test_sockets_and_the_leftovers_of_a_killed_move(old, tmp_path, monkeypatch):
    monkeypatch.chdir(old)  # a socket path must be short
    s = socket.socket(socket.AF_UNIX)
    s.bind("fsh.sock")
    new = tmp_path / "new"
    (new / ".move-999999999").mkdir(parents=True)
    (new / ".move-mine").mkdir()
    try:
        assert home.move(str(old), str(new))["moved"]
    finally:
        s.close()
    assert not (new / "fsh.sock").exists() and not (new / ".move-999999999").exists() and (new / ".move-mine").exists()


# --- through the command --------------------------------------------------------------------------------

def fsh(*args: str, cwd: Path, **settings: str) -> tuple[int, dict]:
    p = subprocess.run([str(BIN / "fsh"), *args], capture_output=True, text=True, cwd=cwd, env=clean_env(HOME=str(cwd), **settings))
    return p.returncode, json.loads(p.stdout)


def test_command_moves_into_the_default_folder_and_says_what_to_set(old, tmp_path):
    code, r = fsh("home", "move", "--from", str(old), cwd=tmp_path)
    new = tmp_path / ".local/share/fsh"
    assert code == 0 and r["data"]["to"] == str(new) and r["data"]["moved"], r
    check_complete(old, new)
    code, r = fsh("home", cwd=tmp_path)
    assert code == 0 and r["data"]["home"] == str(new) and r["data"]["db_exists"]
    code, r = fsh("kb", "person", "get", "in-the-wal", cwd=tmp_path)
    assert code == 0 and r["data"]["canonical_name"] == "Only in the WAL"


def test_command_moves_what_was_used_into_the_folder_that_fsh_home_names(old, tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    old.rename(root / "data")
    new = tmp_path / "new"
    env = {"FINSOCNET_ROOT": str(root), "FSH_HOME": str(new)}
    code, r = fsh("home", "move", cwd=tmp_path, **env)
    assert code == 0 and (r["data"]["from"], r["data"]["to"], r["data"]["moved"]) == (str(root / "data"), str(new), True) and "nothing" in r["data"]["next"][0]
    code, r = fsh("home", "move", cwd=tmp_path, **env)
    assert code == 0 and r["data"]["moved"] is False
    code, r = fsh("home", "move", "--to", str(tmp_path / "third"), cwd=tmp_path, KNOWLEDGE_DB_PATH=str(root / "data/knowledge.db"), **env)
    assert code == 0 and r["data"]["from"] == str(new) and f"FSH_HOME={tmp_path / 'third'}" in r["data"]["next"][0] and "KNOWLEDGE_DB_PATH" in r["data"]["next"][1]


def test_command_refuses_what_makes_no_sense(old, tmp_path):
    assert fsh("home", "move", "--from", str(tmp_path / "nothing"), cwd=tmp_path)[0] == 5
    assert fsh("home", "move", "--from", str(old), "--to", str(old / "inside"), cwd=tmp_path)[0] == 2
    assert fsh("home", "nosuch", cwd=tmp_path)[0] == 2
    code, r = fsh("home", "move", "--from", str(old), "--to", str(old), cwd=tmp_path)
    assert code == 0 and r["data"]["moved"] is False
    (old / "knowledge.db").write_bytes(b"not a database at all" * 100)
    (old / "knowledge.db-wal").unlink()
    code, r = fsh("home", "move", "--from", str(old), "--to", str(tmp_path / "new"), cwd=tmp_path)
    assert code == 1 and "unchanged" in r["error"]["hint"] and not (tmp_path / "new/knowledge.db").exists()
