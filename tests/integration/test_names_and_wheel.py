"""Both commands on a database of the old code, and the installed wheel in an empty folder, each in processes of its own."""

from __future__ import annotations

import argparse
import json
import re
import shutil
import socket
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Iterator

import pytest

from tests import as_person, stores
from tests.conftest import clean_env, old_database

ROOT = Path(__file__).resolve().parents[2]
BIN = Path(sys.executable).parent
one_worker = pytest.mark.xdist_group("wheel")  # so that `-n` builds and installs the wheel once
RECORDED = json.loads((ROOT / "tests/fixtures/old_home/answers.json").read_text(encoding="utf-8"))
NEW_NAMES = ((r"\bfinsocnet (?=kb|explore|session)", "fsh "), (r"FINSOCNET(?= KNOWLEDGE BASE)", "FSH"),
             (r"'person', (?='skill')", "'person', 'review', "),  # the group of FSH-08
             (r"'search', (?='seen')", "'search', 'graph', 'timeline', "))  # the commands of FSH-13

NEW_FIELDS = ((["kb", "person", "get"], '},"warnings":', ',"settled":[]},"warnings":'),  # the fields of FSH-17; this database has no questions yet
              (["kb", "person", "list"], ',"cards_count":1}', ',"cards_count":1,"questions":0}'))
NEED_013 = (["kb", "audit"], ["kb", "card", "get", "1", "--citations", "--links", "--history"], ["kb", "card", "list"],
            ["search", "sell a third", "--mode", "lexical"])  # they show the support, or only live quotes


def run(command: list[str], cwd: Path, **settings: str) -> tuple[int, str]:
    p = subprocess.run(command, capture_output=True, text=True, cwd=cwd, env=clean_env(HOME=str(cwd), **settings), timeout=120)
    return p.returncode, p.stdout


def of_the_wheel(command: list[str], cwd: Path, **settings: str) -> tuple[int, str]:
    """What the package puts where, which is the same with a server: so these run with the file."""
    return run(command, cwd, **{"DATABASE_BACKEND": "sqlite", **settings})


def plain(text: str, home: Path) -> str:
    """Without what differs from run to run: the time a command took and the folder it ran in."""
    return re.sub(r'"elapsed_ms":\d+', '"elapsed_ms":0', text).replace(str(home), "<home>")


def in_words_of_this_python(want: str) -> str:
    """The recorded answer to a wrong choice, as argparse of the Python that runs the test says it: 3.12.14 lists the choices without quotes."""
    told = re.search(r"argument (\w+): invalid choice: '([^']*)' \(choose from (.*?)\)\"", want)
    if not told:
        return want
    parser = argparse.ArgumentParser(exit_on_error=False)
    parser.add_argument(told[1], choices=re.findall(r"'([^']+)'", told[3]))
    try:
        parser.parse_args([told[2]])
    except argparse.ArgumentError as e:
        return want.replace(told[0], json.dumps(str(e))[1:])
    raise AssertionError(want)


