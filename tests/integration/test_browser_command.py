"""`fsh browser install|doctor`, and who may start the browser at all (DMN-R5). Nothing is loaded here: the build is replaced by an empty one."""

from __future__ import annotations

import ast
import json
import re
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

from fsh.browser import firefox
from fsh.commands import browser as command
from fsh.core.output import EXIT_CODES, CliError
from tests.conftest import clean_env
from tests.integration import kb_cases as kb
from tests.integration import terminal

ROOT = Path(__file__).resolve().parents[2]


# --- DMN-R5 -----------------------------------------------------------------------------------------------

STARTERS = {"fsh/commands/site.py", "fsh/commands/browser.py", "fsh/agent/loop.py"}
WORDS_ONLY = {"fsh/core/sites.py"}  # `fsh site allow` asks the guard for its words
REPLAY = """
import importlib.abc, json, shutil, sys, tempfile, time
from pathlib import Path
asked = []
class Watch(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path=None, target=None):
        if name.split(".")[0] == "playwright" or name.startswith("fsh.browser"):
            asked.append(f"{now} loads {name}")
sys.meta_path.insert(0, Watch())
from fsh.run import Ctx, run
from tests.integration import kb_cases as kb
count = 0
for name in sys.argv[1:]:
    folder = Path(tempfile.mkdtemp(prefix="fsh-kb-"))
    now = "the start"
    kb.prepare(folder, name)
    for case in kb.SCENARIOS[name]:
        for file, body in case.files.items():
            (folder / file).write_text(body if isinstance(body, str) else json.dumps(body), encoding="utf-8")
        home, now = str(folder / "home"), " ".join(case.argv[:3])
        run(["kb", *[a.replace("{dir}", str(folder)) for a in case.argv if a != "--ui"]], Ctx(f"{home}/knowledge.db", home, str(folder), "hashing", "", None, False, 80, "2026-12-27T00:00:00Z", case.stdin))
        count += 1
    shutil.rmtree(folder)
print(json.dumps([count, asked]))
"""


def loads_it(tree: ast.AST) -> bool:
    names = [a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names] + \
            [f"{n.module}.{a.name}" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module for a in n.names]
    return any(n.startswith(("fsh.browser", "playwright")) for n in names)


def test_dmn_r5_only_site_and_browser_load_the_launcher():
    found = {str(p.relative_to(ROOT)) for p in (ROOT / "fsh").rglob("*.py") if "browser" != p.parent.name and loads_it(ast.parse(p.read_text(encoding="utf-8")))}
    assert found == STARTERS | WORDS_ONLY, f"DMN-R5: expected only {sorted(STARTERS | WORDS_ONLY)}, got {sorted(found)}"
    users = {str(p.relative_to(ROOT)) for p in (ROOT / "fsh").rglob("*.py") if p.parent.name != "agent" and re.search(r"(from|import) fsh\.agent", p.read_text(encoding="utf-8"))}
    assert users == {"fsh/commands/agent.py", "fsh/commands/site.py", "fsh/commands/skill.py"}, f"DMN-R5: a session starts only in the process of `fsh agent`, `fsh site learn` or `fsh skill gate`, not from {sorted(users)}"
    of_site = ast.parse((ROOT / "fsh/commands/site.py").read_text(encoding="utf-8"))
    assert {f.name for f in of_site.body if "fsh.agent" in ast.unparse(f)} == {"learn"}, "DMN-R5: of `fsh site` only `learn` starts a session"
    assert "import guard" in (ROOT / "fsh/core/sites.py").read_text(encoding="utf-8") and "firefox" not in (ROOT / "fsh/core/sites.py").read_text(encoding="utf-8")


@pytest.mark.parametrize("part", range(3))
def test_dmn_r5_no_command_of_the_database_loads_the_launcher(user_home, part):
    """Every recorded command, search and `card get` among them, in one process that watches what is loaded."""
    p = subprocess.run([sys.executable, "-c", REPLAY, *sorted(kb.SCENARIOS)[part::3]], capture_output=True, text=True, cwd=ROOT, env=clean_env(HOME=str(user_home), PYTHONPATH=f"{clean_env()['PYTHONPATH']}:{ROOT}"), timeout=300)
    count, asked = json.loads(p.stdout.splitlines()[-1])
    assert count > 20 and asked == [], f"DMN-R5: {asked}"


# --- install ----------------------------------------------------------------------------------------------

def test_the_browser_is_loaded_only_after_a_yes(user_home):
    got = terminal.fsh(user_home, "browser", "install", stdin=False, types="yes\n")
    assert got["error"]["code"] == "USAGE" and "--yes" in got["error"]["hint"]
    for answer in ("no\n", "\n", "\x04", "\x03"):
        text, got = terminal.talk(user_home, "browser", "install", steps=[("Load it now? Type yes: ", answer)])
        assert got["error"]["code"] == "BROWSER_MISSING" and "cdn.playwright.dev" in text and "FFmpeg" in text and "admin rights" in text, answer
    assert not (user_home / ".local").exists()
    assert EXIT_CODES["BROWSER_MISSING"] == EXIT_CODES["GUARD_OFF"] == 7


