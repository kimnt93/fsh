"""The rules of the gate of a changed skill as calculations and as states of `uses.json`: GAT-R2, GAT-R3, GAT-R6 to GAT-R10 (`fsh/core/gate.py`, `fsh/core/mistakes.py`).
No session, no database. Every number and every word here is invented."""

from __future__ import annotations

import json
import os
import stat
import tempfile
import unicodedata
from contextlib import contextmanager
from fractions import Fraction
from itertools import permutations
from pathlib import Path
from typing import Iterator
from unittest import mock

import pytest
from hypothesis import strategies as st

from fsh.core import gate, mistakes
from fsh.core.gate import Did, Made, Pair, Sums, Try, Uses
from fsh.core.output import CliError
from logic.every import every

P = Pair("fsh-cards", "old", "new", "claude", "default")
STOOD = {"cases": 70, "old": [59], "new": [60]}


@pytest.fixture
def at(tmp_path, monkeypatch) -> Path:
    """A folder for the hidden cases. What `fsync` promises needs no proof here, and the disk would make thousands of cases slow."""
    folder = tmp_path / "sealed"
    folder.mkdir(mode=0o700)
    monkeypatch.setattr(os, "fsync", lambda fd: None)
    return folder


@contextmanager
def a_folder() -> Iterator[Path]:
    """The same for a test that draws its cases: a new folder for each."""
    with tempfile.TemporaryDirectory() as tmp, mock.patch.object(os, "fsync", lambda fd: None):
        Path(tmp).chmod(0o700)
        yield Path(tmp)


def use(at: Path, p: Pair, cases: int, old: str, new: str, set_: str = "s", valid: bool = True) -> int:
    """One whole use with these results: a letter for each case."""
    with Uses(at) as u:
        n = u.begin(p, set_, cases, STOOD)["number"]
        u.did(set_, n, False, {i: b == "1" for i, b in enumerate(old)})
        u.did(set_, n, True, {i: b == "1" for i, b in enumerate(new)}, valid)
        u.end(set_, n)
    return n


def bits(cases: int, both: int, wins: int, losses: int) -> tuple[str, str]:
    return ("1" * both + "0" * wins + "1" * losses).ljust(cases, "0"), ("1" * both + "1" * wins + "0" * losses).ljust(cases, "0")


# --- GAT-R2 --------------------------------------------------------------------------------------------------------------------------

@every(st.integers(1, 400).flatmap(lambda n: st.tuples(st.just(n), *([st.lists(st.integers(0, n), min_size=k, max_size=k) for k in (3, 3)]), st.sampled_from([1, 3]))),
       (1000, [840, 0, 0], [820, 0, 0], 1), (1000, [840, 0, 0], [819, 0, 0], 1), (200, [168, 168, 168], [164, 164, 163], 3))
def test_gat_r2_no_set_falls_by_more_than_two_points(cases, old, new, runs):
    old, new = old[:runs], new[:runs]
    points = [Fraction(100 * sum(side), cases * runs) for side in (old, new)]
    assert gate.none_falls(cases, old, new) == (points[0] - points[1] <= 2), f"GAT-R2: {points[0]} to {points[1]}"


def test_gat_r2_84_to_82_and_not_to_81_9():
    assert gate.none_falls(1000, [840], [820]) and not gate.none_falls(1000, [840], [819])


# --- GAT-R3 --------------------------------------------------------------------------------------------------------------------------

STEPS = st.lists(st.tuples(st.sampled_from(["a", "b"]), st.sampled_from(["s", "t"]), st.booleans()), min_size=1, max_size=30)


@every(st.tuples(STEPS), ([("a", "s", False)] * 3 + [("b", "s", True)] * 12,), at_once=1, steps=5)
def test_gat_r3_a_set_is_used_ten_times(steps):
    """Any order of uses that end or break off, against a list: a use counts from its beginning, and one that broke off goes on as the same one."""
    with a_folder() as at:
        count, broken = {"s": 0, "t": 0}, set()
        for new, set_, ends in steps:
            p = P._replace(new=new)
            with Uses(at) as u:
                goes_on = (new, set_) in broken
                left = u.left(p, set_)
                try:
                    n = u.begin(p, set_, 2, STOOD)["number"]
                except CliError as e:
                    assert e.code == "CONFLICT" and count[set_] == 10 and not goes_on and not left, "GAT-R3: refused before the 11th use"
                    continue
                count[set_] += not goes_on
                assert left and count[set_] <= 10, "GAT-R3: use 11"
                broken.discard((new, set_))
                if ends:
                    for changed in (False, True):
                        u.did(set_, n, changed, {0: True, 1: False})
                    u.end(set_, n)
                else:
                    broken.add((new, set_))
        kept = json.loads((at / "uses.json").read_text())["uses"] if (at / "uses.json").exists() else []
        assert {s: sum(x["set"] == s for x in kept) for s in count} == count
        assert sum(x["state"] == "running" for x in kept) == len(broken)
        assert {p.name for p in at.iterdir()} <= {"uses.json", "uses.lock"}


