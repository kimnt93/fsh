"""The hidden cases as files (contract C17), the record of a gate (C18) and the texts that a card case becomes. Every case here is invented."""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest

from fsh.core import eval_cli, gate
from fsh.core.output import CliError
from tests.agent import invented_gate as inv



@pytest.fixture
def at(tmp_path) -> Path:
    return tmp_path / "sealed"


def faults(skill: str, at: Path) -> list[str]:
    with pytest.raises(CliError) as e:
        gate.sealed(skill, at)
    assert e.value.code == "VALIDATION_ERROR" and "nothing was started" in e.value.message + str(e.value.hint)
    said = json.dumps(e.value.details, ensure_ascii=False) + e.value.message + str(e.value.hint)
    assert "PLANTED" not in said and "Planted" not in said and "case-" not in said and "known-" not in said, "CAS-R1: a fault is told by its place, not by its words"
    return [d["path"] for d in e.value.details or []]


# --- the form of a case ---------------------------------------------------------------------------------------------------------------------

def put(key: str, value: object):
    """A change at a place such as `mentions/3/person`; `...` takes it out."""
    def change(d: dict) -> None:
        *way, last = [int(k) if k.isdigit() else k for k in key.split("/")]
        for k in way:
            d = d[k]
        if value is ...:
            del d[last]
        else:
            d[last] = value  # type: ignore[index]
    return change


W = "PLANTED word"
PEOPLE = [(put("people", ...), "//people"), (put("people", W), "/people"), (put(W, 1), "/"), (put("people/3/names", []), "/people/3"), (put("people/3/names", W), "/people/3"), (put("people/3/names", [7]), "/people/3"),
          (put("people/3/id", ""), "/people/3"), (put("people/3/id", "known-4"), "/people"), (put("people/3/" + W, 1), "/people/3"), (put("people/3", W), "/people/3"), (put("people/3/accounts", W), "/people/3"),
          (put("mentions/5/person", W), "/mentions/5/person"), (put("mentions/5/person", 5), "/mentions/5/person"), (put("mentions/5/person", ["known-5"]), "/mentions/5/person"), (put("mentions/5/person", ...), "/mentions/5/person"),
          (put("mentions/5/person", "known-6"), "/mentions/5/person"), (put("mentions/5/id", "case-6"), "/mentions/6/id"), (put("mentions/5/id", ""), "/mentions/5/id"), (put("mentions/5/mention/role", W), "/mentions/5/mention"),
          (put("mentions/5/mention/" + W, 1), "/mentions/5/mention"), (put("mentions/5/mention", {"role": "guest"}), "/mentions/5/mention"), (put("mentions/5/mention", W), "/mentions/5/mention"), (put("mentions/5/settled", W), "/mentions/5/settled"),
          (put("mentions/5/text", W), "/mentions/5/text"), (put("mentions/5/text/" + W, W), "/mentions/5/text"), (put("mentions/5/text/title", 5), "/mentions/5/text"), (put("mentions/5/" + W, 1), "/mentions/5")]


@pytest.mark.parametrize("change,place", PEOPLE, ids=[str(i) for i in range(len(PEOPLE))])
def test_cas_r1_a_fault_in_a_case_about_a_person_is_told_by_its_place(at, change, place):
    inv.seal(at, "fsh-people", 60)
    file = at / "fsh-people" / "cases.json"
    assert len(gate.sealed("fsh-people", at).cases) == 60
    d = json.loads(file.read_text())
    change(d)
    file.write_text(json.dumps(d))
    assert place in faults("fsh-people", at)


def test_c17_a_case_that_fsh_settles_by_itself_is_out_of_order(at):
    """It never becomes a question, so no session would ever see it."""
    inv.seal(at, "fsh-people", 60)
    file = at / "fsh-people" / "cases.json"
    d = json.loads(file.read_text())
    d["mentions"][9]["mention"] = {"role": "guest", "name": "Nobody Whom Anybody Knows"}
    d["mentions"][9]["person"] = None
    file.write_text(json.dumps(d))
    assert faults("fsh-people", at) == ["/mentions/9"]


