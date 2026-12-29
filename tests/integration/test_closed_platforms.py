"""fsh reads some sites no more. What was stored of them before stays: it can be listed, read, searched, mined and cited."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from fsh.core import dispatch, sources
from fsh.core.kb_cli import main as kb_main
from tests.conftest import make_card, make_decision, old_database

CLOSED = ["youtube", "x", "reddit", "medium", "substack", "discord", "telegram", "tradingview", "facebook", "sec", "stocktwits", "tiktok", "instagram", "threads", "linkedin", "seekingalpha", "file", "book"]

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def kb(capsys, tmp_path, person):
    def call(*argv, data=None):
        if data is not None:
            (tmp_path / "in.json").write_text(json.dumps(data), encoding="utf-8")
            argv = (*argv, "--file", str(tmp_path / "in.json"))
        try:
            kb_main(list(argv))
        except SystemExit as e:
            assert not e.code, capsys.readouterr().out
        return json.loads(capsys.readouterr().out)["data"]
    return call


@pytest.mark.parametrize("platform", CLOSED)
def test_stored_content_is_listed_read_searched_and_cited(kb, seeded, run_id, reddit, platform):
    item, run = f"{platform}:kept1", str(run_id)
    text = "After a losing streak I cut my position size in half and wait for two green days."
    kb("content", "add", "--run", run, data=reddit(id=item, platform=platform, content_type="post", source=None, url=f"https://example.org/{platform}", links=[], mentions=[],
                                                   segments=[{"seq": 0, "kind": "post", "locator": {}, "text": text}]))
    assert [c["id"] for c in kb("content", "list", "--platform", platform, "--search", "kept1")["contents"]] == [item]
    assert text in json.dumps(kb("content", "view", item))
    assert item in json.dumps(kb("search", "green days", "--types", "contents", "--mode", "lexical"))
    card = make_card(citation={"content_id": item, "segment_seq": 0, "quote": "I cut my position size in half", "speaker": {"person_id": "example-swing-trader", "handle": None, "role": "owner", "confidence": 0.9}})
    made = kb("card", "commit", "--run", run, data=[make_decision(card)])["results"][0]
    assert made["status"] == "committed", made
    assert item in json.dumps(kb("card", "get", str(made["result_card"]), "--citations"))


def test_what_the_earlier_version_stored_stays_readable(kb, repo):
    old_database(repo / "data" / "knowledge.db")
    item = "youtube:abc123def45"
    assert item in [c["id"] for c in kb("content", "list", "--platform", "youtube")["contents"]]
    assert "sell a third" in json.dumps(kb("content", "view", item))
    kb("migrate")  # a card is read with its support, which is worked out from tables of migration 013
    assert item in json.dumps(kb("card", "get", "1", "--citations"))


@pytest.mark.parametrize("address", ["https://www.youtube.com/watch?v=abc123def45", "https://www.reddit.com/r/x/comments/1xg9xq1/t/", "https://x.com/somebody/status/1", "https://www.sec.gov/Archives/edgar/data/1/2.txt",
                                     "https://example.medium.com/a-story", "https://t.me/s/channel", "https://www.linkedin.com/in/somebody"])
def test_an_address_of_a_closed_site_gets_the_skill_that_says_so(address):
    said = dispatch.classify(address)
    text = (ROOT / "skills" / said["skill"] / "SKILL.md").read_text(encoding="utf-8")
    assert "**Closed sites.**" in text and "look for no other way" in text
    assert said["platform"] not in {name for name, entry in sources.entries().items() if not entry.own}