def test_gat_r3_the_file_that_counts(at):
    """Damaged, gone, emptied or older than the lock says: nobody knows the count, so nothing begins. It is never "no uses"."""
    use(at, P, 2, "11", "11")
    good = (at / "uses.json").read_text()
    two = use(at, P, 2, "11", "11")
    assert two == 2
    newest = json.loads((at / "uses.json").read_text())
    less = {**newest, "uses": newest["uses"][1:]}
    other = {**newest, "uses": [{**newest["uses"][0], "number": True}, newest["uses"][1]]}
    for damaged in ("", "{", "[]", '{"form": 1, "uses": [], "mistakes": []}', good, json.dumps(less), json.dumps(other), json.dumps({**newest, "form": 2}), None):
        (at / "uses.json").unlink(missing_ok=True)
        if damaged is not None:
            (at / "uses.json").write_text(damaged)
        with pytest.raises(CliError, match="nobody knows how often"), Uses(at) as u:
            u.begin(P, "s", 2, STOOD)
        assert (at / "uses.json").exists() == (damaged is not None)
    (at / "uses.json").unlink(missing_ok=True)
    (at / "real.json").write_text(json.dumps(newest))
    (at / "uses.json").symlink_to(at / "real.json")
    with pytest.raises(CliError, match="nobody knows how often"), Uses(at) as u:
        u.left(P, "s")
    (at / "uses.json").unlink()
    (at / "uses.json").write_text(json.dumps(newest))
    with Uses(at) as u:
        assert u.left(P, "s") == 8
    assert stat.S_IMODE((at / "uses.lock").stat().st_mode) == 0o600


def test_gat_r3_a_full_disk_and_a_folder_without_rights_count_and_start_nothing(at, monkeypatch):
    use(at, P, 2, "11", "11")
    before = (at / "uses.json").read_bytes()
    real = os.open

    def full(path, *a, **k):
        if str(path).endswith(".part"):
            raise OSError(28, "No space left on device")
        return real(path, *a, **k)
    with Uses(at) as u:
        monkeypatch.setattr(os, "open", full)
        with pytest.raises(CliError, match="No space left"):
            u.begin(P, "s", 2, STOOD)
        monkeypatch.setattr(os, "open", real)
    assert (at / "uses.json").read_bytes() == before
    if os.geteuid():
        at.chmod(0o500)
        try:
            with pytest.raises(CliError, match="cannot be written"), Uses(at):
                pass
        finally:
            at.chmod(0o700)


def test_gat_r3_two_gates_at_once_are_two_uses(at):
    with Uses(at) as one, Uses(at) as two:
        a, b = one.begin(P, "s", 2, STOOD), two.begin(P, "s", 2, STOOD)
        assert (a["number"], b["number"]) == (1, 2) and a["seed"] != b["seed"]
        assert one.begin(P, "s", 2, STOOD)["number"] == 1  # its own goes on
    with Uses(at) as three:  # both have ended without an end: the first of them goes on
        assert three.begin(P, "s", 2, STOOD)["number"] == 1
        assert three.begin(P._replace(model="another"), "s", 2, STOOD)["number"] == 3  # another model is another use


# --- GAT-R6 and GAT-R7 ---------------------------------------------------------------------------------------------------------------

def test_gat_r6_every_pair_against_exact_fractions():
    for cases in range(60, 401):
        holds = {d: Fraction(d, cases) <= Fraction(1, 100) for d in range(-60, 61)}
        for wins in range(61):
            for losses in range(61):
                if gate.not_worse(cases, wins, losses) != holds[losses - wins]:
                    pytest.fail(f"GAT-R6: {cases} cases, {losses} losses to {wins} wins")


def test_gat_r6_the_cases_of_the_table():
    assert gate.not_worse(188, 2, 3) and gate.not_worse(370, 1, 4) and not gate.not_worse(188, 1, 3) and not gate.not_worse(370, 1, 5)


SERIES = st.integers(60, 200).flatmap(lambda n: st.tuples(st.just(n), st.lists(st.tuples(st.integers(n - 12, n - 6), st.integers(0, 3), st.integers(0, 6), st.booleans()), min_size=1, max_size=10)))


