"""DB-1 to DB-5 and DB-7, the contract that dth, hph and fsh share: which database is used, whose file it is, and that no text shows a password.
`LOGIC_CASES` sets the number of drawn cases."""

from __future__ import annotations

import ast
import contextlib
import itertools
import json
import os
import re
import sqlite3
import stat
import string
import subprocess
import sys
from pathlib import Path
from urllib.parse import quote

import pytest
from hypothesis import HealthCheck, example, given, settings, strategies as st

from fsh.core import config, lite, server
from fsh.core.db import backup, backup_new, connect, default_backup_path
from fsh.core.output import CliError
from tests.conftest import clean_env, old_database
from tests.integration import terminal

CASES = int(os.getenv("LOGIC_CASES", "300"))
ROOT = Path(__file__).resolve().parents[2]
FSH = str(Path(sys.executable).parent / "fsh")


# --- DB-R1: the backend ---------------------------------------------------------------------------------

def test_db_r1_every_name_of_a_backend():
    for given_, want in {None: "sqlite", "": "sqlite", " ": "sqlite", "sqlite": "sqlite", "SQLite": "sqlite", "postgres": "postgres", "postgresql": "postgres", "pg": "postgres", " PG ": "postgres"}.items():
        assert config.backend({} if given_ is None else {"DATABASE_BACKEND": given_}) == want


@settings(max_examples=CASES, deadline=None)
@given(st.text(max_size=12))
@example("mysql")
@example("postgres\n")
def test_db_r1_anything_else_is_one_error_line(name):
    if name.strip().lower() in ("", "sqlite", "postgres", "postgresql", "pg"):
        return
    with pytest.raises(CliError) as e:
        config.backend({"DATABASE_BACKEND": name})
    assert e.value.code == "USAGE" and "DATABASE_BACKEND" in e.value.message and "sqlite and postgres" in e.value.message and len(e.value.message.splitlines()) == 1


@pytest.mark.parametrize("words", [["stats"], ["kb", "init"], ["home"], ["strategy", "x"], ["explore", "show"], []])
def test_db_r1_every_way_in_says_it(words, tmp_path):
    p = subprocess.run([FSH, *words], capture_output=True, text=True, cwd=tmp_path, env=clean_env(HOME=str(tmp_path), DATABASE_BACKEND="mysql"))
    said = json.loads(p.stdout)
    assert p.returncode == 2 and said["error"]["code"] == "USAGE" and "DATABASE_BACKEND is 'mysql'" in said["error"]["message"] and "Traceback" not in p.stderr
    assert list(tmp_path.iterdir()) == []


# --- DB-R3: the server ----------------------------------------------------------------------------------

def test_db_r3_the_values_and_what_they_are_when_nothing_is_said():
    s = server.settings({})
    assert str(s) == "postgresql://lazyquant@localhost:5432/lazyquant" and s.given == {"host": "localhost", "port": "5432", "user": "lazyquant", "dbname": "lazyquant"} and server.SCHEMA == "fsh"
    s = server.settings({"POSTGRES_HOST": "db.example", "POSTGRES_PORT": "6000", "POSTGRES_USER": "u", "POSTGRES_PASSWORD": "p w", "POSTGRES_DB": "d", "POSTGRES_SSLMODE": "require"})
    assert s.given == {"host": "db.example", "port": "6000", "user": "u", "password": "p w", "dbname": "d", "sslmode": "require"} and str(s) == "postgresql://u@db.example:6000/d"


def test_db_r3_the_address_goes_before_the_values():
    env = {"POSTGRES_HOST": "loses", "POSTGRES_USER": "loses", "POSTGRES_PASSWORD": "loses", "POSTGRES_DB": "loses"}
    s = server.settings({**env, "DATABASE_DSN": "postgresql://u:x@h:1/d?sslmode=require"})
    assert s.given == {"conninfo": "postgresql://u:x@h:1/d?sslmode=require"} and str(s) == "postgresql://u@h:1/d"
    assert server.settings({**env, "DATABASE_DSN": "postgres://h"}).given == {"conninfo": "postgres://h", "user": "lazyquant", "dbname": "lazyquant"}


def test_db_r3_a_sqlite_address_with_postgres_uses_the_values(monkeypatch):
    for k, v in {"DATABASE_BACKEND": "postgres", "DATABASE_DSN": "sqlite:////x/y.db", "POSTGRES_HOST": "h", "POSTGRES_USER": "u"}.items():
        monkeypatch.setenv(k, v)
    assert str(config.db_path()) == "postgresql://u@h:5432/lazyquant"
    assert config.left_aside(os.environ) == "DATABASE_DSN names a SQLite file and is not used: DATABASE_BACKEND is postgres"
    assert config.db_path("/a/b.db") == Path("/a/b.db"), "--db wins over everything"