def test_what_the_installer_is_told(user_home, monkeypatch):
    """Playwright's own command, a folder of fsh, one host, and nothing of the caller's settings."""
    seen = []

    def run(argv, **how):
        seen.append((argv, how))
        folder = firefox.program().parent
        folder.mkdir(parents=True)
        firefox.program().write_text("#!/bin/sh\n")
        firefox.program().chmod(0o755)
        (folder.parent / "INSTALLATION_COMPLETE").touch()
        return subprocess.CompletedProcess(argv, 0)
    monkeypatch.setattr(firefox.subprocess, "run", run)
    monkeypatch.setattr(firefox, "missing_libraries", list)
    for k in ("HTTPS_PROXY", "PLAYWRIGHT_DOWNLOAD_HOST", "PLAYWRIGHT_FIREFOX_DOWNLOAD_HOST", "PLAYWRIGHT_BROWSERS_PATH", "NODE_OPTIONS", "NPM_CONFIG_REGISTRY"):
        monkeypatch.setenv(k, "planted")
    assert command.install(True).data["loaded"] is True and command.install(True).data["loaded"] is False
    [(argv, how)] = seen
    folder = str(user_home / ".local/state/fsh/firefox")
    assert argv[-2:] == ["install", "firefox"] and "planted" not in str(how["env"]) and how["stdin"] == subprocess.DEVNULL
    assert how["env"]["PLAYWRIGHT_BROWSERS_PATH"] == folder and how["env"]["PLAYWRIGHT_DOWNLOAD_HOST"].startswith("https://cdn.playwright.dev/") and set(how["env"]) == {"PATH", "HOME", "TMPDIR", "LANG", "PLAYWRIGHT_BROWSERS_PATH", "PLAYWRIGHT_DOWNLOAD_HOST", "PLAYWRIGHT_SKIP_BROWSER_GC"}


def test_an_installer_that_fails(user_home, monkeypatch):
    monkeypatch.setattr(firefox.subprocess, "run", lambda argv, **how: subprocess.CompletedProcess(argv, 1))
    with pytest.raises(CliError) as e:
        command.install(True)
    assert e.value.code == "BROWSER_UNAVAILABLE" and "fsh browser install" in e.value.hint


# --- doctor -----------------------------------------------------------------------------------------------

def test_doctor_names_what_is_there_and_changes_nothing(user_home, monkeypatch, tmp_path):
    monkeypatch.setenv("FSH_HOME", str(tmp_path / "data"))
    key = user_home / ".config/finsocnet/age_identity.txt"
    chrome = user_home / ".local/state/fsh/browser/Default/Cookies"
    for p in (key, chrome):
        p.parent.mkdir(parents=True)
        p.write_text("PLANTED")
    (user_home / ".local/state/fsh/browser").chmod(0o700)
    before = sorted(user_home.rglob("*"))
    got = command.doctor()
    assert got.data["ready"] is False and "fsh browser install" in got.data["what_you_can_do"]
    assert {o["path"] for o in got.data["old"]} == {str(key), str(chrome.parent)} and "fsh site logout --all" in str(got.data["old"]) and "PLANTED" not in str(got)
    assert any("deletes nothing by itself" in w and "Chrome" in w for w in got.warnings) and sorted(user_home.rglob("*")) == before


@pytest.mark.parametrize(("libraries", "trial", "age", "ready", "words"), [([], "", 3, True, ""), (["libgtk-3.so.0"], "", 3, False, "libgtk-3.so.0"), ([], "a page process of Firefox runs without its filter", 3, False, "without its filter"),
                                                                       ([], "", 45, True, ""), ([], "", 46, True, "46 days old")])
def test_doctor_says_what_is_missing(user_home, monkeypatch, tmp_path, libraries, trial, age, ready, words):
    monkeypatch.setenv("FSH_HOME", str(tmp_path / "data"))
    for name, what in (("installed", lambda: Path("/x")), ("missing_libraries", lambda: libraries), ("built_on", lambda: date.today() - timedelta(days=age))):
        monkeypatch.setattr(firefox, name, what)
    monkeypatch.setattr(command, "trial", lambda: trial)
    got = command.doctor()
    assert got.data["ready"] is ready and got.data["libraries_missing"] == libraries and (words in " ".join(got.warnings) if words else got.warnings == [])


def test_doctor_with_an_unsafe_folder(user_home, monkeypatch, tmp_path):
    monkeypatch.setenv("FSH_HOME", str(tmp_path / "data"))
    (user_home / ".local/state/fsh/browser").mkdir(parents=True)
    (user_home / ".local/state/fsh/browser").chmod(0o755)
    got = command.doctor()
    assert got.data["folder"]["safe"] is False and any("0755" in w for w in got.warnings)