@every(SERIES, (188, [(181, 2, 3, True)]), (188, [(180, 1, 3, True), (180, 3, 0, True)]), at_once=1, steps=5)
def test_gat_r6_and_r7_all_uses_are_added_up(cases, series):
    """Any series of up to 10 uses, some of them of another version, against sums made here. `first`: the active version in the use that ended first."""
    with a_folder() as at:
        first, mine = None, []
        for both, wins, losses, of_mine in series:
            both = min(both, cases - wins - losses)
            n = use(at, P if of_mine else P._replace(new="other"), cases, *bits(cases, both, wins, losses))
            first = both + losses if first is None else first
            if of_mine:
                mine.append((n, both, wins, losses))
        with Uses(at) as u:
            s = u.sums(P, "s")
        if not mine:
            assert s is None
            return
        k = len(mine)
        solved = sum(b + w for _, b, w, _ in mine)
        assert s == Sums([m[0] for m in mine], k * cases, sum(m[2] for m in mine), sum(m[3] for m in mine), first, sum(m[1] + m[3] for m in mine), solved, True), "GAT-R6: the uses are not added up"
        wants = Fraction(s.losses - s.wins, k * cases) <= Fraction(1, 100) and Fraction(first) - Fraction(solved, k) <= Fraction(cases, 50)
        assert s.passed == wants, "GAT-R7"


def test_gat_r7_the_cases_of_the_table():
    assert gate.no_slide(188, 1, 184, 181) and not gate.no_slide(188, 1, 184, 180)
    assert gate.no_slide(100, 1, 98, 96) and not gate.no_slide(100, 1, 98, 95)


def test_gat_r6_a_card_that_is_not_valid_stops_it(at):
    use(at, P, 188, *bits(188, 180, 5, 0), valid=False)
    use(at, P, 188, *bits(188, 180, 5, 0))
    with Uses(at) as u:
        assert not u.sums(P, "s").passed


def test_gat_r6_uses_that_cannot_be_added_stop_the_gate(at):
    use(at, P, 188, *bits(188, 180, 0, 3))
    for other, set_ in ((P._replace(model="another"), "s"), (P._replace(program="pi"), "s"), (P, "t")):
        with Uses(at) as u, pytest.raises(CliError, match="are added up"):
            u.sums(other, set_)


# --- GAT-R8 and GAT-R10 --------------------------------------------------------------------------------------------------------------

def test_gat_r8_all_100_pairs():
    for old in range(10):
        for new in range(10):
            wants = old in (0, 1, 2) and new in (7, 8, 9)
            assert gate.repairs(old, new) == wants, f"GAT-R8: {old} of 9, then {new} of 9"
            assert Try("t", (9, old), (9, new)).repaired is wants


@pytest.mark.parametrize("why,ended", [("done", True), ("calls", True), ("time", True), ("program", False)])
def test_gat_r8_only_a_run_that_came_to_its_end_counts(why, ended):
    """One that broke off is started again; after the second time the gate stops, and nothing is counted as not solved."""
    came = [Did(why), Did("done")]
    if ended:
        assert gate._played("x", lambda: came.pop(0)).why == why and len(came) == 1
    else:
        assert gate._played("x", lambda: came.pop(0)).why == "done" and not came
        with pytest.raises(CliError, match="broke off twice"):
            gate._played("x", lambda: Did(why))


NAMED = st.lists(st.tuples(st.integers(0, 4), st.integers(0, 9), st.integers(0, 9), st.integers(0, 18)), min_size=1, max_size=12)


@every(st.tuples(NAMED), ([(0, 5, 0, 18), (1, 3, 0, 18), (2, 1, 8, 18), (3, 0, 0, 18)],), ([(0, 2, 6, 18), (1, 0, 9, 18)],), ([(0, 1, 6, 18), (0, 1, 9, 18)],), at_once=1, steps=5)
def test_gat_r10_three_mistakes_each_once(asked):
    """Any order of names and breaks, against a list. A name: the mistake, how often each version would repair it in 9 runs, and after how many runs a break comes."""
    with a_folder() as at:
        held: list[dict] = []
        for which, old, new, until in asked:
            token = f"t{which}"
            mine = next((h for h in held if h["token"] == token), None)
            over = mine and (mine["old"][1] >= 3 or mine["new"][0] == 9 and not (mine["old"][1] <= 2 and mine["new"][1] >= 7))
            may = not over if mine else len(held) < 3 and (not held or held[-1]["old"][1] >= 3)
            with Uses(at) as u:
                try:
                    t = u.name(P, token)
                except CliError as e:
                    assert e.code == "CONFLICT" and not may, "GAT-R10: refused"
                    continue
                assert may, f"GAT-R10: {token} was run after {held}"
                if not mine:
                    held.append(mine := {"token": token, "old": [0, 0], "new": [0, 0]})
                assert (list(t.old), list(t.new)) == (mine["old"], mine["new"])  # a run that is done is not done again
                for _ in range(until):
                    if t.repaired is not None:
                        break
                    changed = t.old[0] == 9
                    side, solves = ("new", new) if changed else ("old", old)
                    good = mine[side][0] < solves
                    t = u.ran(token, changed, good)
                    mine[side] = [mine[side][0] + 1, mine[side][1] + good]
                    assert (list(t.old), list(t.new)) == (mine["old"], mine["new"])
        assert len(held) <= 3


