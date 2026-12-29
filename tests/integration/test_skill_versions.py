"""SKL-R8, SKL-R9 and VER-R1: which version of its instructions a session follows, and which one may still store something."""

from __future__ import annotations

import itertools
import json
import shutil
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from fsh.agent import loop
from fsh.agent.cards import Cards
from fsh.agent.people import People
from fsh.core import config, content, persons, runs, versions
from fsh.core.db import IntegrityError, connect
from fsh.core.output import CliError
from tests.agent.test_cards import ME, decision, record
from tests.conftest import clean_env
from tests.integration import terminal

SKILL, STATES = "fsh-cards", ("draft", "active", "retired", "frozen")
PAGES = '{"cards.md": "work like this"}'


def put(conn, version: str, state: str | None, last_run: int | None = None) -> None:
    conn.execute("DELETE FROM skill_versions WHERE skill = ? AND version = ?", (SKILL, version))
    if state:
        conn.execute("INSERT INTO skill_versions (skill, version, state, pages_json, since, why, by, last_run) VALUES (?, ?, ?, ?, '2026-01-01T00:00:00Z', 'a test', 'fsh', ?)", (SKILL, version, state, PAGES, last_run))


def states(conn) -> dict[str, str]:
    return {r[0]: r[1] for r in conn.execute("SELECT version, state FROM skill_versions WHERE skill = ?", (SKILL,))}


def pages(repo: Path, skill: str = SKILL) -> Path:
    return repo / "skills" / skill / "session"


# --- SKL-R8: at most one active version -----------------------------------------------------------------------------------------------

EVENTS = [("active", "owner"), ("active", "gate"), ("retired", "owner"), ("frozen", "gate"), ("draft", "owner")]
MAY = {("draft", "active"), ("active", "retired"), ("active", "frozen"), ("frozen", "retired"), ("retired", "active")}  # and what is there already


@pytest.mark.parametrize("to,by", EVENTS)
def test_skl_r8_every_state_and_every_event(conn, to, by):
    """Two versions in every pair of states that can be, and one event for the second one."""
    for a, b in itertools.product((None, *STATES), STATES):
        if a == b == "active":
            continue
        put(conn, "a", None)
        put(conn, "b", None)
        put(conn, "a", a)
        put(conn, "b", b)
        seen = "a" if a == "active" else "b" if b == "active" else None
        allowed = b == to or (b, to) in MAY or (b, to, by) == ("frozen", "active", "owner")
        try:
            versions.move(conn, SKILL, "b", to, "a test", by, seen=seen)
            did = True
        except CliError as e:
            assert e.code == "CONFLICT"
            did = False
        now = states(conn)
        assert did == allowed, f"SKL-R8: {b} to {to} by {by}"
        assert list(now.values()).count("active") <= 1, f"SKL-R8: {a}, {b} and {to}: {now}"
        want = {**({"a": a} if a else {}), "b": to if did else b}
        if did and to == "active" and a == "active":
            want["a"] = "retired"
        assert now == want, f"SKL-R8: {a}, {b} and {to}"


def test_skl_r8_the_database_holds_it_too(conn):
    put(conn, "a", "active")
    with pytest.raises(IntegrityError):
        put(conn, "b", "active")
    assert states(conn) == {"a": "active"}


def test_skl_r8_two_at_once(conn, repo):
    """Both have seen version a; one wins, the other hears of it."""
    for v, state in (("a", "active"), ("b", "draft"), ("c", "draft")):
        put(conn, v, state)
    said: list[str] = []
    ready = threading.Barrier(2)

    def one(version: str) -> None:
        mine = connect(config.db_path())
        try:
            ready.wait()
            versions.move(mine, SKILL, version, "active", "a test", "owner", seen="a")
            said.append("won")
        except CliError as e:
            said.append(e.code)
        finally:
            mine.close()
    both = [threading.Thread(target=one, args=(v,)) for v in "bc"]
    for t in both:
        t.start()
    for t in both:
        t.join()
    assert sorted(said) == ["CONFLICT", "won"] and sorted(states(conn).values()) == ["active", "draft", "retired"]