@pytest.mark.parametrize("dsn", ["postgresql://u:pa#ss@h/d", "postgresql://u:p@ss@h@x/d", "postgresql:u:secret@h/d", "postgresql://u:secret@h:port/d", "postgresql://u:secret@h/a/b", "mysql://u:secret@h/d", "u:secret@h/d"])
def test_db_r3_r7_a_wrong_address_is_refused_and_never_repeated(dsn):
    with pytest.raises(CliError) as e:
        server.settings({"DATABASE_DSN": dsn})
    said = f"{e.value.message} {e.value.hint} {e.value!r}"
    assert e.value.code == "USAGE" and "DATABASE_DSN" in said and "secret" not in said and "pa#ss" not in said and "p@ss" not in said


@pytest.mark.parametrize("port", ["0", "65536", "x", "-1", "５４３２"])
def test_db_r3_a_port_is_a_number(port):
    with pytest.raises(CliError, match="POSTGRES_PORT"):
        server.settings({"POSTGRES_PORT": port})


def test_db_r3_a_file_on_the_command_line_only():
    with pytest.raises(CliError) as e:
        config.find_db("postgresql://u:secret@h/d", {}, None, Path("/u"))
    assert "secret" not in f"{e.value.message}{e.value.hint}"


# --- DB-R7: no text shows a password --------------------------------------------------------------------

passwords = st.text(st.sampled_from(string.ascii_letters + string.digits + " !\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~éß中"), min_size=5, max_size=24).filter(lambda p: p.strip())


@settings(max_examples=CASES, deadline=None, suppress_health_check=list(HealthCheck))
@given(password=passwords, by=st.sampled_from(["dsn", "option", "values"]))
@example(password="p%41ss", by="dsn")
@example(password="label", by="dsn")
@example(password="it's \\ok", by="values")
def test_db_r7_in_no_form_of_a_message(password, by):
    env = {"dsn": {"DATABASE_DSN": f"postgresql://u:{quote(password, safe='')}@h:1/d"}, "option": {"DATABASE_DSN": f"postgresql://h/d?user=u&password={quote(password, safe='')}"},
           "values": {"POSTGRES_PASSWORD": password, "POSTGRES_USER": "u"}}[by]
    s = server.settings(env)
    quoted = quote(password, safe="")
    in_conninfo = password.replace("\\", "\\\\").replace("'", "\\'")
    for text in (password, quoted, quote(password), repr(password), f"postgresql://u:{quoted}@h:1/d", f"password='{in_conninfo}' host=h", f"connection failed: {password}: {quoted}", json.dumps({"dsn": quoted})):
        clean = s.without_password(text)
        assert password not in clean and quoted not in clean, f"DB-R7: {by}"
    for shown in (str(s), repr(s), f"{s}", json.dumps({"db": s}, default=str), str([s]), repr({"a": s})):
        for fixed in ("postgresql://u@localhost:5432/lazyquant", "postgresql://u@h:1/d", "postgresql://u@h/d", "Server(label="):
            shown = shown.replace(fixed, "")  # a drawn password can be a word of these
        assert quoted not in shown and password not in shown, "DB-R7"


def test_db_r7_the_note_of_the_doctor_holds_no_part_of_the_address(tmp_path):
    env = clean_env(HOME=str(tmp_path), DATABASE_DSN="postgresql://some-user:some-word@some-host.example:6543/some-name")
    for words in (["kb", "init"], ["kb", "doctor"], ["home"], ["stats"]):
        p = subprocess.run([FSH, *words], capture_output=True, text=True, cwd=tmp_path, env=env)
        assert p.returncode == 0 and not [part for part in ("some-user", "some-word", "some-host", "6543", "some-name") if part in p.stdout + p.stderr], words
        if words[-1] in ("doctor", "home"):
            assert "DATABASE_DSN names a PostgreSQL server and is not used: DATABASE_BACKEND is sqlite" in p.stdout
    assert (tmp_path / ".lazyquant/db/fsh.db").is_file()


ADDRESS = "postgresql://some-user:PL@nt ed@127.0.0.1:1/d"  # as somebody types it who does not know that `@` and a space are written as %40 and %20


def at(folder: Path, *words: str, **env: str) -> subprocess.CompletedProcess[str]:
    """A command in an empty home, with these settings and with SQLite when none of them says something else."""
    folder.mkdir(exist_ok=True)
    return subprocess.run([FSH, *words], capture_output=True, text=True, cwd=folder, env=clean_env(HOME=str(folder), COLUMNS="500", **{"DATABASE_BACKEND": "sqlite", **env}))