CARDS = [("input", put("content_id", ...), "/content_id"), ("input", put("content_id", ""), "/content_id"), ("input", put("chunk_view", W), "/chunk_view"), ("input", put("chunk_view", "[#1 | post] It starts at one."), "/chunk_view"),
         ("input", put("chunk_view", "[#0 | post] One.\n[#0 | post] Again."), "/chunk_view"), ("input", put("chunk_view", "[#0 | post] "), "/chunk_view"), ("input", put(W, 1), ""), ("input", put("cast", W), "/cast"), ("input", put("cast/0/" + W, 1), "/cast/0"),
         ("input", put("cast/0/name", 7), "/cast/0/name"), ("input", put("stored", W), "/stored"), ("input", put("stored", [{"id": 1}]), "/stored/0/claim"),
         ("input", put("stored", [{"id": 1, "kind": W, "domain": "trading_strategy", "category": "risk_and_sizing", "subject": "s", "claim": "c", "terms": ["gap"], "evidence_level": "claimed"}]), "/stored/0/kind"),
         ("expected", put("cards", ...), "/cards"), ("expected", put("cards", W), "/cards"), ("expected", put(W, 1), ""), ("expected", put("extras", W), "/extras"), ("expected", put("extras", -1), "/extras"), ("expected", put("extras", True), "/extras"),
         ("expected", put("cards/0/kind", W), "/cards/0/kind"), ("expected", put("cards/0/kind", ...), "/cards/0/kind"), ("expected", put("cards/0/kind", ["rule", W]), "/cards/0/kind"), ("expected", put("cards/0/category", 3), "/cards/0/category"),
         ("expected", put("cards/0/action", W), "/cards/0/action"), ("expected", put("cards/0/terms", W), "/cards/0/terms"), ("expected", put("cards/0/segment_seq", 1), "/cards/0/segment_seq"), ("expected", put("cards/0/segment_seq", W), "/cards/0/segment_seq"),
         ("expected", put("cards/0/decision", W), "/cards/0/decision"), ("expected", put("cards/0/decision", []), "/cards/0/decision"), ("expected", put("cards/0/target", 4), "/cards/0/target"), ("expected", put("cards/0/speaker", W), "/cards/0/speaker"),
         ("expected", put("cards/0/" + W, 1), "/cards/0")]


@pytest.mark.parametrize("name,change,place", CARDS, ids=[str(i) for i in range(len(CARDS))])
def test_cas_r1_a_fault_in_a_card_case_is_told_by_its_place(at, name, change, place):
    inv.seal(at, "fsh-cards", 60)
    folders = sorted(p for p in (at / "fsh-cards").iterdir())
    file = folders[16] / f"{name}.json"
    d = json.loads(file.read_text())
    change(d)
    file.write_text(json.dumps(d))
    assert f"/case 17/{name}.json{place}" in faults("fsh-cards", at)


def test_c17_files_that_are_missing_damaged_or_links(at):
    inv.seal(at, "fsh-cards", 60)
    assert len(gate.sealed("fsh-cards", at).cases) == 60
    folders = sorted((at / "fsh-cards").iterdir())
    (folders[0] / "expected.json").unlink()
    (folders[1] / "input.json").write_text('{"PLANTED')
    (folders[2] / "input.json").write_bytes(b"\xff\xfe PLANTED")
    assert faults("fsh-cards", at) == ["/case 1/expected.json", "/case 2/input.json", "/case 3/input.json"]
    for p in folders[:3]:
        shutil.rmtree(p)
    assert faults("fsh-cards", at) == ["/"], "57 are too few"
    inv.seal(at, "fsh-people", 60)
    (at / "fsh-people" / "PLANTED.json").symlink_to(at / "fsh-people" / "cases.json")
    with pytest.raises(CliError, match="a link") as e:
        gate.sealed("fsh-people", at)
    assert "PLANTED" not in repr(e.value.details) + e.value.message
    with pytest.raises(CliError, match="no hidden cases for fsh-cards"):
        shutil.rmtree(at / "fsh-cards")
        gate.sealed("fsh-cards", at)