def test_both_names_answer_as_the_old_code_did_on_its_database(tmp_path):
    """`fsh stats` is `fsh kb stats` now; its old text is what `fsh` alone prints. What needs the tables of migration 013 says that it is missing."""
    def ask(case: dict) -> tuple[dict, list[tuple[int, str]]]:
        answers = []
        for name in ("fsh", "finsocnet"):
            cwd = tmp_path / f"{RECORDED.index(case)}-{name}"
            old_database(cwd / "home/knowledge.db")
            code, out = run([sys.executable, "-c", as_person.AS, str(BIN / name), *(case["argv"] if case["argv"] != ["stats"] else [])], cwd, FSH_HOME=str(cwd / "home"))
            answers.append((code, plain(out, cwd / "home")))
        return case, answers

    with ThreadPoolExecutor(4) as pool:
        for case, (new, old) in pool.map(ask, RECORDED):
            assert new == old or stores.POSTGRES and case["argv"] == ["kb", "doctor"], case["argv"]  # there each of the two has a database with a name of its own
            if case["argv"] in NEED_013 and stores.POSTGRES:  # a server has these tables from its first migration on
                assert new[0] == 0 and json.loads(new[1])["ok"], case["argv"]
                continue
            if case["argv"] in NEED_013:
                error = json.loads(new[1])["error"]
                assert (new[0], error["code"]) == (8, "CONFLICT") and error["hint"].startswith("Run `fsh kb migrate`"), case["argv"]
                continue
            want = case["stdout"]
            for a, b in NEW_NAMES:
                want = re.sub(a, b, want)
            want = in_words_of_this_python(want)
            for argv, old_end, new_end in NEW_FIELDS:
                if case["argv"][:len(argv)] == argv and case["code"] == 0:
                    assert old_end in want, argv
                    want = want.replace(old_end, new_end)
            if stores.POSTGRES and case["argv"] == ["kb", "queue", "list"]:  # who works on what: a table of migration 010
                want = re.sub(r'("updated_at":"[^"]*")\}', r'\1,"lease":null,"lease_until":null}', want)
            assert new[0] == case["code"], case["argv"]
            if case["argv"] == ["kb", "doctor"]:  # counts the pages of this file, and says which database it is
                assert json.loads(new[1])["data"]["integrity"] == json.loads(want)["data"]["integrity"] == "ok"
            else:
                assert new[1] == want, case["argv"]


@pytest.mark.parametrize("argv", [["--help"], ["kb", "--help"], ["home"], ["nosuch"], ["home", "nosuch"]])
def test_both_names_are_the_same_program(argv, tmp_path):
    (new_code, new), (old_code, old) = (run([str(BIN / name), *argv], tmp_path) for name in ("fsh", "finsocnet"))
    assert new_code == old_code and plain(new, tmp_path) == plain(old, tmp_path)


@pytest.fixture(scope="module")
def installed(tmp_path_factory) -> Iterator[Path]:
    """The folder with the commands of a wheel that was built from this tree and installed into a new environment."""
    if not shutil.which("uv"):
        pytest.fail("this test needs uv, as every command of this project does")
    base = tmp_path_factory.mktemp("wheel")

    def uv(*args: str) -> str:
        p = subprocess.run(["uv", *args], capture_output=True, text=True, cwd=ROOT, env=clean_env())
        assert p.returncode == 0, p.stderr
        return p.stdout

    (base / "locked.txt").write_text(uv("export", "--frozen", "--no-dev", "--no-emit-project", "--no-hashes", "--quiet"))
    uv("build", "--wheel", "--out-dir", str(base))
    uv("venv", "--quiet", "--python", sys.executable, str(base / "env"))
    uv("pip", "install", "--quiet", "--python", str(base / "env"), "-r", str(base / "locked.txt"), str(next(base.glob("*.whl"))))
    yield base / "env" / "bin"
    shutil.rmtree(base)  # hundreds of MB, and pytest would keep the last three


