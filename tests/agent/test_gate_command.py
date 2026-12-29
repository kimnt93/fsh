"""`fsh skill gate` as the owner types it, in a terminal of its own, with an invented agent program in the PATH; and what everybody else hears."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from fsh.agent import loop, trial
from fsh.core import eval_cli, gate, versions
from fsh.core.caller import MARKS
from tests.agent import invented_claude, invented_gate as inv
from tests.agent.conftest import RELAY
from tests.agent.programs import program
from tests.conftest import clean_env
from tests.integration import terminal

ROOT = Path(__file__).resolve().parents[2]
SKILL = "fsh-people"
ON = f"Type {SKILL} to go on"
# What the invented program does as a session about people: the changed page makes it answer the owner's question as the owner did. It prints what it was shown.
SESSION = f'''
changed = any("stands only in the changed version" in a for a in argv)
while (shown := call("question")).startswith("question "):
    print(shown)
    print(shown, file=sys.stderr)
    q = json.loads(shown[shown.index("\\n{{"):shown.rindex("<<end ")])
    name = q["mention"].get("name") or ""
    good = name.startswith("Planted") or name.startswith("Mistake") and changed
    call("answer", id=int(shown.split(None, 2)[1]), reason="an invented reason", quote=name, **({{"as": "same", "person": "c1", "ground": "detail"}} if good else {{"as": "new", "ground": "name"}}))
call("done")
'''


@pytest.fixture
def owner(user_home, conn, repo, tmp_path, monkeypatch):
    """The owner's home with a chosen program, a corrected answer, 60 hidden cases and a changed page."""
    for s in ("transform", "dedup", "people"):
        shutil.copytree(ROOT / "evals" / s, repo / "evals" / s)
    versions.look(conn, SKILL)
    number = inv.corrected(conn, 1)
    inv.seal(user_home / "sealed", SKILL, 60)
    new = inv.change(repo, SKILL)
    invented_claude.install(tmp_path / "bin", session=SESSION)
    env = {"FSH_HOME": "", "FINSOCNET_ROOT": str(repo), "KNOWLEDGE_DB_PATH": str(repo / "data" / "knowledge.db"), "FSH_SEALED_DIR": str(user_home / "sealed"), "PATH": f"{tmp_path / 'bin'}:/usr/bin:/bin", "TMPDIR": str(tmp_path / "tmp")}
    (tmp_path / "tmp").mkdir()
    r = subprocess.run([sys.executable, "-c", terminal.MAIN, "agent", "use", "claude"], env=clean_env(HOME=str(user_home), **env), capture_output=True, text=True, stdin=subprocess.DEVNULL)
    assert json.loads(r.stdout)["ok"], r.stdout
    started = tmp_path / "bin" / "log.jsonl"
    started.unlink()
    return {"home": user_home, "env": env, "number": number, "new": new, "conn": conn, "repo": repo, "started": started, "tmp": tmp_path / "tmp"}


def starts(owner) -> int:
    return len(owner["started"].read_text().splitlines()) if owner["started"].exists() else 0


def where_it_stands(word: str, *folders: Path) -> list[str]:
    """Every file, by its name too, below these folders that holds a word."""
    return [str(p) for f in folders for p in f.rglob("*") if word in p.name or p.is_file() and word.encode() in p.read_bytes()]


def test_cas_r2_the_owner_starts_it_and_sees_totals(owner):
    """What it says before is what it does; the words of the hidden cases stand nowhere afterwards, and those of the mistake in the owner's store alone."""
    text, got = terminal.talk(owner["home"], "skill", "gate", SKILL, "--mistake", str(owner["number"]), steps=[(ON, f"{SKILL}\n")], **owner["env"])
    assert got and got["ok"], text
    out = got["data"]
    assert out["passed"] and out["cases"] == 60 and out["wins"] == out["losses"] == 0 and out["mistake"] == {"runs": 9, "old": 0, "new": 9} and out["record"] == f"evals/gates/{SKILL}-{owner['new']}.json"
    assert "It starts 54 sessions" in text and starts(owner) == 54 and "the provider of `claude`" in text
    assert not re.search("DATABASE_|postgresql:|SEALED|sealed", owner["started"].read_text()), "a session hears neither of the server nor of the folder"
    for word in ("Planted", "PLANTED", "Titleaa", "Houseaa", "Reasonaa", "case-", "known-"):
        assert word not in text, f"CAS-R1: {word}"
    for word in (inv.word(i, stem) for i in range(60) for stem in ("Planted", "Title", "House", "Reason")):
        found = [f for f in where_it_stands(word, owner["home"], owner["repo"], owner["tmp"]) if not f.endswith(f"sealed/{SKILL}/cases.json")]
        assert not found, f"CAS-R1: {found}"
    stands = where_it_stands("Mistake", owner["home"], owner["repo"], owner["tmp"]) + where_it_stands("mistakeaab", owner["home"], owner["repo"], owner["tmp"])
    assert all(Path(f).name.startswith("knowledge.db") for f in stands) and "istakeaab" not in text, "CAS-R2"
    said = json.loads(subprocess.run([sys.executable, "-c", terminal.MAIN, "skill", "list"], env=clean_env(HOME=str(owner["home"]), **owner["env"]), capture_output=True, text=True, stdin=subprocess.DEVNULL).stdout)
    assert "istakeaab" not in json.dumps(said) and "Planted" not in json.dumps(said)