def test_the_checksum_is_over_every_file_and_its_name(at):
    """In whatever order the disk lists them; a file that no case names counts too, because nobody would know what it is for."""
    files = {"a/input.json": b"1", "a/expected.json": b"2", "b/input.json": b"3"}
    one = gate.checksum(files)
    assert gate.checksum(dict(reversed(files.items()))) == one
    seen = {one}
    for other in ({**files, "a/input.json": b"4"}, {**files, "c": b""}, {k: v for k, v in files.items() if k != "a/input.json"}, {**{k: v for k, v in files.items() if k != "a/input.json"}, "a/input.jsoN": b"1"},
                  {"a/input.json1": b"", **{k: v for k, v in files.items() if k != "a/input.json"}}):
        seen.add(gate.checksum(other))
    assert len(seen) == 6


def test_the_folder_keeps_a_secret(tmp_path, monkeypatch):
    home, good = tmp_path / "home", tmp_path / "good"
    for p in (home, home / "in", good, tmp_path / "checkout", tmp_path / "checkout" / ".git", tmp_path / "checkout" / "evals"):
        p.mkdir(mode=0o700)
    for given, why in (("", "is not set"), (str(tmp_path / "none"), "there is no such folder"), (str(home / "in"), "does not keep"), (str(tmp_path / "checkout" / "evals"), "does not keep")):
        monkeypatch.setenv("FSH_SEALED_DIR", given)
        with pytest.raises(CliError, match=why):
            gate.folder(home)
    monkeypatch.setenv("FSH_SEALED_DIR", str(good))
    assert gate.folder(home) == good.resolve()
    for mode in (0o755, 0o750, 0o701):
        good.chmod(mode)
        with pytest.raises(CliError, match="does not keep"):
            gate.folder(home)
    good.chmod(0o700)
    (tmp_path / "link").symlink_to(good)
    monkeypatch.setenv("FSH_SEALED_DIR", str(tmp_path / "link"))
    with pytest.raises(CliError, match="does not keep"):
        gate.folder(home)


# --- the text of a card case -------------------------------------------------------------------------------------------------------------------

def test_a_session_sees_who_wrote_each_segment_and_who_is_known():
    """A key can ask for the speaker, and the view of today leaves the handles out."""
    view = ('CONTENT reddit:abc | thread | "On exits" | 2026-05-01\nSEGMENTS 0-3 of 0-3\n[#0 | post op | ana_x | score 12] I sell a third.\nIt goes on here.\n'
            "[#1 | comment t1_a | bo_y | score 3] Why a third?\n[#2 | 00:10-00:20 | speaker Cy Example] Because.\n[#3 | 00:20-00:30 | speaker ?] Yes.")
    text = eval_cli.text_of({"content_id": "reddit:abc", "chunk_view": view, "cast": [{"person_id": "bo-yan", "handle": "@bo_y", "name": "Bo Yan", "role": "author"}, {"person_id": "cy-example", "name": "Cy Example", "role": "host"}]})
    segments = text["content"]["segments"]
    assert [s["text"] for s in segments] == ["I sell a third.\nIt goes on here.", "Why a third?", "Because.", "Yes."] and text["speakers"] == {1: "bo-yan", 2: "cy-example"}
    assert segments[1]["author"] == {"handle": "bo_y"} and segments[2]["speaker_hint"] == "Cy Example" and "author" not in segments[3] and "speaker_hint" not in segments[3]
    assert (text["content"]["title"], text["content"]["published_at"]) == ("On exits", "2026-05-01") and [p["person_id"] for p in text["people"]] == ["bo-yan", "cy-example"]


def test_a_dedup_case_asks_only_for_the_decision_and_its_target():
    case = {"new_card": {"subject": "a stop", "claim": "IF x THEN y", "conditions": ["z"]}, "candidates": [{"id": 4}], "expected_decision": "refines", "expected_target": 4}
    assert eval_cli.text_of_dedup(case)["content"]["segments"][0]["text"] == "a stop: IF x THEN y\nCondition: z" and eval_cli.key_of_dedup(case) == {"cards": [{"decision": "refines", "target": 4}]}
    made = gate.Made({"kind": "setup", "category": "other", "citation": {}}, "refines", frozenset({4}))
    assert gate.solves_cards(eval_cli.key_of_dedup(case)["cards"], 0, [made]) and not gate.solves_cards(eval_cli.key_of_dedup(case)["cards"], 0, [made._replace(targets=frozenset())])


