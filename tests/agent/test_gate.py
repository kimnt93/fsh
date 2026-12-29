"""The gate of a changed skill from end to end (GAT-R2 to GAT-R10, CAS-R1, CAS-R2), with 100 invented hidden cases and answers that are planted: everything but the
agent program is the real thing. The last tests start an invented program."""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import traceback
from pathlib import Path

import pytest

from fsh.agent import launch, loop
from fsh.core import db, forget, gate, mistakes, runs, versions
from fsh.core.output import CliError
from tests import stores
from tests.agent import invented_gate as inv
from tests.agent.invented_gate import Player, change, corrected, passes, seal, word, wrong_card

ROOT = Path(__file__).resolve().parents[2]
PEOPLE, CARDS = "fsh-people", "fsh-cards"


@pytest.fixture
def owner(user_home, conn, repo, tmp_path, monkeypatch):
    """The store of an owner, the open cases, and a folder for the hidden ones outside of both."""
    for s in ("transform", "dedup", "people"):
        shutil.copytree(ROOT / "evals" / s, repo / "evals" / s)
    shutil.copytree(ROOT / "skills" / CARDS / "references", repo / "skills" / CARDS / "references")  # the vocabulary
    for skill in (PEOPLE, CARDS):
        versions.look(conn, skill)
    monkeypatch.setenv("FSH_SEALED_DIR", str(user_home / "sealed"))
    return conn


@pytest.fixture
def play(monkeypatch):
    def with_(player: Player) -> Player:
        monkeypatch.setattr(loop, "_start", player.start)
        return player
    return with_


@pytest.fixture
def people(owner, user_home):
    seal(user_home / "sealed", PEOPLE)
    return owner


def uses(home: Path) -> dict:
    at = home / "sealed" / "uses.json"
    return json.loads(at.read_text()) if at.exists() else {"uses": [], "mistakes": []}


def active(conn, skill: str = PEOPLE) -> str:
    return versions.follow(conn, skill).version


def kinds(player: Player) -> dict[str, int]:
    return {k: sum(what == k for _, what in player.sessions) for k in ("mistake", "open", "hidden", "broke off")}


# --- the whole way, for both skills ----------------------------------------------------------------------------------------------------

def test_a_better_version_passes_and_is_followed_from_the_next_session_on(people, repo, user_home, play):
    """3 losses to 2 wins, and it repairs the mistake."""
    before, number = active(people), corrected(people, 1)
    new = change(repo, PEOPLE)
    player, read = play(Player(old=[1, 2], new=[3, 4, 5])), []
    out = passes(PEOPLE, number, typed=read.append)
    assert out["passed"] and (out["cases"], out["wins"], out["losses"], out["solved"], out["uses"]) == (100, 2, 3, {"first": 98, "old": 98, "new": 97}, [1])
    assert out["mistake"] == {"runs": 9, "old": 0, "new": 9} and kinds(player) == {"mistake": 18, "open": 28, "hidden": 14, "broke off": 0}
    assert f"It starts {len(player.sessions)} sessions" in read[0] and "the provider of `invented`" in read[0] and "No other version has tried this mistake." in read[0]
    record = json.loads((repo / "evals" / "gates" / f"{PEOPLE}-{new}.json").read_text())
    assert record.keys() == gate.RECORD.keys() and record["passed"] is True and (record["old"], record["new"]) == (before, new)
    assert active(people) == new and {r["version"]: r["state"] for r in people.execute("SELECT version, state FROM skill_versions WHERE skill = ?", (PEOPLE,))} == {before: "retired", new: "active"}
    row = dict(people.execute("SELECT * FROM mistakes").fetchone())
    assert (row["old_runs"], row["old_solved"], row["new_runs"], row["new_solved"], row["version"], row["old_version"]) == (9, 0, 9, 9, new, before)
    assert people.execute("SELECT COUNT(*) FROM agent_sessions").fetchone()[0] == 0