def refused(p: subprocess.CompletedProcess[str], folder: Path) -> str:
    """The message of the one error line. The password is in no output and in no name on the disk: nothing was made."""
    assert p.returncode == 2 and not re.search("PL|nt ed|nt%20ed", p.stdout + p.stderr) and "Traceback" not in p.stderr, f"DB-R7: {p.args}: {p.stdout}{p.stderr}"
    assert list(folder.rglob("*")) == [], f"DB-R7: {p.args}"
    error = json.loads(p.stdout)["error"]
    assert error["code"] == "USAGE" and len(error["message"].splitlines()) == 1
    return error["message"]


@pytest.mark.parametrize("words", [["stats"], ["kb", "init"], ["home"], ["daemon", "status"], []])
def test_db_r7_an_address_as_the_backend(words, tmp_path):
    for given_ in (ADDRESS, ADDRESS.upper(), "mysql://u:PL@h/d"):
        assert "DATABASE_BACKEND is an address" in refused(at(tmp_path, *words, DATABASE_BACKEND=given_), tmp_path)
    assert "DATABASE_BACKEND is 'mysql', and" in refused(at(tmp_path, *words, DATABASE_BACKEND="mysql"), tmp_path)


@pytest.mark.parametrize("backend", ["sqlite", "postgres"])
@pytest.mark.parametrize("name", config.PATHS)
def test_db_r7_an_address_in_a_setting_that_takes_a_path(name, backend, tmp_path):
    for words in (["stats"], ["kb", "init"], ["kb", "doctor"], ["home"], ["home", "move", "--from", "a", "--to", "b"], ["explore", "show"], []):
        said = refused(at(tmp_path, *words, DATABASE_BACKEND=backend, **{name: ADDRESS}), tmp_path)
        assert said == f"{name} holds the address of a server, which belongs in DATABASE_DSN together with DATABASE_BACKEND=postgres"


@pytest.mark.parametrize("name", config.PARTS)
def test_db_r7_an_address_in_one_value_of_a_server(name, tmp_path):
    for words in (["stats"], ["kb", "init"], ["kb", "doctor"], ["home"], ["daemon", "status"], []):
        assert refused(at(tmp_path, *words, DATABASE_BACKEND="postgres", **{name: ADDRESS}), tmp_path).startswith(f"{name} holds the address of a server, which belongs in DATABASE_DSN")
    said = at(tmp_path, "home", **{name: ADDRESS})  # SQLite does not read it
    assert said.returncode == 0 and "PL" not in said.stdout


def test_db_r7_a_folder_of_the_old_setting_for_files_of_the_package(tmp_path):
    """Two commands that ask for no database."""
    for words in (["skills"], ["eval", "prepare", "search", "--out", "made/here"]):
        assert refused(at(tmp_path, *words, FINSOCNET_ROOT=ADDRESS), tmp_path).startswith("FINSOCNET_ROOT holds the address")


@pytest.mark.parametrize("name", [*config.PATHS, *config.PARTS])
def test_db_r7_the_option_still_wins_over_an_address_in_a_setting(name, tmp_path):
    home, file = tmp_path / "home", tmp_path / "good.db"
    for words in (["kb", "init", "--db", str(file)], ["kb", "doctor", f"--db={file}"], ["stats", "--db", str(file)], ["home", "--db", str(file)]):
        p = at(home, *words, DATABASE_BACKEND="postgres" if name in config.PARTS else "sqlite", **{name: ADDRESS})
        assert p.returncode == 0 and "PL" not in p.stdout + p.stderr, f"{words}: {p.stdout}{p.stderr}"
    assert file.is_file() and not [f for f in tmp_path.rglob("*") if "PL" in f.name or "postgres" in f.name]
    env = {name: ADDRESS}
    assert config.find_db(str(file), env, None, home) == (file, "--db") and env == {name: ADDRESS}


@pytest.mark.parametrize("value, address", [("postgresql://h", True), ("postgres://h", True), ("PostgreSQL://u:p@h", True), ("postgresql+psycopg://h", True), ("POSTGRESQL+x://h", True), (" postgres://h", True),
                                            ("postgresql:/h", False), ("postgresql", False), ("a/postgresql://h", False), ("./postgresql://h", False), ("mypostgresql://h", False), ("mysql://h", False), ("~/x", False), ("sqlite:///x", False)])
def test_db_r7_only_the_address_of_a_server_is_no_path(value, address):
    for name in config.PATHS:
        if address:
            with pytest.raises(CliError, match=name):
                config.find_db(None, {name: value}, None, Path("/u"))
        else:
            assert config.find_db(None, {name: value}, None, Path("/u")).path.name  # as before