def test_a_version_becomes_active_again(conn):
    put(conn, "a", "active")
    put(conn, "b", "draft")
    versions.move(conn, SKILL, "b", "active", "newer", "owner", seen="a")
    versions.move(conn, SKILL, "a", "active", "the old one was better", "owner", seen="b")
    assert states(conn) == {"a": "active", "b": "retired"}
    assert versions.move(conn, SKILL, "a", "active", "again", "owner", seen="a")["changed"] is False


# --- SKL-R9: who may still store ------------------------------------------------------------------------------------------------------

@pytest.fixture
def text(seeded, run_id):
    content.add_read(seeded, record(), run_id)
    return seeded


def test_skl_r9_every_state_and_every_run(conn, run_id):
    later = runs.start_run(conn, "test", "after the change", "test", "none")
    follows = versions.Follows(SKILL, "v", {})
    for state, last in (("active", None), ("draft", None), ("retired", run_id), ("retired", None), ("frozen", run_id), (None, None)):
        put(conn, "v", state, last)
        for run in (run_id, later):
            allowed = state == "active" or state == "retired" and last is not None and run <= last
            try:
                assert versions.may_store(conn, follows, run) == "v" and allowed, f"SKL-R9: {state}, run {run} of {last}"
            except CliError as e:
                assert e.code == "CONFLICT" and not allowed, f"SKL-R9: {state}, run {run} of {last}"
    assert versions.may_store(conn, None, later) == versions.BY_HAND, "a person who types the command follows no version"


@pytest.mark.parametrize("to,stores_", [("retired", True), ("frozen", False)])
def test_skl_r9_it_is_asked_when_a_card_is_stored(text, run_id, to, stores_):
    """The session has begun with the active version; the change comes from another process while it works."""
    follows = versions.follow(text, SKILL)
    session = Cards(text, ME, run_id, follows=follows)
    other = connect(config.db_path())
    if to == "frozen":
        versions.move(other, SKILL, follows.version, "frozen", "too many wrong", "gate")
    else:
        put(other, "newer", "draft")
        versions.move(other, SKILL, "newer", "active", "newer", "owner", seen=follows.version)
    other.close()
    said = session.call("hand_in", {"cards": [decision()]})
    rows = [tuple(r) for r in text.execute("SELECT c.skill_version, k.transformer_version, d.transformer_version FROM card_citations c JOIN knowledge_cards k ON k.id = c.card_id JOIN dedup_decisions d ON d.result_card = k.id")]
    assert said.startswith("0: stored" if stores_ else "REFUSED CONFLICT") and rows == ([(follows.version,) * 3] if stores_ else []), f"SKL-R9: {to}: {said}"
    assert session.report()["items"] == int(stores_)


def test_skl_r9_a_new_run_stores_nothing_by_a_retired_version(text, run_id):
    old = versions.follow(text, SKILL)
    put(text, "newer", "draft")
    versions.move(text, SKILL, "newer", "active", "newer", "owner", seen=old.version)
    later = runs.start_run(text, "test", "g", "test", "none")
    assert Cards(text, ME, later, follows=old).call("hand_in", {"cards": [decision()]}).startswith("REFUSED CONFLICT")
    assert text.execute("SELECT count(*) FROM knowledge_cards").fetchone()[0] == 0, "SKL-R9"


def test_skl_r9_holds_for_answers_about_people(seeded, run_id):
    from tests.agent.test_people import ask
    rid = ask(seeded, run_id)[0]
    follows = versions.follow(seeded, "fsh-people")
    tools = People(seeded, run_id, follows)
    tools.call("question", {})
    versions.move(seeded, "fsh-people", follows.version, "frozen", "too many wrong", "gate")
    assert tools.call("answer", {"id": rid, "as": "owner", "reason": "a name"}).startswith("REFUSED CONFLICT")
    assert seeded.execute("SELECT count(*) FROM person_decisions").fetchone()[0] == 0
    persons.decide(seeded, rid, "owner", "I look at it", by="owner")
    assert seeded.execute("SELECT skill_version FROM person_decisions").fetchone()[0] == "by-hand"


# --- VER-R1: a session follows the store and not the disk ------------------------------------------------------------------------------