def test_gat_r10_the_cases_of_the_table():
    a, b, c = Try("a", (9, 5)), Try("b", (9, 3)), Try("c", (9, 2), (9, 6))
    assert gate.may_run([a, b], "c") is None and gate.may_run([a, b, Try("c", (9, 4))], "d") and gate.may_run([c], "d") and gate.may_run([c], "c") and gate.may_run([a], "a")
    assert gate.may_run([Try("c", (9, 2), (9, 7))], "c") is None  # it is repaired: the next parts go on


def test_gat_r10_another_program_or_active_version_does_not_go_on_with_it(at):
    with Uses(at) as u:
        u.name(P, "t")
        for other in (P._replace(old="older"), P._replace(program="pi"), P._replace(model="another")):
            with pytest.raises(CliError, match="was begun with another"):
                u.name(other, "t")
        with Uses(at) as second, pytest.raises(CliError, match="just now"):
            second.name(P, "t")


# --- GAT-R9: the key of a card -------------------------------------------------------------------------------------------------------

def card(claim: str = "IF x THEN y", segment: int = 0, who: str | None = None, **more) -> dict:
    return {"subject": "s", "claim": claim, "conditions": [], "numbers": {}, "invalidation": None, "citation": {"segment_seq": segment, "quote": "…", "speaker": {"person_id": who}}, **more}


GIVEN = {"segment": 0, "content": {"segments": [{"seq": 0, "text": "a text"}]}, "people": [{"person_id": "ana", "name": "Ana", "role": "host"}], "speakers": {}, "stored": []}
WORDS = ("10 days", "Phạm Văn", "stop", "10", "100", "ma_10", "HOLD")


@every(st.tuples(st.sampled_from(["no_card", "speaker", "words"]), st.lists(st.sampled_from(WORDS), max_size=3, unique=True), st.lists(st.sampled_from(WORDS), max_size=3, unique=True),
                 st.lists(st.sampled_from(WORDS), max_size=4), st.sampled_from([None, "ana"]), st.sampled_from([None, "ana"])))
def test_gat_r9_a_key_that_the_wrong_card_meets_is_refused(kind, with_, without, there, said, who):
    """Any key and any wrong card, against a second way to say whether the card meets it: words as whole tokens of the claim."""
    key = {"no_card": True} if kind == "no_card" else {"speaker": who} if kind == "speaker" else {"with": with_, "without": without}
    wrong = card("; ".join(there), who=said)
    m = mistakes.Mistake("fsh-cards", 7, "condition", "2027-01-01", GIVEN, None, wrong)
    claim = [x for t in there for x in (t, *t.split())]
    meets = False if kind == "no_card" else said == who if kind == "speaker" else all(w in claim for w in with_) and not any(w in claim for w in without)
    usable = kind != "words" or (with_ or without) and not set(with_) & set(without)
    try:
        out = mistakes.key_for(m, key)
    except CliError as e:
        assert e.code == "VALIDATION_ERROR" and (meets or not usable), "GAT-R9: a good key is refused"
        return
    assert usable and not meets, "GAT-R9: the wrong card meets this key"
    assert not mistakes.met(out, [wrong], 0)


def test_gat_r9_words_are_whole_words():
    def there(entry: str, **more) -> bool:
        return mistakes.met({"with": [entry], "without": []}, [card(**more)], 0)
    assert there("10", claim="hold 10 days") and not there("10", claim="hold 100 days") and not there("10", claim="risk 10.5 of it") and not there("5", claim="risk 10.5") and there("10", claim="risk 10. Then stop")
    assert there("10|ten", claim="hold TEN days") and there("TEN DAYS", claim="hold ten\n  days") and not there("stop", claim="nonstop") and not there("10", claim="ma_10")
    composed, apart = unicodedata.normalize("NFC", "Phạm Văn Đức"), unicodedata.normalize("NFD", "phạm văn đức")
    assert composed != apart and there(composed, claim=f"as {apart} says") and there(apart, claim=f"as {composed} says") and not there("Pham", claim=composed) and not there("e", claim="x e\u0323 y")
    assert there("days 3", numbers={"days": 3.0}) and there("3-5", numbers={"days": "3-5"}) and there("volume", conditions=["Volume is high"]) and there("below", invalidation="a close below") and not there("quote", claim="x")