# --- the record ----------------------------------------------------------------------------------------------------------------------------------

GOOD = {"skill": "fsh-people", "old": "a", "new": "b", "set": "s", "uses": [1, 3], "cases": 200, "wins": 4, "losses": 5, "solved": {"first": 98, "old": 197, "new": 196}, "mistake": {"runs": 9, "old": 1, "new": 8},
        "open": {"old": 84.0, "new": 82.0, "runs": 1}, "program": "claude", "model": "default", "at": "2026-12-30", "passed": True}
FORGED = {"it says no": {"passed": False}, "3 losses more of 100": {"losses": 8, "solved": {"first": 98, "old": 200, "new": 196}}, "it slid": {"solved": {"first": 100, "old": 197, "new": 195}, "wins": 4, "losses": 6}, "sums that cannot be": {"solved": {"first": 98, "old": 197, "new": 198}},
          "more than there are": {"solved": {"first": 98, "old": 301, "new": 300}}, "no steady mistake": {"mistake": {"runs": 9, "old": 3, "new": 9}}, "not repaired": {"mistake": {"runs": 9, "old": 0, "new": 6}}, "other runs": {"mistake": {"runs": 3, "old": 0, "new": 9}},
          "ten of nine": {"mistake": {"runs": 9, "old": 0, "new": 10}}, "a fall": {"open": {"old": 84.0, "new": 81.5, "runs": 1}}, "no such points": {"open": {"old": 84.1, "new": 84.0, "runs": 1}}, "use 11": {"uses": [1, 11]}, "a use twice": {"uses": [3, 3]}, "no use": {"uses": []},
          "a small set": {"cases": 100, "solved": {"first": 48, "old": 97, "new": 96}}, "another skill": {"skill": "fsh-cards"}, "another old version": {"old": "z"}, "another new version": {"new": "z"}, "one field more": {"why": "because"},
          "true as a number": {"wins": True}, "a word": {"cases": "200"}, "a fraction": {"wins": 4.0}}


def test_ver_r1_only_the_record_of_a_passed_gate_counts(tmp_path, monkeypatch):
    """Its numbers are asked again: `passed` alone says nothing. What the open cases say must be a number of cases that there can be."""
    from fsh.core import config
    monkeypatch.setattr(config, "repo_root", lambda: tmp_path)
    file = tmp_path / "evals" / "gates" / "fsh-people-b.json"
    file.parent.mkdir(parents=True)
    assert not gate.has_passed("fsh-people", "a", "b"), "there is none"
    file.write_text(json.dumps(GOOD))
    assert gate.has_passed("fsh-people", "a", "b") and not gate.has_passed("fsh-people", "c", "b") and not gate.has_passed("fsh-people", None, "b") and not gate.has_passed("fsh-read", "a", "b")
    for name, change in FORGED.items():
        file.write_text(json.dumps({**GOOD, **change}))
        assert not gate.has_passed("fsh-people", "a", "b"), f"VER-R1: {name}"
    for name in GOOD:
        file.write_text(json.dumps({k: v for k, v in GOOD.items() if k != name}))
        assert not gate.has_passed("fsh-people", "a", "b"), f"VER-R1: without {name}"
    for damaged in ("", "{", "[]", "null", json.dumps([GOOD])):
        file.write_text(damaged)
        assert not gate.has_passed("fsh-people", "a", "b"), "VER-R1: damaged"
    assert os.listdir(file.parent) == ["fsh-people-b.json"]


@pytest.mark.parametrize("cases,runs", [(70, 1), (70, 3), (200, 1), (200, 3)])
def test_the_points_of_a_record_name_the_number_of_cases(cases, runs):
    of = cases * runs
    assert len({gate.tenths(n, of) for n in range(of + 1)}) == of + 1 and all(round(gate.tenths(n, of) * of / 100) == n for n in range(of + 1))