def test_the_same_for_cards_each_case_in_a_store_of_its_own(owner, repo, user_home, play, monkeypatch):
    seal(user_home / "sealed", CARDS)
    monkeypatch.setattr(mistakes, "_of_cards", lambda conn: [wrong_card(1)])
    before, new = active(owner, CARDS), change(repo, CARDS)
    had = [owner.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("contents", "knowledge_cards", "persons")]
    player = play(Player(old=[1, 2], new=[3, 4, 5]))
    out = passes(CARDS, 1)
    assert out["passed"] and (out["wins"], out["losses"], out["cases"]) == (2, 3, 100)
    assert kinds(player) == {"mistake": 18, "open": 140, "hidden": 200, "broke off": 0}
    assert active(owner, CARDS) == new != before
    assert [owner.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("contents", "knowledge_cards", "persons")] == had, "nothing of a case comes into the owner's store"
    assert json.loads(owner.execute("SELECT key_json FROM mistakes").fetchone()[0]) == inv.KEY


# --- what stops it ---------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("how,failed,used", [
    (Player(old=[], new=range(10)), "hidden", 1), (Player(old=[1], new=[2, 3, 4]), "hidden", 1), (Player(old=range(9), new=[], mistake=(0, 6)), "mistake", 0),
    (Player(old=range(9), new=[], mistake=(3, 9)), "mistake", 0), (Player(falls=1), "open", 0)], ids=["made worse", "3 to 1", "better, and repairs nothing", "no steady mistake", "falls on the open cases"])
def test_gat_r6_and_r8_a_version_that_does_not_pass(people, repo, user_home, play, how, failed, used):
    before, number = active(people), corrected(people, 1)
    new = change(repo, PEOPLE)
    player = play(how)
    out = passes(PEOPLE, number)
    assert out["passed"] is False and out["failed"] == failed and len(uses(user_home)["uses"]) == used and out.get("why")
    record = repo / "evals" / "gates" / f"{PEOPLE}-{new}.json"
    assert record.exists() == (failed == "hidden") and (not record.exists() or json.loads(record.read_text())["passed"] is False)
    assert active(people) == before
    if failed == "open":
        assert kinds(player)["open"] == 3 * 28 and out["open"]["runs"] == 3 and out["open"]["old"] > out["open"]["new"] + 2
    if failed == "mistake":
        assert kinds(player) == {"mistake": 3 if how.repairs["old"] == 3 else 18, "open": 0, "hidden": 0, "broke off": 0}


def test_gat_r8_and_r10_which_mistakes_are_run(people, repo, user_home, play):
    """One that the active version repairs 3 times costs no use and lets another be named; a fourth name is refused, and a mistake is run once for a version."""
    numbers = [corrected(people, i) for i in range(1, 5)]
    change(repo, PEOPLE)
    for number in numbers[:3]:
        play(Player(mistake=(3, 9)))
        assert passes(PEOPLE, number)["failed"] == "mistake"
    player = play(Player())
    for number, why in ((numbers[3], "3 mistakes were named"), (numbers[0], "each mistake is run once")):
        with pytest.raises(CliError, match=why):
            passes(PEOPLE, number)
    assert not player.sessions and not uses(user_home)["uses"] and people.execute("SELECT COUNT(*) FROM mistakes").fetchone()[0] == 3
    change(repo, PEOPLE, "And one word more.")  # another version names again, and it hears who tried it before
    read = []
    assert passes(PEOPLE, numbers[3])["passed"]
    change(repo, PEOPLE, "And two.")
    play(Player(mistake=(0, 6)))
    assert passes(PEOPLE, numbers[3], typed=read.append)["failed"] == "mistake" and "1 changed version has tried this mistake so far" in read[0]
    with pytest.raises(CliError, match="another mistake was named"):
        passes(PEOPLE, numbers[2])


def test_gat_r8_a_mistake_forgotten_by_the_owner_stays_counted(people, repo, play):
    number = corrected(people, 1)
    change(repo, PEOPLE)
    play(Player(mistake=(3, 9)))
    passes(PEOPLE, number)
    people.execute("DELETE FROM mistakes")  # as `fsh forget` does
    play(Player(mistake=(3, 9)))
    passes(PEOPLE, number)  # nobody knows any more that it is the same one: it counts as a second name
    play(Player(mistake=(3, 9)))
    people.execute("DELETE FROM mistakes")
    passes(PEOPLE, number)
    people.execute("DELETE FROM mistakes")
    with pytest.raises(CliError, match="3 mistakes were named"):
        passes(PEOPLE, number)