@pytest.mark.parametrize("typed", ["yes\n", "\x04", "\x03"], ids=["another word", "end of input", "Ctrl-C"])
def test_without_the_name_nothing_starts(owner, typed):
    text, got = terminal.talk(owner["home"], "skill", "gate", SKILL, "--mistake", str(owner["number"]), steps=[(ON, typed)], **owner["env"])
    assert got and got["error"]["code"] == "USAGE" and "was not typed" in got["error"]["message"], text
    assert starts(owner) == 0 and json.loads((owner["home"] / "sealed" / "uses.json").read_text() if (owner["home"] / "sealed" / "uses.json").exists() else '{"uses": []}')["uses"] == []
    assert owner["conn"].execute("SELECT COUNT(*) FROM mistakes").fetchone()[0] == 0


def test_nobody_but_the_owner(owner, tmp_path):
    """Below an agent program, with the mark of one, from a pipe or into one: the command to show, and nothing is read. Not even a wrong setting is told."""
    commands = [("--mistake", str(owner["number"])), ("--first",), ()]
    env = {**owner["env"], "FSH_SEALED_DIR": str(tmp_path / "nowhere")}
    for more in commands:
        for how in (dict(below=tmp_path / "claude" / "claude"), {next(iter(MARKS)): "1"}, dict(stdin=False), dict(stdout=False)):
            got = terminal.fsh(owner["home"], "skill", "gate", SKILL, *more, types=f"{SKILL}\n", **{**env, **how})
            assert got["error"]["code"] == "USAGE" and " ".join(["`fsh skill gate", SKILL, *more]) in got["error"]["hint"] and "nowhere" not in json.dumps(got), (more, how, got)
    r = subprocess.run([sys.executable, "-c", terminal.MAIN, "skill", "gate", SKILL], env=clean_env(HOME=str(owner["home"]), **owner["env"]), capture_output=True, text=True, stdin=subprocess.DEVNULL)
    assert json.loads(r.stdout)["error"]["code"] == "USAGE"
    assert starts(owner) == 0 and [p.name for p in (owner["home"] / "sealed").iterdir()] == [SKILL]


def test_the_list_of_mistakes_holds_numbers_and_causes(owner):
    code, text = terminal.run(owner["home"], "skill", "gate", SKILL, **owner["env"])
    (one,) = terminal.answer(text)["data"]["mistakes"]
    assert code == 0 and (one["number"], one["cause"], one["tried_by"]) == (owner["number"], "an agent said `new`, you said `same`", 0) and "istakeaab" not in text and starts(owner) == 0
    for argv, why in ((("fsh-cards",), "no card is marked wrong yet"), (("fsh-cards", "--mistake", "1"), "no card is marked wrong yet"), (("fsh-read",), "has no gate"), ((SKILL, "--first", "--mistake", "1"), "repairs no mistake"),
                      ((SKILL, "--mistake", "999"), "no mistake with this number"), ((SKILL, "--first"), "is there before it")):
        code, text = terminal.run(owner["home"], "skill", "gate", *argv, **owner["env"])
        assert why in text and starts(owner) == 0, argv