TYPED = [["--db", ADDRESS, "stats"], ["kb", "init", ADDRESS], ["kb", "stats", "--dsn", ADDRESS], ["kb", "stats", f"--dsn={ADDRESS}"], ["dashboard", "--db", ADDRESS], ["daemon", ADDRESS], ["tui", "--db", ADDRESS], ["eval", ADDRESS],
         ["eval", "score", ADDRESS], ["eval", "run", ADDRESS], ["install", ADDRESS], ["skills", "--type", ADDRESS], [ADDRESS], ["kb", ADDRESS], ["kb", "card", "get", ADDRESS], ["card", "get", ADDRESS, "--ui"], ["stats", "--db", ADDRESS],
         ["home", "--db", ADDRESS], ["home", ADDRESS], ["site", ADDRESS], ["agent", ADDRESS], ["browser", ADDRESS], ["forget", "--db", ADDRESS], ["explore", ADDRESS], ["persons", ADDRESS], ["feedback", ADDRESS], ["read", ADDRESS],
         ["read", "page", ADDRESS], ["read", "page", "fetch", "https://example.org", "--limit", ADDRESS], ["search", "x", "--limit", ADDRESS], ["search", "x", "--since", ADDRESS], ["graph", ADDRESS], ["review", "list", "--type", ADDRESS],
         ["strategy", ADDRESS]]


@pytest.mark.parametrize("words", TYPED, ids=lambda words: " ".join(words).replace(ADDRESS, "ADDRESS"))
def test_db_r7_a_usage_error_repeats_no_password(words, tmp_path):
    says: list[tuple[int, str]] = [(0, "")]  # how many people have this name, and what the command says then
    if words[0] == "strategy":  # it looks into the store, and writes to stderr by itself
        assert at(tmp_path, "kb", "init").returncode == 0
        says = [(0, "No person matches"), (1, "no rulebook"), (2, "may be one of 2 people")]
    for people, said in says:
        if people:
            with contextlib.closing(sqlite3.connect(tmp_path / ".lazyquant/db/fsh.db", isolation_level=None)) as conn:
                conn.execute("INSERT INTO persons (id, canonical_name) VALUES (?, ?)", (f"p-{people} {ADDRESS}", ADDRESS))
        p = at(tmp_path, *words)
        if people:  # an agent sees no such name; the person in their terminal does (LCK-R1)
            assert p.returncode == 5 and "No person matches" in p.stderr and not re.search("PL|nt ed", p.stdout + p.stderr), f"DB-R7: {p.stdout}{p.stderr}"
            code, text = terminal.run(tmp_path, *words, FSH_HOME="", DATABASE_BACKEND="sqlite")
            p = subprocess.CompletedProcess(words, code, "", text)
        assert p.returncode in (2, 5), p.stdout + p.stderr
        assert (p.stdout or "error: " in p.stderr or said and said in p.stderr) and not re.search("PL|nt ed", p.stdout + p.stderr) and "Traceback" not in p.stderr, f"DB-R7: {p.stdout}{p.stderr}"


@settings(max_examples=CASES, deadline=None, suppress_health_check=list(HealthCheck))
@given(password=passwords, user=st.sampled_from(["u", "some user", "", "me@corp"]), scheme=st.sampled_from(["postgresql", "postgres", "PostgreSQL", "postgresql+psycopg"]), command=st.sampled_from(["card get {}", "init {}", "stats --dsn {}", "{}"]))
@example("p@ss w@rd", "u", "postgresql", "card get {}")
@example("a'b\"c\\d", "u", "postgresql", "card get {}")
def test_db_r7_a_usage_error_is_the_same_for_every_password(password, user, scheme, command):
    from fsh.run import Ctx, run
    if user == "me@corp":  # what stands before a space cannot be told from an address without a password there
        password = password.replace(" ", "_")
        if re.match(r"\d+/", password):
            return
    ctx = Ctx(db="/nowhere/x.db", home="/nowhere", cwd="/", provider="", model="", run_id=None, ui=False, width=0, now="2026-12-29T10:00:00Z", stdin=None)

    def said(word: str) -> str:
        reply = run([w.format(f"{scheme}://{user}:{word}@h.example:1/d") for w in command.split()], ctx)
        assert reply.code == 2
        return re.sub("[\"']", "", json.loads(reply.out)["error"]["message"])  # Python chooses its quotes by what stands between them
    assert said(password) == said("other") and "***@h.example:1/d" in said(password), "DB-R7"


def test_db_r7_an_answer_with_data_keeps_every_address():
    """Only errors are cleaned: what somebody has published stays as it is (FPG-1, FPG-5)."""
    from fsh.core.output import Look, Result, success
    link = "postgresql://u:word@h/d and password=word"
    assert link in success("kb.x", Result({"link": link}, [link]), Look(), 0)