@pytest.mark.parametrize("what", ["content:podcast:mistakeaab:1", "person:right-mistakeaab"])
def test_forgetting_the_text_or_the_person_takes_the_row_along_and_not_the_count(people, repo, user_home, play, what):
    number, other = corrected(people, 1), corrected(people, 2)
    change(repo, PEOPLE)
    for n in (number, other):
        play(Player(mistake=(3, 9)))
        passes(PEOPLE, n)
    named = uses(user_home)["mistakes"]
    rows = "SELECT number, given_json FROM mistakes ORDER BY number"
    assert [r["number"] for r in people.execute(rows)] == [number, other] and word(1, "Mistake") in people.execute(rows).fetchone()["given_json"]
    forget.forget(people, forget.item(what))
    left = people.execute(rows).fetchall()
    assert [r["number"] for r in left] == [other] and word(2, "Mistake") in left[0]["given_json"]
    assert uses(user_home)["mistakes"] == named, "the name counts for the changed version as long as the file is there"


def test_gat_r6_and_r7_uses_are_added_up_and_none_slides(people, repo, user_home, play):
    """The first use of these cases ends with 98 solved by the active version. 3 of 100 below that is refused and 2 below is not, however bad the active one does now."""
    first, number = active(people), corrected(people, 1)
    change(repo, PEOPLE)
    play(Player(old=[1, 2], new=[1, 2]))
    assert passes(PEOPLE, number)["solved"] == {"first": 98, "old": 98, "new": 98}
    second = active(people)
    assert second != first
    for lost, good in (([1, 2, 3, 4, 5], False), ([1, 2, 3, 4], True)):
        change(repo, PEOPLE, f"With {len(lost)}.")
        play(Player(old=lost, new=lost))
        out = passes(PEOPLE, number)
        assert (out["passed"], out["losses"], out["solved"]["first"], out["solved"]["new"]) == (good, 0, 98, 100 - len(lost)), "GAT-R7: against the first use, not the last"
    change(repo, PEOPLE, "Twice.")
    play(Player(old=[1], new=[2, 3, 4]))
    one = passes(PEOPLE, number)
    player = play(Player(old=[1, 5, 6], new=[2, 3]))
    two = passes(PEOPLE, number)
    assert not one["passed"] and (one["wins"], one["losses"], one["cases"]) == (1, 3, 100)
    assert two["passed"] and (two["wins"], two["losses"], two["cases"], len(two["uses"])) == (4, 5, 200, 2), "GAT-R6: both uses"
    assert kinds(player) == {"mistake": 0, "open": 0, "hidden": 14, "broke off": 0}, "the mistake and the open cases stand"


# --- the uses --------------------------------------------------------------------------------------------------------------------------------

def test_gat_r3_use_11_is_refused_and_a_run_that_breaks_off_is_one_use(people, repo, user_home, play):
    number = corrected(people, 1)
    change(repo, PEOPLE)
    play(Player(old=[1], new=[2, 3, 4], breaks=[18 + 28 + 5, 18 + 28 + 6]))
    with pytest.raises(CliError, match="a session of the hidden cases broke off twice"):
        passes(PEOPLE, number)
    (one,) = uses(user_home)["uses"]
    assert one["state"] == "running" and one["did_old"].count(".") == one["did_new"].count(".") == 70, "30 cases of each are done"
    player = play(Player(old=[1], new=[2, 3, 4]))
    assert passes(PEOPLE, number)["uses"] == [1] and kinds(player) == {"mistake": 0, "open": 0, "hidden": 10, "broke off": 0}
    for n in range(2, 11):
        play(Player(old=[1], new=[2, 3, 4]))
        assert len(passes(PEOPLE, number)["uses"]) == n
    player = play(Player())
    with pytest.raises(CliError, match="used 10 times"):
        passes(PEOPLE, number)
    assert not player.sessions and len(uses(user_home)["uses"]) == 10