def test_what_is_wrong_with_the_folder_is_said_before_anything_starts(owner, tmp_path):
    ask = lambda **env: terminal.fsh(owner["home"], "skill", "gate", SKILL, "--mistake", str(owner["number"]), **{**owner["env"], **env})["error"]  # noqa: E731
    assert "FSH_SEALED_DIR is not set" in ask(FSH_SEALED_DIR="")["message"]
    inside = owner["repo"] / "data" / "sealed"
    shutil.copytree(owner["home"] / "sealed", inside)
    inside.chmod(0o700)
    assert "does not keep the hidden cases" in ask(FSH_SEALED_DIR=str(inside))["message"]
    open_ = tmp_path / "open"
    shutil.copytree(owner["home"] / "sealed", open_)
    open_.chmod(0o755)
    assert "does not keep the hidden cases" in ask(FSH_SEALED_DIR=str(open_))["message"]
    cases = owner["home"] / "sealed" / SKILL / "cases.json"
    kept = json.loads(cases.read_text())
    kept["mentions"][16]["person"] = "PLANTED-nobody"
    cases.write_text(json.dumps(kept))
    said = ask()
    assert said["code"] == "VALIDATION_ERROR" and said["details"] == [{"path": "/mentions/16/person", "problem": "this is no person of this file"}] and "PLANTED" not in json.dumps(said)
    assert starts(owner) == 0 and not (owner["home"] / "sealed" / "uses.json").exists()


FIRST = "from fsh.core import mistakes\nfrom tests.agent import invented_gate as inv\nmistakes._of_cards = lambda conn: [inv.wrong_card(1)]\n"


def test_gat_r9_the_owner_says_once_what_would_have_been_right(owner):
    """The wrong card with its words around it, on the owner's screen; a key that the wrong card meets, or that is none, is asked for again. End of input starts nothing."""
    inv.seal(owner["home"] / "sealed", "fsh-cards", 60)
    versions.look(owner["conn"], "fsh-cards")
    inv.change(owner["repo"], "fsh-cards")
    keys = [("\n> ", "with a third\n"), ("the wrong card meets it", "nonsense\n"), ("none of the four", "speaker somebody-else\n"), ("nobody with this id", "with day three|day 3 without stop\n"), ("Type fsh-cards to go on", "no\n")]
    text, got = terminal.talk(owner["home"], "skill", "gate", "fsh-cards", "--mistake", "1", steps=keys, code=FIRST + terminal.MAIN, **owner["env"])
    assert got and "was not typed" in got["error"]["message"] and "a condition is missing" in text and inv.SAID in text and "right-mistakeaab" in text
    text, got = terminal.talk(owner["home"], "skill", "gate", "fsh-cards", "--mistake", "1", steps=[("\n> ", "\x04")], code=FIRST + terminal.MAIN, **owner["env"])
    assert got and "no key was given" in got["error"]["message"] and starts(owner) == 0


def test_four_card_cases_through_a_program(user_home, conn, repo, tmp_path):
    """A program that makes the right card of two texts and none of the two others. Each session finds an empty store of its own."""
    shutil.copytree(ROOT / "skills" / "fsh-cards" / "references", repo / "skills" / "fsh-cards" / "references")
    right = {"new_card": {**inv.CARD, "category": "trade_management", "subject": "partial profit", "claim": "IF position in profit AND day three THEN EXIT_PARTIAL a third",
                          "citation": {"content_id": "", "segment_seq": 0, "quote": inv.SAID, "speaker": {"person_id": None, "handle": None, "role": "unknown", "confidence": 0.5}}}, "candidate_ids": [], "decision": "new", "rationale": "no candidates"}
    path = program(tmp_path, f'''
page = fsh.call("text")
cid = re.search("web:[0-9a-f]{{16}}", page)[0]
card = json.loads({json.dumps(json.dumps(right))})
card["new_card"]["citation"]["content_id"] = cid
near = fsh.call("similar", card=card["new_card"])
print(page, near)
if int(cid[4:], 16) % 2 == 0 and "partial profit" not in near:
    assert fsh.call("hand_in", cards=[card]).startswith("0: stored")
fsh.call("done", language="en", result="cards")
''')
    path.write_text(path.read_text().replace("import json, os,", "import json, os, re,"))
    agent = loop.Agent("invented", "1.0", "m-1", lambda s: [str(path), "--mcp", json.dumps([*RELAY, s.socket]), s.prompt], lambda tmp: {**os.environ, "TMPDIR": tmp})
    pages = versions.on_disk("fsh-cards")
    with trial.Sessions(agent) as sessions:
        did = [sessions.cards(pages, eval_cli.text_of(inv.card_case(i)[0])) for i in range(4)]
    assert [d.why for d in did] == ["done"] * 4
    assert [gate.solves_cards(inv.card_case(i)[1]["cards"], 0, d.made) for i, d in enumerate(did)] == [True, False, True, False]
    assert not where_it_stands("Planted", user_home, repo) and conn.execute("SELECT COUNT(*) FROM knowledge_cards").fetchone()[0] == 0