def test_db_r7_every_kind_of_error_and_its_traceback():
    from fsh.core import output
    for code, look in itertools.product(output.EXIT_CODES, (output.Look(), output.Look("text"), output.Look(ui=True, width=200))):
        said = output.failure("kb.x", CliError(code, f"no {ADDRESS} here", f"not {ADDRESS}"), look, 0)
        assert not re.search("PL@|nt ed", said) and said.count("***@127.0.0.1") == 2, f"DB-R7: {code}"

    def broken() -> None:
        raise ValueError(ADDRESS)
    code, out, err = output.answer("kb.x", broken, output.Look(), 0)
    assert code == 1 and "ValueError" in out and "Traceback" in err and "***@127.0.0.1" in err and not re.search("PL|nt ed", out + err), "DB-R7"


@pytest.mark.parametrize("option", ["--from", "--to"])
def test_db_r7_a_move_to_or_from_an_address(option, tmp_path):
    other = {"--from": "--to", "--to": "--from"}[option]
    for words in ([option, ADDRESS], [f"{option}={ADDRESS}"], [option, ADDRESS, other, "x"]):
        assert refused(at(tmp_path, "home", "move", *words), tmp_path) == f"{option} holds the address of a server, which belongs in DATABASE_DSN together with DATABASE_BACKEND=postgres"


def test_db_r7_a_start_loads_nothing_for_it(tmp_path):
    assert at(tmp_path, "kb", "init").returncode == 0
    for words, more in ((["--help"], {"typing", "urllib.parse", "dataclasses"}), (["kb", "stats"], set())):
        code = f"import json, sys; sys.argv = ['fsh', *{words}]\nfrom fsh import cli\ntry:\n    cli.main()\nexcept SystemExit:\n    pass\nprint('\\n' + json.dumps(sorted(sys.modules)))"
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=clean_env(HOME=str(tmp_path), DATABASE_BACKEND="sqlite"))
        assert out.returncode == 0 and not {"fsh.core.server", *more} & set(json.loads(out.stdout.splitlines()[-1])), out.stderr


# --- DB-R4: which file ----------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def places(tmp_path_factory):
    """Every combination of the three files that can lie there already."""
    base, out = tmp_path_factory.mktemp("places"), {}
    for there in itertools.product((False, True), repeat=3):
        top = base / "".join("01"[x] for x in there)
        user, checkout = top / "user", top / "checkout"
        files = {"shared": user / ".lazyquant/db/fsh.db", "checkout": checkout / "data/knowledge.db", "older": user / ".local/share/fsh/knowledge.db"}
        for f, x in zip(files.values(), there):
            f.parent.mkdir(parents=True, exist_ok=True)
            if x:
                f.write_bytes(b"x")
        out[there] = (user, checkout, files)
    return out


def snapshot(top: Path) -> list[tuple[str, int, int]]:
    return sorted((str(p), p.lstat().st_mode, p.lstat().st_mtime_ns) for p in top.rglob("*"))