@pytest.mark.parametrize("key", [{}, {"no_card": False}, {"no_card": True, "speaker": None}, {"speaker": ""}, {"speaker": 3}, {"with": [], "without": []}, {"with": [""]}, {"with": ["a| "]}, {"without": ["a\nb"]}, {"with": ["a\u200bb"]},
                                 {"with": "a"}, {"with": ["a"], "without": ["A"]}, {"with": ["x" * 101]}, {"with": ["a"] * 11}, {"other": 1}, {"speaker": "somebody-else"}, {"without": ["a"], "no_card": True}], ids=str)
def test_gat_r9_what_is_no_key(key):
    with pytest.raises(CliError, match="this key cannot be used"):
        mistakes.key_for(mistakes.Mistake("fsh-cards", 7, "quote", "", GIVEN, None, card("z")), key)


def test_gat_r9_only_cards_at_the_same_place_count():
    here, there = card("a stop", 0, "ana"), card("a stop", 1, "ben")
    assert mistakes.met({"no_card": True}, [there], 0) and not mistakes.met({"no_card": True}, [here], 0)
    assert mistakes.met({"speaker": "ana"}, [here, there], 0) and not mistakes.met({"speaker": "ana"}, [here, card(who=None)], 0) and not mistakes.met({"speaker": None}, [], 0)
    # A key that only forbids words: a session without any card at this place has repaired nothing. That there should be none has a key of its own.
    assert not mistakes.met({"with": [], "without": ["stop"]}, [there], 0) and not mistakes.met({"with": [], "without": ["stop"]}, [], 0) and mistakes.met({"with": [], "without": ["stop"]}, [card("go on")], 0)
    assert not mistakes.met({"with": ["a", "b"], "without": []}, [card("a"), card("b")], 0) and mistakes.met({"with": ["a", "b"], "without": []}, [card("a"), card("b a")], 0)


# --- is a case of C17 solved? --------------------------------------------------------------------------------------------------------

def made(kind: str = "rule", segment: int = 0, decision: str = "new", targets: tuple = (), who: str | None = None, handle: str | None = None, valid: bool = True) -> Made:
    return Made({"kind": kind, "category": "concept", "action": None, "terms": ["a"], "citation": {"segment_seq": segment, "speaker": {"person_id": who, "handle": handle}}}, decision, frozenset(targets), valid)


def wanted(**more) -> dict:
    return {"kind": "rule", "category": "concept", **more}


def test_c17_when_a_case_is_solved():
    ok = gate.solves_cards
    assert ok([], 0, []) and not ok([], 0, [made()]) and ok([], 1, [made()])
    assert ok([wanted(decision=["new", "related"])], 0, [made()]) and not ok([wanted(decision="same")], 0, [made()])
    assert ok([wanted(decision="related", target=7)], 0, [made(decision="related", targets=(3, 7))]) and not ok([wanted(decision="related", target=7)], 0, [made(decision="related", targets=(3,))])
    assert ok([wanted(speaker=None)], 0, [made(handle="x")]) and ok([wanted(speaker="ana")], 0, [made(who="ana")]) and ok([wanted(speaker="@ana_t")], 0, [made(handle="ana_t")]) and not ok([wanted(speaker="ana")], 0, [made()])
    assert not ok([wanted()], 0, [made(), made()]) and ok([wanted()], 1, [made(), made()]) and not ok([wanted()], 5, [made(), made(valid=False)])


@every(st.tuples(st.lists(st.sampled_from([(None, None), ("rule", None), (None, 1), ("rule", 1), ("setup", 0)]), max_size=3), st.lists(st.tuples(st.sampled_from(["rule", "setup"]), st.integers(0, 1)), max_size=4)))
def test_c17_every_order_gives_the_same_answer(expected, came):
    """One to one, against every way to lay the cards beside each other."""
    cards = [{**({"kind": k} if k else {}), **({"segment_seq": s} if s is not None else {})} for k, s in expected]
    there = [made(k, s) for k, s in came]
    wants = len(cards) <= len(there) and any(all(gate._is(e, m) for e, m in zip(cards, way)) for way in permutations(there, len(cards)))
    for way in (there, there[::-1]):
        for keys in (cards, cards[::-1]):
            assert gate.solves_cards(keys, 4, way) == wants