def test_cas_r1_and_gat_r3_a_break_after_20_cards_is_one_use(owner, repo, user_home, play, monkeypatch):
    """The process is killed, so nothing of it can tidy up. The next gate goes on with the cases that are left, and the store of the broken session is gone."""
    seal(user_home / "sealed", CARDS, 60)
    monkeypatch.setattr(mistakes, "_of_cards", lambda conn: [wrong_card(1)])
    change(repo, CARDS)

    code = ("import os\nfrom fsh.agent import loop\nfrom fsh.core import mistakes\nfrom tests.agent import invented_gate as inv\n"
            f"inv.CHANGED[0] = {inv.CHANGED[0]!r}\nmistakes._of_cards = lambda conn: [inv.wrong_card(1)]\n"
            f"loop._start = inv.Player(old=[1], new=[2], stops=lambda n: n == {18 + 140 + 41} and os._exit(9)).start\ninv.passes('{CARDS}', 1)")
    assert subprocess.run([sys.executable, "-c", code], cwd=ROOT, env={**os.environ, **stores.settings(repo / "data" / "knowledge.db")}).returncode == 9
    (one,) = uses(user_home)["uses"]
    assert one["state"] == "running" and one["did_old"].count(".") == one["did_new"].count(".") == 40
    room = user_home / ".local" / "state" / "fsh" / "agent" / "run"
    assert list(room.glob("*/case/case.db")), "the killed session has left its store"
    player = play(Player(old=[1], new=[2]))
    out = passes(CARDS, 1)
    assert out["uses"] == [1] and (out["wins"], out["losses"], out["passed"]) == (1, 1, True) and kinds(player)["hidden"] == 80
    assert not list(room.glob("*/case")) and [p.name for p in room.iterdir()] == ["door"]


def test_gat_r8_a_run_that_broke_off_is_started_again_and_counts_not(people, repo, play):
    number = corrected(people, 1)
    change(repo, PEOPLE)
    player = play(Player(mistake=(0, 9), breaks=[2, 14, 20]))
    assert passes(PEOPLE, number)["mistake"] == {"runs": 9, "old": 0, "new": 9} and kinds(player)["mistake"] == 18 and kinds(player)["broke off"] == 3
    change(repo, PEOPLE, "Once more.")
    play(Player(mistake=(0, 9), breaks=[12, 13]))
    with pytest.raises(CliError, match="a session of the mistake broke off twice"):
        passes(PEOPLE, number)
    player = play(Player(mistake=(0, 9)))
    assert passes(PEOPLE, number)["passed"] and kinds(player)["mistake"] == 18 - 11, "it goes on with the runs that are left"


def test_the_results_of_a_version_on_the_open_cases_are_kept(people, repo, user_home, play):
    """What another version, program, model or set has done, and a file that was changed, count as none."""
    number = corrected(people, 1)
    change(repo, PEOPLE)
    play(Player(old=[1], new=[2, 3, 4]))
    passes(PEOPLE, number)
    change(repo, PEOPLE, "Another.")
    player = play(Player(old=[1], new=[2, 3, 4]))
    passes(PEOPLE, number)
    assert kinds(player)["open"] == 14, "only those of the changed version"
    at = user_home / ".local" / "state" / "fsh" / "agent" / "open.json"
    at.write_text(at.read_text().replace("1", "0", 1))
    for damaged in (at.read_text().replace('"runs": [\n', '"runs": [\n"0",', 1), "{", "[]", "null"):
        at.write_text(damaged)
        change(repo, PEOPLE, f"A damaged file {len(damaged)}.")
        player = play(Player(old=[1], new=[2, 3, 4]))
        passes(PEOPLE, number)
        assert kinds(player)["open"] == 28


# --- nothing to compare -----------------------------------------------------------------------------------------------------------------------

def test_gat_r9_an_answer_with_which_the_owner_agrees_is_none(people, repo, user_home, play):
    change(repo, PEOPLE)
    left = [corrected(people, 1, "same", "same"), corrected(people, 2, "owner", "same"), corrected(people, 3, "new", "")]
    assert mistakes.there_are(people, PEOPLE) == []
    player = play(Player())
    for number in left:
        with pytest.raises(CliError, match="no mistake with this number"):
            passes(PEOPLE, number)
    assert not player.sessions and not uses(user_home)["uses"] and not (user_home / "sealed" / "uses.json").exists()