def test_db_r4_every_combination(places, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    n = 0
    for there, (user, checkout, files) in places.items():
        before = snapshot(user.parent)
        for flag, dsn, fsh_db, kdb, fsh_home, root, folder, installed in itertools.product(
                (None, "/f/f.db"), (None, "sqlite:////d/x%20y.db", "sqlite:///rel.db", "postgresql://u:p@h/d"), (None, "/e/one.db"), (None, "/e/two.db"), (None, "/new/home"), (None, "/root"),
                (None, "/shared", "~/mine", "rel"), (False, True)):
            env = {k: v for k, v in {"DATABASE_DSN": dsn, "FSH_DB": fsh_db, "KNOWLEDGE_DB_PATH": kdb, "FSH_HOME": fsh_home, "FINSOCNET_ROOT": root, "DATABASE_DIR": folder}.items() if v}
            old_place = files["older"] if installed or not there[1] else files["checkout"]
            order = [(flag, "/f/f.db"), (dsn == "sqlite:////d/x%20y.db", "/d/x y.db"), (dsn == "sqlite:///rel.db", tmp_path / "rel.db"),  # a sqlite address
                     (fsh_db, "/e/one.db"), (kdb, "/e/two.db"), (fsh_home, "/new/home/knowledge.db"), (root, "/root/data/knowledge.db"),  # the older variables
                     (folder == "/shared", "/shared/fsh.db"), (folder == "~/mine", user / "mine/fsh.db"), (folder == "rel", tmp_path / "rel/fsh.db"),  # DATABASE_DIR
                     (there[0], files["shared"]), (old_place.exists(), old_place), (True, files["shared"])]  # there; an older one there; a new one
            want = next(Path(p) for given_, p in order if given_)
            got = config.find_db(flag, env, None if installed else checkout, user)
            assert got.path == want and got.why, f"DB-R4: {there}, {env}, --db {flag}, installed {installed}: {got}"
            others = config.other_dbs(got.path, env, None if installed else checkout, user)
            assert got.path not in others and all(p.is_file() for p in others)
            if not flag and not env and there[0] and old_place.exists():
                assert old_place in others, "DB-R4: the doctor has to name it"
            n += 1
        assert snapshot(user.parent) == before, "DB-R4: looking made or changed something"
    assert n == 8 * 2 * 4 * 2 * 2 * 2 * 2 * 4 * 2


def test_db_r4_the_file_of_database_dir_is_named_when_an_older_setting_wins(tmp_path):
    there = tmp_path / "shared/fsh.db"
    there.parent.mkdir()
    there.write_bytes(b"x")
    env = {"DATABASE_DIR": str(there.parent), "FSH_DB": str(tmp_path / "own.db")}
    used = config.find_db(None, env, None, tmp_path).path
    assert used == tmp_path / "own.db" and config.other_dbs(used, env, None, tmp_path) == [there], "DB-R4: the doctor has to name it"
    del env["FSH_DB"]
    assert config.other_dbs(config.find_db(None, env, None, tmp_path).path, env, None, tmp_path) == [], "DB-R4: this one is used"


def test_db_r4_a_folder_or_a_broken_link_is_no_database(tmp_path):
    (tmp_path / ".lazyquant/db/fsh.db").mkdir(parents=True)
    old = tmp_path / ".local/share/fsh/knowledge.db"
    old.parent.mkdir(parents=True)
    old.write_bytes(b"x")
    assert config.find_db(None, {}, None, tmp_path).path == old


@pytest.mark.parametrize("dsn", ["sqlite://x.db", "sqlite:///", "sqlite:x.db", "sqlite:///:memory:", "sqlite:///x.db?mode=ro"])
def test_db_r4_a_sqlite_address_names_a_file(dsn):
    with pytest.raises(CliError, match="DATABASE_DSN has to name a file"):
        config.find_db(None, {"DATABASE_DSN": dsn}, None, Path("/u"))


def fsh(folder: Path, *words: str, **env: str) -> dict:
    p = subprocess.run([FSH, *words], capture_output=True, text=True, cwd=folder, env=clean_env(HOME=str(folder), **env))
    assert p.returncode == 0, p.stdout + p.stderr[-2000:]
    return json.loads(p.stdout)


def test_db_r4_r5_an_older_file_is_used_where_it_is_and_the_doctor_says_which(tmp_path):
    old, shared = old_database(tmp_path / ".local/share/fsh/knowledge.db"), tmp_path / ".lazyquant"
    assert fsh(tmp_path, "home")["data"]["db"] == str(old)
    assert fsh(tmp_path, "kb", "person", "list")["data"] and not shared.exists()
    fsh(tmp_path, "kb", "migrate")
    assert not shared.exists() and len(list((old.parent / "backups").iterdir())) > 0
    new = Path(fsh(tmp_path, "kb", "init", DATABASE_DIR=str(shared / "db"))["data"]["db"])
    assert new == shared / "db/fsh.db" and new.is_file()
    bytes_of_old = old.read_bytes()
    said = fsh(tmp_path, "kb", "doctor")
    assert f"{old} is there, too, and is not used: this is about {new}" in said["warnings"]
    assert fsh(tmp_path, "home")["data"]["not_used"] == [str(old)] and old.read_bytes() == bytes_of_old
    said = fsh(tmp_path, "kb", "doctor", FSH_HOME=str(old.parent))
    assert f"{new} is there, too, and is not used: this is about {old}" in said["warnings"]


# --- DB-R2: folder and file modes -----------------------------------------------------------------------

def mode(p: Path) -> int:
    return stat.S_IMODE(p.stat().st_mode)


@pytest.mark.parametrize("umask", [0o000, 0o022, 0o077])
def test_db_r2_a_new_file_and_folder_are_the_users_alone(umask, tmp_path):
    before = os.umask(umask)
    try:
        db = tmp_path / "x" / "y" / "fsh.db"
        conn = connect(db)
        conn.execute("CREATE TABLE contents (id)")
        beside = {p.name: mode(p) for p in db.parent.iterdir()}
        copies = [backup_new(conn, tmp_path / "copies" / "b.db"), backup(conn, default_backup_path(db))]
        conn.close()
    finally:
        os.umask(before)
    assert mode(tmp_path / "x") == mode(db.parent) == 0o700 and {"fsh.db", "fsh.db-wal", "fsh.db-shm"} <= beside.keys() and set(beside.values()) == {0o600}, "DB-R2"
    assert [mode(c) for c in copies] == [0o600] * 2 and mode(copies[0].parent) == mode(copies[1].parent) == 0o700, "DB-R2: a copy"
    assert copies[1].name.startswith("fsh-") and default_backup_path(tmp_path / "knowledge.db").name.startswith("knowledge-")


def test_db_r2_what_is_there_keeps_its_mode(tmp_path):
    tmp_path.chmod(0o755)
    db = old_database(tmp_path / "knowledge.db")
    db.chmod(0o644)
    connect(db).close()
    assert mode(db) == 0o644 and mode(tmp_path) == 0o755


# --- DB-R5: whose file it is ----------------------------------------------------------------------------

OTHERS = {
    "dth": "CREATE TABLE source (id); CREATE TABLE dataset (id TEXT); CREATE TABLE data_file (lake TEXT); CREATE TABLE collection_run (id TEXT)",
    "hph": "CREATE TABLE sessions (session_id TEXT, agents TEXT); CREATE TABLE hypotheses (id INTEGER, title TEXT, statement TEXT, null_hypothesis TEXT)",
    "another program": "CREATE TABLE notes (id INTEGER)",
}


@pytest.mark.parametrize("who", ["person", "agent"])
@pytest.mark.parametrize("journal", ["DELETE", "WAL", "open WAL"])
@pytest.mark.parametrize("tool", OTHERS)
def test_db_r5_a_file_of_another_tool_is_refused_and_unchanged(tool, journal, who, tmp_path):
    from fsh.core import outside
    db = tmp_path / "theirs.db"
    c = sqlite3.connect(db)
    c.execute(f"PRAGMA journal_mode = {journal.split()[-1]}")
    c.executescript(OTHERS[tool])
    if journal != "open WAL":
        c.close()
    files = lambda: {p.name: p.read_bytes() for p in tmp_path.iterdir() if not p.name.endswith("-shm")}
    before = files()
    for open_it in (lambda: outside.opened(db, who), lambda: outside.opened_to_read(db, who), lambda: outside.opened_to_ask(db, who), lambda: connect(db)):
        with pytest.raises(CliError) as e:
            open_it()
        assert e.value.code == "CONFLICT" and f"the tables of {tool}, not those of fsh" in e.value.message
    assert files() == before, "DB-R5: the refused file changed"
    c.close()


@pytest.mark.parametrize("table", ["collection_run", "dataset_source"])
def test_db_r5_one_table_that_only_dth_has_is_enough(table, tmp_path):
    """Also beside a table with a name that fsh uses."""
    with contextlib.closing(sqlite3.connect(tmp_path / "theirs.db")) as c:
        c.executescript(f"CREATE TABLE contents (id TEXT); CREATE TABLE {table} (id TEXT)")
    with pytest.raises(CliError, match="the tables of dth, not those of fsh"):
        connect(tmp_path / "theirs.db")


def test_db_r5_an_empty_file_and_every_older_fsh_are_opened(tmp_path):
    (tmp_path / "empty.db").touch()
    connect(tmp_path / "empty.db").close()
    connect(old_database(tmp_path / "old.db")).close()
    half = sqlite3.connect(tmp_path / "half.db")
    half.execute("CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TIMESTAMP)")  # stopped before the first migration
    half.close()
    connect(tmp_path / "half.db").close()
    first = (config.migrations_dir() / "001_initial_schema.sql").read_text(encoding="utf-8")
    v1 = sqlite3.connect(tmp_path / "v1.db")
    v1.executescript(first)
    v1.close()
    connect(tmp_path / "v1.db").close()
    assert lite.whose({}) is None


# --- moving the home folder of somebody whose database is in the shared folder ---------------------------

def test_db_r4_a_move_brings_the_database_of_the_shared_folder_along(tmp_path):
    fsh(tmp_path, "kb", "init")
    (tmp_path / ".local/share/fsh/raw").mkdir(parents=True, exist_ok=True)
    (tmp_path / ".local/share/fsh/raw/x.json").write_text("{}")
    shared, new = tmp_path / ".lazyquant/db/fsh.db", tmp_path / "new"
    before = lite.contents_of(shared)
    said = fsh(tmp_path, "home", "move", "--to", str(new))["data"]
    assert said["moved"] and said["database"]["from"] == str(shared) and said["database"]["to"] == str(new / "knowledge.db") and said["database"]["used"].startswith(str(new / "knowledge.db"))
    assert lite.contents_of(new / "knowledge.db") == before == lite.contents_of(shared) and (new / "raw/x.json").read_text() == "{}"
    assert said["next"] == [f"set FSH_HOME={new} (in your shell profile); until then fsh uses the old folder"]
    assert fsh(tmp_path, "home")["data"]["db"] == str(shared) and fsh(tmp_path, "home", FSH_HOME=str(new))["data"]["db"] == str(new / "knowledge.db")
    assert fsh(tmp_path, "home", "move", "--to", str(new))["data"]["moved"] is False


def test_db_r3_a_move_with_a_server_copies_the_files_alone(tmp_path):
    (tmp_path / ".local/share/fsh/raw").mkdir(parents=True)
    (tmp_path / ".local/share/fsh/raw/x.json").write_text("{}")
    said = fsh(tmp_path, "home", "move", "--to", str(tmp_path / "new"), DATABASE_BACKEND="postgres", POSTGRES_PASSWORD="a-planted-word")["data"]
    assert said["moved"] and said["database"]["used"].startswith("postgresql://lazyquant@localhost:5432/lazyquant, as before") and (tmp_path / "new/raw/x.json").is_file()
    assert not list(tmp_path.rglob("*.db")) and "a-planted-word" not in json.dumps(said)


# --- DB-6: one interface ------------------------------------------------------------------------------------------

KNOWS = {  # who may name what only one of the two databases has
    "fsh/core/db.py": "the interface; it chooses", "fsh/core/lite.py": "SQLite", "fsh/core/pg.py": "PostgreSQL", "fsh/core/wording.py": "PostgreSQL's words", "fsh/core/words.py": "the word index of PostgreSQL",
    "fsh/core/home.py": "`fsh home move` copies files, and those of SQLite are among them",
    "fsh/core/budgets.py": "a small file of its own, SQLite whatever the store is", "fsh/core/sites.py": "the same", "fsh/core/sources.py": "the same", "fsh/browser/steps.py": "the same",
}


def test_db_r6_no_other_module_knows_which_database_it_talks_to():
    found = {}
    for path in sorted((ROOT / "fsh").rglob("*.py")):
        tree, name = ast.parse(path.read_text(encoding="utf-8")), str(path.relative_to(ROOT))
        used = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names} | {n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        used |= {f"{n.module}.{a.name}" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) for a in n.names}
        only = {u for u in used if u.split(".")[0] in ("sqlite3", "psycopg", "sqlalchemy") or u in ("fsh.core.lite", "fsh.core.pg", "fsh.core.words", "fsh.core.wording")}
        only |= {w for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str) for w in re.findall(r"sqlite_master|\bPRAGMA [a-z]|\bVACUUM\b|\bpg_[a-z]+|\binformation_schema\b", n.value)}
        if only and name not in KNOWS:
            found[name] = only
    assert found == {}