@one_worker
def test_installed_wheel_starts_in_an_empty_folder(installed, tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    code, out = of_the_wheel([str(installed / "fsh"), "kb", "init"], empty)
    r = json.loads(out)
    home, db = empty / ".local/share/fsh", empty / ".lazyquant/db/fsh.db"
    assert code == 0 and r["data"]["db"] == str(db) and db.is_file()
    versions = {int(p.name[:3]) for p in (ROOT / "migrations").iterdir() if p.name[:3].isdigit()}
    assert {int(a[:3]) for a in r["data"]["applied"]} == versions and r["data"]["vocabulary_seeded"] > 100
    assert {p.name for p in empty.iterdir()} == {".lazyquant"}  # nothing is written into the folder it was started in

    code, out = of_the_wheel([str(installed / "finsocnet"), "home"], empty)
    said = json.loads(out)["data"]
    assert said["home"] == str(home) and said["db_exists"] and Path(said["package"]).is_relative_to(installed.parent)
    code, out = of_the_wheel([str(installed / "fsh"), "skill", "list"], empty)
    said = json.loads(out)["data"]["skills"]
    assert code == 0 and {s["name"] for s in said} == SIX and len([s for s in said if s.get("active")]) == 4
    code, out = of_the_wheel([str(installed / "fsh"), "kb", "doctor"], empty)
    assert code == 0 and json.loads(out)["data"]["integrity"] == "ok"


@one_worker
def test_installed_wheel_holds_every_migration_setting_command_and_skill(installed):
    bundle = next((installed.parent / "lib").glob("python*/site-packages/fsh/_bundle"))
    for part in ("migrations", "config", "commands", "skills"):
        tracked = subprocess.run(["git", "ls-files", part], cwd=ROOT, capture_output=True, text=True, check=True).stdout.splitlines()
        assert tracked and [f for f in tracked if (bundle / f).read_bytes() != (ROOT / f).read_bytes()] == []


@one_worker
def test_installed_wheel_holds_its_licence_and_names_it(installed):
    about = next((installed.parent / "lib").glob("python*/site-packages/fsh-*.dist-info"))
    assert "License-Expression: MIT" in (about / "METADATA").read_text(encoding="utf-8").splitlines()
    assert (about / "licenses/LICENSE").read_bytes() == (ROOT / "LICENSE").read_bytes()


@one_worker
def test_installed_wheel_makes_a_store_on_a_server(installed, tmp_path):
    """The package brings the schema and the driver with it."""
    where = stores.on_a_server(ready=False)
    code, out = run([str(installed / "fsh"), "kb", "init"], tmp_path, DATABASE_BACKEND="postgres", DATABASE_DSN=dict(where.given)["conninfo"])
    r = json.loads(out)
    assert code == 0 and r["data"]["db"] == str(where) and r["data"]["applied"][0] == "019_start" and r["data"]["vocabulary_seeded"] > 100
    assert not [p for p in tmp_path.rglob("*") if p.suffix == ".db"]


@one_worker
def test_installed_wheel_opens_no_site_and_no_address_of_this_computer(installed, tmp_path):
    """The tests reach their local server by replacing functions of the client. Nothing that is installed can do that: no setting, no file."""
    with socket.create_server(("127.0.0.1", 0)) as door:
        door.settimeout(0.5)
        port = door.getsockname()[1]
        settings = {n: f"http://127.0.0.1:{port}" for n in ("http_proxy", "HTTPS_PROXY", "ALL_PROXY", "FSH_PROXY")}
        for folder in (tmp_path, tmp_path / ".local/share/fsh"):  # a list of one's own is not looked at
            (folder / "config").mkdir(parents=True)
            (folder / "migrations").mkdir()
            (folder / "config/sources.yaml").write_text('page: {class: open, hosts: ["*"], per: host, robots: true, fast: {min_gap_ms: 1, per_day: 9}}')
        for address in (f"http://127.0.0.1:{port}/", "http://127.0.0.1/", f"http://localhost:{port}/", "https://invented.localhost/", "https://x.com/"):
            code, out = of_the_wheel([str(installed / "fsh"), "read", "page", "fetch", address], tmp_path, FINSOCNET_ROOT=str(tmp_path), FSH_TEST="1", **settings)
            assert (code, json.loads(out)["error"]["code"]) == (2, "URL_REFUSED"), address
        code, out = of_the_wheel([str(installed / "fsh"), "site", "on", "x"], tmp_path, FINSOCNET_ROOT=str(tmp_path))
        assert code == 2 and "in a terminal" in out
        code, out = of_the_wheel([str(installed / "fsh"), "site", "list"], tmp_path)
        assert code == 0 and {s["state"] for s in json.loads(out)["data"]["sites"]} == {"off"} and len(json.loads(out)["data"]["sites"]) == 18
        with pytest.raises(TimeoutError):
            door.accept()


@one_worker
def test_installed_wheel_registers_commands_that_need_no_checkout(installed, tmp_path):
    code, _ = of_the_wheel([str(installed / "fsh"), "install", "claude"], tmp_path)
    text = "".join(p.read_text() for p in (tmp_path / ".claude/commands").rglob("*.md"))
    assert code == 0 and "`fsh stats`" in text and "uv run --project" not in text and "$FINSOCNET_HOME" not in text
    pages = re.findall(r"`(/\S+/SKILL\.md)`", text)
    assert len(pages) >= 8 and [p for p in pages if not Path(p).is_file()] == []


PLACES = {"claude": ".claude/skills", "hermes": ".hermes/skills/research", "codex": ".codex/skills", "openclaw": ".openclaw/skills", "shared": ".agents/skills"}
SIX = {"fsh", "fsh-read", "fsh-cards", "fsh-people", "fsh-answer", "fsh-improve"}


def the_six_stand(home: Path, but: str = "") -> None:
    """In the folder of each agent program a copy of each skill of this package, word for word, and nothing that leads into the package."""
    for folder in PLACES.values():
        assert {p.name for p in (home / folder).iterdir()} >= SIX, folder
        for name in SIX:
            there = {p.relative_to(home / folder / name).as_posix(): p.read_bytes() for p in (home / folder / name).rglob("*") if p.is_file() and p.name != ".fsh.json"}
            came = {p.relative_to(ROOT / "skills" / name).as_posix(): p.read_bytes() for p in (ROOT / "skills" / name).rglob("*") if p.is_file()}
            assert there.keys() == came.keys() and {f for f in came if there[f] != came[f]} == ({"SKILL.md"} if f"{folder}/{name}" == but else set()), f"{folder}/{name}"
    assert [p for folder in PLACES.values() for p in (home / folder).rglob("*") if p.is_symlink()] == []


def what_stands(home: Path) -> dict[str, tuple]:
    return {str(p.relative_to(home)): (p.lstat().st_mtime_ns, p.readlink() if p.is_symlink() else p.read_bytes()) for p in home.rglob("*") if (p.is_symlink() or p.is_file()) and ".local" not in p.parts}


@one_worker
def test_skl_5_installed_into_an_empty_home_the_six_skills_stand_there(installed, tmp_path):
    code, _ = of_the_wheel([str(installed / "fsh"), "install", "all"], tmp_path)
    assert code == 0
    the_six_stand(tmp_path)
    before = what_stands(tmp_path)
    assert of_the_wheel([str(installed / "fsh"), "install", "all"], tmp_path)[0] == 0 and what_stands(tmp_path) == before
    assert of_the_wheel([str(installed / "fsh"), "install", "all", "--uninstall"], tmp_path)[0] == 0 and set(what_stands(tmp_path)) == {".config/finsocnet/installed.json"}


OF_BEFORE = ("finsocnet", "knowledge-db", "translator", "youtube-extractor")  # four of the fifty


@one_worker
@pytest.mark.parametrize("old_place", ["the same package", "a checkout that is gone"])
@pytest.mark.parametrize("folder_of_before", [".agents/skills", "skills"])
def test_skl_7_installed_over_an_older_fsh_the_six_stand_there_and_the_user_loses_nothing(installed, tmp_path, old_place, folder_of_before):
    """The older one had made a link to each of fifty skills. What it leaves of the user: their own skills, and a copy that they have changed."""
    root = next((installed.parent / "lib").glob("python*/site-packages/fsh/_bundle")).resolve() if old_place == "the same package" else tmp_path / "gone/fsh"
    made = {}
    for harness, folder in PLACES.items():
        (tmp_path / folder).mkdir(parents=True)
        made[harness] = {"files": [], "repo": str(root)}
        for name in OF_BEFORE:
            (tmp_path / folder / name).symlink_to(root / folder_of_before / name)
            made[harness]["files"].append(str(tmp_path / folder / name))
    (tmp_path / ".config/finsocnet").mkdir(parents=True)
    (tmp_path / ".config/finsocnet/installed.json").write_text(json.dumps(made))
    (tmp_path / "dotfiles/mine").mkdir(parents=True)
    (tmp_path / ".claude/skills/mine").symlink_to(tmp_path / "dotfiles/mine")  # leads nowhere of fsh
    (tmp_path / ".codex/skills/notes").mkdir()
    (tmp_path / ".codex/skills/notes/SKILL.md").write_text("mine")
    code, out = of_the_wheel([str(installed / "fsh"), "install", "all"], tmp_path)
    assert code == 0 and out.count("4 link(s) of an older fsh are removed") == len(PLACES)
    assert (tmp_path / ".claude/skills/mine").readlink() == tmp_path / "dotfiles/mine" and (tmp_path / ".codex/skills/notes/SKILL.md").read_text() == "mine"
    assert [n for folder in PLACES.values() for n in OF_BEFORE if (tmp_path / folder / n).is_symlink()] == []
    (tmp_path / ".claude/skills/mine").unlink()
    the_six_stand(tmp_path)
    changed = tmp_path / ".openclaw/skills/fsh-read/SKILL.md"
    changed.write_text("mine")
    command, extension = tmp_path / ".claude/commands/finsocnet/search.md", tmp_path / ".omp/agent/extensions/finsocnet.ts"
    of_fsh = command.read_text(), extension.read_text()
    command.write_text(of_fsh[0] + "MY OWN LINE\n")
    extension.write_text("// mine")
    code, out = of_the_wheel([str(installed / "fsh"), "install", "all"], tmp_path)
    assert code == 0 and changed.read_text() == "mine" and "`fsh install openclaw --replace fsh-read`" in out
    assert command.read_text() == of_fsh[0] + "MY OWN LINE\n" and "`fsh install claude --replace finsocnet:search`" in out and extension.read_text() == "// mine" and "`fsh install omp --replace finsocnet`" in out
    for harness, name in (("claude", "finsocnet:search"), ("omp", "finsocnet")):
        assert of_the_wheel([str(installed / "fsh"), "install", harness, "--replace", name], tmp_path)[0] == 0
    assert (command.read_text(), extension.read_text()) == of_fsh
    the_six_stand(tmp_path, but=".openclaw/skills/fsh-read")
    assert of_the_wheel([str(installed / "fsh"), "install", "openclaw", "--replace", "fsh-read"], tmp_path)[0] == 0
    the_six_stand(tmp_path)
    assert [p.read_text() for p in (tmp_path / ".config/finsocnet/replaced").rglob("SKILL.md")] == ["mine"] and len([p for p in (tmp_path / ".config/finsocnet/replaced").rglob("*") if p.is_file()]) == 3
    assert of_the_wheel([str(installed / "fsh"), "install", "all", "--uninstall"], tmp_path)[0] == 0
    assert {p for p in what_stands(tmp_path) if "/replaced/" not in p} == {".config/finsocnet/installed.json", ".codex/skills/notes/SKILL.md"}


@one_worker
def test_skl_3_the_package_holds_no_skill_for_developing_fsh(installed):
    bundle = next((installed.parent / "lib").glob("python*/site-packages/fsh/_bundle"))
    developing = {p.parent.name for p in (ROOT / ".agents/skills").glob("*/SKILL.md")}
    assert developing and [p for p in installed.parent.rglob("*") if p.name in developing or p.name == ".agents"] == []
    assert {p.name for p in (bundle / "skills").iterdir()} == {p.name for p in (ROOT / "skills").iterdir()}


@one_worker
def test_installed_wheel_uses_the_data_of_an_old_checkout(installed, tmp_path):
    """`FINSOCNET_ROOT` names the old folder; its own, older migrations are not used."""
    old = tmp_path / "old-checkout"
    old_database(old / "data/knowledge.db", server=False)
    (old / "migrations").mkdir()
    code, out = of_the_wheel([str(installed / "fsh"), "kb", "init"], tmp_path, FINSOCNET_ROOT=str(old))
    assert code == 0 and json.loads(out)["data"]["db"] == str(old / "data/knowledge.db")
    code, out = of_the_wheel([str(installed / "fsh"), "kb", "card", "get", "1"], tmp_path, FINSOCNET_ROOT=str(old))
    assert code == 0 and "breakout" in out


def test_an_installed_slash_command_of_the_old_version_still_works(tmp_path):
    """The old installer wrote `uv run --project <checkout> finsocnet …`, and FINSOCNET_HOME names the checkout, never the data."""
    assert (BIN / "finsocnet").is_file()  # else uv would look for one on the PATH
    code, out = run(["uv", "run", "--no-sync", "--project", str(ROOT), "finsocnet", "home"], tmp_path, FINSOCNET_HOME=str(ROOT), VIRTUAL_ENV="")
    said = json.loads(out)["data"]
    assert code == 0 and said["home"] in (str(ROOT / "data"), str(tmp_path / ".local/share/fsh")) and said["package"] == str(ROOT)
