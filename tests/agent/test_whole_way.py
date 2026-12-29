"""FSH-15 and FSH-16 together: a sample is drawn, the owner marks a card wrong on the page and in their terminal, says what would have been right, the changed page passes
its gate and is followed, and the next version may not name the same mistake again. The agent program and the hidden cases are invented; the rest is the real thing."""

from __future__ import annotations

import json
import shutil

import pytest

from fsh.agent import loop
from fsh.commands import improve
from fsh.core import config, drift, mistakes, versions
from fsh.core.output import CliError
from tests.agent import invented_gate as inv
from tests.integration import terminal
from tests.integration.sample_world import samples

CARDS = "fsh-cards"


@pytest.fixture
def world(repo, user_home, monkeypatch):
    for s in ("transform", "dedup"):
        shutil.copytree(inv.ROOT / "evals" / s, repo / "evals" / s)
    shutil.copytree(inv.ROOT / "skills" / CARDS / "references", repo / "skills" / CARDS / "references")  # the vocabulary
    monkeypatch.setenv("FSH_SEALED_DIR", str(user_home / "sealed"))
    inv.seal(user_home / "sealed", CARDS, 60)
    with samples(config.db_path()) as w:
        w.conn.execute("DELETE FROM skill_versions")  # the versions here are those of the real pages
        yield w


def text_of(w, i: int) -> str:
    """Invented words that the invented program of the gate takes for those of a mistake, and those that a card of `sample_world` quotes."""
    cid = w.text()
    w.conn.execute("UPDATE content_segments SET text = text || ? WHERE content_id = ?", (f" {inv.SAID} So does {inv.word(i, 'Mistake')}.", cid))
    return cid


def test_from_a_wrong_card_to_a_better_page(world, repo, user_home, monkeypatch):
    w = world
    old = versions.follow(w.conn, CARDS).version
    for i in range(12):
        w.card(old, text_of(w, i))
    w.wait(7)
    loop.draw(w.conn, w.run)
    numbers = drift.for_owner(w.conn)
    assert len(numbers) == 10 and len(drift.for_judge(w.conn)) == 12

    # nothing is a mistake before the owner has said so, whatever a session has marked
    new = inv.change(repo, CARDS)
    player = inv.Player()
    monkeypatch.setattr(loop, "_start", player.start)
    for marked in (False, True):
        for n in numbers[:3] if marked else ():
            w.agent(n, "wrong", "condition")
        card = drift.shown(w.conn, numbers[0])["card"]["id"]
        assert mistakes.there_are(w.conn, CARDS) == []
        with pytest.raises(CliError, match="no mistake"):
            inv.passes(CARDS, card)
    assert player.sessions == [] and not (user_home / "sealed" / "uses.json").exists() and w.rows("mistakes") == {}

    # the owner, by the command that the page gives them
    mark = drift.shown(w.conn, numbers[0])["mark"]
    code, text = terminal.run(repo, "review", "decide", "--type", "sample", "--answers", f"{numbers[0]}.{mark}=wrong:condition/12", types="cards\n", FSH_HOME="", HOME=str(user_home), KNOWLEDGE_DB_PATH=str(config.db_path()))
    assert code == 0 and terminal.answer(text)["data"]["answered"] == 1, text
    assert [(m.number, m.cause) for m in mistakes.there_are(w.conn, CARDS)] == [(card, "a condition is missing or wrong")]
    assert improve.status("person").data["periods"][0]["judged"] == 1
    assert f"fsh skill gate {CARDS} --mistake {card}" in [x["command"] for x in improve.next_().data["waits_for_the_user"]]

    # the gate: 2 cases better, 1 worse, and the mistake is repaired
    monkeypatch.setattr(loop, "_start", (player := inv.Player(old=[1, 2], new=[3])).start)
    out = inv.passes(CARDS, card)
    assert out["passed"] and (out["wins"], out["losses"], out["mistake"]) == (2, 1, {"runs": 9, "old": 0, "new": 9}) and sum(what == "mistake" for _, what in player.sessions) == 18
    assert versions.follow(w.conn, CARDS).version == new and w.state(old) == "retired"
    assert improve.status("person").data["gates"] == [{"skill": CARDS, "version": new, "at": json.loads((repo / "evals" / "gates" / f"{CARDS}-{new}.json").read_text())["at"], "wins": 2, "losses": 1, "cases": 60, "mistake": {"runs": 9, "old": 0, "new": 9}, "passed": True}]

    # the next version: the one in use repairs this mistake now, so it proves nothing more. It stops after 3 runs, before a hidden case is asked
    counted = (user_home / "sealed" / "uses.json").read_text()
    inv.change(repo, CARDS, "One word more.")
    monkeypatch.setattr(loop, "_start", (player := inv.Player(mistake=(9, 9))).start)
    out = inv.passes(CARDS, card)
    assert not out["passed"] and out["failed"] == "mistake" and player.sessions == [("old", "mistake")] * 3 and versions.follow(w.conn, CARDS).version == new
    assert json.loads((user_home / "sealed" / "uses.json").read_text())["uses"] == json.loads(counted)["uses"], "no use of the hidden cases"