def test_db_r6_no_command_on_sqlite_loads_the_server_part(tmp_path):
    """Each group of commands, and a write and a search from end to end."""
    code = """import json, sys
from importlib import import_module
from fsh import cli, commands
for m, _ in commands.TABLE.values(): import_module('fsh.commands.' + m)
for words in (['kb', 'init'], ['kb', 'run', 'start', '--skill', 'x', '--goal', 'y'], ['search', 'stocks'], ['kb', 'doctor'], ['kb', 'query', '--sql', 'SELECT 1'], ['home']):
    sys.argv = ['fsh', *words]
    try:
        cli.main()
    except SystemExit as e:
        assert not e.code, words
print(json.dumps(sorted(sys.modules)))"""
    env = clean_env(HOME=str(tmp_path), FSH_NO_DAEMON="1", FSH_EMBED_PROVIDER="hashing")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env)
    assert out.returncode == 0, out.stderr
    loaded = set(json.loads(out.stdout.splitlines()[-1]))
    assert "fsh.core.lite" in loaded and not {m for m in loaded if m.split(".")[0] in ("sqlalchemy", "psycopg") or m in ("fsh.core.pg", "fsh.core.words", "fsh.core.wording")}


def test_db_r6_asking_whose_file_it_is_loads_no_client_for_the_web(tmp_path):
    """Every command asks it (DB-5). `Path.as_uri` of Python 3.14 loads `urllib.request` for it, which takes longer than the rest of the command."""
    file = tmp_path / "a?b #1%41.db"
    with sqlite3.connect(file) as conn:
        conn.execute("CREATE TABLE persons (id TEXT)")
    conn.close()
    code = "import sys; from pathlib import Path; from fsh.core import lite; assert lite._tables(Path(sys.argv[1])) == {'persons': set()}; print({'urllib.request', 'http.client'} & sys.modules.keys())"
    out = subprocess.run([sys.executable, "-c", code, file], capture_output=True, text=True, env=clean_env(HOME=str(tmp_path)))
    assert (out.returncode, out.stdout.strip()) == (0, "set()"), out.stderr