def test_who_is_typed_after_everything_is_checked(people, repo, user_home, play):
    """End of input or another name: `typed` raises, and then nothing was started, counted or stored."""
    number = corrected(people, 1)
    change(repo, PEOPLE)
    player = play(Player())

    def no(text: str) -> None:
        raise CliError("USAGE", "nothing was changed")
    with pytest.raises(CliError, match="nothing was changed"):
        passes(PEOPLE, number, typed=no)
    assert not player.sessions and uses(user_home) == {"uses": [], "mistakes": []} and people.execute("SELECT COUNT(*) FROM mistakes").fetchone()[0] == 0


def test_ver_r1_a_version_that_was_in_use_never_comes_back_by_its_record(people, repo, user_home, play):
    """VER-R1: a record makes only a draft active. Whoever retired or froze a version had a reason."""
    first, number = active(people), corrected(people, 1)
    page = repo / "skills" / PEOPLE / "session" / "people.md"
    old_page = page.read_text(encoding="utf-8")
    new = change(repo, PEOPLE)
    play(Player())
    assert passes(PEOPLE, number)["passed"] and active(people) == new
    for state in ("frozen", "retired"):
        people.execute("UPDATE skill_versions SET state = 'retired' WHERE skill = ?", (PEOPLE,))
        people.execute("UPDATE skill_versions SET state = ? WHERE skill = ? AND version = ?", (state, PEOPLE, new))
        if state == "retired":
            people.execute("UPDATE skill_versions SET state = 'active' WHERE skill = ? AND version = ?", (PEOPLE, first))
            assert active(people) == first
        else:
            with pytest.raises(CliError, match="frozen"):
                active(people)
        assert people.execute("SELECT state FROM skill_versions WHERE skill = ? AND version = ?", (PEOPLE, new)).fetchone()[0] == state
        with pytest.raises(CliError, match="only you bring back"):
            passes(PEOPLE, number)
    page.write_text(old_page, encoding="utf-8")
    with pytest.raises(CliError, match="nothing to compare"):
        passes(PEOPLE, number)


# --- who does it, and what is told ----------------------------------------------------------------------------------------------------------------

def test_gat_r4_the_gate_has_a_run_of_its_own(people, repo, play, monkeypatch):
    """Run 12 has changed the page and is still open, and the caller even names it: another run does the cases and judges them."""
    number = corrected(people, 1)
    mine = runs.start_run(people, "fsh-improve", "change a page", "claude-code", "model-one")
    monkeypatch.setenv("FSH_RUN_ID", str(mine))
    change(repo, PEOPLE)
    play(Player())
    passes(PEOPLE, number)
    (theirs,) = [r[0] for r in people.execute("SELECT run_id FROM mistakes")]
    assert theirs not in (None, mine) and people.execute("SELECT harness, outcome FROM agent_runs WHERE id = ?", (theirs,)).fetchone()[:] == ("fsh", "success"), "GAT-R4"
    assert people.execute("SELECT outcome FROM agent_runs WHERE id = ?", (mine,)).fetchone()[0] is None


def dumped(conn) -> str:
    return "\n".join(repr(tuple(r)) for t in db.tables(conn) if not t.startswith("sqlite_") and t != "mistakes" for r in conn.execute(f"SELECT * FROM {t}"))


def files_with(words: list[str], *folders: Path) -> list[str]:
    return [f"{w} in {p}" for f in folders for p in f.rglob("*") for w in words if w in p.name or p.is_file() and w.encode() in p.read_bytes()]


