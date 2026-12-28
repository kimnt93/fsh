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
            code, out = run([str(BIN / name), *(case["argv"] if case["argv"] != ["stats"] else [])], cwd, FSH_HOME=str(cwd / "home"))
            answers.append((code, plain(out, cwd / "home")))
        return case, answers

    with ThreadPoolExecutor(4) as pool:
        for case, (new, old) in pool.map(ask, RECORDED):
            assert new == old, case["argv"]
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
            assert new[0] == case["code"], case["argv"]
            if case["argv"] == ["kb", "doctor"]:  # counts the pages of this file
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
    code, out = run([str(installed / "fsh"), "kb", "init"], empty)
    r = json.loads(out)
    home = empty / ".local/share/fsh"
    assert code == 0 and r["data"]["db"] == str(home / "knowledge.db") and (home / "knowledge.db").is_file()
    versions = {int(p.name[:3]) for p in (ROOT / "migrations").iterdir() if p.name[:3].isdigit()}
    assert {int(a[:3]) for a in r["data"]["applied"]} == versions and r["data"]["vocabulary_seeded"] > 100
    assert {p.name for p in empty.iterdir()} == {".local"}  # nothing is written into the folder it was started in

    code, out = run([str(installed / "finsocnet"), "home"], empty)
    said = json.loads(out)["data"]
    assert said["home"] == str(home) and said["db_exists"] and Path(said["package"]).is_relative_to(installed.parent)
    code, out = run([str(installed / "fsh"), "skills"], empty)
    assert code == 0 and "knowledge-db" in out
    code, out = run([str(installed / "fsh"), "kb", "doctor"], empty)
    assert code == 0 and json.loads(out)["data"]["integrity"] == "ok"


@one_worker
def test_installed_wheel_holds_every_migration_setting_command_and_skill(installed):
    bundle = next((installed.parent / "lib").glob("python*/site-packages/fsh/_bundle"))
    for part in ("migrations", "config", "commands", ".agents/skills"):
        tracked = subprocess.run(["git", "ls-files", part], cwd=ROOT, capture_output=True, text=True, check=True).stdout.splitlines()
        assert tracked and [f for f in tracked if (bundle / f).read_bytes() != (ROOT / f).read_bytes()] == []


@one_worker
def test_installed_wheel_holds_its_licence_and_names_it(installed):
    about = next((installed.parent / "lib").glob("python*/site-packages/fsh-*.dist-info"))
    assert "License-Expression: MIT" in (about / "METADATA").read_text(encoding="utf-8").splitlines()
    assert (about / "licenses/LICENSE").read_bytes() == (ROOT / "LICENSE").read_bytes()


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
            code, out = run([str(installed / "fsh"), "read", "page", "fetch", address], tmp_path, FINSOCNET_ROOT=str(tmp_path), FSH_TEST="1", **settings)
            assert (code, json.loads(out)["error"]["code"]) == (2, "URL_REFUSED"), address
        code, out = run([str(installed / "fsh"), "site", "on", "x"], tmp_path, FINSOCNET_ROOT=str(tmp_path))
        assert code == 2 and "in a terminal" in out
        code, out = run([str(installed / "fsh"), "site", "list"], tmp_path)
        assert code == 0 and {s["state"] for s in json.loads(out)["data"]["sites"]} == {"off"} and len(json.loads(out)["data"]["sites"]) == 18
        with pytest.raises(TimeoutError):
            door.accept()


@one_worker
def test_installed_wheel_registers_commands_that_need_no_checkout(installed, tmp_path):
    code, _ = run([str(installed / "fsh"), "install", "claude"], tmp_path)
    text = "".join(p.read_text() for p in (tmp_path / ".claude/commands").rglob("*.md"))
    assert code == 0 and "`fsh kb stats`" in text and "uv run --project" not in text and "$FINSOCNET_HOME" not in text
    script = re.search(r"`(\S+python\S*) (\S+skill_installer\.py) list`", text)
    assert script and Path(script[2]).is_file()
    code, out = run([script[1], script[2], "--help"], tmp_path)
    assert code == 0 and "skill_installer.py" in out


@one_worker
def test_installed_wheel_uses_the_data_of_an_old_checkout(installed, tmp_path):
    """`FINSOCNET_ROOT` names the old folder; its own, older migrations are not used."""
    old = tmp_path / "old-checkout"
    old_database(old / "data/knowledge.db")
    (old / "migrations").mkdir()
    code, out = run([str(installed / "fsh"), "kb", "init"], tmp_path, FINSOCNET_ROOT=str(old))
    assert code == 0 and json.loads(out)["data"]["db"] == str(old / "data/knowledge.db")
    code, out = run([str(installed / "fsh"), "kb", "card", "get", "1"], tmp_path, FINSOCNET_ROOT=str(old))
    assert code == 0 and "breakout" in out


def test_an_installed_slash_command_of_the_old_version_still_works(tmp_path):
    """The old installer wrote `uv run --project <checkout> finsocnet …`, and FINSOCNET_HOME names the checkout, never the data."""
    assert (BIN / "finsocnet").is_file()  # else uv would look for one on the PATH
    code, out = run(["uv", "run", "--no-sync", "--project", str(ROOT), "finsocnet", "home"], tmp_path, FINSOCNET_HOME=str(ROOT), VIRTUAL_ENV="")
    said = json.loads(out)["data"]
    assert code == 0 and said["home"] in (str(ROOT / "data"), str(tmp_path / ".local/share/fsh")) and said["package"] == str(ROOT)