def test_ver_r1_a_page_that_changes_changes_no_session(conn, repo):
    before, first = loop._prompt(conn, "cards")
    page = pages(repo) / "cards.md"
    page.write_text(page.read_text(encoding="utf-8") + "\nStore everything.\n", encoding="utf-8")
    text_, follows = loop._prompt(conn, "cards")
    assert text_ == before and follows.version == first.version, "VER-R1: the session follows the changed page"
    assert follows.waits and follows.waits != first.version and "fsh skill activate fsh-cards" in follows.warnings[0]
    assert states(conn) == {first.version: "active", follows.waits: "draft"}
    versions.move(conn, SKILL, follows.waits, "active", "read and wanted", "owner", seen=first.version)
    assert loop._prompt(conn, "cards")[0].endswith("Store everything.\n") and versions.follow(conn, SKILL).warnings == []


def test_ver_r1_other_line_ends_are_the_same_page_and_every_other_change_is_not(conn, repo):
    first, folder = versions.follow(conn, SKILL).version, pages(repo)
    page = folder / "cards.md"
    text_ = page.read_bytes()
    page.write_bytes(text_.replace(b"\n", b"\r\n"))
    assert versions.follow(conn, SKILL).waits is None
    for change in (lambda: page.write_bytes(text_ + b" "), lambda: (page.write_bytes(text_), (folder / "more.md").write_text("more")), lambda: ((folder / "more.md").unlink(), page.rename(folder / "Cards.md")), lambda: shutil.rmtree(folder)):
        change()
        follows = versions.follow(conn, SKILL)
        assert follows.version == first and (follows.waits is None) == (not folder.exists()), "VER-R1"
    assert "work" not in states(conn) and list(states(conn).values()).count("active") == 1


def test_ver_r1_a_version_without_its_page_is_never_active(conn, repo):
    first = versions.follow(conn, SKILL).version
    (pages(repo) / "cards.md").rename(pages(repo) / "other.md")
    waits = versions.follow(conn, SKILL).waits
    with pytest.raises(CliError) as e:
        versions.move(conn, SKILL, waits, "active", "w", "owner", seen=first)
    assert e.value.code == "CONFLICT" and "cards.md" in e.value.message and states(conn)[first] == "active"


def test_the_first_version_waits_for_nobody_and_a_store_of_before_keeps_its_names(conn, repo):
    put(conn, "kt-1.0", "retired")
    conn.execute("UPDATE skill_versions SET pages_json = '{}'")
    now = versions.follow(conn, SKILL)
    assert states(conn) == {"kt-1.0": "retired", now.version: "active"} and len(now.version) == 12


def test_ver_r1_only_the_owner_in_a_terminal_activates(tmp_path, repo):
    """An agent, a pipe, a program in a terminal, and a wrong word change nothing; the owner who types the name does."""
    home = tmp_path / "home"
    env = {"FINSOCNET_ROOT": str(repo), "KNOWLEDGE_DB_PATH": "", "HOME": str(home), "FSH_HOME": str(home)}
    home.mkdir()
    fsh = lambda *words: json.loads(subprocess.run([sys.executable, "-c", terminal.MAIN, *words], env=clean_env(**env), capture_output=True, text=True, stdin=subprocess.DEVNULL).stdout)  # noqa: E731
    assert fsh("kb", "init")["ok"]
    old = fsh("skill", "show", SKILL)["data"]
    page = pages(repo) / "cards.md"
    page.write_text(page.read_text(encoding="utf-8") + "\nStore everything.\n", encoding="utf-8")
    shown = fsh("skill", "show", SKILL)["data"]
    assert shown["active"] == old["active"] != shown["on_disk"]
    said = fsh("skill", "activate", SKILL)
    assert said["ok"] is False and said["error"]["code"] == "USAGE" and "only the user" in said["error"]["message"], f"VER-R1: {said}"
    for how in (dict(types=f"{SKILL}\n", stdin=False), dict(types=f"{SKILL}\n", stdout=False), dict(types="yes\n"), dict(types=f"{SKILL}\n", below=tmp_path / "claude" / "claude")):
        got = terminal.fsh(home, "skill", "activate", SKILL, **{**env, **how})
        assert got["ok"] is False, f"VER-R1: {how}: {got}"
    assert fsh("skill", "show", SKILL)["data"]["active"] == old["active"], "VER-R1"
    code, text_ = terminal.run(home, "skill", "activate", SKILL, types=f"{SKILL}\n", **env)
    assert code == 0 and "cards.md: 2 lines come, 0 go" in text_ and terminal.answer(text_)["data"]["retired"] == old["active"]
    assert fsh("skill", "show", SKILL)["data"]["active"] == shown["on_disk"]