@pytest.mark.parametrize("skill", [PEOPLE, CARDS])
@pytest.mark.parametrize("how", ["it raises", "it is refused", "it breaks off", "the disk is full"])
def test_cas_r1_and_r2_what_goes_wrong_tells_nothing(owner, repo, user_home, tmp_path, play, monkeypatch, caplog, capfd, skill, how):
    """A word planted in each hidden case, and one in every field of a mistake. The session of one of them fails in the words of what it was given: they reach no
    answer, error, log, record or file, and of the owner's store only the row of the mistake."""
    caplog.set_level(logging.DEBUG)
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "tmp"))
    (tmp_path / "tmp").mkdir()
    seal(user_home / "sealed", skill, 60)
    monkeypatch.setattr(mistakes, "_of_cards", lambda conn: [wrong_card(1)])
    number = corrected(owner, 1) if skill == PEOPLE else 1
    known = dumped(owner)
    change(repo, skill)
    open_ = 28 if skill == PEOPLE else 140
    for at, part in ((3, "the mistake"), (18 + open_ + 3, "the hidden cases")):
        player = play(Player())
        begun = 0 if part == "the mistake" else 2

        def start(agent, tools, prompt, seconds, player=player, at=at - begun):
            seen = json.dumps(tools.given) if skill == PEOPLE else tools.conn.execute("SELECT text FROM content_segments").fetchone()[0]
            if len(player.sessions) + 1 >= at:
                logging.getLogger("fsh.agent").warning("about %s", seen)
                if how == "it breaks off":
                    return launch.Ended("program", 1, 0, True)
                raise {"it raises": ValueError(seen), "it is refused": CliError("VALIDATION_ERROR", seen, seen, details=[{"path": seen, "problem": seen}]), "the disk is full": OSError(28, seen, seen)}[how]
            return player.start(agent, tools, prompt, seconds)
        monkeypatch.setattr(loop, "_start", start)
        with pytest.raises(CliError, match=part) as e:
            passes(skill, number)
        said = "".join(traceback.format_exception(e.value)) + repr((e.value.message, e.value.hint, e.value.details)) + caplog.text + "".join(capfd.readouterr())
        for word_ in ("Planted", "Mistake", "istakeaab", "Quagga", "ten day line"):
            assert word_ not in said, f"CAS: {word_}"
        words = [word(i, stem) for i in range(60) for stem in ("Planted", "Title", "House", "Reason", "Folder")]
        assert not [f for f in files_with(words, user_home, repo, tmp_path / "tmp") if "/sealed/" not in f], "CAS-R1"
        assert not [f for f in files_with(["Mistakeaab", "mistakeaab"], user_home, repo, tmp_path / "tmp") if "knowledge.db" not in f], "CAS-R2"
        now = dumped(owner)
        assert not [w for w in words if w in now] and now.count("istakeaab") == known.count("istakeaab"), "CAS-R2: only the row of the mistake is new"


def test_cas_r1_after_a_whole_gate_only_totals_stay(owner, repo, user_home, play, monkeypatch):
    """After a whole gate the totals stand in `uses.json` and in the record, and neither says which case."""
    seal(user_home / "sealed", CARDS, 60)
    monkeypatch.setattr(mistakes, "_of_cards", lambda conn: [wrong_card(1)])
    change(repo, CARDS)
    play(Player(old=[7], new=[9]))
    out = passes(CARDS, 1)
    (one,) = uses(user_home)["uses"]
    assert one.keys() == {*gate._USE, *gate._TOTALS} and "did_old" not in one and "seed" not in one, "CAS-R1"
    assert not any(isinstance(v, list) and len(v) > 1 for v in out.values()) and not files_with([word(i) for i in range(60)], user_home / ".local", repo)


def test_what_is_running_is_told_by_nobody(people, repo, user_home, play):
    """The totals of a use that broke off stay in the folder: its error names no number, and no answer of the gate either before the end."""
    number = corrected(people, 1)
    change(repo, PEOPLE)
    play(Player(old=range(40), new=[1], breaks=[18 + 28 + 5, 18 + 28 + 6]))
    with pytest.raises(CliError) as e:
        passes(PEOPLE, number)
    said = f"{e.value.message} {e.value.hint} {e.value.details}"
    assert not re.search(r"\d", said) and people.execute("SELECT COUNT(*) FROM mistakes").fetchone()[0] == 1
    assert not (repo / "evals" / "gates").exists()
